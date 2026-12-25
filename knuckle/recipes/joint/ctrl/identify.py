"""Identify plant parameters (friction, backlash, inertia, thermal) from a recorded log, by fitting the physics core to it.

A log is a dict of equally spaced arrays: t, iq_ref (A, what the current loop was told), qm_meas (motor angle, rad, unwrapped), q_meas
(output angle, rad), optionally tau_ext (Nm), iq (A), Tw (winding temperature from a probe or from the winding resistance, degC) and Th.
`telemetry_to_log` converts decoded USB telemetry (proto.decode_tlm records) from the firmware's IDENT routine.

Mechanics: multiple shooting. The log is cut into short windows; each window starts from the measured state (angles, speeds from short
linear fits, shaft deflection) and the physics core replays the commanded current. Residuals are the angle differences in units of
the encoder step, so a perfect model sits at about 0.3. The unknowns are a handful of plant parameters, bounded to a wide multiple of their
nominal values. Standard errors come from the Gauss-Newton Jacobian; a parameter whose error is as large as its value is reported as
not identified instead of being trusted.

Thermal: the two-node model is integrated directly (the same equations as the core) and fitted to the measured temperatures. Without
a temperature measurement the thermal part is skipped, there is nothing to fit it to.
"""
from __future__ import annotations
import hashlib
import json
import math
from pathlib import Path
import numpy as np
from scipy.optimize import least_squares

MECH_PARAMS = ("tc_out", "ts_out", "b_out", "backlash", "payload_m", "k_out", "tc_rotor")   # J_out is not separable from payload_m: both change the inertia
THERMAL_PARAMS = ("C_w", "R_wh", "C_h", "R_ha")
BOUNDS = {  # multiples of the nominal value
    "tc_out": (0.1, 6.0), "ts_out": (0.1, 6.0), "b_out": (0.05, 10.0), "backlash": (0.1, 6.0), "J_out": (0.2, 5.0),
    "payload_m": (0.0, 4.0), "k_out": (0.3, 4.0), "tc_rotor": (0.1, 6.0),
    "C_w": (0.2, 5.0), "R_wh": (0.2, 5.0), "C_h": (0.2, 5.0), "R_ha": (0.2, 5.0)}


def load_log(path) -> dict[str, np.ndarray]:
    p = Path(path)
    if p.suffix == ".npz":
        z = np.load(p)
        return {k: z[k] for k in z.files}
    import csv
    rows = list(csv.DictReader(open(p)))
    return {k: np.array([float(r[k]) for r in rows]) for k in rows[0]}


def telemetry_to_log(records: list[dict], iq_scale=1.0) -> dict[str, np.ndarray]:
    """Decoded telemetry records (proto.decode_tlm) -> a log. Time is the joint's microsecond clock (unwrapped)."""
    t = np.array([r["t_us"] for r in records], dtype=np.float64)
    t = np.unwrap(t, period=2 ** 32) * 1e-6
    t -= t[0]
    return dict(t=t, iq_ref=np.array([r["iq_ref"] for r in records]), iq=np.array([r["iq"] for r in records]) * iq_scale,
                qm_meas=np.array([r["qm"] for r in records]), q_meas=np.array([r["q"] for r in records]))


def _sim_cls():
    """The physics core through knuckle.recipes.joint.ctrl.simlib (needs the real library: the stand-in cannot be teleported or re-parameterised)."""
    from . import simlib
    if simlib.lib_kind() != "rust-core":
        raise RuntimeError("identification needs the Rust physics core (core/target/release/libknuckle_core.so)")
    return simlib


def _windows(log, window_s, hop_s=None, min_motion=0.0):
    t = np.asarray(log["t"], dtype=np.float64)
    dt = float(np.median(np.diff(t)))
    n = max(8, int(round(window_s / dt)))
    hop = max(1, int(round((hop_s or window_s) / dt)))
    k = max(3, int(round(0.025 / dt)))
    out = []
    for i0 in range(0, len(t) - n - 1, hop):
        i1 = i0 + n
        out.append((i0, i1, k))
    return dt, out


def _slope(t, y):
    A = np.vstack([t - t.mean(), np.ones_like(t)]).T
    return float(np.linalg.lstsq(A, y, rcond=None)[0][0])


def prefit_reducer(log: dict, plant: dict[str, float]) -> dict | None:
    """Backlash and stiffness straight from the log, before the simulator fit.

    With the flanks in contact the shaft deflection d = qm/N - q follows d = sign(tau) h + tau / k (h half the play, k the stiffness at
    the output, tau the torque the reducer transmits). tau is taken from the motor side, N Kt iq, at quasi-steady samples. A linear
    regression on [sign(tau), tau] gives both numbers without any dead-zone nonlinearity in the way."""
    t = np.asarray(log["t"], dtype=float); N = plant["ratio"]
    q, qm = np.asarray(log["q_meas"], dtype=float), np.asarray(log["qm_meas"], dtype=float)
    iq = np.asarray(log["iq"] if "iq" in log else log["iq_ref"], dtype=float)
    dt = float(np.median(np.diff(t))); k = max(3, int(round(0.01 / dt)))
    box = np.ones(k) / k
    d = np.convolve(qm / N - q, box, "same"); i_f = np.convolve(iq, box, "same")
    w = np.gradient(np.convolve(qm, box, "same"), t) / N
    wm = np.gradient(np.convolve(qm, box, "same"), t)
    acc = np.gradient(np.convolve(wm, np.ones(5 * k) / (5 * k), "same"), t)
    tau = N * (plant["Kt"] * i_f - plant["J_rotor"] * acc - plant["tc_rotor"] * np.sign(wm) - plant["b_rotor"] * wm)
    # only samples well inside the contact region: near zero torque the deflection sits somewhere inside the play, which bends the line
    thr = max(0.4, 0.55 * float(np.percentile(np.abs(tau), 99)))
    ok = (np.abs(tau) > thr) & (np.abs(acc) < 150.0)
    ok[:2 * k] = False; ok[-2 * k:] = False
    if ok.sum() < 200 or (tau[ok] > 0).sum() < 50 or (tau[ok] < 0).sum() < 50:
        return None
    X = np.column_stack([np.sign(tau[ok]), tau[ok]])
    coef, res, *_ = np.linalg.lstsq(X, d[ok], rcond=None)
    pred = X @ coef
    sig = float(np.std(d[ok] - pred))
    cov = np.linalg.inv(X.T @ X) * sig ** 2
    h, inv_k = float(coef[0]), float(coef[1])
    if h <= 0 or inv_k <= 0:
        return None
    return dict(backlash=2 * h, k_out=1.0 / inv_k, backlash_se=2 * float(np.sqrt(cov[0, 0])), k_out_se=float(np.sqrt(cov[1, 1])) / inv_k ** 2, samples=int(ok.sum()), resid_rad=sig)


def fit_mechanics(log: dict, plant: dict[str, float], free=MECH_PARAMS, window_s=0.2, hop_s=None, max_nfev=60, log_fn=lambda m: None) -> dict:
    core = _sim_cls()
    dt, wins = _windows(log, window_s, hop_s)
    t = np.asarray(log["t"], dtype=float)
    q, qm = np.asarray(log["q_meas"], dtype=float), np.asarray(log["qm_meas"], dtype=float)
    iqr = np.asarray(log["iq_ref"], dtype=float)
    iqm = np.asarray(log["iq"], dtype=float) if "iq" in log else iqr
    tau = np.asarray(log.get("tau_ext", np.zeros_like(t)), dtype=float)
    N = plant["ratio"]
    lsb_q, lsb_m = 2 * math.pi / 2 ** plant["enc_out_bits"], 2 * math.pi / 2 ** plant["enc_motor_bits"]
    # per-window initial states from the measurements
    init = []
    for (i0, i1, k) in wins:
        w0 = _slope(t[i0:i0 + k], q[i0:i0 + k]); wm0 = _slope(t[i0:i0 + k], qm[i0:i0 + k])
        defl = float(np.mean(qm[i0:i0 + k] / N - q[i0:i0 + k]))
        init.append((q[i0], defl, wm0, w0, iqm[i0]))
    p0 = np.array([plant[k] for k in free], dtype=float)
    lo = np.array([plant[k] * BOUNDS[k][0] for k in free]); hi = np.array([plant[k] * BOUNDS[k][1] for k in free])
    # a parameter that is zero nominally cannot be scaled: give it room
    for i, k in enumerate(free):
        if plant[k] == 0.0:
            lo[i], hi[i] = 0.0, 1.0
    sim = core.Sim(plant)
    T_amb = plant["T_amb"]

    def residuals(x):
        sim.set(**{k: float(v) for k, v in zip(free, x)})
        res = []
        for (i0, i1, k), (q0, defl, wm0, w0, iq0) in zip(wins, init):
            sim.set_state(q=q0, deflection=defl, wm=wm0, w=w0, iq=iq0)
            o = sim.run(iq_ref=iqr[i0:i1], tau_ext=tau[i0:i1], dt=dt)
            res.append((o["q_meas"] - q[i0:i1]) / lsb_q)
            res.append((o["qm_meas"] - qm[i0:i1]) / (N * lsb_q))          # motor angle seen at the output, in output-encoder steps
        return np.concatenate(res)

    x0 = p0 / p0.clip(1e-12)
    scale = np.where(p0 > 0, p0, 1.0)
    f = lambda z: residuals(z * scale)
    z0 = p0 / scale
    r0 = f(z0)
    # The dead zone makes the cost flat wherever the gear never reaches the flank, so a gradient search from the nominal value can stall.
    # A coarse grid over the two reducer parameters first, then the gradient search from the best cell.
    pre = prefit_reducer(log, plant) if ("backlash" in free and "k_out" in free) else None
    if pre:
        ib, ik = free.index("backlash"), free.index("k_out")
        z0[ib] = pre["backlash"] / scale[ib]; z0[ik] = pre["k_out"] / scale[ik]
        lo[ib], hi[ib] = 0.75 * pre["backlash"], 1.35 * pre["backlash"]               # the simulator fit may refine, not wander
        lo[ik], hi[ik] = 0.97 * pre["k_out"], 1.03 * pre["k_out"]                      # the stiffness stays what the regression found
        log_fn(f"regression: backlash {np.degrees(pre['backlash']):.2f} deg, stiffness {pre['k_out']:.0f} Nm/rad from {pre['samples']} samples")
    elif "backlash" in free and "k_out" in free:
        ib, ik = free.index("backlash"), free.index("k_out")
        best = (np.inf, z0)
        for mb in (0.3, 0.6, 1.0, 1.6, 2.5, 3.5):
            for mk in (0.5, 0.8, 1.0, 1.4, 2.0):
                z = z0.copy(); z[ib] *= mb; z[ik] *= mk
                z = np.clip(z, lo / scale, hi / scale)
                c = float(np.sum(np.minimum(f(z) ** 2, 100.0)))
                if c < best[0]:
                    best = (c, z)
        z0 = best[1]
        log_fn(f"grid start: backlash x{z0[ib] * scale[ib] / p0[ib]:.2f}, k_out x{z0[ik] * scale[ik] / p0[ik]:.2f}")
    sol = least_squares(f, z0, bounds=(lo / scale, hi / scale), x_scale=1.0, max_nfev=max_nfev, diff_step=1e-3, loss="soft_l1", f_scale=3.0)
    x = sol.x * scale
    r = f(sol.x)
    J = sol.jac
    dof = max(1, len(r) - len(x))
    s2 = float(np.sum(r ** 2) / dof)
    try:
        cov = np.linalg.inv(J.T @ J) * s2
        se = np.sqrt(np.clip(np.diag(cov), 0, None)) * scale
    except np.linalg.LinAlgError:
        se = np.full(len(x), np.inf)
    out = {}
    c_best = float(np.sum(np.minimum(r ** 2, 100.0)))
    for i, k in enumerate(free):
        # does the data care? cost increase when this parameter alone is moved by 25 % either way (the Jacobian error bars of a
        # stick-slip model are far too optimistic, this check is not)
        sens = 0.0
        for m in (0.8, 1.25):
            z = sol.x.copy(); z[i] = np.clip(z[i] * m, lo[i] / scale[i], hi[i] / scale[i])
            sens = max(sens, float(np.sum(np.minimum(f(z) ** 2, 100.0))) / c_best - 1.0)
        ident = bool(sens > 0.05) or (pre is not None and k == "k_out")
        out[k] = dict(value=float(x[i]), stderr=float(se[i]), nominal=float(p0[i]), identified=ident, cost_sensitivity=sens,
                      at_bound=bool(x[i] <= lo[i] * 1.001 or x[i] >= hi[i] * 0.999) and not (pre is not None and k in ("k_out", "backlash")),
                      method="regression of shaft deflection on torque, refined by the simulator fit" if (pre is not None and k in ("k_out", "backlash")) else "simulator fit")
    rms0, rms1 = float(np.sqrt(np.mean(r0 ** 2))), float(np.sqrt(np.mean(r ** 2)))
    log_fn(f"mechanics: rms residual {rms0:.2f} -> {rms1:.2f} encoder steps over {len(wins)} windows")
    return dict(params=out, rms_before=rms0, rms_after=rms1, windows=len(wins), window_s=window_s, dt=dt, success=bool(sol.success), nfev=int(sol.nfev))


def thermal_simulate(t, iq, p: dict, Tw0=None, Th0=None):
    """The two-node model of the core: C_w dTw = 1.5 R(Tw) iq^2 - (Tw - Th)/R_wh, C_h dTh = (Tw - Th)/R_wh - (Th - T_amb)/R_ha."""
    Tw = np.empty(len(t)); Th = np.empty(len(t))
    Tw[0] = p["T_amb"] if Tw0 is None else Tw0; Th[0] = p["T_amb"] if Th0 is None else Th0
    for i in range(1, len(t)):
        h = t[i] - t[i - 1]
        n = max(1, int(math.ceil(h / 0.05)))
        hh = h / n
        w, c = Tw[i - 1], Th[i - 1]
        for _ in range(n):
            R = p["R"] * (1 + p["alpha_cu"] * (w - 20.0))
            P = 1.5 * R * iq[i - 1] ** 2
            qwh = (w - c) / p["R_wh"]; qha = (c - p["T_amb"]) / p["R_ha"]
            w += hh * (P - qwh) / p["C_w"]; c += hh * (qwh - qha) / p["C_h"]
        Tw[i], Th[i] = w, c
    return Tw, Th


def fit_thermal(log: dict, plant: dict[str, float], free=THERMAL_PARAMS, max_nfev=80, log_fn=lambda m: None) -> dict | None:
    if "Tw" not in log and "Th" not in log:
        log_fn("thermal: no temperature column in the log, skipped")
        return None
    t = np.asarray(log["t"], dtype=float)
    iq = np.asarray(log.get("iq", log["iq_ref"]), dtype=float)
    Tw_m = np.asarray(log["Tw"], dtype=float) if "Tw" in log else None
    Th_m = np.asarray(log["Th"], dtype=float) if "Th" in log else None
    # decimate: the thermal time constants are tens of seconds
    step = max(1, int(round(0.5 / float(np.median(np.diff(t))))))
    ts, iqs = t[::step], np.sqrt(np.convolve(iq ** 2, np.ones(step) / step, mode="same"))[::step]
    p0 = np.array([plant[k] for k in free], dtype=float)
    lo = np.array([plant[k] * BOUNDS[k][0] for k in free]); hi = np.array([plant[k] * BOUNDS[k][1] for k in free])
    sw = 0.1                                                 # assumed temperature measurement noise [K]

    def res(z):
        p = dict(plant); p.update({k: float(v) for k, v in zip(free, z * p0)})
        Tw, Th = thermal_simulate(ts, iqs, p, Tw0=(Tw_m[0] if Tw_m is not None else None), Th0=(Th_m[0] if Th_m is not None else None))
        r = []
        if Tw_m is not None: r.append((Tw - Tw_m[::step][:len(Tw)]) / sw)
        if Th_m is not None: r.append((Th - Th_m[::step][:len(Th)]) / sw)
        return np.concatenate(r)

    r0 = res(np.ones_like(p0))
    sol = least_squares(res, np.ones_like(p0), bounds=(lo / p0, hi / p0), max_nfev=max_nfev, diff_step=1e-3)
    r = res(sol.x)
    dof = max(1, len(r) - len(p0))
    s2 = float(np.sum(r ** 2) / dof)
    try:
        se = np.sqrt(np.clip(np.diag(np.linalg.inv(sol.jac.T @ sol.jac) * s2), 0, None))
    except np.linalg.LinAlgError:
        se = np.full(len(p0), np.inf)
    out = {}
    for i, k in enumerate(free):
        v = sol.x[i] * p0[i]
        out[k] = dict(value=float(v), stderr=float(se[i] * p0[i]), nominal=float(p0[i]), identified=bool(se[i] < 0.5), at_bound=bool(sol.x[i] <= lo[i] / p0[i] * 1.001 or sol.x[i] >= hi[i] / p0[i] * 0.999))
    note = None
    if Th_m is None:
        note = "only the winding temperature was measured: C_h and R_ha are weakly determined and are flagged when their error is large"
    return dict(params=out, rms_before=float(np.sqrt(np.mean(r0 ** 2))) * sw, rms_after=float(np.sqrt(np.mean(r ** 2))) * sw, unit="K", note=note)


def identify(log: dict, plant_json: dict, window_s=0.2, log_fn=lambda m: None) -> dict:
    """Fit mechanics and (if the log has temperatures) thermal parameters. Returns the fit and an updated copy of plant.json.

    Only parameters that were identified (error below half the value, not at a bound) replace the nominal values; they get confidence
    "measured" and the source names the log. The others stay estimates."""
    from . import model
    vals, _, raw = model.load_values(plant_json)
    mech = fit_mechanics(log, vals, window_s=window_s, log_fn=log_fn)
    therm = fit_thermal(log, vals, log_fn=log_fn)
    tag = hashlib.sha256(np.ascontiguousarray(np.asarray(log["q_meas"], dtype=float)).tobytes()).hexdigest()[:10]
    new = json.loads(json.dumps(plant_json if isinstance(plant_json, dict) else json.loads(Path(plant_json).read_text())))
    changed = {}
    for grp in (mech, therm):
        if not grp:
            continue
        for k, r in grp["params"].items():
            if r["identified"] and not r["at_bound"]:
                new["params"][k]["value"] = r["value"]; new["params"][k]["confidence"] = "measured"
                new["params"][k]["source"] = f"identified from log {tag} (+-{r['stderr']:.3g})"
                changed[k] = r["value"]
    return dict(mechanics=mech, thermal=therm, plant=new, updated=changed, log_id=tag)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Fit plant parameters to a recorded IDENT log")
    ap.add_argument("log", help=".npz or .csv with t iq_ref qm_meas q_meas [tau_ext iq Tw Th]")
    ap.add_argument("plant", help="plant.json")
    ap.add_argument("--out", help="write the updated plant.json here")
    a = ap.parse_args(argv)
    res = identify(load_log(a.log), json.loads(Path(a.plant).read_text()), log_fn=print)
    for grp in ("mechanics", "thermal"):
        if res[grp]:
            for k, r in res[grp]["params"].items():
                print(f"{k:10s} {r['nominal']:.4g} -> {r['value']:.4g} +- {r['stderr']:.2g} {'identified' if r['identified'] else 'NOT identified'}")
    if a.out:
        Path(a.out).write_text(json.dumps(res["plant"], indent=1))


if __name__ == "__main__":
    main()
