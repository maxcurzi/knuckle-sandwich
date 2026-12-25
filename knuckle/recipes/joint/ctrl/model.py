"""Plant parameter helpers shared by the control design, the SIL harness and the identification.

`plant.json` is `{"params": {key: {value, unit, confidence, source, rand}}}` (schema.Plant). Everything here works on plain dicts of
floats so that it is cheap to call inside a Monte Carlo loop.

Physical conventions (the ones the Rust core and the C firmware share; if the core differs, this is the place to look first):
  * angle 0 = arm hanging down, gravity torque on the output = -G sin(q) with G = (arm_m * arm_l / 2 + payload_m * arm_l) * g
  * output inertia J_L = J_out + arm_J + payload_m * arm_l^2   (arm_J is about the joint axis, arm mass centred at arm_l / 2)
  * Kt in Nm per ampere of phase-current amplitude, back-EMF (2/3) Kt w_m, copper loss 1.5 R(T) iq^2, R(T) = R (1 + alpha (T - 25))
  * backlash is the total free angle at the output (rad); k_out, c_out act on the output side of the reducer
"""
from __future__ import annotations
import json
import math
from pathlib import Path
import numpy as np
from knuckle.schema import PLANT_KEYS


def load_values(src) -> tuple[dict[str, float], dict[str, tuple[float, float] | None], dict]:
    """plant.json (path, dict or Plant) -> (nominal values, rand ranges, raw params)."""
    if isinstance(src, (str, Path)):
        src = json.loads(Path(src).read_text())
    if hasattr(src, "model_dump"):
        src = src.model_dump(mode="json")
    params = src["params"]
    missing = [k for k in PLANT_KEYS if k not in params]
    if missing:
        raise KeyError(f"plant.json lacks: {missing}")
    vals = {k: float(params[k]["value"]) for k in PLANT_KEYS}
    for k in EXTRA_KEYS:                                   # optional entries the physics core understands (defaults live in the core)
        if k in params:
            vals[k] = float(params[k]["value"])
    rand = {k: (tuple(params[k]["rand"]) if params[k].get("rand") else None) for k in PLANT_KEYS}
    return vals, rand, params


EXTRA_KEYS = ["i_loop_hz", "w_filter_s", "R_ext"]      # optional plant entries after PLANT_KEYS, in the core's order
T_REF_C = 20.0                                          # temperature at which R is given (the core's convention)


def vector(vals: dict[str, float]) -> np.ndarray:
    keys = list(PLANT_KEYS)
    for k in EXTRA_KEYS:                                # extras are passed only as a complete prefix
        if k not in vals:
            break
        keys.append(k)
    return np.array([vals[k] for k in keys], dtype=np.float64)


def sample(vals: dict[str, float], rand: dict, rng: np.random.Generator) -> dict[str, float]:
    """One domain-randomised plant: value * U(lo, hi) for every parameter that has a range."""
    out = dict(vals)
    for k, r in rand.items():
        if r:
            out[k] = vals[k] * float(rng.uniform(r[0], r[1]))
    return out


def corners(vals, rand, keys, which=("lo", "hi")):
    """Plants with the listed keys at their range ends (everything else nominal); used for worst-case margin scans."""
    import itertools
    ranges = [[vals[k] * rand[k][0], vals[k], vals[k] * rand[k][1]] if rand.get(k) else [vals[k]] for k in keys]
    for combo in itertools.product(*ranges):
        v = dict(vals)
        for k, x in zip(keys, combo):
            v[k] = x
        yield v


def derived(v: dict[str, float]) -> dict[str, float]:
    N = v["ratio"]
    J_L = v["J_out"] + v["arm_J"] + v["payload_m"] * v["arm_l"] ** 2
    G = (v["arm_m"] * v["arm_l"] * 0.5 + v["payload_m"] * v["arm_l"]) * v["g"]
    Jm = v["J_rotor"]
    # reflected inertia seen by the motor when the reducer is engaged, and its two-mass resonance
    J_tot_m = Jm + J_L / N ** 2
    Jm_out = Jm * N ** 2
    f_res = math.sqrt(v["k_out"] * (1.0 / Jm_out + 1.0 / J_L)) / (2 * math.pi)
    # speed limit: voltage v_bus / sqrt(3), back-EMF (2/3) Kt w_m, minus the resistive drop at continuous current
    wm_max = (v["v_bus"] / math.sqrt(3.0) - v["R"] * v["i_cont"]) / ((2.0 / 3.0) * v["Kt"])
    return dict(N=N, J_L=J_L, G=G, Jm=Jm, J_tot_m=J_tot_m, f_res_hz=f_res, wm_max=wm_max, w_out_max=wm_max / N,
                tau_out_peak=v["Kt"] * v["i_peak"] * N * v["eta"], tau_out_cont=v["Kt"] * v["i_cont"] * N * v["eta"],
                lsb_m=2 * math.pi / 2 ** v["enc_motor_bits"], lsb_out=2 * math.pi / 2 ** v["enc_out_bits"])
