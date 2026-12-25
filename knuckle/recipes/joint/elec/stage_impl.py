"""The electronics stage body: netlist, placement, routing, wires, checks, entities, files."""
from __future__ import annotations
import json, math, os, shutil, tempfile, time, zipfile
from pathlib import Path

from knuckle.schema import Check, Entity, Electronics, Module, Net, Wire
from . import netlist, place, design, build, checks as CK, electrical as EL, render, schematic, kicad_sch, template, surge as SG
from .parts import part, library, ROOT, STANDOFF_MM, TAIL_MM, PCB_T_MM, WALL_MM, EDGE_MM, to_board

MOTORS = ROOT / "library" / "motors.json"
HW = ROOT / "library" / "hardware.json"

# loads for the 5 V budget (amperes, estimates; the XIAO figure includes Wi-Fi bursts although the joint does not need Wi-Fi)
I5_XIAO, I33_ENC, I33_OENC, I33_CAN = 0.30, 0.016, 0.007, 0.010


def encoder_geometry(layout: dict, motor: dict, hw: dict, enc_thickness: float, gap=1.0):
    """Where the angle-sensor chip must sit so that it is `gap` below the magnet face, and so how tall the encoder's standoff is."""
    z_board_front = layout["z"]["board"][1]
    z_motor = layout["z"]["motor"][0]
    shaft_end = z_motor - motor["mech"]["rear_shaft_mm"]
    magnet_face = shaft_end - hw["magnet"]["h"]
    chip_z = magnet_face - gap
    standoff = chip_z - z_board_front - enc_thickness
    return {"z_board_front": z_board_front, "shaft_end_z": shaft_end, "magnet_face_z": magnet_face, "chip_z": chip_z,
            "standoff": standoff, "gap": gap, "bay_front_top": z_board_front + layout["board_front_height_mm"]}


HEAD_PROTRUSION_MM = 1.6     # mechanics: 5.0 mm free in front of the carrier, 3.4 mm over the four motor screw heads


def screw_heads(motor: dict, hw_all: dict, layout: dict, enc_size) -> tuple[list[dict], float]:
    """Where the four motor screw heads stand in front of the carrier, and how much room is under them.
    Same rule as the mechanics' layout: of the motor's stator hole circles take the one whose heads clear the angle sensor board best."""
    s3 = hw_all["screws"]["M3"]
    holes = sorted(motor["mech"]["stator_holes"], key=lambda h: -h["bcd_mm"])
    enc_r = max(enc_size[:2]) / 2
    best, bestc = None, -1e9
    for h in holes:
        pts = [(h["bcd_mm"] / 2 * math.cos(math.radians(h["angle0_deg"] + 360 / h["n"] * k)), h["bcd_mm"] / 2 * math.sin(math.radians(h["angle0_deg"] + 360 / h["n"] * k))) for k in range(h["n"])]
        clear = min(max(abs(x), abs(y)) for x, y in pts) - s3["head_d"] / 2 - enc_r
        if clear > bestc:
            best, bestc = pts, clear
    r = s3["head_d"] / 2 + 0.25
    return [{"x": round(x, 3), "y": round(y, 3), "r": r} for x, y in best], layout["board_front_height_mm"] - HEAD_PROTRUSION_MM


def build_electronics(sizing: dict, layout: dict, req: dict, overrides: dict, out: Path, log=lambda m: None,
                      place_iters=4000, place_restarts=2, grid_budget=0.0, via_costs=(5000, 3000), use_templates=True) -> dict:
    t_start = time.time()
    tick, cpu = {}, {}
    import resource
    def _cpu():
        a, b = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
        return a.ru_utime + a.ru_stime + b.ru_utime + b.ru_stime
    cpu0 = _cpu()
    def lap(name):
        tick[name] = round(time.time() - t_start, 1)
        cpu[name] = round(_cpu() - cpu0, 1)
    out.mkdir(parents=True, exist_ok=True)
    motors = json.loads(MOTORS.read_text()); hw_all = json.loads(HW.read_text()); hw = hw_all["wire"]
    motor = motors[sizing["motor"]]
    mods, nets, pin_map, op = netlist.build(sizing, req, motor)
    P = {m.key: part(m.lib, overrides) for m in mods}
    enc_geo = encoder_geometry(layout, motor, hw_all, P["enc"].size[2])
    heads, head_free = screw_heads(motor, hw_all, layout, P["enc"].size)
    # ------------------------------------------------------------------ placement
    log("placing the modules on the carrier")
    tpl = template.load(mods) if use_templates else None
    pl = place.Placer(mods, nets, layout, overrides, heads=heads, head_free_mm=head_free)
    pl.enc_standoff = enc_geo["standoff"]
    poses_o, (pcost, pdetail) = pl.run(iters=place_iters, restarts=place_restarts, log=log, seed=(tpl or {}).get("poses"))
    poses = {k: (round(p.x, 2), round(p.y, 2), round(p.theta, 1) % 360.0) for k, p in poses_o.items()}
    lap("placement")
    # ------------------------------------------------------------------ routing
    spec = design.board_spec(mods, nets, poses, layout, P)
    work = Path(tempfile.mkdtemp(prefix="elec_", dir=os.environ.get("TMPDIR") or None))
    try:
        log("routing in KiCad with Freerouting and the own grid router")
        cands, gr = design.route_and_pick(spec, work, log=log, grid_budget=grid_budget, via_costs=via_costs, routes=(tpl or {}).get("routes"))
        best = cands[0]
        lap("routing")
        (out / "template_candidate.json").write_text(json.dumps({
            "id": template.module_set_id(mods), "modules": sorted([m.key, m.lib, m.side] for m in mods),
            "poses": {k: list(v) for k, v in poses.items()},
            "layout": {"radius": layout["board_radius_mm"], "keepouts": layout["board_keepouts"], "motor_wire_exit": layout["motor_wire_exit"]},
            "routes": {c["hash"]: {"ses": c["ses"], "via_cost": c["via_cost"], "holes": c["vias"]} for c in cands if c.get("hash") and c["drc"]["clean"]},
            "note": "stored by `python -m knuckle.recipes.joint.elec.template install`; a warm start for the placement and the router's answer for exactly this board"}))
        shutil.copy(best["pcb"], out / "board.kicad_pcb")
        shutil.copy(work / "board.kicad_pro", out / "board.kicad_pro")
        (out / "drc.json").write_text(json.dumps({"chosen": best["name"], "summary": {k: v for k, v in best["drc"].items()},
                                                  "candidates": [{"name": c["name"], "drc_clean": c["drc"]["clean"], "violations": c["drc"]["violations"],
                                                                  "unconnected": c["drc"]["unconnected"], "through_holes": c["vias"],
                                                                  "length_mm": round(c["length_mm"], 1), "seconds": round(c["seconds"], 1)} for c in cands],
                                                  "grid_router": {k: gr.get(k) for k in ("ok", "tries", "seconds", "error")}}, indent=1))
        gerbers = export_gerbers(out / "board.kicad_pcb", out / "gerbers.zip", work)
        lap("gerbers")
    finally:
        if os.environ.get("KNUCKLE_KEEP_WORK"):
            log(f"kept the routing work folder: {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)
    ex = best["ex"]
    (out / "routed.json").write_text(json.dumps(ex))
    # ------------------------------------------------------------------ model
    recs = build.module_records(mods, nets, poses, P, layout, enc_geo["standoff"])
    wires, holes = build.make_wires(ex, recs, nets, hw)
    mirror_err = build.mirror_error(recs, P)
    cont = {n.key: n.current_a for n in nets}
    for k in ("VM", "PGND"):
        cont[k] = op["i_bus_cont"]
    for k in ("M1", "M2", "M3"):
        cont[k] = op["i_ph_cont_rms"]
    for w in wires:
        w["rise_k"] = EL.thermal_rise_k(cont[w["net"]], w["w"], hw)
    electronics = Electronics(
        modules=[Module(id=r["id"], library_id=r["lib"], side=r["side"], x=r["x"], y=r["y"], rot_deg=r["theta"],
                        pins={pin: to_board(q, (r["x"], r["y"]), r["theta"], r["side"]) for pin, q in P[r["key"]].pins.items()}) for r in recs],
        nets=[Net(id=f"net:{n.key}", pins=n.pins, wire_mm=n.wire_mm, current_a=round(n.current_a, 4), kind=n.kind) for n in nets],
        wires=[Wire(id=w["id"], net=f"net:{w['net']}", side=w["side"], path=[(round(x, 3), round(y, 3)) for x, y in w["path"]], a=w["a"], b=w["b"],
                    cut_mm=round(w["cut_mm"], 2), r_mohm=round(w["r_mohm"], 3), rise_k=round(w["rise_k"], 3)) for w in wires],
        pin_map=pin_map,
        drc={"tool": best["drc"].get("kicad", ""), "router": best["name"], "clean": best["drc"]["clean"], "violations": best["drc"]["violations"],
             "unconnected": best["drc"]["unconnected"], "through_holes": len(holes), "total_wire_mm": round(sum(w["plan_mm"] for w in wires), 1),
             "candidates": [{"name": c["name"], "clean": c["drc"]["clean"], "through_holes": c["vias"], "length_mm": round(c["length_mm"], 1)} for c in cands]})
    ctx_pl = {"radius": layout["board_radius_mm"], "thickness": layout["board_thickness_mm"], "edge_mm": EDGE_MM,
              "z_rear": layout["z"]["board"][0], "z_front": layout["z"]["board"][1],
              "screws": [{**k, "hole": 3.5} for k in layout["board_keepouts"]], "modules": recs, "through_holes": holes,
              "encoder": enc_geo, "wall_mm": WALL_MM, "tail_mm": TAIL_MM, "pcb_t_mm": PCB_T_MM,
              "channels": {"0.5": {"w": 0.7, "d": 0.8}, "0.8": {"w": 1.0, "d": 1.1}}, "wires": wires}
    ctx_pl["screw_heads"] = heads; ctx_pl["head_free_mm"] = head_free
    (out / "placement.json").write_text(json.dumps(ctx_pl, indent=1))
    (out / "electronics.json").write_text(json.dumps(electronics.model_dump(mode="json"), indent=1))
    lap("model")
    # ------------------------------------------------------------------ electrical numbers, spice
    el = electrical_summary(wires, recs, nets, op, sizing, req, motor, hw, hw_all, out, log)
    lap("electrical")
    # ------------------------------------------------------------------ renders
    title = f"{req.get('_title', 'Knuckle')}: circuit carrier"
    pl_render = {k: ctx_pl[k] for k in ("radius", "edge_mm", "screws", "modules")}
    for f in ("front", "rear"):
        render.render(pl_render, wires, holes, f, str(out / f"board_{f}.svg"), str(out / f"board_{f}.png"), title=title)
    lap("renders")
    schematic.draw(recs, nets, str(out / "schematic.svg"), f"{title}: block schematic")
    stmp = Path(tempfile.mkdtemp(prefix="sch_", dir=os.environ.get("TMPDIR") or None))
    try:
        sch = kicad_sch.write_and_check(recs, nets, out, stmp, board_pads=ex["pads"])
    finally:
        shutil.rmtree(stmp, ignore_errors=True)
    lap("schematic")
    # ------------------------------------------------------------------ connectors for the mechanics
    conn = connectors(recs, layout)
    (out / "connectors.json").write_text(json.dumps(conn, indent=1))
    # ------------------------------------------------------------------ checks and entities
    cks = make_checks(sizing, layout, req, motor, hw, op, enc_geo, recs, nets, wires, holes, P, mods, poses, pdetail, best, cands, gr, mirror_err, el, ctx_pl, gerbers, sch)
    ents = make_entities(sizing, req, recs, nets, wires, holes, P, op, pin_map, el, cks, enc_geo, mods)
    (out / "checks.json").write_text(json.dumps([Check(**c).model_dump(mode="json") for c in cks], indent=1))
    (out / "entities.json").write_text(json.dumps([Entity(**e).model_dump(mode="json") for e in ents], indent=1))
    (out / "electrical.json").write_text(json.dumps(el, indent=1))
    lap("done")
    (out / "timing.json").write_text(json.dumps({"seconds": tick, "cpu_seconds": cpu, "load_average_1min": os.getloadavg()[0], "cpu_count": os.cpu_count(), "placement": {"warm": bool(tpl and set(tpl["poses"]) == {m.key for m in mods}), "iters": place_iters, "restarts": place_restarts},
                                                 "routing": {"stored": bool(best.get("stored")), "name": best["name"]}}, indent=1))
    log(f"electronics done in {time.time() - t_start:.0f}s: {len(wires)} wires, {len(holes)} through-holes, DRC {'clean' if best['drc']['clean'] else 'NOT clean'}")
    return {"electronics": electronics, "recs": recs, "wires": wires, "holes": holes, "checks": cks, "entities": ents, "el": el, "placement": ctx_pl}


def export_gerbers(pcb: Path, out_zip: Path, work: Path) -> dict:
    import subprocess
    gdir = work / "gerber"
    gdir.mkdir(exist_ok=True)
    layers = "F.Cu,B.Cu,F.SilkS,B.SilkS,Edge.Cuts,F.Mask,B.Mask"
    r1 = subprocess.run(["kicad-cli", "pcb", "export", "gerbers", "--layers", layers, "-o", str(gdir), str(pcb)], capture_output=True, text=True)
    r2 = subprocess.run(["kicad-cli", "pcb", "export", "drill", "--format", "excellon", "--excellon-separate-th", "-o", str(gdir), str(pcb)], capture_output=True, text=True)
    files = sorted(p for p in gdir.iterdir() if p.is_file() and p.suffix != ".gbrjob")
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, p.name)
    return {"ok": r1.returncode == 0 and r2.returncode == 0 and len(files) >= 8, "files": [p.name for p in files]}


def connectors(recs, layout):
    out = {}
    for r in recs:
        if r["key"] == "mcu" and "usb" in r:
            out["usb"] = {"tip_xy": r["usb"]["tip"], "centre_xy": r["usb"]["centre"], "opening_mm": r["usb"]["opening_mm"], "face": "rear",
                          "z_axis_mm": layout["z"]["board"][0] - r["standoff"] - 1.2 - 1.62,          # as the mechanics place the plug: 1.2 mm board, socket centre 1.62 mm above it
                          "direction_xy": _unit((r["usb"]["tip"][0] - r["usb"]["centre"][0], r["usb"]["tip"][1] - r["usb"]["centre"][1])),
                          "corridor": {"grip_w_mm": 11.0, "grip_h_mm": 6.5, "grip_from_tip_mm": 6.65, "metal_w_mm": 8.3, "metal_h_mm": 2.5, "straight_out": True,
                                       "note": "free of every other body, post and ledge on the rear face from the tip to the rim (checked: check:carrier.usb_corridor); never pointing towards -y"}}
        if r["key"] == "xt30":
            out["xt30"] = {"xy": [r["x"], r["y"]], "size_mm": r["size"], "top_z": layout["z"]["board"][0] - r["standoff"] - r["height"], "face": "rear",
                           "mating": "along -z, through the rear cap"}
        if r["key"] == "canout":
            out["can_terminal"] = {"xy": [r["x"], r["y"]], "size_mm": r["size"], "top_z": layout["z"]["board"][0] - r["standoff"] - r["height"], "face": "rear"}
        if r["key"] == "oenc":
            out["output_encoder_leads"] = {"xy": [r["x"], r["y"]], "pads": [{"pin": p["pin"], "xy": [p["x"], p["y"]]} for p in r["pads"]],
                                           "target_xy": [layout.get("output_encoder", {}).get("x", 44.0), layout.get("output_encoder", {}).get("y", 0.0)],
                                           "target_z": layout.get("output_encoder", {}).get("z", 84.0)}
        if r["key"] == "motor":
            out["motor_leads"] = {"pads": [{"pin": p["pin"], "xy": [p["x"], p["y"]], "hole_mm": p["drill"]} for p in r["pads"]]}
    return out


def _unit(v):
    n = math.hypot(*v) or 1.0
    return [v[0] / n, v[1] / n]


# ---------------------------------------------------------------------------------------------------------------------
def electrical_summary(wires, recs, nets, op, sizing, req, motor, hw, hw_all, out, log):
    def rl(net, a, b):
        r = EL.path_rl(wires, hw, net, a, b)
        if r is None:
            raise RuntimeError(f"no copper path between {a} and {b} on {net}")
        return r
    pos = {"xt30": rl("VM", "driver.VM", "xt30.P"), "cap": rl("VM", "driver.VM", "cap.P"), "tvs": rl("VM", "driver.VM", "tvs.K"),
           "buck": rl("VM", "driver.VM", "buck.VIN")}
    neg = {"xt30": rl("PGND", "driver.PGND", "xt30.N"), "cap": rl("PGND", "driver.PGND", "cap.N"), "tvs": rl("PGND", "driver.PGND", "tvs.A")}
    phase = {k: rl(k, f"driver.{k}", f"motor.{p}") for k, p in (("M1", "U"), ("M2", "V"), ("M3", "W"))}
    sp = EL.spice_bus({k: (v[0], v[1]) for k, v in pos.items()}, {k: (v[0], v[1]) for k, v in neg.items()}, op, {}, _spice_dir(out), log=log)
    bus_path = {"positive": {k: {"r_mohm": v[0] * 1000, "l_nh": v[1] * 1e9, "wires": v[2]} for k, v in pos.items()},
                "negative": {k: {"r_mohm": v[0] * 1000, "l_nh": v[1] * 1e9, "wires": v[2]} for k, v in neg.items()}}
    sg = SG.analyse(sizing, req, motor, bus_path)
    sg_spice = SG.spice_regen(sg, bus_path, _spice_dir(out), log=log)
    log(f"surge: worst stop {sg['worst_stop']['v_driver_peak_v']:.1f} V at the driver pins with {sg['clamp']['name']} (first draft {sg['first_draft']['v_driver_peak_v'] if sg.get('first_draft') else '?'} V), ngspice {sg_spice.get('v_driver_peak_v')}")
    return {"bus_path": bus_path, "surge": sg, "surge_spice": sg_spice,
            "phase_wire": {k: {"r_mohm": v[0] * 1000, "l_nh": v[1] * 1e9, "wires": v[2]} for k, v in phase.items()},
            "phase_wire_r_mohm_mean": sum(v[0] for v in phase.values()) / 3 * 1000, "phase_wire_l_nh_mean": sum(v[1] for v in phase.values()) / 3 * 1e9,
            "spice": sp, "operating_point": op,
            "driver": {"i_cont_rms_limit_a": library()[sizing["driver"]]["i_cont_rms_a"], "i_peak_limit_a": library()[sizing["driver"]]["i_peak_a"],
                       "v_min": library()[sizing["driver"]]["v_min"], "v_max": library()[sizing["driver"]]["v_max"],
                       "csa_v_per_a": library()[sizing["driver"]]["csa_v_per_a"], "rds_hs_ls_ohm": library()[sizing["driver"]]["rds_hs_ls_ohm"]},
            "note_for_plant": "add phase_wire_r_mohm_mean to the star-equivalent phase resistance R (one wire per phase in series); the bus path is in series with the supply"}


def _spice_dir(out: Path) -> Path:
    d = out / "spice"
    d.mkdir(exist_ok=True)
    return d


# ---------------------------------------------------------------------------------------------------------------------
def make_checks(sizing, layout, req, motor, hw, op, enc, recs, nets, wires, holes, P, mods, poses, pdetail, best, cands, gr, mirror_err, el, pl, gerbers, sch):
    cks = []
    R = layout["board_radius_mm"]
    by = {r["key"]: r for r in recs}
    ent_mod = lambda *ks: [f"module:{k}" for k in ks]
    drc = best["drc"]
    cks.append(CK.chk("check:elec.drc", "KiCad design-rule check of the routed carrier", drc["n_violations"], 0, "violations", "max",
                      f"kicad-cli pcb drc on the board routed by {best['name']}: 0.45 mm wall between channels, 1.2 mm to the rim, 1.0 mm minimum hole", "calculated",
                      ["module:mcu", "module:driver"], "drc.json"))
    cks.append(CK.chk("check:elec.unconnected", "Nets left unconnected by the router", drc["unconnected"], 0, "nets", "max",
                      "kicad-cli reports pad pairs of one net with no copper between them", "calculated", [f"net:{n.key}" for n in nets], "drc.json"))
    issues, nets_ok = CK.connectivity_3d(recs, wires, holes, nets)
    cks.append(CK.chk("check:elec.connectivity_3d", "Wires really join every pin of every net, and nothing else", len(issues), 0, "problems", "max",
                      "own geometric check on the wire coordinates alone (not KiCad): wire ends within 0.35 mm of their pin, face allowed for the pin, T joints touch, no two nets touch. "
                      f"{nets_ok} of {len(nets)} nets are whole.", "calculated", [f"wire:{w['id'].split(':')[1]}" and w["id"] for w in wires][:0] + [f"net:{n.key}" for n in nets],
                      ""))
    if issues:
        cks[-1]["method"] += " First problem: " + issues[0]
    polys = CK.channel_polys(wires, recs)
    best_wall, rim, scr = CK.min_wall(polys, R, pl["screws"])
    cks.append(CK.chk("check:elec.wall", "Plastic wall between channels of different nets", best_wall["wall"], CK.WALL_MIN_MM, "mm", "min",
                      f"shortest distance between two channel outlines (wires and pin pockets) on one face; limit 0.4 mm = one nozzle line. Closest pair {best_wall['pair']}",
                      "calculated", [], "", domain="print"))
    cks.append(CK.chk("check:elec.rim", "Channel to carrier rim", rim, EDGE_MM - 0.05, "mm", "min", "furthest channel edge from the axis against the 41 mm rim",
                      "calculated", [], "", domain="print"))
    cks.append(CK.chk("check:elec.screw_wall", "Channel to screw hole", scr, 0.8, "mm", "min", "distance from any channel to the edge of an M3 clearance hole; 0.8 mm = the library minimum wall", "calculated", [], "", domain="print"))
    floor, where = CK.min_floor(polys, holes, recs, layout["board_thickness_mm"])
    cks.append(CK.chk("check:elec.floor", "Plastic between a front channel and a rear channel", floor, CK.FLOOR_MIN_MM, "mm", "min",
                      f"plate {layout['board_thickness_mm']:.1f} mm minus both channel depths where they overlap in plan (holes excluded)" + (f"; worst: {where}" if where else "; no overlap exists"),
                      "calculated", [], "", domain="print"))
    # current and heating
    for cls, key in (("0.5", "w05"), ("0.8", "w08")):
        ws = [w for w in wires if f"{w['w']:.1f}" == cls]
        if not ws:
            continue
        worst = max(ws, key=lambda w: {n.key: n.current_a for n in nets}[w["net"]])
        cont = {"VM": op["i_bus_cont"], "PGND": op["i_bus_cont"], "M1": op["i_ph_cont_rms"], "M2": op["i_ph_cont_rms"], "M3": op["i_ph_cont_rms"]}
        icur = max(cont.get(w["net"], {n.key: n.current_a for n in nets}[w["net"]]) for w in ws)
        cks.append(CK.chk(f"check:elec.current_{key}", f"Current in the {cls} mm wires against their rating", icur, hw[cls]["i_max_a"], "A", "max",
                          "continuous rms current per net (phase: i_cont / sqrt 2, supply: DC bus current at the continuous operating point) against the library rating of the wire",
                          "estimate", [f"net:{worst['net']}"], ""))
        rise = max(w["rise_k"] for w in ws)
        cks.append(CK.chk(f"check:elec.rise_{key}", f"Temperature rise of the {cls} mm wires in their channels", rise, 30.0, "K", "max",
                          "buried-cylinder conduction into PETG (k 0.2 W/mK) plus a 10 W/m2K film on both faces; 30 K keeps the plastic far under its glass transition",
                          "estimate", [f"net:{worst['net']}"], "", domain="thermal"))
    ph_peak = op["i_ph_peak_rms"]
    cks.append(CK.chk("check:elec.peak_heating", "Phase wire heating during a peak torque burst", EL.adiabatic_rise_k(ph_peak, 0.8, req["torque_peak_s"]), 20.0, "K", "max",
                      f"adiabatic (no cooling) copper heating at {ph_peak:.1f} A rms for {req['torque_peak_s']:.1f} s", "calculated", ["net:M1", "net:M2", "net:M3"], "", domain="thermal"))
    # voltage drop on the supply path
    rp = el["bus_path"]["positive"]["xt30"]["r_mohm"]; rn = el["bus_path"]["negative"]["xt30"]["r_mohm"]
    drop = op["i_bus_peak"] * (rp + rn) / 1000.0
    cks.append(CK.chk("check:elec.bus_drop", "Voltage lost in the carrier wires at peak bus current", drop, 0.01 * req["bus_v"], "V", "max",
                      f"{op['i_bus_peak']:.2f} A through XT30 plus to driver VM ({rp:.1f} mohm) and back ({rn:.1f} mohm); limit 1 % of the bus", "calculated",
                      [f"net:VM", "net:PGND"], ""))
    ph_r = el["phase_wire_r_mohm_mean"]
    cks.append(CK.chk("check:elec.phase_r", "Phase wire resistance against the motor winding", ph_r / 1000.0, 0.02 * motor["R"], "ohm", "max",
                      f"mean of the three phase wires, {ph_r:.1f} mohm, against 2 % of the winding resistance {motor['R']} ohm (the plant adds it to R)", "calculated",
                      ["net:M1", "net:M2", "net:M3"], ""))
    # driver loading
    drv = el["driver"]
    cks.append(CK.chk("check:elec.driver_cont", "Driver continuous phase current", op["i_ph_cont_rms"], drv["i_cont_rms_limit_a"], "A rms", "max",
                      "i_cont (amplitude) / sqrt 2 against the Mini v2.3's thermal limit (library, estimate: no measured board rating)", "estimate", ["module:driver"], ""))
    cks.append(CK.chk("check:elec.driver_peak", "Driver peak phase current", sizing["i_peak_a"], drv["i_peak_limit_a"], "A", "max",
                      "i_peak against the DRV8316 8 A peak, for bursts well under a second", "datasheet", ["module:driver"], ""))
    cks.append(CK.chk("check:elec.driver_vmax", "Bus voltage against the driver's overvoltage cut-off", req["bus_v"] * 1.05, 32.5, "V", "max",
                      "24 V +5 % (charged 6S pack at 25.2 V) against the DRV8316 OVP minimum of 32.5 V", "datasheet", ["module:driver", "req:bus_v"], ""))
    # power budgets
    i5 = I5_XIAO + (I33_ENC + (I33_OENC if "oenc" in by else 0) + (I33_CAN if "can" in by else 0)) * 3.3 / 5.0 / 0.9
    buck_i = library()["d45v5f5"]["i_out_a"]
    cks.append(CK.chk("check:elec.power_5v", "5 V rail load against the regulator", i5, buck_i, "A", "max",
                      f"XIAO {I5_XIAO} A (with Wi-Fi bursts) plus the 3.3 V sensors through the XIAO's regulator (all estimates) against the Pololu D45V5F5's 0.5 A", "estimate",
                      ["module:buck", "module:mcu"], ""))
    v_sch = 5.0 - 0.35
    cks.append(CK.chk("check:elec.schottky_drop", "5 V at the microcontroller after the isolation diode", v_sch, 4.5, "V", "min",
                      "5.0 V regulator output minus about 0.35 V for a 1N5819 at 0.3 A (typical), against the XIAO's 4.5 V minimum input", "estimate", ["module:d5v"], ""))
    cap_ok = library()["cap-470u-50v"]["name"]
    cks.append(CK.chk("check:elec.power_24v", "24 V peak bus current against the supply wire", op["i_bus_peak"], hw["0.8"]["i_max_a"], "A", "max",
                      f"P = 1.5 R i_peak^2 + Kt i_peak w_motor at {req['speed_min_rad_s']} rad/s output ({op['p_peak_w']:.0f} W) over V x 0.95; XT30 is rated 15 A", "estimate",
                      ["net:VM", "module:xt30", "req:bus_v"], ""))
    cks.append(CK.chk("check:elec.bulk_cap", "Capacitance at the regulator input", 470.0, 33.0, "uF", "min", "Pololu D45V5F5 needs at least 33 uF at VIN; the 470 uF bulk cap is on the same net", "datasheet",
                      ["module:cap", "module:buck"], ""))
    # spice
    sp = el["spice"]
    if sp.get("ok"):
        cks.append(CK.chk("check:elec.bus_ripple", "Bus ripple at the driver pins (ngspice)", sp["ripple_pp_v"], 1.0, "V pp", "max",
                          f"ngspice transient: 24 V supply (50 mohm, 1 uH cable), XT30, the carrier's wires (R and L from the routed copper), 470 uF (60 mohm ESR) and 10 uF on the driver, "
                          f"load a {sp['pulse_a']:.1f} A pulse train at {sp['f_pwm_hz'] / 1000:.0f} kHz, duty {sp['duty']:.2f} (mean {op['i_bus_peak']:.2f} A)", "estimate",
                          ["module:cap", "net:VM"], "spice/trace.json"))
        cks.append(CK.chk("check:elec.bus_sag", "Lowest bus voltage at the driver pins (ngspice)", sp["v_min"], max(8.0, 0.9 * req["bus_v"] - 1.0), "V", "min",
                          "same simulation; the driver stops below 8 V", "estimate", ["module:driver", "net:VM"], "spice/trace.json"))
        cks.append(CK.chk("check:elec.cap_ripple_current", "Ripple current in the bulk capacitor (ngspice)", sp["i_cap_rms_a"], 3.0, "A rms", "max",
                          "same simulation, rms current through the 470 uF (typical low-ESR 470 uF/50 V rating about 2 to 3 A at 100 kHz: estimate, read your capacitor's datasheet)", "estimate",
                          ["module:cap"], "spice/trace.json"))
    else:
        cks.append(CK.chk("check:elec.bus_ripple", "Bus ripple at the driver pins (ngspice)", None, 1.0, "V pp", "max", "the ngspice run failed: " + sp.get("error", "?"), "unknown", ["module:cap"], ""))
    cks.extend(SG.checks(el["surge"], el["surge_spice"], CK.chk))
    # phase wires against the angle sensor lines
    d = CK.phase_enc_distance(wires)
    cks.append(CK.chk("check:elec.phase_enc_distance", "Closest approach of a motor phase wire to an angle-sensor line", d, CK.PHASE_ENC_MIN_MM, "mm", "min",
                      "plan-view distance between the phase wires and SSI CSN/CLK/DO wires on either face; limit is a design rule (5 mm), the carrier has no shield", "calculated",
                      ["net:M1", "net:M2", "net:M3", "net:SSI_CLK"], ""))
    # heights
    through = ("power_in", "can_out")                       # plugs that stand in an opening of the rear cap (the mechanics cut it)
    rear_h = max((r["standoff"] + r["height"], r["key"]) for r in recs if r["side"] == "rear" and not r["bodyless"] and r["role"] not in through)
    cks.append(CK.chk("check:elec.height_rear", "Tallest part on the rear face (parts that stay inside the bay)", rear_h[0], layout["board_rear_height_mm"], "mm", "max",
                      f"module standoff plus body height; tallest is {rear_h[1]}; library heights, the PCB thickness is included in them", "datasheet", [f"module:{rear_h[1]}"], ""))
    thr = [(r["standoff"] + r["height"], r["key"]) for r in recs if r["side"] == "rear" and not r["bodyless"] and r["role"] in through]
    if thr:
        t = max(thr)
        room = layout["z"]["board"][0] - layout["z"]["rear_cap"][0]
        cks.append(CK.chk("check:elec.height_rear_plugs", "Plugs that stand in an opening of the rear cap: top of the tallest above the carrier", t[0], room, "mm", "max",
                          f"standoff plus body height of the {t[1]}; the bay is {layout['board_rear_height_mm']} mm and the cap another {layout['z']['rear_cap'][1] - layout['z']['rear_cap'][0]:.1f} mm, so the plug "
                          f"{'ends inside the opening' if t[0] <= room else 'would stand out of the cap'} (room {room:.1f} mm to the outer face). The cap needs an opening for it (connectors.json).", "datasheet",
                          [f"module:{t[1]}"], "connectors.json", warn_at=0.0))
    enc_r = by["enc"]
    cks.append(CK.chk("check:elec.height_front", "Angle sensor board top above the carrier's front face", enc_r["standoff"] + enc_r["height"], layout["board_front_height_mm"], "mm", "max",
                      "standoff needed for a 1.0 mm gap to the magnet plus the board's thickness", "calculated", ["module:enc"], ""))
    cks.append(CK.chk("check:elec.enc_standoff", "Angle sensor board standoff (room for the iron and the pins)", enc_r["standoff"], 1.0, "mm", "min",
                      f"chip must sit 1.0 mm under the magnet face at z={enc['magnet_face_z']:.1f}: standoff = {enc['chip_z']:.1f} - {enc['z_board_front']:.1f} - board thickness {enc_r['height']:.1f}",
                      "calculated", ["module:enc"], ""))
    pin_len = enc_r["standoff"] + layout["board_thickness_mm"] + TAIL_MM
    cks.append(CK.chk("check:elec.enc_pin_length", "Header pin length needed under the angle sensor board", pin_len, 6.0, "mm", "max",
                      "standoff + 3 mm carrier + 0.5 mm: the pin is cut nearly flush with the far face and soldered in the pocket; a standard long-leg header has 6 mm below the board",
                      "calculated", ["module:enc"], ""))
    cks.append(CK.chk("check:elec.enc_outline", "Angle sensor board outline is a guess: measure it", None, None, "", "info",
                      "library size 22 x 22 x 3 mm and pin positions are flagged unknown in library/modules.json; edit the library (or the param electronics.enc_size_mm) after measuring with calipers. "
                      "The carrier footprint, ledges and the pin holes all follow it.", "unknown", ["module:enc"], "", domain="model"))
    cks[-1]["status"] = "warn"
    # mirror proof and mechanical items
    cks.append(CK.chk("check:elec.mirror", "Mirrored pinout of rear-face modules (2D formula against a 3D rotation)", mirror_err, 1e-6, "mm", "max",
                      f"every pin of all {len(recs)} modules: board position by the mirror-aware formula against an independent 3D rotation (flip 180 deg about the module's y axis); "
                      f"tests/test_elec.py also compares with pcbnew's own Flip()", "calculated", [r["id"] for r in recs], ""))
    mcu = by["mcu"]
    uc = math.hypot(*mcu["usb"]["centre"]); ut = math.hypot(*mcu["usb"]["tip"])
    ang = math.degrees(math.acos(max(-1, min(1, (mcu["usb"]["tip"][0] * (mcu["usb"]["tip"][0] - mcu["usb"]["centre"][0]) + mcu["usb"]["tip"][1] * (mcu["usb"]["tip"][1] - mcu["usb"]["centre"][1]))
                                          / (ut * math.dist(mcu["usb"]["tip"], mcu["usb"]["centre"]) + 1e-9)))))
    cks.append(CK.chk("check:elec.usb_direction", "USB-C end points out towards the rim", ang, 30.0, "deg", "max",
                      f"angle between the USB direction and the radial direction at its tip ({ut:.1f} mm from the axis, rim {R:.0f} mm)", "calculated", ["module:mcu"], ""))
    cks.append(CK.chk("check:elec.placement", "Module placement rules (rim, screws, overlaps, pin tails)", pdetail["penalty"] - pdetail["pen"].get("oenc_lobe", 0.0) - pdetail["pen"].get("usb_angle", 0.0) - pdetail["pen"].get("usb_depth", 0.0), 0.5, "penalty", "max",
                      "all hard placement penalties of the annealer: modules inside the rim, clear of the 4 screw keepouts, no two bodies overlapping on a face, no pin tail under another body",
                      "calculated", [r["id"] for r in recs], ""))
    cks.append(CK.chk("check:elec.through_holes", "Hand-bent through-holes (a wire changing face)", len(holes), 30, "holes", "max",
                      "number of places where a wire changes face other than at a component pin; every one is bent through a 1.0 or 1.3 mm hole by hand", "calculated", [], ""))
    cks.append(CK.chk("check:elec.wire_total", "Total bare wire to cut", sum(w["cut_mm"] for w in wires) / 1000.0, None, "m", "info",
                      "sum of all cut lengths including 3 mm solder tails", "calculated", [], ""))
    cks.append(CK.chk("check:elec.gerbers", "Gerber files for ordering the same layout as a real PCB", len(gerbers["files"]), 8, "files", "min",
                      "kicad-cli export: copper, silk, mask, edge, drill. Tracks are 0.7 and 1.0 mm wide, so any fab's standard rules accept them.", "calculated", [], "gerbers.zip"))
    cks.append(CK.chk("check:elec.schematic_erc", "KiCad schematic: ERC violations", sch.get("n", 99), 0, "violations", "max",
                      "kicad-cli sch erc on the generated schematic (a label on every pin; pins are passive, so this proves connectivity and dangling labels, not electrical sense)",
                      "calculated", [], "erc.json"))
    cks.append(CK.chk("check:elec.schematic_vs_board", "Schematic nets against the routed board's nets", len(sch.get("mismatches", [])) + len(sch.get("board_mismatches", [])), 0, "mismatches", "max",
                      f"netlist exported from the schematic compared with the net of each of the {sch.get('board_pads_checked', 0)} pads in the routed .kicad_pcb", "calculated", [], "erc.json"))
    cks.append(CK.chk("check:elec.ground_link", "Power ground and signal ground are one ground on the driver board (assumed)", None, None, "", "info",
                      "the carrier keeps PGND (0.8 mm: supply, capacitor, TVS, driver power pin, regulator) and GND (0.5 mm: logic, sensors, CAN) as two nets and joins them only inside the "
                      "SimpleFOC Mini, whose header GND pins share its one ground plane (board file: the mounting holes and the GND header are the same net; not measured). "
                      "Beep driver.PGND to driver.GND1 before powering; if it does not, add one short wire.", "estimate", ["net:PGND", "net:GND", "module:driver"], ""))
    cks[-1]["status"] = "warn"
    if "can" in by:
        cks.append(CK.chk("check:elec.can_supply", "CAN transceiver board may be fed from 3.3 V", None, None, "", "info",
                          "The Adafruit CAN Pal makes the transceiver's 5 V itself with a charge pump; Adafruit's own wiring guide feeds its VCC pin from 3.3 V "
                          "(learn.adafruit.com/adafruit-can-pal).", "datasheet", ["module:can", "net:3V3"], ""))
        cks[-1]["status"] = "pass"
    if not gr.get("tries"):
        return cks
    router_note = "; ".join(f"{c['name']}: {'clean' if c['drc']['clean'] else 'not clean'}, {c['vias']} holes, {c['length_mm']:.0f} mm" for c in cands)
    cks.append(CK.chk("check:elec.second_router", "Second opinion: own grid router completed the board", 1 if gr.get("ok") else 0, 1, "", "min",
                      f"Freerouting and the own A* grid router both try the same board and kicad-cli judges each. {router_note}. "
                      f"Own router: {'finished' if gr.get('ok') else 'did NOT finish within ' + str(int(gr.get('seconds', 0))) + ' s (' + str(gr.get('tries', 0)) + ' tries)'}.",
                      "calculated", [], "drc.json"))
    cks[-1]["status"] = "pass" if gr.get("ok") else "warn"
    return cks


# ---------------------------------------------------------------------------------------------------------------------
def make_entities(sizing, req, recs, nets, wires, holes, P, op, pin_map, el, cks, enc, mods):
    E = []
    plain = {r["key"]: r["title"] for r in recs}
    for r in recs:
        dep = []
        if r["key"] in ("driver", "xt30", "cap", "tvs"):
            dep.append("req:bus_v")
        if r["key"] in ("can", "canout"):
            dep.append("req:can_bus")
        if r["key"] == "oenc":
            dep.append("req:output_encoder")
        note = f"{r['name']}, {r['side']} face"
        if r["key"] == "enc":
            note += f"; standoff {r['standoff']:.1f} mm for a 1.0 mm gap to the magnet. MEASURE ME: outline and pin positions are not known"
        E.append({"id": r["id"], "title": r["title"], "domain": "electrical", "value": f"{r['name']}", "unit": "", "note": note + ". " + " ".join(r["notes"][:2]),
                  "confidence": "unknown" if r["key"] == "enc" else (r["confidence"] if r["confidence"] in ("datasheet", "measured", "vendor", "calculated", "estimate", "unknown") else "estimate"),
                  "source": "library/modules.json", "depends_on": dep})
        for p in r["pads"]:
            E.append({"id": f"pin:{r['key']}.{p['pin']}", "title": f"{p['label']} pin of the {r['title'].lower()}", "domain": "electrical", "value": p["net"], "unit": "",
                      "note": f"on the {p['layers']} face of the carrier at ({p['x']:.1f}, {p['y']:.1f}) mm" + ("; soldered to a short wire on the module's underside first" if p["back_pad"] else ""),
                      "confidence": "datasheet" if not r["builtin"] and r["key"] != "enc" else "unknown" if r["key"] == "enc" else "estimate", "source": "library/modules.json",
                      "depends_on": [r["id"]]})
    for n in nets:
        pins = [f"pin:{s}" for s in n.pins]
        E.append({"id": f"net:{n.key}", "title": n.title, "domain": "electrical", "value": round(n.current_a, 3), "unit": "A",
                  "note": f"{n.wire_mm} mm wire; pins {', '.join(n.pins)}", "confidence": "estimate" if n.kind in ("power", "phase", "ground") else "datasheet",
                  "source": "docs/research/checks.json pin plan", "depends_on": pins + (["req:bus_v"] if n.key in ("VM", "PGND") else [])})
        if n.signal:
            E.append({"id": f"signal:{n.signal}", "title": n.title, "domain": "electrical", "value": pin_map.get(n.signal, ""), "unit": "",
                      "note": f"firmware signal {n.signal} on {pin_map.get(n.signal, '?')}", "confidence": "datasheet", "source": "docs/research/checks.json pin plan",
                      "depends_on": [f"net:{n.key}"]})
    titles = {n.key: n.title for n in nets}
    for w in wires:
        E.append({"id": w["id"], "title": f"Wire {w['id'].split(':')[1]}: {titles[w['net']].lower()}, {w['a']} to {w['b']} ({w['side']} face)", "domain": "electrical",
                  "value": round(w["cut_mm"], 1), "unit": "mm", "note": f"{w['w']} mm bare tinned copper, {w['r_mohm']:.1f} mohm, +{w['rise_k']:.2f} K at continuous current",
                  "confidence": "calculated", "source": "electronics/electronics.json", "depends_on": [f"net:{w['net']}"] + [f"pin:{x}" for x in (w["a"], w["b"]) if "." in x]})
    for h in holes:
        E.append({"id": f"pin:{h['id']}", "title": f"Through-hole {h['id']} where a {h['net']} wire passes to the other face", "domain": "electrical", "value": h["drill"], "unit": "mm",
                  "note": f"at ({h['x']:.1f}, {h['y']:.1f}) mm", "confidence": "calculated", "source": "", "depends_on": [f"net:{h['net']}"]})
    for c in cks:
        E.append({"id": c["id"], "title": c["title"], "domain": "electrical", "value": c["value"], "unit": c["unit"], "note": c["method"], "confidence": c["confidence"],
                  "source": c["evidence"], "depends_on": list(c["entities"])})
    seen, out = set(), []
    for e in E:
        if e["id"] not in seen:
            seen.add(e["id"]); out.append(e)
    return out
