"""Automatic cascade design from plant.json (python-control, scipy).

Structure realised by firmware/core (the same C that runs on the joint):
  current loop   PI at 10 kHz on the driver board's SimpleFOC (bandwidth chosen here, modelled as a lag + delay in the analysis)
  observer       fixed-gain Kalman filter on a two-mass model, fed by BOTH encoders, with a backlash dead-zone correction
  velocity loop  PI on the estimated motor speed
  position loop  P on the estimated output angle, with a dead zone of one encoder step and the integrator frozen at rest
  feed-forward   acceleration, Coulomb + viscous friction, gravity (nominal payload)
  limits         peak current, winding / housing temperature derating, driver I2t, user scale
The bandwidth is the largest one whose worst-case sensitivity peak, phase margin and gain margins stay inside the limits for every
corner of the Plant.rand ranges that matter for the linear loop (payload, reducer stiffness, rotor inertia, Kt).
"""
from __future__ import annotations
import math
import warnings
import numpy as np
import scipy.linalg as sla
import control as ct
from .model import derived, corners, T_REF_C as model_T_REF

TS = 1e-3              # slow loop: observer, velocity, position
TS_F = 1e-4            # fast loop (current), 10 kHz
F_CUR_HZ = 300.0       # current-loop bandwidth when plant.json does not say (the core's default i_loop_hz)

warnings.filterwarnings("ignore", category=UserWarning)


# ---------------------------------------------------------------------------------------------------------- models
def mech_matrices(v: dict[str, float]):
    """Continuous two-mass model, states [qm, wm, q, w, d] (motor angle in motor rad, output side in output rad).
    Inputs: iq (A) and dtau (Nm, the torque the engaged-linear model gets wrong inside the backlash dead zone).
    d is a slowly varying torque on the load (gravity at the working point, payload mismatch, friction residue)."""
    N, k, c = v["ratio"], v["k_out"], v["c_out"]
    Jm, JL, Kt = v["J_rotor"], v["J_out"] + v["arm_J"] + v["payload_m"] * v["arm_l"] ** 2, v["Kt"]
    A = np.zeros((5, 5))
    A[0, 1] = 1.0
    # tau_t = k (qm/N - q) + c (wm/N - w);  Jm dwm = Kt iq - tau_t/N ;  JL dw = tau_t + d
    A[1, 0] = -k / N ** 2 / Jm; A[1, 1] = -c / N ** 2 / Jm; A[1, 2] = k / N / Jm; A[1, 3] = c / N / Jm
    A[2, 3] = 1.0
    A[3, 0] = k / N / JL; A[3, 1] = c / N / JL; A[3, 2] = -k / JL; A[3, 3] = -c / JL; A[3, 4] = 1.0 / JL
    B = np.zeros((5, 1)); B[1, 0] = Kt / Jm
    Bb = np.zeros((5, 1)); Bb[1, 0] = -1.0 / (N * Jm); Bb[3, 0] = 1.0 / JL
    return A, B, Bb


def observer_design(v: dict[str, float], ts: float = TS, s_dm=30.0, s_wm=0.01, s_jerk=4.0e3, r_scale=1.0):
    """Two independent fixed-gain Kalman filters (current-estimator form), deliberately NOT a two-mass model.

    A model that couples both encoders through the reducer spring needs the backlash width and the stiffness to be right; with
    play that varies from 0.5x to 3x between units it settled on wrong biases (found in the first closed-loop runs). Instead:
      motor side   states qm, wm, dm :  Jm dwm = Kt iq + dm   (dm: everything the reducer and the load do to the rotor, random walk)
      output side  states q, w, dq   :  constant-acceleration model on the output encoder (dq: acceleration disturbance)
    Combined state order [qm, wm, q, w, dm, dq]. The deflection qm/N - q stays available for plausibility checks."""
    Jm, Kt = v["J_rotor"], v["Kt"]
    A = np.zeros((6, 6))
    A[0, 1] = 1.0; A[1, 4] = 1.0 / Jm           # wm' = dm / Jm (+ Kt iq / Jm)
    A[2, 3] = 1.0; A[3, 5] = 1.0                # w' = dq
    B = np.zeros((6, 1)); B[1, 0] = Kt / Jm
    n = 6
    M = np.zeros((n + 1, n + 1)); M[:n, :n] = A; M[:n, n:n + 1] = B
    E = sla.expm(M * ts)
    Ad, Bd = E[:n, :n], E[:n, n]
    Cd = np.zeros((2, n)); Cd[0, 0] = 1.0; Cd[1, 2] = 1.0
    Gn = np.zeros((n, 4)); Gn[1, 0] = 1.0 / Jm; Gn[4, 1] = 1.0; Gn[3, 2] = 1.0; Gn[5, 3] = 1.0
    QN = np.diag([s_wm ** 2, s_dm ** 2, 1e-3 ** 2, s_jerk ** 2])
    Qd = Gn @ QN @ Gn.T * ts
    lsb_m, lsb_o = 2 * math.pi / 2 ** v["enc_motor_bits"], 2 * math.pi / 2 ** v["enc_out_bits"]
    Rn = np.diag([lsb_m ** 2 / 12, lsb_o ** 2 / 12]) * r_scale
    P = sla.solve_discrete_are(Ad.T, Cd.T, Qd + 1e-20 * np.eye(n), Rn)
    Lc = P @ Cd.T @ np.linalg.inv(Cd @ P @ Cd.T + Rn)
    return dict(Ad=Ad, Bd=Bd, Cd=Cd, Lc=Lc, P=P, n=n)


def plant_cont(v: dict[str, float], f_cur=None):
    """iq_ref -> [qm, q] with the current loop as a lag and the sensor/ZOH/compute delays as a Pade element."""
    f_cur = f_cur or v.get("i_loop_hz", F_CUR_HZ)
    A, B, _ = mech_matrices(v)
    Am, Bm = A[:4, :4], B[:4]
    Cm = np.zeros((2, 4)); Cm[0, 0] = 1; Cm[1, 2] = 1
    mech = ct.ss(Am, Bm, Cm, np.zeros((2, 1)))
    wci = 2 * math.pi * f_cur
    lag = ct.ss([[-wci]], [[wci]], [[1.0]], [[0.0]])
    delay = v["enc_delay"] + 1.5 * TS_F + 0.5 * TS
    num, den = ct.pade(delay, 2)
    dl = ct.tf2ss(ct.tf(num, den))
    return mech * lag * dl


def controller_ss(obs, gains, ts=TS):
    """Discrete controller: y = [qm, q] -> u = iq command (observer, velocity PI, position P; no reference)."""
    Ad, Bd, Cd, L = obs["Ad"], obs["Bd"], obs["Cd"], obs["Lc"]
    N = gains["N"]
    n = Ad.shape[0]
    F = np.zeros((1, n)); F[0, 1] = -gains["kpv"]; F[0, 2] = -gains["kpv"] * N * gains["kpp"]
    G = F / gains["kpv"]
    IL = np.eye(n) - L @ Cd
    Cu_x = F @ IL; Du = F @ L                       # u = Cu_x xh + xi + Du y
    As = np.zeros((n + 1, n + 1)); Bs = np.zeros((n + 1, 2))
    As[:n, :n] = Ad @ IL + np.outer(Bd, Cu_x[0]); As[:n, n] = Bd
    Bs[:n, :] = Ad @ L + np.outer(Bd, Du[0])
    As[n, :n] = gains["kiv"] * ts * (G @ IL)[0]; As[n, n] = 1.0
    Bs[n, :] = gains["kiv"] * ts * (G @ L)[0]
    Cs = np.zeros((1, n + 1)); Cs[0, :n] = Cu_x[0]; Cs[0, n] = 1.0
    return ct.ss(As, Bs, Cs, Du, ts)


def loop_L(v: dict[str, float], obs, gains, kpp=None):
    g = dict(gains)
    if kpp is not None:
        g["kpp"] = kpp
    Pd = ct.c2d(plant_cont(v), TS, "zoh")
    K = controller_ss(obs, g)
    return -(K * Pd), Pd, K


def metrics(L, w=None):
    """Frequency-domain robustness numbers of a discrete loop gain L (negative-feedback convention)."""
    if w is None:
        w = np.logspace(-1.3, math.log10(math.pi / TS * 0.995), 900)
    mag, ph, _ = ct.frequency_response(L, w)
    mag = np.squeeze(mag); ph = np.degrees(np.unwrap(np.squeeze(ph)))
    S = 1.0 / np.abs(1.0 + mag * np.exp(1j * np.radians(ph)))
    wph = (ph + 180.0 + 180.0) % 360.0 - 180.0      # phase relative to -180, wrapped to (-180, 180]
    lm = np.log(mag)
    pm, wgc, pm_all = None, None, None
    gm_up, gm_low = None, None
    for i in range(1, len(w)):
        if lm[i - 1] * lm[i] < 0:                    # unity-gain crossing
            f = lm[i - 1] / (lm[i - 1] - lm[i]); p = wph[i - 1] + f * (wph[i] - wph[i - 1])
            pm_all = p if pm_all is None else min(pm_all, p)
            if pm is None:                          # the main crossover: first unity-gain crossing from the low-frequency side
                pm, wgc = p, w[i - 1] * (w[i] / w[i - 1]) ** f
        if wph[i - 1] * wph[i] < 0 and abs(wph[i - 1] - wph[i]) < 180:   # -180 crossing
            f = wph[i - 1] / (wph[i - 1] - wph[i]); m = math.exp(lm[i - 1] + f * (lm[i] - lm[i - 1]))
            if m < 1:
                g = -20 * math.log10(m); gm_up = g if gm_up is None else min(gm_up, g)
            else:
                g = 20 * math.log10(m); gm_low = g if gm_low is None else min(gm_low, g)
    return dict(ms=float(S.max()), pm_deg=pm, pm_min_all_deg=pm_all, w_gc=wgc, gm_up_db=gm_up, gm_low_db=gm_low,
                w=w, mag=mag, phase=ph, S=S)


def closed_loop_stable(Pd, K) -> bool:
    cl = ct.feedback(Pd, K, sign=1)
    return bool(np.all(np.abs(np.linalg.eigvals(np.array(cl.A))) < 1.0 - 1e-9))


# ---------------------------------------------------------------------------------------------------------- design
def _gains_from(v, dv, wv_hz, kpp_ratio, ki_ratio, J_ref):
    N, Kt = v["ratio"], v["Kt"]
    wv = 2 * math.pi * wv_hz
    kpv = wv * J_ref / Kt                           # A per (rad/s) of motor speed error
    return dict(N=N, kpv=kpv, kiv=kpv * wv * ki_ratio, kpp=wv / kpp_ratio, wv_hz=wv_hz, kpp_ratio=kpp_ratio, ki_ratio=ki_ratio)


def robust_plants(v, rand):
    """The corners that matter for the linear loop: payload x stiffness (9) + two cases with rotor inertia and Kt."""
    keys = [k for k in ("payload_m", "k_out") if rand.get(k)]
    out = list(corners(v, rand, keys)) if keys else [dict(v)]
    for jr, kt in ((0, 1), (1, 0)):
        c = dict(v)
        if rand.get("J_rotor"): c["J_rotor"] = v["J_rotor"] * rand["J_rotor"][jr]
        if rand.get("Kt"): c["Kt"] = v["Kt"] * rand["Kt"][kt]
        if rand.get("payload_m"): c["payload_m"] = v["payload_m"] * rand["payload_m"][0]
        out.append(c)
    return out


def design_cascade(v: dict[str, float], rand: dict, log=lambda m: None, criteria=None):
    crit = dict(ms_max=2.0, pm_min=35.0, gm_min=6.0)
    crit.update(criteria or {})
    dv = derived(v)
    obs = observer_design(v)
    plants = robust_plants(v, rand)
    J_ref = dv["J_tot_m"]
    cand, best = [], None
    miss = 0
    for wv_hz in (2, 3, 4, 5, 6, 8, 10, 12, 15):
        if miss >= 2:                      # two bandwidths in a row without a feasible gain set: higher ones will not work either
            break
        n_ok = sum(c["ok"] for c in cand)
        for kr in (3.0, 5.0):
            # Integral gain: only a starting point. The final value and the stationary boost come from a Monte Carlo over the
            # friction range (runs.tune_stiction): the linear margins cannot see stick-slip hunting.
            for ki in (0.09,):
                g = _gains_from(v, dv, wv_hz, kr, ki, J_ref)
                worst = dict(ms=0.0, pm=999.0, gm_up=999.0, gm_low=999.0, stable=True)
                for pv in plants:
                    L, Pd, K = loop_L(pv, obs, g)
                    m = metrics(L)
                    st = closed_loop_stable(Pd, K)
                    worst["stable"] &= st
                    worst["ms"] = max(worst["ms"], m["ms"])
                    if m["pm_deg"] is not None: worst["pm"] = min(worst["pm"], m["pm_deg"])
                    if m["gm_up_db"] is not None: worst["gm_up"] = min(worst["gm_up"], m["gm_up_db"])
                    if m["gm_low_db"] is not None: worst["gm_low"] = min(worst["gm_low"], m["gm_low_db"])
                    if not st:
                        break
                ok = (worst["stable"] and worst["ms"] <= crit["ms_max"] and worst["pm"] >= crit["pm_min"]
                      and worst["gm_up"] >= crit["gm_min"] and worst["gm_low"] >= crit["gm_min"])
                cand.append(dict(g=g, worst=worst, ok=ok))
        miss = 0 if sum(c["ok"] for c in cand) > n_ok else miss + 1
    feas = [c for c in cand if c["ok"]]
    if feas:
        # fastest feasible bandwidth, then the best sensitivity
        feas.sort(key=lambda c: (-c["g"]["wv_hz"], c["worst"]["ms"]))
        best = feas[0]
    else:
        stab = [c for c in cand if c["worst"]["stable"]] or cand
        stab.sort(key=lambda c: c["worst"]["ms"])
        best = stab[0]
    log(f"velocity loop {best['g']['wv_hz']} Hz, worst Ms {best['worst']['ms']:.2f}, worst PM {best['worst']['pm']:.0f} deg, feasible={best['ok']}")
    return dict(gains=best["g"], worst=best["worst"], feasible=best["ok"], criteria=crit, obs=obs, J_ref=J_ref,
                candidates=[dict(wv_hz=c["g"]["wv_hz"], kpp_ratio=c["g"]["kpp_ratio"], ki_ratio=c["g"]["ki_ratio"], ok=c["ok"],
                                 ms=c["worst"]["ms"], pm=c["worst"]["pm"] if c["worst"]["pm"] < 900 else None,
                                 stable=c["worst"]["stable"]) for c in cand])


def current_loop(v):
    """PI that cancels the electrical pole: Kp = L wc, Ki = R wc (SimpleFOC convention: V/A, V/(A s))."""
    f = v.get("i_loop_hz", F_CUR_HZ)
    wc = 2 * math.pi * f
    return dict(kp=v["L"] * wc, ki=v["R"] * wc, f_hz=f)


def current_loop_bode(v):
    wc = 2 * math.pi * v.get("i_loop_hz", F_CUR_HZ)
    R, L = v["R"], v["L"]
    Lt = ct.tf([L * wc, R * wc], [1, 0]) * ct.tf([1], [L, R]) * ct.tf(*ct.pade(1.5 * TS_F, 2))
    w = np.logspace(1, math.log10(math.pi / TS_F), 400)
    mag, ph, _ = ct.frequency_response(Lt, w)
    mag = np.squeeze(mag); ph = np.degrees(np.unwrap(np.squeeze(ph)))
    wph = ph + 180.0
    i = np.where(np.diff(np.sign(np.log(mag))) != 0)[0]
    pm = float(wph[i[0]]) if len(i) else None
    wgc = float(w[i[0]]) if len(i) else None
    j = np.where(np.diff(np.sign(wph)) != 0)[0]
    gm = float(-20 * np.log10(mag[j[0]])) if len(j) else None
    return dict(w=w, mag=mag, phase=ph, pm_deg=pm, w_gc=wgc, gm_db=gm)


def build(v: dict[str, float], rand: dict, hw: dict, lib: dict, log=lambda m: None) -> dict:
    """Everything the C header and the stage need. `hw`: pin_ratio etc.  `lib`: driver numbers from library/modules.json."""
    dv = derived(v)
    res = design_cascade(v, rand, log)
    g, obs = res["gains"], res["obs"]
    N = v["ratio"]
    lsb_out = dv["lsb_out"]
    db = 1.0 * lsb_out
    h_max = 0.5 * v["backlash"] * (rand["backlash"][1] if rand.get("backlash") else 1.0)
    k_min = v["k_out"] * (rand["k_out"][0] if rand.get("k_out") else 1.0)
    mis_bound = h_max + dv["tau_out_peak"] / k_min + 0.02
    w_out_max = 0.8 * dv["w_out_max"]
    G = dv["G"]
    c = dict(
        TS_S=TS, N=N, KT=v["Kt"], K_OUT=v["k_out"], BACKLASH_H=0.5 * v["backlash"],
        KPP=g["kpp"], KPV=g["kpv"], KIV=g["kiv"], DB=db, WMAX_OUT=w_out_max, CMD_TIMEOUT_MS=250.0, T_AMB_DEFAULT=v["T_amb"],
        FF_ACC=(v["J_rotor"] * N + (v["J_out"] + v["arm_J"] + v["payload_m"] * v["arm_l"] ** 2) / N) / v["Kt"],
        FF_TC=v["tc_rotor"] + v["tc_out"] / N, FF_B=v["b_rotor"] * N + v["b_out"] / N, FF_W0=0.05, FF_G=G,
        I_PEAK=v["i_peak"], I_CONT=v["i_cont"], I_HARD=lib["i_hard"], R_REF=v["R"], ALPHA_CU=v["alpha_cu"],
        C_W=v["C_w"], R_WH=v["R_wh"], C_H=v["C_h"], R_HA=v["R_ha"], TW_MAX=v["T_w_max"], TH_MAX=v["T_h_max"],
        DERATE_W_K=15.0, DERATE_H_K=8.0, DRV_TAU_S=4.0, T_REF=model_T_REF,
        VBUS_MIN=max(9.0, 0.6 * v["v_bus"]), VBUS_MAX=min(1.25 * v["v_bus"], lib["vbus_ovp"] - 3.0), V_BUS_NOM=v["v_bus"],
        MIS_BOUND=mis_bound, STALL_TICKS=3000, KI_BOOST=3.0, STICK_I=0.0, STICK_E0=3.0 * db,
    )
    return dict(c=c, res=res, obs=obs, dv=dv, cur=current_loop(v), hw=hw)
