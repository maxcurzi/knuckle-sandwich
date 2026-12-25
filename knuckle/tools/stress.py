"""Stress, stiffness, natural frequencies and buckling of solid parts, with gmsh and CalculiX."""
from __future__ import annotations

import math
import re
from pathlib import Path

import numpy as np

from . import Case, Tool, ToolProblem
from . import _mesh as K

FIRST, SECOND, THIRD = (1500, 4500), 7500, 15000                # tetrahedra in the first, second and third mesh
SETTLED = 3.0                                                   # %: a second mesh that moves the answer by less ends the search
CORNER = 0.4                                                    # of the wall: how far from a sharp corner the stress is read


def stress(work: Path, part, material=None, hold=(), load=(), up=(0, 0, 1), modes: int = 0, buckling: bool = False, mesh_mm: float | None = None, line=None, probes: dict | None = None) -> dict:
    """Stress, deflection, safety factor, natural frequencies and buckling of solid parts of any shape. Millimetres, newtons, MPa.

    part:      a build123d solid, or several that are bonded where they touch: {"plate": (solid, "steel"), "foot": (solid, "PETG", (0, 1, 0))}. Move them into place first: Pos(0, 0, 5) * foot.
               The optional third entry is `up` for that part.
    material:  a name from knuckle.kit.materials ("steel", "aluminium", "PETG", ...), or {"E_mpa": 70000, "nu": 0.33, "yield_mpa": 250, "density": 2.7}.
    up:        for printed plastics: the direction that points up on the printer, as in d.part(up=...). They are weaker and softer across the layers, and both directions are judged.

    hold and load are lists. Each entry says which faces it is about with `on`:
      "top" "bottom" "+x" "-x" "+y" "-y"          the outermost flat face that looks that way
      (x, y, z)                                   the face nearest to this point. Give a point in the middle of the face
      {"hole": (x, y, z)}, {"shaft": (x, y, z)}   the wall of the round hole, or the outside of the round bar, nearest to this point. Add "d": 5 (its diameter) if two are close together
      {"box": ((x0, y0, z0), (x1, y1, z1))}       the piece of the surface inside this box, such as the patch under a washer
      {"facing": (0, 1, 1)}                       like "top", for a sloping face
      {"part": "foot"}                            the outside of one part; also together with the others: {"facing": "top", "part": "foot"}
      "all", or a list of the above               everything, or several together
    hold:  [{"on": "-x"}]                                      nothing moves there: welded or glued on
           [{"on": {"hole": (0, 0, 0)}, "how": "slide"}]       the surface may slide along itself but not move in or out: a pin in a hole, a guide, a plane of symmetry
           [{"on": "bottom", "how": "rests"}]                  as slide, and it may also lift off: a foot on the floor, a bracket against a wall
           [{"on": "+x", "how": "z"}]                          held in these directions only, any of the letters x y z
           [{"on": "+x", "move_mm": (0, 0, -0.5)}]             moved by this much. None leaves a direction free: (None, None, -0.5)
           A plain face counts as held fast: hold=["-x"].
    load:  [{"on": "top", "force_n": (0, 0, -100)}]            spread evenly. Add "through": (x, y, z) when it really acts at another point, such as the end of an arm that is not drawn
           [{"on": "+x", "moment_nmm": (500, 0, 0)}]           a turning moment
           [{"on": "top", "pressure_mpa": 0.2}]                pushes on the face; negative pulls
           [{"on": {"hole": (50, 0, 0)}, "bearing_n": (0, 0, -300)}]     a pin or a bolt that pushes on one half of the hole
           [{"on": "top", "mass_g": 250}]                      something heavy that is fixed there: counts for gravity, spin and the frequencies, not for the stiffness
           [{"gravity_ms2": (0, 0, -9.81)}]                    the parts' own weight. A bump of 10 g is 98.1
           [{"spin_rpm": 3000, "axis": (0, 0, 1), "through": (0, 0, 0)}]  the pull of spinning
    Any entry of hold and load can have a "name", which the answer uses.
    modes=3 also gives the three lowest natural frequencies (they need no load). buckling=True also gives the factor on the loads at which it buckles.
    line=((x, y, z), (x, y, z)) reads the stress along a line through the part. probes={"tip": (x, y, z)} reads single points.
    mesh_mm: element size. Leave it out: the tool picks one, refines where the stress is high and compares two or three meshes.

    Returns max_mpa, the highest von Mises stress, with where_mpa (x, y, z). A sharp inner corner and the rim of a held face have no true stress in any calculation, it only grows with a finer mesh, so
    max_mpa is read 0.4 wall thicknesses away from them. corner_mpa with where_corner is the highest value anywhere, corners included.
    safety: the strength over the stress at the worst place; 1 is failure. For printed plastic it is the smaller of safety_along (von Mises against the strength along the layers) and safety_across
    (pull and shear between layers against the strength across them). A load that stays on printed plastic needs 5, a metal part usually 1.5 to 2.
    max_mm with where_mm, the largest movement. load_mm {load: (x, y, z)}, the mean movement of the face that carries each load.
    reactions {hold: (x, y, z)} in N, moments_nmm {hold: (x, y, z)} about the middle of its face. total_load_n, and balance_pct, how far the reactions are from the loads.
    mesh_change_pct: how much max_mpa moved between the last two meshes, and move_change_pct the same for max_mm. mass_g.
    parts {name: {max_mpa, where_mpa, safety, limit}}. picked {name: which faces each `on` meant}: read it once.
    With modes: hz [..], hz_change_pct, modes [{hz, x, y, z (share of the movement), most_at}]. With buckling: buckling (under 3 is close). With line: line {mm, mpa, move_mm}. With probes: probes {name: {mpa, move_mm}}.
    Files: stress.glb (coloured, red is max_mpa) and stress.vtu (everything, for ParaView).
    """
    parts = K.bodies(part, material, up, ("E_mpa", "yield_mpa"))
    holds, loads = _entries(hold, "hold"), _entries(load, "load")
    move = [e for e in loads if "move_mm" in e]
    holds, loads = holds + move, [e for e in loads if "move_mm" not in e]
    modes = int(modes)
    static = bool(loads and any("mass_g" not in e for e in loads)) or any(e.get("move_mm") is not None for e in holds)
    if not static and not modes:
        raise ToolProblem("there is no load: give load=[{\"on\": \"top\", \"force_n\": (0, 0, -100)}], or modes=3 for natural frequencies")
    if buckling and not loads:
        raise ToolProblem("buckling=True needs a load: the answer is a factor on it")
    if not holds and static:
        raise ToolProblem("nothing holds the part: give hold=[{\"on\": \"bottom\"}]. " + WHERE)
    boxes = [b for e in holds + loads for b in _boxes(e.get("on"))]
    warn: list[str] = []
    first = dict(h=mesh_mm * 1.5) if mesh_mm else dict(tets=FIRST)
    m = K.make_mesh(work, parts, "a", boxes=boxes, **first)
    warn += m.notes
    old, turn, r = None, 0, None
    if static:
        r = _solve(work, m, parts, holds, loads, None)
        while True:
            turn += 1
            n = SECOND if turn == 1 else THIRD
            size = K.finer(m, r["err"], r["least"], n)
            m2 = K.make_mesh(work, parts, "bc"[turn - 1], h=mesh_mm, tets=(n, n), curve=18, field_=size, boxes=boxes)
            old, m = r, m2
            r = _solve(work, m, parts, holds, loads, old)
            change = 100 * max(abs(r["max_mpa"] - old["max_mpa"]) / max(r["max_mpa"], 1e-30), abs(1 / r["safety"] - 1 / old["safety"]) * r["safety"])
            if change <= SETTLED or turn == 2 or mesh_mm:
                break
    out: dict = {}
    if static:
        out = _report(work, m, parts, holds, loads, r, old, line, probes, warn)
        out["mesh_change_pct"] = change
        if change > 10:
            warn.append(f"the stress still moves by {change:.0f} % between the last two meshes: give mesh_mm a value under {m.h / 2:.2g}, or put a fillet where it is highest")
    if modes:
        if not static:
            old_hz = _modes(work, m, parts, holds, loads, modes)["hz"]
            zero = np.zeros(len(m.tets))
            m = K.make_mesh(work, parts, "m", h=mesh_mm, tets=(1, SECOND), curve=18, field_=K.finer(m, zero, zero, SECOND, all_=0.68), boxes=boxes)
        else:
            old_hz = None
        got = _modes(work, m, parts, holds, loads, modes)
        if old_hz is None:
            old_hz = _modes(work, K.make_mesh(work, parts, "m", boxes=boxes, tets=FIRST), parts, holds, loads, modes)["hz"]
        k = min(len(old_hz), len(got["hz"]))
        got["hz_change_pct"] = 100 * float(np.max(np.abs(np.array(old_hz[:k]) / np.array(got["hz"][:k]) - 1))) if k else None
        if (got["hz_change_pct"] or 0) > 5:
            warn.append(f"the frequencies still move by {got['hz_change_pct']:.0f} % between two meshes")
        out |= got
        out.setdefault("mass_g", _mass(m, parts, loads))
    if buckling:
        out["buckling"] = _buckling(work, m, parts, holds, loads, warn)
    out["elements"] = len(m.tets)
    out["warnings"] = warn
    return out


WHERE = 'Faces are picked with "top", "-x", a point (x, y, z) or {"hole": (x, y, z)}'
HOLD_KEYS, LOAD_KEYS = {"on", "how", "move_mm", "name"}, {"on", "force_n", "moment_nmm", "through", "pressure_mpa", "bearing_n", "mass_g", "gravity_ms2", "spin_rpm", "axis", "name", "move_mm"}
WHAT = ("force_n", "moment_nmm", "pressure_mpa", "bearing_n", "mass_g", "gravity_ms2", "spin_rpm", "move_mm")


def _entries(x, kind: str) -> list[dict]:
    """hold or load as a list of dicts with a name each."""
    if x is None:
        return []
    if isinstance(x, (str, dict)) or K.is_point(x):
        x = [x]
    out = []
    for i, e in enumerate(x):
        if kind == "hold" and not (isinstance(e, dict) and "on" in e):
            e = {"on": e}
        if not isinstance(e, dict):
            raise ToolProblem(f"load {i + 1} has to be a dict such as {{\"on\": \"top\", \"force_n\": (0, 0, -100)}}, got {e!r}")
        e = {"name": f"{kind}{i + 1}", **e}
        odd = set(e) - (HOLD_KEYS if kind == "hold" else LOAD_KEYS)
        if odd:
            raise ToolProblem(f"{e['name']}: '{sorted(odd)[0]}' is not known. A {kind} has {', '.join(sorted(HOLD_KEYS if kind == 'hold' else LOAD_KEYS))}")
        if kind == "load":
            what = [k for k in WHAT if k in e]
            if not what or (len(what) > 1 and set(what) != {"force_n", "moment_nmm"}):
                raise ToolProblem(f"{e['name']} needs one of {', '.join(WHAT)}" + (f", not {' and '.join(what)}: make them separate loads" if what else ""))
            if "on" not in e and what[0] not in ("gravity_ms2", "spin_rpm"):
                raise ToolProblem(f"{e['name']}: say where it acts with \"on\". {WHERE}")
        out.append(e)
    names = [e["name"] for e in out]
    if len(set(names)) < len(names):
        raise ToolProblem(f"two {kind}s have the same name: {', '.join(names)}")
    return out


def _boxes(sel) -> list:
    if isinstance(sel, dict) and "box" in sel:
        try:
            lo, hi = np.array(sel["box"][0], float), np.array(sel["box"][1], float)
            return [(np.minimum(lo, hi), np.maximum(lo, hi))] if lo.shape == hi.shape == (3,) else []
        except (TypeError, ValueError, IndexError):
            return []
    return [b for s in sel for b in _boxes(s)] if isinstance(sel, (list, tuple)) and not K.is_point(sel) else []


# ------------------------------------------------------------------ holding
def _rows(m: K.Mesh, p: K.Patch, e: dict):
    """What a hold asks of its nodes: (nodes, directions (n, 3), distances (n,)), each meaning direction . movement = distance."""
    how, mv, n = e.get("how", "fixed"), e.get("move_mm"), p.nodes(m)
    if mv is not None:
        try:
            mv = [None if v is None else float(v) for v in mv]
        except (TypeError, ValueError):
            mv = []
        if len(mv) != 3 or all(v is None for v in mv):
            raise ToolProblem(f"{e['name']}: move_mm is (x, y, z), with None for a direction that stays free, got {e['move_mm']!r}")
        todo = [(i, v) for i, v in enumerate(mv) if v is not None]
    elif how in ("slide", "rests"):
        out = []
        for t in np.unique(m.tag[p.tris]):
            i = p.tris[m.tag[p.tris] == t]
            k = np.intersect1d(np.unique(m.tri[i]), n)
            rd = m.round_.get(int(t))
            if rd:
                a = np.array(rd["axis"])
                d = m.nodes[k] - rd["point"]
                d -= np.outer(d @ a, a)
                if ((m.mid[i[0]] - rd["point"]) @ m.n[i[0]]) < 0:
                    d = -d
            else:
                d = np.zeros((len(m.nodes), 3))
                np.add.at(d, m.tri[i], (m.n[i] * m.area[i, None])[:, None, :])
                d = d[k]
            out.append((k, d / np.linalg.norm(d, axis=1)[:, None], np.zeros(len(k))))
        return out
    elif how == "fixed" or (isinstance(how, str) and how and set(how) <= set("xyz")):
        todo = [(i, 0.0) for i in range(3) if how == "fixed" or "xyz"[i] in how]
    else:
        raise ToolProblem(f"{e['name']}: how is \"fixed\", \"slide\", \"rests\", or the letters of the directions that are held such as \"xz\", got {how!r}")
    return [(n, np.tile(np.eye(3)[i], (len(n), 1)), np.full(len(n), v)) for i, v in todo]


def _settle(rows, warn_: list) -> tuple[list, list]:
    """All conditions on each node, sorted out so that CalculiX can take them: ([(node, direction 0..2, value)], [([(node, direction, factor), ...], value)])."""
    node = np.concatenate([r[0] for r in rows]); a = np.vstack([r[1] for r in rows]); v = np.concatenate([r[2] for r in rows])
    order = np.argsort(node, kind="stable")
    node, a, v = node[order], a[order], v[order]
    start = np.r_[0, np.flatnonzero(np.diff(node)) + 1, len(node)]
    plain, tied, clash = [], [], 0
    for s, e in zip(start[:-1], start[1:]):
        M = np.column_stack([a[s:e], v[s:e]]).copy()
        used, free = [], list(range(len(M)))
        while free and len(used) < 3:
            left = [c for c in range(3) if c not in [u[1] for u in used]]
            sub = np.abs(M[np.ix_(free, left)])
            i, j = np.unravel_index(sub.argmax(), sub.shape)
            if sub[i, j] < 1e-3:
                break
            i, j = free[i], left[j]
            M[i] /= M[i, j]
            for q in range(len(M)):
                if q != i:
                    M[q] -= M[q, j] * M[i]
            used.append((i, j)); free.remove(i)
        clash += any(abs(M[i, 3]) > 1e-9 for i in free)
        for i, j in used:
            rest = [(c, M[i, c]) for c in range(3) if c != j and abs(M[i, c]) > 1e-9]
            if rest:
                tied.append(([(int(node[s]), j, 1.0)] + [(int(node[s]), c, float(f)) for c, f in rest], float(M[i, 3])))
            else:
                plain.append((int(node[s]), j, float(M[i, 3])))
    if clash:
        warn_.append(f"two holds want different movements at {clash} shared nodes; the first one listed counts there")
    return plain, tied


def _stands(m: K.Mesh, lump, rows, parts) -> None:
    """Every lump has to be held against moving and turning in all directions, or CalculiX divides by zero."""
    node = np.concatenate([r[0] for r in rows]) if rows else np.zeros(0, int)
    a = np.vstack([r[1] for r in rows]) if rows else np.zeros((0, 3))
    for l in np.unique(lump[m.tets[:, 0]]):
        k = lump[node] == l
        in_ = np.unique(m.body[lump[m.tets[:, 0]] == l])
        who = f"'{', '.join(m.names[b] for b in in_)}'" if len(m.names) > 1 or l != lump[m.tets[0, 0]] else "the part"
        x = m.nodes[node[k]]
        c = m.nodes[lump == l].mean(0)
        A = np.column_stack([a[k], np.cross(x - c, a[k]) / m.size])
        if not k.any():
            touch = " It does not touch the others: parts are bonded only where their faces meet" if len(np.unique(lump[m.tets[:, 0]])) > 1 else ""
            raise ToolProblem(f"nothing holds {who}.{touch}")
        u, s, vt = np.linalg.svd(A.T @ A)
        null = vt[s < 1e-8 * max(s[0], 1e-30)]
        if len(null):
            _, sw, vw = np.linalg.svd(null[:, 3:].T)
            slide = [w @ null for w, q in zip(vw, np.r_[sw, np.zeros(len(vw))][:len(vw)]) if q < 1e-6]
            words = [f"slide along {K.say_xyz(np.round(t[:3] / np.linalg.norm(t[:3]), 3))}" for t in slide]
            words += [f"turn about {K.say_xyz(np.round(w[3:] / np.linalg.norm(w[3:]), 3))}" for w, q in ((w @ null, q) for w, q in zip(vw, np.r_[sw, np.zeros(len(vw))][:len(vw)])) if q >= 1e-6]
            raise ToolProblem(f"{who} is not held well enough: it can still {' and '.join(words)}. Add a hold, or hold a face fast")


# ------------------------------------------------------------------ loading
def _loads(m: K.Mesh, parts, loads, patches) -> tuple[dict[str, np.ndarray], np.ndarray]:
    """Forces at the nodes for each load by name, and the mass that rides on the nodes (kg)."""
    ride = np.zeros(len(m.nodes))
    for e in loads:
        if "mass_g" in e:
            if not _number(e, "mass_g") > 0:
                raise ToolProblem(f"{e['name']}: mass_g has to be more than 0")
            one = np.zeros(len(m.nodes))
            for t, _, _, _, dA in K.points_of(m, patches[e["name"]]):
                np.add.at(one, t[:, 3:], np.repeat(dA.sum(1)[:, None], 3, 1) / 3)                          # on the mid-side nodes, where an even load goes
            ride += one / one.sum() * e["mass_g"] / 1000
    out = {}
    for e in loads:
        k, p = e["name"], patches.get(e["name"])
        if "force_n" in e or "moment_nmm" in e:
            F = K.vector(e.get("force_n", (0, 0, 0)), f"{k}: force_n")
            out[k] = K.force_on(m, p, F, K.vector(e.get("moment_nmm", (0, 0, 0)), f"{k}: moment_nmm"), K.vector(e["through"], f"{k}: through") if "through" in e else None)
        elif "pressure_mpa" in e:
            q = _number(e, "pressure_mpa")
            out[k] = K.spread(m, p, lambda x, n: -q * n)[0]
        elif "bearing_n" in e:
            out[k] = _bearing(m, p, K.vector(e["bearing_n"], f"{k}: bearing_n"))
        elif "gravity_ms2" in e:
            g = K.vector(e["gravity_ms2"], f"{k}: gravity_ms2")
            rho = _density(m, parts)
            out[k] = K.body_force(m, lambda x, t: (rho[t, None, None] * g) + 0 * x) + ride[:, None] * g
        elif "spin_rpm" in e:
            w = _number(e, "spin_rpm") * 2 * math.pi / 60
            ax, c = K.direction(e.get("axis", (0, 0, 1)), f"{k}: axis"), K.vector(e.get("through", (0, 0, 0)), f"{k}: through")
            rho = _density(m, parts)
            away = lambda x: (x - c) - ((x - c) @ ax)[..., None] * ax
            out[k] = K.body_force(m, lambda x, t: rho[t, None, None] * w * w * away(x) / 1000) + ride[:, None] * w * w * away(m.nodes) / 1000
    return out, ride


def _number(e: dict, key: str) -> float:
    try:
        v = float(e[key])
    except (TypeError, ValueError):
        v = math.nan
    if not math.isfinite(v):
        raise ToolProblem(f"{e['name']}: {key} is one number, got {e[key]!r}")
    return v


def _density(m, parts) -> np.ndarray:
    """kg/mm3 of each element, which times m/s2 is N/mm3."""
    for b in parts:
        if not b.mat.get("density"):
            raise ToolProblem(f"the material of '{b.name}' has no density (g/cm3)")
    return np.array([b.mat["density"] * 1e-6 for b in parts])[m.body]


def _mass(m, parts, loads) -> float | None:
    if not all(b.mat.get("density") for b in parts):
        return None
    return float((np.abs(m.vol) * _density(m, parts)).sum() * 1000) + sum(float(e["mass_g"]) for e in loads if "mass_g" in e)


def _bearing(m, p, F) -> np.ndarray:
    """A pin that pushes on the half of a hole it is pressed against: pressure that goes with the cosine of the angle."""
    rd, f = p.round_, np.linalg.norm(F)
    if rd is None:
        raise ToolProblem(f"{p.name}: bearing_n needs one round hole or shaft: {{\"on\": {{\"hole\": (x, y, z)}}, \"bearing_n\": ...}}")
    if f == 0 or abs(F @ rd["axis"]) > 0.02 * f:
        raise ToolProblem(f"{p.name}: a pin pushes across its hole, and {K.say_xyz(F)} N has a part along the axis {K.say_xyz(np.round(rd['axis'], 3))}. Give that part as a force_n on the face under the screw head")
    u = F / f
    load, tot, _ = K.spread(m, p, lambda x, n: -n * np.maximum(-(n @ u), 0)[..., None])
    if tot @ u <= 0 or np.linalg.norm(tot - (tot @ u) * u) > 0.03 * (tot @ u):
        raise ToolProblem(f"{p.name}: the wall of the hole does not go far enough round to take a push towards {K.say_xyz(np.round(u, 3))}")
    return load * f / (tot @ u)


# ------------------------------------------------------------------ solving
def _deck(fh, m, parts, plain, tied, extra="") -> None:
    ref = []
    for terms, v in tied:
        if v:
            ref.append(len(m.nodes) + len(ref) + 1)
    K.write_mesh(fh, m, "C3D10", ref)
    n = [b for b in range(len(parts)) if (m.body == b).any()]
    fh.write("*ELSET,ELSET=EALL\n" + "".join(f"B{b},\n" for b in n))
    for b in n:
        q, nu = parts[b].mat, float(parts[b].mat.get("nu", 0.3))
        two = _layers(q)
        if two:
            z = parts[b].up
            x = np.cross(z, [1.0, 0, 0] if abs(z[0]) < 0.9 else [0, 1.0, 0]); x /= np.linalg.norm(x)
            y = np.cross(z, x)
            fh.write(f"*ORIENTATION,NAME=O{b},SYSTEM=RECTANGULAR\n" + ",".join(f"{v:.12g}" for v in (*x, *y)) + "\n")
            Ex, Ez = q["E_xy_mpa"], q["E_mpa"]
            g, gz = Ex / 2 / (1 + nu), Ez / 2 / (1 + nu)
            fh.write(f"*MATERIAL,NAME=M{b}\n*ELASTIC,TYPE=ENGINEERING CONSTANTS\n{Ex:.8g},{Ex:.8g},{Ez:.8g},{nu:g},{nu:g},{nu:g},{g:.8g},{gz:.8g}\n{gz:.8g}\n")
        else:
            fh.write(f"*MATERIAL,NAME=M{b}\n*ELASTIC\n{float(q['E_mpa']):.8g},{nu:g}\n")
        if q.get("density"):
            fh.write(f"*DENSITY\n{q['density'] * 1e-9:.8g}\n")
        fh.write(f"*SOLID SECTION,ELSET=B{b},MATERIAL=M{b}" + (f",ORIENTATION=O{b}" if two else "") + "\n")
    fh.write(extra)
    k = 0
    fix = [f"{a + 1},{d + 1},{d + 1},{v:.10g}\n" for a, d, v in plain]
    for terms, v in tied:
        t = [(a + 1, d + 1, f) for a, d, f in terms]
        if v:
            t.append((ref[k], 1, -1.0)); fix.append(f"{ref[k]},1,1,{v:.10g}\n"); k += 1
        fh.write(f"*EQUATION\n{len(t)}\n" + ",".join(f"{a},{d},{f:.12g}" for a, d, f in t) + "\n")
    if fix:
        fh.write("*BOUNDARY\n" + "".join(fix))


def _cload(F) -> str:
    i, d = np.nonzero(np.abs(F) > 1e-14 * max(np.abs(F).max(), 1e-30))
    return "*CLOAD\n" + "".join(f"{a + 1},{b + 1},{v:.10g}\n" for a, b, v in zip(i, d, F[i, d])) if len(i) else ""


def _layers(q: dict) -> bool:
    return bool(q.get("E_xy_mpa") and q.get("yield_xy_mpa"))


def _tensor(s) -> np.ndarray:
    """(n, 6) xx yy zz xy xz yz -> (n, 3, 3)"""
    return s[:, [0, 3, 4, 3, 1, 5, 4, 5, 2]].reshape(-1, 3, 3)


def _mises(s) -> np.ndarray:
    return np.sqrt(0.5 * ((s[..., 0] - s[..., 1]) ** 2 + (s[..., 1] - s[..., 2]) ** 2 + (s[..., 2] - s[..., 0]) ** 2) + 3 * (s[..., 3] ** 2 + s[..., 4] ** 2 + s[..., 5] ** 2))


def _use(parts, nod: K.Nodal, s) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Stress over strength at every node, in the two ways a printed part breaks: (along the layers or in any direction, between the layers, highest pull)."""
    T = _tensor(s)
    pull = np.linalg.eigvalsh(T)[:, 2]
    a, c = np.zeros(len(s)), np.zeros(len(s))
    vm = _mises(s)
    for b, p in enumerate(parts):
        k, q = nod.body == b, p.mat
        if _layers(q):
            t = T[k] @ p.up
            sn = t @ p.up
            shear2 = np.maximum((t ** 2).sum(1) - sn ** 2, 0)
            a[k], c[k] = vm[k] / q["yield_xy_mpa"], np.sqrt(np.maximum(sn, 0) ** 2 + 3 * shear2) / q["yield_mpa"]
        else:
            a[k] = vm[k] / float(q["yield_mpa"])
            if q.get("tensile_mpa") and q["tensile_mpa"] < q["yield_mpa"]:                                  # concrete: strong when pressed, weak when pulled
                a[k] = np.maximum(a[k], pull[k] / q["tensile_mpa"])
    return a, c, pull


def _solve(work, m, parts, holds, loads, before) -> dict:
    patches = {e["name"]: K.pick(m, e["on"], e["name"]) for e in holds + loads if "on" in e}
    lump = K.neighbours(m, parts)
    rows = {e["name"]: _rows(m, patches[e["name"]], e) for e in holds}
    F, ride = _loads(m, parts, loads, patches)
    total = sum(F.values()) if F else np.zeros((len(m.nodes), 3))
    notes: list[str] = []
    rests = [e["name"] for e in holds if e.get("how") == "rests" and e.get("move_mm") is None]
    off = {k: _start_off(m, patches[k], before, k) for k in rests}
    held = None
    stay = {k: np.zeros(0, int) for k in rests}
    for turn in range(40 if before is None else 10):
        live = {k: [(n[on], a[on], v[on]) for n, a, v in rs for on in [~np.isin(n, off[k]) if k in rests else np.ones(len(n), bool)] if on.any()] for k, rs in rows.items()}
        now = [q for rs in live.values() for q in rs]
        try:
            _stands(m, lump, now, parts)
        except ToolProblem as e:
            if turn == 0 and not any(len(o) for o in off.values()):
                raise
            raise ToolProblem(f"the load lifts the part off {' and '.join(rests)}: {e}") from None
        notes.clear()
        plain, tied = _settle(now, notes)
        held = np.unique(np.concatenate([r[0] for r in now]))
        with open(work / "static.inp", "w") as fh:
            _deck(fh, m, parts, plain, tied)
            K.node_set(fh, "HELD", held)
            fh.write("*STEP\n*STATIC\n" + _cload(total) + "*NODE PRINT,NSET=NALL\nU\n*NODE PRINT,NSET=HELD\nRF\n*EL PRINT,ELSET=EALL,GLOBAL=YES\nS\n*END STEP\n")
        r = K.ccx(work, "static")
        u = r["displacements"][-1][1]
        U = np.zeros((len(m.nodes), 3))
        u = u[u[:, 0] <= len(m.nodes)]
        U[u[:, 0].astype(int) - 1] = u[:, 1:4]
        if not np.isfinite(U).all() or np.abs(U).max() > 1e3 * m.size:
            raise ToolProblem("the part flies away: the holds do not stop it, or the material is far too soft")
        R = np.zeros((len(m.nodes), 3))
        q = r["forces"][-1][1]
        R[q[:, 0].astype(int) - 1] = q[:, 1:4]
        R[held] -= total[held]
        if not rests:
            break
        done = True
        for k in rests:
            off[k], stay[k], ok = _lift(m, patches[k], rows[k], U, R, off[k], stay[k], 0.03 if before is None else 0.06)
            done &= ok
        if done:
            break
    else:
        notes.append(f"it is not settled which part of {' and '.join(rests)} lifts off: read the reactions and the stress near it with care")
    q = r["stresses"][-1][1]
    ip = np.zeros((len(m.tets), 4, 6))
    ip[q[:, 0].astype(int) - 1, q[:, 1].astype(int) - 1] = q[:, 2:8]
    nod = K.Nodal(m)
    corner = K.to_corners(ip)
    s = nod.mean(corner)
    vm = _mises(s)
    a, c, pull = _use(parts, nod, s)
    zone, radius, sharp = _zones(m, parts, patches, holds)
    clear = ~zone[nod.node]
    if clear.sum() < 0.02 * len(clear):
        clear[:] = True
        notes.append("the part is so small or so close to its holds that every place is near a sharp edge: max_mpa includes the edges")
    use = np.maximum(a, c)
    top = np.flatnonzero(clear)[vm[clear].argmax()]
    worst = np.flatnonzero(clear)[use[clear].argmax()]
    err = np.abs(_mises(corner - s[nod.of[:, :4]])).max(1) / max(vm[top], 1e-30)
    return dict(patches=patches, share=_share(live, R), U=U, R=R, F=F, total=total, held=held, nod=nod, s=s, vm=vm, along=a, across=c, pull=pull, clear=clear, top=top, worst=worst, sharp=sharp, zone=zone, notes=notes, off=off,
                max_mpa=float(vm[top]), safety=float(1 / max(use[worst], 1e-30)), err=err, least=0.6 * np.where(np.isfinite(radius[m.tets[:, :4]]).any(1), np.min(radius[m.tets[:, :4]], axis=1), 0.0), m=m)


def _share(live, R) -> dict[str, np.ndarray]:
    """What each hold gives of the reactions at the nodes. A node on the edge between two holds is split by the directions that each of them holds."""
    names = [k for k, rs in live.items() for _ in rs]
    node = np.concatenate([q[0] for rs in live.values() for q in rs]) if names else np.zeros(0, int)
    a = np.vstack([q[1] for rs in live.values() for q in rs]) if names else np.zeros((0, 3))
    who = np.concatenate([np.full(len(q[0]), i) for i, k in enumerate(live) for q in live[k]]) if names else np.zeros(0, int)
    out = {k: np.zeros_like(R) for k in live}
    keys, o = list(live), np.argsort(node, kind="stable")
    node, a, who = node[o], a[o], who[o]
    start = np.r_[0, np.flatnonzero(np.diff(node)) + 1, len(node)]
    for s, e in zip(start[:-1], start[1:]):
        n = node[s]
        if (who[s:e] == who[s]).all():
            out[keys[who[s]]][n] = R[n]
        else:
            f = np.linalg.pinv(a[s:e].T, rcond=1e-6) @ R[n]
            for w, d, x in zip(who[s:e], a[s:e], f):
                out[keys[w]][n] += x * d
    return out


def _start_off(m, p, before, k):
    """Which nodes start lifted: those nearest to a lifted node of the mesh before."""
    n = p.nodes(m)
    if before is None or k not in before["off"] or not len(before["off"][k]):
        return np.zeros(0, int)
    from scipy.spatial import cKDTree
    old = before["patches"][k].nodes(before["m"])
    lifted = np.isin(old, before["off"][k])
    return n[lifted[cKDTree(before["m"].nodes[old]).query(m.nodes[n])[1]]]


def _lift(m, p, rows, U, R, off, stay, slack):
    """The nodes of a face that rests: off where the wall would have to pull, on again where the part would go into it. -> (nodes that are off, those that came back, settled).
    The forces at the nodes are turned into a pressure first: at the corners of a quadratic triangle an even pressure gives no force at all, so their sign says nothing."""
    from scipy.sparse import coo_matrix, identity
    from scipy.sparse.linalg import spsolve
    from scipy.spatial import cKDTree
    n = p.nodes(m)
    normal = np.zeros((len(m.nodes), 3))
    for k, d, _ in rows:
        normal[k] = d
    at = np.full(len(m.nodes), -1); at[n] = np.arange(len(n))
    A = coo_matrix((len(n), len(n))).tocsr()
    for t, N, x, _, dA in K.points_of(m, p):
        e = np.einsum("qa,qb,kq->kab", N, N, dA)
        i, j = np.repeat(at[t][:, :, None], 6, 2), np.repeat(at[t][:, None, :], 6, 1)
        ok = (i >= 0) & (j >= 0)
        A = A + coo_matrix((e[ok], (i[ok], j[ok])), shape=A.shape).tocsr()
    push = spsolve((A + 1e-9 * A.diagonal().mean() * identity(len(n))).tocsc(), -(R[n] * normal[n]).sum(1))  # MPa; the wall pushes against the outward normal
    gap, was, area = -(U[n] * normal[n]).sum(1), np.isin(n, off), np.asarray(np.abs(A).sum(1)).ravel()        # gap more than 0: it has come away
    pulls, dips = ~was & (push < 0), was & (gap < 0)
    good = (area * np.maximum(push, 0)).sum()
    settled = (area * np.maximum(-push, 0))[~was].sum() < slack * good and -gap[dips].min(initial=0) < 0.01 * np.abs(U).max()
    x = m.nodes[n]
    stay = np.union1d(stay, n[dips])                                                                        # what came back once only leaves again when the wall pulls at it
    more = np.zeros(len(n), bool)
    if pulls.any():                                                                                         # the edge of the contact moves one row at a time: take the next rows with it when they carry little
        more = ~was & (push < 0.3 * np.quantile(push[~was], 0.95)) & (cKDTree(x[pulls]).query(x)[0] < 3.5 * math.sqrt(area.mean())) & ~np.isin(n, stay)
    return n[(was | pulls | more) & ~dips], stay, bool(settled)


# ------------------------------------------------------------------ corners
def _zones(m, parts, patches, holds):
    """The nodes that lie too near a line where the stress has no limit: sharp inner corners, the rim of a held face, the edge of a joint between two materials.
    Returns (mask of nodes, the radius that applies at each node or inf, points on sharp inner corners)."""
    t = m.tri
    pairs = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    mids = np.concatenate([t[:, 3], t[:, 4], t[:, 5]])
    who = np.tile(np.arange(len(t)), 3)
    outer = ~m.inner[who]
    nrm = K.side_normals(m).transpose(1, 0, 2).reshape(-1, 3)
    o = np.flatnonzero(outer)
    o = o[np.argsort(mids[o], kind="stable")]
    a, b = o[:-1], o[1:]
    same = mids[a] == mids[b]
    a, b = a[same], b[same]
    ta, tb = who[a], who[b]
    mid, end = m.nodes[mids[a]], m.nodes[pairs[a]]
    cosine = np.einsum("ij,ij->i", nrm[a], nrm[b])
    hollow = np.einsum("ij,ij->i", m.mid[tb] - mid, nrm[a]) > 0
    concave = hollow & (cosine < math.cos(math.radians(20))) & (m.tag[ta] != m.tag[tb])
    pick = concave.copy()
    for e in holds:
        p = patches[e["name"]]
        if e.get("how") == "slide":
            soft = ~hollow & (cosine < math.cos(math.radians(80)))
        else:
            soft = np.zeros(len(a), bool)
        full = np.isin(t, p.nodes(m)).all(1)
        rim = full[ta] != full[tb]
        pick |= rim & ~soft
    joint = m.inner & np.array([_unlike(parts, a_, b_) for a_, b_ in zip(m.body[m.tet_of], m.body[m.tet_2])])
    pick |= np.isin(mids[a], mids[joint[who]])
    zone, radius = np.zeros(len(m.nodes), bool), np.full(len(m.nodes), np.inf)
    if not pick.any():
        return zone, radius, np.zeros((0, 3))
    i = np.flatnonzero(pick)
    wall = np.minimum(_depth(m, ta[i]), _depth(m, tb[i]))
    r = CORNER * np.minimum(wall, m.wall)
    from scipy.spatial import cKDTree
    pts, rad = [], []
    for k, q in zip(i, r):
        n = int(min(max(math.ceil(2 * np.linalg.norm(end[k][1] - end[k][0]) / max(q, 1e-9)), 2), 12))
        s = np.linspace(0, 1, n + 1)[:, None]
        pts.append((2 * (s - 0.5) * (s - 1)) * end[k][0] + (4 * s * (1 - s)) * mid[k] + (2 * s * (s - 0.5)) * end[k][1])
        rad.append(np.full(n + 1, q))
    pts, rad = np.vstack(pts), np.concatenate(rad)
    for q, near in zip(rad, cKDTree(m.nodes).query_ball_point(pts, rad * (1 + 1e-9))):
        radius[near] = np.minimum(radius[near], q)
    zone = np.isfinite(radius)
    return zone, radius, mid[concave]


def _unlike(parts, a, b) -> bool:
    return a != b and (parts[a].mat.get("E_mpa"), _layers(parts[a].mat)) != (parts[b].mat.get("E_mpa"), _layers(parts[b].mat))


def _depth(m, tris) -> np.ndarray:
    """How thick the part is behind each of these surface triangles: a ray straight in, until it comes out."""
    out = np.nonzero(~m.inner)[0]
    v = m.nodes[m.tri[out][:, :3]]
    e1, e2 = v[:, 1] - v[:, 0], v[:, 2] - v[:, 0]
    u, back = np.unique(tris, return_inverse=True)
    d = np.full(len(u), np.inf)
    for k, i in enumerate(u):
        o, w = m.mid[i], -m.n[i]
        p = np.cross(w, e2)
        det = np.einsum("ij,ij->i", e1, p)
        det = np.where(np.abs(det) > 1e-12, det, np.inf)
        s = o - v[:, 0]
        q = np.cross(s, e1)
        a, b, t = np.einsum("ij,ij->i", s, p) / det, (q @ w) / det, np.einsum("ij,ij->i", e2, q) / det
        hit = np.isfinite(det) & (a > -1e-6) & (b > -1e-6) & (a + b < 1 + 1e-6) & (t > 1e-4 * m.size)
        if hit.any():
            d[k] = t[hit].min()
    return d[back]


# ------------------------------------------------------------------ what comes out
def _report(work, m, parts, holds, loads, r, old, line, probes, warn) -> dict:
    nod, s, vm, U, R = r["nod"], r["s"], r["vm"], r["U"], r["R"]
    xyz = lambda k: tuple(round(float(v), 4) + 0.0 for v in m.nodes[k])
    size = np.linalg.norm(U, axis=1)
    big, small = int(size.argmax()), float(np.linalg.norm(old["U"], axis=1).max())
    warn += r["notes"]
    printed = [b for b in range(len(parts)) if _layers(parts[b].mat)]
    near = int(vm.argmax())
    out = dict(max_mpa=r["max_mpa"], where_mpa=xyz(nod.node[r["top"]]), safety=r["safety"], where_safety=xyz(nod.node[r["worst"]]))
    if printed:
        k = r["clear"] & np.isin(nod.body, printed)
        out |= dict(safety_along=float(1 / max(r["along"][k].max(), 1e-30)), safety_across=float(1 / max(r["across"][k].max(), 1e-30))) if k.any() else {}
    out |= dict(max_mm=float(size[big]), where_mm=xyz(big), corner_mpa=float(vm[near]), where_corner=xyz(nod.node[near]))
    out["load_mm"] = {}
    for e in loads:
        if e["name"] in r["patches"]:
            a, q = np.zeros(3), 0.0
            for t, N, x, n, dA in K.points_of(m, r["patches"][e["name"]]):
                a += np.einsum("kq,qa,kai->i", dA, N, U[t]); q += dA.sum()
            out["load_mm"][e["name"]] = tuple(float(v) for v in a / q)
    react, mom = {}, {}
    for e in holds:
        p, f = r["patches"][e["name"]], r["share"][e["name"]]
        react[e["name"]] = tuple(float(v) for v in f.sum(0))
        mom[e["name"]] = tuple(float(v) for v in np.cross(m.nodes - K.centre_of(m, p)[0], f).sum(0))
    tot = r["total"].sum(0)
    both = r["total"] + R                                                                                   # loads and reactions together: no push and no turn may be left over
    scale = max(np.linalg.norm(r["total"], axis=1).sum(), np.linalg.norm(R, axis=1).sum(), 1e-30)
    rest = max(np.linalg.norm(both.sum(0)), np.linalg.norm(np.cross(m.nodes - m.nodes.mean(0), both).sum(0)) / m.size)
    out |= dict(reactions=react, moments_nmm=mom, total_load_n=tuple(float(v) for v in tot), balance_pct=100 * float(rest / scale))
    out |= dict(move_change_pct=100 * abs(small / max(size[big], 1e-30) - 1), mass_g=_mass(m, parts, loads))
    out["parts"] = {}
    for b, p in enumerate(parts):
        k = np.flatnonzero((nod.body == b) & r["clear"])
        if not len(k):
            k = np.flatnonzero(nod.body == b)
        if not len(k):
            continue
        i, j, use = k[vm[k].argmax()], k[r["across"][k].argmax()], np.maximum(r["along"][k], r["across"][k]).max()
        q = dict(max_mpa=float(vm[i]), where_mpa=xyz(nod.node[i]), safety=float(1 / max(use, 1e-30)))
        if _layers(p.mat):
            q["limit"] = f"{'between' if r['across'][k].max() > r['along'][k].max() else 'along'} the layers: {p.mat['yield_xy_mpa']:g} MPa along, {p.mat['yield_mpa']:g} MPa across"
            q["between_layers_mpa"], q["where_between_layers"] = float(r["across"][j] * p.mat["yield_mpa"]), xyz(nod.node[j])
        else:
            q["limit"] = f"{p.mat['yield_mpa']:g} MPa"
        out["parts"][p.name] = q
    out["picked"] = {e["name"]: r["patches"][e["name"]].about for e in holds + loads if e["name"] in r["patches"]}
    _doubts(m, parts, holds, r, out, near, warn)
    if line is not None:
        d, x = K.along(line)
        f = K.Finder(m)
        got = [f.weights(p) for p in x]
        if not any(got):
            raise ToolProblem(f"line: no point between {K.say_xyz(x[0])} and {K.say_xyz(x[-1])} lies in the part")
        out["line"] = dict(mm=d.tolist(), mpa=[None if g is None else float(_mises(g[1] @ s[nod.of[g[0]]])) for g in got],
                           move_mm=[None if g is None else float(np.linalg.norm(g[1] @ U[m.tets[g[0]]])) for g in got])
    if probes:
        f = K.Finder(m)
        out["probes"] = {}
        for k, p in probes.items():
            g = f.weights(K.vector(p, f"probe '{k}'"))
            if g is None:
                raise ToolProblem(f"probe '{k}' at {K.say_xyz(p)} lies outside the part")
            out["probes"][k] = dict(mpa=float(_mises(g[1] @ s[nod.of[g[0]]])), move_mm=tuple(float(v) for v in g[1] @ U[m.tets[g[0]]]))
    out["files"] = {"stress.glb": K.write_glb(work / "stress.glb", m, nod, vm, 0.0, r["max_mpa"]),
                    "stress.vtu": K.write_vtu(work / "stress.vtu", m, nod, dict(von_mises_mpa=vm, move_mm=U[nod.node], stress_xx_yy_zz_xy_xz_yz=s, highest_pull_mpa=r["pull"], share_of_strength=np.maximum(r["along"], r["across"]),
                                                                                  share_between_layers=r["across"], near_a_corner=(~r["clear"]).astype(float)))}
    return out


def _doubts(m, parts, holds, r, out, near, warn) -> None:
    if out["balance_pct"] > 1:
        warn.append(f"the reactions differ from the loads by {out['balance_pct']:.1f} %: do not trust this result")
    if out["safety"] < 1:
        warn.append("it goes past its strength. The calculation is elastic: a real metal part bends and stays bent, a printed or brittle one breaks")
    x, top = m.nodes[r["nod"].node[near]], out["corner_mpa"]
    if top > 1.3 * out["max_mpa"] and len(r["sharp"]) and np.linalg.norm(r["sharp"] - x, axis=1).min() < CORNER * m.wall:
        warn.append(f"the highest stress is in a sharp inner corner near {K.say_xyz(x)}: {top:.3g} MPa in this mesh, more in a finer one. Put a fillet there, above all if the part is printed, brittle or loaded many times")
    soft = min(float(p.mat["E_mpa"]) for p in parts)
    if out["max_mpa"] / soft > 0.05 or out["max_mm"] > 0.1 * m.size:
        warn.append(f"it moves {out['max_mm']:.3g} mm and the calculation assumes small movements: the true shape and stress will differ")
    for p in parts:
        if float(p.mat.get("nu", 0.3)) > 0.48:
            warn.append(f"'{p.name}' hardly changes its volume (Poisson's ratio {p.mat['nu']}), like rubber: treat its stress and movement as rough")
        if p.mat.get("id") in ("softwood", "plywood"):
            warn.append(f"'{p.name}' counts as equally strong in all directions; wood is much weaker across the grain")


# ------------------------------------------------------------------ frequencies and buckling
def _modes(work, m, parts, holds, loads, n) -> dict:
    if not 1 <= n <= 30:
        raise ToolProblem("modes is a number from 1 to 30")
    _density(m, parts)
    patches = {e["name"]: K.pick(m, e["on"], e["name"]) for e in holds + loads if "on" in e}
    lump = K.neighbours(m, parts)
    rows = [q for e in holds for q in _rows(m, patches[e["name"]], {**e, "move_mm": None if e.get("move_mm") is None else [None if v is None else 0.0 for v in e["move_mm"]]})]
    free = not rows
    if rows:
        _stands(m, lump, rows, parts)
    elif len(np.unique(lump[m.tets[:, 0]])) > 1:
        raise ToolProblem("the parts do not touch each other, so they do not vibrate together")
    plain, tied = _settle(rows, []) if rows else ([], [])
    ride = _loads(m, parts, [e for e in loads if "mass_g" in e], patches)[1]
    extra, e0 = "", len(m.tets)
    for j, i in enumerate(np.flatnonzero(ride)):
        extra += f"*ELEMENT,TYPE=MASS,ELSET=P{j}\n{e0 + j + 1},{i + 1}\n*MASS,ELSET=P{j}\n{ride[i] / 1000:.8g}\n"
    ask = n + 6 if free else n
    with open(work / "modes.inp", "w") as fh:
        _deck(fh, m, parts, plain, tied, extra)
        fh.write(f"*STEP\n*FREQUENCY\n{ask}\n*NODE PRINT,NSET=NALL\nU\n*END STEP\n")
    r = K.ccx(work, "modes")
    t = r["text"]
    i = t.find("E I G E N V A L U E")
    rows_ = re.findall(r"^\s+(\d+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s*$", t[i:t.find("P A R T I C I P", i) if "P A R T I C I P" in t[i:] else None], re.M) if i >= 0 else []
    hz = [float(a[3]) for a in rows_]
    shapes = [x[1] for x in r.get("displacements", [])]
    if len(hz) < min(ask, 1) or len(shapes) < len(hz):
        raise ToolProblem("CalculiX found no natural frequencies")
    v = np.zeros(len(m.nodes))
    np.add.at(v, m.tets, np.repeat(np.abs(m.vol)[:, None] / 10, 10, 1))
    out = []
    for f, x in zip(hz, shapes):
        x = x[x[:, 0] <= len(m.nodes)]
        q = (x[:, 1:4] ** 2 * v[x[:, 0].astype(int) - 1, None]).sum(0)
        k = int(np.linalg.norm(x[:, 1:4], axis=1).argmax())
        out.append(dict(hz=f, **{c: round(float(w), 3) for c, w in zip("xyz", q / q.sum())}, most_at=tuple(round(float(y), 3) for y in m.nodes[int(x[k, 0]) - 1])))
    if free:
        out = [q for q in out if q["hz"] > 1e-3 * max(hz)][:n]
    return dict(hz=[q["hz"] for q in out], modes=out, picked={k: p.about for k, p in patches.items()}) if out else dict(hz=[], modes=[])


def _buckling(work, m, parts, holds, loads, warn) -> float | None:
    patches = {e["name"]: K.pick(m, e["on"], e["name"]) for e in holds + loads if "on" in e}
    if any(e.get("how") == "rests" for e in holds):
        warn.append("for buckling a face that rests counts as one that slides and cannot lift off")
    if any(e.get("move_mm") is not None and any(e["move_mm"]) for e in holds):
        raise ToolProblem("buckling=True works with forces and pressures: move_mm cannot be scaled")
    rows = [q for e in holds for q in _rows(m, patches[e["name"]], e)]
    plain, tied = _settle(rows, [])
    F = sum(_loads(m, parts, loads, patches)[0].values())
    with open(work / "buckle.inp", "w") as fh:
        _deck(fh, m, parts, plain, tied)
        fh.write("*STEP\n*BUCKLE\n4,0.001\n" + _cload(F) + "*END STEP\n")
    t = K.ccx(work, "buckle")["text"]
    i = t.find("B U C K L I N G")
    f = [float(b) for _, b in re.findall(r"^\s+(\d+)\s+(\S+)\s*$", t[i:], re.M)] if i >= 0 else []
    if not f:
        raise ToolProblem("CalculiX found no buckling factor")
    up = [x for x in f if x > 0]
    if not up:
        warn.append("it does not buckle under these loads: the four lowest factors are for loads the other way round")
        return None
    if min(up) < 3:
        warn.append(f"it buckles at {min(up):.2g} times the load. Real parts are never quite straight: keep this above 3")
    return min(up)


# ------------------------------------------------------------------ problems with a known answer
def cases(call) -> list[Case]:
    from build123d import Box, Cylinder, Pos
    pi, E, nu = math.pi, 210000.0, 0.3
    steel = dict(E_mpa=E, nu=nu, yield_mpa=275, density=7.85)
    out = []
    L, b, h, F = 200.0, 20.0, 40.0, 1000.0
    I, Iy = b * h ** 3 / 12, h * b ** 3 / 12
    r = call(Pos(L / 2, 0, 0) * Box(L, b, h), steel, hold=["-x"], load=[{"on": "+x", "force_n": (0, 0, -F)}], probes={"half way": (L / 2, 0, h / 2)}, modes=2)
    hz = lambda i: 1.8751 ** 2 / 2 / pi * math.sqrt(E * 1000 * i / (7.85e-6 * b * h * L ** 4))
    out += [Case("Cantilever: tip", -r["load_mm"]["load1"][2], F * L ** 3 / 3 / E / I + 1.2 * F * L / (E / 2 / (1 + nu) * b * h), 0.02, "F L³ / 3 E I + 6 F L / 5 G A, Timoshenko", "mm"),
            Case("Cantilever: bending stress half way", r["probes"]["half way"]["mpa"], F * L / 2 * h / 2 / I, 0.01, "M c / I", "MPa"),
            Case("Cantilever: highest stress, read a little way from the wall", r["max_mpa"], F * (L - CORNER * 2 * L * b * h / (2 * L * (b + h) + 2 * b * h)) * h / 2 / I, 0.04, "M c / I at that distance", "MPa"),
            Case("Cantilever: lowest natural frequency", r["hz"][0], hz(Iy), 0.01, "1.8751² / 2π · √(E I / ρ A L⁴), Blevins", "Hz")]
    W, d, t = 40.0, 8.0, 3.0
    r = call(Box(100, W, t) - Cylinder(d / 2, 10), steel, hold=["-x"], load=[{"on": "+x", "force_n": (F, 0, 0)}])
    q = 1 - d / W
    out.append(Case("Pulled plate with a hole", r["max_mpa"], (2 + 0.284 * q - 0.6 * q ** 2 + 1.32 * q ** 3) * F / (W - d) / t, 0.03, "Kt = 2.52 for d / W = 0.2, Heywood in Peterson's Stress Concentration Factors", "MPa"))
    ri, ro, p = 10.0, 20.0, 50.0
    ring = lambda t: (Cylinder(ro, t) - Cylinder(ri, t)) & Pos(50, 50, 0) * Box(100, 100, 20)
    flat = [{"on": s, "how": "slide"} for s in ("-x", "-y", "bottom")]
    r = call(ring(10), steel, hold=flat, load=[{"on": (ri * 0.7071, ri * 0.7071, 0), "pressure_mpa": p}])
    hoop = p * (ro ** 2 + ri ** 2) / (ro ** 2 - ri ** 2)
    out += [Case("Thick cylinder, pressure inside: stress at the bore", r["max_mpa"], math.sqrt(hoop ** 2 + p ** 2 + hoop * p), 0.02, "Lamé: hoop p (ro² + ri²) / (ro² - ri²), radial -p, open ends", "MPa"),
            Case("the same: the bore grows", r["load_mm"]["load1"][0] * pi / 2, p * ri / E * ((ro ** 2 + ri ** 2) / (ro ** 2 - ri ** 2) + nu), 0.02, "Lamé", "mm")]
    w = 2 * pi * 20000 / 60
    r = call(ring(2), steel, hold=flat, load=[{"spin_rpm": 20000, "axis": (0, 0, 1)}])
    out.append(Case("Spinning ring: stress at the bore", r["max_mpa"], 7.85e-9 * w ** 2 * (3 + nu) / 4 * (ro ** 2 + (1 - nu) / (3 + nu) * ri ** 2), 0.03, "ρ ω² (3 + ν) / 4 · (ro² + (1 - ν) ri² / (3 + ν)), Timoshenko and Goodier", "MPa"))
    a, s, q = 100.0, 2.0, 0.02
    r = call(Pos(a / 4, a / 4, 0) * Box(a / 2, a / 2, s), steel, hold=[{"on": "-x", "how": "slide"}, {"on": "-y", "how": "slide"}, {"on": "+x", "how": "yz"}, {"on": "+y", "how": "xz"}], load=[{"on": "top", "pressure_mpa": q}],
             probes={"middle": (0, 0, s / 2)})
    out += [Case("Square plate on its edges, even pressure: middle", r["max_mm"], 0.00406 * q * a ** 4 * 12 * (1 - nu ** 2) / E / s ** 3, 0.02, "0.00406 q a⁴ / D, Timoshenko, Theory of Plates and Shells, table 8", "mm"),
            Case("the same: stress in the middle", r["probes"]["middle"]["mpa"], 6 * 0.0479 * q * a ** 2 / s ** 2, 0.02, "6 · 0.0479 q a² / t²", "MPa")]
    r = call(Pos(0, 0, 100) * Box(10, 6, 200), steel, hold=["bottom"], load=[{"on": "top", "force_n": (0, 0, -100)}], buckling=True)
    out.append(Case("Column, foot held, head free: buckling", r["buckling"] * 100, pi ** 2 * E * 10 * 6 ** 3 / 12 / (4 * 200 ** 2), 0.01, "Euler: π² E I / 4 L²", "N"))
    pl = dict(E_mpa=1120, E_xy_mpa=1700, nu=0.36, yield_mpa=15, yield_xy_mpa=32, density=1.25)
    r = call(Pos(0, 0, 30) * Box(10, 10, 60), pl, hold=[{"on": s, "how": "slide"} for s in ("-x", "-y", "bottom")], load=[{"on": "top", "force_n": (0, 0, 500)}])
    out += [Case("Printed bar pulled across its layers: safety", r["safety"], 15 / 5, 0.01, "strength across the layers / (F / A)", ""),
            Case("the same: how far it stretches", r["load_mm"]["load1"][2], 5 / 1120 * 60, 0.01, "F L / E A with the stiffness across the layers", "mm")]
    r = call({"steel": (Pos(0, 0, 10) * Box(10, 10, 20), steel), "alu": (Pos(0, 0, 40) * Box(10, 10, 40), dict(E_mpa=70000, nu=0.3, yield_mpa=250))}, hold=[{"on": "bottom", "how": "slide"}, {"on": "-x", "how": "slide"}, {"on": "-y", "how": "slide"}],
             load=[{"on": "top", "force_n": (0, 0, 2000)}])
    out.append(Case("Steel and aluminium bar in one, pulled: end", r["load_mm"]["load1"][2], 20 * (20 / E + 40 / 70000), 0.01, "sum of F L / E A", "mm"))
    return out


TOOL = Tool(id="stress", title="Stress and stiffness of solid parts", field="mechanical", call=stress, engine="gmsh + CalculiX", licence="GPL-2.0-or-later", url="https://www.calculix.de", version=K.ccx_version, install=K.INSTALL, cases=cases,
            example='''from build123d import Box, Cylinder, Pos, Rot
arm = Pos(40, 0, 0) * Box(80, 20, 8) - Pos(70, 0, 0) * Cylinder(3, 8)
r = d.tools.stress(arm, "PETG", hold=["-x"], load=[{"on": {"hole": (70, 0, 0)}, "bearing_n": (0, 20, 0)}, {"on": (30, 0, 4), "force_n": (0, 0, -30)}], up=(0, 0, 1))
d.check("arm.strength", "Safety of the arm", r.safety, at_least=5, how=f"finite elements, worst place {r.where_safety}; a load that stays on PETG needs 5")
d.check("arm.sag", "The arm sags", r.max_mm, at_most=1.0, unit="mm", how="finite elements")''',
            limits="Elastic, small movements, steady loads. No contact between parts (they are bonded or apart), no screw threads, creep, fatigue or heat stress. A printed part counts as filled solid: with less infill it is weaker.")
