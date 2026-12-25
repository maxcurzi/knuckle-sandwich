"""Stage `control`: designs the cascade from plant.json and proves it against the physics core with the firmware's own C.

Writes control.json (gains, Bode, step and disturbance responses, Monte Carlo, block diagram), ctrl_gains.h (the generated header
firmware/core compiles against), checks.json, entities.json and sil/ (the headers the host build used, for reproducibility).
"""
from __future__ import annotations
import hashlib
import json
import math
import time
from pathlib import Path
import numpy as np
from .. import graph
from knuckle.engine import ROOT
from ..ctrl import design as D, headers, model, runs, sil as S, simlib
from knuckle.schema import Check, Entity

PLANT_ID = lambda key: f"param:plant.{key}"        # entity id the plant stage is expected to use for a plant parameter
MC_RUNS = 80
SIL_HW_PIN_RATIO = 3.0                              # the control SIL needs some pinion ratio; the layout fixes the real one

CURRENT_PM_MIN, CURRENT_GM_MIN = 45.0, 6.0


def _dec(a, n=300):
    a = np.asarray(a, dtype=float)
    if len(a) <= n:
        return a
    idx = np.unique(np.linspace(0, len(a) - 1, n).astype(int))
    return a[idx]


def _r(a, nd=5):
    return [None if not math.isfinite(x) else round(float(x), nd) for x in np.asarray(a, dtype=float)]


def mk_check(id, domain, title, value, limit, unit, sense, method, confidence="calculated", entities=(), evidence="control.json") -> Check:
    status, margin = "unknown", None
    if value is not None and (isinstance(value, float) and not math.isfinite(value)):
        value = None
    if value is not None and limit is not None and sense != "info":
        ok = value <= limit if sense == "max" else value >= limit
        status = "pass" if ok else "fail"
        margin = None if limit == 0 else float((limit - value) / abs(limit) if sense == "max" else (value - limit) / abs(limit))
    elif sense == "info" and value is not None:
        status = "pass"
    return Check(id=id, domain=domain, title=title, value=None if value is None else float(value), limit=limit, unit=unit, sense=sense,
                 status=status, margin=margin, method=method, confidence=confidence, entities=list(entities), evidence=evidence)


def bode_entry(id, title, m, env=None, extra=None):
    step = max(1, len(m["w"]) // 300)
    sl = slice(None, None, step)
    shift = -360.0 * math.ceil(float(m["phase"][0]) / 360.0) if m["phase"][0] > 0 else 360.0 * math.floor(-float(m["phase"][0]) / 360.0)
    shift = -360.0 * math.floor(float(m["phase"][0]) / 360.0) - 360.0 if float(m["phase"][0]) > 0 else shift     # show the low-frequency phase in (-360, 0]
    m = dict(m, phase=np.asarray(m["phase"]) + shift)
    if env:
        env = dict(env, phase_lo=[None if v is None else round(v + shift, 1) for v in env["phase_lo"]], phase_hi=[None if v is None else round(v + shift, 1) for v in env["phase_hi"]])
    out = dict(id=id, title=title, w=_r(m["w"][sl], 4), mag_db=_r(20 * np.log10(m["mag"][sl]), 3), phase_deg=_r(m["phase"][sl], 2),
               margins=dict(gm_db=m.get("gm_up_db", m.get("gm_db")), pm_deg=m["pm_deg"], w_gc=m["w_gc"], gm_low_db=m.get("gm_low_db"),
                            ms=m.get("ms")))
    if env:
        out["envelope"] = env
    if extra:
        out.update(extra)
    return out


def envelope(plants, obs, g, kpp=None):
    lo = hi = plo = phi = None
    worst = dict(pm=999.0, ms=0.0, gm_up=999.0, gm_low=999.0, stable=True)
    ref = None
    for pv in plants:
        L, Pd, K = D.loop_L(pv, obs, g, kpp=kpp)
        m = D.metrics(L)
        worst["stable"] &= D.closed_loop_stable(Pd, K)
        worst["ms"] = max(worst["ms"], m["ms"])
        if m["pm_deg"] is not None: worst["pm"] = min(worst["pm"], m["pm_deg"])
        if m["gm_up_db"] is not None: worst["gm_up"] = min(worst["gm_up"], m["gm_up_db"])
        if m["gm_low_db"] is not None: worst["gm_low"] = min(worst["gm_low"], m["gm_low_db"])
        mag = 20 * np.log10(m["mag"]); ph = m["phase"]
        lo = mag if lo is None else np.minimum(lo, mag); hi = mag if hi is None else np.maximum(hi, mag)
        plo = ph if plo is None else np.minimum(plo, ph); phi = ph if phi is None else np.maximum(phi, ph)
        ref = m
    step = max(1, len(ref["w"]) // 300)
    sl = slice(None, None, step)
    return dict(mag_db_lo=_r(lo[sl], 2), mag_db_hi=_r(hi[sl], 2), phase_lo=_r(plo[sl], 1), phase_hi=_r(phi[sl], 1),
                note="range over the corner plants: payload 0..1.7x, reducer stiffness 0.6..2x, rotor inertia, Kt"), worst


def series_run(log, t0, t1, cols, dec=300):
    t = log["t"]
    i0, i1 = int(np.searchsorted(t, t0)), int(np.searchsorted(t, t1))
    idx = np.unique(np.linspace(i0, i1 - 1, min(dec, i1 - i0)).astype(int))
    return _r(t[idx] - t0, 4), {name: _r(f(log)[idx], 5) for name, f in cols.items()}


@graph.stage("control", deps=("plant",), uses=("requirements",),
             files=("knuckle/recipes/joint/ctrl/*.py", "knuckle/recipes/joint/ctrl/standin/*.c", "firmware/core/*", "firmware/host/*", "library/modules.json",
                    "core/src/*.rs", "core/Cargo.toml"), version="1")
def control(ctx):
    t_start = time.time()
    req = ctx.intent.requirements
    vals, rand, raw = model.load_values(ctx.path("plant/plant.json"))
    dv = model.derived(vals)
    lib_mod = json.loads((ROOT / "library" / "modules.json").read_text())["simplefoc-mini-v23"]
    lib = dict(i_hard=float(lib_mod["i_peak_a"]), vbus_ovp=34.0)
    ctx.log("designing the cascade (robust scan over the plant corners)")
    built = D.build(vals, rand, dict(), lib, ctx.log)
    res, g, obs, c = built["res"], built["res"]["gains"], built["obs"], built["c"]

    # ------------------------------------------------------------------ integral gain and stiction boost against the friction range
    sil_dir = ctx.out / "sil"
    headers.emit(sil_dir, built, [], pin_ratio=SIL_HW_PIN_RATIO)
    ctx.log("tuning the integral gain against friction and backlash ranges")
    tune = runs.tune_stiction(sil_dir, vals, rand, g["kiv"], log=ctx.log)
    g["kiv"] = g["kiv"] * tune["best"]["kiv_scale"]; g["ki_ratio"] = g["ki_ratio"] * tune["best"]["kiv_scale"]
    c["KIV"] = g["kiv"]; c["KI_BOOST"] = tune["best"]["boost"]; c["STICK_I"] = tune["best"]["stick_i"]
    # ------------------------------------------------------------------ headers: the one that ships, and the SIL set
    gains_h = headers.ctrl_gains_h(c, obs)
    (ctx.out / "ctrl_gains.h").write_text(gains_h)
    headers.emit(sil_dir, built, [], pin_ratio=SIL_HW_PIN_RATIO)
    lib_kind = simlib.lib_kind()
    ctx.log(f"closed-loop runs use the {lib_kind} through the firmware's own C")

    # ------------------------------------------------------------------ linear analysis
    plants = D.robust_plants(vals, rand)
    nominal = vals
    L, Pd, K = D.loop_L(nominal, obs, g)
    m_pos = D.metrics(L)
    env_pos, worst_pos = envelope(plants, obs, g)
    Lv, _, _ = D.loop_L(nominal, obs, g, kpp=0.0)
    m_vel = D.metrics(Lv)
    env_vel, worst_vel = envelope(plants, obs, g, kpp=0.0)
    cur = D.current_loop_bode(vals)
    cl_eig = np.linalg.eigvals(np.array(__import__("control").feedback(Pd, K, sign=1).A))
    bode = [
        bode_entry("plot:bode.current", "Current loop: PI on the driver board (open loop)", cur),
        bode_entry("plot:bode.velocity", "Velocity loop at the current command (position loop open)", m_vel, env_vel),
        bode_entry("plot:bode.position", "Whole cascade at the current command (all loops closed)", m_pos, env_pos,
                   dict(sensitivity_peak=m_pos["ms"], S_db=_r(20 * np.log10(m_pos["S"][::max(1, len(m_pos["w"]) // 300)]), 2))),
    ]
    # the closed-loop poles of the linear model
    poles = dict(max_abs=float(np.abs(cl_eig).max()), slowest_hz=float(min(abs(np.log(p)) / D.TS / 2 / math.pi for p in cl_eig if abs(p) > 1e-6 and abs(np.log(p)) > 1e-9)))

    # ------------------------------------------------------------------ closed-loop responses (firmware C + physics core)
    inc = sil_dir
    ctx.log("step, disturbance and rest responses")
    log = runs.standard_episode(inc, vals)
    met = runs.episode_metrics(log)
    cols_pos = {"reference": lambda l: l["th_ref"], "output angle": lambda l: l["q"], "estimate": lambda l: l["q_hat"]}
    t_a, ser = series_run(log, 0.0, 2.4, cols_pos)
    steps = [dict(id="plot:step.position", title="Move 0 to 0.8 rad (profile limited to 6 rad/s, 40 rad/s2)", unit="rad", t=t_a,
                  series=[dict(name=k, y=v) for k, v in ser.items()])]
    t_b, ser = series_run(log, 0.0, 2.4, {"current command": lambda l: l["iq_ref"], "measured current": lambda l: l["iq"],
                                          "current limit": lambda l: l["i_limit"]})
    steps.append(dict(id="plot:step.current", title="Current during the move", unit="A", t=t_b, series=[dict(name=k, y=v) for k, v in ser.items()]))
    t_c, ser = series_run(log, runs.T_DIST0 - 0.5, runs.T_MOVE2 - 0.1,
                          {"error (mrad)": lambda l: (l["q"] - runs.TGT1) * 1e3, "disturbance (Nm)": lambda l: l["tau_ext"],
                           "current (A)": lambda l: l["iq"]})
    steps.append(dict(id="plot:step.disturbance", title="0.4 Nm external torque for 1 s while holding 0.8 rad", unit="mixed", t=t_c,
                      series=[dict(name=k, y=v) for k, v in ser.items()]))
    # payload extremes and worst reducer, same move
    worst = {}
    for name, over in (("no payload", dict(payload_m=0.0)), ("1.7x payload", dict(payload_m=vals["payload_m"] * 1.7)),
                       ("3x backlash, 2.9x friction", dict(backlash=3 * vals["backlash"], tc_out=2.9 * vals["tc_out"], ts_out=2.9 * vals["ts_out"]))):
        pv = dict(vals); pv.update(over)
        worst[name] = runs.standard_episode(inc, pv)
    sers = []
    for name, lg in worst.items():
        t_d, s = series_run(lg, 0.0, 2.4, {"q": lambda l: l["q"]}, 240)
        sers.append(dict(name=name, y=s["q"]))
    sers.append(dict(name="nominal", y=series_run(log, 0.0, 2.4, {"q": lambda l: l["q"]}, 240)[1]["q"]))
    steps.append(dict(id="plot:step.extremes", title="The same move with the plant at its range ends", unit="rad", t=t_d, series=sers))
    # rest: hunting check with the worst reducer, 8 s hold with a small slowly drifting disturbance
    pv = dict(vals); pv.update(backlash=3 * vals["backlash"])
    j = S.Sil(inc, pv); j.arm(); j.at(0.1, "MOVE", 0.3, 6.0, 40.0); j.disturb(3.0, 5.0, 0.1)
    rest = j.run(8.0)
    t_e, s = series_run(rest, 2.0, 8.0, {"error (mrad)": lambda l: (l["q"] - 0.3) * 1e3, "iq (A)": lambda l: l["iq"]}, 300)
    steps.append(dict(id="plot:step.rest", title="Holding at rest with 3x backlash, 0.1 Nm disturbance on and off", unit="mixed", t=t_e,
                      series=[dict(name=k, y=v) for k, v in s.items()]))
    rest_ptp = float(np.ptp(rest["q"][int(7.0 / vals["dt_ctrl"]):]))

    # ------------------------------------------------------------------ Monte Carlo over Plant.rand
    ctx.log(f"Monte Carlo, {MC_RUNS} plants")
    mc = runs.monte_carlo(inc, vals, rand, n=MC_RUNS, log=ctx.log)
    rows = mc["rows"]
    p95_err = max(runs.pct(rows, "err_rest1_rad", 95), runs.pct(rows, "err_rest2_rad", 95))
    p95_over = runs.pct(rows, "overshoot_rad", 95)
    p95_ptp = runs.pct(rows, "ptp_rest_rad", 95)
    fin = [r["settle_s"] for r in rows if math.isfinite(r["settle_s"])]
    mc_out = dict(n=mc["n"], seed=mc["seed"], success_rate=mc["success"], success_definition="settle within 2% in 1 s, rest error <= 5 mrad at both "
                  "points, hunting <= 3 mrad, no fault", p95_rest_error_rad=p95_err, p95_overshoot_rad=p95_over, p95_hunting_rad=p95_ptp,
                  p50_settle_s=float(np.median(fin)) if fin else None, p95_settle_s=runs.pct(rows, "settle_s", 95, False),
                  worst_dist_dev_rad=float(np.nanmax([r["dist_dev_rad"] for r in rows])),
                  worst_tw_c=float(np.nanmax([r["tw_max"] for r in rows])), rows=[{k: (None if isinstance(v, float) and not math.isfinite(v) else v)
                                                                                    for k, v in r.items()} for r in rows])

    # ------------------------------------------------------------------ thermal model against the plant (nominal, 10 minutes)
    ctx.log("thermal model tracking (600 s)")
    j = S.Sil(inc, vals); j.arm(); j.at(0.1, "MOVE", 0.3, 6.0, 40.0); j.disturb(1.0, 600.0, -0.0)
    # a steady load that needs about the continuous current: output torque for i_cont, minus what gravity at 0.3 rad already gives
    tau_hold = dv["tau_out_cont"] * 0.7
    j.disturb(1.0, 600.0, -tau_hold)
    th = j.run(600.0)
    tw_err = float(np.abs(th["tw_model"] - th["Tw"]).max()); th_err = float(np.abs(th["th_model"] - th["Th"]).max())
    t_f, s = series_run(th, 0.0, 600.0, {"winding, plant": lambda l: l["Tw"], "winding, firmware model": lambda l: l["tw_model"],
                                         "housing, plant": lambda l: l["Th"], "housing, firmware model": lambda l: l["th_model"]}, 240)
    steps.append(dict(id="plot:step.thermal", title="Holding 0.7x the continuous torque for 10 minutes: plant versus the firmware's thermal model",
                      unit="degC", t=t_f, series=[dict(name=k, y=v) for k, v in s.items()]))
    thermal_fault = int(th["fault"].max())

    # ------------------------------------------------------------------ gains table
    N = vals["ratio"]
    gains = {
        "cur_kp": dict(value=built["cur"]["kp"], unit="V/A", note="current PI proportional gain, L x 2 pi x bandwidth (cancels the electrical pole); set in SimpleFOC"),
        "cur_ki": dict(value=built["cur"]["ki"], unit="V/(A s)", note="current PI integral gain, R x 2 pi x bandwidth"),
        "cur_bw": dict(value=built["cur"]["f_hz"], unit="Hz", note="current-loop bandwidth, chosen well above the velocity loop and below 1/20 of the 10 kHz loop"),
        "vel_kp": dict(value=g["kpv"], unit="A/(rad/s)", note="velocity loop proportional gain on motor speed: bandwidth x reflected inertia / Kt"),
        "vel_ki": dict(value=g["kiv"], unit="A/rad", note="velocity loop integral gain"),
        "vel_bw": dict(value=g["wv_hz"], unit="Hz", note="design bandwidth of the velocity loop at the nominal payload; chosen as the largest that keeps every corner robust"),
        "pos_kp": dict(value=g["kpp"], unit="1/s", note="position loop gain on the output angle (output speed per radian of error)"),
        "pos_deadzone": dict(value=c["DB"], unit="rad", note="one output-encoder step; no corrective motion inside it, the integrator freezes at rest"),
        "ki_boost": dict(value=c["KI_BOOST"], unit="1", note="integral boost while stationary and off target, to break stiction"),
        "stick_push": dict(value=c["STICK_I"], unit="A", note="breakaway push toward the target, fading out over three dead zones, chosen with the integral gain by Monte Carlo over the friction range"),
        "w_max": dict(value=c["WMAX_OUT"], unit="rad/s", note="output speed limit: 80 % of what the bus voltage allows at continuous current"),
        "ff_acc": dict(value=c["FF_ACC"], unit="A/(rad/s2)", note="acceleration feed-forward from motor and reflected load inertia"),
        "ff_coulomb": dict(value=c["FF_TC"], unit="Nm", note="Coulomb friction feed-forward, motor side"),
        "ff_viscous": dict(value=c["FF_B"], unit="Nm/(rad/s)", note="viscous friction feed-forward, motor side per output rad/s"),
        "ff_gravity": dict(value=c["FF_G"], unit="Nm", note="gravity torque amplitude at the nominal payload, feed-forward G sin(q)"),
        "i_peak": dict(value=c["I_PEAK"], unit="A", note="peak current limit"),
        "i_cont": dict(value=c["I_CONT"], unit="A", note="continuous current: the driver I2t limiter folds the limit back to this"),
        "obs_hz_motor": dict(value=float(abs(np.log(np.sort(np.abs(np.linalg.eigvals(obs['Ad'] - obs['Ad'] @ obs['Lc'] @ obs['Cd'])))[0])) / D.TS / 2 / math.pi),
                             unit="Hz", note="slowest observer pole"),
        "derate_winding": dict(value=c["DERATE_W_K"], unit="K", note="current limit ramps to zero over this many K below the winding limit"),
        "derate_housing": dict(value=c["DERATE_H_K"], unit="K", note="same for the printed housing"),
    }

    # ------------------------------------------------------------------ checks
    N = vals["ratio"]
    i_c = req.torque_cont_nm / (N * vals["Kt"] * vals["eta"])
    w_speed = (vals["v_bus"] / math.sqrt(3.0) - vals["R"] * i_c) / ((2.0 / 3.0) * vals["Kt"]) / N
    ent_loop = ["block:ctrl.vel_loop", "block:ctrl.pos_loop", "block:ctrl.observer"]
    ent_plant = [PLANT_ID(k) for k in ("J_out", "arm_J", "payload_m", "k_out", "Kt")]
    cp = res["criteria"]
    checks = [
        mk_check("check:control.stable", "control", "Closed loop stable at every plant corner", float(worst_pos["stable"]), 1.0, "bool",
                 "min", "eigenvalues of the discrete closed loop (observer, velocity, position) at 11 corner plants: payload, stiffness, rotor inertia, Kt", entities=ent_loop + ent_plant),
        mk_check("check:control.sensitivity_peak", "control", "Peak of the sensitivity function, worst corner", worst_pos["ms"], cp["ms_max"], "", "max",
                 "max over frequency of |1/(1+L)| of the whole cascade at the current command, over the corner plants", entities=ent_loop + ent_plant,
                 evidence="control.json#plot:bode.position"),
        mk_check("check:control.phase_margin", "control", "Phase margin, worst corner", None if worst_pos["pm"] > 900 else worst_pos["pm"], cp["pm_min"], "deg", "min",
                 "smallest phase margin of the whole cascade over the corner plants", entities=ent_loop + ent_plant, evidence="control.json#plot:bode.position"),
        mk_check("check:control.gain_margin", "control", "Gain margin (smaller of up and down), worst corner", min(worst_pos["gm_up"], worst_pos["gm_low"]), cp["gm_min"], "dB", "min",
                 "gain increase or decrease that destabilises the cascade, worst over the corner plants (lower margin matters: integrators)", entities=ent_loop + ent_plant,
                 evidence="control.json#plot:bode.position"),
        mk_check("check:control.current_phase_margin", "control", "Current-loop phase margin", cur["pm_deg"], CURRENT_PM_MIN, "deg", "min",
                 "PI against R-L plant with 1.5 samples of delay at 10 kHz", entities=["block:ctrl.cur_loop", PLANT_ID("R"), PLANT_ID("L")], evidence="control.json#plot:bode.current"),
        mk_check("check:control.mc_success", "control", f"Plants that meet the move, hold and disturbance targets ({MC_RUNS} random plants)", mc["success"], 0.95, "fraction", "min",
                 "closed loop of the firmware C against the physics core, plant drawn from Plant.rand; target definition in control.json", confidence="calculated",
                 entities=ent_loop + ["block:ctrl.limits"], evidence="control.json#robustness"),
        mk_check("check:control.mc_rest_error", "control", "Position error at rest, 95th percentile over random plants", p95_err, 5e-3, "rad", "max",
                 "difference between the output angle and the target after settling; limited by encoder step, stiction and backlash", entities=["block:ctrl.pos_loop", PLANT_ID("tc_out"), PLANT_ID("backlash")],
                 evidence="control.json#robustness"),
        mk_check("check:control.mc_overshoot", "control", "Overshoot of the 0.8 rad move, 95th percentile", p95_over, 0.08, "rad", "max",
                 "peak above target in the standard move over random plants", entities=ent_loop, evidence="control.json#robustness"),
        mk_check("check:control.hunting", "control", "Limit cycle (hunting) amplitude at rest, 95th percentile", p95_ptp, 3e-3, "rad", "max",
                 "peak-to-peak output angle while holding, backlash-aware dead zone and frozen integrator", entities=["block:ctrl.pos_loop", PLANT_ID("backlash")],
                 evidence="control.json#plot:step.rest"),
        mk_check("check:control.rest_with_3x_backlash", "control", "Hunting with 3x backlash and a disturbance, last second", rest_ptp, 3e-3, "rad", "max",
                 "worst allowed backlash, 0.1 Nm disturbance pulse, 8 s hold", entities=["block:ctrl.pos_loop", PLANT_ID("backlash")], evidence="control.json#plot:step.rest"),
        mk_check("check:control.thermal_model_winding", "control", "Firmware winding-temperature model against the plant", tw_err, 5.0, "K", "max",
                 "10 minutes holding 0.7x the continuous torque, nominal plant: largest difference between the C model and the physics core", entities=["block:ctrl.thermal", PLANT_ID("C_w"), PLANT_ID("R_wh")],
                 evidence="control.json#plot:step.thermal"),
        mk_check("check:control.thermal_model_housing", "control", "Firmware housing-temperature model against the plant", th_err, 3.0, "K", "max",
                 "same run, printed housing", entities=["block:ctrl.thermal", PLANT_ID("C_h"), PLANT_ID("R_ha")], evidence="control.json#plot:step.thermal"),
        mk_check("check:control.speed", "control", "Output speed available at the continuous torque", w_speed, req.speed_min_rad_s, "rad/s", "min",
                 "(bus/sqrt3 - R i) / ((2/3) Kt) / ratio at the continuous current needed for the required continuous torque",
                 entities=["req:speed_min_rad_s", "req:torque_cont_nm", PLANT_ID("Kt")]),
        mk_check("check:control.torque_cont", "control", "Continuous output torque the current limit allows", dv["tau_out_cont"], req.torque_cont_nm, "Nm", "min",
                 "i_cont x Kt x ratio x eta", entities=["req:torque_cont_nm", "block:ctrl.limits", PLANT_ID("eta")], confidence="estimate"),
        mk_check("check:control.torque_peak", "control", "Peak output torque the current limit allows", dv["tau_out_peak"], req.torque_peak_nm, "Nm", "min",
                 "i_peak x Kt x ratio x eta", entities=["req:torque_peak_nm", "block:ctrl.limits", PLANT_ID("eta")], confidence="estimate"),
    ]
    if lib_kind != "rust-core":
        checks.append(mk_check("check:control.core_is_standin", "model", "Closed-loop evidence comes from the stand-in plant, not the physics core", 1.0, 0.0, "", "max",
                               "libknuckle_core.so was not found; the numbers above are NOT release evidence", confidence="unknown"))

    # ------------------------------------------------------------------ block diagram
    B = lambda id, title, kind, eq, x, y, ents: dict(id=id, title=title, kind=kind, equation=eq, x=x, y=y, entities=ents)
    blocks = [
        B("block:ctrl.traj", "Move profile", "reference", "v = clamp(sqrt(2 a |th* - th_ref|), vmax); th_ref += v Ts", 40, 120, ["signal:th_target"]),
        B("block:ctrl.pos_loop", "Position loop", "P + dead zone", "w_cmd = w_ref + Kp (e - dz(e, db)),  e = th_ref - q_hat", 220, 120, ["param:ctrl.pos_kp", "param:ctrl.pos_deadzone", "signal:q_hat"]),
        B("block:ctrl.vel_loop", "Velocity loop", "PI", "i = Kv (N w_cmd - wm_hat) + Ki integral(...) + i_ff", 400, 120, ["param:ctrl.vel_kp", "param:ctrl.vel_ki", "signal:wm_hat"]),
        B("block:ctrl.ff", "Feed-forward", "feed-forward", "i_ff = [J a + Fc sgn(w_ref) + B w_ref + G sin(q_hat)/N] / Kt", 400, 20, ["param:ctrl.ff_acc", "param:ctrl.ff_coulomb", "param:ctrl.ff_viscous", "param:ctrl.ff_gravity"]),
        B("block:ctrl.limits", "Limits", "saturation", "|i| <= min(i_peak, derate(Tw, Th), I2t)", 580, 120, ["param:ctrl.i_peak", "param:ctrl.i_cont", "signal:iq_ref"]),
        B("block:ctrl.cur_loop", "Current loop (driver board)", "PI, 10 kHz", "v = Kp (i* - i) + Ki integral(i* - i) + back-EMF", 760, 120, ["param:ctrl.cur_kp", "param:ctrl.cur_ki", "signal:iq"]),
        B("block:plant.motor", "Motor", "plant", "Jm dwm = Kt iq - tau_t / N,  v = R i + L di/dt + (2/3) Kt wm", 940, 120, [PLANT_ID("Kt"), PLANT_ID("J_rotor"), PLANT_ID("R")]),
        B("block:plant.reducer", "Reducer", "plant", "tau_t = k dz(qm/N - q, play) + c dw ;  friction budget", 940, 240, [PLANT_ID("k_out"), PLANT_ID("backlash"), PLANT_ID("tc_out")]),
        B("block:plant.load", "Arm and payload", "plant", "J q'' = tau_t - G sin q + tau_ext", 760, 240, [PLANT_ID("payload_m"), PLANT_ID("arm_J")]),
        B("block:ctrl.observer", "Observer", "Kalman, 1 kHz", "motor: qm, wm, dm (iq known);  output: q, w, dq", 400, 300, ["param:ctrl.obs_hz_motor", "signal:qm", "signal:q"]),
        B("block:ctrl.thermal", "Thermal model", "model", "Tw, Th from 1.5 R(T) iq^2 through C_w, R_wh, C_h, R_ha", 580, 300, [PLANT_ID("C_w"), PLANT_ID("R_wh"), PLANT_ID("C_h"), PLANT_ID("R_ha")]),
        B("block:ctrl.abs_pos", "Absolute position", "vernier", "(pinion angle, motor angle) -> output angle, then tracked", 220, 300, ["signal:qm", "signal:q"]),
    ]
    links = [dict(**{"from": a, "to": b, "signal": s}) for a, b, s in [
        ("block:ctrl.traj", "block:ctrl.pos_loop", "signal:th_ref"), ("block:ctrl.pos_loop", "block:ctrl.vel_loop", "signal:w_cmd"),
        ("block:ctrl.ff", "block:ctrl.vel_loop", "signal:i_ff"), ("block:ctrl.vel_loop", "block:ctrl.limits", "signal:iq_unsat"),
        ("block:ctrl.limits", "block:ctrl.cur_loop", "signal:iq_ref"), ("block:ctrl.cur_loop", "block:plant.motor", "signal:vq"),
        ("block:plant.motor", "block:plant.reducer", "signal:tau_m"), ("block:plant.reducer", "block:plant.load", "signal:tau_t"),
        ("block:plant.load", "block:ctrl.abs_pos", "signal:q"), ("block:plant.motor", "block:ctrl.abs_pos", "signal:qm"),
        ("block:ctrl.abs_pos", "block:ctrl.observer", "signal:q"), ("block:ctrl.observer", "block:ctrl.pos_loop", "signal:q_hat"),
        ("block:ctrl.observer", "block:ctrl.vel_loop", "signal:wm_hat"), ("block:ctrl.thermal", "block:ctrl.limits", "signal:derate"),
        ("block:ctrl.cur_loop", "block:ctrl.thermal", "signal:iq")]]

    # ------------------------------------------------------------------ entities
    ents: list[Entity] = []
    pid = lambda k: PLANT_ID(k)
    for key, gdef in gains.items():
        deps = {"cur_kp": ["L"], "cur_ki": ["R"], "cur_bw": [], "vel_kp": ["Kt", "J_rotor", "J_out", "arm_J", "payload_m", "ratio"],
                "vel_ki": ["Kt", "J_rotor", "J_out", "arm_J", "payload_m"], "vel_bw": ["k_out", "payload_m", "J_rotor"],
                "pos_kp": ["k_out"], "pos_deadzone": ["enc_out_bits"], "w_max": ["v_bus", "Kt", "R", "ratio", "i_cont"],
                "ff_acc": ["J_rotor", "J_out", "arm_J", "payload_m", "Kt"], "ff_coulomb": ["tc_rotor", "tc_out", "Kt"],
                "ff_viscous": ["b_rotor", "b_out", "Kt"], "stick_push": ["ts_out", "tc_out", "Kt"], "ff_gravity": ["arm_m", "arm_l", "payload_m", "g"],
                "i_peak": ["i_peak"], "i_cont": ["i_cont"], "obs_hz_motor": ["J_rotor", "enc_motor_bits"], "derate_winding": ["T_w_max"],
                "derate_housing": ["T_h_max"], "ki_boost": []}.get(key, [])
        ents.append(Entity(id=f"param:ctrl.{key}", title={
            "cur_kp": "Current loop P gain", "cur_ki": "Current loop I gain", "cur_bw": "Current loop bandwidth", "vel_kp": "Velocity loop P gain",
            "vel_ki": "Velocity loop I gain", "vel_bw": "Velocity loop bandwidth", "pos_kp": "Position loop gain", "pos_deadzone": "Position dead zone",
            "ki_boost": "Stiction integral boost", "stick_push": "Breakaway push", "w_max": "Speed limit", "ff_acc": "Acceleration feed-forward", "ff_coulomb": "Friction feed-forward (Coulomb)",
            "ff_viscous": "Friction feed-forward (viscous)", "ff_gravity": "Gravity feed-forward", "i_peak": "Peak current limit", "i_cont": "Continuous current limit",
            "obs_hz_motor": "Observer speed", "derate_winding": "Winding derating band", "derate_housing": "Housing derating band"}[key],
            domain="control", value=round(gdef["value"], 6), unit=gdef["unit"], note=gdef["note"], confidence="calculated",
            source="knuckle/recipes/joint/stages/control.py", depends_on=[pid(k) for k in deps]))
    blk_dep = {"block:ctrl.traj": ["req:speed_min_rad_s"], "block:ctrl.pos_loop": ["param:ctrl.pos_kp", "param:ctrl.pos_deadzone"],
               "block:ctrl.vel_loop": ["param:ctrl.vel_kp", "param:ctrl.vel_ki"], "block:ctrl.ff": ["param:ctrl.ff_acc", "param:ctrl.ff_gravity"],
               "block:ctrl.limits": ["param:ctrl.i_peak", "param:ctrl.i_cont", "block:ctrl.thermal"], "block:ctrl.cur_loop": ["param:ctrl.cur_kp", "param:ctrl.cur_ki"],
               "block:ctrl.observer": ["param:ctrl.obs_hz_motor"], "block:ctrl.thermal": [pid("C_w"), pid("C_h")], "block:ctrl.abs_pos": ["signal:qm", "signal:q"],
               "block:plant.motor": [pid("Kt"), pid("R"), pid("L")], "block:plant.reducer": [pid("k_out"), pid("backlash")], "block:plant.load": [pid("payload_m")]}
    for b in blocks:
        ents.append(Entity(id=b["id"], title=b["title"], domain="control", note=b["equation"], confidence="calculated", source="knuckle/recipes/joint/stages/control.py",
                           depends_on=blk_dep.get(b["id"], [])))
    for sid, title, unit, dep in [("signal:iq", "Measured motor current", "A", ["block:ctrl.cur_loop"]), ("signal:iq_ref", "Current command", "A", ["block:ctrl.limits"]),
                                  ("signal:q_hat", "Estimated output angle", "rad", ["block:ctrl.observer"]), ("signal:wm_hat", "Estimated motor speed", "rad/s", ["block:ctrl.observer"]),
                                  ("signal:th_ref", "Position reference", "rad", ["block:ctrl.traj"]), ("signal:q", "Output angle (pinion encoder)", "rad", ["block:ctrl.abs_pos"]),
                                  ("signal:qm", "Motor angle (motor encoder)", "rad", ["block:ctrl.abs_pos"])]:
        ents.append(Entity(id=sid, title=title, domain="control", unit=unit, confidence="calculated", depends_on=dep))
    for pl in bode + steps:
        ents.append(Entity(id=pl["id"], title=pl["title"], domain="control", confidence="calculated", source="control.json",
                           depends_on=["block:ctrl.vel_loop", "block:ctrl.pos_loop"] + (["block:ctrl.cur_loop"] if "current" in pl["id"] else []) + (["block:ctrl.thermal"] if "thermal" in pl["id"] else [])))
    for ck in checks:
        ents.append(Entity(id=ck.id, title=ck.title, domain="control", value=ck.value, unit=ck.unit, confidence=ck.confidence, depends_on=list(ck.entities)))

    # ------------------------------------------------------------------ write
    candidates = res["candidates"]
    out = dict(
        design=dict(summary=f"{g['wv_hz']:g} Hz velocity loop, {g['kpp']:.1f}/s position loop, {built['cur']['f_hz']:.0f} Hz current loop; "
                            f"worst-case sensitivity peak {worst_pos['ms']:.2f}, phase margin {worst_pos['pm']:.0f} deg",
                    feasible=res["feasible"], criteria=res["criteria"], closed_loop_poles=poles, physics_library=lib_kind,
                    plant_hash=hashlib.sha256(json.dumps(vals, sort_keys=True).encode()).hexdigest()[:12], seconds=round(time.time() - t_start, 1),
                    assumptions=["output inertia = J_out + arm_J + payload_m arm_l^2; gravity torque amplitude (arm_m/2 + payload_m) arm_l g",
                                 "the SIL uses a pinion ratio of 3; the layout stage fixes the real one",
                                 "sensors are the physics core's delayed, quantised encoders; no ADC noise on the current is modelled"]),
        gains=gains, bode=bode, steps=steps, blocks=blocks, links=links,
        margins=dict(nominal=dict(pm_deg=m_pos["pm_deg"], gm_up_db=m_pos["gm_up_db"], gm_low_db=m_pos["gm_low_db"], ms=m_pos["ms"], w_gc=m_pos["w_gc"]),
                     worst_cascade=worst_pos, worst_velocity=worst_vel, current=dict(pm_deg=cur["pm_deg"], gm_db=cur["gm_db"], w_gc=cur["w_gc"])),
        episode=met, robustness=mc_out, scan=candidates, integral_tuning=tune,
        thermal_run=dict(tw_error_k=tw_err, th_error_k=th_err, fault=thermal_fault, hold_torque_nm=tau_hold),
    )
    ctx.dump("control.json", headers.clean(out))
    ctx.dump("checks.json", [ck.model_dump(mode="json") for ck in checks])
    ctx.dump("entities.json", [e.model_dump(mode="json") for e in ents])
    ctx.log(f"control done in {time.time() - t_start:.0f} s: {sum(c.status == 'pass' for c in checks)} of {len(checks)} checks pass")
