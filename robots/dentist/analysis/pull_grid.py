"""Plays one weed pull for every combination of soil, slope, ground and grass that the studio page "Pull" offers.

    uv run python robots/dentist/analysis/pull_grid.py        (three processes, about 40 minutes)

Writes pulls-<grass>.json and torque_need.json next to this file. Each run is one full simulation from ../pull, nothing is interpolated.
"""
import json
import sys
from itertools import product
from multiprocessing import Pool
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "pull"))
import model as M  # noqa: E402
import run as R  # noqa: E402

SOIL = (6, 8, 10, 12, 14, 16, 18, 20, 22, 24, 26, 30, 36, 45)          # kPa
SLOPE = [(0, "up")] + [(s, w) for s in (5, 10, 15) for w in ("up", "down", "across")]
BUMP = (-3, 0, 1, 2, 3, 5)                                            # mm, ground under the foot against the wheels
GRASS = dict(wet=0.35, slippery=0.20, dry=0.60)
STEPS = 24                                                            # points kept along one pull
KEEP = dict(depth=10, pull=1, twist=100, foot_hold=100, yaw=10, tilt=10, foot_load=1, spindle=100, w0=10, w1=10, w2=10, w3=10)


def job(item):
    grass, (soil, (slope, way), bump) = item
    o = M.simulate(M.variant(M.Case(), soil=float(soil), slope=float(slope), heading=way, bump=float(bump), mu=GRASS[grass], stop_early=True))
    names = [p[0] for p in o["phases"]]
    started = o["phase"] == (names.index("First turn, pushed") if "First turn, pushed" in names else -1)
    begin = int(np.argmax(started)) if started.any() else 0
    # on a steep slope over firm soil it can go over while the foot is still being pressed down: then there is no pull to sum up
    s = R.summary(o) if started.any() else dict(outcome="tips", fails_at_mm=0.0, yaw_deg=np.abs(o["yaw"]).max(), tilt_deg=o["tilt"].max(), foot_load_n=o["foot_load"].max(), wheels_off=4)
    at = np.linspace(begin, len(o["t"]) - 1, STEPS).round().astype(int)
    line = {k: np.round(o[k][at] * f).astype(int).tolist() for k, f in KEEP.items()}
    line["spindle"] = np.round(np.abs(o["spindle"][at]) / M.GEAR / M.A["gear_eff"] * 100).astype(int).tolist()
    line["t"] = np.round((o["t"][at] - o["t"][begin]) * 10).astype(int).tolist()
    top = {k: s.get(k) for k in ("outcome", "fails_at_mm", "yaw_deg", "tilt_deg", "slide_mm", "push_n", "pull_n", "foot_load_n", "edge_kpa",
                             "servo_nm", "twist_nm", "hold_over_twist", "depth_mm", "wheels_off")}
    return grass, dict(soil=soil, slope=slope, way=way, bump=bump, **R.clean(top), line=line)


def torque_need():
    """Servo torque that a pull asks for, soil by soil, with a servo that never gives in. Above 30 kPa the robot tips at the first turn instead."""
    M.SCREW_LIMIT, out = 20.0, []
    for kpa in (6, 10, 14, 18, 20, 22, 24, 26, 30):
        s = R.summary(M.simulate(M.variant(M.Case(), soil=float(kpa), stop_early=True)))
        out.append([kpa, round(float(s["servo_nm"]), 3)])
    (HERE / "torque_need.json").write_text(json.dumps(out) + "\n")


def main():
    for grass in GRASS:
        todo = [(grass, c) for c in product(SOIL, SLOPE, BUMP)]
        with Pool(3) as pool:
            runs = [r for _, r in pool.imap(job, todo, chunksize=4)]
        out = dict(grass=grass, grip=GRASS[grass], steps=STEPS, scale=KEEP, spindle_limit=M.P["screw"]["spindle_limit"],
                   soil=SOIL, slope=SLOPE, bump=BUMP, runs=runs)
        (HERE / f"pulls-{grass}.json").write_text(json.dumps(out, separators=(",", ":")) + "\n")
        print(grass, len(runs), flush=True)
    torque_need()


if __name__ == "__main__":
    main()
