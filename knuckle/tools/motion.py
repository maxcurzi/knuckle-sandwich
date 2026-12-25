"""Things that move: rigid bodies with joints, motors, springs and contact in MuJoCo, and flat linkages over a turn of their crank.

`linkage(...)` below can also be imported by a design program (`from knuckle.tools.motion import linkage`): it takes milliseconds, so it may stand in the quick part.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from xml.sax.saxutils import quoteattr as q

import numpy as np

from . import Case, Tool, ToolProblem, package_version

G = 9.81
SAMPLES = 200                                            # points in every array that comes back
BODY = ("shape", "shapes", "at", "turn", "axis", "mass_g", "density", "material", "com", "inertia_gcm2", "friction", "bounce", "rolling_mm", "collide", "hit", "parts", "velocity", "spin",
        "fixed", "weld", "hinge", "slide", "ball")
SHAPE = ("shape", "at", "turn", "axis", "mass_g", "density")
JOINT = ("at", "axis", "to", "limits", "start", "speed", "damping", "friction", "spring", "rest")
MOTOR = ("joint", "stall_nm", "free_rpm", "max_nm", "stall_n", "free_mm_s", "max_n", "gear", "mm_per_turn", "efficiency", "rotor_gcm2", "volts", "stall_a", "hold", "move", "follow", "speed", "torque", "power",
         "servo_hz", "kp", "kd", "ki")
COMMANDS = ("hold", "move", "follow", "speed", "torque", "power")


# ------------------------------------------------------------------ reading what was asked
def _known(what: str, given: dict, allowed) -> None:
    if not isinstance(given, dict):
        raise ToolProblem(f"{what} has to be a dict with some of {', '.join(allowed)}")
    odd = [k for k in given if k not in allowed]
    if odd:
        raise ToolProblem(f"{what} has no '{odd[0]}'. It takes {', '.join(allowed)}")


def _vec(v, what: str, n: int = 3) -> np.ndarray:
    try:
        a = np.array([float(x) for x in v])
    except (TypeError, ValueError):
        a = np.zeros(0)
    if len(a) != n or not np.isfinite(a).all():
        raise ToolProblem(f"{what} needs {n} numbers, got {v!r}")
    return a


def _unit(v, what: str) -> np.ndarray:
    a = _vec(v, what)
    n = np.linalg.norm(a)
    if n < 1e-12:
        raise ToolProblem(f"{what} has no direction: {v!r}")
    return a / n


def _quat(turn, axis, what: str) -> np.ndarray:
    """w x y z that turns a shape about x, then y, then z (degrees), or puts its z along `axis`."""
    import mujoco
    out = np.array([1.0, 0, 0, 0])
    if axis is not None:
        mujoco.mju_quatZ2Vec(out, _unit(axis, f"axis of {what}"))
        return out
    for i, deg in enumerate(_vec(turn, f"turn of {what}") if turn is not None else ()):
        one, new = np.zeros(4), np.zeros(4)
        mujoco.mju_axisAngle2Quat(one, np.eye(3)[i], math.radians(deg))
        mujoco.mju_mulQuat(new, one, out)
        out = new
    return out


def _nums(a) -> str:
    return " ".join(f"{float(x):.12g}" for x in np.ravel(a))


def _simple(s, what: str) -> tuple[str, str, float]:
    """(MuJoCo type, size attribute, volume in mm3) of a simple shape."""
    kind, dims = s[0], [float(x) for x in s[1:]]
    want = {"box": "x, y, z", "cylinder": "diameter, length", "capsule": "diameter, length over the round ends", "sphere": "diameter"}
    if kind not in want:
        raise ToolProblem(f"{what} is a '{kind}'. Use " + ", ".join(f"('{k}', {v})" for k, v in want.items()) + " in mm, or a build123d solid")
    if len(dims) != want[kind].count(",") + 1 or min(dims) <= 0:
        raise ToolProblem(f"{what}: a {kind} is ('{kind}', {want[kind]}) in mm, all above zero, got {tuple(s)}")
    if kind == "box":
        return kind, _nums([x / 2000 for x in dims]), dims[0] * dims[1] * dims[2]
    r = dims[0] / 2
    if kind == "sphere":
        return kind, _nums([r / 1000]), 4 / 3 * math.pi * r ** 3
    if kind == "capsule":
        c = dims[1] - 2 * r
        if c <= 0:
            raise ToolProblem(f"{what}: a capsule has to be longer than it is thick, got {tuple(s)}")
        return kind, _nums([r / 1000, c / 2000]), math.pi * r * r * c + 4 / 3 * math.pi * r ** 3
    return kind, _nums([r / 1000, dims[1] / 2000]), math.pi * r * r * dims[1]


def _table(v, what: str) -> tuple[np.ndarray, np.ndarray]:
    try:
        a = np.array([[float(x) for x in p] for p in v])
        ok = a.ndim == 2 and a.shape[1] == 2 and len(a) and np.isfinite(a).all() and (np.diff(a[:, 0]) > 0).all()
    except (TypeError, ValueError):
        ok = False
    if not ok:
        raise ToolProblem(f"{what} is a list of (seconds, value) with the time rising, such as [(0, 0), (0.5, 90)]")
    return a[:, 0], a[:, 1]


def _profile(kind: str, v, what: str):
    """A function of time that gives (value, how fast it changes)."""
    if isinstance(v, (int, float)):
        return lambda t: (float(v), 0.0)
    t, y = _table(v, what)
    if len(t) == 1:
        return lambda _: (float(y[0]), 0.0)
    if kind == "move":                                   # smooth moves (fifth order) that stop at every point
        def f(s):
            i = int(np.clip(np.searchsorted(t, s) - 1, 0, len(t) - 2))
            T = t[i + 1] - t[i]
            u = min(max((s - t[i]) / T, 0.0), 1.0)
            return y[i] + (y[i + 1] - y[i]) * u ** 3 * (10 - 15 * u + 6 * u * u), (y[i + 1] - y[i]) * 30 * u * u * (1 - u) ** 2 / T
        return f
    if kind == "follow":
        from scipy.interpolate import CubicSpline
        c = CubicSpline(t, y)
        return lambda s: (float(c(min(max(s, t[0]), t[-1]))), float(c(s, 1)) if t[0] <= s <= t[-1] else 0.0)
    return lambda s: (float(np.interp(s, t, y)), 0.0)


# ------------------------------------------------------------------ contact
def _damping_of_bounce(e: float) -> float:
    """Damping ratio of a spring and damper that can only push and gives back the share e of the speed. The sum is in Schwager and Poeschel, Granular Matter 9 (2007) 465."""
    def back(z):
        w = math.sqrt(1 - z * z)
        a = math.atan2(2 * z * w, 1 - 2 * z * z)
        return math.exp(-z / w * (math.pi - a if a >= 0 else -a))
    lo, hi = 0.0, 1 - 1e-9
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if back(mid) > e else (lo, mid)
    return lo


class _Model:
    """The MJCF text and everything needed to read the answer."""

    def __init__(self, bodies, motors, gears, springs, pins, floor, floor_friction, gravity, no_touch, dt):
        self.dt, self.floor, self.warn, self.dropped = dt, floor, [], set()
        self.gravity = _vec(gravity, "gravity")
        self.bodies, self.meshes, self.sites, self.geoms, self.joints = {}, [], {}, [], {}
        if not isinstance(bodies, dict) or not bodies:
            raise ToolProblem('bodies is a dict: {"arm": dict(shape=("box", 200, 20, 10), at=(100, 0, 0), mass_g=150, hinge=dict(at=(0, 0, 0), axis=(0, 1, 0)))}')
        for n, b in bodies.items():
            if n in ("world", "floor"):
                raise ToolProblem(f"a body cannot be called '{n}'")
            _known(f"body '{n}'", b, BODY)
            self.bodies[n] = self._body(n, b)
        for n, b in self.bodies.items():
            if b["to"] != "world" and b["to"] not in self.bodies:
                raise ToolProblem(f"body '{n}' hangs on '{b['to']}', which does not exist. There is world, {', '.join(self.bodies)}")
            seen, p = {n}, b["to"]
            while p != "world":
                if p in seen:
                    raise ToolProblem(f"bodies {', '.join(sorted(seen))} hang on each other in a circle. Join one of them with pins=[dict(a=, b=, at=)] instead")
                seen.add(p); p = self.bodies[p]["to"]
        self.springs = [self._spring(i, s) for i, s in enumerate(springs or ())]
        self.pins = [self._pin(i, p) for i, p in enumerate(pins or ())]
        self.gears = [self._gear(i, g) for i, g in enumerate(gears or ())]
        self.motors = {n: self._motor(n, m) for n, m in (motors or {}).items()}
        self.floor_friction = float(floor_friction)
        self.pairs = self._pairs(no_touch or ())

    # -------------------------------------------------------- bodies
    def _body(self, n: str, b: dict) -> dict:
        ways = [k for k in ("fixed", "weld", "ball", "slide", "hinge") if b.get(k)]
        if len(ways) > 1 and set(ways) != {"slide", "hinge"}:
            raise ToolProblem(f"body '{n}' is both {' and '.join(ways)}. Give one of fixed=True, weld=\"parent\", hinge=dict(), slide=dict(), ball=dict(), or none of them for a body that is free")
        joints, to = [], b["weld"] if b.get("weld") else "world"
        for kind in ("slide", "hinge", "ball"):
            v = b.get(kind)
            for j in (v if isinstance(v, (list, tuple)) else [v] if v else []):
                _known(f"{kind} of '{n}'", j, JOINT)
                joints.append((kind, j))
        if joints:
            tos = {j.get("to", "world") for _, j in joints}
            if len(tos) > 1:
                raise ToolProblem(f"the joints of '{n}' name different parents: {', '.join(sorted(tos))}")
            to = tos.pop()
        out = dict(to=to, free=not ways, moving=bool(joints) or not ways, joints=[], shapes=[], parts=list(b.get("parts") or [n]))
        for i, (kind, j) in enumerate(joints):
            name = n if len(joints) == 1 else f"{n}.{kind}" + (str(i + 1) if sum(k == kind for k, _ in joints) > 1 else "")
            turn = kind != "slide"
            per = 1.0 if turn else 1000.0                # stiffness and damping per metre inside
            dof = dict(name=name, kind=kind, body=n, to=to, at=_vec(j.get("at", (0, 0, 0)), f"at of the {kind} of '{n}'") if turn else None,
                       axis=_unit(j.get("axis", (0, 0, 1)), f"axis of the {kind} of '{n}'") if kind != "ball" else None, unit=math.degrees(1) if turn else 1000.0,
                       damping=float(j.get("damping", 0)) * per, friction=float(j.get("friction", 0)), spring=float(j.get("spring", 0)) * per)
            for k, v in (("start", 0.0), ("speed", 0.0), ("rest", 0.0)):
                dof[k] = float(j.get(k, v)) / dof["unit"]
            dof["limits"] = None
            if j.get("limits") is not None:
                if kind == "ball":
                    raise ToolProblem(f"a ball joint takes no limits here ('{n}')")
                lo, hi = _vec(j["limits"], f"limits of '{n}'", 2)
                if not lo < hi:
                    raise ToolProblem(f"limits of '{n}' have to be (low, high), got {j['limits']!r}")
                dof["limits"] = (lo / dof["unit"], hi / dof["unit"])
            if turn and "at" not in j:
                raise ToolProblem(f"the {kind} of '{n}' needs at=(x, y, z): the point in mm, where it is drawn, that it turns about")
            self.joints[name] = dof
            out["joints"].append(name)
        for k in ("velocity", "spin"):
            if b.get(k) is not None and not out["free"]:
                raise ToolProblem(f"{k} is for a free body; '{n}' has a joint: give its speed= there")
        out["velocity"], out["spin"] = _vec(b.get("velocity") or (0, 0, 0), f"velocity of '{n}'") / 1000, np.radians(_vec(b.get("spin") or (0, 0, 0), f"spin of '{n}'"))
        out["friction"], out["bounce"], out["rolling"] = float(b.get("friction", 0.5)), float(b.get("bounce", 0)), float(b.get("rolling_mm", 0)) / 1000
        if not 0 <= out["bounce"] < 1:
            raise ToolProblem(f"bounce of '{n}' is the speed after over the speed before, from 0 to below 1, got {out['bounce']}")
        if out["friction"] < 0 or out["rolling"] < 0:
            raise ToolProblem(f"friction and rolling_mm of '{n}' cannot be negative")
        # shapes: each gets a density, so that MuJoCo works out centre and inertia
        given = b.get("shapes")
        if given and b.get("shape") is not None:
            raise ToolProblem(f"body '{n}' has both shape and shapes")
        if given is None:
            given = [{k: b[k] for k in ("shape", "at", "turn", "axis") if b.get(k) is not None}] if b.get("shape") is not None else []
        hit = b.get("hit")
        solid = bool(b.get("collide", True))
        items = [self._shape(n, i, s if isinstance(s, dict) else dict(shape=s), solid and hit is None) for i, s in enumerate(given)]
        density = b.get("density")
        if density is None and b.get("material"):
            from ..kit.materials import get
            density = get(b["material"])["density"]
        own = [i for i in items if i["mass"] is None]
        if b.get("mass_g") is not None:
            left = float(b["mass_g"]) - sum(i["mass"] for i in items if i["mass"] is not None) * 1000
            if float(b["mass_g"]) <= 0 or left < -1e-9 or (left > 1e-9 and items and not own):
                raise ToolProblem(f"mass_g of '{n}' is {b['mass_g']} g and its shapes add up to something else: give the mass of the whole body or of every shape")
            vol = sum(i["vol"] for i in own)
            for i in own:
                i["mass"] = max(left, 0) / 1000 * i["vol"] / vol
        elif density is not None:
            for i in own:
                i["mass"] = i["vol"] * float(density) * 1e-6
        elif own and out["moving"]:
            raise ToolProblem(f"body '{n}' needs mass_g, density (g/cm3) or material")
        out["mass"] = sum(i["mass"] or 0 for i in items) if items else float(b.get("mass_g") or 0) / 1000
        if out["moving"] and out["mass"] <= 0:
            raise ToolProblem(f"body '{n}' moves and has no mass: give a shape with mass_g, density or material, or mass_g with com=(x, y, z)")
        out["com"] = _vec(b["com"], f"com of '{n}'") if b.get("com") is not None else (_vec(b.get("at"), f"at of '{n}'") if not items and b.get("at") is not None else None)
        out["inertia"] = None
        if b.get("inertia_gcm2") is not None:
            if out["com"] is None:
                raise ToolProblem(f"inertia_gcm2 of '{n}' is about its centre of mass: give com=(x, y, z) as well")
            out["inertia"] = _vec(b["inertia_gcm2"], f"inertia_gcm2 of '{n}' (Ixx, Iyy, Izz about the centre of mass)") * 1e-7
            a = sorted(out["inertia"])
            if a[0] <= 0 or a[2] > a[0] + a[1] + 1e-15:
                raise ToolProblem(f"inertia_gcm2 of '{n}' cannot belong to a solid thing: all three are above zero and none is larger than the sum of the other two")
        if not items and out["com"] is None and out["moving"]:
            raise ToolProblem(f"body '{n}' has no shape: give shape=, or com=(x, y, z) for a point mass")
        if hit is not None:
            for i, s in enumerate(hit if isinstance(hit, list) else [hit]):
                h = self._shape(n, len(items) + i, s if isinstance(s, dict) else dict(shape=s), solid)
                h["mass"] = 0.0
                items.append(h)
        out["shapes"] = items
        return out

    def _shape(self, n: str, i: int, s: dict, touch: bool) -> dict:
        what = f"shape {i + 1} of '{n}'"
        _known(what, s, SHAPE)
        x, at = s.get("shape"), _vec(s.get("at", (0, 0, 0)), f"at of {what}")
        quat = _quat(s.get("turn"), s.get("axis"), what)
        name = f"{n}#{i + 1}"
        if hasattr(x, "part") and not hasattr(x, "wrapped"):
            x = x.part
        if hasattr(x, "wrapped") or (hasattr(x, "vertices") and hasattr(x, "faces")):
            from ..kit import mesh as M
            if hasattr(x, "wrapped"):
                size = x.bounding_box().size
                v, f = M.tessellate(x, max(min((size.X ** 2 + size.Y ** 2 + size.Z ** 2) ** 0.5 * 0.002, 0.3), 0.01), 0.35)
            else:
                v, f = np.asarray(x.vertices, float), np.asarray(x.faces, int)
            vol, _, cen, _ = M.mass_props(v, f)
            if vol < 0:
                f, vol = f[:, ::-1], -vol
            if vol < 1e-6:
                raise ToolProblem(f"{what} has no volume")
            if touch:
                from scipy.spatial import ConvexHull
                hull = ConvexHull(v).volume
                if hull > 1.1 * vol:
                    self.warn.append(f"{n} touches other things with its convex hull, which is {hull / vol:.1f} times its real volume: hollows and holes count as full. Give hit=[simple shapes] where that matters")
            self.meshes.append(f"<mesh name={q(name)} inertia=\"exact\" vertex=\"{_nums(v / 1000)}\" face=\"{' '.join(str(int(k)) for k in f.ravel())}\"/>")
            geom, vol, view = f'type="mesh" mesh={q(name)}', vol, None
        else:
            if not isinstance(x, (list, tuple)) or not x or not isinstance(x[0], str):
                raise ToolProblem(f"{what} has to be ('box', x, y, z), ('cylinder', d, length), ('sphere', d), ('capsule', d, length) or a build123d solid, got {x!r}")
            kind, size, vol = _simple(x, what)
            geom, view = f'type="{kind}" size="{size}"', [x[0], *(float(k) for k in x[1:])]
        mass = float(s["mass_g"]) / 1000 if s.get("mass_g") is not None else vol * float(s["density"]) * 1e-6 if s.get("density") is not None else None
        return dict(name=name, geom=geom, at=at, quat=quat, vol=vol, mass=mass, touch=touch, view=view)

    # -------------------------------------------------------- what joins them
    def _has(self, n, what: str) -> str:
        if n != "world" and n not in self.bodies:
            raise ToolProblem(f"{what} names the body '{n}'. There is world, {', '.join(self.bodies)}")
        return n

    def _site(self, body: str, p, what: str) -> str:
        name = f"s{sum(len(v) for v in self.sites.values()) + 1}"
        self.sites.setdefault(body, []).append((name, _vec(p, what)))
        return name

    def _spring(self, i: int, s: dict) -> dict:
        w = f"spring {i + 1}"
        _known(w, s, ("name", "a", "at", "b", "to", "stiffness", "free_mm", "damping", "rope"))
        for k in ("a", "at", "to", "stiffness"):
            if s.get(k) is None:
                raise ToolProblem(f"{w} needs a=, at=(x, y, z), b=, to=(x, y, z) and stiffness= in N/mm: it runs from the point `at` on body a to the point `to` on body b")
        a, b = _vec(s["at"], f"at of {w}"), _vec(s["to"], f"to of {w}")
        L = float(s["free_mm"]) if s.get("free_mm") is not None else float(np.linalg.norm(a - b))
        return dict(name=s.get("name") or f"spring{i + 1}", a=self._site(self._has(s["a"], w), a, w), b=self._site(self._has(s.get("b", "world"), w), b, w), k=float(s["stiffness"]) * 1000,
                    c=float(s.get("damping", 0)) * 1000, L=L / 1000, rope=bool(s.get("rope")))

    def _pin(self, i: int, p: dict) -> dict:
        w = f"pin {i + 1}"
        _known(w, p, ("a", "b", "at", "weld"))
        if p.get("a") is None or p.get("at") is None:
            raise ToolProblem(f"{w} needs a=, b= and at=(x, y, z): the point, as drawn, where the two bodies stay together")
        return dict(a=self._has(p["a"], w), b=self._has(p.get("b", "world"), w), at=_vec(p["at"], f"at of {w}"), weld=bool(p.get("weld")))

    def _joint(self, n, what: str) -> dict:
        if n not in self.joints or self.joints[n]["kind"] == "ball":
            names = [k for k, j in self.joints.items() if j["kind"] != "ball"]
            raise ToolProblem(f"{what} needs a joint that turns or slides and names '{n}'. There is {', '.join(names) or 'none'}. A joint has the name of the body it moves")
        return self.joints[n]

    def _gear(self, i: int, g: dict) -> dict:
        w = f"gear {i + 1}"
        _known(w, g, ("from", "to", "ratio", "mm_per_turn", "stiffness", "damping", "backlash"))
        a, b = self._joint(g.get("from"), w), self._joint(g.get("to"), w)
        if a["kind"] != b["kind"]:                       # a screw, or a rack and pinion
            if g.get("mm_per_turn") is None:
                raise ToolProblem(f"{w} joins something that turns to something that slides: give mm_per_turn")
            k = 2 * math.pi / (float(g["mm_per_turn"]) / 1000)
            k = k if a["kind"] == "hinge" else 1 / k
        else:
            if g.get("ratio") is None:
                raise ToolProblem(f"{w} needs ratio: how many times '{a['name']}' turns while '{b['name']}' turns once, negative when they turn against each other")
            k = float(g["ratio"])
        if not k or not math.isfinite(k):
            raise ToolProblem(f"{w} has a ratio of zero")
        per = 1000.0 if b["kind"] == "slide" else 1.0
        return dict(a=a, b=b, ratio=k, k=float(g["stiffness"]) * per if g.get("stiffness") is not None else None, c=float(g.get("damping", 0)) * per, slack=float(g.get("backlash", 0)) / b["unit"] / 2)

    def _motor(self, n: str, m: dict) -> dict:
        _known(f"motor '{n}'", m, MOTOR)
        j = self._joint(m.get("joint", n), f"motor '{n}'")
        slide = j["kind"] == "slide"
        lead = m.get("mm_per_turn")
        if lead is not None and not slide:
            raise ToolProblem(f"motor '{n}' has mm_per_turn and its joint turns: use gear")
        direct = slide and lead is None                  # a linear motor: N and mm/s
        N = float(m.get("gear", 1)) * (2 * math.pi / (float(lead) / 1000) if lead is not None else 1.0)
        if not N or not math.isfinite(N):
            raise ToolProblem(f"motor '{n}' has a gear of zero")
        for bad in ("stall_nm", "free_rpm", "max_nm") if direct else ("stall_n", "free_mm_s", "max_n"):
            if m.get(bad) is not None:
                raise ToolProblem(f"motor '{n}' " + ("pushes a slide directly: give stall_n, free_mm_s, max_n in N and mm/s, or mm_per_turn if a screw or belt lies between" if direct else "turns: give stall_nm, free_rpm, max_nm"))
        stall, top, free = (m.get("stall_n"), m.get("max_n"), m.get("free_mm_s")) if direct else (m.get("stall_nm"), m.get("max_nm"), m.get("free_rpm"))
        if (stall is None) != (free is None):
            raise ToolProblem(f"motor '{n}' needs both its stall torque and its free speed, or neither: without them it is as strong as it has to be, and peak_nm says what that is")
        cmd = [k for k in COMMANDS if m.get(k) is not None]
        if len(cmd) > 1:
            raise ToolProblem(f"motor '{n}' has {' and '.join(cmd)}: give one")
        kind = cmd[0] if cmd else "control"
        if kind == "power" and stall is None:
            raise ToolProblem(f"motor '{n}' runs on power=: give its stall torque and free speed")
        eff = float(m.get("efficiency", 1))
        if not 0 < eff <= 1:
            raise ToolProblem(f"efficiency of motor '{n}' lies above 0 and up to 1, got {eff}")
        if stall is not None and (float(stall) <= 0 or float(free) <= 0):
            raise ToolProblem(f"stall torque and free speed of motor '{n}' have to be above zero")
        if (m.get("stall_a") is None) != (m.get("volts") is None) or (m.get("stall_a") is not None and stall is None):
            raise ToolProblem(f"motor '{n}': for amps give volts, stall_a, and its stall torque and free speed together")
        return dict(name=n, joint=j, N=N, direct=direct, stall=float(stall) if stall is not None else None, top=float(top) if top is not None else None,
                    free=(float(free) / 1000 if direct else float(free) * 2 * math.pi / 60) if free is not None else None, eff=eff, rotor=float(m.get("rotor_gcm2", 0)) * 1e-7,
                    volts=m.get("volts"), stall_a=m.get("stall_a"), kind=kind, f=_profile(kind, m[kind], f"{kind} of motor '{n}'") if cmd else None,
                    hz=float(m.get("servo_hz", 5)), gains=[m.get(k) for k in ("kp", "kd", "ki")], per=1.0 if j["kind"] == "hinge" else 1000.0)

    # -------------------------------------------------------- what may touch what
    def _root(self, n: str) -> str:
        """The body that `n` is welded to, "world" for anything that stands still."""
        while n != "world" and not self.bodies[n]["moving"]:
            n = self.bodies[n]["to"]
        return n

    def _pairs(self, no_touch) -> list[dict]:
        skip = set()
        for p in no_touch:
            if not isinstance(p, (list, tuple)) or len(p) != 2:
                raise ToolProblem("no_touch is a list of pairs: [(\"arm\", \"base\")]")
            skip.add(frozenset(p))
        for n, b in self.bodies.items():
            if b["joints"]:
                skip.add(frozenset((self._root(n), b["to"]))); skip.add(frozenset((n, b["to"])))
                skip |= {frozenset((n, k)) for k in self.bodies if self._root(k) == self._root(b["to"]) != "world"}
        skip |= {frozenset((p["a"], p["b"])) for p in self.pins} | {frozenset((g["a"]["body"], g["b"]["body"])) for g in self.gears}
        out, names = [], list(self.bodies)
        for i, a in enumerate(names):
            A = self.bodies[a]
            for b in names[i + 1:]:
                if self._root(a) == self._root(b) or frozenset((a, b)) in skip:
                    continue
                B = self.bodies[b]
                out += [self._pair(a, b, x["name"], y["name"], min(A["friction"], B["friction"]), max(A["bounce"], B["bounce"]), max(A["rolling"], B["rolling"]))
                        for x in A["shapes"] if x["touch"] for y in B["shapes"] if y["touch"]]
            if self.floor is not None and self._root(a) != "world" and frozenset((a, "floor")) not in skip:
                out += [self._pair(a, "floor", x["name"], "floor", min(A["friction"], self.floor_friction), A["bounce"], A["rolling"]) for x in A["shapes"] if x["touch"]]
        return out

    def _pair(self, a, b, ga, gb, mu, e, roll) -> dict:
        return dict(a=a, b=b, ga=ga, gb=gb, mu=mu, e=e, roll=roll)

    # -------------------------------------------------------- the text
    def xml(self, dt: float) -> str:
        o = [f'<mujoco model="motion"><option timestep="{dt:.9g}" gravity="{_nums(self.gravity)}" integrator="implicitfast" cone="elliptic" impratio="10" noslip_iterations="5" iterations="200" tolerance="1e-12">'
             '<flag energy="enable"/></option><compiler autolimits="true" boundmass="1e-9" boundinertia="1e-13" balanceinertia="false"/><size memory="64M"/>',
             '<visual><headlight ambient=".4 .4 .4"/></visual><asset>' + "".join(self.meshes) + "</asset><worldbody>"]
        if self.floor is not None:
            o.append(f'<geom name="floor" type="plane" pos="0 0 {self.floor / 1000:.9g}" size="5 5 .1" contype="0" conaffinity="0" rgba=".85 .85 .82 1"/>')
        o += [f'<site name="{s}" pos="{_nums(p / 1000)}" size=".001"/>' for s, p in self.sites.get("world", ())]
        self.origin, kids = {"world": np.zeros(3)}, {}
        for n, b in self.bodies.items():
            kids.setdefault(b["to"], []).append(n)

        def add(n):
            b = self.bodies[n]
            js = [self.joints[j] for j in b["joints"]]
            at = next((j["at"] for j in js if j["at"] is not None), b["shapes"][0]["at"] if b["shapes"] else b["com"] if b["com"] is not None else np.zeros(3)) / 1000
            self.origin[n] = at
            o.append(f"<body name={q(n)} pos=\"{_nums(at - self.origin[b['to']])}\">")
            if b["free"]:
                o.append(f"<freejoint name={q(n)}/>")
            for j in js:
                arm = sum(m["rotor"] * m["N"] ** 2 for m in self.motors.values() if m["joint"] is j)
                pos = _nums(j["at"] / 1000 - at) if j["at"] is not None else "0 0 0"
                lim = f' range="{_nums(np.degrees(j["limits"]) if j["kind"] == "hinge" else j["limits"])}" solreflimit="{max(0.004, 2 * dt):.9g} 1"' if j["limits"] else ""
                axis = f' axis="{_nums(j["axis"])}"' if j["axis"] is not None else ""
                ref = f' springref="{math.degrees(j["rest"]) if j["kind"] == "hinge" else j["rest"]:.9g}"' if j["kind"] != "ball" else ""
                o.append(f'<joint name={q(j["name"])} type="{j["kind"]}" pos="{pos}"{axis} damping="{j["damping"]:.9g}" frictionloss="{j["friction"]:.9g}" stiffness="{j["spring"]:.9g}"{ref} armature="{arm:.9g}"{lim} solreffriction="{max(0.002, 2 * dt):.9g} 1"/>')
            if b["com"] is not None:
                ine = b["inertia"]
                if ine is None and not b["shapes"]:
                    ine = np.full(3, max(0.4 * b["mass"] * 1e-6, 1e-12))       # a point mass, 1 mm across
                if ine is not None:
                    o.append(f'<inertial pos="{_nums(b["com"] / 1000 - at)}" mass="{b["mass"]:.12g}" diaginertia="{_nums(ine)}"/>')
            for s in b["shapes"]:
                o.append(f'<geom name={q(s["name"])} {s["geom"]} pos="{_nums(s["at"] / 1000 - at)}" quat="{_nums(s["quat"])}" mass="{s["mass"] or 0:.12g}" contype="0" conaffinity="0" rgba=".35 .55 .75 1"/>')
            if b["joints"]:
                o.append(f'<site name={q("j:" + n)} pos="0 0 0" size=".001"/>')
            o.extend(f'<site name="{s}" pos="{_nums(p / 1000 - at)}" size=".001"/>' for s, p in self.sites.get(n, ()))
            for k in kids.get(n, ()):
                add(k)
            o.append("</body>")
        for n in kids.get("world", ()):
            add(n)
        o.append("</worldbody>")
        sol = f'solref="{max(0.002, 2 * dt):.9g} 1" solimp="0.99 0.999 0.0001"'
        eq = []
        for p in self.pins:
            a, b = (p["a"], p["b"]) if p["a"] != "world" else (p["b"], "world")
            at = _nums(p["at"] / 1000 - self.origin[a])
            eq.append(f'<weld body1={q(a)} body2={q(b)} {sol}/>' if p["weld"] else f'<connect body1={q(a)} body2={q(b)} anchor="{at}" {sol}/>')
        o.append('<contact>')
        for p in self.pairs:
            if (p["ga"], p["gb"]) in self.dropped:
                continue
            if p["e"] > 0:
                T = 25 * self.dt
                w = math.pi / T
                ref, imp = f"{-w * w:.9g} {-2 * _damping_of_bounce(p['e']) * w:.9g}", "0.99 0.99 0.001"
            else:
                ref, imp = f"{max(0.004, 2 * self.dt):.9g} 1", "0.95 0.99 0.0005"
            mu = max(p["mu"], 1e-5)
            o.append(f'<pair geom1={q(p["ga"])} geom2={q(p["gb"])} condim="{6 if p["roll"] else 3}" friction="{mu:.9g} {mu:.9g} {max(p["roll"], 1e-6):.9g} {max(p["roll"], 1e-6):.9g} {max(p["roll"], 1e-6):.9g}" solref="{ref}" solreffriction="{max(0.03, 2 * self.dt):.9g} 1" solimp="{imp}"/>')
        o.append('</contact><tendon>')
        for s in self.springs:
            free = f"0 {s['L']:.9g}" if s["rope"] else f"{s['L']:.9g}"
            o.append(f'<spatial name={q("spring:" + s["name"])} stiffness="{s["k"]:.9g}" damping="{s["c"]:.9g}" springlength="{free}"><site site="{s["a"]}"/><site site="{s["b"]}"/></spatial>')
        for i, g in enumerate(self.gears):
            if g["k"] is None and not g["slack"]:
                eq.append(f'<joint joint1={q(g["a"]["name"])} joint2={q(g["b"]["name"])} polycoef="{g["a"]["start"] - g["ratio"] * g["b"]["start"]:.12g} {g["ratio"]:.12g} 0 0 0" {sol}/>')
                continue
            zero = g["a"]["start"] / g["ratio"] - g["b"]["start"]
            k = g["k"] if g["k"] is not None else 0
            lim = "" if g["k"] is not None else f' range="{zero - g["slack"]:.12g} {zero + g["slack"]:.12g}" solreflimit="{max(0.002, 2 * dt):.9g} 1"'
            o.append(f'<fixed name="gear:{i}" stiffness="{k:.9g}" damping="{g["c"]:.9g}" springlength="{zero - g["slack"]:.12g} {zero + g["slack"]:.12g}"{lim}><joint joint={q(g["a"]["name"])} coef="{1 / g["ratio"]:.12g}"/><joint joint={q(g["b"]["name"])} coef="-1"/></fixed>')
        o.append("</tendon><equality>" + "".join(eq) + "</equality><actuator>")
        for m in self.motors.values():                   # ctrl is the torque at the joint; the slope of the torque-speed line is set while it runs
            o.append(f'<general name={q(m["name"])} joint={q(m["joint"]["name"])} gainprm="1" biastype="affine" biasprm="0 0 0"/>')
        o.append("</actuator><sensor>")
        for n, b in self.bodies.items():
            if b["joints"]:
                o.append(f'<force name={q("f:" + n)} site={q("j:" + n)}/><torque name={q("t:" + n)} site={q("j:" + n)}/>')
        o.append("</sensor></mujoco>")
        return "\n".join(o)


# ------------------------------------------------------------------ what a control function sees
class _Seen:
    """s["arm"].deg, s.arm.rad_s, s.car.x, s.car.pitch: joints and bodies by name."""

    def __init__(self, model, m, d):
        import mujoco
        self._d, self._all = d, {}
        for n in model.bodies:
            self._all[n] = _One(d, m.body(n).id, None, None, 1)
        for n, j in model.joints.items():
            if j["kind"] != "ball":
                i = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, n)
                self._all[n] = _One(d, m.jnt_bodyid[i], m.jnt_qposadr[i], m.jnt_dofadr[i], j["kind"] == "slide")

    def __getitem__(self, n):
        try:
            return self._all[n]
        except KeyError:
            raise ToolProblem(f"the control function asks for '{n}'. There is {', '.join(self._all)}") from None

    def __getattr__(self, n):
        return self[n]


class _One:
    def __init__(self, d, body, qa, va, slide):
        self._d, self._b, self._q, self._v, self._slide = d, body, qa, va, slide

    def _need(self, ok, what):
        if self._q is None or not ok:
            raise ToolProblem(f"the control function asks for {what}, which this joint or body does not have. A hinge has deg, deg_s, rad, rad_s, a slide mm, mm_s, and every body x, y, z, vx, vy, vz (mm, mm/s), roll, pitch, yaw (deg), wx, wy, wz (deg/s)")

    @property
    def rad(self): self._need(not self._slide, "an angle"); return float(self._d.qpos[self._q])
    @property
    def rad_s(self): self._need(not self._slide, "a turning speed"); return float(self._d.qvel[self._v])
    @property
    def deg(self): return math.degrees(self.rad)
    @property
    def deg_s(self): return math.degrees(self.rad_s)
    @property
    def mm(self): self._need(self._slide, "a position in mm"); return float(self._d.qpos[self._q]) * 1000
    @property
    def mm_s(self): self._need(self._slide, "a speed in mm/s"); return float(self._d.qvel[self._v]) * 1000

    def _com(self, i): return float(self._d.xipos[self._b][i]) * 1000

    def _vel(self):
        d, b = self._d, self._b                          # cvel is about the centre of mass of the whole tree
        w, v = d.cvel[b][:3], d.cvel[b][3:]
        return w, v + np.cross(w, d.xipos[b] - d.subtree_com[d.model_root[b]])
    x = property(lambda s: s._com(0)); y = property(lambda s: s._com(1)); z = property(lambda s: s._com(2))
    vx = property(lambda s: float(s._vel()[1][0]) * 1000); vy = property(lambda s: float(s._vel()[1][1]) * 1000); vz = property(lambda s: float(s._vel()[1][2]) * 1000)
    wx = property(lambda s: math.degrees(s._d.cvel[s._b][0])); wy = property(lambda s: math.degrees(s._d.cvel[s._b][1])); wz = property(lambda s: math.degrees(s._d.cvel[s._b][2]))

    @property
    def roll(self): R = self._d.xmat[self._b]; return math.degrees(math.atan2(R[7], R[8]))
    @property
    def pitch(self): R = self._d.xmat[self._b]; return math.degrees(math.atan2(-R[6], math.hypot(R[7], R[8])))
    @property
    def yaw(self): R = self._d.xmat[self._b]; return math.degrees(math.atan2(R[3], R[0]))


class _Data:
    """MjData with the root of every body's tree next to it, for _One."""

    def __init__(self, m, d):
        self.__dict__.update(_d=d, model_root=m.body_rootid)

    def __getattr__(self, k):
        return getattr(self._d, k)


def _control(source):
    if source is None or callable(source):
        return source
    space = {"math": math, "np": np}
    try:
        exec(compile(str(source), "<control>", "exec"), space)
    except SyntaxError as e:
        raise ToolProblem(f"control does not read as Python: line {e.lineno}: {e.msg}") from None
    except Exception as e:
        raise ToolProblem(f"control stops while it is loaded: {type(e).__name__}: {e}") from None
    f = space.get("control")
    if not callable(f):
        raise ToolProblem('control is Python source that defines `def control(t, s):` and returns {"motor name": torque in Nm}')
    return f


# ------------------------------------------------------------------ running it
def _run(M: _Model, m, seconds: float, dt: float, pushes, source, control_hz: float) -> dict:
    import mujoco
    d = mujoco.MjData(m)
    J = mujoco.mjtObj.mjOBJ_JOINT
    jid = {n: mujoco.mj_name2id(m, J, n) for n in M.joints}
    qa = {n: int(m.jnt_qposadr[i]) for n, i in jid.items()}
    va = {n: int(m.jnt_dofadr[i]) for n, i in jid.items()}
    flat = [n for n, j in M.joints.items() if j["kind"] != "ball"]
    for n in flat:
        d.qpos[qa[n]], d.qvel[va[n]] = M.joints[n]["start"], M.joints[n]["speed"]
    for n, b in M.bodies.items():
        if b["free"]:
            a = int(m.jnt_dofadr[mujoco.mj_name2id(m, J, n)])
            R = m.body(n)                                # the frame of a free body sits at its first shape: its velocity there follows from the velocity of its centre of mass
            arm = m.body_ipos[R.id]
            d.qvel[a:a + 3], d.qvel[a + 3:a + 6] = b["velocity"] - np.cross(b["spin"], arm), b["spin"]
    mujoco.mj_forward(m, d)
    # how heavy each motor feels: its joint's answer to a unit torque, with everything that is geared to it
    motors = list(M.motors.values())
    state = [dict(sum=0.0) for _ in motors]
    acc0 = d.qacc.copy()
    for i, mo in enumerate(motors):
        d.ctrl[i] = 1.0
        mujoco.mj_forward(m, d)
        a = d.qacc[va[mo["joint"]["name"]]] - acc0[va[mo["joint"]["name"]]]
        d.ctrl[i] = 0.0
        Jn = 1 / a if a > 1e-12 else float(m.dof_M0[va[mo["joint"]["name"]]])
        w = 2 * math.pi * mo["hz"]
        auto = (2 * Jn * w, 0.0, Jn * w * w) if mo["kind"] == "speed" else (3 * Jn * w * w, 3 * Jn * w, Jn * w ** 3)       # three equal poles at servo_hz (two for a speed loop)
        given = [None if g is None else float(g) * mo["per"] for g in mo["gains"]]
        state[i]["gains"] = auto if all(g is None for g in given) else tuple(g or 0.0 for g in given)
    mujoco.mj_forward(m, d)
    rub = m.dof_frictionloss.copy()
    fn = _control(source)
    seen = _Seen(M, m, _Data(m, d)) if fn else None
    pushes = [dict(body=m.body(M._has(p["body"], "a push")).id, at=(_vec(p["at"], "at of a push") / 1000 - M.origin[p["body"]]) if p.get("at") is not None else np.array(m.body(p["body"]).ipos),
                   f=_vec(p.get("force") or (0, 0, 0), "force of a push"), t=_vec(p.get("torque") or (0, 0, 0), "torque of a push"), a=float(p.get("from_s", 0)), b=float(p.get("to_s", seconds))) for p in pushes]
    n = max(int(round(seconds / dt)), 1)
    every = max(int(round(1 / control_hz / dt)), 1)
    keep = np.unique(np.linspace(0, n, SAMPLES + 1).round().astype(int))
    fps = 30
    shots = {int(round(k / fps / dt)): k for k in range(int(seconds * fps) + 1)}
    slot = {int(k): i for i, k in enumerate(keep)}
    movers = [b for b in M.bodies if M._root(b) != "world"]
    bid = np.array([m.body(b).id for b in movers], int)
    up0 = np.array([d.xmat[b].reshape(3, 3).copy() for b in bid]) if len(bid) else np.zeros((0, 3, 3))
    K = len(keep)
    qv = np.zeros((K, len(flat))); vv = np.zeros((K, len(flat)))
    pos = np.zeros((K, len(movers), 3)); tilt = np.zeros((K, len(movers)))
    tq = np.zeros((K, len(motors))); sp = np.zeros((K, len(motors)))
    en = np.zeros((K, 3))                                # kinetic, potential, put in by the motors
    frames = []
    qf, vf = np.array([qa[k] for k in flat], int), np.array([va[k] for k in flat], int)
    qlo, qhi, vmx = np.full(len(flat), np.inf), np.full(len(flat), -np.inf), np.zeros(len(flat))
    lim = np.array([M.joints[k]["limits"] or (-np.inf, np.inf) for k in flat]).reshape(-1, 2)
    at_stop = np.full(len(flat), np.nan)
    stat = [dict(peak=0.0, sq=0.0, wmax=0.0, pmax=0.0, work=0.0, out=0.0, full=0, amps=0.0, asq=0.0, elec=0.0, follow=0.0, joint=0.0) for _ in motors]
    tilt_max, tilt_at, vmax = np.zeros(len(movers)), np.full(len(movers), np.nan), np.zeros(len(movers))
    js = [b for b, x in M.bodies.items() if x["joints"]]
    fj = np.zeros(len(js)); tj = np.zeros(len(js))
    sp_k = np.array([s["k"] for s in M.springs]); sp_c = np.array([s["c"] for s in M.springs]); sp_L = np.array([s["L"] for s in M.springs]); rope = np.array([s["rope"] for s in M.springs], bool)
    sp_hi, sp_lo, sp_peak = np.full(len(M.springs), -np.inf), np.full(len(M.springs), np.inf), np.zeros(len(M.springs))
    owner = {mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_GEOM, s["name"]): b for b, x in M.bodies.items() for s in x["shapes"]}
    owner[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_GEOM, "floor")] = "floor"
    name = {x: f"{p['a']}+{p['b']}" for p in M.pairs for x in ((p["a"], p["b"]), (p["b"], p["a"]))}
    window = max(int(round(0.005 / dt)), 1)              # contact forces are averaged over 5 ms: in a simulation of stiff bodies anything shorter is made up
    touch, W = {}, np.zeros(5)                           # work of motors, pushes, dampers, constraints (friction, contact, stops, pins), and the largest energy on the way
    gap = 0.0
    connect = m.neq and any(not p["weld"] for p in M.pins)
    last = {}
    for i in range(n + 1):
        t = i * dt
        mujoco.mj_step1(m, d)
        if d.warning[mujoco.mjtWarning.mjWARN_BADQVEL].number or d.warning[mujoco.mjtWarning.mjWARN_BADQPOS].number or d.warning[mujoco.mjtWarning.mjWARN_BADQACC].number:
            raise ToolProblem(f"the simulation flew apart at {t:.3f} s. Usual reasons: a spring or gain too stiff for a very light body, bodies that start inside each other, or a control function with the wrong sign. Try step_ms={dt * 250:.3g}")
        w = d.qvel[vf]
        # what the motors do
        if fn and i % every == 0:
            try:
                last = fn(t, seen) or {}
            except ToolProblem:
                raise
            except Exception as e:
                import traceback
                at = [f for f in traceback.extract_tb(e.__traceback__) if f.filename == "<control>"]
                raise ToolProblem(f"the control function stops at t = {t:.4f} s" + (f", line {at[-1].lineno}" if at else "") + f": {type(e).__name__}: {e}") from None
            if not isinstance(last, dict):
                raise ToolProblem(f'the control function has to return a dict {{"motor": torque}}, got {type(last).__name__}')
            odd = [k for k in last if k not in M.motors or M.motors[k]["kind"] != "control"]
            if odd:
                raise ToolProblem(f"the control function sets '{odd[0]}'. The motors without a command of their own are {', '.join(k for k, v in M.motors.items() if v['kind'] == 'control') or 'none'}")
        for k, mo in enumerate(motors):
            j, st, s = mo["joint"], state[k], stat[k]
            x, v = d.qpos[qa[j["name"]]], d.qvel[va[j["name"]]]
            N, wm = mo["N"], v * mo["N"]
            kind = mo["kind"]
            slope, full = False, False
            if kind == "power":
                u = min(max(mo["f"](t)[0], -1.0), 1.0)
                T, slope = mo["stall"] * u, True
            else:
                if kind == "control":
                    T = float(last.get(mo["name"], 0.0))
                    if not math.isfinite(T):
                        raise ToolProblem(f"the control function gave {T} for motor '{mo['name']}' at t = {t:.4f} s")
                elif kind == "torque":
                    T = mo["f"](t)[0]
                else:
                    want, rate = mo["f"](t)
                    kp, kd, ki = st["gains"]
                    if kind == "speed":
                        e = want * (2 * math.pi / 60 if j["kind"] == "hinge" else 1e-3) - v
                        tau = kp * e + ki * st["sum"]
                    else:
                        e = want / j["unit"] - x
                        tau = kp * e + kd * (rate / j["unit"] - v) + ki * st["sum"]
                    s["follow"] = max(s["follow"], abs(e))
                    st["e"], T = e, tau / N
                if mo["stall"] is not None:                                                    # four quadrants of a motor on its full voltage
                    hi, lo = mo["stall"] * (1 - wm / mo["free"]), mo["stall"] * (-1 - wm / mo["free"])
                    if T > hi:
                        T, slope, full = mo["stall"], True, True
                    elif T < lo:
                        T, slope, full = -mo["stall"], True, True
            c = mo["stall"] / mo["free"] if slope else 0.0
            now = T - c * wm
            if mo["top"] is not None and abs(now) > mo["top"]:
                T, c, full = math.copysign(mo["top"], now), 0.0, True
                now = T
            if kind in ("hold", "move", "follow", "speed"):
                if not full or st["e"] * now < 0:                                              # the integral stands still while the motor gives all it has
                    st["sum"] += st["e"] * dt
            d.ctrl[k] = T * N
            m.actuator_biasprm[k, 2] = -c * N * N
            if mo["eff"] < 1:                            # the loss in the gear is dry friction that grows with the torque in it; it takes effect with the next step
                loss = 1 / mo["eff"] - 1 if now * wm < 0 and abs(v) > 0.02 else 1 - mo["eff"]        # driven back by the load, faster than a creep
                m.dof_frictionloss[va[j["name"]]] = rub[va[j["name"]]] + abs(now * N) * loss
            s["full"] += full
        if pushes:
            d.qfrc_applied[:] = 0
            for p in pushes:
                if p["a"] <= t < p["b"]:
                    mujoco.mj_applyFT(m, d, p["f"], p["t"], d.xpos[p["body"]] + d.xmat[p["body"]].reshape(3, 3) @ p["at"], p["body"], d.qfrc_applied)
        E = d.energy.copy()
        if i == 0:
            E0 = E.sum()
        k = slot.get(i)
        x = d.qpos[qf]
        qlo, qhi, vmx = np.minimum(qlo, x), np.maximum(qhi, x), np.maximum(vmx, abs(w))
        stop = ((x <= lim[:, 0]) | (x >= lim[:, 1])) & np.isnan(at_stop)
        at_stop[stop] = t
        if len(bid):
            cosine = np.einsum("kj,kj->k", d.xmat[bid][:, 6:9], up0[:, 2]).clip(-1, 1)         # how far the direction that pointed up has turned
            ang = np.arccos(cosine)
            tilt_max = np.maximum(tilt_max, ang)
            fell = (ang > math.pi / 4) & np.isnan(tilt_at)
            tilt_at[fell] = t
        if k is not None:
            qv[k], vv[k], en[k] = x, w, (E[1], E[0], W[0])
            if len(bid):
                pos[k], tilt[k] = d.xipos[bid], ang
        if i in shots and len(bid):
            frames.append((shots[i] / fps, d.xpos[bid].copy(), d.xquat[bid].copy()))
        v0 = d.qvel.copy()
        if M.springs:
            L, dL = d.ten_length[:len(M.springs)], d.ten_velocity[:len(M.springs)]
            F = sp_k * np.where(rope & (L < sp_L), 0, L - sp_L) + sp_c * dL
            sp_hi, sp_lo, sp_peak = np.maximum(sp_hi, L), np.minimum(sp_lo, L), np.where(abs(F) > abs(sp_peak), F, sp_peak)
        mujoco.mj_step2(m, d)
        vm = (v0 + d.qvel) / 2 * dt
        put = d.qfrc_actuator @ vm
        W[0] += put
        W[1] += d.qfrc_applied @ vm if pushes else 0
        W[2] += d.qfrc_damper @ vm
        W[3] += d.qfrc_constraint @ vm
        W[4] = max(W[4], abs(E.sum() - E0), abs(E[1]))
        for a, mo in enumerate(motors):
            s, tau, v = stat[a], float(d.actuator_force[a]), float(v0[va[mo["joint"]["name"]]])
            T, wm = tau / mo["N"], v * mo["N"]
            P = T * wm
            s["peak"], s["sq"], s["wmax"], s["pmax"] = max(s["peak"], abs(T)), s["sq"] + T * T, max(s["wmax"], abs(wm)), max(s["pmax"], P)
            s["joint"] = max(s["joint"], abs(tau) * (mo["eff"] if P >= 0 else 1 / mo["eff"]))
            s["work"] += max(P, 0) * dt
            s["out"] += P * dt
            if mo["stall_a"] is not None:
                amps = T / mo["stall"] * mo["stall_a"]
                s["amps"], s["asq"] = max(s["amps"], abs(amps)), s["asq"] + amps * amps
                s["elec"] += (amps * amps * mo["volts"] / mo["stall_a"] + P) * dt
            if k is not None:
                tq[k, a], sp[k, a] = T, wm
        if len(js):
            F = d.sensordata.reshape(-1, 2, 3)
            mag = np.sqrt((F ** 2).sum(-1))
            fj, tj = np.maximum(fj, mag[:, 0]), np.maximum(tj, mag[:, 1])
        if connect:
            e = d.efc_pos[:d.ne]
            gap = max(gap, float(np.abs(e[d.efc_type[:d.ne] == mujoco.mjtConstraint.mjCNSTR_EQUALITY]).max(initial=0)))
        nc = d.ncon
        if nc:
            adr, gg = d.contact.efc_address, d.contact.geom
            force, speed, sums = d.efc_force, d.efc_vel, {}
            for a in range(nc):
                r = adr[a]
                if r < 0:
                    continue
                f = float(force[r])
                key = name[owner[int(gg[a, 0])], owner[int(gg[a, 1])]]
                o = sums.setdefault(key, [0.0, 0.0, 0.0, 0.0])
                o[0] += f; o[1] += float(force[r + 1]); o[2] += float(force[r + 2]); o[3] = min(o[3], float(speed[r]))
            for key, (f, g1, g2, closing) in sums.items():
                if f <= 0:
                    continue
                c = touch.setdefault(key, dict(first=t, last=-1.0, on=0.0, peak=0.0, imp=0.0, hit=0.0, hits=0, slip=0.0, i=i, f=0.0, g=0.0))
                if t - c["last"] > 0.01:                 # shorter gaps are one touch
                    c["hits"] += 1
                    c["hit"] = max(c["hit"], -closing)
                if i // window != c["i"]:
                    c["i"], c["f"], c["g"] = i // window, 0.0, 0.0
                c["f"] += f / window
                c["g"] += math.hypot(g1, g2) / window
                c["last"], c["on"], c["imp"], c["peak"], c["slip"] = t, c["on"] + dt, c["imp"] + f * dt, max(c["peak"], c["f"]), max(c["slip"], c["g"])
    moved = E.sum() - E0
    W0 = W[:4].copy()
    W0 -= [put, d.qfrc_applied @ vm if pushes else 0, d.qfrc_damper @ vm, d.qfrc_constraint @ vm]     # the last step's work comes after the last energy
    scale = max(W[4], abs(W0).max(), 1e-12)
    return dict(t=keep * dt, joints=flat, q=qv, v=vv, qlo=qlo, qhi=qhi, vmx=vmx, at_stop=at_stop, movers=movers, pos=pos, tilt=tilt, tilt_max=tilt_max, tilt_at=tilt_at, motors=motors, torque=tq, speed=sp, stat=stat,
                state=state, n=n + 1, energy=en, work=W0, moved=moved, error=abs(moved - W0.sum()) / scale, frames=frames, js=js, fj=fj, tj=tj, touch=touch, springs=(sp_lo, sp_hi, sp_peak), gap=gap, dt=dt, E0=E0)


def _change(a: dict, b: dict) -> tuple[float, str]:
    """How much the answer moved when the time step was halved, as a share, and where."""
    worst = (0.0, "")
    for i, n in enumerate(a["joints"]):
        span = max(np.ptp(b["q"][:, i]), 1e-4)
        worst = max(worst, (float(np.sqrt(np.mean((a["q"][:, i] - b["q"][:, i]) ** 2)) / span), f"the position of {n}"))
    for i, mo in enumerate(b["motors"]):
        x, y = (math.sqrt(r["stat"][i]["sq"] / r["n"]) for r in (a, b))
        if b["stat"][i]["peak"] > 1e-9:
            worst = max(worst, (abs(x - y) / b["stat"][i]["peak"], f"the rms torque of {mo['name']}"), (abs(a["stat"][i]["peak"] - b["stat"][i]["peak"]) / b["stat"][i]["peak"], f"the peak torque of {mo['name']}"))
    for i, n in enumerate(b["movers"]):
        span = float(np.linalg.norm(np.ptp(b["pos"][:, i], axis=0)))
        if span > 1e-3:
            worst = max(worst, (float(np.sqrt(np.mean(((a["pos"][:, i] - b["pos"][:, i]) ** 2).sum(-1))) / span), f"the path of {n}"))
    return worst


def _list(a, digits: int = 6) -> list:
    return [float(f"{float(x):.{digits}g}") for x in a]


def _poses(M_parts: dict, origin: dict, frames, names, views=None) -> dict:
    """What a viewer needs: a point drawn at P is at q P + p. Quaternions are x y z w, as in glTF and three.js."""
    out = {}
    for i, n in enumerate(names):
        o = np.asarray(origin[n]) * 1000
        p, qs = [], []
        for _, x, w in frames:
            a, b, c, d = w[i]
            R = np.array([[1 - 2 * (c * c + d * d), 2 * (b * c - a * d), 2 * (b * d + a * c)], [2 * (b * c + a * d), 1 - 2 * (b * b + d * d), 2 * (c * d - a * b)], [2 * (b * d - a * c), 2 * (c * d + a * b), 1 - 2 * (b * b + c * c)]])
            p.append([round(float(k), 3) for k in x[i] * 1000 - R @ o])
            qs.append([round(float(k), 6) for k in (b, c, d, a)])
        out[n] = dict(nodes=[f"part:{k}" for k in M_parts[n]], p=p, q=qs, **({"shapes": views[n]} if views and views.get(n) else {}))
    return dict(about="Recorded motion. A point that is drawn at P in the assembly (mm, z up) is at q P + p. q is a quaternion x y z w. One entry for every frame.", fps=30, unit="mm", up="z",
                frames=len(frames), seconds=frames[-1][0] if frames else 0, bodies=out)


def _simulate(work: Path, bodies, seconds, motors, control, control_hz, gears, springs, pins, pushes, floor, floor_friction, gravity, no_touch, step_ms) -> dict:
    import mujoco
    if not 0 < float(seconds) <= 300:
        raise ToolProblem(f"seconds has to lie above 0 and up to 300, got {seconds}")
    for p in pushes or ():
        _known("a push", p, ("body", "at", "force", "torque", "from_s", "to_s"))
        if p.get("body") is None:
            raise ToolProblem("a push needs body= and force=(x, y, z) in N, and at=(x, y, z) if it does not go through the centre of mass")
    if not 1 <= float(control_hz) <= 20000:
        raise ToolProblem(f"control_hz has to lie from 1 to 20000, got {control_hz}")
    bouncy = any(isinstance(b, dict) and b.get("bounce") for b in bodies.values()) if isinstance(bodies, dict) else False
    dt = float(step_ms) / 1000 if step_ms else (0.0002 if bouncy else 0.0005)
    if not 1e-6 <= dt <= 0.005:
        raise ToolProblem(f"step_ms has to lie from 0.001 to 5, got {step_ms}")
    if seconds / dt > 1_500_000:
        raise ToolProblem(f"{seconds} s in steps of {dt * 1000:g} ms is too long: shorten seconds or make step_ms larger")
    M = _Model(bodies, motors, gears, springs, pins, floor, floor_friction, gravity, no_touch, dt)
    if control is not None and not any(x["kind"] == "control" for x in M.motors.values()):
        raise ToolProblem("there is a control function and no motor for it: leave the command (hold, move, follow, speed, torque, power) of that motor out")
    idle = [n for n, x in M.motors.items() if x["kind"] == "control"]
    if control is None and idle:
        raise ToolProblem(f"motor '{idle[0]}' has nothing to do: give it one of {', '.join(COMMANDS)}, or give control=")

    def compile_(h):
        try:
            return mujoco.MjModel.from_xml_string(M.xml(h))
        except ValueError as e:
            raise ToolProblem(f"MuJoCo does not take this mechanism: {str(e).strip()[:400]}") from None
    m = compile_(dt)
    # things that start inside each other would be thrown apart: leave such pairs out and say so
    d = mujoco.MjData(m)
    for n, j in M.joints.items():
        if j["kind"] != "ball":
            d.qpos[m.jnt_qposadr[mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_JOINT, n)]] = j["start"]
    mujoco.mj_forward(m, d)
    owner = {(p["ga"], p["gb"]): (p["a"], p["b"]) for p in M.pairs}
    deep: dict = {}
    for i in range(d.ncon):
        a, b = (mujoco.mj_id2name(m, mujoco.mjtObj.mjOBJ_GEOM, int(g)) for g in d.contact[i].geom)
        k = (a, b) if (a, b) in owner else (b, a)
        deep[k] = max(deep.get(k, 0), -float(d.contact[i].dist) * 1000)
    ignored = {}
    for k, mm in deep.items():
        a, b = owner[k]
        if b == "floor" and mm > 1:
            raise ToolProblem(f"'{a}' starts {mm:.1f} mm below the floor at z = {floor:g} mm. Lift it, lower floor=, or leave floor out")
        if b != "floor" and mm > 0.3:
            M.dropped |= {x for x, y in owner.items() if y == (a, b)}
            ignored[(a, b)] = max(ignored.get((a, b), 0), mm)
    if ignored:
        m = compile_(dt)
        for (a, b), mm in ignored.items():
            M.warn.append(f"'{a}' and '{b}' share {mm:.1f} mm of space at the start, so they pass through each other here. If they are meant to touch, move them apart or give one of them hit=[simple shapes]; if not, name the pair in no_touch")
    coarse = _run(M, m, seconds, dt, pushes or [], control, control_hz)
    fine_model = compile_(dt / 2)
    (work / "model.xml").write_text(M.xml(dt / 2))
    r = _run(M, fine_model, seconds, dt / 2, pushes or [], control, control_hz)
    change, where = _change(coarse, r)
    warn = M.warn
    if change > 0.05:
        warn.append(f"half the time step moves {where} by {change * 100:.0f} %: use a smaller step_ms than {dt * 1000:g}, or take the numbers as rough (a hit, a tumble or a stiff servo can do this)")
    if r["error"] > 0.03:
        warn.append(f"{r['error'] * 100:.1f} % of the energy is not accounted for: use a smaller step_ms than {dt * 1000:g}")
    loose = [n for n, b in M.bodies.items() if b["free"] and floor is None and M.gravity.any() and not any(n in k.split("+") for k in r["touch"]) and not M.springs]
    if loose:
        warn.append(f"nothing holds '{loose[0]}' and there is no floor, so it falls for ever: give floor=0")
    t = r["t"]
    joints, mot, bod = {}, {}, {}
    for i, n in enumerate(r["joints"]):
        j, u = M.joints[n], M.joints[n]["unit"]
        a = ("deg", "deg_s") if j["kind"] == "hinge" else ("mm", "mm_s")
        k = r["js"].index(j["body"])
        joints[n] = {a[0]: _list(r["q"][:, i] * u), a[1]: _list(r["v"][:, i] * u), "min": float(r["qlo"][i] * u), "max": float(r["qhi"][i] * u), "end": float(r["q"][-1, i] * u), "peak_speed": float(r["vmx"][i] * u),
                     "force_n": float(r["fj"][k]), "moment_nm": float(r["tj"][k]), "hit_limit_s": None if math.isnan(r["at_stop"][i]) else float(r["at_stop"][i])}
    for i, mo in enumerate(r["motors"]):
        s, direct = r["stat"][i], mo["direct"]
        T, w, u = ("n", "mm_s", 1000.0) if direct else ("nm", "rpm", 60 / 2 / math.pi)
        name = "force_n" if direct else "torque_nm"
        o = {name: _list(r["torque"][:, i]), w: _list(r["speed"][:, i] * u), f"peak_{T}": s["peak"], f"rms_{T}": math.sqrt(s["sq"] / r["n"]), f"peak_{w}": s["wmax"] * u, "peak_w": s["pmax"], "energy_j": s["work"],
             "at_limit_pct": 100 * s["full"] / r["n"]}
        if not direct and mo["joint"]["kind"] == "hinge":
            o["joint_peak_nm"] = s["joint"]
        elif not direct:
            o["joint_peak_n"] = s["joint"]
        if mo["stall_a"] is not None:
            o.update(peak_a=s["amps"], rms_a=math.sqrt(s["asq"] / r["n"]), battery_j=s["elec"])
        if mo["kind"] in ("hold", "move", "follow"):
            u2 = mo["joint"]["unit"]
            want = mo["f"](seconds)[0]
            o.update({"worst_error": float(s["follow"] * u2), "end_error": float(want - r["q"][-1, r["joints"].index(mo["joint"]["name"])] * u2), "gains": _list(np.array(r["state"][i]["gains"]) / mo["per"])})
        if mo["kind"] == "speed":
            o["gains"] = _list(np.array(r["state"][i]["gains"]) / mo["per"])
        if o["at_limit_pct"] > 1 and mo["kind"] != "control":
            warn.append(f"motor '{mo['name']}' gives all it has for {o['at_limit_pct']:.0f} % of the time and does not keep up with what it was told")
        mot[mo["name"]] = o
    fell = {}
    for i, n in enumerate(r["movers"]):
        p = r["pos"][:, i] * 1000
        bod[n] = dict(x_mm=_list(p[:, 0]), y_mm=_list(p[:, 1]), z_mm=_list(p[:, 2]), tilt_deg=_list(np.degrees(r["tilt"][:, i])), max_tilt_deg=float(np.degrees(r["tilt_max"][i])), end_mm=_list(p[-1]),
                      moved_mm=float(np.linalg.norm(p[-1] - p[0])), mass_g=float(m.body(n).mass[0] * 1000))
        root = n
        while M.bodies[root]["to"] != "world":
            root = M.bodies[root]["to"]
        if M.bodies[root]["free"] and root == n and not math.isnan(r["tilt_at"][i]):
            fell[n] = float(r["tilt_at"][i])
    contacts = {k: dict(first_s=c["first"], last_s=c["last"], touching_s=c["on"], hits=c["hits"], hit_mm_s=c["hit"] * 1000, peak_n=c["peak"], mean_n=c["imp"] / c["on"], friction_n=c["slip"]) for k, c in r["touch"].items()}
    lo, hi, pk = r["springs"]
    spr = {s["name"]: dict(min_mm=float(lo[i] * 1000), max_mm=float(hi[i] * 1000), peak_n=float(pk[i])) for i, s in enumerate(M.springs)}
    W = r["work"]
    ke, pe, put = r["energy"].T
    energy = dict(kinetic_j=_list(ke), potential_j=_list(pe - pe[0]), motors_j=float(W[0]), pushes_j=float(W[1]), dampers_j=float(-W[2]), friction_j=float(-W[3]), stored_j=float(r["moved"]), error_pct=100 * r["error"])
    if M.pins and r["gap"] > 2e-4:
        warn.append(f"the pinned points drift up to {r['gap'] * 1000:.2f} mm apart: are they drawn at the same place, and can the mechanism move at all?")
    views = {n: [dict(shape=s["view"], at=_list(s["at"]), q=_list(np.roll(s["quat"], -1))) for s in b["shapes"] if s["view"]] for n, b in M.bodies.items()}
    (work / "motion.json").write_text(json.dumps(_poses({n: b["parts"] for n, b in M.bodies.items()}, M.origin, r["frames"], r["movers"], views)))
    top = max(((o.get("peak_nm", 0), n) for n, o in mot.items()), default=(0, ""))
    return dict(peak_nm=top[0], hardest_motor=top[1], fell=fell, contacts=contacts, energy_error_pct=100 * r["error"], step_change_pct=100 * change, t=_list(t), motors=mot, joints=joints, bodies=bod, springs=spr, energy=energy,
                mass_g=float(sum(m.body_mass[1:]) * 1000), step_ms=dt * 500, files={"motion": work / "motion.json", "model": work / "model.xml"}, warnings=warn)


# ------------------------------------------------------------------ flat linkages
def linkage(points: dict, bars: dict, fixed: list, crank: str, rpm: float = 60, sliders: dict | None = None, loads: dict | None = None, masses: dict | None = None, turn: tuple = (0, 360), gravity: tuple = (0, -9.81),
            steps: int = 180) -> dict:
    """A flat mechanism driven at a steady speed. Kinematics by Newton's method on the closure of every pin, then forces from Newton-Euler for every bar. See the docstring of the tool for the arguments."""
    L0 = max((math.dist(a, b) for a in points.values() for b in points.values()), default=0)
    if L0 <= 0:
        raise ToolProblem('points is a dict of the pins as drawn, in mm: {"O": (0, 0), "A": (30, 0), "B": (130, 0)}')
    P = {k: _vec(v, f"point '{k}'", 2) for k, v in points.items()}
    sliders, loads, masses = sliders or {}, loads or {}, masses or {}
    B = {}
    for n, b in bars.items():
        b = b if isinstance(b, dict) else dict(points=b)
        _known(f"bar '{n}'", b, ("points", "mass_g", "com", "inertia_gcm2"))
        pts = list(b.get("points") or ())
        for k in pts:
            if k not in P:
                raise ToolProblem(f"bar '{n}' joins '{k}', which is not one of the points {', '.join(P)}")
        if len(pts) < 2:
            raise ToolProblem(f"bar '{n}' needs at least two points")
        com = _vec(b["com"], f"com of bar '{n}'", 2) if b.get("com") is not None else np.mean([P[k] for k in pts], axis=0)
        mass = float(b.get("mass_g", 0)) / 1000
        span = max(math.dist(P[x], P[y]) for x in pts for y in pts)
        B[n] = dict(i=len(B), pts=pts, com=com, m=mass, I=float(b["inertia_gcm2"]) * 0.1 if b.get("inertia_gcm2") is not None else mass * span ** 2 / 12)            # kg mm2
    if crank not in B:
        raise ToolProblem(f"crank names the bar that is driven. There is {', '.join(B)}, got '{crank}'")
    for k in [*fixed, *sliders, *loads, *masses]:
        if k not in P:
            raise ToolProblem(f"'{k}' is not one of the points {', '.join(P)}")
        if not any(k in b["pts"] for b in B.values()):
            raise ToolProblem(f"no bar holds the point '{k}'")
    if not any(k in fixed for k in B[crank]["pts"]):
        raise ToolProblem(f"the crank '{crank}' has to turn about a point in fixed: it has {', '.join(B[crank]['pts'])}, and fixed is {', '.join(fixed) or 'empty'}")
    if not rpm:
        raise ToolProblem("rpm cannot be zero: a minus sign turns the crank clockwise")
    holders = {k: [n for n, b in B.items() if k in b["pts"]] for k in P}
    eqs = []                                             # (kind, point, bar 1, bar 2 or None, normal)
    for k, hs in holders.items():
        if not hs:
            continue
        if k in fixed:
            eqs.append(("pin", k, hs[0], None, None))
        elif k in sliders:
            u = _vec(sliders[k], f"direction of the slider '{k}'", 2)
            if not np.linalg.norm(u):
                raise ToolProblem(f"the slider '{k}' needs a direction, such as (1, 0)")
            u = u / np.linalg.norm(u)
            eqs.append(("slide", k, hs[0], None, np.array([-u[1], u[0]])))
        eqs += [("pin", k, hs[0], h, None) for h in hs[1:]]
    rows = sum(1 if e[0] == "slide" else 2 for e in eqs) + 1
    nq = 3 * len(B)
    if rows < nq:
        raise ToolProblem(f"the linkage can still move in {nq - rows} more way{'s' if nq - rows > 1 else ''} when the crank stands still: a bar is missing, or a point that should be in fixed or sliders")
    c0 = np.array([b["com"] for b in B.values()]).ravel() if B else np.zeros(0)
    s0 = {(n, k): P[k] - b["com"] for n, b in B.items() for k in b["pts"]}
    ci = B[crank]["i"]

    # a bar's pose is (x, y of its centre of mass, angle since the drawing). Everything below works on a stack of poses at once, one row for each angle of the crank
    lay, r0 = [], 0
    for kind, k, n1, n2, nv in eqs:
        lay.append((slice(r0, r0 + (1 if kind == "slide" else 2)), kind, k, 3 * B[n1]["i"], s0[n1, k], 3 * B[n2]["i"] if n2 else None, s0[n2, k] if n2 else None, nv))
        r0 = lay[-1][0].stop
    ident = np.eye(2)

    def arm(x, i, s):
        """From the centre of the bar to the point, and how the point moves when the bar moves."""
        c, z = np.cos(x[:, i + 2]), np.sin(x[:, i + 2])
        r = np.stack([c * s[0] - z * s[1], z * s[0] + c * s[1]], 1)
        T = np.empty((len(x), 2, 3))
        T[:, :, :2], T[:, 0, 2], T[:, 1, 2] = ident, -r[:, 1], r[:, 0]
        return r, T

    def phi(x, drive, dx=None):
        F, Jm, g = np.zeros((len(x), rows)), np.zeros((len(x), rows, nq)), np.zeros((len(x), rows))
        for rr, kind, k, i, sa, j, sb, nv in lay:
            r, T = arm(x, i, sa)
            gap, acc = x[:, i:i + 2] + r - (P[k] if j is None else 0), r * dx[:, i + 2:i + 3] ** 2 if dx is not None else 0
            if kind == "slide":
                F[:, rr.start], Jm[:, rr.start, i:i + 3] = gap @ nv, nv @ T
                if dx is not None:
                    g[:, rr.start] = acc @ nv
                continue
            Jm[:, rr, i:i + 3] = T
            if j is not None:
                r2, T2 = arm(x, j, sb)
                gap -= x[:, j:j + 2] + r2
                Jm[:, rr, j:j + 3] = -T2
                if dx is not None:
                    acc = acc - r2 * dx[:, j + 2:j + 3] ** 2
            F[:, rr] = gap
            if dx is not None:
                g[:, rr] = acc
        F[:, -1], Jm[:, -1, 3 * ci + 2] = x[:, 3 * ci + 2] - drive, 1
        return F, Jm, g
    scale = np.tile([1, 1, L0], len(B))                  # so that angles and lengths weigh the same
    over = rows > nq

    def solve(Jm, b, turned=False):
        """The unknowns behind b, bar by bar. With more pins than needed: the closest, or the smallest, answer."""
        A = Jm * scale
        try:
            if turned:
                A = A.transpose(0, 2, 1)
                return (np.linalg.pinv(A) @ (b * scale)[:, :, None] if over else np.linalg.solve(A, (b * scale)[:, :, None]))[:, :, 0]
            return (np.linalg.pinv(A) @ b[:, :, None] if over else np.linalg.solve(A, b[:, :, None]))[:, :, 0] * scale
        except np.linalg.LinAlgError:
            return np.full((len(Jm), rows if turned else nq), np.nan)

    def close(x, drive, tol=1e-9, tries=25):
        for _ in range(tries):
            F, Jm, _ = phi(x, drive)
            if np.abs(F).max() < tol * L0:
                return x
            step = solve(Jm, F)
            if not np.isfinite(step).all():
                return None
            x = x - step * np.minimum(1.0, 0.5 / np.maximum(np.abs(step[:, 2::3]).max(1, keepdims=True), 1e-12))
        return x if np.abs(phi(x, drive)[0]).max() < 1e-6 * L0 else None
    lo, hi = float(turn[0]), float(turn[1])
    if not lo < hi:
        raise ToolProblem(f"turn is (from, to) in degrees of the crank, measured from where it is drawn, got {turn}")
    sign = 1 if rpm > 0 else -1
    w = abs(float(rpm)) * 2 * math.pi / 60
    x = np.zeros((1, nq))
    x.reshape(-1, 3)[:, :2] = c0.reshape(-1, 2)
    x = close(x, 0.0)
    if x is None:
        raise ToolProblem("the linkage does not close where it is drawn: check that the points lie where the bars can hold them")
    drive = np.zeros(rows); drive[-1] = sign             # radians of the crank for one radian of turn

    def walk(x, a, b, step=5.0):
        """From angle a to b in small steps, so that the linkage stays on the same side of its dead points."""
        out, n = [], max(int(math.ceil(abs(b - a) / step)), 1)
        for s0_, s1 in zip(np.linspace(a, b, n + 1)[:-1], np.linspace(a, b, n + 1)[1:]):
            slope = solve(phi(x, 0)[1], drive[None])
            guess = x + slope * math.radians(s1 - s0_)
            nx = close(guess, math.radians(s1) * sign, 1e-6) if np.isfinite(guess).all() else None
            if nx is None or np.abs(nx - guess).max(initial=0, where=np.tile([False, False, True], len(B))[None]) > 0.5:
                if step > 0.3:
                    out += walk(x, s0_, s1, step / 5)
                    x = out[-1][1]
                    continue
                raise ToolProblem(f"the linkage locks when the crank has turned {s1:.0f} degrees from where it is drawn: the bars cannot reach further. For a crank that goes all the way round, the shortest bar plus the longest has to be "
                                  "at most the sum of the other two; for less than a full turn give turn=(from, to)")
            out.append((s1, nx))
            x = nx
        return out
    if lo:
        x = walk(x, 0, lo)[-1][1]
    path = [(lo, x)] + walk(x, lo, hi)
    degs = np.linspace(lo, hi, int(steps) + 1)
    pa, px = np.array([p[0] for p in path]), np.concatenate([p[1] for p in path])
    from scipy.interpolate import CubicHermiteSpline
    X = CubicHermiteSpline(pa, px, solve(phi(px, 0)[1], np.tile(drive, (len(px), 1))) * math.pi / 180)(degs)
    X = close(X, np.radians(degs) * sign)
    if X is None:
        raise ToolProblem("the linkage passes too close to a dead point: two bars lie in line and it can go either way. Change a length a little, or give turn=(from, to)")
    _, Jm, _ = phi(X, 0)
    det = np.linalg.det(Jm * scale / L0) if not over else np.sqrt(np.maximum(np.linalg.det(np.swapaxes(Jm, 1, 2) @ Jm / np.outer(1 / scale, 1 / scale) / L0 ** 2), 0))
    room = np.abs(det) / np.abs(det).max()               # the leverage of the bars: 0 at a dead point. In a four-bar linkage this goes with the sine of the transmission angle
    if room.min() < 2e-3 or (not over and np.ptp(np.sign(det)) > 0):
        raise ToolProblem(f"the linkage goes through a dead point when the crank has turned about {degs[int(room.argmin())]:.0f} degrees: two bars lie in line and it can go either way. Change a length a little, or give turn=(from, to)")
    n = len(degs)
    V = solve(Jm, np.tile(drive * w, (n, 1)))
    A = solve(Jm, phi(X, 0, V)[2])
    # forces: M a = Q + J^T mu. Lengths in mm, masses in t, so that forces are in N and torques in N mm
    g = np.array([float(v) for v in gravity]) * 1000
    Q, power = np.zeros((n, nq)), np.zeros(n)
    for b in B.values():
        i = 3 * b["i"]
        Q[:, i:i + 2] += b["m"] / 1000 * (g - A[:, i:i + 2])
        Q[:, i + 2] -= b["I"] / 1000 * A[:, i + 2]
    pts = {}
    for k, hs in holders.items():
        if not hs:
            continue
        i = 3 * B[hs[0]]["i"]
        r, T = arm(X, i, s0[hs[0], k])
        p, vel = X[:, i:i + 2] + r, np.einsum("nij,nj->ni", T, V[:, i:i + 3])
        acc = np.einsum("nij,nj->ni", T, A[:, i:i + 3]) - r * V[:, i + 2:i + 3] ** 2
        sp = np.linalg.norm(vel, axis=1)
        f = float(masses.get(k, 0)) * 1e-6 * (g - acc)
        v = loads.get(k)
        if isinstance(v, dict):
            _known(f"load at '{k}'", v, ("against",))
            f = f - float(v.get("against", 0)) * vel / np.maximum(sp, 1e-6 * L0 * w)[:, None]
        elif v is not None and len(v) and isinstance(v[0], (list, tuple)):
            tb = np.array(v, float)
            if tb.ndim != 2 or tb.shape[1] != 3 or (np.diff(tb[:, 0]) <= 0).any():
                raise ToolProblem(f"the load at '{k}' as a table is [(degrees, fx, fy), ...] with the angle rising")
            f = f + np.stack([np.interp(degs, tb[:, 0], tb[:, c]) for c in (1, 2)], 1)
        elif v is not None:
            f = f + _vec(v, f"load at '{k}'", 2)
        Q[:, i:i + 3] += np.einsum("nij,ni->nj", T, f)
        pts[k] = dict(x_mm=_list(p[:, 0]), y_mm=_list(p[:, 1]), speed_mm_s=_list(sp), max_mm_s=float(sp.max()), max_mm_s2=float(np.linalg.norm(acc, axis=1).max()), travel_mm=float(np.linalg.norm(np.ptp(p, axis=0))))
        if k in sliders:
            u = _vec(sliders[k], k, 2)
            u = u / np.linalg.norm(u)
            along = (p - P[k]) @ u
            pts[k].update(slide_mm=_list(along), slide_mm_s=_list(vel @ u), slide_mm_s2=_list(acc @ u), stroke_mm=float(np.ptp(along)))
    mu = solve(Jm, -Q, turned=True)
    tor = mu[:, -1] / 1000 * sign                        # Nm at the crank, positive when it has to be driven
    pins = {}
    for rr, kind, k, i, sa, j, sb, nv in lay:
        f = np.linalg.norm(mu[:, rr], axis=1)
        pins[f"{k} side" if kind == "slide" else k if j is None or len(holders[k]) == 2 else f"{k} {list(B)[i // 3]}+{list(B)[j // 3]}"] = dict(n=_list(f), peak_n=float(f.max()))
    out_bars = {n: dict(deg=_list(np.degrees(X[:, 3 * b["i"] + 2])), swing_deg=float(np.degrees(np.ptp(X[:, 3 * b["i"] + 2]))), max_rpm=float(np.abs(V[:, 3 * b["i"] + 2]).max() * 60 / 2 / math.pi)) for n, b in B.items()}
    pw, other = tor * w, (Q * V).sum(1) / 1000            # what the crank puts in is what loads, weight and inertia take out
    miss = float(np.abs(pw + other).max() / max(np.abs(pw).max(), 1e-12)) if np.abs(pw).max() > 1e-12 else 0.0
    warn = []
    if over:
        warn.append("more pins and slides hold this linkage than it needs, so the forces are shared out evenly: real ones depend on play and stiffness")
    if room.min() < 0.15:
        warn.append(f"near {degs[int(room.argmin())]:.0f} degrees the linkage comes close to a dead point: forces there are large and play in the pins shows")
    return dict(crank_peak_nm=float(np.abs(tor).max()), crank_rms_nm=float(np.sqrt(np.mean(tor[:-1] ** 2))), crank_mean_nm=float(np.mean(tor[:-1])), crank_nm=_list(tor), deg=_list(degs), t=_list(np.radians(degs - lo) / w), points=pts,
                bars=out_bars, pins=pins, dead_point_margin=float(room.min()), power_error_pct=100 * miss, warnings=warn, _x=X, _com=c0)


def _linkage(work: Path, spec: dict) -> dict:
    import inspect
    names = [p for p in inspect.signature(linkage).parameters]
    _known("linkage", spec, names)
    need = [k for k in ("points", "bars", "fixed", "crank") if k not in spec]
    if need:
        raise ToolProblem(f"linkage needs {', '.join(need)} as well. It takes {', '.join(names)}")
    r = linkage(**spec)
    X, c0 = r.pop("_x"), r.pop("_com").reshape(-1, 2)
    T = r["t"][-1]
    n = max(min(int(T * 30), 1800), 1)
    frames = []
    for i in range(n + 1):
        t = i / 30
        x = np.array([np.interp(t, r["t"], X[:, j]) for j in range(X.shape[1])]).reshape(-1, 3)
        frames.append((t, np.c_[x[:, :2], np.zeros(len(x))] / 1000, np.c_[np.cos(x[:, 2] / 2), np.zeros(len(x)), np.zeros(len(x)), np.sin(x[:, 2] / 2)]))
    bars = list(spec["bars"])
    (work / "motion.json").write_text(json.dumps(_poses({b: [b] for b in bars}, {b: np.r_[c0[i], 0] / 1000 for i, b in enumerate(bars)}, frames, bars)))
    return {**r, "files": {"motion": work / "motion.json"}}


# ------------------------------------------------------------------ the tool
def motion(work: Path, bodies: dict | None = None, seconds: float = 2.0, motors: dict | None = None, control: str | None = None, control_hz: float = 200, gears: list = (), springs: list = (), pins: list = (),
           pushes: list = (), floor: float | None = None, floor_friction: float = 1.0, gravity: tuple = (0, 0, -9.81), no_touch: list = (), step_ms: float | None = None, linkage: dict | None = None) -> dict:
    """How a mechanism or a vehicle moves: positions, speeds, motor torque, forces at the joints, what touches what, and whether it falls. Or, with linkage=, a flat mechanism over a turn of its crank.

    Everything is given where it is drawn at the start, in one set of coordinates: mm, z up. Turning joints use degrees, Nm, Nm per radian; sliding ones mm, N, N per mm. Masses in g.

    bodies: {"arm": dict(...), ...}. A body has
      a shape: shape=("box", x, y, z) | ("cylinder", d, length) | ("sphere", d) | ("capsule", d, length) | a build123d solid, with at=(x, y, z) its centre (for a solid: how far to move it), axis=(0, 1, 0) the way
        a cylinder points (z unless given) or turn=(rx, ry, rz) degrees; or shapes=[dict(shape=, at=, axis=, turn=, mass_g=), ...] for several that move as one
      a mass: mass_g= of the whole body, or density= g/cm3, or material="PETG". com=(x, y, z) and inertia_gcm2=(Ixx, Iyy, Izz) override the centre of mass and inertia; com with mass_g and no shape is a point mass
      one way to be held: nothing = free to go anywhere | fixed=True | weld="other body" | hinge=dict(at=, axis=, to="other body") | slide=dict(axis=, to=) | ball=dict(at=, to=). `to` is the world unless given.
        A hinge or slide also takes limits=(low, high), start= (how far from the drawn place it begins), speed= at the start, damping=, friction= (dry), spring= with rest= (deg or mm where it pulls to).
        slide and hinge together give both. The joint has the name of its body ("arm"); with two they are "arm.slide" and "arm.hinge"
      contact: friction=0.5 (the smaller of two counts), bounce=0 (speed after over speed before), rolling_mm=0 (rolling resistance), hit=[simple shapes with their at] to touch with instead of its own shape, collide=False.
        A solid touches with its convex hull. Bodies joined to each other do not collide. A free body may have velocity=(mm/s) and spin=(deg/s)
      parts=["arm", "bolt"]: the keys of the d.part that move with it, for the recorded motion (its own name unless given)
    motors: {"shoulder": dict(joint="arm", ...)}. The motor: stall_nm, free_rpm (its torque-speed line), max_nm (a current limit), gear=1 (motor turns per turn of the joint) or mm_per_turn for a slide (screw lead, belt), efficiency=1 of the
      gear, rotor_gcm2, and volts with stall_a to get amps. Without stall_nm it is as strong as needed, and peak_nm says how strong that is. For a slide without mm_per_turn: stall_n, free_mm_s, max_n.
      What it does, one of: hold=deg | move=[(s, deg), ...] smooth, stops at each point | follow=[(s, deg), ...] a curve through the points | speed=rpm or [(s, rpm)] of the joint | torque=Nm or [(s, Nm)] of the motor shaft |
      power=-1..1 or [(s, share)] of full voltage | nothing, and `control` sets it. A slide uses mm and mm/s. servo_hz=5 is how fast hold, move, follow and speed react; or give kp, kd, ki (Nm/rad, Nm s/rad, Nm/(rad s))
    control: Python source with `def control(t, s): return {"shoulder": torque_nm}`, called control_hz times a second. s["arm"].deg .deg_s .rad .rad_s (a hinge), .mm .mm_s (a slide), and for every body its centre of mass .x .y .z .vx .vy .vz
      (mm, mm/s), .roll .pitch .yaw (deg) and .wx .wy .wz (deg/s). Globals keep their value from call to call; math and np are there
    gears: [dict(**{"from": "motor", "to": "wheel"}, ratio=3)]: `from` turns 3 times for one turn of `to` (negative = against each other), or mm_per_turn= between a hinge and a slide. stiffness= (at `to`) and damping= make it a belt, backlash= gives play in deg or mm
    springs: [dict(name=, a="arm", at=(x, y, z), b="base", to=(x, y, z), stiffness=N/mm, free_mm=, damping=N s/mm, rope=True if it only pulls)]. pins: [dict(a="rod", b="piston", at=(x, y, z))] closes a loop (weld=True: also no turning).
    pushes: [dict(body="box", force=(N), at=(x, y, z), torque=(Nm), from_s=, to_s=)]. floor: its height in mm, None for no floor. no_touch: [("a", "b")] pairs that pass through each other.

    Returns peak_nm with hardest_motor, fell {free body: when it leaned more than 45 degrees}, contacts {"box+floor": first_s, last_s, touching_s, hits, hit_mm_s, peak_n, mean_n, friction_n}, t (201 times) and over it:
    motors {name: torque_nm [], rpm [], peak_nm, rms_nm, peak_rpm, peak_w, energy_j, at_limit_pct, joint_peak_nm; peak_a, rms_a, battery_j; worst_error, end_error, gains}, joints {name: deg [], deg_s [] (mm, mm_s), min, max, end, peak_speed,
    force_n and moment_nm (largest load on the joint), hit_limit_s}, bodies {name: x_mm [], y_mm [], z_mm [], tilt_deg [], max_tilt_deg, end_mm, moved_mm}, springs {name: min_mm, max_mm, peak_n}, energy {kinetic_j [], potential_j [],
    motors_j, dampers_j, friction_j}. energy_error_pct is energy that is not accounted for, step_change_pct how much the answer moves with half the time step. Files: motion (JSON, 30 poses a second), model (MuJoCo XML).

    linkage: dict(points={"O": (0, 0), "A": (30, 0), "B": (130, 0)}, bars={"crank": ["O", "A"], "rod": dict(points=["A", "B"], mass_g=40, com=, inertia_gcm2=)}, fixed=["O"], sliders={"B": (1, 0)} the direction it slides, crank="crank", rpm=60,
      loads={"B": (fx, fy) N | [(deg, fx, fy), ...] | dict(against=N) always against its motion}, masses={"B": g}, turn=(0, 360) degrees of the crank, gravity=(0, -9.81), steps=180). Flat, y up, a bar may have more than two points.
      Returns crank_peak_nm, crank_rms_nm, crank_mean_nm (positive = the crank has to be driven), crank_nm [] over deg [] and t [], points {name: x_mm [], y_mm [], speed_mm_s [], max_mm_s, max_mm_s2, travel_mm; a slider: slide_mm [], slide_mm_s [],
      slide_mm_s2 [], stroke_mm}, bars {name: deg [], swing_deg, max_rpm}, pins {name: n [], peak_n}, power_error_pct. The same function runs in the quick part of a design: from knuckle.tools.motion import linkage; linkage(points=..., ...).
    """
    if linkage is not None:
        if bodies is not None:
            raise ToolProblem("give bodies or linkage, one at a time")
        return _linkage(work, linkage)
    if bodies is None:
        raise ToolProblem("give bodies={...}, or linkage={...} for a flat mechanism with a crank")
    import mujoco
    old = mujoco.get_mju_user_warning()
    mujoco.set_mju_user_warning(lambda text: None)       # it would write MUJOCO_LOG.TXT where the program stands; trouble comes back as a ToolProblem or a warning
    try:
        return _simulate(work, bodies, seconds, motors, control, control_hz, gears, springs, pins, pushes, floor, floor_friction, gravity, no_touch, step_ms)
    finally:
        mujoco.set_mju_user_warning(old)


def cases(call) -> list[Case]:
    from scipy.special import ellipk
    out = []
    # a bar that swings 90 degrees to each side
    L, m = 300.0, 0.2
    r = call({"bar": dict(shape=("box", 20, 10, L), at=(0, 0, -L / 2), mass_g=m * 1000, hinge=dict(at=(0, 0, 0), axis=(0, 1, 0), start=90))}, seconds=4)
    x, t = np.array(r["joints"]["bar"]["deg"]), np.array(r["t"])
    cross = [t[i] + (t[i + 1] - t[i]) * x[i] / (x[i] - x[i + 1]) for i in range(len(t) - 1) if x[i] * x[i + 1] < 0]
    I, d = m * (0.3 ** 2 + 0.02 ** 2) / 12 + m * 0.15 ** 2, 0.15
    out.append(Case("Bar that swings 90 degrees to each side: period", 2 * float(np.mean(np.diff(cross))), 4 * math.sqrt(I / (m * G * d)) * float(ellipk(0.5)), 0.002, "4 sqrt(I / m g d) K(sin(a/2)), the exact period of a pendulum", "s"))
    out.append(Case("the same: pull on the hinge at the bottom", r["joints"]["bar"]["force_n"], m * G + m * d * 2 * m * G * d / I, 0.002, "weight plus m w² d, with w from the height lost", "N"))
    # a ball that gives back 0.8 of its speed
    r = call({"ball": dict(shape=("sphere", 40), at=(0, 0, 520), mass_g=50, bounce=0.8)}, floor=0, seconds=1.0)
    z, t = np.array(r["bodies"]["ball"]["z_mm"]) - 20, np.array(r["t"])
    out.append(Case("Ball dropped from 500 mm, bounce 0.8: next height", float(z[t > 0.4].max()), 500 * 0.8 ** 2, 0.03, "e² h", "mm"))
    out.append(Case("the same: speed at the floor", r["contacts"]["ball+floor"]["hit_mm_s"], math.sqrt(2 * G * 500e-3) * 1000, 0.005, "sqrt(2 g h)", "mm/s"))
    # a block on a slope
    a = math.radians(20)
    r = call({"slope": dict(shape=("box", 2000, 200, 20), turn=(0, 20, 0), fixed=True, friction=1),
              "block": dict(shape=("box", 60, 60, 30), turn=(0, 20, 0), at=(-500 * math.cos(a) + 25 * math.sin(a), 0, 500 * math.sin(a) + 25 * math.cos(a)), mass_g=300, friction=0.2)}, seconds=1.0)
    out.append(Case("Block sliding down 20 degrees with friction 0.2: way in 1 s", r["bodies"]["block"]["moved_mm"], G * (math.sin(a) - 0.2 * math.cos(a)) / 2 * 1000, 0.005, "g (sin a - mu cos a) t² / 2", "mm"))
    # a pole that falls over
    r = call({"pole": dict(shape=("box", 10, 10, 600), at=(0, 0, 300), mass_g=200, hinge=dict(at=(0, 0, 0), axis=(0, 1, 0), start=0.01))}, seconds=1.0)
    k = math.sqrt(G * 0.3 / ((0.6 ** 2 + 0.01 ** 2) / 12 + 0.3 ** 2))
    out.append(Case("Pole standing on a hinge, 0.01 degrees off: lean after 1 s", r["joints"]["pole"]["end"], 0.01 * math.cosh(k), 0.005, "a cosh(sqrt(m g d / I) t), the linear inverted pendulum", "deg"))
    # a motor and a flywheel
    r = call({"wheel": dict(shape=("cylinder", 100, 20), mass_g=500, hinge=dict(at=(0, 0, 0), axis=(0, 0, 1)))}, motors={"m": dict(joint="wheel", stall_nm=0.05, free_rpm=3000, gear=5, power=1)}, seconds=1.0)
    tau = 0.5 * 0.5 * 0.05 ** 2 * (3000 * 2 * math.pi / 60) / (0.05 * 25)
    out.append(Case("Motor with a straight torque-speed line runs up a flywheel: speed after one time constant", float(np.interp(tau, r["t"], r["motors"]["m"]["rpm"])), 3000 * (1 - math.exp(-1)), 0.005, "J w0 / (T N²)", "rpm"))
    # crank and slider
    a, b, w = 30.0, 100.0, 300 * 2 * math.pi / 60
    spec = dict(points={"O": (0, 0), "A": (a, 0), "B": (a + b, 0)}, bars={"crank": ["O", "A"], "rod": ["A", "B"]}, fixed=["O"], sliders={"B": (1, 0)}, crank="crank", rpm=300, loads={"B": (-100, 0)})
    r = call(linkage=spec)
    B = r["points"]["B"]
    s = math.sin(math.radians(60))
    out += [Case("Crank 30 mm, rod 100 mm, 300 rpm: acceleration at the far end", B["slide_mm_s2"][0], -a * w * w * (1 + a / b), 0.001, "-r w² (1 + r / l)", "mm/s²"),
            Case("the same: piston position at 60 degrees", B["slide_mm"][30], a / 2 + math.sqrt(b * b - (a * s) ** 2) - a - b, 0.001, "r cos a + sqrt(l² - r² sin² a)", "mm"),
            Case("the same: torque at 90 degrees with 100 N on the piston", abs(r["crank_nm"][45]), 100 * a / 1000, 0.001, "F r: the piston moves as fast as the crank pin", "Nm")]
    return out


TOOL = Tool(id="motion", title="Movement of mechanisms and vehicles", field="mechanical", call=motion, engine="MuJoCo", licence="Apache-2.0", url="https://github.com/google-deepmind/mujoco",
            version=lambda: package_version("mujoco"), install="uv add mujoco", cases=cases,
            example='''r = d.tools.motion({"base": dict(shape=("box", 120, 120, 20), at=(0, 0, 10), fixed=True),
                   "arm": dict(shape=("box", 200, 20, 12), at=(100, 0, 60), mass_g=150, hinge=dict(at=(0, 0, 60), axis=(0, -1, 0), to="base", limits=(-10, 120), damping=0.001))},
                  motors={"shoulder": dict(joint="arm", stall_nm=0.02, free_rpm=8000, gear=60, efficiency=0.7, rotor_gcm2=5, move=[(0, 0), (0.6, 90), (1.0, 90)])}, seconds=1.2)
d.check("shoulder.torque", "Torque the shoulder motor needs", r.motors["shoulder"]["peak_nm"], at_most=0.015, unit="Nm", how="simulated in MuJoCo, against three quarters of its stall torque", domain="mechanical")
d.chart("shoulder", "Raising the arm", r.t, {"arm": r.joints["arm"]["deg"]}, "time", "s", "angle", "deg")''',
            limits="Nothing bends, and there is no air. How hard two things hit is only as good as the assumed contact (a few ms): trust hit_mm_s, take peak_n of an impact as an order of magnitude. A solid touches with its convex hull. "
                   "Motors have a straight torque-speed line and do not get hot. Linkages have no friction and no play.")
