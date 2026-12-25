"""Policy files: {task, rate_hz, obs:[{name,scale}], layers:[{W,b}], activation:"tanh", action:"iq_ref", action_scale, ...}.

`forward` is the reference the C inference is tested against. `random_policy` exists for tests only (real policies come from the learn stage).
"""
from __future__ import annotations
import numpy as np

OBS_NAMES = "cos_q sin_q w q_err w_ref iq_prev tw_norm qm_lag".split()


def _weights(layer, n_in, n_out, square_layout="in_out"):
    W = np.array(layer["W"], dtype=np.float64)
    if W.shape == (n_in, n_out) and not (n_in == n_out and square_layout == "out_in"):
        W = W.T
    if W.shape != (n_out, n_in):
        raise ValueError(f"weight shape {W.shape} does not fit {n_in} -> {n_out}")
    return W


def forward(policy: dict, obs: dict[str, float]) -> float:
    """tanh hidden layers, linear output, clipped to [-1, 1], times action_scale (A)."""
    x = np.array([obs[o["name"]] * o["scale"] for o in policy["obs"]], dtype=np.float64)
    layers = policy["layers"]
    n_in = len(x)
    for i, L in enumerate(layers):
        b = np.array(L["b"], dtype=np.float64)
        W = _weights(L, n_in, len(b), policy.get("W_layout", "in_out"))
        x = W @ x + b
        if i < len(layers) - 1:
            x = np.tanh(x)
        n_in = len(b)
    return float(np.clip(x[0], -1.0, 1.0) * policy["action_scale"])


def random_policy(task="track", hidden=(32, 32), seed=0, action_scale=6.5, rate_hz=1000, out_in=True) -> dict:
    """Random weights, for tests only. `out_in` chooses the stored matrix layout."""
    rng = np.random.default_rng(seed)
    sizes = [len(OBS_NAMES), *hidden, 1]
    layers = []
    for a, b in zip(sizes[:-1], sizes[1:]):
        W = rng.normal(0, 1.0 / np.sqrt(a), (b, a))
        layers.append(dict(W=(W if out_in else W.T).tolist(), b=rng.normal(0, 0.1, b).tolist()))
    scales = dict(cos_q=1.0, sin_q=1.0, w=0.1, q_err=1.0, w_ref=0.1, iq_prev=0.15, tw_norm=1.0, qm_lag=20.0)
    return dict(task=task, rate_hz=rate_hz, obs=[dict(name=n, scale=scales[n]) for n in OBS_NAMES], layers=layers, activation="tanh",
                action="iq_ref", action_scale=action_scale, metrics={"note": "random weights, tests only"}, curve=[])
