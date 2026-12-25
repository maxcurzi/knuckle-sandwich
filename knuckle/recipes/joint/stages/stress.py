"""Stage `stress`: automatic gmsh + CalculiX pipeline for the planet carrier / output flange and the weakest gear (or the cycloid disc),
plus a steady thermal estimate of the motor mount and housing.

Reads  size/sizing.json, mechanics/assembly.json + parts/*.step (by part id), library/*.json, requirements from the design intent.
Writes stress.json (loads, assumptions, results, legends), stress_<part>.glb (vertex colours; legend range in stress.json),
stress_thermal.glb, checks.json, entities.json.

Geometry: the real STEP when mechanics provides it, otherwise a representative part built from the sizing (stress.json says which, and the
checks are then labelled "representative geometry" and carry confidence "estimate").
Strength: printed layers are weaker across layers (Hill criterion, library tensile_z vs tensile_xy, print Z from Part.print.orientation).
"""
from __future__ import annotations
import json, math, re, time
from pathlib import Path
import numpy as np

from .. import graph
from ..make import mech, fea, gears, carrier as car, thermal, samples, scratch
from knuckle.schema import Check, Entity

SF_CARRIER = 2.0          # required safety factor on a printed carrier at peak torque (creep, no fatigue data)
SF_GEAR_PEAK = 1.5        # on tooth-root local peak stress against tensile strength in the layer plane
SF_GEAR_FATIGUE = 1.0     # nominal (Lewis) stress at continuous torque against the library's fatigue allowable (already 0.2 x tensile)
SF_CONTACT = 1.0          # Hertz pressure against the library contact allowables (continuous: 0.5 x tensile, peak: 1.0 x tensile)
FE_FACTOR = 1.8           # library _gear_basis: real root stress is about 1.8 x plain Lewis, so finite-element peak stress is compared with 1.8 x the (Lewis-calibrated) allowable
K_GAMMA = 1.3             # worst planet or pin carries 1.3 x the mean (printed parts, uneven sharing)
K_GAMMA_GEAR = 1.4        # tooth load sharing factor of the checked research (12/30/72)
K_DYN = 2.0               # arm loads: one extra g for acceleration (estimate)
ARM_KG_PER_M = 0.30       # printed arm mass per metre of length (estimate): 0.06 kg for the 200 mm arm of the reference design
H_CARRIER = 3.0           # global mesh size, mm (holes at h/2.5): 3.0 and 2.0 differ by 0.3 % in the safety factor, 3.5 by 9 %
GEAR_HF = 0.12            # tooth-root mesh size, mm (peak stress changes by 2 % between 0.2 and 0.05 mm)
H_THERMAL = 6.0           # measured: 6 mm and 2 mm differ by 1 K in bench-fea


def _step_of(ctx, part):
    return mech.resolve(ctx, part.files.get("step", "")) if part else None


def _find(parts, pat, kind=None, role=None):
    """First part whose id matches `pat`, else the first whose name does (ids are the contract, names are prose)."""
    for field in (lambda p: p.id, lambda p: p.name):
        for p in parts:
            if kind and p.kind != kind:
                continue
            if role and p.role != role:
                continue
            if re.search(pat, field(p), re.I):
                return p
    return None


def _print_up(part, default=(0, 0, 1)):
    o = (part.print or {}).get("orientation") if part else None
    if isinstance(o, dict) and "up" in o:
        return tuple(o["up"])
    if isinstance(o, str):
        return {"x_up": (1, 0, 0), "x_down": (-1, 0, 0), "y_up": (0, 1, 0), "y_down": (0, -1, 0), "z_down": (0, 0, -1)}.get(o, default)
    return default


def _mat_of(ctx, mats, part, fallback):
    """Library key of the material of one part: `param:stress.material` (what-if for the whole machine) wins, then Part.material, then sizing."""
    ov = ctx.param("stress.material")
    if ov:
        return mech.material_key(str(ov))
    return mech.material_key((part.material if part and part.material else "") or fallback)


def _pin_share(ctx, parts, rear, front, rear_step, front_step, feat, axes, rc, pin_r, n_pins):
    """Fraction of each planet pin's load that goes into the FRONT plate, and the numbers behind it.  The pin is a beam on two supports (the middle of
    its bore engagement in each plate) with the planet load at the middle of the planet: statics only, the plates are not compared for stiffness."""
    import trimesh
    zr = zf = None
    for step, which in ((rear_step, "rear"), (front_step, "front")):
        m = fea.mesh_solids(step, 8.0, threads=2)
        pins = car.classify(m, rc, pin_r, n_pins, feat, axes)[0]
        z = [(c["z0"] + c["z1"]) / 2 for g in pins for c in g]
        if not z:
            return 0.5, {}
        if which == "rear":
            zr = float(np.mean(z))
        else:
            zf = float(np.mean(z))
    pl = _find(parts, r"^part:planet_1$|planet(?!.*(carrier|bearing))", "printed")
    zp = float(np.mean(trimesh.load(str(mech.resolve(ctx, pl.files["stl"])), force="mesh").bounds[:, 2]))
    share = float(np.clip((zp - zr) / max(zf - zr, 1e-6), 0.1, 0.9))
    return share, dict(z_rear_support_mm=round(zr, 2), z_planet_mm=round(zp, 2), z_front_support_mm=round(zf, 2))


def motor_powers(sz: dict, motor: dict, req) -> dict:
    """Copper loss (W) at the three currents that matter: the continuous torque of the requirement, the rated continuous current of the sizing, and the
    peak current held for ever (stall).  Amplitude convention: P = 1.5 R I^2."""
    R = float(motor["R"])
    pred = sz.get("predicted", {})
    i_rated, i_peak = float(sz["i_cont_a"]), float(sz["i_peak_a"])
    t_pred = float(pred.get("torque_cont_nm", 0.0)) or 0.0
    i_req = i_rated * min(req.torque_cont_nm / t_pred, 1.0) if t_pred > 0 else i_rated
    f = lambda i: 1.5 * R * i * i
    return {"continuous_torque": dict(i_a=round(i_req, 3), p_w=round(f(i_req), 3), what="the requirement: %.2f Nm continuously" % req.torque_cont_nm),
            "rated_continuous": dict(i_a=round(i_rated, 3), p_w=round(f(i_rated), 3), what="the sizing's continuous current (%.2f A amplitude)" % i_rated),
            "stall_peak": dict(i_a=round(i_peak, 3), p_w=round(f(i_peak), 3), what="output blocked, peak current %.2f A held until the temperatures settle (the 2 s limit must stop this)" % i_peak)}


def _thermal(ctx, work, res, checks, entities, *, parts, sz, mats, motors, mech_json, geometry, req, pred):
    motor = motors[sz["motor"]]
    layout = ctx.load("layout/layout.json") if "layout" in ctx.inputs else None
    ring_mode = str(ctx.param("stress.heat_ring", "auto"))
    mat_ov = ctx.param("stress.material")
    mat_ov = mech.material_key(str(mat_ov)) if mat_ov else None
    rep = False
    try:
        sc = thermal.real_scene(ctx.inputs["mechanics"], parts, sz, layout, motor, mats, work / "tscene", ring=ring_mode, material=mat_ov, mech_json=mech_json)
        geometry["thermal"] = dict(source="mechanics", config=sc["info"])
    except FileNotFoundError:
        rep = True                                       # stand-in geometry: tube, vented plate and motor cylinder from the layout
        tdir = work / "thermal_sample"; tdir.mkdir(exist_ok=True)
        od = float(layout["od_mm"]) if layout else float(pred.get("od_mm", 90.0)); length = float(layout["length_mm"]) if layout else float(pred.get("length_mm", 96.0))
        zz = layout["z"] if layout else {"mount": [29.0, 33.0], "motor": [33.0, 60.9]}
        samples.thermal_steps(tdir, od=od, length=length, mount_z=tuple(zz["mount"]), motor_od=float(motor["mech"]["od_mm"]), motor_z=tuple(zz["motor"]))
        mname = mat_ov or mech.material_key(sz.get("material_housing", "PETG"))
        k_h, t_h = thermal._material_k(mats, mname)
        sc = dict(steps=[tdir / "housing.step", tdir / "mount.step", tdir / "motor.step"], names=["housing", "mount", "motor"], roles=["plastic", "plastic", "motor"],
                  k=[k_h, k_h, thermal.K_MOTOR], vent=None, info=dict(ring="none", materials=dict(housing=mname, mount=mname), t_max_c=dict(housing=t_h, mount=t_h)))
        geometry["thermal"] = dict(source="representative", note="no housing and mount STEP in mechanics: tube, vented plate and motor cylinder built from the layout", config=sc["info"])
    ttag = " (representative geometry)" if rep else ""
    model = thermal.build(sc["steps"], sc["names"], sc["roles"], sc["k"], h_mesh=H_THERMAL)
    powers = motor_powers(sz, motor, req)
    bases = {k: thermal.solve_basis(model, str(work / ("th_" + k)), thermal.FILM_SETS[k]) for k in ("nominal", "low")}
    amb = req.ambient_c
    out = {}
    for name, b in bases.items():
        for pk, pv in powers.items():
            for vk, vent in (("vents", sc["vent"]), ("closed", None)):
                if vk == "closed" and name != "nominal":
                    continue
                out[(name, pk, vk)] = thermal.combine(model, b, pv["p_w"], amb, vent)
    lim = sc["info"]["t_max_c"]
    plast = [n for n, r in zip(sc["names"], sc["roles"]) if r == "plastic"]
    brief = {}
    for (name, pk, vk), r in out.items():
        brief["%s/%s/%s" % (name, pk, vk)] = dict(t_motor_c=round(r["t_motor_c"], 1), r_case_ambient_k_per_w=round(r["r_case_ambient_k_per_w"], 2), t_cavity_c=round(r["t_cavity_c"], 1),
                                                   g_vent_w_per_k=round(r["g_vent_w_per_k"], 4), closure=round(r["energy_balance"]["closure"], 4),
                                                   bodies={b["name"]: round(b["t_max"], 1) for b in r["per_body"]})
    nom = out[("nominal", "continuous_torque", "vents")]
    fs_n, fs_l = thermal.FILM_SETS["nominal"], thermal.FILM_SETS["low"]

    def chk(cid, title, body, pk, may_fail=True):
        a, l = out[("nominal", pk, "vents")], out[("low", pk, "vents")]
        vn = next(x["t_max"] for x in a["per_body"] if x["name"] == body)
        vl = next(x["t_max"] for x in l["per_body"] if x["name"] == body)
        st = "fail" if vn > lim[body] else ("warn" if vl > lim[body] else "pass")
        if not may_fail and st == "fail":
            st = "warn"
        meth = ("Steady CalculiX heat transfer on the real parts (%s): %.2f W copper loss (%s), films h_out %.0f and h_in %.0f W/m2K, side vents counted; value = nominal estimate; "
                "at the low film set (h_out %.0f, h_in %.0f, vent Cd %.1f) it is %.1f C. Limit = long-term temperature of the %s." % (
                    sc["info"].get("ring", ""), powers[pk]["p_w"], powers[pk]["what"], fs_n["h_out"], fs_n["h_in"], fs_l["h_out"], fs_l["h_in"], fs_l["cd"], vl, sc["info"]["materials"].get(body, "material")))
        return Check(id=cid, domain="thermal", title=title + ttag, value=round(vn, 1), limit=lim[body], unit="C", sense="max", status=st,
                     margin=round((lim[body] - vn) / max(lim[body] - amb, 1.0), 3), method=meth, confidence="estimate",
                     entities=["part:" + body, "req:torque_cont_nm", "req:ambient_c", "param:material.housing"], evidence="stress.json")

    for body in plast:
        nice = {"mount": "Motor mount", "housing": "Housing", "rear_cap": "Rear cap"}.get(body, body)
        checks.append(chk("check:thermal.%s" % ("housing_fe" if body == "housing" else body), "%s hottest point at the continuous torque (finite elements)" % nice, body, "continuous_torque"))   # sizing owns check:thermal.housing (lumped)
    checks.append(chk("check:thermal.mount_rated", "Motor mount hottest point at the sizing's rated continuous current", "mount", "rated_continuous", may_fail=False))
    checks.append(chk("check:thermal.mount_stall", "Motor mount hottest point if the peak current is held (stall)", "mount", "stall_peak", may_fail=False))
    checks[-1].method += " This must never be reached: the 2 s peak is only allowed because the plastic needs minutes to warm up."
    checks.append(Check(id="check:thermal.motor_case", domain="thermal", title="Motor case temperature at the continuous torque" + ttag, value=round(nom["t_motor_c"], 1), unit="C", sense="info", status="pass",
                        method="Mean over the lumped motor body (k = 15 W/mK); the winding is hotter by the winding-to-case resistance, which is not modelled here.", confidence="estimate",
                        entities=["part:motor"], evidence="stress.json"))
    checks.append(Check(id="check:thermal.resistance", domain="thermal", title="Motor case to ambient thermal resistance (FE, nominal films, side vents)" + ttag, value=round(nom["r_case_ambient_k_per_w"], 2),
                        unit="K/W", sense="info", status="pass",
                        method="(mean motor case temperature - ambient) / copper loss; compare with the plant model's housing-to-ambient resistance R_ha. Low film set: %.2f K/W." % out[("low", "continuous_torque", "vents")]["r_case_ambient_k_per_w"],
                        confidence="estimate", entities=["part:housing", "part:motor"], evidence="stress.json"))
    clos = max(abs(1.0 - r["energy_balance"]["closure"]) for r in out.values())
    checks.append(Check(id="check:thermal.balance", domain="model", title="Thermal model energy balance (heat out through skin and vents against heat in)", value=round(clos * 100, 2), limit=2.0, unit="%",
                        sense="max", status=_status(clos * 100, 2.0, "max"), margin=round((2.0 - clos * 100) / 2.0, 3),
                        method="Film heat summed over the outer skin plus the vent flow, divided by the motor loss, over every scenario; 0 % means the solver agrees with itself.",
                        confidence="calculated", entities=["part:housing"], evidence="stress.json"))
    tm = model.mesh
    rise = out[("nominal", "rated_continuous", "vents")]["T"]
    tmin, tmax = float(amb), float(np.nanmax(rise))
    fea.colored_glb(str(ctx.out / "stress_thermal.glb"), tm.nodes, tm.surf6, rise, tmin, tmax)
    res["legends"]["thermal"] = dict(file="stress_thermal.glb", quantity="temperature at the sizing's rated continuous current, nominal films", unit="C", min=round(tmin, 1), max=round(tmax, 1),
                                     colormap="turbo", frame="joint frame, mm")
    res["thermal"] = dict(config=sc["info"], powers=powers, ambient_c=amb, t_limit_c=lim, films=thermal.FILM_SETS, uncertainty=thermal.UNCERTAINTY_TEXT,
                          vent=(None if sc["vent"] is None else dict(area_mm2=sc["vent"].area_mm2, height_mm=round(sc["vent"].height_mm, 1), width_mm=sc["vent"].width_mm, source=sc["vent"].source)),
                          summary=dict(at="continuous torque, side vents counted", r_case_ambient_k_per_w=round(nom["r_case_ambient_k_per_w"], 2),
                                       r_case_ambient_low_films_k_per_w=round(out[("low", "continuous_torque", "vents")]["r_case_ambient_k_per_w"], 2),
                                       r_case_ambient_vents_closed_k_per_w=round(out[("nominal", "continuous_torque", "closed")]["r_case_ambient_k_per_w"], 2),
                                       t_motor_case_c=round(nom["t_motor_c"], 1), t_cavity_air_c=round(nom["t_cavity_c"], 1), hottest_c={b["name"]: round(b["t_max"], 1) for b in nom["per_body"]},
                                       power_w=powers["continuous_torque"]["p_w"]),
                          scenarios=brief, areas_mm2=dict(outer=round(model.area_outer_mm2), inner=round(model.area_inner_mm2)), mesh=model.note,
                          note="Copper loss only. No friction, iron, driver or MCU heat. Touching faces are fused (no contact resistance). The front end of the housing is adiabatic. Winding temperature is not computed here.")
    entities.append(Entity(id="param:stress.material", title="Filament assumed for every printed part in the stress and thermal checks (empty: each part's own material)", domain="mechanical", value=str(ctx.param("stress.material", "") or ""), confidence="calculated",
                           note="Set to PETG or ASA to ask 'what if the whole machine were printed in it'; the design's own materials stay in assembly.json.", depends_on=["param:material.gears", "param:material.housing"]))
    entities.append(Entity(id="param:stress.heat_ring", title="Heat ring in the thermal model: auto (the drawn one), none (study only) or synthetic", domain="thermal", value=str(ctx.param("stress.heat_ring", "auto")), confidence="calculated",
                           depends_on=["part:heat_ring", "part:mount"]))
    entities.append(Entity(id="param:thermal.copper_loss", title="Heat made in the motor at the continuous torque", domain="thermal", value=powers["continuous_torque"]["p_w"], unit="W", confidence="calculated",
                           note="1.5 x R x I squared, I from the continuous torque requirement", depends_on=["param:motor", "req:torque_cont_nm"]))
    entities.append(Entity(id="param:thermal.motor_case", title="Motor case temperature", domain="thermal", value=round(nom["t_motor_c"], 1), unit="C", confidence="estimate",
                           depends_on=["param:thermal.copper_loss", "part:housing", "part:mount", "req:ambient_c"]))


def _mesh_pair(solve, h):
    """Solve at h and 1.33 h; when they differ by more than 8 % solve once more at 0.75 h and compare the two finest.  Returns (finest result, next result, change, finest h, next h)."""
    r, r2 = solve(h), solve(h * 1.33)
    conv = abs(r["sf_layer"] - r2["sf_layer"]) / r["sf_layer"]
    if conv > 0.08:
        r3 = solve(h * 0.75)
        return r3, r, abs(r3["sf_layer"] - r["sf_layer"]) / r3["sf_layer"], h * 0.75, h
    return r, r2, conv, h, h * 1.33


def _status(v, lim, sense):
    return "pass" if (v >= lim if sense == "min" else v <= lim) else "fail"


def _sf_check(cid, title, sf, req, method, conf, ents, evidence="stress.json", unit="x"):
    return Check(id=cid, domain="mechanical", title=title, value=round(float(sf), 3), limit=req, unit=unit, sense="min", status=_status(sf, req, "min"),
                 margin=round((sf - req) / req, 3), method=method, confidence=conf, entities=ents, evidence=evidence)


@graph.stage("stress", deps=("size", "layout", "mechanics"), uses=("requirements", "params:stress."),
             files=("knuckle/recipes/joint/make/*.py", "library/materials.json", "library/bearings.json", "library/motors.json"))
def stress_stage(ctx):
    with scratch("stress") as work:
        _stress(ctx, work)


def _stress(ctx, work):
    t_start = time.time()
    req = ctx.intent.requirements
    sz = ctx.load("size/sizing.json")
    mats = mech.library("materials")
    bearings, motors = mech.library("bearings"), mech.library("motors")
    parts = mech.load_parts(ctx)
    pred = sz.get("predicted", {})
    red = sz["reducer"]
    ratio = float(sz["ratio"])
    t_peak = max(req.torque_peak_nm, float(pred.get("torque_peak_nm", 0.0)))
    t_cont = req.torque_cont_nm
    eta = float(pred.get("gear_efficiency", 0.85))                       # the gearbox alone: the sizing "efficiency" includes the motor
    checks, entities, timings, geometry, assumptions = [], [], {}, {}, []
    res = dict(units=dict(length="mm", force="N", stress="MPa", temperature="C"), assumptions=assumptions, geometry=geometry, timings=timings, legends={}, parts={})

    mech_json = ctx.load("mechanics/mechanics.json") if (ctx.inputs.get("mechanics") and (ctx.inputs["mechanics"] / "mechanics.json").exists()) else {}
    arm_m = ARM_KG_PER_M * req.arm_length_m
    arm_force = (arm_m + req.payload_kg) * 9.81 * K_DYN
    arm_moment = (req.payload_kg * req.arm_length_m + arm_m * req.arm_length_m / 2) * 9.81 * K_DYN * 1000.0     # N mm
    assumptions += [
        "Peak torque %.2f Nm = max(requirement, sizing prediction); continuous torque %.2f Nm." % (t_peak, t_cont),
        "Arm mass %.2f kg (%.2f kg/m, estimate); arm side force and tilting moment use the arm and payload weight x %.1f (one extra g, estimate)." % (arm_m, ARM_KG_PER_M, K_DYN),
        "Pin/bolt load sharing factor %.1f; tooth load sharing factor %.1f; no help from the helix (conservative for herringbone)." % (K_GAMMA, K_GAMMA_GEAR),
        "Printed material is isotropic in the FE (E in the layer plane); strength is anisotropic (Hill) with tensile_z across layers from the library.",
        "Library tensile values are datasheet numbers for the filament; the printed part is weaker where layers or seams are loaded: treat every safety factor as an estimate.",
    ]
    ents_req = ["req:torque_peak_nm", "req:payload_kg", "req:arm_length_m"]

    # ------------------------------------------------------------------ planetary carrier / output flange
    if True:                                                 # (one block: carrier or output pin plate, both reducers)
        if sz["reducer_type"] == "planetary":                # the plate carries the planet pins on the pin circle
            n_pl = int(red["n_planets"]); m_ = float(red["module"]); zs, zp = int(red["zs"]), int(red["zp"])
            rc = m_ * (zs + zp) / 2
            pin_r = float(red["planet_pin_d_mm"]) / 2.0 if "planet_pin_d_mm" in red else bearings[sz["bearings"].get("planet", "MR105-2RS")]["id"] / 2.0
        else:                                                # cycloid: the output plate carries the output pins
            n_pl = int(red["n_pins"]); rc = float(red["pin_R_mm"]); pin_r = float(red["pin_d_mm"]) / 2.0
        cpart = _find(parts, r"planet.?carrier(?!.?rear)|pin.?plate|output.?(carrier|flange|plate)|flange", "printed") or _find(parts, "", "printed", "output")
        crear = _find(parts, r"planet.?carrier.?rear|carrier.?rear|rear.?(carrier|plate)", "printed") if sz["reducer_type"] == "planetary" else None
        if crear is cpart:
            crear = None
        mat_c = mats[_mat_of(ctx, mats, cpart, sz.get("material_carrier", "PETG"))]
        feats_all = (mech_json or {}).get("features", {})
        feat = feats_all.get(cpart.id) if cpart else None
        axes = (mech_json or {}).get("kinematics", {}).get("planet_axes_mm")
        cstep = _step_of(ctx, cpart)
        if cstep is None:
            cstep = work / "carrier_sample.step"
            samples.carrier_step(cstep, rc=rc, n_pins=n_pl, pin_d=2 * pin_r)
            geometry["carrier"] = dict(source="representative", note="mechanics has no STEP for the output carrier; plate built from the sizing (pin circle, bolt circle)", part=cpart.id if cpart else "part:planet_carrier")
            feat, crear = None, None
        else:
            geometry["carrier"] = dict(source="mechanics", step=str(cstep), part=cpart.id, features="mechanics.json" if feat else "recognised by position (no features in mechanics.json)")
        cid = cpart.id if cpart else "part:planet_carrier"
        rep = geometry["carrier"]["source"] == "representative"
        conf = "estimate" if rep else "calculated"
        tag = " (representative geometry)" if rep else ""
        up = _print_up(cpart)
        two = crear is not None and _step_of(ctx, crear) is not None and bool(feat)
        pin_share, share_info = _pin_share(ctx, parts, crear, cpart, _step_of(ctx, crear), cstep, feat, axes, rc, pin_r, n_pl) if two else (1.0, {})
        cm = dict(rc=rc, pin_r=pin_r, n_pins=n_pl, torque_nm=t_peak, kgamma=K_GAMMA, arm_force_n=arm_force, arm_moment_nmm=arm_moment, material=mat_c,
                  features=feat, planet_axes=axes, pin_share=pin_share)
        t0 = time.time()
        r, r2, conv, h_fine, h_next = _mesh_pair(lambda hh: car.analyze(cstep, zdir=up, h=hh, job=str(work / ("carrier_%.2f" % hh)), role="front" if two else "single", **cm), H_CARRIER)
        timings["carrier_s"] = round(time.time() - t0, 2)
        mesh = r["mesh"]
        smax = float(np.nanmax(r["vm"][r["valid"]]))
        fea.colored_glb(str(ctx.out / ("stress_%s.glb" % cid.split(":")[-1])), mesh.nodes, mesh.surf6, np.where(r["valid"], r["vm"], np.nan), 0.0, smax)
        res["legends"][cid] = dict(file="stress_%s.glb" % cid.split(":")[-1], quantity="von Mises stress", unit="MPa", min=0.0, max=round(smax, 3), colormap="turbo",
                                   allowable_xy=mat_c["tensile_xy_mpa"], allowable_z=mat_c["tensile_z_mpa"], frame="part STEP frame, mm",
                                   note="Nodes at the three rigid-body pins are left out of the range.")
        f_pin = K_GAMMA * t_peak * 1000.0 / (n_pl * rc)
        bolt_d = 2.0 * float(feat.get("arm_bolt_bore_r_mm", 1.7)) if feat else 3.4      # the printed wall bears on the insert's outside diameter
        t_plate = float(np.ptp(mesh.nodes[:, 2]))
        bolt_r = r["bolt_r"]
        f_bolt = K_GAMMA * t_peak * 1000.0 / (r["n_bolts"] * bolt_r)
        t_bolt = r["bolt_t"]                                   # plate thickness at the arm bolt holes
        sig_b = f_bolt / (bolt_d * max(t_bolt, 0.5))
        checks.append(_sf_check("check:stress.carrier.static", "Output carrier at peak torque plus arm load: safety factor" + tag, r["sf_layer"], SF_CARRIER,
                                "CalculiX tets10 on the part STEP, force-driven pin and bolt bearing loads, Hill layer-direction strength; worst place on the part with the failure index averaged over a 1 mm radius (critical distance, so sharp CAD corners do not give a mesh-dependent spike), excluding the 3 rigid-body pins.",
                                conf, [cid] + ents_req + ["param:reducer.ratio"]))
        checks.append(_sf_check("check:stress.carrier.bolt_bearing", "Arm bolt holes: bearing stress against strength" + tag, mat_c["tensile_xy_mpa"] / sig_b, SF_CARRIER,
                                "Closed form: bolt shear force over (hole diameter x plate thickness) against tensile strength in the layer plane.", "estimate", [cid, "req:torque_peak_nm"]))
        checks.append(Check(id="check:stress.carrier.mesh_convergence", domain="mechanical", title="Carrier mesh sensitivity (safety factor change, mesh %.2f vs %.2f mm)" % (h_fine, h_next),
                            value=round(conv * 100, 2), limit=15.0, unit="%", sense="max", status=_status(conv * 100, 15.0, "max"), margin=round((15.0 - conv * 100) / 15.0, 3),
                            method="Same load case solved on the next coarser mesh (and, when the first two differed by more than 8 %, on a finer one: the reported safety factor is always the finest solution). Measured on the sample plate: 3.0 mm vs 2.0 mm differ by 0.3 %, 3.0 vs 4.0 mm by about 7 %, so a difference under 15 % here means the fine mesh is converged to a few percent; the finer comparison is in tests/test_make.py.", confidence="calculated", entities=[cid], evidence="stress.json"))
        rf_err = max([x for x in (r.get("rf_error"),) if x is not None] or [0.0])
        checks.append(Check(id="check:stress.carrier.equilibrium", domain="model", title="Carrier solution: reaction forces equal the applied loads", value=round(rf_err * 100, 3), limit=2.0, unit="%", sense="max",
                            status=_status(rf_err * 100, 2.0, "max"), margin=round((2.0 - rf_err * 100) / 2.0, 3),
                            method="CalculiX runs on ONE thread (four threads once gave a wrong answer in a loaded run); the summed nodal reaction forces are compared with the applied force vector (bench-fea rule).", confidence="calculated", entities=[cid], evidence="stress.json"))
        res["parts"][cid] = dict(kind="carrier", sf=round(r["sf_layer"], 3), sf_at_single_node=round(r["sf_layer_node"], 3), critical_distance_mm=car.CRIT_DIST_MM, sf_isotropic=round(r["sf_iso"], 3), vm_max_mpa=round(r["vm_max"], 3), where_mm=[round(x, 1) for x in r["where_xyz"]],
                                 f_pin_n=round(f_pin, 1), f_bolt_n=round(f_bolt, 1), bolt_bearing_mpa=round(sig_b, 2), n_pins=r["n_pins"], n_bolts=r["n_bolts"], seat=r["seat"],
                                 displacement_max_mm=round(r["disp_max"], 4), mesh=dict(h_mm=round(h_fine, 2), nodes=r["n_nodes"], tets=r["n_tets"], t_mesh_s=round(r["t_mesh"], 2), t_solve_s=round(r["t_solve"], 2), linear_midnodes=bool(r.get("linear_midnodes"))),
                                 coarse_sf=round(r2["sf_layer"], 3), coarse_h_mm=round(h_next, 2), equilibrium_error=r.get("rf_error"), print_up=list(up))
        if two:                                              # ---- rear plate of the carrier, and the screws that join the two plates
            rstep, rid = _step_of(ctx, crear), crear.id
            mat_r = mats[_mat_of(ctx, mats, crear, sz.get("material_carrier", "PETG"))]
            up_r = _print_up(crear)
            t0 = time.time()
            cmr = dict(cm, material=mat_r)
            rr1, rr2, convr, hr_fine, hr_next = _mesh_pair(lambda hh: car.analyze(rstep, zdir=up_r, h=hh, job=str(work / ("carrier_rear_%.2f" % hh)), role="rear", **cmr), H_CARRIER)
            timings["carrier_rear_s"] = round(time.time() - t0, 2)
            mr = rr1["mesh"]
            smr = float(np.nanmax(rr1["vm"][rr1["valid"]]))
            fea.colored_glb(str(ctx.out / ("stress_%s.glb" % rid.split(":")[-1])), mr.nodes, mr.surf6, np.where(rr1["valid"], rr1["vm"], np.nan), 0.0, smr)
            res["legends"][rid] = dict(file="stress_%s.glb" % rid.split(":")[-1], quantity="von Mises stress", unit="MPa", min=0.0, max=round(smr, 3), colormap="turbo",
                                       allowable_xy=mat_r["tensile_xy_mpa"], allowable_z=mat_r["tensile_z_mpa"], frame="part STEP frame, mm",
                                       note="Rear plate: pin loads in, joint-screw reactions out. Nodes at the three rigid-body pins are left out of the range.")
            checks.append(_sf_check("check:stress.carrier_rear.static", "Carrier rear plate at peak torque: safety factor", rr1["sf_layer"], SF_CARRIER,
                                    "CalculiX tets10 on the part STEP: %.0f %% of every planet pin's load (pin on two supports, statics) pushes the pin bores, the three joint screws hold it back; Hill layer-direction strength, failure index averaged over 1 mm." % ((1 - pin_share) * 100),
                                    "calculated", [rid] + ents_req))
            checks.append(Check(id="check:stress.carrier_rear.mesh_convergence", domain="mechanical", title="Carrier rear plate mesh sensitivity (safety factor change, mesh %.2f vs %.2f mm)" % (hr_fine, hr_next), value=round(convr * 100, 2), limit=15.0, unit="%",
                                sense="max", status=_status(convr * 100, 15.0, "max"), margin=round((15.0 - convr * 100) / 15.0, 3), method="Same load case on a 1.33x coarser mesh.", confidence="calculated", entities=[rid], evidence="stress.json"))
            n_j = max(rr1["n_joints"], 1)
            f_join = K_GAMMA * t_peak * 1000.0 * (1 - pin_share) / (n_j * rc)
            d_j = 3.5
            t_j = rr1["bolt_t"]
            sig_j = f_join / (d_j * max(t_j, 0.5))
            checks.append(_sf_check("check:stress.carrier.joint_screws", "Screws joining the carrier plates: bearing stress of the printed hole against strength", mat_r["tensile_xy_mpa"] / sig_j, SF_CARRIER,
                                    "Closed form: tangential force per screw (%d screws, the rear plate's share of the pin torque) over (hole diameter x plate thickness at the hole) against tensile strength in the layer plane. Screw friction under the clamp is ignored (conservative)." % n_j,
                                    "estimate", [rid, cid, "req:torque_peak_nm"]))
            f_pinload = K_GAMMA * t_peak * 1000.0 / (n_pl * rc)
            span = max(share_info.get("z_front_support_mm", 80.7) - share_info.get("z_rear_support_mm", 62.7), 1.0)
            m_pin = f_pinload * pin_share * (1 - pin_share) * span                       # pin as a simply supported beam, point load at the planet
            sig_pin = m_pin / (math.pi * (2 * pin_r) ** 3 / 32.0)
            checks.append(_sf_check("check:stress.planet_pins.bending", "Planet pins (steel dowels) at peak torque: safety factor in bending", 400.0 / sig_pin, 2.0,
                                    "Closed form: dowel as a beam on two supports (%.1f mm apart) with the planet load between them, against 400 MPa (estimate for steel dowels; bench check)." % span,
                                    "estimate", [cid, rid, "req:torque_peak_nm"]))
            res["parts"][rid] = dict(kind="carrier_rear", sf=round(rr1["sf_layer"], 3), sf_at_single_node=round(rr1["sf_layer_node"], 3), vm_max_mpa=round(rr1["vm_max"], 3), where_mm=[round(x, 1) for x in rr1["where_xyz"]],
                                     pin_share_front=round(pin_share, 3), pin_share_info=share_info, joint_screws=n_j, f_joint_n=round(f_join, 1), joint_bearing_mpa=round(sig_j, 2), pin_bending_mpa=round(sig_pin, 1),
                                     mesh=dict(h_mm=H_CARRIER, nodes=rr1["n_nodes"], tets=rr1["n_tets"]), coarse_sf=round(rr2["sf_layer"], 3), print_up=list(up_r))
            res["parts"][cid]["pin_share_front"] = round(pin_share, 3)
        entities += [
            Entity(id="param:stress.pin_force", title="Force on each %s pin at peak torque" % ("planet" if sz["reducer_type"] == "planetary" else "output"), domain="mechanical", value=round(f_pin, 1), unit="N", confidence="calculated",
                   note="peak torque x %.1f sharing factor / (pins x pin circle radius)" % K_GAMMA, depends_on=["req:torque_peak_nm", "param:reducer.n_planets" if sz["reducer_type"] == "planetary" else "param:reducer.n_pins", "param:reducer.module" if sz["reducer_type"] == "planetary" else "param:reducer.pin_R_mm"]),
            Entity(id="param:stress.arm_moment", title="Tilting moment the arm puts on the output", domain="mechanical", value=round(arm_moment / 1000, 3), unit="N m", confidence="estimate",
                   note="arm and payload weight x %.1f at the arm length" % K_DYN, depends_on=["req:payload_kg", "req:arm_length_m"]),
        ]

    # ------------------------------------------------------------------ gear (planetary) or disc (cycloidal)
    if sz["reducer_type"] == "planetary":
        n_pl = int(red["n_planets"]); m_ = float(red["module"]); zs, zp, zr = int(red["zs"]), int(red["zp"]), int(red["zr"])
        pa, b = float(red["pa_deg"]), float(red["face_mm"])
        rs = m_ * zs / 2
        t_in = t_peak / (ratio * eta)
        ft_peak = K_GAMMA_GEAR * t_in * 1000.0 / (rs * n_pl)               # tangential force per planet mesh at the pitch circle, peak
        ft_cont = K_GAMMA_GEAR * (req.torque_cont_nm / (ratio * eta)) * 1000.0 / (rs * n_pl)
        lew = {"sun": gears.lewis_stress(ft_peak, b, m_, zs), "planet": gears.lewis_stress(ft_peak, b, m_, zp), "ring": gears.lewis_stress(ft_peak, b, m_, zr)}
        weak = max(("sun", "planet"), key=lambda k: lew[k])                  # the internal ring is stronger than any external gear of the mesh
        z_w = zs if weak == "sun" else zp
        gpart = _find(parts, "sun" if weak == "sun" else r"planet(?!.?carrier)", "printed")
        gstep = _step_of(ctx, gpart)
        mat_g = mats[_mat_of(ctx, mats, gpart, sz.get("material_gears", "PETG"))]
        if gstep is None:
            gstep = work / ("%s_sample.step" % weak)
            samples.gear_step(gstep, z=z_w, m=m_, pa=pa, face=b, bore=4.0 if weak == "sun" else 10.0, hub_od=25 if weak == "sun" else 0, hub_h=4 if weak == "sun" else 0)
            geometry["gear"] = dict(source="representative", note="mechanics has no STEP for the %s gear; involute spur gear built from the sizing" % weak, part=gpart.id if gpart else "part:" + weak)
        else:
            geometry["gear"] = dict(source="mechanics", step=str(gstep), part=gpart.id)
        gid = gpart.id if gpart else "part:" + weak
        grep = geometry["gear"]["source"] == "representative"
        gtag = " (representative geometry)" if grep else ""
        gconf = "estimate" if grep else "calculated"
        up_g = _print_up(gpart)
        axis_ok = abs(up_g[2]) / max(np.linalg.norm(up_g), 1e-9) > 0.9
        s_allow = mat_g["tensile_xy_mpa"] if axis_ok else mat_g["tensile_z_mpa"]
        t0 = time.time()
        g = gears.root_stress_2d(gstep, z_w, m_, pa, b, ft_peak, mat_g["E_xy_mpa"], 0.38, str(work / "gear"), hf=GEAR_HF)
        g2 = gears.root_stress_2d(gstep, z_w, m_, pa, b, ft_peak, mat_g["E_xy_mpa"], 0.38, str(work / "gear_c"), hf=GEAR_HF * 2.2)
        timings["gear_s"] = round(time.time() - t0, 2)
        sf_peak = s_allow / g["s1_root"]
        conv_g = abs(g["s1_root"] - g2["s1_root"]) / g["s1_root"]
        sig_nom_cont = gears.lewis_stress(ft_cont, b, m_, z_w)
        sf_fat = mat_g["gear_allow_bending_mpa"] / sig_nom_cont
        # Hertz between sun and planet flanks at the pitch point, peak torque
        al = math.radians(pa)
        fn = ft_peak / math.cos(al)
        hz = gears.hertz_pressure(fn, b, rs * math.sin(al), m_ * zp / 2 * math.sin(al), mat_g["E_xy_mpa"])
        hz_cont = hz * math.sqrt(ft_cont / ft_peak)                           # Hertz pressure grows with the square root of the load
        sf_hz = mat_g["contact_allow_peak_mpa"] / hz                          # library rule: PEAK torque against the PEAK allowable ...
        sf_hz_cont = mat_g["contact_allow_mpa"] / hz_cont                     # ... and CONTINUOUS torque against the continuous one
        allow_fe = FE_FACTOR * mat_g["gear_allow_bending_peak_mpa"] * (1.0 if axis_ok else mat_g["tensile_z_mpa"] / mat_g["tensile_xy_mpa"])
        sf_peak_lib = allow_fe / g["s1_root"]
        # GLB: section stress extruded over the face width
        import trimesh
        xy, tris, vm = g["xy"], g["tris"], g["vm"]
        z0 = g["z"] - b
        sub = np.vstack([tris[:, [0, 3, 5]], tris[:, [3, 1, 4]], tris[:, [5, 4, 2]], tris[:, [3, 4, 5]]])
        n = len(xy)
        xyc = xy + np.asarray(g["center"])                                    # back into the STEP frame
        V = np.vstack([np.column_stack([xyc, np.full(n, z0)]), np.column_stack([xyc, np.full(n, z0 + b)])])
        F = [sub[:, ::-1], sub + n]
        L = g["lines"]
        for a_, b_ in ((L[:, 0], L[:, 2]), (L[:, 2], L[:, 1])):
            F += [np.column_stack([a_, b_, b_ + n]), np.column_stack([a_, b_ + n, a_ + n])]
        Fall = np.vstack(F)
        smax_g = float(np.nanpercentile(vm, 99.9))
        from matplotlib import colormaps
        rgba = (colormaps["turbo"](np.clip(np.nan_to_num(np.concatenate([vm, vm])) / max(smax_g, 1e-9), 0, 1)) * 255).astype(np.uint8)
        trimesh.Trimesh(V, Fall, vertex_colors=rgba, process=False).export(str(ctx.out / ("stress_%s.glb" % gid.split(":")[-1])))
        res["legends"][gid] = dict(file="stress_%s.glb" % gid.split(":")[-1], quantity="von Mises stress (plane stress on the transverse section, extruded over the face width)", unit="MPa",
                                   min=0.0, max=round(smax_g, 3), colormap="turbo", allowable_xy=mat_g["tensile_xy_mpa"], frame="gear axis = z, z0 at the tooth end face, mm",
                                   note="Straight prism of the section: a herringbone's twist is not drawn. Values above max are clipped to the top colour.")
        checks += [
            _sf_check("check:stress.gear.root_peak", "%s tooth root at peak torque: safety factor on peak local stress%s" % (weak.capitalize(), gtag), sf_peak, SF_GEAR_PEAK,
                      "2D plane-stress CalculiX on the transverse tooth section (tip load, no tooth sharing, helix ignored), peak first principal stress in the root fillet against %s tensile strength." % ("layer-plane" if axis_ok else "across-layer"),
                      gconf, [gid, "req:torque_peak_nm", "param:reducer.module", "param:reducer.ratio"]),
            _sf_check("check:stress.gear.root_fatigue", "%s tooth root at continuous torque: safety factor on nominal (Lewis) stress%s" % (weak.capitalize(), gtag), sf_fat, SF_GEAR_FATIGUE,
                      "Lewis nominal root stress at continuous torque against the library gear bending allowable (0.2 x tensile; no printed-gear fatigue data exist).", "estimate",
                      [gid, "req:torque_cont_nm", "param:reducer.module"]),
            _sf_check("check:stress.gear.root_peak_library", "%s tooth root at peak torque: finite-element stress against 1.8 x the library peak bending allowable%s" % (weak.capitalize(), gtag), sf_peak_lib, SF_CONTACT,
                      "library _gear_basis: the allowables are calibrated on plain Lewis stress, finite-element root stress is about 1.8 x Lewis, so the FE peak is compared with 1.8 x gear_allow_bending_peak_mpa (0.4 x tensile). The check above is stricter (1.5 on the tensile strength).",
                      "estimate", [gid, "req:torque_peak_nm", "param:reducer.module", "param:material.gears"]),
            _sf_check("check:stress.gear.contact", "Sun-planet flank contact at peak torque: safety factor on Hertz pressure", sf_hz, SF_CONTACT,
                      "Hertz line contact between the pitch-point curvatures at the peak torque against the library PEAK contact allowable (1.0 x tensile): library _gear_basis, peak against peak.", "estimate", [gid, "param:reducer.module", "param:reducer.pa_deg", "param:material.gears"]),
            _sf_check("check:stress.gear.contact_cont", "Sun-planet flank contact at continuous torque: safety factor on Hertz pressure", sf_hz_cont, SF_CONTACT,
                      "The same Hertz contact at the continuous torque against the library continuous contact allowable (0.5 x tensile): library _gear_basis, continuous against continuous.", "estimate", [gid, "req:torque_cont_nm", "param:reducer.module", "param:material.gears"]),
            Check(id="check:stress.gear.mesh_convergence", domain="mechanical", title="Tooth root mesh convergence (peak stress change, %.2f vs %.2f mm)" % (GEAR_HF, GEAR_HF * 2.2),
                  value=round(conv_g * 100, 2), limit=10.0, unit="%", sense="max", status=_status(conv_g * 100, 10.0, "max"), margin=round((10.0 - conv_g * 100) / 10.0, 3),
                  method="Same tooth solved with a 2.2x coarser root mesh.", confidence="calculated", entities=[gid], evidence="stress.json"),
        ]
        res["parts"][gid] = dict(kind="gear", which=weak, teeth=z_w, module=m_, face_mm=b, ft_peak_n=round(ft_peak, 2), ft_cont_n=round(ft_cont, 2), root_peak_mpa=round(g["s1_root"], 3),
                                 root_peak_coarse_mpa=round(g2["s1_root"], 3), lewis_mpa={k: round(v, 2) for k, v in lew.items()}, lewis_at_continuous_mpa=round(sig_nom_cont, 2),
                                 fe_over_lewis=round(g["s1_root"] / lew[weak], 3), hertz_mpa=round(hz, 2), hertz_cont_mpa=round(hz_cont, 2), root_allow_fe_mpa=round(allow_fe, 2), strength_used_mpa=s_allow, layer_axis_ok=bool(axis_ok),
                                 mesh=dict(h_mm=GEAR_HF, nodes=g["n_nodes"], t_mesh_s=round(g["t_mesh"], 2), t_solve_s=round(g["t_solve"], 2)))
        entities += [
            Entity(id="param:stress.tooth_force", title="Tooth force at each planet mesh at peak torque", domain="mechanical", value=round(ft_peak, 1), unit="N", confidence="calculated",
                   note="sun torque / (sun pitch radius x planets) x %.1f sharing" % K_GAMMA_GEAR, depends_on=["req:torque_peak_nm", "param:reducer.ratio", "param:reducer.module", "param:reducer.n_planets"]),
            Entity(id="param:stress.root_stress", title="Peak stress at the foot of the weakest tooth", domain="mechanical", value=round(g["s1_root"], 2), unit="MPa", confidence=gconf,
                   depends_on=["param:stress.tooth_force", gid, "param:reducer.module"]),
        ]
    else:                                                    # ---------------------------------------------------- cycloidal disc (closed form)
        R, N, Rr, E = float(red["R_mm"]), int(red["N"]), float(red["Rr_mm"]), float(red["E_mm"])
        disc_mm, n_disc, n_pins, pin_d, pin_R = float(red["disc_mm"]), int(red["n_discs"]), int(red["n_pins"]), float(red["pin_d_mm"]), float(red["pin_R_mm"])
        mat_g = mats[_mat_of(ctx, mats, _find(parts, "disc", "printed"), sz.get("material_gears", "PETG"))]
        t_in_out = t_peak * 1000.0 / n_disc
        f_max = 4 * t_in_out / (N * E * (N - 1)) * K_GAMMA_GEAR                    # ideal sharing, checked research (R 33 N 12 E 1.6: 28 N)
        hz = gears.hertz_pressure(f_max, disc_mm, Rr, 2.0 * Rr, mat_g["E_xy_mpa"])      # roller against the lobe: equivalent curvature 1/Rr + 1/(2 Rr) (21.6 MPa at 28 N, 7 mm, PETG, as the research)
        sf_hz = mat_g["contact_allow_peak_mpa"] / hz                          # library rule: peak torque against the peak allowable
        f_pin = t_peak * 1000.0 / (n_pins * pin_R) * K_GAMMA
        m_pin = f_pin * disc_mm * n_disc / 4.0                                       # pin held at both ends, load over the discs: M = F L / 4 (estimate)
        sig_pin = m_pin / (math.pi * pin_d ** 3 / 32)
        pin_yield = 400.0                                                            # steel dowel / bolt, MPa, estimate
        did = (_find(parts, "disc", "printed") or type("x", (), {"id": "part:disc_1"})).id
        checks += [
            _sf_check("check:stress.disc.hertz", "Cycloid lobe contact at peak torque: safety factor on Hertz pressure", sf_hz, SF_CONTACT,
                      "Closed form: ideal load sharing F = 4T/(N E (N-1)) x %.1f at the peak torque against the library PEAK contact allowable; the disc FE is not run for cycloids." % K_GAMMA_GEAR, "estimate", [did, "req:torque_peak_nm"]),
            _sf_check("check:stress.pins.bending", "Output pins at peak torque: safety factor in bending", pin_yield / sig_pin, 2.0,
                      "Closed form: pin as a beam loaded over the disc width against 400 MPa steel (estimate).", "estimate", ["part:pins", "req:torque_peak_nm"]),
        ]
        res["parts"][did] = dict(kind="cycloid", f_lobe_max_n=round(f_max, 1), hertz_mpa=round(hz, 2), pin_stress_mpa=round(sig_pin, 1), note="Closed form only: no disc FE for cycloids yet.")
        entities.append(Entity(id="param:stress.lobe_force", title="Peak force on one cycloid lobe", domain="mechanical", value=round(f_max, 1), unit="N", confidence="calculated",
                               depends_on=["req:torque_peak_nm", "param:reducer.N", "param:reducer.E"]))

    # ------------------------------------------------------------------ thermal: motor mount, housing, rear cap (steady FE on the real parts)
    t0 = time.time()
    _thermal(ctx, work, res, checks, entities, parts=parts, sz=sz, mats=mats, motors=motors, mech_json=mech_json, geometry=geometry, req=req, pred=pred)
    timings["thermal_s"] = round(time.time() - t0, 2)
    for c in checks:
        entities.append(Entity(id=c.id, title=c.title, domain=c.domain, value=c.value, unit=c.unit, confidence=c.confidence, depends_on=list(dict.fromkeys(c.entities))))
    timings["total_s"] = round(time.time() - t_start, 2)
    timings["load_average_1min"] = round(__import__("os").getloadavg()[0], 1)      # the machine is shared: timings scale with it
    res["loads"] = dict(torque_peak_nm=t_peak, torque_cont_nm=req.torque_cont_nm, ratio=ratio, efficiency=eta, arm_force_n=round(arm_force, 2), arm_moment_nmm=round(arm_moment, 1))
    res["required_safety_factors"] = dict(carrier=SF_CARRIER, gear_peak=SF_GEAR_PEAK, gear_fatigue=SF_GEAR_FATIGUE, contact=SF_CONTACT, fe_factor=FE_FACTOR)
    ctx.dump("stress.json", res)
    ctx.dump("checks.json", [c.model_dump(mode="json") for c in checks])
    ctx.dump("entities.json", [e.model_dump(mode="json") for e in entities])
