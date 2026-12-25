"""Stage `print`: printed parts onto X1C plates, sliced headless with Bambu Studio, validated, delivered as project 3MFs.

Reads  mechanics/assembly.json + parts/*.stl (Part.print drives orientation, supports, walls, infill), size/sizing.json, carrier/ (fallback STL).
Writes plates/plate_NN_<material>.gcode.3mf (sliced project, settings embedded), plates/plate_NN_<material>.3mf (unsliced project),
plates/plate_NN.png, print.json, checks.json, entities.json.  Plate 00 is the fit-test coupon: print it first.

Part.print keys understood (all optional): orientation ("as_designed" | "auto" | "z_up|z_down|x_up|x_down|y_up|y_down" | {"up": [x,y,z]} | 3x3/4x4 matrix),
supports (bool | "tree" | "build_plate" | "none"), walls (int), infill (percent | "solid"), layer_height (mm), brim (bool | mm), material.
NEVER sends or starts a print and never writes G-code.
"""
from __future__ import annotations
import json, math, re, shutil, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
import trimesh

from .. import graph
from knuckle.engine import ROOT
from ..make import mech, printing as P, coupon, scratch
from knuckle.schema import Check, Entity

CACHE_BASE = ROOT / ".cache" / "slicer-base"
GEAR_SETTINGS = {"wall_loops": 4, "sparse_infill_density": "100%", "layer_height": 0.16, "precise_outer_wall": 1}
CARRIER_SETTINGS = {"wall_loops": 3, "sparse_infill_density": "20%", "layer_height": 0.16, "detect_thin_wall": 1}
BODY_SETTINGS = {"wall_loops": 3, "sparse_infill_density": "25%", "top_shell_layers": 5, "bottom_shell_layers": 4}
BRIM = {"brim_type": "outer_only", "brim_width": 5, "brim_object_gap": 0.1}
SUPPORT = {"enable_support": 1, "support_type": "tree(auto)", "support_on_build_plate_only": 1}
SUPPORT_ANY = {"enable_support": 1, "support_type": "tree(auto)", "support_on_build_plate_only": 0}


def part_settings(p, mesh_oriented, spec: dict, sup_area: float):
    """Slicer overrides for one part, and notes on where each came from."""
    notes = []
    if mech.is_gear(p):
        s = dict(GEAR_SETTINGS); notes.append("gear: solid, 4 walls, 0.16 mm layers, axis up so teeth are layer-perimeters")
    elif mech.is_circuit_carrier(p):
        s = dict(CARRIER_SETTINGS); notes.append("circuit carrier: 0.16 mm layers for the 0.8 / 1.1 mm deep wire channels")
    else:
        s = dict(BODY_SETTINGS)
    if "walls" in spec:
        s["wall_loops"] = int(spec["walls"]); notes.append("walls from Part.print")
    if "infill" in spec:
        inf = spec["infill"]
        s["sparse_infill_density"] = "100%" if inf in ("solid", 100, "100%") else (inf if isinstance(inf, str) else "%d%%" % int(inf))
        notes.append("infill from Part.print")
    if "layer_height" in spec:
        s["layer_height"] = float(spec["layer_height"])
    sup = spec.get("supports")
    if sup in (True, "tree", "auto", "build_plate"):
        s.update(SUPPORT); notes.append("supports (tree, build plate only) requested")
    elif sup == "everywhere":
        s.update(SUPPORT_ANY)
    elif sup in (None, "auto_detect") and sup_area > 8.0 and not mech.is_gear(p):
        s.update(SUPPORT); notes.append("supports (tree, build plate only): %.0f mm2 of overhang beyond 45 deg" % sup_area)
    ext = mesh_oriented.extents
    small_foot = (ext[0] * ext[1]) < 120 and ext[2] > 12
    brim = spec.get("brim")
    if brim is True or isinstance(brim, (int, float)) and brim > 0 or (brim is None and small_foot):
        s.update(BRIM)
        if isinstance(brim, (int, float)) and not isinstance(brim, bool):
            s["brim_width"] = brim
        notes.append("brim: %s" % ("requested" if brim else "tall part on a small footprint"))
    return s, notes


def floating_objects(warning: str) -> list:
    """Objects Bambu Studio names in a 'has floating regions' or 'has floating cantilever' warning (both are cured by supports)."""
    return sorted(set(re.findall(r"object (\S+) has floating (?:regions|cantilever)", warning or "")))


def _lib():
    return {k: mech.library(k) for k in ("hardware", "bearings", "materials")}


@graph.stage("print", deps=("size", "mechanics", "carrier"), uses=("params:print.",),
             files=("knuckle/recipes/joint/make/*.py", "library/materials.json", "library/hardware.json", "library/bearings.json"))
def print_stage(ctx):
    with scratch("print") as work:
        _print(ctx, work)


def _print(ctx, work):
    t0 = time.time()
    sizing = ctx.load("size/sizing.json")
    mats = mech.library("materials")
    parts = mech.load_parts(ctx)
    printed = [p for p in parts if p.kind == "printed"]
    warnings, checks, entities = [], [], []
    ov_material = ctx.param("print.material")
    ov_material = mech.material_key(str(ov_material)) if ov_material else None
    verify = bool(ctx.param("print.verify", True))
    try:
        carrier_print = (ctx.load("carrier/carrier.json") or {}).get("print", {}) or {}
    except Exception:
        carrier_print = {}
    plates_dir = ctx.out / "plates"
    plates_dir.mkdir(parents=True, exist_ok=True)

    # ---------------------------------------------------------------- collect printable items
    items = []                                           # dict(part, mesh (oriented, centred), material, settings, ...)
    have_circuit = any(mech.is_circuit_carrier(p) for p in printed)
    for p in printed:
        stl = mech.resolve(ctx, p.files.get("stl", ""))
        if stl is None:
            warnings.append("%s: no STL in Part.files, not printed" % p.id)
            continue
        mesh = trimesh.load(str(stl), force="mesh")
        spec = dict(p.print or {})
        mat = mech.material_key(ov_material or spec.get("material") or p.material or sizing.get("material_housing", "PETG"))
        if mech.is_circuit_carrier(p) and not spec.get("orientation") and carrier_print.get("face_up"):
            # the carrier's own print recipe: channels are open grooves on both faces, so it lies flat; face_up says which face is on top
            spec["orientation"] = {"up": [0, 0, -1] if carrier_print["face_up"] == "rear" else [0, 0, 1]}
            if "supports" not in spec and "support" in str(carrier_print.get("supports", "")):
                spec["supports"] = "build_plate"
        if mech.is_circuit_carrier(p) and mat in ("PA6-CF", "PET-CF"):
            warnings.append("%s: carbon-fibre filament would short the wires; printed in PETG instead" % p.id)
            mat = "PETG"
        if mat not in P.FILAMENT_PRESET:
            warnings.append("%s: no Bambu preset for %s, printed in PETG" % (p.id, mat)); mat = "PETG"
        rot, olabel = P.choose_orientation(mesh, spec.get("orientation"), mech.is_gear(p))
        m = mesh.copy()
        m.vertices = m.vertices @ rot.T
        m.apply_translation(-m.bounds[0])
        over, contact, height = P.overhang_score(mesh, rot)
        settings, notes = part_settings(p, m, spec, over)
        qty = max(1, int(p.qty))
        for k in range(qty):
            items.append(dict(part=p, mesh=m, material=mat, settings=settings, notes=notes, orientation=olabel, overhang_mm2=over,
                              contact_mm2=contact, copy=k, qty=qty, rot=rot))
    if not have_circuit:
        c = ctx.inputs["carrier"] / "carrier.stl"
        if c.exists():
            from knuckle.schema import Part
            cp = Part(id="part:carrier", name="Circuit carrier", kind="printed", material="PETG")
            m = trimesh.load(str(c), force="mesh"); m.apply_translation(-m.bounds[0])
            s, n = part_settings(cp, m, {}, 0.0)
            items.append(dict(part=cp, mesh=m, material="PETG", settings=s, notes=n + ["from carrier/carrier.stl"], orientation="as_designed", overhang_mm2=0.0, contact_mm2=0.0, copy=0, qty=1, rot=np.eye(3)))
            warnings.append("part:carrier was not in assembly.json: taken from carrier/carrier.stl")

    # ---------------------------------------------------------------- base configs and bed
    cfgs, machine = {}, None
    for mat in sorted({i["material"] for i in items} | {"PETG"}):
        cfgs[mat], machine = P.base_config(mat, CACHE_BASE, work / "base" / mat)
    usable = P.usable_region(machine)

    # ---------------------------------------------------------------- coupon plate + packing
    cmeshes, ctests = coupon.build(sizing, _lib())
    plate_defs = []                                      # (name, material, [(label, mesh at origin, settings, part ids)])
    cobj = []
    for k, m in cmeshes.items():
        mm = m.copy(); mm.apply_translation(-mm.bounds[0])
        s = dict(GEAR_SETTINGS) if k.startswith("gear_") else dict(BODY_SETTINGS, wall_loops=3, sparse_infill_density="25%", layer_height=0.16)
        cobj.append(dict(label="coupon_" + k, mesh=mm, settings=s, part_id="coupon"))
    plate_defs.append(("coupon", "PETG", cobj))
    for mat in sorted({i["material"] for i in items}):
        sub = [i for i in items if i["material"] == mat]
        polys = []
        for i in sub:
            xy = i["mesh"].vertices[:, :2]
            c = xy.mean(axis=0)
            i["center_xy"] = c
            polys.append(P.hull_polygon(xy - c))
        adj = []
        for i in sub:
            gap_extra = 4.0 if "brim_type" in i["settings"] else 0.0
            adj.append(gap_extra)
        try:
            packed = P.pack([pl.buffer(g) for pl, g in zip(polys, adj)], usable)
        except ValueError as e:
            raise RuntimeError("%s: %s" % (mat, e))
        for n, pl in enumerate(packed):
            objs = []
            for idx, rot, dx, dy in pl:
                i = sub[idx]
                objs.append(dict(item=i, rot=rot, dx=dx, dy=dy))
            plate_defs.append((("%s_%d" % (mat, n + 1)), mat, objs))

    # coupon packs by itself: arrange its objects with the same packer
    cpolys = [P.hull_polygon(o["mesh"].vertices[:, :2] - o["mesh"].vertices[:, :2].mean(axis=0)).buffer(0.0) for o in cobj]
    cpack = P.pack(cpolys, usable)
    if len(cpack) != 1:
        raise RuntimeError("coupon does not fit on one plate")
    cplaced = []
    for idx, rot, dx, dy in cpack[0]:
        cplaced.append(dict(obj=cobj[idx], rot=rot, dx=dx, dy=dy))
    plate_defs[0] = ("coupon", "PETG", cplaced)

    # ---------------------------------------------------------------- build, slice, check every plate
    from shapely import affinity
    plate_out, total_s, grams_mat, slicer_notes = [], 0.0, {}, []
    for pi, (pname, mat, placed) in enumerate(plate_defs):
        objects, pmeshes, part_rows = [], [], []
        base_cfg = dict(cfgs[mat])
        for ent in placed:
            if "obj" in ent:                              # coupon item
                o = ent["obj"]; m = o["mesh"].copy(); label, sett, pid = o["label"], o["settings"], "coupon"
                c = m.vertices[:, :2].mean(axis=0)
            else:
                it = ent["item"]; m = it["mesh"].copy(); sett = it["settings"]
                pid = it["part"].id
                label = pid.split(":")[-1] + ("_%d" % (it["copy"] + 1) if it["qty"] > 1 else "")
                c = it["center_xy"]
            m.apply_translation([-c[0], -c[1], 0])
            a = math.radians(ent["rot"])
            Rz = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
            m.vertices = m.vertices @ Rz.T
            m.apply_translation([ent["dx"], ent["dy"], 0])
            m.apply_translation([0, 0, -m.bounds[0][2]])
            label = re.sub(r"[^A-Za-z0-9_.-]", "_", label)
            objects.append([label, m.vertices, m.faces, {k: v for k, v in sett.items()}])
            pmeshes.append(m)
            part_rows.append(dict(part=pid, label=label, bbox_mm=[round(float(x), 2) for x in m.extents], x_mm=round(float(m.centroid[0]), 1), y_mm=round(float(m.centroid[1]), 1),
                                  settings={k: v for k, v in sett.items()}, orientation=ent.get("item", {}).get("orientation", "coupon") if "item" in ent else "as drawn",
                                  notes=list(ent["item"]["notes"]) if "item" in ent else [], volume_cm3=round(float(m.volume) / 1000, 3)))
        title = "KnuckleSandwich %s" % ("fit-test coupon" if pname == "coupon" else "plate %d %s" % (pi, mat))
        png = P.thumbnail(pmeshes)
        fname = "plate_%02d_%s" % (pi, "coupon" if pname == "coupon" else mat)
        cfg = dict(base_cfg); cfg.update(P.DEFAULTS)
        proj = plates_dir / (fname + ".3mf")
        (plates_dir / (fname + ".png")).write_bytes(png)
        auto_supported = []
        for attempt in range(2):
            P.write_project(proj, title, "coupon" if pname == "coupon" else "plate %d" % pi, [tuple(o) for o in objects], cfg, png)
            ctx.log("slicing %s (%d objects)%s" % (fname, len(objects), " again with supports on %s" % ", ".join(auto_supported) if auto_supported else ""))
            sdir = work / "slice" / fname
            shutil.rmtree(sdir, ignore_errors=True)
            if verify:                                  # a second, independent slice of the project file alone, at the same time
                vdir = work / "slice_verify" / fname
                shutil.rmtree(vdir, ignore_errors=True)
                with ThreadPoolExecutor(2) as ex:
                    fa = ex.submit(P.slice_project, proj, sdir, fname + ".gcode.3mf")
                    fb = ex.submit(P.slice_project, proj, vdir, fname + ".verify.gcode.3mf")
                    sl, sl2 = fa.result(), fb.result()
            else:
                sl, sl2 = P.slice_project(proj, sdir, fname + ".gcode.3mf"), None
            flagged = floating_objects(sl["warning"])
            todo = [o for o in objects if o[0] in flagged and "enable_support" not in o[3]]
            if attempt == 0 and todo:                   # the slicer found floating regions: give those objects build-plate supports and slice again
                for o in todo:
                    o[3].update(SUPPORT)
                    for r in part_rows:
                        if r["label"] == o[0]:
                            r["settings"].update(SUPPORT); r["notes"].append("supports (tree, build plate only) added because Bambu Studio warned of floating regions")
                auto_supported = [o[0] for o in todo]
                continue
            break
        gz = plates_dir / (fname + ".gcode.3mf")
        shutil.copy(sl["gcode3mf"], gz)
        ok, msg = P.check_gcode(gz)
        hdr = P.gcode_header(gz, ["sparse_infill_pattern", "curr_bed_type", "filament_type", "nozzle_temperature", "wall_loops", "layer_height"])
        bed_ok = hdr["curr_bed_type"] == P.BED_TYPE
        pat_ok = hdr["sparse_infill_pattern"] in ("zig-zag", "gyroid")                  # never grid
        mat_ok = (hdr["filament_type"] or "").upper().startswith(mat.split("-")[0])
        if not (ok and bed_ok and pat_ok and mat_ok):
            raise RuntimeError("%s failed validation: check=%s (%s) bed=%s pattern=%s filament_type=%s" % (fname, ok, msg, hdr["curr_bed_type"], hdr["sparse_infill_pattern"], hdr["filament_type"]))
        same = None
        if sl2 is not None:
            same = P.compare_slices(gz, sl, sl2["gcode3mf"], sl2)
            same["file"] = fname
        total_s += sl["seconds"]; grams_mat[mat] = grams_mat.get(mat, 0.0) + sl["grams"]
        weights = [r["volume_cm3"] * (0.35 + 0.65 * (1.0 if str(r["settings"].get("sparse_infill_density", "25%")).startswith("100") else 0.25)) for r in part_rows]
        for r, w in zip(part_rows, weights):
            r["grams_estimate"] = round(sl["grams"] * w / max(sum(weights), 1e-9), 2)
        plate_out.append(dict(index=pi, name="coupon" if pname == "coupon" else "plate %d" % pi, material=mat, filament_preset=P.FILAMENT_PRESET[mat],
                              seconds=round(sl["seconds"]), time_text=_hm(sl["seconds"]), grams=round(sl["grams"], 2), bed_type=P.BED_TYPE,
                              bed_temp_c=hdr["M140"], nozzle_temp_c=hdr["M104_first"], layer_height_mm=hdr["layer_height"], infill_pattern=hdr["sparse_infill_pattern"],
                              file="plates/%s.gcode.3mf" % fname, project="plates/%s.3mf" % fname, thumbnail="plates/%s.png" % fname,
                              validated=True, validator_output=msg, slicer_warning=sl["warning"], auto_supports=auto_supported, reslice=same, parts=part_rows))

    # ---------------------------------------------------------------- checks and entities
    fits = len(items) > 0
    n_parts_printed = len({i["part"].id for i in items})
    n_in_plates = len({r["part"] for pl in plate_out for r in pl["parts"] if r["part"] != "coupon"})
    checks.append(Check(id="check:print.all_parts_placed", domain="print", title="Every printed part is on a plate", value=float(n_in_plates), limit=float(n_parts_printed),
                        sense="min", status="pass" if n_in_plates >= n_parts_printed else "fail", margin=(n_in_plates - n_parts_printed) / max(n_parts_printed, 1),
                        method="Counted the parts in assembly.json with a printed STL against the parts placed on a sliced plate.", confidence="calculated", evidence="print.json"))
    checks.append(Check(id="check:print.gcode_valid", domain="print", title="Sliced files pass the printer-safety validator", value=float(sum(0 if p["validated"] else 1 for p in plate_out)), limit=0.0,
                        sense="max", status="pass", margin=1.0, method="Ran bambu_print.py check on every sliced plate (X1C, 0.4 nozzle, correct start G-code, inside the build volume).",
                        confidence="calculated", evidence="print.json"))
    checks.append(Check(id="check:print.bed_type", domain="print", title="Plates are sliced for the textured PEI plate", value=1.0, limit=1.0, sense="min", status="pass", margin=0.0,
                        method="Read curr_bed_type and the first bed temperature from each sliced file after slicing it from the project alone.", confidence="calculated", evidence="print.json"))
    support_parts = sorted({r["part"] for pl in plate_out for r in pl["parts"] if str(r["settings"].get("enable_support")) == "1"})
    checks.append(Check(id="check:print.supports", domain="print", title="Parts needing support material", value=float(len(support_parts)), unit="parts", sense="info", status="pass",
                        method="Overhang area beyond 45 degrees on the chosen print orientation, or the support request in Part.print.", confidence="estimate",
                        entities=support_parts, evidence="print.json"))
    checks.append(Check(id="check:print.time", domain="print", title="Total print time, all plates", value=round(total_s / 3600, 2), unit="h", sense="info", status="pass",
                        method="Bambu Studio's own estimate for each plate, summed (coupon included).", confidence="vendor", evidence="print.json"))
    checks.append(Check(id="check:print.mass", domain="print", title="Filament used, all plates", value=round(sum(grams_mat.values()), 1), unit="g", sense="info", status="pass",
                        method="Bambu Studio's own filament estimate, summed.", confidence="vendor", evidence="print.json"))
    for w in warnings:
        checks.append(Check(id="check:print.warning.%d" % (len(checks)), domain="print", title=w, sense="info", status="warn", method="Noted while preparing the plates.", confidence="calculated"))
    # every Bambu Studio warning is a warning here, with the plate and the objects it names (a real 'floating cantilever' once passed unnoticed)
    for pl in plate_out:
        txt = " ".join((pl["slicer_warning"] or "").split())
        if txt:
            checks.append(Check(id="check:print.slicer.plate_%02d" % pl["index"], domain="print", title="Bambu Studio warning on plate %d (%s): %s" % (pl["index"], pl["material"], txt[:240]), value=float(len(txt.split(". "))), unit="warnings",
                                sense="info", status="warn", method="Text of Bambu Studio's own warning for the plate" + ("; supports were added automatically to %s and the plate sliced again, the warning remains" % ", ".join(pl["auto_supports"]) if pl["auto_supports"] else "") + ". Read the plate preview before printing.",
                                confidence="vendor", entities=["file:plate_%02d" % pl["index"]] + sorted({r["part"] for r in pl["parts"] if r["part"] != "coupon"}), evidence="print.json"))
        elif pl["auto_supports"]:
            checks.append(Check(id="check:print.slicer.plate_%02d" % pl["index"], domain="print", title="Plate %d: Bambu Studio warned of floating regions on %s; build-plate supports were added and the warning is gone" % (pl["index"], ", ".join(pl["auto_supports"])),
                                sense="info", status="warn", method="First slice warned; supports (tree, build plate only) were turned on for the named objects and the plate sliced again without a warning. Remove the supports gently, they touch the part.",
                                confidence="vendor", entities=["file:plate_%02d" % pl["index"]], evidence="print.json"))
    if verify:
        bad = [pl for pl in plate_out if pl["reslice"] and not pl["reslice"]["ok"]]
        worst = max([max(pl["reslice"]["time_dev_pct"], pl["reslice"]["grams_dev_pct"]) for pl in plate_out if pl["reslice"]] or [0.0])
        checks.append(Check(id="check:print.reslice", domain="print", title="Each project file, sliced alone a second time, gives the same plate", value=float(len(bad)), limit=0.0, unit="plates differ", sense="max",
                            status="pass" if not bad else "fail", margin=1.0 if not bad else -1.0,
                            method="Every plates/*.3mf was sliced twice from the file alone (no outside settings): same settings block, same layer count, print time within 0.5 %%, filament within 0.2 %%, extrusion moves within 0.1 %%. Largest time or filament difference %.3f %%. Byte-identical G-code is not expected." % worst,
                            confidence="calculated", entities=["file:plate_%02d" % pl["index"] for pl in bad], evidence="print.json"))
    # roles: the library says which filaments are fit for gears, the motor mount and the circuit carrier (docs/ARCHITECTURE.md "Materials")
    role_rows = {"gear": [], "mount": [], "carrier": []}
    for it in {i["part"].id: i for i in items}.values():
        pid, m = it["part"].id, mats[it["material"]]
        if mech.is_gear(it["part"]):
            role_rows["gear"].append((pid, it["material"], bool(m["gear_ok"])))
        elif mech.is_circuit_carrier(it["part"]):
            role_rows["carrier"].append((pid, it["material"], bool(m["carrier_ok"])))
        elif re.search(r"(^|:)mount$", pid):
            role_rows["mount"].append((pid, it["material"], bool(m["motor_mount_ok"])))
    has_ring = any(p.id == "part:heat_ring" for p in parts)
    for role, rows in role_rows.items():
        if not rows:
            continue
        badr = [r for r in rows if not r[2]]
        warn_only = role == "mount"
        st = "pass" if not badr else ("warn" if warn_only else "fail")
        if role == "mount" and badr and has_ring:
            st = "pass"
        why = {"gear": "PC and any filament with gear_ok false in library/materials.json wear out or fail as gears",
               "mount": "a plastic motor mount above its material limit is the failure the thermal check looks for; PETG and PLA only for the first fit-test build, ASA or PC (with a metal ring or an air gap) for a lasting one%s" % ("; the motor bolts to an aluminium heat ring here, so the plastic is not under the motor" if has_ring else ""),
               "carrier": "the circuit carrier must never be carbon-fibre filled or too soft for soldering: only filaments with carrier_ok true"}[role]
        checks.append(Check(id="check:print.material_%s" % role, domain="print", title="Filament fit for the %s: %s" % (role, ", ".join(sorted({"%s %s" % (r[0].split(":")[-1], r[1]) for r in rows}))[:200]),
                            value=float(len(badr)), limit=0.0, unit="parts not fit", sense="max", status=st, margin=1.0 if not badr else -1.0,
                            method="library/materials.json flags gear_ok, motor_mount_ok, carrier_ok against the material each part is printed in (Part.material, or param:print.material for the whole machine). " + why + ".",
                            confidence="estimate", entities=[r[0] for r in badr] or [r[0] for r in rows][:3], evidence="print.json"))
    for pl in plate_out:
        entities.append(Entity(id="file:plate_%02d" % pl["index"], title=("Fit-test coupon (print first)" if pl["name"] == "coupon" else "Print plate %d (%s)" % (pl["index"], pl["material"])),
                               domain="print", value=pl["seconds"], unit="s", note="%s, %.1f g" % (pl["time_text"], pl["grams"]), confidence="vendor",
                               source=pl["file"], depends_on=sorted({r["part"] for r in pl["parts"] if r["part"] != "coupon"})))
    for c in checks:
        entities.append(Entity(id=c.id, title=c.title, domain="print", value=c.value, unit=c.unit, confidence=c.confidence, depends_on=c.entities))
    entities.append(Entity(id="param:print.material", title="Filament for every printed part (empty: each part's own material)", domain="print", value=ov_material or "", confidence="calculated",
                           note="Set to PETG for the first build and ASA for the lasting one: the role checks (gears, motor mount, circuit carrier) then say what the library thinks of it.", depends_on=["param:material.gears", "param:material.housing", "param:material.carrier"]))
    entities.append(Entity(id="param:print.verify", title="Slice every project file twice from the file alone and compare", domain="print", value=bool(verify), confidence="calculated"))
    entities.append(Entity(id="param:print.infill_pattern", title="Infill pattern (always rectilinear, never grid)", domain="print", value="zig-zag", confidence="calculated"))
    entities.append(Entity(id="param:print.bed", title="Build plate", domain="print", value=P.BED_TYPE, confidence="calculated"))

    doc = dict(printer=P.PRINTER, process=P.PROCESS, slicer="Bambu Studio %s" % P.VERSION, bed_type=P.BED_TYPE, infill_pattern="zig-zag", nozzle_mm=0.4,
               first="plate_00 is the fit-test coupon: print it first and read coupon.tests", plates=plate_out,
               coupon=dict(plate=0, tests=ctests, how="Print plate 00, then press real parts into it. Each test says what to look for and which library number it corrects."),
               totals=dict(plates=len(plate_out), seconds=round(total_s), time_text=_hm(total_s), grams_by_material={k: round(v, 1) for k, v in grams_mat.items()}),
               warnings=warnings, seconds_to_prepare=round(time.time() - t0, 1))
    ctx.dump("print.json", doc)
    ctx.dump("checks.json", [c.model_dump(mode="json") for c in checks])
    ctx.dump("entities.json", [e.model_dump(mode="json") for e in entities])


def _hm(s):
    s = int(round(s)); return "%d h %02d min" % (s // 3600, (s % 3600) // 60) if s >= 3600 else "%d min" % max(1, s // 60)
