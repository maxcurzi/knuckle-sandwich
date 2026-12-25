"""Does the coil take the crown? Success per weed against crown error and coil size, without the rest of the mission.

Geometry only: the crown is a disc, the screw axis lands off its centre by a normal error in x and in y. What a coil
does to a crown that it only half catches is not known; three rules span the range until it is tested on the bench.
"""
import numpy as np

RULES = ("clipped crowns are lost", "straight line", "crown centre inside is enough")


def grip(off, crown_r, bore_r, rule="straight line"):
    """Chance that the crown ends up inside the coil. All lengths in the same unit."""
    if rule == RULES[0]:
        return np.asarray(off + crown_r <= bore_r, float)
    if rule == RULES[2]:
        return np.asarray(off <= bore_r, float)
    return np.clip((bore_r - off) / crown_r, 0.0, 1.0)      # 1: wholly inside; 0: its centre is under the wire


def chance(error_mm, bore_mm, a, rule="straight line", own_share=None, n=200_000, seed=0):
    """Success at the first try and after one retry with a fresh look."""
    rng = np.random.default_rng(seed)
    own_share = a["own_share"] if own_share is None else own_share
    crown = rng.uniform(*a["radius_mm"], n)
    own = rng.normal(0, error_mm * np.sqrt(own_share), (n, 2))
    lost = np.ones(n)
    out = []
    for _ in range(2):
        look = rng.normal(0, error_mm * np.sqrt(1 - own_share), (n, 2))
        off = np.hypot(*(own + look).T)
        lost *= 1 - a["root_holds"] * grip(off, crown, bore_mm / 2, rule)
        out.append(float(1 - lost.mean()))
    return out


def table(p, a):
    bore = p["screw"]["inside_d"]
    rows = [dict(error_mm=e, bore_mm=b, rule=r, own_share=s, first_try=f, after_retry=t)
            for e in (2.0, 3.0, 5.0, 8.0) for b in (bore, 24.0, 28.0, 32.0, 36.0) for r in RULES
            for s in ((0.0, a["own_share"], 1.0) if b == bore else (a["own_share"],))
            for f, t in [chance(e, b, a, r, s)]]
    return rows
