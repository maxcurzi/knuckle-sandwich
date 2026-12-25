"""Stage `mechanics`: the whole joint as solids, checked numerically.

Reads   size/sizing.json, layout/stack.json (every dimension), electronics/electronics.json (module places), carrier/carrier.stl.
Writes  assembly.json, assembly.glb (one node per part id, mm, z = joint axis), assembly.step, parts/*.step, parts/*.stl, mechanics.json
        (kinematics, masses, inertias, backlash, transmission error, interference, walls, assembly order), checks.json, entities.json.
Parts are built in parallel processes and cached per part (knuckle/recipes/joint/mech/build.py).
"""
from __future__ import annotations
import json, math, shutil, time
from pathlib import Path
import numpy as np

from .. import graph
from ..mech import assembly as A, build as B, drawing, hardware as H, verify as V
from knuckle.kit import mesh as M
from ..mech.shapes import flange_screw_xy, main_screw, pol, vent_angles, vent_span, vent_zones
from ..mech.spec import G, place_magnet
from knuckle.schema import Check, Entity, Part
from .layout import rate, upstream_ids

RHO = dict(steel=7.85, brass=8.5, magnet=7.5, module=1.6, wire=4.0, aluminium=2.68)     # g/cm3
LINE = 0.42                                                         # extrusion width, mm

# what each part rests on, for the knock-on view (planetary and cycloidal names never clash)
P_ = lambda *a: [f"param:{x}" for x in a]
GEAR = P_("reducer.module", "reducer.face_mm", "reducer.pa_deg", "reducer.helix_deg", "reducer.clearance_mm", "material.gears", "gears.root_fillet_mm")
CYC = P_("reducer.R_mm", "reducer.N", "reducer.Rr_mm", "reducer.E", "reducer.disc_mm", "reducer.clearance_mm", "material.gears")
DEPS = {
    "rear_cap": P_("housing.od_mm", "housing.wall_mm", "bay.rear_height_mm", "material.housing") + ["part:mount"],
    "mount": P_("motor", "housing.od_mm", "bay.front_height_mm", "mount.heat_ring_mm", "material.housing") + ["part:motor"],
    "heat_ring": P_("mount.heat_ring_mm", "motor", "housing.od_mm", "i_cont") + ["part:motor"], "wire_grommet": ["part:heat_ring", "part:motor_leads"],
    "housing": P_("motor", "housing.od_mm", "housing.vent_mm", "bearing.output", "fit.bearing_seat_mm", "material.housing") + ["part:bearing_rear", "part:motor"],
    "ring_rear": GEAR + P_("reducer.zr", "housing.od_mm"), "ring_front": GEAR + P_("reducer.zr", "housing.od_mm"), "sun": GEAR + P_("reducer.zs", "motor"), "planet": GEAR + P_("reducer.zp", "bearing.planet"),
    "planet_carrier": P_("reducer.n_planets", "bearing.output", "carrier.front_plate_mm", "output.bolt_circle_mm", "material.gears") + ["part:output_pins"],
    "planet_carrier_rear": P_("reducer.n_planets", "bearing.output", "carrier.rear_plate_mm", "material.gears") + ["part:output_pins", "part:motor"],
    "ring": CYC + P_("housing.od_mm"), "disc": CYC + ["part:eccentric_shaft"], "eccentric_shaft": P_("reducer.E", "bearing.eccentric", "motor", "material.gears"), "eccentric_sleeve": P_("reducer.E", "bearing.eccentric"),
    "pin_plate_front": P_("reducer.n_pins", "reducer.pin_R_mm", "bearing.output", "output.bolt_circle_mm", "material.gears"), "pin_plate_rear": P_("reducer.n_pins", "reducer.pin_R_mm", "bearing.output", "material.gears"),
    "sensor_gear": P_("encoder.out_ratio", "reducer.ratio"), "pinion": P_("encoder.out_ratio", "encoder.air_gap_mm") + ["part:bearing_pinion", "part:magnet_output"],
    "front_housing": P_("bearing.output", "housing.od_mm", "fit.bearing_seat_mm", "encoder.out_chip_height_mm", "material.housing") + ["part:bearing_front", "part:output_sensor"],
    "face_plate": P_("housing.od_mm", "bearing.output", "material.housing") + ["part:output_sensor"], "hub_cap": P_("output.bolt_circle_mm"), "preload_shim": P_("output.preload_shim_mm", "bearing.output"),
    "magnet_cup": P_("magnet.rear_shaft_mm", "encoder.motor_chip_height_mm", "encoder.air_gap_mm", "bay.front_height_mm") + ["part:magnet_motor"],
    "motor_stator": P_("motor"), "motor_bell": P_("motor"), "motor_leads": P_("motor"), "bearing_rear": P_("bearing.output"), "bearing_front": P_("bearing.output"), "bearing_pinion": P_("encoder.out_ratio"),
    "sensor_board": ["req:output_encoder"], "sensor_cable": ["part:output_sensor"], "planet_bearings": P_("bearing.planet"), "disc_bearing": P_("bearing.eccentric"), "rollers": P_("bearing.roller"),
    "output_pins": P_("reducer.face_mm", "bearing.planet"), "test_arm": ["req:arm_length_m", "req:payload_kg"] + P_("output.bolt_circle_mm", "rig.arm_thickness_mm"), "payload_cup": ["req:payload_kg"] + P_("rig.ballast_density_g_cm3"),
    "payload_lid": ["part:payload_cup"], "bench_stand": P_("housing.od_mm"), "screws_main": P_("reducer.face_mm", "stack.front_housing"), "standoffs": P_("bay.rear_height_mm"),
}


def printed_mass(volume, area, rho, pr):
    """Shell plus infill. An estimate: the print stage reports the sliced weight."""
    fill = 1.0 if pr.get("infill") == "solid" else float(str(pr.get("infill", "25%")).strip("%")) / 100
    shell = min(volume, area * min(pr.get("walls", 4) * LINE, 1.7) * 0.92)
    return rho * (shell + fill * (volume - shell)) / 1000


@graph.stage("mechanics", deps=("size", "layout", "electronics", "carrier"), uses=("requirements",),
             files=("knuckle/recipes/joint/mech/[!r]*.py", "knuckle/kit/mesh.py", "knuckle/recipes/joint/stages/layout.py", "library/*.json", "knuckle/schema.py"), version="1")
def mechanics_stage(ctx):
    t0 = time.time(); req = ctx.intent.requirements
    dp, g = ctx.load("size/sizing.json"), G(ctx.load("layout/stack.json"))
    lib_m, lib_b, lib_mod, mats = H.lib("motors"), H.lib("bearings"), H.lib("modules"), H.lib("materials")
    el = ctx.load("electronics/electronics.json")
    mods = [m for m in el["modules"] if m["library_id"] in lib_mod]     # wire pads have no body
    g["cap_openings"], g["wall_openings"] = A.openings(mods, lib_mod, g)
    placed = {m["id"]: m for m in (load_optional(ctx, "electronics/placement.json") or {}).get("modules", [])}      # standoffs, if electronics publishes them
    off = {m["library_id"]: float(placed.get(m["id"], {}).get("standoff", 1.2)) for m in mods}
    for m in mods:                                                  # the magnet follows the sensor board that is really there
        if lib_mod[m["library_id"]]["role"] == "motor_encoder":
            place_magnet(g, off[m["library_id"]] + float(placed.get(m["id"], {}).get("height", lib_mod[m["library_id"]]["size_mm"][2])))
    g["harness_xy"] = next(([m["x"], m["y"]] for m in el["modules"] if m["library_id"].startswith("harness")), None)
    rows = A.rows(g, dp)
    parts_dir = ctx.out / "parts"; parts_dir.mkdir(parents=True, exist_ok=True)
    clock = {}

    with B.pool(6) as ex:
        # ------------------------------------------------ build
        names = sorted(dict.fromkeys([r["builder"] for r in rows] + [r["one"] for r in rows if r["one"]]), key=lambda n: (n not in B.TOOTHED, n not in ("motor_bell", "housing", "mount", "planet_carrier")))
        fut = {n: ex.submit(B.build_part, n, dict(g)) for n in names}
        mfut = {m["library_id"]: ex.submit(B.build_part, "module", {}, dict(library_id=m["library_id"], data=lib_mod[m["library_id"]], h_off=off[m["library_id"]])) for m in mods}
        res, done = {}, 0
        for n, f in fut.items():
            res[n] = f.result(); done += 1
            if done % 12 == 0:
                ctx.log(f"mechanics: {done} of {len(names)} parts ready")
        mres = {k: f.result() for k, f in mfut.items()}
        clock["parts_s"] = round(time.time() - t0, 2)
        cached = sum(r[2] for r in res.values())
        ctx.log(f"mechanics: {len(names)} different parts, {cached} unchanged, {clock['parts_s']} s")
        bad = [n for n, r in res.items() if not r[1]["valid"]]
        if bad:                                                     # nothing measured on a broken solid would mean anything
            raise RuntimeError("these parts did not come out as closed solids: " + ", ".join(f"part:{stem(b)}" for b in bad) + ". A dimension change made two faces touch; try a slightly different value.")
        items = [dict(id=r["id"], folder=res[r["builder"]][0], T=np.array(r["transform"]).tolist(), role=r["role"], index=r["index"], pressed=r["pressed"], builder=r["builder"], kind=r["kind"], rig=r["rig"]) for r in rows]
        for m in mods:
            items.append(dict(id=m["id"], folder=mres[m["library_id"]][0], T=A.module_matrix(m, g).tolist(), role="fixed", index=0, pressed=[], builder="module", kind="module", rig=False))
        cc = carrier_part(ctx, g)
        if cc:
            items.append(cc["item"])

        # ------------------------------------------------ measure, all in parallel
        t1 = time.time(); k = V.kin(g)
        rigid = [i for i in items if i["kind"] != "wire"]               # soft wires bend out of the way
        turn = 2 * math.pi * g["ratio"]
        qs = [turn * ((0.6180339887 * i) % 1.0) for i in range(12)]     # golden-ratio steps: no pose repeats a tooth position
        F = dict(static=ex.submit(V.task_static, rigid), poses=[ex.submit(V.task_pose, rigid, k, q) for q in qs],
                 mesh=ex.submit(V.task_mesh_planetary if g["kind"] == "planetary" else V.task_mesh_cycloid, dict(g)))
        pairs = [("sun-planet", "part:sun", "part:planet_1"), ("planet-ring rear", "part:planet_1", "part:ring_rear"), ("planet-ring front", "part:planet_1", "part:ring_front"),
                 ("planet-planet", "part:planet_1", "part:planet_2")] if g["kind"] == "planetary" else \
            [("disc 1-ring", "part:disc_1", "part:ring"), ("disc 2-ring", "part:disc_2", "part:ring"), ("disc 1-rollers", "part:disc_1", "part:rollers"), ("disc 1-disc 2", "part:disc_1", "part:disc_2")]
        pairs += [("sensor gear-pinion", "part:sensor_gear", "part:pinion"), ("motor bell-carrier plate", "part:motor_bell", "part:planet_carrier_rear" if g["kind"] == "planetary" else "part:pin_plate_rear")]
        F["gap"] = ex.submit(V.task_gap, items, k, pairs, qs[:6])
        F["insert"] = [ex.submit(V.task_insert, items, k, *a) for a in insertions(g, items)]
        F["access"] = [ex.submit(V.task_access, items, k, *a) for a in accesses(g, items)]
        fixed_ids = [i["id"] for i in items if i["role"] == "fixed" and i["kind"] != "wire"]
        F["plug"] = [ex.submit(V.task_plug, items, k, o["id"], o["dx"] + (o["reach"]) * math.cos(o["a"]), o["dy"] + (o["reach"]) * math.sin(o["a"]), o["z"], o["a"], [i for i in fixed_ids if i != o["id"]], -(g["Ro"] + g["stand_h"]))
                     for o in g["wall_openings"]]
        F["heat"] = ex.submit(V.task_heat, items, dict(g))
        F["mass"] = {n: ex.submit(V.task_mass, res[n][0], 1.0) for n in names}
        F["mmass"] = {n: ex.submit(V.task_mass, r[0], 1.0) for n, r in mres.items()}
        printed = [n for n in names if any(n in (r["builder"] if not r["one"] else "", r["one"]) and r["kind"] == "printed" for r in rows)]
        F["wall"] = {n: ex.submit(V.task_wall, res[n][0], tooth_zone(n, g)) for n in printed}
        F["step"] = ex.submit(B.assembly_step, [(r["id"], res[r["builder"]][0], np.array(r["transform"]).tolist()) for r in rows], str(ctx.out / "assembly.step"))

        # ------------------------------------------------ files while the workers measure
        nodes, meshes, tris = [], {}, 0
        for r in rows:
            folder, meta, _ = res[r["builder"]]
            if r["builder"] not in meshes:
                meshes[r["builder"]] = [(p, n, f, c) for (p, n, f), c in zip(B.load_view(folder), meta["colours"])]
            nodes.append((r["id"], r["builder"], r["transform"], dict(id=r["id"], role=r["role"], index=r["index"])))
        for m in mods:
            key = "module-" + m["library_id"]
            if key not in meshes:
                folder, meta, _ = mres[m["library_id"]]
                meshes[key] = [(p, n, f, c) for (p, n, f), c in zip(B.load_view(folder), meta["colours"])]
            nodes.append((m["id"], key, A.module_matrix(m, g), dict(id=m["id"], role="fixed", index=0)))
        if cc:
            meshes["carrier"] = [(*cc["view"], "carrier")]; nodes.append(("part:carrier", "carrier", cc["item"]["T"], dict(id="part:carrier", role="fixed", index=0)))
        M.write_glb(ctx.out / "assembly.glb", nodes, meshes, dict(units="mm", axis="z", origin="rear face of the joint, on the axis"))
        tris = sum(len(f) for ps in meshes.values() for _, _, f, _ in ps)
        soft_parts = {r["builder"] for r in rows if r["kind"] == "wire"}
        for n in names:
            if n in soft_parts:
                continue                                            # wires bend: nobody mills or prints them
            shutil.copyfile(Path(res[n][0]) / "part.step", parts_dir / f"{stem(n)}.step")
            v, f = merged(res[n][0]); M.write_stl(parts_dir / f"{stem(n)}.stl", v, f)
        if g["hr"]:
            drawing.heat_ring_files(g, parts_dir)
        mass_u = {n: f.result() for n, f in F["mass"].items()}; mmass_u = {n: f.result() for n, f in F["mmass"].items()}
        static, poses = F["static"].result(), [f.result() for f in F["poses"]]
        mesh, gaps, heat = F["mesh"].result(), F["gap"].result(), F["heat"].result()
        ins, acc = [f.result() for f in F["insert"]], [f.result() for f in F["access"]]
        plugs = [f.result() for f in F["plug"]]
        walls = {n: f.result() for n, f in F["wall"].items()}
        clock["verify_s"] = round(time.time() - t1, 2)
        F["step"].result(); clock["assembly_step_s"] = round(time.time() - t1, 2)

    # ------------------------------------------------------------ masses, inertias, parts
    layer = explode_offsets(g, rows, res, mods, lib_mod)
    parts, I_ = [], dict(rotor=0.0, output=0.0, arm=0.0); arm_m = arm_mr = 0.0
    motor = lib_m[dp["motor"]]
    for r in rows:
        u = mass_u[r["builder"]]; kind, lid = r["kind"], r["library_id"]
        if kind == "printed":
            m = printed_mass(u["volume"], u["area"], mats[r["material"]]["density"], r["print"])
        elif lid == dp["motor"]:
            m = motor["mass_g"]
        elif lid == "comes-with-motor":
            m = 0.0                                                 # counted in part:motor
        elif lid in lib_b:
            m = lib_b[lid]["mass_g"] * r["qty"]
        elif lid in lib_mod:
            m = u["volume"] * RHO["module"] / 1000
        elif lid == "heat-ring":
            m = u["volume"] * RHO["aluminium"] / 1000
        elif lid == "magnet":
            m = u["volume"] * RHO["magnet"] / 1000
        else:
            m = u["volume"] * (RHO["brass"] if "insert" in r["id"] or "standoff" in r["id"] else RHO["wire"] if kind == "wire" else RHO["steel"]) / 1000
        own = np.array(u["I"])[2, 2] * 1e12 / u["volume"] if u["volume"] else 0.0      # radius of gyration squared about the local axis, mm2
        T = np.array(r["transform"]); d2 = float(T[0, 3] ** 2 + T[1, 3] ** 2)
        J = m * own * 1e-9                                          # g mm2 -> kg m2
        if r["rig"]:
            if r["role"] == "output":
                if r["builder"] in ("test_arm", "screws_arm"):
                    I_["arm"] += J; arm_m += m; arm_mr += m * float(np.hypot(*u["centroid"][:2]))
        elif r["role"] == "motor":
            I_["rotor"] += J
        elif r["role"] == "output":
            I_["output"] += J
        elif r["role"] == "planet":
            I_["output"] += m * d2 * 1e-9 + J * ((g["zr"] - g["zp"]) / g["zp"]) ** 2
        elif r["role"] == "disc":
            I_["output"] += J; I_["rotor"] += m * g["E"] ** 2 * 1e-9
        elif r["role"] == "encoder_gear":
            I_["output"] += J * g["e_ratio"] ** 2
        fn = stem(r["one"] or r["builder"])                           # files hold one piece where several are printed
        files = dict(glb=r["id"]) if kind == "wire" else dict(step=f"parts/{fn}.step", stl=f"parts/{fn}.stl", glb=r["id"])
        if r["builder"] == "heat_ring":
            files.update(dxf="parts/heat_ring.dxf", drawing="parts/heat_ring.pdf", drawing_svg="parts/heat_ring.svg")
        parts.append(Part(id=r["id"], name=r["name"], kind=kind, role=r["role"], index=r["index"], qty=r["qty"], material=r["material"], mass_g=round(m, 2), files=files,
                          transform=[round(float(x), 6) for x in T.reshape(-1)], explode=layer(r), print=r["print"], library_id=lid))
    for m in mods:
        u = mmass_u[m["library_id"]]; d = lib_mod[m["library_id"]]
        parts.append(Part(id=m["id"], name=d["name"], kind="module", mass_g=round(u["volume"] * RHO["module"] / 1000, 2), files=dict(glb=m["id"]), transform=[round(float(x), 6) for x in A.module_matrix(m, g).reshape(-1)],
                          explode=layer(dict(builder="modules_" + m["side"], index=0, rig=False)), library_id=m["library_id"]))
    if cc:
        mc = printed_mass(cc["volume"], cc["area"], mats[dp["material_carrier"]]["density"], dict(walls=3, infill="solid"))
        shutil.copyfile(cc["stl"], parts_dir / "carrier.stl")      # its STEP (40 MB of wire channels) stays in the carrier stage
        parts.append(Part(id="part:carrier", name="Circuit carrier", kind="printed", material=dp["material_carrier"], mass_g=round(mc, 2), files=dict(glb="part:carrier", stl="parts/carrier.stl"),
                          transform=[round(float(x), 6) for x in np.array(cc["item"]["T"]).reshape(-1)], explode=layer(dict(builder="carrier", index=0, rig=False)), print=dict(walls=3, infill="solid", layer_height=0.16)))
    rig = {r["id"] for r in rows if r["rig"]}
    joint = [p for p in parts if p.id not in rig]
    total = sum(p.mass_g for p in joint)
    ctx.dump("assembly.json", dict(parts=[p.model_dump(mode="json") for p in parts]))

    # ------------------------------------------------------------ results
    clash = {}
    for a, b, v, ok in static + [x for p in poses for x in p]:
        key = (a, b, ok); clash[key] = max(clash.get(key, 0.0), v)
    real = {f"{a} / {b}": round(v, 4) for (a, b, ok), v in clash.items() if not ok and v > V.EPS}
    press = {f"{a} / {b}": round(v, 2) for (a, b, ok), v in clash.items() if ok}
    soft = [dict(ids=[a, b], volume_mm3=round(v, 5)) for (a, b, ok), v in clash.items() if not ok and v <= V.EPS]
    tilt = tilting(g, dp, mats, req, arm_m, lib_b)
    size_glb = (ctx.out / "assembly.glb").stat().st_size / 1e6
    vent = vent_area(g)
    kinem = kinematics(g)
    order = A.order(g, mods)
    if not cc:
        for s in order:
            s["parts"] = [p for p in s["parts"] if p != "part:carrier"]; s["needs"] = [p for p in s["needs"] if p != "part:carrier"]
    mech = dict(
        kinematics=kinem, backlash_deg=round(mesh.get("play_deg", float("nan")), 4) if "play_deg" in mesh else None,
        backlash={k_: round(v_, 4) for k_, v_ in mesh.items() if k_.endswith("deg")}, transmission_error_arcmin=mesh.get("te_arcmin") and round(mesh["te_arcmin"], 3),
        mass_total_g=round(total, 1), mass_by_kind={k_: round(sum(p.mass_g for p in joint if p.kind == k_), 1) for k_ in ("printed", "bought", "module", "fastener", "wire")},
        inertia=dict(rotor_added_kgm2=I_["rotor"], rotor_total_kgm2=I_["rotor"] + motor["J_rotor"], output_kgm2=I_["output"], note="Output side at the output shaft: hub, plates, pins, sensor gear, planets (orbit and spin) or discs. Without arm and payload."),
        arm=dict(mass_kg=round(arm_m / 1000, 5), com_m=round(arm_mr / arm_m / 1000, 5) if arm_m else 0.0, inertia_kgm2=I_["arm"], length_m=req.arm_length_m, note="Test arm with its screws, about the joint axis. The payload cup, lid and filling are the payload."),
        payload=dict(cup_and_lid_g=round(sum(p.mass_g for p in parts if "payload" in p.id), 1), target_g=g["payload_g"], filling_g=round(g["payload_g"] - sum(p.mass_g for p in parts if "payload" in p.id), 1)),
        interference=dict(poses=len(qs), pairs_overlapping=real, press_fits_mm3=press, below_noise=soft, noise_mm3=V.EPS), min_gap_mm={k_: round(v_, 4) for k_, v_ in gaps.items()},
        insertion=[dict(name=n, worst_mm3=round(w[0], 4), between=[w[1], w[2]], at_mm=w[3]) for n, w in ins], access=[dict(name=n, blocked_mm3=round(w[0], 4), by=w[1]) for n, w in acc],
        plugs=[dict(name=n, blocked_mm3=round(w[0], 3), by=w[1]) for n, w in plugs],
        walls_mm={stem(n): dict(min=round(w[0], 3), at=w[1]) for n, w in walls.items()}, tilting=tilt, vent_area_mm2=round(vent), heat_path=heat_path(g, heat), assembly_order=order, hardware=H.EXTRA,
        size=dict(od_mm=2 * g["Ro"], over_lobe_mm=round(g["Ro"] + g["lobe"], 2), swept_od_mm=round(2 * math.hypot(g["lobe"] - 3, g["lobe_hw"] - 3) + 6, 2), length_mm=g["length"]),
        glb=dict(units="mm", axis="z is the joint axis, z = 0 at the rear face, output towards +z, x = 0 degrees, the test arm hangs towards -y at rest", nodes=len(nodes), triangles=int(tris), megabytes=round(size_glb, 2),
                 frame="node matrix = Part.transform; id, role and index are in node extras (three.js drops the colon from node names, so match on userData.id)"),
        features={"part:planet_carrier" if g["kind"] == "planetary" else "part:pin_plate_front": dict(pin_bore_r_mm=(g["pin_d"] + g["comp"]) / 2, pin_circle_r_mm=g["pin_R"], n_pins=g["n"], arm_bolt_bore_r_mm=g["r_ins3"], arm_bolt_circle_r_mm=g["r_obc"], n_arm_bolts=g["n_obc"], bearing_seat_r_mm=g["r_i"])},
        test_rig=sorted(rig))                                       # no timings in here: equal designs must give equal files
    ctx.dump("mechanics.json", mech)
    checks = make_checks(ctx, g, dp, req, mech, mesh, bad, total, walls, mats, size_glb, motor)
    ctx.dump("checks.json", [c.model_dump(mode="json") for c in checks])
    ents = make_entities(g, rows, parts, checks, mech, cc)
    live = {e.id for e in ents} | {p.id for p in parts} | upstream_ids(ctx)
    for e in ents:                                                  # no dead ends in the knock-on view
        e.depends_on = [d for d in e.depends_on if d in live or d.startswith("req:")]
    ctx.dump("entities.json", [e.model_dump(mode="json") for e in ents])
    B.prune()
    ctx.log(f"mechanics: {total:.0f} g, backlash {mech['backlash_deg']} deg, {len(real)} overlaps, {size_glb:.1f} MB model, {time.time() - t0:.1f} s (parts {clock['parts_s']}, checks {clock['verify_s']}, STEP {clock['assembly_step_s']})")


# ---------------------------------------------------------------- helpers
def load_optional(ctx, name):
    p = ctx.path(name)
    return json.loads(p.read_text()) if p.exists() else None


def stem(n):
    return {"motor_stator": "motor", "sensor_board": "output_sensor"}.get(n, n)


def merged(folder):
    V_, F_, n = [], [], 0
    for v, f in B.load_mesh(folder):
        V_.append(v); F_.append(f + n); n += len(v)
    return np.vstack(V_), np.vstack(F_)


def tooth_zone(n, g):
    """Cylindrical shells left out of the wall measurement: tooth tips are thin by design."""
    z = (g["z_gears0"] - 1, g["z_gears1"] + 1)
    if n in ("ring_rear", "ring_front"):
        return [(0, g["r_in"] + 0.4, *z)]
    if n == "sun":
        return [(g["zs"] * g["m"] / 2 - 1.3 * g["m"], 99, *z)]
    if n == "planet":
        return [(g["zp"] * g["m"] / 2 - 1.3 * g["m"], 99, *z)]
    if n == "sensor_gear":
        return [(g["e_zo"] / 2 - 1.3, 99, -99, 999)]
    if n == "pinion":
        return [(g["e_zp"] / 2 - 1.3, 99, g["z_en0"] - 1, g["z_en1"] + 0.01)]
    return None


def carrier_part(ctx, g):
    """The printed circuit board from the carrier stage. Its files are in joint coordinates; that is checked, not assumed."""
    p = ctx.path("carrier/carrier.stl")
    if not p.exists():
        return None
    import trimesh
    m = trimesh.load_mesh(p); v, f = M.weld(np.array(m.vertices, float), np.array(m.faces, np.int64))
    lo, hi = v[:, 2].min(), v[:, 2].max()
    if lo > g["z_board0"] + 0.05 or hi < g["z_board1"] - 0.05 or hi - lo > g["z_mount0"] - g["z_cap1"]:
        raise RuntimeError(f"carrier.stl spans z = {lo:.2f} to {hi:.2f} mm, but the circuit carrier belongs at {g['z_board0']:.2f} to {g['z_board1']:.2f} mm in joint coordinates")
    folder = B.STORE / "carrier" / ctx.inputs["carrier"].name; folder.mkdir(parents=True, exist_ok=True)
    np.savez(folder / "mesh.npz", v0=v, f0=f.astype(np.int32))
    vol, area, _, _ = M.mass_props(v, f); view = M.light(v, f, 0.05)
    return dict(item=dict(id="part:carrier", folder=str(folder), T=np.eye(4).tolist(), role="fixed", index=0, pressed=[], builder="carrier", kind="printed", rig=False), view=view, volume=vol, area=area,
                stl=p)


def explode_offsets(g, rows, res, mods, lib_mod, gap=7.0):
    """Offset of every part so that the layers stand clear of each other along the axis; the motor housing stays put."""
    key = lambda r: f"{r['builder']}:{r['index']}"
    ext = {}
    for r in rows:
        if r["rig"] or r["kind"] == "wire":                         # a cable runs through several layers: it travels with its board and sets no distance
            continue
        z0, z1 = res[r["builder"]][1]["bbox"][0][2], res[r["builder"]][1]["bbox"][1][2]; T = np.array(r["transform"])
        a, b = sorted((T[2, 2] * z0 + T[2, 3], T[2, 2] * z1 + T[2, 3]))
        for k in (r["builder"], key(r), "disc:%d" % r["index"] if r["builder"] == "disc_b" else r["builder"]):
            e = ext.get(k); ext[k] = (min(a, e[0]), max(b, e[1])) if e else (a, b)
    hm = max([lib_mod[m["library_id"]]["size_mm"][2] for m in mods if m["side"] == "rear" and lib_mod[m["library_id"]]["role"] != "bulk_cap"] + [10.0])
    ext["modules_rear"] = (g["z_board0"] - hm - 1.2, g["z_board0"]); ext["modules_front"] = (g["z_board1"], g["z_board1"] + g["chip_h"]); ext["carrier"] = (g["z_board0"], g["z_board1"])
    off, z = {}, None; ref = 0.0
    for lay in A.explode_layers(g):
        E = [ext[n] for n in lay if n in ext]
        if not E:
            continue
        a, b = min(e[0] for e in E), max(e[1] for e in E)
        d = 0.0 if z is None else z + gap - a
        for n in lay:
            off[n] = d
        if "housing" in lay:
            ref = d
        z = b + d
    rigz = z - g["z_out"] + 12

    def f(r):
        if r.get("rig"):
            if r["builder"] in ("bench_stand", "screws_stand"):
                return (0.0, -70.0 if r["builder"] == "bench_stand" else -95.0, 0.0)
            return (0.0, 0.0, round(rigz - ref + {"test_arm": 0, "screws_arm": 22, "inserts_payload": 30, "payload_cup": 30, "payload_lid": 48, "screws_payload": 62}.get(r["builder"], 0), 2))
        b = "disc" if r["builder"] == "disc_b" else r["builder"]
        return (0.0, 0.0, round(off.get(f"{b}:{r['index']}", off.get(b, 0.0)) - ref, 2))
    return f


def insertions(g, items):
    """The moves of the assembly order that could jam, as (name, moving ids, ids already in place, path)."""
    ids = {i["id"] for i in items}; q = lambda *a: [f"part:{x}" for x in a if f"part:{x}" in ids]
    line = lambda a, n=7: [(a * (1 - i / n), 0.0, 0.0, 0.0) for i in range(n + 1)]
    out = []
    base = q("mount", "heat_ring", "wire_grommet", "motor", "motor_bell", "screws_motor", "inserts_mount", "magnet_cup", "magnet_motor")
    out.append(("motor housing over the motor", q("housing", "inserts_housing"), base, line(34)))
    if g["kind"] == "planetary":
        kt = math.tan(math.radians(g["helix"])) / (g["zr"] * g["m"] / 2); n = g["n"]
        pl = [f"part:planet_{k + 1}" for k in range(n)]
        train = pl + q("planet_carrier", "planet_carrier_rear", "output_pins", "screws_carrier")
        out.append(("ring gear, rear half, screwed on from the back", q("ring_rear"), train + q("sun"), [(-d, -kt * d, 0, 0) for d in np.linspace(12, 0, 13)]))
        out.append(("ring gear, front half, screwed on from the front", q("ring_front"), train + q("sun", "sensor_gear", "ring_rear"), [(d, -kt * d, 0, 0) for d in np.linspace(34, 0, 18)]))
        for k in range(n):                                          # sideways onto the sun, the only way herringbone teeth mesh
            f = 2 * math.pi * k / n
            out.append((f"planet {k + 1} sideways onto the sun", [f"part:planet_{k + 1}", f"part:planet_bearings_{k + 1}"], q("sun", "planet_carrier_rear", "screws_rotor"), [(0, 0, d * math.cos(f), d * math.sin(f)) for d in np.linspace(8, 0, 9)]))
        cart = train + q("sun", "ring_rear", "ring_front", "front_housing", "bearing_front", "sensor_gear", "pinion", "bearing_pinion", "ring_dowels", "screws_rotor", "preload_shim") + [f"part:planet_bearings_{k + 1}" for k in range(n)]
        out.append(("closed gearbox onto the motor", cart, base + q("housing", "bearing_rear", "inserts_housing", "screws_mount"), line(26, 13)))
        inside = train + q("sun", "ring_rear", "ring_front", "sensor_gear", "preload_shim")
    else:
        fix = base + q("housing", "bearing_rear", "eccentric_shaft", "shaft_spine", "screws_rotor")
        out.append(("rear pin plate over the shaft", q("pin_plate_rear", "output_pins"), fix, line(30, 10)))
        out.append(("ring onto the housing", q("ring", "ring_dowels"), fix + q("pin_plate_rear", "output_pins"), line(26, 8)))
        # the first disc comes down centred on the shaft, then moves sideways onto its eccentric
        have = fix + q("pin_plate_rear", "output_pins", "ring")
        out.append(("first disc over the pins", q("disc_1", "disc_bearing_1"), have, line(30, 15)))
        out.append(("second eccentric with its disc", q("eccentric_sleeve", "disc_2", "disc_bearing_2"), have + q("disc_1", "disc_bearing_1"), line(24, 12)))
        out.append(("front pin plate onto the pins", q("pin_plate_front", "bearing_nose", "inserts_output"), have + q("disc_1", "disc_2", "eccentric_sleeve", "rollers", "roller_spacers_short", "roller_spacers_long"), line(14, 10)))
        inside = have + q("pin_plate_front", "sensor_gear", "disc_2", "preload_shim")
    out.append(("front housing over the hub", q("front_housing", "bearing_front", "bearing_pinion", "pinion", "inserts_front", "inserts_sensor"), inside, line(24, 12)))
    front = q("mount", "heat_ring", "wire_grommet", "motor", "housing", "magnet_cup", "magnet_motor", "screws_motor", "screws_mount", "inserts_mount")
    board = [i["id"] for i in items if i["builder"] in ("module", "carrier")]
    out.append(("circuit carrier onto its posts", board, front, line(-30, 10)))
    out.append(("rear cap over the electronics", q("rear_cap"), board + front + q("standoffs"), line(-30, 10)))
    return out


def accesses(g, items):
    """A straight hex key at every screw head, with only the parts that are there at that moment."""
    ids = {i["id"] for i in items}; q = lambda *a: [f"part:{x}" for x in a if f"part:{x}" in ids]
    r25, r20, r15 = 2.5 / math.sqrt(3), 2.0 / math.sqrt(3), 1.5 / math.sqrt(3); out = []
    drive = q("mount", "heat_ring", "wire_grommet", "motor", "motor_bell", "housing", "bearing_rear", "inserts_mount", "magnet_cup")
    hs = g["stator_h"]; L, zh = main_screw(g)
    xy = lambda r, A_: [pol(r, a) for a in A_]
    out.append(("motor screws, from the rear", 0.0, [(x, y, g["z_mseat"] - 3.05, -1, r25, 60) for x, y in xy(hs["bcd_mm"] / 2, [hs["angle0_deg"] + 360 / hs["n"] * k for k in range(hs["n"])])], drive))
    out.append(("mount screws, from the rear", 0.0, [(x, y, g["z_rim"] + 0.15, -1, r25, 60) for x, y in xy(g["r_bolt"], g["a_mount"])], drive + q("screws_motor")))
    gear = [i["id"] for i in items if i["role"] in ("planet", "disc")]
    front = drive + gear + q("sun", "ring_rear", "ring_front", "ring", "planet_carrier", "planet_carrier_rear", "output_pins", "front_housing", "bearing_front", "sensor_gear", "pinion", "bearing_pinion", "eccentric_shaft", "pin_plate_front")
    out.append(("six long screws, from the front", 0.0, [(x, y, zh + 3.05, 1, r25, 70) for x, y in xy(g["r_bolt"], g["a_main"])], front + q("inserts_front")))
    zt = g["z_bell"] + g["fl"] + 0.05
    if g["kind"] == "planetary":                                    # through the hollow hub and between two planets, one screw at a time
        h = g["rotor_h"]; keys = []
        best = {}
        for q_ in np.linspace(0, 2 * math.pi * g["ratio"], 2521):
            c = q_ / g["ratio"]
            for i in range(h["n"]):
                a = math.radians(h["angle0_deg"] + 360 / h["n"] * i) + q_
                e = min(abs((a - c - math.pi * (2 * j + 1) / g["n"] + math.pi) % (2 * math.pi) - math.pi) for j in range(g["n"]))
                if i not in best or e < best[i][0]:
                    best[i] = (e, q_, a)
        for i, (e, q_, a) in best.items():
            x, y = h["bcd_mm"] / 2 * math.cos(a), h["bcd_mm"] / 2 * math.sin(a)
            out.append((f"sun screw {i + 1}, through the hollow hub at motor angle {math.degrees(q_) % 360:.0f} deg", q_, [(x, y, zt, 1, r20, 75)], [k for k in front if k != "part:hub_cap"]))
        out.append(("carrier screws, from the back, on the bench", 0.0, [(x, y, g["z_rear_plate0"] + 0.35, -1, r20, 50) for x, y in xy(g["r_web"], [360 / g["n"] * (k + 0.5) for k in range(g["n"])])], q("planet_carrier_rear", "planet_carrier", "sun")))
    else:
        out.append(("shaft screws, from the front", 0.0, [(x, y, zt, 1, r20, 60) for x, y in flange_screw_xy(g)], drive + q("eccentric_shaft", "shaft_spine")))
    out.append(("sensor screws, from the front", 0.0, [(g["ax"] + hy, hx, g["z_pcb"] + 3.65, 1, r15, 40) for hx, hy in g["as_holes"]], front + q("output_sensor", "screws_main")))
    out.append(("face plate screws", 0.0, [(x, y, g["z_face_plate1"] - 0.15, 1, r25, 60) for x, y in xy(g["r_face"], g["a_face"])], front + q("face_plate")))
    out.append(("arm screws", 0.0, [(x, y, g["z_out"] + 1.0 + g["arm_t"] - 0.35, 1, r25, 60) for x, y in xy(g["r_obc"], [60 * k for k in range(6)])], q("test_arm", "payload_cup", "face_plate")))
    out.append(("rear cap screws", 0.0, [(x, y, 0.35, -1, r25, 60) for x, y in xy(g["r_post"], g["a_post"])], q("rear_cap", "bench_stand")))
    return out


def tilting(g, dp, mats, req, arm_g, lib_b):
    """Bearing loads from the arm: weight and drive force outside the bearings, and a sideways knock at the tip."""
    z1, z2 = (g["z_bearing_rear0"] + g["z_bearing_rear1"]) / 2, (g["z_bearing_front0"] + g["z_bearing_front1"]) / 2
    span = z2 - z1; za = g["z_out"] + 1.0 + g["arm_t"] / 2; zp = g["z_out"] + 1.0 + g["arm_t"] + g["h_cup"] / 2
    G9 = 9.81; W, Wp = arm_g / 1000 * G9, req.payload_kg * G9; Fd = req.torque_peak_nm / req.arm_length_m; side = 10.0
    M_ = W * (za - z2) / 1000 + (Wp + Fd) * (zp - z2) / 1000 + side * req.arm_length_m     # Nm about the front bearing, worst directions added
    rad = W + Wp + Fd
    r_rear = M_ * 1000 / span; r_front = r_rear + rad
    m = mats[dp["material_housing"]]; p_allow = m["gear_allow_bending_mpa"] / 2
    D, w = lib_b[g["ob_id"]]["od"], lib_b[g["ob_id"]]["w"]
    press = r_front / (D * w); M_max = (p_allow * D * w - rad) * span / 1000
    return dict(moment_nm=round(M_, 3), limit_nm=round(M_max, 2), span_mm=round(span, 2), front_n=round(r_front, 1), rear_n=round(r_rear, 1), seat_pressure_mpa=round(press, 3), seat_allow_mpa=p_allow, side_knock_n=side,
                play_at_arm_tip_mm=round(0.02 / span * req.arm_length_m * 1000, 3), note="Peak-torque reaction, weights and a 10 N sideways knock at the arm tip, all added in the worst direction. Tip play assumes 0.02 mm radial bearing clearance.")


def slot_area(g):
    lo, hi = vent_span(g)
    return g["vent"] * (hi - lo - g["vent"]) + math.pi * g["vent"] ** 2 / 4


def vent_area(g):
    return len(vent_angles(g, vent_zones(g))) * slot_area(g)


def heat_path(g, m):
    """Everything a thermal model needs from the shapes: which faces touch, which face the air, how the air gets in and out. Areas in mm2, joint coordinates."""
    ang = vent_angles(g, vent_zones(g)); a = slot_area(g); lo, hi = vent_span(g); up = [x for x in ang if math.sin(math.radians(x)) > 0.05]; dn = [x for x in ang if math.sin(math.radians(x)) < -0.05]
    ybar = lambda L: g["Ro"] * float(np.mean([math.sin(math.radians(x)) for x in L])) if L else 0.0
    k = H.EXTRA["heat-ring"]["k_w_mk"]
    return dict(
        ring=dict(part="part:heat_ring", thickness_mm=g["hr"], outer_r_mm=g["Ro"], hole_r_mm=11.6, z_mm=[g["z_mtop"], g["z_mount1"]], k_w_mk=k, material="aluminium sheet", note="k is a cautious value for 5754; 6082 has about 170, 1050 about 220.") if g["hr"] else None,
        contacts=m["contacts"], air_faces=m["air_faces"],
        contact_conductance_w_m2k=dict(metal_paste=8000, metal_dry=2500, plastic=700, note="Estimates for clamped faces. The motor sits on thermal paste, plastic on metal is dry."),
        vents=dict(side_slots=len(ang), slot_mm=[g["vent"], round(hi - lo, 2)], slot_z_mm=[round(lo, 2), round(hi, 2)], side_total_mm2=round(len(ang) * a), angles_deg=[round(x % 360, 1) for x in ang],
                   lower_mm2=round(len(dn) * a), upper_mm2=round(len(up) * a), rise_mm=round(ybar(up) - ybar(dn), 1), through_ring_mm2=m["through_mm2"], rear_grill_mm2=m["grill_mm2"],
                   note="In the bench cradle the joint axis lies flat and -y is down: cool air enters the lower slots, passes both faces of the ring and leaves at the top. rise_mm is the mean height between them. The bell only stirs the air while it turns, so a joint that holds a load without turning gets only this draught."),
        bell=dict(outer_area_mm2=m["bell_mm2"], gap_to_ring_mm=round(g["mech"]["body_h_mm"] - g["shape"]["bell_len"], 2), confidence="estimate"))


def kinematics(g):
    k = dict(type=g["kind"], ratio=g["ratio"], direction=g["sign"], encoder_axis_mm=[g["ax"], 0.0], encoder_ratio=g["e_ratio"])
    rate_ = dict(fixed=0.0, motor=1.0, output=g["sign"] / g["ratio"], encoder_gear=-g["e_ratio"] * g["sign"] / g["ratio"])
    if g["kind"] == "planetary":
        k.update(zs=g["zs"], zp=g["zp"], zr=g["zr"], orbit_radius_mm=g["C"], planet_phase_rad=[2 * math.pi * i / g["n"] for i in range(g["n"])],
                 planet_axes_mm=[[round(g["C"] * math.cos(2 * math.pi * i / g["n"]), 6), round(g["C"] * math.sin(2 * math.pi * i / g["n"]), 6)] for i in range(g["n"])])
        rate_["planet"] = (1 - g["zr"] / g["zp"]) / g["ratio"]
        k["how"] = "planet i: turn by rate.planet x motor angle about its own axis, and carry that axis round the joint axis with the output angle. Rates are in joint coordinates, not relative to the carrier."
    else:
        k.update(e_mm=g["E"], disc_phase_rad=[0.0, math.pi], N=g["N"])
        rate_["disc"] = g["sign"] / g["ratio"]
        k["how"] = "disc i: its centre runs on a circle of e_mm at angle disc_phase_rad[i] + motor angle, while the disc turns by rate.disc x motor angle. Rates are in joint coordinates."
    k["rate"] = rate_
    s, e = g["sign"], g["e_ratio"]
    k["rotation"] = dict(
        positive="counter-clockwise when you look at the output face (right-hand rule about +z)",
        reducer_sign=s, pinion_sign=-1, motor_to_pinion_sign=-s, output_turns_per_motor_turn=f"{s}/{g['ratio']:g}", pinion_turns_per_output_turn=-e, pinion_turns_per_motor_turn=f"{-s * e}/{g['ratio']:g}",
        motor_sensor=dict(chip_faces="+z", seen_from_chip_sign=1, reading_sign=None, note="The MT6701 lies on the front of the circuit carrier and looks at the motor's rear shaft end, so it sees the motor turn the same way as somebody in front of the output. Which way it counts is not on file; the motor alignment at first start finds out."),
        output_sensor=dict(chip_faces="-z", seen_from_chip_sign=-1, reading_sign=1, pinion_against_output=-1, note="The AS5600 looks back at the pinion. Its reading rises when the magnet turns clockwise as seen from the chip (DIR pin low, data sheet), so it rises with a positive pinion turn and falls when the output turns positive."),
        reading_note="seen_from_chip_sign is geometry and exact. reading_sign adds the chip's own counting direction with its default pin settings (data sheet, not measured): turn the output by hand once and compare.",
        proof="The interference check moves every part with these signs at 12 motor angles; with a reversed sign the teeth overlap (tests/test_mech.py).")
    k["rest"] = "All transforms in assembly.json are the pose at motor angle 0 = output angle 0; the arm hangs towards -y."
    return k


def make_checks(ctx, g, dp, req, mech, mesh, bad, total, walls, mats, size_glb, motor):
    C = []
    gear = "param:reducer.clearance_mm"; planetary = g["kind"] == "planetary"

    def ck(cid, title, value, limit, unit, sense, status, margin, method, conf="calculated", ents=(), ev="mechanics.json"):
        C.append(Check(id=f"check:mechanics.{cid}", domain="mechanical", title=title, value=None if value is None else round(float(value), 4), limit=limit, unit=unit, sense=sense, status=status, margin=margin, method=method, confidence=conf, entities=list(ents), evidence=ev))
    clash = mech["interference"]["pairs_overlapping"]; worst = max(clash.values(), default=0.0)
    ck("interference", "Parts do not run into each other", worst, V.EPS, "mm3", "max", "fail" if clash else "pass", round((V.EPS - worst) / V.EPS, 3),
       f"Overlap volume of every pair of parts at {mech['interference']['poses']} motor angles, from the exported shapes. Heat-set inserts are the only modelled press fits." + (" Worst: " + max(clash, key=clash.get) if clash else ""),
       ents=[x for x in (max(clash, key=clash.get).split(" / ") if clash else ["part:sun" if planetary else "part:disc_1"])])
    solids = not bad
    ck("solids", "Every part is one closed, valid solid", len(bad), 0.0, "parts", "max", "pass" if solids else "fail", None, "Validity test of the CAD kernel on every part, and a watertight test on every mesh." + (" Broken: " + ", ".join(bad) if bad else ""), ents=["part:" + stem(b) for b in bad])
    gaps = {k: v for k, v in mech["min_gap_mm"].items() if "bell" not in k}; gk = min(gaps, key=gaps.get); need = 0.04
    ck("mesh_gap", "Smallest gap between moving teeth", gaps[gk], need, "mm", "min", *rate(gaps[gk], need, "min", 0.0), f"Smallest distance in 3D between the exported gears over six motor angles; the tightest pair is {gk}. Below 0.04 mm a printed mesh binds.", ents=[gear, "param:fit.hole_comp_mm"])
    bell = mech["min_gap_mm"]["motor bell-carrier plate"]
    ck("bell_gap", "Turning motor bell clears the carrier plate", bell, 0.6, "mm", "min", *rate(bell, 0.6, "min", 0.05), "Smallest distance in 3D. The bell cone is scaled from the maker's drawing, so check it on the real motor.", "estimate", ["part:motor_bell", "part:bearing_rear", "param:motor"])
    if "error" in mesh:
        ck("backlash", "Play at the output", None, req.backlash_max_deg, "deg", "max", "fail", None, mesh["error"], ents=[gear])
    else:
        ck("backlash", "Play at the output, new", mesh["play_deg"], req.backlash_max_deg, "deg", "max", *rate(mesh["play_deg"], req.backlash_max_deg),
           "Free turning angle of the output with motor and housing held, from the exact tooth outlines. Print tolerance and wear come on top: published printed gearboxes tripled their play in 60 hours.", ents=["req:backlash_max_deg", gear, "param:reducer.module" if planetary else "param:reducer.E"])
        ck("transmission_error", "Transmission error of the ideal tooth shape", mesh["te_arcmin"], 1.0, "arcmin", "max", *rate(mesh["te_arcmin"], 1.0),
           "How far the output runs ahead or behind over one tooth, with perfect parts. It proves the tooth shapes are conjugate; print error will dominate the real joint.", ents=["param:reducer.pa_deg" if planetary else "param:reducer.E"])
    if planetary:
        zs, zp, zr, n = g["zs"], g["zp"], g["zr"], g["n"]
        rest = (zs + zr) % n; tip = 2 * g["C"] * math.sin(math.pi / n) - (zp + 2) * g["m"]
        ck("assembly_condition", "Planets can be spaced evenly", rest, 0.0, "teeth left over", "max", "pass" if rest == 0 and tip > 0.5 and zs + 2 * zp == zr else "fail", None,
           f"(sun {zs} + ring {zr}) divided by {n} planets must leave nothing over, and sun + 2 x planet must equal the ring. Neighbouring planets pass with {tip:.1f} mm to spare.", ents=["param:reducer.zs", "param:reducer.zr", "param:reducer.n_planets"])
    else:
        from ..mech.profiles import cycloid_min_convex_radius
        k = g["E"] * g["N"] / g["R"]; rc = cycloid_min_convex_radius(g["R"], g["E"], g["N"])
        ck("assembly_condition", "Disc outline can be made (no undercut)", rc / (g["Rr"] + g["flank"]), 1.5, "x lobe radius", "min", *rate(rc / (g["Rr"] + g["flank"]), 1.5, "min"),
           f"Tightest outward curve of the disc path is {rc:.1f} mm against a {g['Rr']:g} mm ring lobe. Eccentricity number E x N / R = {k:.2f}, must stay below 1.", ents=["param:reducer.E", "param:reducer.Rr_mm"])
    w = max(mech["insertion"], key=lambda x: x["worst_mm3"])
    ck("insertion", "Every part can be brought to its place", w["worst_mm3"], V.EPS, "mm3", "max", "pass" if w["worst_mm3"] <= V.EPS else "fail", round((V.EPS - w["worst_mm3"]) / V.EPS, 3),
       f"{len(mech['insertion'])} assembly moves followed step by step with the parts already in place, including the twist of the ring halves." + (f" Jams: {w['name']} ({w['between'][0]} on {w['between'][1]})." if w["worst_mm3"] > V.EPS else ""), ents=["part:ring_rear", "part:sun"] if planetary else ["part:disc_1", "part:eccentric_shaft"])
    w = max(mech["access"], key=lambda x: x["blocked_mm3"])
    ck("screw_access", "A hex key reaches every screw", w["blocked_mm3"], V.EPS, "mm3", "max", "pass" if w["blocked_mm3"] <= V.EPS else "fail", round((V.EPS - w["blocked_mm3"]) / V.EPS, 3),
       f"A straight key drawn from every screw head outwards, {len(mech['access'])} groups, with the parts that are there at that step." + (f" Blocked: {w['name']} by {w['by']}." if w["blocked_mm3"] > V.EPS else ""), ents=["part:screws_rotor", "part:screws_main"])
    if mech["plugs"]:
        w = max(mech["plugs"], key=lambda x: x["blocked_mm3"])
        hit = w["blocked_mm3"] > 0.5
        ck("usb_plug", "A USB-C cable can be plugged in on the bench", w["blocked_mm3"], 0.5, "mm3", "max", "fail" if hit else "pass", None,
           "A plug with an 11 x 6.5 mm grip and room for the cable, 45 mm in all, pushed onto the socket of the controller board with the joint closed and lying in its cradle on a table."
           + ((" It hits the table: turn the controller board so that its socket does not face down." if w["by"] == "table" else f" It hits {w['by']}: the controller board has to move along the rim.") if hit else ""),
           "estimate", [w["name"], "part:rear_cap", "part:standoffs", "part:bench_stand"])
    t = mech["tilting"]
    ck("tilting", "Bearings can take the arm trying to tip the output", t["moment_nm"], t["limit_nm"], "Nm", "max", *rate(t["moment_nm"], t["limit_nm"]),
       f"Two bearings {t['span_mm']:.0f} mm apart. Weights, peak-torque reaction and a 10 N sideways knock at the arm tip added in the worst direction, against the pressure the printed bearing seat can hold for years ({t['seat_allow_mpa']:.1f} MPa).", "estimate",
       ["part:bearing_front", "part:bearing_rear", "req:arm_length_m", "req:payload_kg", "param:material.housing"])
    body = {k: v for k, v in walls.items() if k != "preload_shim"}      # a shim is meant to be thin
    wk = min(body, key=lambda n: body[n][0])
    ck("min_wall", "Thinnest wall in any printed part", body[wk][0], 0.8, "mm", "min", *rate(body[wk][0], 0.8, "min", 0.02), f"2,600 rays per part between opposite faces, teeth left out. Thinnest: {stem(wk)} at {body[wk][1]}. 0.8 mm is two lines of a 0.4 mm nozzle.", ents=["part:" + stem(wk), "param:housing.wall_mm"])
    ins_wall = min(g["wall_scr"] + g["r_m3"] - g["r_ins3"], g["post"] - g["r_ins3"], g["r_i"] - 0.03 - g["r_obc"] - g["r_ins3"])
    ck("insert_wall", "Plastic around the threaded inserts", ins_wall, 1.2, "mm", "min", *rate(ins_wall, 1.2, "min"), "Smallest wall between an insert hole and the nearest edge, over the ring of long screws, the circuit posts and the output face.", ents=["param:housing.od_mm", "param:output.bolt_circle_mm"])
    ck("mass", "Mass of the joint", total, req.mass_max_g, "g", "max", *rate(total, req.mass_max_g), "Sum of all parts without the test rig. Bought parts from the library; printed parts as shell plus infill (the print stage has the sliced weight).", "estimate", ["req:mass_max_g", "part:motor", "param:material.housing"])
    eng = g["L_motor"] - (g["z_mount1"] - g["z_mseat"]); bt = g["shape"]["base_t"]
    ck("motor_screws", "Motor screws stop short of the windings", eng, bt, "mm", "max", *rate(eng, bt),
       f"M3x{g['L_motor']} through {g['z_mount1'] - g['z_mseat']:.1f} mm {'of aluminium' if g['hr'] else 'of plastic'} reaches {eng:.1f} mm into a base plate that scales to {bt:g} mm on the maker's drawing. Never use a longer screw.", "estimate", ["part:screws_motor", "part:mount", "param:motor"])
    ht = g["shape"]["hub_tap"]; er = 6.0 - g["fl"]
    ck("rotor_screws", "Screws into the motor bell stay inside its front plate", er, ht, "mm", "max", *rate(er, ht),
       f"M3x6 countersunk through the {g['fl']:g} mm flange reaches {er:.1f} mm into a front plate that scales to {ht:g} mm on the maker's drawing. Try the depth with a loose screw before you tighten.", "estimate",
       ["part:screws_rotor", "part:sun" if g["kind"] == "planetary" else "part:eccentric_shaft", "param:motor"])
    gap = g["motor_gap"]; bad_gap = max(0.5 - gap, gap - 2.0)
    ck("magnet_gap", "Air gap between motor magnet and angle sensor", gap, 2.0, "mm", "max", "fail" if bad_gap > 1e-6 else "warn" if bad_gap > -0.2 else "pass", round((2.0 - gap) / 2.0, 3),
       "Sensor chip face to magnet face with the sensor board where electronics puts it. The sensor needs 0.5 to 2 mm, 1 mm is best. The board height is not published: measure it, then reprint the magnet cup.", "estimate",
       ["part:magnet_cup", "module:enc", "param:encoder.motor_chip_height_mm"])
    ck("lobe", "Width over the sensor lobe", mech["size"]["over_lobe_mm"], None, "mm", "info", "pass", None, f"The round housing is {mech['size']['od_mm']:g} mm; the output sensor stands out {g['lobe'] - g['Ro']:.1f} mm on one side.", ents=["param:layout.lobe"])
    lim = 6.0
    ck("model_size", "3D model is light enough for a phone", size_glb, lim, "MB", "max", *rate(size_glb, lim, warn=0.0), f"{mech['glb']['triangles']:,} triangles in {mech['glb']['nodes']} parts.", ev="assembly.glb")
    return C


def make_entities(g, rows, parts, checks, mech, cc):
    E, by = [], {p.id: p for p in parts}
    known = {r["builder"]: r["id"] for r in rows}
    fix = {"part:motor_stator": "part:motor"}
    for r in rows:
        p = by[r["id"]]; b = "disc" if r["builder"] == "disc_b" else r["builder"]
        dep = [fix.get(d, d) for d in DEPS.get(b, [])]
        if r["kind"] == "fastener" and not dep:
            dep = [known[h] for h in r["pressed"] if h in known]
        w = mech["walls_mm"].get(stem(r["one"] or r["builder"])); note = r["note"]
        if r["qty"] > 1:
            note = (f"{r['qty']} pieces. " + note).strip()
        if w:
            note = (note + f" Thinnest wall {w['min']:.2f} mm.").strip()
        E.append(Entity(id=r["id"], title=r["name"], domain="mechanical", value=p.mass_g, unit="g", note=note, confidence="datasheet" if r["library_id"] and r["kind"] == "bought" else "estimate", source="assembly.json", depends_on=list(dict.fromkeys(dep))))
    if cc:
        E.append(Entity(id="part:carrier", title="Circuit carrier", domain="mechanical", value=by["part:carrier"].mass_g, unit="g", note="Printed board with wire channels. Clamped between four posts and four standoffs.", confidence="estimate", source="assembly.json",
                        depends_on=P_("board.radius_mm", "board.thickness_mm", "material.carrier")))
    for c in checks:
        E.append(Entity(id=c.id, title=c.title, domain=c.domain, value=c.value, unit=c.unit, note=c.method, confidence=c.confidence, source=c.evidence, depends_on=c.entities))
    return E
