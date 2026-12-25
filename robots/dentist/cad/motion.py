"""Works out which parts move with which joint and writes cad/motion.json, so that the studio can move the 3D model.

    uv run python robots/dentist/cad/motion.py REST.json lift=LIFT.json spin=SPIN.json ...

REST.json is the model as robot.glb shows it, every other file the same model with that one joint set to another value (from the CAD program: --pose, --built).
A part is written under the last joint that carries it. `after` names the joint that carries this one, `follows` a joint that drives it through gears or a thread,
`pitch` the mm that a joint on a thread also slides per turn.
"""
import base64
import json
import sys
from pathlib import Path

import numpy as np
from glb import matrix, name

HERE = Path(__file__).resolve().parent
TIES = [  # two mechanisms that the CAD program solves by itself, as formulas. at, r: mm
    dict(joint="foot_crank", by="foot_lift", rule="crank", r=14),                # a pin on a 14 mm crank in a slot: height = 14 - 14 cos(angle)
    dict(joint="tip", by="lift", rule="link", at=125.532, r=14)]                 # the guides turn the last 11.5 mm of lift into tipping: sin(angle) = (lift - at) / 14
TIED = {t[k] for t in TIES for k in ("joint", "by")}


def step(joint, change, along=0.0):
    """Movement of everything behind a joint when its value changes: mm or degrees about its axis, and mm along it for a thread."""
    (point, way), T = np.array(joint["axis"], float), np.eye(4)
    way = way / np.linalg.norm(way)
    if joint["slides"]:
        T[:3, 3] = way * change
        return T
    a, (x, y, z) = np.radians(change), way
    K = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    T[:3, :3] = np.eye(3) + np.sin(a) * K + (1 - np.cos(a)) * K @ K
    T[:3, 3] = point - T[:3, :3] @ point + way * along
    return T


def marks(rest, joints):
    """touch: the lift's value at which the screw's tip meets the turf while the foot stands on it. disc: how far above that tip the release disc rests. mm"""
    up = step(joints["tip"], -joints["tip"]["value"])
    low = {}
    for b in rest["bodies"]:
        if name(b) in ("coil", "disc"):
            p = np.frombuffer(base64.b64decode(rest["shapes"][b["shape"]]["positions"]), "<f4").reshape(-1, 3)
            low[name(b)] = (up @ matrix(b) @ np.c_[p, np.ones(len(p))].T)[2].min()
    return dict(touch=round(float(joints["lift"]["value"] + joints["foot_lift"]["value"] - low["coil"]), 2), disc=round(float(low["disc"] - low["coil"]), 2))


def main():
    rest, posed = json.loads(Path(sys.argv[1]).read_text()), {n: json.loads(Path(f).read_text()) for n, f in (a.split("=") for a in sys.argv[2:])}
    home, joints = {name(b): matrix(b) for b in rest["bodies"]}, {j["name"]: j for j in rest["joints"]}
    carried, follows, pitch = {}, {}, {}
    for lead, b in posed.items():
        now = {j["name"]: j["value"] for j in b["joints"]}
        changed = {n: now[n] - j["value"] for n, j in joints.items() if abs(now[n] - j["value"]) > 1e-6}
        slid = {n[:-2]: changed.pop(n) for n in list(changed) if n.endswith(".z")}
        pitch.update({n: round(d / changed[n] * 360, 4) for n, d in slid.items()})
        for body in b["bodies"]:
            k = name(body)
            T = matrix(body) @ np.linalg.inv(home[k])
            if abs(T - np.eye(4)).max() < 1e-4:
                continue
            by = [n for n, d in changed.items() if abs(step(joints[n], d, slid.get(n, 0)) - T).max() < 2e-3]
            assert by, (k, changed)
            carried.setdefault(by[0], set()).add(k)
        follows.update({n: dict(joint=lead, ratio=round(d / changed[lead], 6)) for n, d in changed.items() if n != lead and n not in TIED})
    out = []
    for n, parts in sorted(carried.items(), key=lambda q: -len(q[1])):
        above = [m for m, q in carried.items() if m != n and q >= parts]
        inside = set().union(*(q for m, q in carried.items() if m != n and q < parts))
        j = joints[n]
        out.append(dict(id=n, slides=j["slides"], at=round(j["value"], 4), limits=j["limits"], point=np.round(j["axis"][0], 4).tolist(), way=np.round(j["axis"][1], 6).tolist(),
                        pitch=pitch.get(n, 0), after=min(above, key=lambda m: len(carried[m])) if above else None, follows=follows.get(n), parts=sorted(f"part:{k}" for k in parts - inside)))
    (HERE / "motion.json").write_text(json.dumps(dict(joints=out, ties=TIES, marks=marks(rest, joints)), separators=(",", ":")) + "\n")
    for j in out:
        print(j["id"], "after", j["after"], "follows", j["follows"], j["at"], j["limits"], len(j["parts"]), j["parts"][:6])


if __name__ == "__main__":
    main()
