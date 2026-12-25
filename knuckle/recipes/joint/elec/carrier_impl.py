"""The carrier stage body: solid, meshes, glb files, wire sheet, checks."""
from __future__ import annotations
import json, math, time
from pathlib import Path

import numpy as np
from shapely.geometry import LineString, Point
from shapely.ops import nearest_points, unary_union

from . import carrier_geom as CG, glb, sheet, checks as CK, place as PL
from .parts import part, ROOT

PETG_G_CM3 = 1.27
STEP_TOL_MM = 0.08          # chord tolerance of the STEP file (the STL keeps the finer polygons); no engraved text in the STEP


def _step_worker(lay, z_rear, path, q):
    try:
        t = time.time()
        valid, n, vol = CG.build_step(lay, z_rear, path, fuse=False)
        q.put({"step_valid": valid, "step_solids": n, "step_volume_mm3": vol, "step_seconds": round(time.time() - t, 1)})
    except Exception as e:
        q.put({"step_error": f"{type(e).__name__}: {e}"})


def _start_step(lay, z_rear, path, log):
    """write the STEP in a child process (OpenCascade holds the interpreter lock) while the rest of the stage goes on"""
    import multiprocessing as mp
    ctx = mp.get_context("fork")
    q = ctx.Queue()
    p = ctx.Process(target=_step_worker, args=(lay, z_rear, str(path), q), daemon=True)
    p.start()
    return {"proc": p, "q": q}


def _finish_step(job, log):
    try:
        res = job["q"].get(timeout=600)
    except Exception as e:
        job["proc"].kill()
        res = {"step_error": f"no answer from the STEP writer: {e}"}
    job["proc"].join(timeout=5)
    if "step_error" in res:
        log(f"STEP export failed: {res['step_error']}")
    return res


def build_carrier(pl: dict, layout: dict, out: Path, log=lambda m: None, labels=True, step=True, previews=True) -> dict:
    t0 = time.time()
    tick = {}
    def lap(name):
        tick[name] = round(time.time() - t0, 1)
    import trimesh
    z_rear, z_front = layout["z"]["board"]
    T = z_front - z_rear
    pl = dict(pl); pl["thickness"] = T
    plan = CG.plan(pl, do_labels=labels)
    lay = CG.layers(pl, plan, T)
    lap("plan")
    man = CG.to_manifold(lay, z_rear)
    mesh = CG.manifold_mesh(man)
    vol = float(man.volume())
    info = {"labels": sum(len(v) for v in plan["labels"].values()), "labels_skipped": len(plan["labels_left_out"]), "ledges": plan["ledge_report"],
            "n_ledge_blocks": sum(1 for f in plan["ledges"] for i in plan["ledges"][f] if i["kind"] == "ledge"),
            "n_pegs": sum(1 for f in plan["ledges"] for i in plan["ledges"][f] if i["kind"] == "peg"),
            "n_posts": sum(1 for f in plan["ledges"] for i in plan["ledges"][f] if i["kind"] == "post"),
            "valid": bool(man.status().name == "NoError") and bool(mesh.is_watertight), "solids": int(man.num_components() if hasattr(man, "num_components") else len(mesh.split(only_watertight=False))),
            "volume_mm3": vol, "layers": len(lay), "labels_left_out": plan["labels_left_out"]}
    log(f"carrier solid built in {time.time() - t0:.1f}s: {len(lay)} layers, {len(mesh.faces)} triangles, watertight={mesh.is_watertight}, volume {vol:.0f} mm3")
    lap("mesh")
    mesh.export(str(out / "carrier.stl"))
    lap("stl")
    # ------------------------------------------------------------------ meshes for the viewer
    cm = mesh.copy()
    cm.visual = trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial(
        name="PETG carrier", baseColorFactor=[0.93, 0.90, 0.80, 1.0], metallicFactor=0.0, roughnessFactor=0.55))
    carrier_scene = trimesh.Scene()
    carrier_scene.add_geometry(cm, node_name="part:carrier", geom_name="part:carrier")
    (out / "carrier.glb").write_bytes(carrier_scene.export(file_type="glb"))
    wires_scene = glb.wires_scene(pl, z_rear, z_front)
    (out / "wires.glb").write_bytes(wires_scene.export(file_type="glb"))
    P_by_key = {r["key"]: part(r["lib"], {"enc_size_mm": r["size"][:2], "enc_thickness_mm": r["size"][2]} if r["key"] == "enc" else None) for r in pl["modules"]}
    mods_scene = glb.modules_scene(pl, P_by_key, z_rear, z_front)
    (out / "modules.glb").write_bytes(mods_scene.export(file_type="glb"))
    lap("glb")
    # Blender (previews) and the STEP writer are slow and independent of everything below: they run beside it
    blender = None
    if previews:
        try:
            from . import render_scene
            blender = render_scene.start(mesh, wires_scene, mods_scene, out, centre_z=(z_rear + z_front) / 2)
        except Exception as e:
            log(f"blender preview not started: {type(e).__name__}: {e}")
    step_job = _start_step(CG.layers(pl, plan, T, text=False, simplify=STEP_TOL_MM), z_rear, out / "carrier.step", log) if step else None
    # ------------------------------------------------------------------ geometric checks on the mesh
    probes = probe_mesh(mesh, pl, plan, z_rear, z_front)
    clear = clearance_3d(pl, plan, z_rear, z_front, T)
    lap("probes")
    sheet_doc = make_sheet(pl, layout, plan)
    (out / "wire_sheet.json").write_text(json.dumps(sheet_doc, indent=1))
    lab = labels_report(pl, plan, sheet_doc)
    (out / "labels.json").write_text(json.dumps(lab, indent=1))
    from . import wiring_drawing
    wiring_drawing.draw_all(pl, plan, sheet_doc, lab, out, log=log)
    lap("sheet")
    if step_job is not None:
        info.update(_finish_step(step_job, log))
        lap("step")
    if previews:
        ok = False
        try:
            from . import render_scene
            ok = render_scene.finish(blender, log=log)
        except Exception as e:
            log(f"blender preview failed: {type(e).__name__}: {e}")
        if not ok:
            try:
                from . import render3d
                render3d.previews(out, centre_z=(z_rear + z_front) / 2, size=(1400, 1400))      # slow software renderer: only when Blender is missing or failed
            except Exception as e:
                log(f"preview images skipped: {type(e).__name__}: {e}")
        lap("previews")
    cj = {"z_rear": z_rear, "z_front": z_front, "thickness_mm": T, "radius_mm": pl["radius"], "volume_mm3": round(vol, 1), "mass_g": round(vol / 1000.0 * PETG_G_CM3, 2),
          "triangles": int(len(mesh.faces)), "watertight": bool(mesh.is_watertight), "features": {k: info[k] for k in ("labels", "labels_skipped", "n_ledge_blocks", "n_pegs", "n_posts")},
          "ledges_per_module": info["ledges"], "coordinates": "joint coordinates, mm, z along the axis; carrier.step/stl/glb, wires.glb and modules.glb need no transform",
          "print": {"face_up": "rear", "layer_mm": 0.16, "material": "PETG", "supports": "under the front-face ledges only (tree supports, touching the plate)",
                    "notes": ["Channels are open grooves on both faces, no bridging; the first layers are the front face with its encoder ledges, so use supports there.",
                              "Print a 30 mm test strip of both channel sizes first: wire must drop in with a little play, and the 0.45 mm walls must come out whole."]},
          "bbox": [list(map(float, mesh.bounds[0])), list(map(float, mesh.bounds[1]))], "seconds": tick,
          "step": {k: info[k] for k in ("step_valid", "step_solids", "step_volume_mm3", "step_seconds", "step_error") if k in info} | {"note": f"one extruded face per layer, {STEP_TOL_MM} mm chord tolerance, no engraved text (the STL and GLB have both)"}}
    (out / "carrier.json").write_text(json.dumps(cj, indent=1))
    lap("done")
    log(f"carrier stage body done in {time.time() - t0:.1f}s ({tick})")
    return {"info": info, "plan": plan, "mesh": mesh, "probes": probes, "sheet": sheet_doc, "carrier": cj, "clearance": clear, "labels": lab}


def _prism(shape, z0, z1):
    import numpy as np
    import manifold3d as m3
    parts = []
    for pg in CG._polys(shape):
        if pg.area < 1e-6:
            continue
        parts.append(m3.Manifold.extrude(m3.CrossSection(CG.rings_of(pg)), z1 - z0).translate((0.0, 0.0, z0)))
    return m3.Manifold.batch_boolean(parts, m3.OpType.Add) if parts else None


def _inter(a, b):
    if a is None or b is None:
        return 0.0
    return float((a ^ b).volume())


def clearance_3d(pl, plan, z_rear, z_front, T):
    """volumes (mm3) where two things that must not touch do: posts, ledges and pegs against the bodies of OTHER modules, the USB plug
    against everything on the rear face, and the tallest feature over a motor screw head. Done with solid booleans (manifold3d)."""
    import numpy as np
    from shapely.geometry import Polygon, Point
    res = {"module_pairs": [], "plug": [], "heads": {}}
    mods = [r for r in pl["modules"] if not r["bodyless"]]
    def body_prism(r):
        poly = Polygon(r["body"])
        if r["side"] == "rear":
            return _prism(poly, z_rear - r["standoff"] - r["height"], z_rear - r["standoff"])
        return _prism(poly, z_front + r["standoff"], z_front + r["standoff"] + r["height"])
    def item_prism(face, it):
        return _prism(it["shape"], z_rear - it["h"], z_rear) if face == "rear" else _prism(it["shape"], z_front, z_front + it["h"])
    bodies = {r["key"]: body_prism(r) for r in mods}
    items = {}
    for face in ("rear", "front"):
        for it in plan["ledges"][face]:
            items.setdefault((face, it["mod"]), []).append(item_prism(face, it))
    for r in mods:
        for (face, owner), lst in items.items():
            if owner == r["key"] or face != r["side"]:
                continue
            v = sum(_inter(x, bodies[r["key"]]) for x in lst)
            if v > 0:
                res["module_pairs"].append({"item_of": owner, "body_of": r["key"], "mm3": round(v, 3)})
    # the plug: 6.65 mm of 8.3 x 2.5 mm metal, then an 11 x 6.5 mm grip, along the USB direction from the tip
    for r in mods:
        if not r.get("usb"):
            continue
        tip = r["usb"]["tip"]; c = r["usb"]["centre"]
        d = np.array([tip[0] - c[0], tip[1] - c[1]]); d /= np.linalg.norm(d)
        zc = z_rear - r["standoff"] - 1.2 - 1.62
        plug = []
        for (s0, s1, w), h in ((PL.PLUG_METAL, 2.5), (PL.PLUG_GRIP, 6.5)):
            poly = Polygon(PL.corridor_polygons(tip, tuple(d))[0 if h == 2.5 else 1].exterior.coords)
            plug.append(_prism(poly, zc - h / 2, zc + h / 2))
        pl_solid = plug[0] + plug[1]
        hits = []
        for k, b in bodies.items():
            if k == r["key"]:
                continue
            v = _inter(pl_solid, b)
            if v > 0:
                hits.append({"against": k, "mm3": round(v, 3)})
        for (face, owner), lst in items.items():
            if face != "rear":
                continue
            v = sum(_inter(pl_solid, x) for x in lst)
            if v > 0:
                hits.append({"against": f"carrier features of {owner}", "mm3": round(v, 3)})
        # screw keepouts (the housing's circuit posts): the plug's footprint must not reach them
        gap = min([PL.corridor_polygons(tip, tuple(d))[1].distance(Point(k["x"], k["y"])) - k["r"] for k in pl["screws"]] or [99.0])
        res["plug"].append({"module": r["key"], "hits": hits, "mm3": round(sum(h["mm3"] for h in hits), 3), "gap_to_posts_mm": round(gap, 2),
                            "dir": [round(float(d[0]), 3), round(float(d[1]), 3)], "z_axis": round(zc, 2)})
    # screw heads in front of the carrier: the tallest thing standing over one
    top, what = 0.0, ""
    for h in pl.get("screw_heads", []):
        disc = Point(h["x"], h["y"]).buffer(h["r"])
        for it in plan["ledges"]["front"]:
            if it["shape"].intersects(disc) and it["h"] > top:
                top, what = it["h"], f"{it['kind']} of {it['mod']}"
        for r in mods:
            if r["side"] == "front" and Polygon(r["body"]).intersects(disc) and r["standoff"] + r["height"] > top:
                top, what = r["standoff"] + r["height"], f"body of {r['key']}"
    res["heads"] = {"tallest_mm": round(top, 2), "what": what, "free_mm": pl.get("head_free_mm"), "n": len(pl.get("screw_heads", []))}
    return res


def labels_report(pl, plan, sheet_doc):
    """every pin that is soldered: where a person finds its name. engraved on the carrier face where it is soldered, and always in the wiring sheet drawing"""
    from .carrier_geom import pin_caption
    engraved = {}
    for f in ("front", "rear"):
        for lb in plan["labels"][f]:
            if lb["pin"]:
                engraved.setdefault((lb["mod"], lb["pin"]), []).append(f)
    pieces = {}
    for pc in sheet_doc["pieces"]:
        for s in pc.get("solder_at", []):
            pieces.setdefault(s, []).append(pc["piece"])
    pins = []
    for r in pl["modules"]:
        for p in r["pads"]:
            key = f"{r['key']}.{p['pin']}"
            faces = ["front", "rear"] if r["bodyless"] else [p["layers"]]
            pins.append({"id": key, "ref": r["ref"], "part": r["name"], "name_on_part": p["pin"], "function": p["label"], "caption": f"{r['ref']} {pin_caption(r, p)}",
                         "net": p["net"], "soldered_on": faces, "wire_pieces": pieces.get(key, []), "xy": [round(p["x"], 2), round(p["y"], 2)],
                         "engraved_on": engraved.get((r["key"], p["pin"]), []), "in_drawing": True,
                         "name_source": "built-in lead pad: no part, named in the drawing and the wire sheet only" if r["builtin"] else "silkscreen of the part (library pin name; function in brackets when it differs)"})
    n_eng = sum(1 for p in pins if p["engraved_on"])
    return {"pins": pins, "totals": {"soldered_pins": len(pins), "engraved_on_carrier": n_eng, "drawing_only": len(pins) - n_eng, "in_drawing": len(pins)},
            "not_engraved": [p["id"] for p in pins if not p["engraved_on"]], "left_out_reason": "no free space for a 1.6 mm bold label beside the pocket on that face"}


def probe_mesh(mesh, pl, plan, z_rear, z_front):
    """points that must be empty (wires, pin holes, pockets) or solid (walls between channels) and the share that really are"""
    res = {}
    pts = []
    for w in pl["wires"]:
        d = 1.1 if w["w"] > 0.6 else 0.8
        z = (z_rear + d - w["w"] / 2) if w["side"] == "rear" else (z_front - d + w["w"] / 2)
        path = w["path"]
        for a, b in zip(path, path[1:]):
            n = max(1, int(math.dist(a, b) / 1.5))
            for k in range(n + 1):
                t = k / n
                pts.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, z))
    wire_pts = np.array(pts)
    hole_pts = []
    for r in pl["modules"]:
        for p in r["pads"]:
            for z in np.linspace(z_rear + 0.1, z_front - 0.1, 6):
                hole_pts.append((p["x"], p["y"], z))
    for h in pl["through_holes"]:
        for z in np.linspace(z_rear + 0.1, z_front - 0.1, 6):
            hole_pts.append((h["x"], h["y"], z))
    for s in pl["screws"]:
        for z in np.linspace(z_rear + 0.1, z_front - 0.1, 6):
            hole_pts.append((s["x"], s["y"], z))
    hole_pts = np.array(hole_pts)
    # wall probes: midpoint of the closest approach of two channels of different nets on one face, at half the shallower depth
    shapes = {}
    for w in pl["wires"]:
        shapes.setdefault(w["side"], []).append((w["net"], LineString(w["path"]).buffer(w["chan"] / 2), 1.1 if w["w"] > 0.6 else 0.8))
    wall_pts = []
    for face, items in shapes.items():
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i], items[j]
                if a[0] == b[0] or a[1].distance(b[1]) > 1.0:
                    continue
                p1, p2 = nearest_points(a[1], b[1])
                mx, my = (p1.x + p2.x) / 2, (p1.y + p2.y) / 2
                dd = min(a[2], b[2]) / 2
                wall_pts.append((mx, my, (z_rear + dd) if face == "rear" else (z_front - dd)))
    wall_pts = np.array(wall_pts) if wall_pts else np.zeros((0, 3))
    for name, P in (("wire", wire_pts), ("hole", hole_pts)):
        if len(P) == 0:
            res[name] = {"n": 0, "inside": 0}
            continue
        inside = mesh.contains(P)
        res[name] = {"n": int(len(P)), "inside": int(inside.sum())}
    # walls: cast a ray across the closest approach of two channels at half depth and measure the plastic it crosses
    chords = []
    for face, items in shapes.items():
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i], items[j]
                if a[0] == b[0] or a[1].distance(b[1]) > 1.0:
                    continue
                p1, p2 = nearest_points(a[1], b[1])
                dd = min(a[2], b[2]) / 2
                z = (z_rear + dd) if face == "rear" else (z_front - dd)
                v = np.array([p2.x - p1.x, p2.y - p1.y, 0.0]); L = np.linalg.norm(v)
                if L < 1e-6:
                    continue
                v /= L
                o = np.array([p1.x, p1.y, z]) - v * 0.25
                hits, _, _ = mesh.ray.intersects_location([o], [v], multiple_hits=True)
                if len(hits) == 0:
                    continue
                t = np.sort(np.dot(hits - o, v))
                if len(t) >= 2 and abs(t[0] - 0.25) < 0.05:
                    chords.append(float(t[1] - t[0]))
    res["wall"] = {"n": len(chords), "min_mm": min(chords) if chords else None, "mean_mm": float(np.mean(chords)) if chords else None}
    return res


# ---------------------------------------------------------------------------------------------------------------------
def make_sheet(pl, layout, plan):
    wires = pl["wires"]
    mods = {r["key"]: r for r in pl["modules"]}
    pad = {}
    for r in pl["modules"]:
        for p in r["pads"]:
            pad[f"{r['key']}.{p['pin']}"] = (r, p)
    kinds = {}
    pieces_raw = sheet.build_pieces(wires)
    # nets: kind lookup
    net_kind = {"VM": "power", "PGND": "ground", "GND": "ground", "M1": "phase", "M2": "phase", "M3": "phase", "5V": "power", "5V_REG": "power", "3V3": "power"}
    nets_titles = {}
    adj = {}
    for w in wires:
        adj.setdefault((w["net"], w["a"]), []).append(w["b"]); adj.setdefault((w["net"], w["b"]), []).append(w["a"])

    def nearest_pin(net, node):
        if node in pad:
            return node
        seen, q = {node}, [node]
        while q:
            n = q.pop(0)
            for m in adj.get((net, n), []):
                if m in pad:
                    return m
                if m not in seen:
                    seen.add(m); q.append(m)
        return None

    def human(pin):
        r, p = pad[pin]
        return f"{p['label']} on the {r['title'].lower()} ({r['ref']})"

    records = []
    for idx, (net, chain) in enumerate(pieces_raw, 1):
        pts, faces, cut, nodes = sheet.piece_record(net, chain)
        lead = 3.0 if not nodes[0].startswith("H") else 0.0
        tail_end = 3.0 if not nodes[-1].startswith("H") else 0.0
        w0 = chain[0][0]
        geom = {f: LineString([p for p, fc in zip(pts, faces) if fc == f] if len([1 for fc in faces if fc == f]) > 1 else [pts[0], pts[0]]) for f in set(faces)}
        through = [n for n in nodes[1:-1]]
        ends_junction = [n for n in (nodes[0], nodes[-1]) if n.startswith("J")]
        a_pin = nearest_pin(net, nodes[0]); b_pin = nearest_pin(net, nodes[-1])
        face_label = ">".join(dict.fromkeys(faces))
        rec = {"piece": f"P{idx:02d}", "wire_ids": [w["id"] for w, _ in chain], "net": net, "diameter_mm": w0["w"], "cut_mm": round(cut, 1),
               "faces": sorted(set(faces)), "face": face_label, "kind": net_kind.get(net, "signal"),
               "from": {"node": nodes[0], "pin": a_pin, "text": human(a_pin) if a_pin else nodes[0]},
               "to": {"node": nodes[-1], "pin": b_pin, "text": human(b_pin) if b_pin else nodes[-1]},
               "solder_at": [n for n in nodes if n in pad], "through_nodes": through, "ends_on_junction": ends_junction, "_geom": geom,
               "path": [{"x": round(p[0], 2), "y": round(p[1], 2), "face": f} for p, f in zip(pts, faces)]}
        rec["bends"] = sheet.bends(pts, faces, lead)
        records.append(rec)
    sheet.adjacent_nets(records, wires)
    ordered = sheet.fitting_order(records)
    # pad lookup for "no beep" partners: pin of the near net that is closest to the piece
    all_pins_by_net = {}
    for k, (r, p) in pad.items():
        all_pins_by_net.setdefault(p["net"], []).append((k, (p["x"], p["y"])))
    out = []
    for n, r in enumerate(ordered, 1):
        r["step"] = n
        g = unary_union([v for v in r["_geom"].values()])
        beep = []
        if r["from"]["pin"] and r["to"]["pin"] and r["from"]["pin"] != r["to"]["pin"] and not any(x.startswith("H") for x in (r["from"]["node"], r["to"]["node"])):
            beep.append([r["from"]["pin"], r["to"]["pin"]])
        elif r["from"]["pin"] and r["to"]["node"].startswith("H"):
            beep.append([r["from"]["pin"], f"through-hole {r['to']['node']} (touch the wire where it comes out of the hole)"])
        elif r["to"]["pin"] and r["from"]["node"].startswith("H"):
            beep.append([r["to"]["pin"], f"through-hole {r['from']['node']} (touch the wire where it comes out of the hole)"])
        nob = []
        for other in r["near_nets"][:4]:
            cand = min(all_pins_by_net.get(other, []), key=lambda kp: g.distance(Point(kp[1])), default=None)
            mine = r["from"]["pin"] or r["to"]["pin"]
            if cand and mine:
                nob.append([mine, cand[0]])
        r["check_after"] = {"beep": beep, "no_beep": nob}
        r["notes"] = piece_notes(r)
        r.pop("through_nodes"); r.pop("ends_on_junction"); r.pop("_geom")
        out.append(r)
    nets = sorted({r["net"] for r in out})
    nets_pins = {}
    for k, (r, p) in pad.items():
        nets_pins.setdefault(p["net"], []).append(k)
    doc = {"unit": "mm", "wire": "bare tinned copper", "solder_tail_mm": 3.0,
           "phases": [
               {"id": "A", "title": "Rear-face modules and front-face wires", "face_up": "front",
                "text": "Push every rear-face module's pins through from the rear (header pins 6 mm below the board, 1.2 mm standoff). Turn the carrier front side up. Lay the front-face wires "
                        "in the order below, thick first, soldering at each pin tail and junction. Wires marked front>rear go through their hole and the long end is left sticking out of the rear."},
               {"id": "B", "title": "Angle sensor board", "face_up": "front",
                "text": "Push the angle sensor board's pins through the front face (standoff on its ledges), solder them on the rear."},
               {"id": "C", "title": "Rear-face wires", "face_up": "rear",
                "text": "Turn the carrier over. Bend each wire end that came through a hole into its rear channel and solder it at the angle sensor's pins."}],
           "pieces": out,
           "final_continuity": {
               "beep": [[pins[0], q] for net, pins in nets_pins.items() for q in pins[1:]],
               "no_beep_pairs_of_nets": [[a, b] for i, a in enumerate(sorted(nets_pins)) for b in sorted(nets_pins)[i + 1:] if {a, b} != {"PGND", "GND"}],
               "note": "PGND and GND are two nets on the carrier but one ground on the driver board: driver.PGND to driver.GND1 must beep through the driver board. "
                       "If it does not, solder a short wire between them and tell the designer."},
           "totals": {"pieces": len(out), "cut_mm_total": round(sum(x["cut_mm"] for x in out), 1),
                      "by_diameter_mm": {f"{d}": round(sum(x["cut_mm"] for x in out if x["diameter_mm"] == d), 1) for d in sorted({x["diameter_mm"] for x in out})}}}
    return doc


def piece_notes(r):
    n = []
    if "front" in r["faces"] and "rear" in r["faces"]:
        n.append("Goes through a hole: pass the end through, leave 15 mm out of the rear and finish it in phase C.")
    if r["diameter_mm"] > 0.6:
        n.append("0.8 mm wire: pre-bend it on a flat surface before pressing it into the 1.0 mm channel.")
    if r["near_nets"]:
        n.append("Closest to: " + ", ".join(r["near_nets"][:4]) + ". Check these for a solder bridge.")
    return n
