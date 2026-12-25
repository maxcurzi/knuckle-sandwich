"""Beams, trusses and frames in 3D, with PyNite."""
from __future__ import annotations

import math
from pathlib import Path

from . import Case, Tool, ToolProblem, package_version


def section(shape: str, *dims: float) -> dict:
    """Properties of a cross-section in mm. shape: "rect" (width, height), "tube" (outer, wall), "round" (diameter), "box" (width, height, wall), "angle" (leg, wall).
    The height lies along the bar's local y, which points up for a bar that is not vertical."""
    pi = math.pi
    if shape == "rect":
        b, h = dims
        a, c = max(b, h), min(b, h)
        return dict(A=b * h, Iz=b * h ** 3 / 12, Iy=h * b ** 3 / 12, J=a * c ** 3 * (1 / 3 - 0.21 * c / a * (1 - c ** 4 / (12 * a ** 4))), cy=h / 2, cz=b / 2)
    if shape == "round":
        (d,) = dims
        return dict(A=pi * d ** 2 / 4, Iz=pi * d ** 4 / 64, Iy=pi * d ** 4 / 64, J=pi * d ** 4 / 32, cy=d / 2, cz=d / 2)
    if shape == "tube":
        d, t = dims
        i = d - 2 * t
        k = pi * (d ** 4 - i ** 4) / 64
        return dict(A=pi * (d ** 2 - i ** 2) / 4, Iz=k, Iy=k, J=2 * k, cy=d / 2, cz=d / 2)
    if shape == "box":
        b, h, t = dims
        bi, hi = b - 2 * t, h - 2 * t
        am = (b - t) * (h - t)
        return dict(A=b * h - bi * hi, Iz=(b * h ** 3 - bi * hi ** 3) / 12, Iy=(h * b ** 3 - hi * bi ** 3) / 12, J=2 * t * am ** 2 / (b + h - 2 * t), cy=h / 2, cz=b / 2)
    raise ToolProblem(f"no section '{shape}': use rect, round, tube or box, or give A, Iy, Iz, J, cy and cz yourself")


def frame(work: Path, nodes: dict, bars: list, fixed: dict, loads: list, second_order: bool = False) -> dict:
    """Forces, stresses and deflections of anything made of straight bars. Millimetres, newtons, MPa. z points up.

    nodes:  {"a": (x, y, z), ...}
    bars:   [{"id", "from", "to", "E": MPa, "yield": MPa, "nu": 0.3, "density": g/cm3 for its own weight or leave out,
              "section": ("rect", width, height) | ("round", d) | ("tube", d, wall) | ("box", width, height, wall) | {"A", "Iy", "Iz", "J", "cy", "cz"},
              "pinned": True for a truss bar that carries no bending at its ends}, ...]
    fixed:  {"a": "fixed" | "pinned" | "xyz" letters of the directions that are held, plus "XYZ" for rotations}
    loads:  [{"node": "b", "f": (fx, fy, fz) N, "m": (mx, my, mz) Nmm} | {"bar": id, "w": (wx, wy, wz) N/mm along its whole length} | {"bar": id, "at": mm from its start, "f": (fx, fy, fz)}]
    second_order: include the extra bending from the load moving with the deflection (slender columns).

    Returns max_mm (largest movement of a joint or along a bar) with `where`, max_mpa (axial plus bending at the outer fibre) with `worst_bar`, use (stress over yield),
    buckling (smallest Euler factor of any bar in compression, ends taken as pinned; under 3 is too close), reactions {node: (fx, fy, fz)}, bars {id: {axial_n, moment_nmm, mpa, mm, use, buckling}}.
    """
    from Pynite import FEModel3D
    m = FEModel3D()
    for n, p in nodes.items():
        m.add_node(n, *(float(x) for x in p))
    info = {}
    for i, b in enumerate(bars):
        k = str(b.get("id", f"bar{i + 1}"))
        s = b["section"] if isinstance(b["section"], dict) else section(*b["section"])
        E, nu = float(b["E"]), float(b.get("nu", 0.3))
        a, c = nodes[b["from"]], nodes[b["to"]]
        L = math.dist(a, c)
        if L <= 0:
            raise ToolProblem(f"bar '{k}' has no length")
        m.add_material(k, E, E / 2 / (1 + nu), nu, 1e-12)
        m.add_section(k, s["A"], s["Iy"], s["Iz"], s["J"])
        # PyNite takes y as up; a rotation keeps the section's height upright for a frame drawn with z up
        m.add_member(k, b["from"], b["to"], k, k, rotation=_upright(a, c))
        if b.get("pinned"):
            m.def_releases(k, Ryi=True, Rzi=True, Ryj=True, Rzj=True)
        if b.get("density"):
            m.add_member_dist_load(k, "FZ", *[-s["A"] * b["density"] * 1e-6 * 9.81] * 2)
        info[k] = (s, E, L, b)
    hold = {"fixed": "xyzXYZ", "pinned": "xyz"}
    stiff = {n for b in bars if not b.get("pinned") for n in (b["from"], b["to"])}            # a joint of truss bars only has nothing that turns: hold its rotations
    for n in nodes:
        if n not in fixed and n not in stiff:
            m.def_support(n, False, False, False, True, True, True)
    for n, how in fixed.items():
        h = hold.get(how, how) + ("" if n in stiff else "XYZ")
        m.def_support(n, *(c in h for c in "xyzXYZ"))
    for q in loads:
        if "node" in q:
            for d, v in zip(("FX", "FY", "FZ"), q.get("f", (0, 0, 0))):
                if v:
                    m.add_node_load(q["node"], d, float(v))
            for d, v in zip(("MX", "MY", "MZ"), q.get("m", (0, 0, 0))):
                if v:
                    m.add_node_load(q["node"], d, float(v))
        elif "w" in q:
            for d, v in zip(("FX", "FY", "FZ"), q["w"]):
                if v:
                    m.add_member_dist_load(q["bar"], d, float(v), float(v))
        else:
            for d, v in zip(("FX", "FY", "FZ"), q["f"]):
                if v:
                    m.add_member_pt_load(q["bar"], d, float(v), float(q["at"]))
    try:
        m.analyze_PDelta() if second_order else m.analyze(check_stability=True)
    except Exception as e:
        raise ToolProblem(f"the frame does not stand: {e}. Look for a joint that nothing holds, or a truss with a missing diagonal") from None
    combo = "Combo 1"
    out, worst, far, where, buck = {}, ("", 0.0, 0.0), 0.0, "", math.inf
    for k, (s, E, L, b) in info.items():
        x = m.members[k]
        n = 40
        N = x.axial_array(n, combo)[1]
        My, Mz = x.moment_array("My", n, combo)[1], x.moment_array("Mz", n, combo)[1]
        mpa = float(max(abs(N) / s["A"] + abs(My) * s["cz"] / s["Iy"] + abs(Mz) * s["cy"] / s["Iz"]))
        move = [x.deflection_array(d, n, combo)[1] for d in ("dx", "dy", "dz")]
        mm = float(max((move[0] ** 2 + move[1] ** 2 + move[2] ** 2) ** 0.5))
        press = float(max(N.max(), 0.0))                                                      # PyNite counts compression as positive
        pcr = math.pi ** 2 * E * min(s["Iy"], s["Iz"]) / L ** 2
        f = pcr / press if press > 1e-9 else math.inf
        use = mpa / float(b["yield"]) if b.get("yield") else None
        out[k] = dict(axial_n=float(-N[abs(N).argmax()]), moment_nmm=float(max(abs(My).max(), abs(Mz).max())), mpa=mpa, mm=mm, use=use, buckling=None if math.isinf(f) else f)
        if (use if use is not None else mpa) > worst[2]:
            worst = (k, mpa, use if use is not None else mpa)
        if mm > far:
            far, where = mm, k
        buck = min(buck, f)
    react = {n: tuple(float(getattr(m.nodes[n], f"Rxn{d}")[combo]) for d in ("FX", "FY", "FZ")) for n in fixed}
    warn = ["a bar in compression is close to buckling"] if buck < 3 else []
    return dict(max_mm=far, where=where, max_mpa=worst[1], worst_bar=worst[0], use=out[worst[0]]["use"] if worst[0] else 0.0, buckling=None if math.isinf(buck) else buck, reactions=react, bars=out, warnings=warn)


def _upright(a, c) -> float:
    """Angle that turns PyNite's local y (global Y up) to where the section's height should point (global Z up)."""
    import numpy as np
    x = np.array(c, float) - np.array(a, float)
    x /= np.linalg.norm(x)
    if abs(x[1]) > 0.999999:                                                                  # along global Y: PyNite's local y is then -X or X
        y0 = np.array([-1.0, 0, 0]) if x[1] > 0 else np.array([1.0, 0, 0])
    else:
        z0 = np.cross(x, [0, 1.0, 0]); z0 /= np.linalg.norm(z0)
        y0 = np.cross(z0, x)
    if abs(x[2]) > 0.999999:                                                                  # a vertical bar has no up: leave it
        return 0.0
    want = np.array([0, 0, 1.0]) - x[2] * x
    want /= np.linalg.norm(want)
    return float(np.degrees(np.arctan2(np.dot(np.cross(y0, want), x), np.dot(y0, want))))


def cases(call) -> list[Case]:
    E, b, h, L, F = 210000.0, 20.0, 40.0, 1000.0, 500.0
    Iz, Iy = b * h ** 3 / 12, h * b ** 3 / 12
    bar = dict(id="b", E=E, section=("rect", b, h), **{"yield": 275})
    r = call({"a": (0, 0, 0), "c": (L, 0, 0)}, [{**bar, "from": "a", "to": "c"}], {"a": "fixed"}, [{"node": "c", "f": (0, 0, -F)}])
    y = call({"a": (0, 0, 0), "c": (0, L, 0)}, [{**bar, "from": "a", "to": "c"}], {"a": "fixed"}, [{"node": "c", "f": (0, 0, -F)}])
    side = call({"a": (0, 0, 0), "c": (L, 0, 0)}, [{**bar, "from": "a", "to": "c"}], {"a": "fixed"}, [{"node": "c", "f": (0, F, 0)}])
    w = 2.0
    ss = call({"a": (0, 0, 0), "c": (L, 0, 0)}, [{**bar, "from": "a", "to": "c"}], {"a": "xyzX", "c": "yz"}, [{"bar": "b", "w": (0, 0, -w)}])
    P = 1000.0
    rod = dict(E=E, section=("round", 10), pinned=True)
    t = call({"a": (0, 0, 0), "c": (1000, 0, 0), "t": (500, 0, 500)}, [{**rod, "id": "l", "from": "a", "to": "t"}, {**rod, "id": "r", "from": "c", "to": "t"}, {**rod, "id": "tie", "from": "a", "to": "c"}],
             {"a": "pinned", "c": "yz", "t": "y"}, [{"node": "t", "f": (0, 0, -P)}])
    return [Case("Cantilever along x, load down: tip", r["max_mm"], F * L ** 3 / 3 / E / Iz, 0.01, "F L³ / 3 E I", "mm"), Case("the same: stress at the wall", r["max_mpa"], F * L * (h / 2) / Iz, 0.01, "M c / I", "MPa"),
            Case("Cantilever along y, load down: tip", y["max_mm"], F * L ** 3 / 3 / E / Iz, 0.01, "the section stays upright whichever way the bar runs", "mm"),
            Case("Cantilever, load sideways: tip", side["max_mm"], F * L ** 3 / 3 / E / Iy, 0.01, "F L³ / 3 E I about the weak axis", "mm"),
            Case("Beam on two supports, spread load: middle", ss["max_mm"], 5 * w * L ** 4 / 384 / E / Iz, 0.01, "5 w L⁴ / 384 E I", "mm"),
            Case("Triangle truss: force in the legs", t["bars"]["l"]["axial_n"], -P / math.sqrt(2), 0.01, "equilibrium of the top joint, compression is negative", "N"),
            Case("Triangle truss: force in the tie", t["bars"]["tie"]["axial_n"], P / 2, 0.01, "equilibrium of the foot, tension is positive", "N"),
            Case("Triangle truss: Euler factor of a leg", t["buckling"], math.pi ** 2 * E * math.pi * 10 ** 4 / 64 / 500000 / (P / math.sqrt(2)), 0.01, "π² E I / L²", "")]


TOOL = Tool(id="frame", title="Beams, trusses and frames", field="mechanical", call=frame, engine="PyNite", licence="MIT", url="https://github.com/JWock82/Pynite", version=lambda: package_version("PyniteFEA"),
            install="uv add PyniteFEA", fast=True, cases=cases,
            example='''r = d.tools.frame({"wall": (0, 0, 0), "tip": (300, 0, 0)}, [{"id": "arm", "from": "wall", "to": "tip", "E": 210000, "yield": 275, "section": ("tube", 20, 2)}],
                  {"wall": "fixed"}, [{"node": "tip", "f": (0, 0, -100)}])
d.check("arm.sag", "The arm sags at its tip", r.max_mm, at_most=2, unit="mm", how="frame analysis with PyNite")''',
            limits="Straight bars, small deflections, joints that are either rigid or free. No welds, bolts or local dents.")
