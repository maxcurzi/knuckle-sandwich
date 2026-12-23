"""Closed-loop experiments with the firmware's own control C against the physics core (used by the control stage and tests)."""
from __future__ import annotations
import numpy as np
from . import sil as S
from .model import sample

TGT1, TGT2 = 0.8, 0.2           # rad: the two reference points of the standard episode
T_MOVE1, T_DIST0, T_DIST1, T_MOVE2, T_END = 0.2, 2.5, 3.5, 4.0, 6.0
TAU_DIST = 0.4                  # Nm external torque step


def standard_episode(inc, vals, vmax=6.0, amax=40.0, dist=TAU_DIST, q0=0.0, seconds=T_END):
    j = S.Sil(inc, vals, q0=q0)
    e = j.arm()
    if e != 0:
        raise RuntimeError(f"could not arm: error {e}")
    j.at(T_MOVE1, "MOVE", TGT1, vmax, amax)
    if dist:
        j.disturb(T_DIST0, T_DIST1, dist)
    j.at(T_MOVE2, "MOVE", TGT2, vmax, amax)
    log = j.run(seconds)
    log["lib_kind"] = j.lib_kind
    return log


def episode_metrics(log: dict) -> dict:
    t, q = log["t"], log["q"]
    ix = lambda x: int(np.searchsorted(t, x))
    i0, i1 = ix(T_MOVE1), ix(T_DIST0 - 0.05)
    step1 = TGT1 - q[i0 - 1]
    band = max(0.02 * abs(step1), 2e-3)
    out = np.abs(q[i0:i1] - TGT1) > band
    idx = np.where(out)[0]
    settle = float((idx[-1] + 1) * (t[1] - t[0])) if len(idx) else 0.0
    if len(idx) and idx[-1] == i1 - i0 - 1:
        settle = float("inf")
    over = float(max(0.0, (q[i0:i1].max() - TGT1)))
    err1 = float(q[i1] - TGT1)
    dist_dev = float(np.abs(q[ix(T_DIST0):ix(T_DIST1)] - TGT1).max()) if T_DIST1 > T_DIST0 else 0.0
    i2 = ix(T_END - 0.5)
    err2 = float(q[-1] - TGT2)
    ptp = float(max(np.ptp(q[i1 - 300:i1]), np.ptp(q[i2:])))
    rec = np.where(np.abs(q[ix(T_DIST1):ix(T_MOVE2) - 1] - TGT1) < band)[0]
    return dict(settle_s=settle, overshoot_rad=over, err_rest1_rad=err1, err_rest2_rad=err2, dist_dev_rad=dist_dev,
                ptp_rest_rad=ptp, iq_max=float(np.abs(log["iq"]).max()), fault=int(log["fault"].max()), state_end=int(log["state"][-1]),
                tw_max=float(log["Tw"].max()), th_max=float(log["Th"].max()),
                recover_s=float(rec[0] * (t[1] - t[0])) if len(rec) else float("inf"))


def monte_carlo(inc, vals, rand, n=80, seed=1234, log=lambda m: None) -> dict:
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(n):
        pv = sample(vals, rand, rng)
        try:
            lg = standard_episode(inc, pv)
            m = episode_metrics(lg)
        except Exception as e:                                     # a run that cannot even arm is a failure, not a skipped sample
            m = dict(settle_s=float("inf"), overshoot_rad=float("nan"), err_rest1_rad=float("nan"), err_rest2_rad=float("nan"),
                     dist_dev_rad=float("nan"), ptp_rest_rad=float("nan"), iq_max=float("nan"), fault=-1, state_end=-1,
                     tw_max=float("nan"), th_max=float("nan"), recover_s=float("inf"), error=str(e))
        m["payload_m"] = pv["payload_m"]; m["backlash_deg"] = float(np.degrees(pv["backlash"])); m["k_out"] = pv["k_out"]
        m["tc_out"] = pv["tc_out"]
        rows.append(m)
    ok = [(r["settle_s"] <= 1.0 and abs(r["err_rest1_rad"]) <= 5e-3 and abs(r["err_rest2_rad"]) <= 5e-3 and r["fault"] == 0
           and r["state_end"] == 2 and r["ptp_rest_rad"] <= 3e-3) for r in rows]
    return dict(n=n, seed=seed, rows=rows, success=float(np.mean(ok)), ok=[bool(x) for x in ok])


def pct(rows, key, p, absval=True):
    x = np.array([abs(r[key]) if absval else r[key] for r in rows], dtype=float)
    x = x[np.isfinite(x)]
    return float(np.percentile(x, p)) if len(x) else float("nan")


P_KIV, P_KI_BOOST, P_STICK = 2, 12, 13          # indices in kn_param_table (firmware/core/kn_core.c)


def _ok(m):
    return (m["settle_s"] <= 1.0 and abs(m["err_rest1_rad"]) <= 5e-3 and abs(m["err_rest2_rad"]) <= 5e-3 and m["fault"] == 0
            and m["state_end"] == 2 and m["ptp_rest_rad"] <= 3e-3)


def tune_stiction(inc, vals, rand, kiv0, scales=(1.0, 2.0), boosts=(2.0, 3.0, 5.0), sticks=(0.0, 0.15, 0.3, 0.5), n=40, seed=777, log=lambda m: None) -> dict:
    """Pick the integral gain, the stationary boost and the breakaway push against the friction/backlash ranges.

    Stick-slip hunting depends on all three and not on anything the linear margins can see; this is where it is found. Uses its own
    random plants (seed differs from the verification run in the control stage)."""
    rng = np.random.default_rng(seed)
    plants = [sample(vals, rand, rng) for _ in range(n)]
    table = []
    for sc in scales:
        for b in boosts:
            for st in sticks:
                fails, errs, ptps = 0, [], []
                for pv in plants:
                    j = S.Sil(inc, pv)
                    j.arm(); j.cmd("SET_PARAM", P_KIV, kiv0 * sc); j.cmd("SET_PARAM", P_KI_BOOST, b); j.cmd("SET_PARAM", P_STICK, st)
                    j.at(T_MOVE1, "MOVE", TGT1, 6.0, 40.0); j.disturb(T_DIST0, T_DIST1, TAU_DIST); j.at(T_MOVE2, "MOVE", TGT2, 6.0, 40.0)
                    m = episode_metrics(j.run(T_END))
                    fails += (not _ok(m)); errs += [abs(m["err_rest1_rad"]), abs(m["err_rest2_rad"])]; ptps.append(m["ptp_rest_rad"])
                table.append(dict(kiv_scale=sc, boost=b, stick_i=st, fails=fails, p95_err=float(np.percentile(errs, 95)), p95_hunt=float(np.percentile(ptps, 95))))
    best = min(table, key=lambda r: r["fails"] + 100.0 * r["p95_hunt"] + 50.0 * r["p95_err"])
    log(f"stiction tuning: kiv x{best['kiv_scale']}, boost {best['boost']}, breakaway push {best['stick_i']} A, {best['fails']} of {n} plants fail")
    return dict(best=best, table=table, n=n, seed=seed)
