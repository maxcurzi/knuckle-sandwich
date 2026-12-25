"""Stage `layout`: the axial stack and the envelopes that electronics and mechanics share.

Writes layout.json (Layout), stack.json (every solved dimension; mechanics builds from it), checks.json, entities.json.
Pure arithmetic, a few milliseconds. The parameters it understands are listed, with their meaning, in knuckle/recipes/joint/mech/spec.py PARAMS.
"""
from __future__ import annotations
import json

from .. import graph
from ..mech import spec
from knuckle.schema import Check, Entity, Layout

GROUPS = sorted({k.split(".")[0] for k in spec.PARAMS})
# what each layout number rests on, for the knock-on view
DEPS = {
    "housing.od_mm": ["param:reducer.zr", "param:reducer.R_mm", "param:reducer.module", "param:board.radius_mm", "req:od_max_mm"],
    "housing.wall_mm": ["param:material.housing"], "bay.rear_height_mm": ["module:xt30"], "bay.front_height_mm": ["param:encoder.motor_chip_height_mm"],
    "mount.heat_ring_mm": ["param:motor", "param:i_cont", "param:material.housing", "req:ambient_c"],
    "board.radius_mm": ["param:housing.od_mm"], "board.thickness_mm": ["param:material.carrier"], "carrier.rear_plate_mm": ["req:torque_peak_nm"], "carrier.front_plate_mm": ["req:torque_peak_nm"],
    "output.preload_shim_mm": ["param:bearing.output"], "encoder.out_ratio": ["param:reducer.ratio"], "output.bolt_circle_mm": ["param:bearing.output", "req:torque_peak_nm"],
    "gears.root_fillet_mm": ["param:reducer.module"], "rig.arm_thickness_mm": ["req:arm_length_m", "req:payload_kg"], "magnet.rear_shaft_mm": ["param:motor"],
}


def rate(value, limit, sense="max", warn=0.03):
    """(status, margin) of a value against its limit."""
    m = (limit - value) / limit if sense == "max" else (value - limit) / limit if limit else value - limit
    return ("fail" if m < -1e-9 else "warn" if m < warn else "pass"), round(m, 4)


def upstream_ids(ctx):
    """Ids of every entity the stages before this one published."""
    out = set()
    for st in ctx.inputs:
        f = ctx.path(f"{st}/entities.json")
        if f.exists():
            out |= {e["id"] for e in json.loads(f.read_text())}
    return out


@graph.stage("layout", deps=("size",), uses=("requirements", *(f"params:{g}." for g in GROUPS)),
             files=("knuckle/recipes/joint/mech/spec.py", "knuckle/recipes/joint/mech/hardware.py", "knuckle/recipes/joint/mech/profiles.py", "library/*.json", "knuckle/schema.py"), version="1")
def layout_stage(ctx):
    dp = ctx.load("size/sizing.json"); req = ctx.intent.requirements
    g = spec.solve(dp, req.model_dump(), ctx.param)
    lay = Layout(**spec.layout_dict(g))
    ctx.dump("layout.json", lay)
    ctx.dump("stack.json", dict(g))
    C = []
    st, m = rate(g["length"], req.length_max_mm)
    C.append(Check(id="check:layout.length", domain="mechanical", title="Joint length, rear face to output face", value=round(g["length"], 2), limit=req.length_max_mm, unit="mm", sense="max", status=st, margin=m,
                   method="Sum of the axial stack: every part, gap and screw head along the axis.", confidence="calculated", entities=["req:length_max_mm", "param:reducer.face_mm", "param:bay.rear_height_mm", "param:bearing.output"], evidence="layout.json"))
    od = 2 * g["Ro"]; st, m = rate(od, req.od_max_mm)
    C.append(Check(id="check:layout.od", domain="mechanical", title="Housing diameter, without the sensor lobe", value=round(od, 2), limit=req.od_max_mm, unit="mm", sense="max", status=st, margin=m,
                   method=f"The six long screws must pass outside the ring teeth, so the housing needs the ring root circle plus at least {2 * (g['od_need'] / 2 - g['r_in']):.1f} mm in diameter.",
                   confidence="calculated", entities=["req:od_max_mm", "param:reducer.zr" if g["kind"] == "planetary" else "param:reducer.R_mm", "param:housing.od_mm"], evidence="layout.json"))
    ge, sep = g["e_ratio"], g["abs_sep_deg"]
    C.append(Check(id="check:layout.absolute_angle", domain="mechanical", title="Angle at power-up is unambiguous", value=round(sep, 1), limit=10.0, unit="deg", sense="min",
                   status="pass" if sep >= 15 else "warn" if sep >= 10 else "fail", margin=round((sep - 10) / 10, 3), confidence="calculated", entities=["param:encoder.out_ratio", "param:reducer.ratio"], evidence="layout.json",
                   method=f"The pinion turns {ge} times and the motor {g['ratio']:g} times per output turn. This is how far apart the pinion sensor reads the closest two output angles that look the same to the motor sensor. Zero means they cannot be told apart."))
    ctx.dump("checks.json", [c.model_dump(mode="json") for c in C])
    E = []
    have_mm = lambda k: spec.PARAMS[k]
    for k, v in g["params"].items():
        d, unit, title, note = have_mm(k)
        meas = "MEASURE ME" in note
        E.append(Entity(id=f"param:{k}", title=title, domain="mechanical", value=round(v, 4) if isinstance(v, float) else v, unit=unit, note=note.replace("MEASURE ME: ", "Measure this: "),
                        confidence="unknown" if meas else "calculated" if d is None else "estimate", source="knuckle/recipes/joint/mech/spec.py", depends_on=DEPS.get(k, [])))
    zt = dict(rear_cap="Rear cap", bay_rear="Space behind the circuit carrier", board="Circuit carrier", bay_front="Space in front of the circuit carrier", mount="Motor mount with heat ring", heat_ring="Aluminium heat ring", motor="Motor", bearing_rear="Rear bearing",
              reducer="Ring gear", gears="Gear teeth", bearing_front="Front bearing", front_housing="Front housing", face_plate="Face plate", output="Output hub")
    for k, (a, b) in lay.z.items():
        E.append(Entity(id=f"param:stack.{k}", title=f"{zt.get(k, k)}: place along the axis", domain="mechanical", value=[a, b], unit="mm", confidence="calculated", source="layout.json", note="From the rear face of the joint.",
                        depends_on={"motor": ["param:motor"], "gears": ["param:reducer.face_mm" if g["kind"] == "planetary" else "param:reducer.disc_mm"], "bay_rear": ["param:bay.rear_height_mm"], "bay_front": ["param:bay.front_height_mm"],
                                    "board": ["param:board.thickness_mm", "param:stack.bay_rear"], "mount": ["param:stack.bay_front"], "heat_ring": ["param:mount.heat_ring_mm"], "bearing_rear": ["param:stack.motor", "param:bearing.output"],
                                    "bearing_front": ["param:stack.gears", "param:carrier.front_plate_mm", "param:output.preload_shim_mm"], "output": ["param:stack.face_plate"], "face_plate": ["param:stack.front_housing"],
                                    "front_housing": ["param:stack.bearing_front", "param:encoder.out_chip_height_mm"], "reducer": ["param:stack.gears"]}.get(k, [])))
    E.append(Entity(id="param:layout.lobe", title="Reach of the sensor lobe from the axis", domain="mechanical", value=g["lobe"], unit="mm", confidence="calculated", source="layout.json",
                    note="The output sensor and its pinion stand out of the round housing here.", depends_on=["param:encoder.out_ratio", "param:bearing.output"]))
    for c in C:
        E.append(Entity(id=c.id, title=c.title, domain=c.domain, value=c.value, unit=c.unit, note=c.method, confidence=c.confidence, source=c.evidence, depends_on=c.entities))
    up = upstream_ids(ctx)
    if g["kind"] == "planetary" and "param:bearing.planet" not in up:
        E.append(Entity(id="param:bearing.planet", title="Planet bearing", domain="mechanical", value=g["pb_id"], confidence="vendor", source="size/sizing.json", note="Two per planet, one at each end.", depends_on=["param:reducer.zp", "param:reducer.face_mm"]))
    live = {e.id for e in E} | up
    for e in E:                                                     # no dead ends in the knock-on view; modules are published later by electronics
        e.depends_on = [d for d in e.depends_on if not up or d in live or d.startswith(("req:", "module:"))]
    ctx.dump("entities.json", [e.model_dump(mode="json") for e in E])
    ctx.log(f"layout: {od:g} mm across ({g['lobe'] + g['Ro']:g} mm over the lobe), {g['length']:.1f} mm long")
