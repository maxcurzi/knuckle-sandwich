"""A made-up but self-consistent upstream (size, mechanics, electronics, carrier, bom) for developing and testing the
stress, print and guide stages before the real stages exist.  Geometry comes from the sizing, nothing is claimed about it.
"""
from __future__ import annotations
import json, math
from pathlib import Path
import numpy as np
import trimesh
from . import gears, samples
from knuckle.engine import ROOT, Ctx
from knuckle.schema import DesignIntent


def _m3():
    import manifold3d as m3
    return m3


def _tm(man):
    m = man.to_mesh()
    return trimesh.Trimesh(np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts), process=True)


def _gear_mesh(z, m, pa, face, bore, z0=0.0):
    m3 = _m3()
    pts, _ = gears.involute_outline(z, m, pa)
    g = m3.Manifold.extrude(m3.CrossSection([np.asarray(pts, float)]), face).translate([0, 0, z0])
    if bore:
        g = g - m3.Manifold.cylinder(face + 2, bore / 2, bore / 2, 48, False).translate([0, 0, z0 - 1])
    return _tm(g)


def _tube(od, idd, z0, z1):
    m3 = _m3()
    return _tm(m3.Manifold.cylinder(z1 - z0, od / 2, od / 2, 96, False).translate([0, 0, z0]) -
               m3.Manifold.cylinder(z1 - z0 + 2, idd / 2, idd / 2, 96, False).translate([0, 0, z0 - 1]))


def make_upstream(root: Path, with_step=True, sizing=None):
    """Create <root>/{size,layout,mechanics,electronics,carrier,bom} and return Ctx inputs {stage: folder}."""
    root = Path(root)
    fx = ROOT / "fixtures"
    sz = sizing or json.loads((fx / "sizing.json").read_text())
    layout = json.loads((fx / "layout.json").read_text())
    folders = {n: root / n for n in ("size", "layout", "mechanics", "electronics", "carrier", "bom", "plant")}
    for f in folders.values():
        (f / "parts").mkdir(parents=True, exist_ok=True)
    (folders["size"] / "sizing.json").write_text(json.dumps(sz))
    (folders["layout"] / "layout.json").write_text(json.dumps(layout))
    (folders["plant"] / "plant.json").write_text((fx / "plant.json").read_text())
    red = sz["reducer"]
    m, zs, zp, zr, face, pa = red["module"], int(red["zs"]), int(red["zp"]), int(red["zr"]), red["face_mm"], red["pa_deg"]
    rc = m * (zs + zp) / 2
    mech = folders["mechanics"] / "parts"
    z = layout["z"]
    parts, meshes = [], {}

    def add(pid, name, kind, mesh=None, role="fixed", material="", qty=1, index=0, tz=0.0, explode=(0, 0, 0), library_id="", mass=0.0, printp=None, step=None):
        files = {}
        if mesh is not None:
            mesh.export(str(mech / (pid.split(":")[1] + ".stl")))
            files["stl"] = "parts/%s.stl" % pid.split(":")[1]
            mass = mass or float(mesh.volume) * 1.25e-3 * 0.4
        if step:
            files["step"] = "parts/%s.step" % pid.split(":")[1]
        parts.append(dict(id=pid, name=name, kind=kind, role=role, index=index, qty=qty, material=material, mass_g=round(mass, 2), files=files,
                          transform=[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, tz, 0, 0, 0, 1], explode=list(explode), print=printp or {}, library_id=library_id))

    mat = sz["material_gears"]
    # printed parts
    sun = _gear_mesh(zs, m, pa, face, 4.0)
    if with_step:
        samples.gear_step(mech / "sun.step", z=zs, m=m, pa=pa, face=face, bore=4.0, hub_od=25, hub_h=4)
    add("part:sun", "Sun gear with motor flange", "printed", sun, "motor", mat, tz=z["reducer"][0], explode=(0, 0, -25), step=with_step)
    planet = _gear_mesh(zp, m, pa, face, 10.0)
    if with_step:
        samples.gear_step(mech / "planet_1.step", z=zp, m=m, pa=pa, face=face, bore=10.0)
    for k in range(int(red["n_planets"])):
        a = 2 * math.pi * k / red["n_planets"]
        add("part:planet_%d" % (k + 1), "Planet gear %d" % (k + 1), "printed", planet, "planet", mat, index=k, tz=z["reducer"][0], explode=(rc * math.cos(a) * 0.6, rc * math.sin(a) * 0.6, 12),
            step=with_step and k == 0)
    ring_od = m * zr + 12
    ring = _tube(ring_od, m * zr + 2.4, z["reducer"][0], z["reducer"][0] + face)
    add("part:ring", "Ring gear", "printed", ring, "fixed", sz["material_housing"], tz=z["reducer"][0], explode=(0, 0, 14))
    if with_step:
        samples.carrier_step(mech / "planet_carrier.step", rc=rc, n_pins=int(red["n_planets"]), pin_d=5.0)
    m3 = _m3()
    car = _tm(m3.Manifold.cylinder(6, 38, 38, 96, False) - m3.Manifold.cylinder(8, 7, 7, 64, False).translate([0, 0, -1]))
    add("part:planet_carrier", "Output carrier", "printed", car, "output", sz["material_carrier"], tz=z["output"][0], explode=(0, 0, 40), step=with_step)
    housing = _tube(layout["od_mm"], layout["od_mm"] - 6, 2.5, z["reducer"][1])
    add("part:housing", "Housing", "printed", housing, "fixed", sz["material_housing"], explode=(0, 0, 0))
    mount = _tm(m3.Manifold.cylinder(4, 40, 40, 96, False).translate([0, 0, z["mount"][0]]) - m3.Manifold.cylinder(8, 12, 12, 64, False).translate([0, 0, z["mount"][0] - 2]))
    add("part:mount", "Motor mount plate", "printed", mount, "fixed", sz["material_housing"], explode=(0, 0, -18))
    cap = _tm(m3.Manifold.cylinder(2.5, 45, 45, 96, False))
    add("part:rear_cap", "Rear cap", "printed", cap, "fixed", sz["material_housing"], explode=(0, 0, -45))
    cc = _tm(m3.Manifold.cylinder(3, 41, 41, 96, False).translate([0, 0, z["board"][0]]))
    add("part:carrier", "Circuit carrier", "printed", cc, "fixed", "PETG", tz=z["board"][0], explode=(0, 0, -30))
    if with_step:
        samples.thermal_steps(mech)
        # the real mount and housing STEPs are written by thermal_steps(): record them
        for pid in ("housing", "mount"):
            for p in parts:
                if p["id"] == "part:" + pid:
                    p["files"]["step"] = "parts/%s.step" % pid
    # bought parts, modules and fasteners
    add("part:motor", "Outrunner motor", "bought", None, "motor", qty=1, tz=z["motor"][0], library_id=sz["motor"], mass=163, explode=(0, 0, -10), step=with_step)
    if with_step:
        for p in parts:
            if p["id"] == "part:motor":
                p["files"]["step"] = "parts/motor.step"
    add("part:bearing_output", "Output bearing", "bought", None, "output", library_id=sz["bearings"]["output"], tz=z["output"][0], explode=(0, 0, 30), mass=33)
    add("part:bearing_planet", "Planet bearings", "bought", None, "planet", qty=3, library_id=sz["bearings"]["planet"], tz=z["reducer"][0], explode=(0, 0, 12), mass=1.3)
    add("part:magnet_motor", "Diametric magnet 6x2.5", "bought", None, "motor", library_id="magnet", tz=z["board"][0] + 1.5, mass=0.5)
    add("module:driver", "SimpleFOC Mini driver", "module", None, "fixed", library_id=sz["driver"], tz=z["board"][0], mass=2.5)
    add("module:mcu", "XIAO ESP32-S3", "module", None, "fixed", library_id=sz["mcu"], tz=z["board"][0], mass=3.0)
    add("module:enc_motor", "Motor encoder", "module", None, "fixed", library_id="as5600-adafruit", tz=z["board"][1], mass=1.0)
    add("part:screw_m3x8", "Screw M3x8", "fastener", None, qty=12, library_id="M3x8", mass=0.4)
    add("part:insert_m3", "Heat-set insert M3", "fastener", None, qty=8, library_id="M3-insert", mass=0.2)
    add("part:pin_planet", "Planet pin 5 mm", "fastener", None, qty=3, library_id="pin5", mass=0.6)
    (folders["mechanics"] / "assembly.json").write_text(json.dumps({"parts": parts}))
    order = [
        {"title": "Fit the inserts and bearings", "parts": ["part:insert_m3", "part:bearing_planet", "part:bearing_output"]},
        {"title": "Motor onto the mount", "parts": ["part:mount", "part:motor", "part:screw_m3x8"]},
        {"parts": ["part:magnet_motor"]},
        {"parts": ["part:housing", "part:ring"]},
        {"parts": ["part:sun"]},
        {"parts": ["part:planet_1", "part:planet_2", "part:planet_3", "part:pin_planet"]},
        {"parts": ["part:planet_carrier"]},
        {"parts": ["part:carrier"]},
        {"parts": ["part:rear_cap"]},
    ]
    modules_in_order = [{"parts": ["module:driver"]}, {"parts": ["module:mcu"]}, {"parts": ["module:enc_motor"]}]
    (folders["mechanics"] / "mechanics.json").write_text(json.dumps({"assembly_order": modules_in_order[:0] + order[:7] + modules_in_order + order[7:], "mass_total_g": 600}))
    # electronics + wire sheet (the shape the carrier stage writes: pieces, phases, final_continuity, totals)
    mods = [dict(id="module:driver", library_id=sz["driver"], side="rear", x=0, y=-5, rot_deg=0, pins={}),
            dict(id="module:mcu", library_id=sz["mcu"], side="rear", x=0, y=8, rot_deg=0, pins={}),
            dict(id="module:enc_motor", library_id="as5600-adafruit", side="front", x=0, y=0, rot_deg=0, pins={})]
    nets = [dict(id="net:VM", pins=["driver.VM", "motor_supply"], wire_mm=0.8, current_a=3.5, kind="power"),
            dict(id="net:PWM_A", pins=["mcu.D8", "driver.IN1"], wire_mm=0.5, current_a=0.01, kind="signal"),
            dict(id="net:PWM_B", pins=["mcu.D9", "driver.IN2"], wire_mm=0.5, current_a=0.01, kind="signal"),
            dict(id="net:PWM_C", pins=["mcu.D10", "driver.IN3"], wire_mm=0.5, current_a=0.01, kind="signal"),
            dict(id="net:PH_A", pins=["driver.M1", "motor.A"], wire_mm=0.8, current_a=4.0, kind="phase"),
            dict(id="net:GND", pins=["mcu.GND", "driver.GND1"], wire_mm=0.5, current_a=0.1, kind="ground"),
            dict(id="net:SDA", pins=["mcu.D4", "enc_motor.SDA"], wire_mm=0.5, current_a=0.01, kind="signal"),
            dict(id="net:SCL", pins=["mcu.D5", "driver.EN"], wire_mm=0.5, current_a=0.01, kind="signal")]
    W = lambda i, net, side, a, b, cut: dict(id="wire:W%02d" % i, net="net:" + net, side=side, path=[[0, 0], [10, 0]], a=a, b=b, cut_mm=cut)
    wires = [W(1, "VM", "front", "driver.VM", "motor_supply", 22.0), W(2, "PH_A", "front", "driver.M1", "motor.A", 31.0), W(3, "PWM_A", "front", "mcu.D8", "driver.IN1", 18.0),
             W(4, "PWM_B", "front", "mcu.D9", "driver.IN2", 19.0), W(5, "PWM_C", "front", "mcu.D10", "driver.IN3", 20.0), W(6, "GND", "front", "mcu.GND", "driver.GND1", 17.0),
             W(7, "SDA", "front", "mcu.D4", "H1", 14.0), W(8, "SDA", "rear", "H1", "enc_motor.SDA", 15.0),                      # front, then through a hole to the rear
             W(9, "SCL", "front", "mcu.D5", "H2", 12.0), W(10, "SCL", "rear", "H2", "H3", 9.0), W(11, "SCL", "front", "H3", "driver.EN", 13.0)]     # front, rear, front again
    (folders["electronics"] / "electronics.json").write_text(json.dumps(dict(modules=mods, nets=nets, wires=wires, pin_map={"PWM_A": "GPIO7"}, drc={})))
    refs = {"driver": ("U2", "Motor driver board"), "mcu": ("U1", "Microcontroller board"), "enc_motor": ("U3", "Motor angle sensor board")}
    (folders["electronics"] / "placement.json").write_text(json.dumps(dict(modules=[dict(key=k, id="module:" + k, ref=r, title=t, side=next(m["side"] for m in mods if m["id"] == "module:" + k), pads=[]) for k, (r, t) in refs.items()])))

    def piece(n, ids, net, dia, kind, faces, a, b, cut, notes=()):
        return dict(piece="P%02d" % n, wire_ids=ids, net=net, diameter_mm=dia, cut_mm=cut, faces=faces, face=">".join(faces), kind=kind, **{"from": dict(node=a, pin=a, text=a.replace(".", " pin "))},
                    to=dict(node=b, pin=b, text=b.replace(".", " pin ")), solder_at=[x for x in (a, b) if "." in x], path=[], bends=[], near_nets=[], step=n,
                    check_after=dict(beep=[[a, b]] if "." in a and "." in b else [], no_beep=[]), notes=list(notes))
    pieces = [piece(1, ["wire:W02"], "M1", 0.8, "phase", ["front"], "driver.M1", "motor.A", 31.0), piece(2, ["wire:W01"], "VM", 0.8, "power", ["front"], "driver.VM", "motor_supply", 22.0),
              piece(3, ["wire:W06"], "GND", 0.5, "ground", ["front"], "mcu.GND", "driver.GND1", 17.0), piece(4, ["wire:W03"], "PWM_A", 0.5, "signal", ["front"], "mcu.D8", "driver.IN1", 18.0),
              piece(5, ["wire:W04"], "PWM_B", 0.5, "signal", ["front"], "mcu.D9", "driver.IN2", 19.0), piece(6, ["wire:W05"], "PWM_C", 0.5, "signal", ["front"], "mcu.D10", "driver.IN3", 20.0),
              piece(7, ["wire:W07", "wire:W08"], "SDA", 0.5, "signal", ["front", "rear"], "mcu.D4", "enc_motor.SDA", 29.0),
              piece(8, ["wire:W09", "wire:W10", "wire:W11"], "SCL", 0.5, "signal", ["front", "rear"], "mcu.D5", "driver.EN", 34.0)]
    totals = {"pieces": len(pieces), "cut_mm_total": sum(p["cut_mm"] for p in pieces), "by_diameter_mm": {"0.5": sum(p["cut_mm"] for p in pieces if p["diameter_mm"] == 0.5), "0.8": sum(p["cut_mm"] for p in pieces if p["diameter_mm"] == 0.8)}}
    phases = [dict(id="A", title="Rear-face modules and front-face wires", face_up="front", text="Push every rear-face module's pins through from the rear. Lay the front-face wires in the order below."),
              dict(id="B", title="Angle sensor board", face_up="front", text="Push the angle sensor board's pins through the front face and solder them on the rear."),
              dict(id="C", title="Rear-face wires", face_up="rear", text="Turn the carrier over. Bend each wire end that came through a hole into its rear channel.")]
    final = dict(beep=[["mcu.D8", "driver.IN1"], ["mcu.GND", "driver.GND1"]], no_beep_pairs_of_nets=[["VM", "GND"], ["VM", "PWM_A"]])
    (folders["carrier"] / "wire_sheet.json").write_text(json.dumps(dict(unit="mm", wire="bare tinned copper", solder_tail_mm=3.0, phases=phases, pieces=pieces, final_continuity=final, totals=totals)))
    (folders["carrier"] / "carrier.json").write_text(json.dumps(dict(print=dict(face_up="rear", layer_mm=0.16, supports="under the front-face ledges only (tree supports, touching the plate)"))))
    (folders["bom"] / "bom.json").write_text(json.dumps(dict(lines=[])))
    return folders, sz


def make_ctx(folders, out: Path, params=None):
    import tomllib
    intent = DesignIntent(**tomllib.load(open(ROOT / "designs/knuckle-one/design.toml", "rb")))
    if params:
        intent.params.update(params)
    out.mkdir(parents=True, exist_ok=True)
    logs = []
    return Ctx(intent, out, folders, logs.append), logs
