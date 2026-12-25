"""Build studio/fixture/data: an EXAMPLE data set in the exact format of ARCHITECTURE.md, for developing the studio without the pipeline.

It is not a design result. Every design in it carries "fixture": true in data/index.json and the studio then shows "Example data" on every screen.
Numbers come from the closed-form formulas in the architecture note where that is cheap (torque, copper loss, Lewis bending, step and Bode data);
the rest (prices, masses, print time) are plausible round figures. The real pipeline replaces all of it.

Run:  uv run python studio/fixture/make_fixture.py
"""
from __future__ import annotations
import hashlib, json, math, shutil, sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(Path(__file__).parent)]
import geometry  # noqa: E402
from knuckle.schema import (Anchor, Check, DesignIntent, DesignPoint, Electronics, Entity, Layout, Manifest, Message, Module, Net,  # noqa: E402
                            Part, Plant, JointRequirements, StageRecord, Thread, Wire)

OUT = Path(__file__).parent / "data"
DESIGN = "knuckle-one"
RHO = {"PETG": 1.25e-3, "steel": 7.85e-3, "steel_dark": 7.6e-3, "copper": 6.0e-3, "magnet": 7.5e-3, "fr4": 2.6e-3}   # g/mm3


def dump(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    if hasattr(obj, "model_dump"): obj = obj.model_dump(mode="json")
    path.write_text(json.dumps(obj, indent=1, ensure_ascii=False))


def lewis(face, torque, zs=12, m=1.0, n=3, Y=0.25, k=1.12):
    return torque / (zs * m / 2000) / n / (face * m * Y) * k


def control_data(pl, ratio):
    """Velocity loop: PI on the lumped inertia with 1.2 ms of total delay, as Bode data and a step response. Closed form."""
    J = pl["J_rotor"] + (pl["J_out"] + pl["arm_J"] + pl["payload_m"] * pl["arm_l"] ** 2) / ratio ** 2
    wc = 2 * math.pi * 22; Kt = pl["Kt"]; kp = wc * J / Kt; ki = kp * wc / 6; Td = 0.0012
    w = np.logspace(0, 4, 181); s = 1j * w
    L = (kp + ki / s) * Kt / (J * s) * np.exp(-s * Td) / (1 + s / 3000)
    mag = 20 * np.log10(abs(L)); ph = np.degrees(np.unwrap(np.angle(L)))
    i = int(np.argmin(abs(mag))); j = int(np.argmin(abs(ph + 180)))
    dt = 2e-4; t = np.arange(0, 0.12, dt); y = np.zeros_like(t); u = np.zeros_like(t); integ = 0.0; buf = [0.0] * int(Td / dt)
    for k in range(1, len(t)):
        e = 60.0 - buf[0]; integ += e * dt; iq = np.clip(kp * e + ki * integ, -6.5, 6.5)
        if abs(iq) >= 6.5: integ -= e * dt
        y[k] = y[k - 1] + dt * (Kt * iq - 0.0135 * np.tanh(y[k - 1] / 2)) / J; u[k] = iq; buf = buf[1:] + [y[k]]
    r = lambda a, n=4: [float(f"{x:.{n}g}") for x in a]
    return {
        "bode": [{"id": "plot:bode.velocity", "title": "Velocity loop, open loop", "w": r(w), "mag_db": r(mag), "phase_deg": r(ph),
                  "margins": {"gm_db": round(-mag[j], 1), "pm_deg": round(180 + ph[i], 1), "w_gc": round(w[i], 1)}}],
        "steps": [{"id": "plot:step.velocity", "title": "Motor speed after a 60 rad/s step", "unit": "rad/s", "t": r(t[::3]),
                   "series": [{"name": "Commanded", "y": [0.0] + [60.0] * (len(t[::3]) - 1)}, {"name": "Simulated speed", "y": r(y[::3])}]},
                  {"id": "plot:step.current", "title": "Current during the step", "unit": "A", "t": r(t[::3]), "series": [{"name": "Current iq", "y": r(u[::3])}]}],
        "gains": {"vel_kp": {"value": round(kp, 4), "unit": "A s/rad", "note": "22 Hz bandwidth"}, "vel_ki": {"value": round(ki, 3), "unit": "A/rad", "note": ""}},
        "blocks": [], "links": [],
    }, dict(pm=round(180 + ph[i], 1), gm=round(-mag[j], 1))


def variant(vid, parent, title, created, face, layer_h, params):
    sizing = json.loads((ROOT / "fixtures/sizing.json").read_text())
    layout = json.loads((ROOT / "fixtures/layout.json").read_text())
    plant = json.loads((ROOT / "fixtures/plant.json").read_text())
    pl = {k: v["value"] for k, v in plant["params"].items()}
    folder = OUT / DESIGN / vid
    parts, wires = geometry.build(sizing, layout, face)
    dface = face - 13
    sizing["reducer"]["face_mm"] = face
    layout["length_mm"] += dface; layout["z"]["reducer"][1] += dface; layout["z"]["output"] = [z + dface for z in layout["z"]["output"]]
    ratio, eta, Kt, R = sizing["ratio"], pl["eta"], pl["Kt"], pl["R"]
    t_pk = Kt * pl["i_peak"] * ratio * eta - pl["tc_out"]; t_ct = Kt * pl["i_cont"] * ratio * eta - pl["tc_out"]
    w_max = (24 / math.sqrt(3) - R * pl["i_cont"]) / (2 / 3 * Kt) / ratio * 0.92
    loss = 1.5 * R * pl["i_cont"] ** 2; Tw = 25 + loss * 1.35 * (pl["R_wh"] + pl["R_ha"]) * 1.45
    bend = lewis(face, Kt * pl["i_peak"])
    ctrl, mar = control_data(pl, ratio)
    backlash, print_h = 0.52, 14.6 + 0.35 * dface

    plist, items, mass = [], {}, 0.0
    for pid, (m, d) in parts.items():
        g = m.volume() * RHO[d["material"]] * (0.62 if d["kind"] == "printed" else 1.0); mass += g
        items[pid] = m
        plist.append(Part(id=pid, name=d["name"], kind=d["kind"], role=d.get("role", "fixed"), index=d.get("index", 0), qty=d.get("qty", 1),
                          material=d["material"], mass_g=round(g, 1), files={"glb": pid}, explode=(0, 0, d["explode"])).model_dump(mode="json"))
    for sub in ("mechanics", "carrier"): (folder / sub).mkdir(parents=True, exist_ok=True)
    geometry.scene(items).export(folder / "mechanics" / "assembly.glb")
    geometry.scene(wires).export(folder / "carrier" / "wires.glb")
    dump(folder / "mechanics/assembly.json", {"parts": plist})
    C = (sizing["reducer"]["zs"] + sizing["reducer"]["zp"]) / 2 * sizing["reducer"]["module"]
    dump(folder / "mechanics/mechanics.json", {"mass_g": round(mass), "backlash_deg": backlash, "interference": [], "kinematics": {
        "type": "planetary", "ratio": ratio, "zs": 12, "zp": 30, "zr": 72,
        "planet_axes_mm": [[round(C * math.cos(a), 4), round(C * math.sin(a), 4)] for a in (0, 2 * math.pi / 3, 4 * math.pi / 3)],
        "encoder_axis_mm": [44, 0], "encoder_ratio": 3}})
    dump(folder / "size/sizing.json", DesignPoint(**sizing)); dump(folder / "layout/layout.json", Layout(**layout)); dump(folder / "plant/plant.json", Plant(**plant))
    dump(folder / "control/control.json", ctrl)

    mods = [("mcu", "xiao-esp32s3", "rear", 0, -27), ("driver", "simplefoc-mini-v23", "rear", -19, 9), ("can", "sn65hvd230", "rear", 18, -8),
            ("buck", "buck-5v", "rear", 14, 17), ("encoder", "mt6701", "front", 0, 0)]
    wl, nets = [], {}
    for wid, (pts, r, side, (net, a, b)) in geometry.WIRES.items():
        L = sum(math.dist(p, q) for p, q in zip(pts, pts[1:])) + 8
        kind = {"net:VM": "power", "net:5V": "power", "net:GND": "ground"}.get(net, "phase" if net.startswith("net:PH") else "signal")
        amps = {"power": 2.2, "ground": 2.2, "phase": 3.5, "signal": 0.02}[kind]
        nets[net] = Net(id=net, pins=[a, b], wire_mm=r * 2, current_a=amps, kind=kind)
        rm = L * (0.0342 if r > .3 else 0.0876)
        wl.append(Wire(id=wid, net=net, side=side, path=pts, a=a, b=b, cut_mm=round(L, 1), r_mohm=round(rm, 2), rise_k=round(amps ** 2 * rm * 0.9, 1)))
    dump(folder / "electronics/electronics.json", Electronics(modules=[Module(id=f"module:{n}", library_id=l, side=s, x=x, y=y, rot_deg=0, pins={}) for n, l, s, x, y in mods],
                                                              nets=list(nets.values()), wires=wl, pin_map={"PWM_A": "D0", "PWM_B": "D1", "PWM_C": "D2"}))

    # ------------------------------------------------------------------ checks
    checks = []
    def ck(cid, dom, title, value, limit, unit, sense, method, ents, conf="calculated", evidence="", warn=0.08, status=None):
        margin = None
        if value is not None and limit:
            margin = (limit - value) / limit if sense == "max" else (value - limit) / limit
            margin = round(margin, 3)
        st = status or ("unknown" if margin is None else "fail" if margin < 0 else "warn" if margin < warn else "pass")
        checks.append(Check(id=f"check:{cid}", domain=dom, title=title, value=None if value is None else round(value, 3), limit=limit, unit=unit, sense=sense, status=st,
                            margin=margin, method=method, confidence=conf, entities=ents, evidence=evidence))
    ck("torque.peak", "mechanical", "Peak torque at the output", t_pk, 3.0, "Nm", "min", "Torque constant x peak current x ratio x efficiency, minus Coulomb friction.", ["req:torque_peak_nm", "param:motor.Kt", "part:motor_bell"], warn=0.02)
    ck("torque.cont", "mechanical", "Continuous torque at the output", t_ct, 1.2, "Nm", "min", "Same sum at the current the winding can hold for ever.", ["req:torque_cont_nm", "param:motor.i_cont"])
    ck("speed", "mechanical", "Speed while delivering continuous torque", w_max, 12.0, "rad/s", "min", "Bus voltage over back-EMF, less the winding drop and 8 % for the driver.", ["req:speed_min_rad_s", "param:reducer.ratio"])
    ck("size.od", "mechanical", "Outside diameter", 90.0, 95.0, "mm", "max", "Measured on the finished assembly, encoder lobe not counted.", ["req:od_max_mm", "part:ring"], warn=.03)
    ck("size.length", "mechanical", "Length, rear face to output", layout["length_mm"], 100.0, "mm", "max", "Measured on the finished assembly.", ["req:length_max_mm", "part:output"], warn=.02)
    ck("mass", "mechanical", "Total mass", mass, 850.0, "g", "max", "Volume of every part times density, infill counted.", ["req:mass_max_g"])
    ck("backlash", "mechanical", "Play at the output, new", backlash, 1.0, "deg", "max", "Flank clearance of both meshes, added at the output radius.", ["req:backlash_max_deg", "param:reducer.clearance_mm"], "estimate")
    ck("stress.sun_bending", "mechanical", "Sun tooth bending at peak torque", bend, 9.6, "MPa", "max", "Lewis beam formula, three planets sharing the load equally, 12 % uneven load.", ["part:sun", "param:reducer.face_mm", "param:gears.material"], "estimate", warn=0.10)
    ck("stress.housing", "mechanical", "Housing stress at peak torque", 6.8, 14.0, "MPa", "max", "Finite elements on the ring housing, layers in the weak direction.", ["part:ring"])
    ck("interference", "mechanical", "Parts that overlap", 0.0, 0.5, "mm3", "max", "Boolean intersection of every pair of neighbouring parts.", ["part:sun", "part:planet_1", "part:ring"])
    ck("thermal.winding", "thermal", "Winding temperature, continuous load", Tw, 110.0, "C", "max", "Two-body heat model with the cap closed, 25 C room.", ["part:motor_windings", "req:ambient_c", "param:motor.i_cont"], "estimate", warn=0.16)
    ck("thermal.gears", "thermal", "Gear temperature, continuous load", 47.0, 58.0, "C", "max", "Heat model: gears sit at housing temperature plus friction heat.", ["part:sun", "param:gears.material"], "estimate", warn=0.1)
    ck("wire.rise", "electrical", "Hottest wire above the bay", max(w.rise_k for w in wl), 25.0, "K", "max", "Resistance of the cut length times current squared, 0.8 mm wire in a printed channel.", ["wire:W14", "net:PH_B"])
    ck("carrier.wall", "electrical", "Thinnest wall between two channels", 0.84, 0.8, "mm", "min", "Measured in 3D on the finished carrier.", ["part:carrier"], warn=0.03)
    ck("carrier.drc", "electrical", "KiCad rule violations", 0.0, 0.5, "", "max", "KiCad design-rule check with channel widths encoded as rules.", ["part:carrier"])
    ck("encoder.outline", "electrical", "Motor encoder board fits its pocket", None, None, "mm", "info", "The seller gives no drawing. Measure the board when it arrives, then type the size in.", ["module:encoder"], "unknown", status="unknown")
    ck("control.pm", "control", "Phase margin, velocity loop", mar["pm"], 45.0, "deg", "min", "Read off the open-loop Bode plot, with the full sensor and calculation delay.", ["plot:bode.velocity", "param:control.vel_bw_hz"])
    ck("control.gm", "control", "Gain margin, velocity loop", mar["gm"], 6.0, "dB", "min", "Read off the open-loop Bode plot.", ["plot:bode.velocity"])
    ck("learn.swingup", "learning", "Swing-up success over 200 episodes", 96.5, 90.0, "%", "min", "Random payload, friction and play in every episode.", ["block:policy.swingup"], warn=0.02)
    ck("model.referee", "model", "Rust plant against MuJoCo, worst angle error", 0.31, 1.0, "deg", "max", "Same inputs for 5 s, friction and play matched.", ["block:plant"])
    ck("print.time", "print", "Printing time, all plates", print_h, 24.0, "h", "max", "Bambu Studio slicer estimate, 0.2 mm layers.", ["param:print.layer_mm"])
    bom = 141.6 + dface * 0.12
    ck("cost.bom", "cost", "Parts and filament", bom, 170.0, "GBP", "max", "Sum of the parts list, one unit, tax included.", ["req:bom_max_gbp"], "vendor")

    # ------------------------------------------------------------------ entities
    E: list[Entity] = []
    def en(eid, title, dom, value=None, unit="", conf=None, dep=(), note="", source=""):
        E.append(Entity(id=eid, title=title, domain=dom, value=value, unit=unit, confidence=conf, depends_on=list(dep), note=note, source=source))
    req = JointRequirements()
    names = dict(torque_peak_nm=("Peak torque wanted", "Nm"), torque_peak_s=("Peak torque held for", "s"), torque_cont_nm=("Continuous torque wanted", "Nm"),
                 speed_min_rad_s=("Speed wanted under load", "rad/s"), bus_v=("Supply voltage", "V"), od_max_mm=("Largest diameter", "mm"), length_max_mm=("Longest length", "mm"),
                 mass_max_g=("Heaviest mass", "g"), backlash_max_deg=("Most play allowed", "deg"), bom_max_gbp=("Budget", "GBP"), ambient_c=("Room temperature", "C"),
                 arm_length_m=("Arm length", "m"), payload_kg=("Payload", "kg"), can_bus=("CAN bus", ""), output_encoder=("Knows its true output angle", ""))
    for k, (t, u) in names.items(): en(f"req:{k}", t, "requirements", getattr(req, k), u)
    en("param:motor.choice", "Motor", "sizing", "MAD 5010, 110 KV", "", "datasheet", ["req:torque_peak_nm", "req:torque_cont_nm", "req:od_max_mm", "req:bom_max_gbp"], "The only candidate with independently measured constants.")
    en("param:motor.Kt", "Torque per ampere", "control", Kt, "Nm/A", "measured", ["param:motor.choice"], "Per ampere of phase-current amplitude.")
    en("param:motor.R", "Winding resistance", "thermal", R, "ohm", "measured", ["param:motor.choice"])
    en("param:motor.i_peak", "Peak current", "control", 6.5, "A", "calculated", ["module:driver", "req:torque_peak_nm", "param:motor.Kt", "param:reducer.ratio"])
    en("param:motor.i_cont", "Continuous current", "thermal", 3.5, "A", "estimate", ["param:motor.R", "param:thermal.R_ha", "req:ambient_c"], "Set by heat, not by the driver.")
    en("param:reducer.type", "Reducer type", "mechanical", "planetary", "", "calculated", ["req:backlash_max_deg", "req:torque_peak_nm"])
    en("param:reducer.ratio", "Gear ratio", "mechanical", 7, ": 1", "calculated", ["param:reducer.type", "req:speed_min_rad_s", "req:torque_peak_nm", "param:motor.Kt"])
    en("param:reducer.module", "Tooth size (module)", "mechanical", 1.0, "mm", "calculated", ["param:reducer.ratio", "req:od_max_mm"])
    en("param:reducer.face_mm", "Gear width", "mechanical", face, "mm", "calculated", ["param:reducer.module", "req:length_max_mm"])
    en("param:reducer.clearance_mm", "Gap between tooth flanks", "mechanical", 0.05, "mm", "estimate", ["param:reducer.module", "param:print.layer_mm"], "Depends on the printer. Print the test gears first.")
    en("param:reducer.eta", "Gearbox efficiency", "mechanical", eta, "", "estimate", ["param:reducer.type", "param:gears.material"], "Nobody has measured this gearbox. 0.70 to 0.92 is possible.")
    en("param:reducer.friction", "Friction at the output", "mechanical", pl["tc_out"], "Nm", "estimate", ["param:reducer.face_mm", "param:reducer.clearance_mm", "part:bearing_output"], "Measure it: hang a small weight on the arm until it just moves.")
    en("param:gears.material", "Gear plastic", "mechanical", "PETG", "", "datasheet", ["req:ambient_c"])
    en("param:thermal.R_ha", "How well the housing sheds heat", "thermal", pl["R_ha"], "K/W", "estimate", ["part:motor_shell", "part:mount"], "Still air, no fan.")
    en("param:control.vel_bw_hz", "Velocity loop bandwidth", "control", 22, "Hz", "calculated", ["param:motor.Kt", "param:plant.inertia", "module:encoder"])
    en("param:plant.inertia", "Inertia the motor feels", "control", 2.9e-4, "kg m2", "calculated", ["part:motor_bell", "part:sun", "param:reducer.ratio", "req:payload_kg", "req:arm_length_m"])
    en("param:print.layer_mm", "Layer height", "print", layer_h, "mm", "calculated", [])
    up = {"part:sun": ["param:reducer.module", "param:reducer.face_mm", "param:gears.material", "part:motor_bell"], "part:ring": ["param:reducer.module", "param:reducer.face_mm", "param:gears.material", "req:od_max_mm"],
          "part:carrier": ["module:mcu", "module:driver", "module:can", "module:buck", "module:encoder", "req:od_max_mm"], "part:mount": ["param:motor.choice"],
          "part:motor_shell": ["param:motor.choice", "req:od_max_mm"], "part:output": ["part:planet_1", "part:bearing_output", "param:reducer.face_mm"], "part:front_cap": ["part:bearing_output", "part:encoder_pinion"],
          "part:rear_cap": ["part:carrier", "module:mcu"], "part:encoder_pinion": ["req:output_encoder", "part:output"], "part:motor_bell": ["param:motor.choice"], "part:motor_stator": ["param:motor.choice"],
          "part:motor_windings": ["param:motor.choice"], "part:motor_magnets": ["param:motor.choice"], "part:encoder_magnet": ["module:encoder"], "part:bearing_output": ["req:od_max_mm"]}
    for p in plist:
        if not p["id"].startswith("part:"): continue
        d = up.get(p["id"], ["param:reducer.module", "param:reducer.face_mm", "param:gears.material"] if "planet" in p["id"] and "bearing" not in p["id"] else ["part:planet_1"] if "bearing" in p["id"] else ["part:front_cap"])
        en(p["id"], p["name"], "mechanical", p["mass_g"], "g", "calculated" if p["kind"] == "printed" else "datasheet", d, note={"printed": "Printed", "bought": "Bought", "fastener": "Hardware"}[p["kind"]] + ", " + p["material"].replace("_dark", "") + ".")
    en("module:mcu", "Microcontroller board", "electrical", "XIAO ESP32-S3", "", "datasheet", ["req:can_bus"])
    en("module:driver", "Motor driver board", "electrical", "SimpleFOC Mini v2.3", "", "vendor", ["param:motor.choice", "req:bus_v"], "Buy v2.3 only. v1.1 overheats and has different pins.")
    en("module:can", "CAN transceiver", "electrical", "SN65HVD230", "", "datasheet", ["req:can_bus"])
    en("module:buck", "24 V to 5 V converter", "electrical", "mini buck", "", "vendor", ["req:bus_v"])
    en("module:encoder", "Motor encoder board", "electrical", "MT6701", "", "unknown", ["param:motor.choice"], "Board outline not published. Measure on arrival.")
    for n in nets.values(): en(n.id, f"Net {n.id[4:]}", "electrical", n.current_a, "A", "calculated", [f"module:{p.split('.')[0]}" for p in n.pins if not p.startswith("motor")] + (["param:motor.i_cont"] if n.kind == "phase" else []))
    for w in wl: en(w.id, f"Wire {w.id[5:]}, {w.net[4:]}", "electrical", w.cut_mm, "mm", "calculated", [w.net, "part:carrier"], f"Cut {w.cut_mm:.0f} mm, {w.side} side.")
    en("plot:bode.velocity", "Velocity loop, Bode plot", "control", None, "", "calculated", ["param:control.vel_bw_hz", "param:plant.inertia", "param:reducer.friction"])
    en("plot:step.velocity", "Speed step response", "control", None, "", "calculated", ["param:control.vel_bw_hz", "param:motor.i_peak"])
    en("block:plant", "Joint model", "model", None, "", "calculated", ["param:motor.Kt", "param:motor.R", "param:reducer.eta", "param:reducer.friction", "param:reducer.clearance_mm", "param:plant.inertia", "param:thermal.R_ha"])
    en("block:policy.swingup", "Learned swing-up", "learning", None, "", "calculated", ["block:plant", "req:payload_kg", "req:arm_length_m", "param:motor.i_peak"])
    en("block:firmware", "Firmware", "firmware", 412, "kB", "calculated", ["param:control.vel_bw_hz", "block:policy.swingup", "module:mcu"])
    en("step:12", "Screw the front cap on", "build", None, "", None, ["part:front_cap", "part:screws_front"])
    for c in checks: en(c.id, c.title, c.domain, c.value, c.unit, c.confidence, c.entities, c.method)

    metrics = dict(torque_peak_nm=t_pk, torque_cont_nm=t_ct, speed_rad_s=w_max, od_mm=90.0, length_mm=layout["length_mm"], mass_g=mass, backlash_deg=backlash, bom_gbp=bom,
                   efficiency=eta, winding_c=Tw, sun_bending_mpa=bend, print_h=print_h, phase_margin_deg=mar["pm"])
    fails = sum(c.status == "fail" for c in checks)
    metrics |= dict(checks_failed=fails, release_ok=0.0 if fails or any(c.status == "unknown" for c in checks) else 1.0)
    secs = dict(size=1.31, layout=0.02, electronics=38.4, carrier=6.2, mechanics=22.7, plant=9.6, control=3.1, learn=74.0, firmware=31.5, stress=19.8, print=66.3, bom=0.05, guide=0.4, pack=1.2)
    fresh = set(secs) if not parent else {"size", "layout", "mechanics", "stress", "print", "bom", "guide", "pack", "plant"}
    intent = DesignIntent(name=DESIGN, recipe="joint", title="Knuckle One", brief=BRIEF, params=params)
    man = Manifest(design=DESIGN, variant=vid, parent=parent, title=title, created=created, intent=intent, metrics={k: round(float(v), 4) for k, v in metrics.items()}, checks=checks, entities=E,
                   stages=[StageRecord(name=n, key=hashlib.sha256(f"{n}{face}".encode()).hexdigest()[:8], seconds=s, cached=n not in fresh, ok=True) for n, s in secs.items()],
                   files={"assembly.glb": "mechanics/assembly.glb", "assembly.json": "mechanics/assembly.json", "mechanics.json": "mechanics/mechanics.json", "wires.glb": "carrier/wires.glb",
                          "electronics.json": "electronics/electronics.json", "sizing.json": "size/sizing.json", "layout.json": "layout/layout.json", "plant.json": "plant/plant.json", "control.json": "control/control.json"})
    if not parent:                                                    # only the first version has a repair plan, so the empty state can be seen too
        shutil.copy(Path(__file__).parent / "repair.json", folder / "repair.json"); man.files["repair.json"] = "repair.json"
    dump(folder / "manifest.json", man)
    return man


BRIEF = ("A compact 3 Nm joint for a bench-top robot leg that I can print on an X1C and solder at home. 24 V, CAN bus, a 200 mm arm carrying 300 g, "
         "and it has to know its true output angle.")


def main():
    shutil.rmtree(OUT, ignore_errors=True); OUT.mkdir(parents=True)
    a = variant("v1", "", "First complete joint", "2026-12-23T15:02:00Z", 13, 0.2, {})
    b = variant("v2", "v1", "Wider gears: 13 to 16 mm", "2026-12-23T15:41:00Z", 16, 0.2, {"param:reducer.face_mm": 16})
    dump(OUT / "index.json", [{"design": DESIGN, "title": "Knuckle One", "head": "v1", "fixture": True, "variants": [
        {"id": m.variant, "title": m.title, "parent": m.parent, "created": m.created, "status": s} for m, s in ((a, "head"), (b, "proposed"))]}])

    faces = [11, 12, 13, 14, 15, 16, 17, 18]
    rows = [dict(face=f, bending=round(lewis(f, .0832 * 6.5), 2), mass=round(a.metrics["mass_g"] + (f - 13) * (b.metrics["mass_g"] - a.metrics["mass_g"]) / 3, 0), length=96 + f - 13, ok=lewis(f, .0832 * 6.5) <= 9.6 * .92 and 96 + f - 13 <= 100) for f in faces]
    best = next(i for i, r in enumerate(rows) if r["ok"])
    dump(OUT / DESIGN / "studies/face-width.json", dict(id="face-width", title="How wide should the gears be?", question="Which gear width brings tooth bending under the limit without passing 100 mm of length?",
         entity="param:reducer.face_mm", params=[dict(id="param:reducer.face_mm", values=faces)],
         columns=[dict(key="face", label="Gear width", unit="mm"), dict(key="bending", label="Tooth bending", unit="MPa"), dict(key="mass", label="Total mass", unit="g"), dict(key="length", label="Length", unit="mm"), dict(key="ok", label="All limits met", unit="")],
         rows=rows, best=best, note="15 mm passes with 7 % to spare. 16 mm is the first width with more than 8 %, which leaves room for wear, and it still fits the length.", seconds=0.8, evaluated=len(rows)))
    M = lambda who, ts, text, kind="comment", ref="": Message(author=who, ts=f"2026-12-23T{ts}:00Z", text=text, kind=kind, ref=ref)
    threads = [
        Thread(id="t1", entity="param:reducer.face_mm", variant="v1", status="answered", messages=[
            M("engineer", "15:20", "The sun tooth is over its limit. What do we gain if the gears get wider?"),
            M("knuckle", "15:21", "Bending drops in step with the width, because the same force spreads over more tooth. I swept 11 to 18 mm.", "study", "face-width"),
            M("knuckle", "15:41", "I built the 16 mm version. The tooth passes with reserve, the joint grows by 3 mm and stays under your 100 mm. Nothing in the electronics changes.", "proposal", "v2")]),
        Thread(id="t2", entity="check:thermal.winding", variant="v1", status="answered", messages=[
            M("engineer", "15:08", "Why is the winding this warm when the driver is rated for more current?"),
            M("knuckle", "15:09", "The heat has nowhere to go. At 3.5 A the copper makes about **5 W** once it is warm, and it has to cross the mount plate and leave through still air.\n\n- The driver is not the limit, the housing is.\n- Opening the motor shell more helps. A thicker mount plate makes it worse.\n- The housing resistance is an estimate, so trust the trend more than the last few degrees.", "explain")]),
        Thread(id="t3", entity="module:encoder", variant="v1", status="open", messages=[
            M("knuckle", "15:03", "The seller gives no drawing for this board. I left a 16 x 16 mm pocket with 0.4 mm of play. Measure the board when it arrives, before you print the carrier.", "flag")]),
        Thread(id="t4", entity="param:reducer.friction", variant="v1", status="open", messages=[
            M("knuckle", "15:03", "0.12 Nm is a guess from similar gearboxes, and the controller, the learned policy and the heat model all lean on it. Hang a small weight on the arm, add mass until it just moves, and type in the number.", "flag")]),
        Thread(id="t5", entity="plot:bode.velocity", anchor=Anchor(plot=(138.0, 0.0)), variant="v1", status="answered", messages=[
            M("engineer", "15:12", "Can we push the crossover higher?"),
            M("knuckle", "15:13", "A little. Each extra 10 Hz costs about 4 degrees of phase margin, from the sensor delay. Past 40 Hz the arm's own flexibility starts to matter, and that number is still an estimate.", "explain")]),
        Thread(id="t6", entity="part:ring", anchor=Anchor(point=(31.8, -31.8, 72.0)), variant="v1", status="open", messages=[
            M("engineer", "15:30", "Leave room here for a cable tie.")]),
    ]
    dump(OUT / DESIGN / "threads.json", [t.model_dump(mode="json") for t in threads])
    for m in (a, b):
        print(m.variant, {k: round(v, 2) for k, v in m.metrics.items()}, {s: sum(c.status == s for c in m.checks) for s in ("pass", "warn", "fail", "unknown")})
        ids = {e.id for e in m.entities}
        print("   links to missing entities:", sorted({d for e in m.entities for d in e.depends_on} - ids) or "none")


if __name__ == "__main__":
    main()
