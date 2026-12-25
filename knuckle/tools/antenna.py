"""Wire antennas with NEC-2: impedance, gain, pattern and bandwidth."""
from __future__ import annotations

import math
import re
from pathlib import Path

from . import Case, Tool, ToolProblem, command, first_version, run

C_MM = 299792.458                                         # speed of light in mm MHz
METAL = {"perfect": 0.0, "copper": 5.8e7, "aluminium": 3.5e7, "aluminum": 3.5e7, "brass": 1.5e7, "bronze": 1.0e7, "steel": 7e6, "stainless": 1.4e6}
SOIL = {"average": (13.0, 0.005), "good": (20.0, 0.03), "poor": (5.0, 0.001), "sea": (81.0, 5.0), "fresh water": (80.0, 0.001), "city": (5.0, 0.001)}
MAX_SEGMENTS = 1500
# Viezbicke, NBS Technical Note 688 (1976), table 1: reflector, directors, spacing of the directors, all in wavelengths; reflector 0.2 behind the driven element; elements 0.0085 thick
NBS = {3: (0.482, (0.442,), 0.20), 5: (0.482, (0.428, 0.424, 0.428), 0.20), 6: (0.482, (0.428, 0.420, 0.420, 0.428), 0.25),
       12: (0.482, (0.432, 0.415, 0.407, 0.398, 0.390, 0.390, 0.390, 0.390, 0.398, 0.407), 0.20)}


# ------------------------------------------------------------------ the usual antennas, as wires
def _take(a: dict, known: dict) -> dict:
    """The arguments of a builder with its defaults, or an error that lists what it takes."""
    extra = set(a) - set(known) - {"kind"}
    if extra:
        raise ToolProblem(f"a {a['kind']} has no '{', '.join(sorted(extra))}'. It takes {', '.join(known)}")
    out = {}
    for k, v in known.items():
        x = a.get(k, v)
        if x is None and v is None:
            raise ToolProblem(f"a {a['kind']} needs {k}")
        out[k] = x
        if k.endswith("_mm") and not isinstance(x, (list, tuple)) and k != "height_mm" and not float(x) >= 0:
            raise ToolProblem(f"{k} has to be positive, got {x}")
    return out


def reactance(length: float, wire: float) -> float:
    """Reactance in ohm at the middle of a straight thin wire, both in wavelengths (Balanis, Antenna Theory, eq. 8-60b and 8-61b)."""
    from scipy.special import sici
    k, a = 2 * math.pi, wire / 2
    s1, c1 = sici(k * length)
    s2, c2 = sici(2 * k * length)
    _, ca = sici(2 * k * a * a / length)
    x = 30 * (2 * s1 + math.cos(k * length) * (2 * s1 - s2) - math.sin(k * length) * (2 * c1 - c2 - ca))
    return x / math.sin(k * length / 2) ** 2


def _same_reactance(length: float, was: float, now: float) -> float:
    """The length that keeps the reactance of a parasitic element when its thickness changes."""
    from scipy.optimize import brentq
    want = reactance(length, was)
    return brentq(lambda l: reactance(l, now) - want, 0.36, 0.56)


def build(a: dict, lam: float, grounded: bool, plate: bool = False) -> tuple[list[dict], object, dict]:
    """-> (wires, feed, the dimensions that were used)"""
    kind = str(a.get("kind", "")).lower()
    low = 0.5 * lam if grounded else 0.0
    W = []

    def wire(name, p, q, d, **k):
        W.append({"id": name, "from": tuple(map(float, p)), "to": tuple(map(float, q)), "wire_mm": float(d), **k})
    if kind == "dipole":
        g = _take(a, dict(length_mm=0.475 * lam, wire_mm=2.0, height_mm=low, along="x", droop_deg=0.0, folded_mm=0.0))
        h, L, z = g["length_mm"] / 2, g["length_mm"], g["height_mm"]
        if g["along"] not in ("x", "z"):
            raise ToolProblem("along is 'x' for a horizontal dipole or 'z' for an upright one")
        if g["along"] == "z":
            p = lambda u, v=0.0: (v, 0, z + u)
        else:
            t = math.radians(g["droop_deg"])
            p = lambda u, v=0.0: (u * math.cos(t), 0, z - abs(u) * math.sin(t) + v)
        if g["folded_mm"]:
            if g["droop_deg"]:
                raise ToolProblem("a folded dipole is straight here: leave droop_deg out")
            s = g["folded_mm"]
            wire("driven", p(-h), p(h), g["wire_mm"]); wire("back", p(-h, s), p(h, s), g["wire_mm"])
            wire("end1", p(-h), p(-h, s), g["wire_mm"]); wire("end2", p(h), p(h, s), g["wire_mm"])
        elif g["droop_deg"]:
            gap = L / 40                                                                      # a short straight piece in the middle carries the feed
            wire("driven", p(-gap / 2), (gap / 2 * math.cos(t), 0, p(gap / 2)[2]), g["wire_mm"])
            wire("left", p(-gap / 2), p(-h), g["wire_mm"]); wire("right", p(gap / 2), p(h), g["wire_mm"])
        else:
            wire("driven", p(-h), p(h), g["wire_mm"])
        return W, "driven", g
    if kind == "monopole":
        g = _take(a, dict(length_mm=0.24 * lam, wire_mm=2.0, radials=0 if plate and not a.get("height_mm") else 4, radial_mm=0.25 * lam, droop_deg=0.0, height_mm=0.0))
        z = g["height_mm"]
        if z > 0 and not g["radials"]:
            raise ToolProblem("a raised monopole needs radials=4 or so for its current to return")
        if not grounded and not g["radials"]:
            raise ToolProblem("a monopole in free space needs radials, or ground='perfect'")
        wire("mast", (0, 0, z), (0, 0, z + g["length_mm"]), g["wire_mm"])
        t = math.radians(g["droop_deg"])
        for i in range(int(g["radials"])):
            u = 2 * math.pi * i / int(g["radials"])
            wire(f"radial{i + 1}", (0, 0, z), (g["radial_mm"] * math.cos(t) * math.cos(u), g["radial_mm"] * math.cos(t) * math.sin(u), z - g["radial_mm"] * math.sin(t)), g["wire_mm"])
        return W, ("mast", 0.0), g
    if kind == "yagi":
        g = _take(a, dict(elements=3, wire_mm=4.0, driven_mm=0.0, folded_mm=0.0, height_mm=low, upright=False, driven=1))
        el = g["elements"]
        if isinstance(el, (int, float)):
            if int(el) not in NBS:
                raise ToolProblem(f"a yagi is worked out by itself for {', '.join(map(str, NBS))} elements. For others give elements=[(position_mm, length_mm), ...] from the reflector forward")
            ref, dirs, gap = NBS[int(el)]
            fit = lambda l: _same_reactance(l, 0.0085, g["wire_mm"] / lam) * lam
            el = [(0.0, fit(ref)), (0.2 * lam, g["driven_mm"] or 0.47 * lam)] + [((0.2 + gap * (i + 1)) * lam, fit(l)) for i, l in enumerate(dirs)]
        el = [list(map(float, e)) for e in el]
        n = int(g["driven"])
        if not 0 <= n < len(el) or len(el) < 2:
            raise ToolProblem("driven is the number of the fed element, counted from 0 (the reflector)")
        if g["driven_mm"]:
            el[n][1] = float(g["driven_mm"])
        z = g["height_mm"]
        for i, (x, L) in enumerate(el):
            name = "driven" if i == n else "reflector" if i == 0 else f"director{i - n}" if i > n else f"parasite{i}"
            p = (lambda u, v=0.0: (x, 0, z + u)) if g["upright"] else (lambda u, v=0.0: (x, u, z + v))
            wire(name, p(-L / 2), p(L / 2), g["wire_mm"])
            if i == n and g["folded_mm"]:
                if g["upright"]:
                    raise ToolProblem("a folded driven element is built for a flat yagi only: leave folded_mm out")
                s = float(g["folded_mm"])
                wire("driven_back", p(-L / 2, s), p(L / 2, s), g["wire_mm"]); wire("driven_end1", p(-L / 2), p(-L / 2, s), g["wire_mm"]); wire("driven_end2", p(L / 2), p(L / 2, s), g["wire_mm"])
        g["elements"], g["driven_mm"] = [tuple(e) for e in el], el[n][1]
        return W, "driven", g
    if kind == "loop":
        g = _take(a, dict(around_mm=1.04 * lam, wire_mm=2.0, shape="circle", height_mm=low, flat=False, feed="bottom"))
        r, z = g["around_mm"] / (2 * math.pi), g["height_mm"]
        s = g["around_mm"]
        if g["shape"] == "circle":
            n = 24
            r = s / (2 * n * math.sin(math.pi / n))                                           # the polygon has the length that was asked for
            pts = [(r * math.cos(2 * math.pi * (i - 0.5) / n - math.pi / 2), r * math.sin(2 * math.pi * (i - 0.5) / n - math.pi / 2)) for i in range(n)]
        elif g["shape"] == "square":
            pts = [(-s / 8, -s / 8), (s / 8, -s / 8), (s / 8, s / 8), (-s / 8, s / 8)]
        elif g["shape"] == "delta":
            h = s / 3 * math.sqrt(3) / 2
            pts = [(-s / 6, -h / 3), (s / 6, -h / 3), (0, 2 * h / 3)]
        else:
            raise ToolProblem("shape is circle, square or delta")
        if g["feed"] not in ("bottom", "side"):
            raise ToolProblem("feed is 'bottom' or 'side'")
        if g["feed"] == "side":                                                               # the fed piece turns to the side, the shape stays as it is
            if g["shape"] == "delta":
                raise ToolProblem("a delta loop is fed at the bottom here")
            pts = [(-y, x) for x, y in pts]
        for i, (p, q) in enumerate(zip(pts, pts[1:] + pts[:1])):
            put = (lambda u: (u[0], u[1], z)) if g["flat"] else (lambda u: (u[0], 0, z + u[1]))
            wire("fed" if i == 0 else f"side{i + 1}", put(p), put(q), g["wire_mm"])
        return W, "fed", g
    if kind == "helix":
        g = _take(a, dict(turns=6.0, diameter_mm=lam / math.pi, pitch_mm=0.23 * lam, wire_mm=2.0, plane_mm=0.0 if grounded else 0.8 * lam, lead_mm=0.0, height_mm=0.0))
        n = 16 if g["diameter_mm"] * math.pi > 0.3 * lam else 8
        z = g["height_mm"]
        lead = g["lead_mm"] or max(0.04 * lam, 4 * g["wire_mm"])                               # a short upright wire from the plane to the first turn carries the feed
        r = g["diameter_mm"] / 2
        steps = max(4, round(g["turns"] * n))
        at = lambda i: (r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n), z + lead + g["pitch_mm"] * i / n)
        wire("lead", (r, 0, z), at(0), g["wire_mm"])
        for i in range(steps):
            wire(f"h{i + 1}", at(i), at(i + 1), g["wire_mm"])
        if g["plane_mm"]:                                                                      # a round plate as spokes and rings, open in the middle where so many wires would meet
            R, k = g["plane_mm"] / 2, 16
            if R < r + 0.05 * lam:
                raise ToolProblem(f"plane_mm={g['plane_mm']:.4g} is too small for a helix of {g['diameter_mm']:.4g} mm: usual is 0.75 of the wavelength or more, here {0.75 * lam:.4g} mm")
            inner, outer = max(r / 2, 0.05 * lam), max(1, math.ceil((R - r) / (0.09 * lam)))
            rings = ([inner] if r > 1.3 * inner else []) + [r + (R - r) * j / outer for j in range(outer + 1)]
            c, s_ = [math.cos(2 * math.pi * i / k) for i in range(k)], [math.sin(2 * math.pi * i / k) for i in range(k)]
            for i in range(k):
                for j, (a0, a1) in enumerate(zip(rings, rings[1:])):
                    wire(f"spoke{i + 1}_{j + 1}", (a0 * c[i], a0 * s_[i], z), (a1 * c[i], a1 * s_[i], z), g["wire_mm"])
                for j, q in enumerate(rings):
                    wire(f"ring{j + 1}_{i + 1}", (q * c[i], q * s_[i], z), (q * c[(i + 1) % k], q * s_[(i + 1) % k], z), g["wire_mm"])
        elif not grounded:
            raise ToolProblem("a helix needs plane_mm (the metal plate behind it) or ground='perfect'")
        return W, "lead", g
    raise ToolProblem(f"no antenna '{a.get('kind')}'. There is dipole, monopole, yagi, loop and helix; or give a list of wires")


# ------------------------------------------------------------------ wires to a NEC deck
def _closest(p1, q1, p2, q2) -> float:
    """Smallest distance between two straight pieces."""
    import numpy as np
    p1, q1, p2, q2 = (np.asarray(x, float) for x in (p1, q1, p2, q2))
    d1, d2, r = q1 - p1, q2 - p2, p1 - p2
    a, e, f = d1 @ d1, d2 @ d2, d2 @ r
    c, b = d1 @ r, d1 @ d2
    den = a * e - b * b
    s = min(max((b * f - c * e) / den, 0), 1) if den > 1e-12 * a * e else 0.0
    t = (b * s + f) / e
    if t < 0:
        t, s = 0.0, min(max(-c / a, 0), 1)
    elif t > 1:
        t, s = 1.0, min(max((b - c) / a, 0), 1)
    return float(np.linalg.norm(p1 + s * d1 - p2 - t * d2))


class Model:
    """Checked wires, cut where another wire joins them, with a number of segments for the wavelength."""

    def __init__(self, wires: list, feed, loads, ground, lam_short: float, lam: float, density: float):
        self.warnings: list[str] = []
        self.pieces: list[dict] = []                      # tag, a, b, radius, segments, wire, from fraction, to fraction
        self.ids: dict[str, dict] = {}
        if not isinstance(wires, (list, tuple)) or not wires:
            raise ToolProblem("the wires are a list such as [{'id': 'driven', 'from': (-500, 0, 0), 'to': (500, 0, 0), 'wire_mm': 2}]")
        for i, w in enumerate(wires):
            if not isinstance(w, dict) or not {"from", "to"} <= set(w):
                raise ToolProblem(f"wire {i + 1} needs 'from' and 'to' as (x, y, z) in mm, and 'wire_mm', its diameter")
            k = str(w.get("id", f"w{i + 1}"))
            a, b = tuple(map(float, w["from"])), tuple(map(float, w["to"]))
            d = float(w.get("wire_mm", 2.0))
            if k in self.ids:
                raise ToolProblem(f"two wires are called '{k}'")
            if len(a) != 3 or len(b) != 3 or math.dist(a, b) < 1e-9:
                raise ToolProblem(f"wire '{k}' has no length")
            if d <= 0:
                raise ToolProblem(f"wire '{k}': wire_mm is its diameter and has to be above 0")
            if ground != "free" and min(a[2], b[2]) < -1e-6:
                raise ToolProblem(f"wire '{k}' goes below the ground at z = 0. z is the height over the ground; NEC-2 cannot bury wires")
            self.ids[k] = dict(a=a, b=b, r=d / 2, seg=w.get("segments"))
        eps = 1e-4 * min(math.dist(w["a"], w["b"]) for w in self.ids.values()) + 1e-6
        ends = [(k, p) for k, w in self.ids.items() for p in (w["a"], w["b"])]
        wide = math.dist(*[tuple(f(p[j] for _, p in ends) for j in range(3)) for f in (min, max)])
        piece = min(lam_short, 2 * wide) * density                                            # a fortieth of the wavelength, or a twentieth of an antenna that is small
        fed = [str(f["wire"]) for f in _feeds(feed)]
        tag = 0
        for k, w in self.ids.items():
            a, b, L = w["a"], w["b"], math.dist(w["a"], w["b"])
            cuts = {0.0, 1.0}
            for j, p in ends:
                if j != k and _closest(a, b, p, tuple(x + 1e-9 for x in p)) < eps:
                    t = sum((q - x) * (y - x) for x, y, q in zip(a, b, p)) / L ** 2
                    if eps / L < t < 1 - eps / L:
                        cuts.add(round(t, 9))
            cuts = sorted(cuts)
            for t0, t1 in zip(cuts, cuts[1:]):
                tag += 1
                l = L * (t1 - t0)
                n = max(1, math.ceil(l / piece - 1e-9))
                if k in fed and len(cuts) == 2:
                    if n % 2 == 0:
                        n += 1
                if w["seg"]:
                    n = max(1, round(int(w["seg"]) * (t1 - t0)))
                hop = 2 if k in fed else 1
                while not w["seg"] and n > hop and l / n < 8 * w["r"] and l / (n - hop) < lam_short / 10:   # thick wire: fewer segments, as long as they stay short enough
                    n -= hop
                at = lambda t: tuple(x + (y - x) * t for x, y in zip(a, b))
                self.pieces.append(dict(tag=tag, a=at(t0), b=at(t1), r=w["r"], n=n, wire=k, t0=t0, t1=t1))
        self.segments = sum(p["n"] for p in self.pieces)
        if self.segments > MAX_SEGMENTS:
            raise ToolProblem(f"{self.segments} segments is too much to solve here (at most {MAX_SEGMENTS}). Wires are cut into pieces of {piece:.3g} mm: leave out what is far from the antenna")
        self._rules(lam_short, ground, eps)

    def _rules(self, lam: float, ground, eps: float) -> None:
        """The limits from the NEC-2 user's guide."""
        W = self.warnings
        fat = [p for p in self.pieces if math.dist(p["a"], p["b"]) / p["n"] < 4 * p["r"]]
        if fat:
            p = fat[0]
            W.append(f"wire '{p['wire']}' is thick for its length ({2 * p['r']:.3g} mm across, segments of {math.dist(p['a'], p['b']) / p['n']:.3g} mm): the impedance may be off by several per cent")
        thick = max(self.pieces, key=lambda p: p["r"])
        if 2 * math.pi * thick["r"] / lam > 0.1:
            W.append(f"wire '{thick['wire']}' is {2 * thick['r'] / lam:.3f} wavelengths across: too thick to count as a wire")
        long = [p for p in self.pieces if math.dist(p["a"], p["b"]) / p["n"] > lam / 10 * 1.001]
        if long:
            W.append(f"the segments of wire '{long[0]['wire']}' are longer than a tenth of the wavelength: give it more segments")
        tiny = [p for p in self.pieces if math.dist(p["a"], p["b"]) / p["n"] < lam / 1e4]
        if tiny:
            W.append(f"the segments of wire '{tiny[0]['wire']}' are shorter than a ten-thousandth of the wavelength: the result may be noise. Leave tiny details out")
        near = lambda p, q: any(math.dist(x, y) < 2 * eps for x in (p["a"], p["b"]) for y in (q["a"], q["b"]))
        done = 0
        for i, p in enumerate(self.pieces):
            for q in self.pieces[:i]:
                if near(p, q):
                    lp, lq = math.dist(p["a"], p["b"]) / p["n"], math.dist(q["a"], q["b"]) / q["n"]
                    if max(lp, lq) > 6 * min(lp, lq) and done < 1 and max(p["r"], q["r"]) > 1.5 * min(p["r"], q["r"]):
                        W.append(f"wires '{p['wire']}' and '{q['wire']}' meet with segments of very different length and thickness, which NEC-2 does not like"); done += 1
                    continue
                if min(max(p["a"][k], p["b"][k]) - min(q["a"][k], q["b"][k]) for k in range(3)) < -4 * (p["r"] + q["r"]) or min(max(q["a"][k], q["b"][k]) - min(p["a"][k], p["b"][k]) for k in range(3)) < -4 * (p["r"] + q["r"]):
                    continue
                gap = _closest(p["a"], p["b"], q["a"], q["b"])
                if gap < p["r"] + q["r"]:
                    raise ToolProblem(f"wires '{p['wire']}' and '{q['wire']}' touch or cross without being joined. Wires are joined where the end of one lies on the other: end them at the same point, or keep them apart")
                if gap < 3 * max(p["r"], q["r"]) and done < 1:
                    W.append(f"wires '{p['wire']}' and '{q['wire']}' are only {gap:.2g} mm apart, middle to middle: closer than three radii NEC-2 loses accuracy"); done += 1
        if ground != "free":
            z = [(min(p["a"][2], p["b"][2]), p) for p in self.pieces]
            foot = [p for h, p in z if h < 1e-6]
            if foot and ground != "perfect":
                W.append(f"wire '{foot[0]['wire']}' stands on real soil at z = 0. NEC-2 cannot model the contact, so its impedance is wrong: use raised radials, or ground='perfect' for a large metal plate")
            if any(h < 1e-6 and max(p["a"][2], p["b"][2]) < 1e-6 for h, p in z):
                raise ToolProblem("a wire lies flat on the ground at z = 0: raise it")
            close = [p for h, p in z if 1e-6 <= h < 5 * p["r"]]
            if close:
                W.append(f"wire '{close[0]['wire']}' is less than five radii above the ground: raise it or do not trust the impedance")

    def place(self, wire, at: float, what: str) -> tuple[int, int]:
        """-> (tag, segment) at a fraction along a wire"""
        ps = [p for p in self.pieces if p["wire"] == str(wire)]
        if not ps:
            raise ToolProblem(f"{what}: there is no wire '{wire}'. The wires are {', '.join(list(self.ids)[:30])}")
        if not 0 <= at <= 1:
            raise ToolProblem(f"{what}: the place along the wire is a fraction, 0 at its 'from' end and 1 at its 'to' end, got {at}")
        p = next(p for p in ps if at <= p["t1"] + 1e-12)
        return p["tag"], min(p["n"], int((at - p["t0"]) / (p["t1"] - p["t0"]) * p["n"] + 1 - 1e-9) or 1)

    def deck(self, feeds, loads, ground, metal: float, freqs: list[tuple], pattern: list[tuple]) -> str:
        """freqs: (first MHz, step, number). pattern: (theta0, dtheta, n, phi0, dphi, n)"""
        f = lambda x: f"{x:.8g}"
        out = ["CM written by the antenna tool of KnuckleSandwich", "CE"]
        for p in self.pieces:
            out.append(" ".join(["GW", str(p["tag"]), str(p["n"]), *(f(x / 1000) for x in (*p["a"], *p["b"])), f(p["r"] / 1000)]))
        out.append("GE 0" if ground == "free" else "GE 1")
        if ground == "perfect":
            out.append("GN 1")
        elif ground != "free":
            out.append(f"GN 2 0 0 0 {f(ground[0])} {f(ground[1])}")
        out.append("EK 0")
        if metal:
            out.append(f"LD 5 0 0 0 {metal:.4g}")
        for l in loads:
            t, s = self.place(l["wire"], float(l.get("at", 0.5)), "loads")
            r, h, c = float(l.get("r_ohm", 0)), float(l.get("l_uh", 0)) * 1e-6, float(l.get("c_pf", 0)) * 1e-12
            if not (r or h or c) or set(l) - {"wire", "at", "r_ohm", "l_uh", "c_pf", "parallel"}:
                raise ToolProblem("a load is {'wire': id, 'at': 0.5, 'r_ohm': , 'l_uh': , 'c_pf': , 'parallel': True for a trap}, with at least one value")
            out.append(f"LD {1 if l.get('parallel') else 0} {t} {s} {s} {f(r)} {f(h)} {f(c)}")
        for e in feeds:
            t, s = self.place(e["wire"], e["at"], "feed")
            v, u = e["volts"], math.radians(e["deg"])
            out.append(f"EX 0 {t} {s} 0 {f(v * math.cos(u))} {f(v * math.sin(u))}")
        for a, d, n in freqs:
            out.append(f"FR 0 {n} 0 0 {f(a)} {f(d)}")
            out.append("XQ")
        for t0, dt, nt, p0, dp, np_ in pattern:
            out.append(f"RP 0 {nt} {np_} 1000 {f(t0)} {f(p0)} {f(dt)} {f(dp)}")
        return "\n".join([*out, "EN", ""])


def _feeds(feed) -> list[dict]:
    if isinstance(feed, (str, int)):
        feed = [{"wire": feed}]
    elif isinstance(feed, dict):
        feed = [feed]
    elif isinstance(feed, (list, tuple)) and len(feed) == 2 and isinstance(feed[1], (int, float)):
        feed = [{"wire": feed[0], "at": feed[1]}]
    out = []
    for e in feed or []:
        if not isinstance(e, dict) or "wire" not in e:
            raise ToolProblem("feed is the id of a wire (fed in its middle), (id, fraction along it), or for an array [{'wire': id, 'at': 0.5, 'volts': 1, 'deg': 90}, ...]")
        out.append(dict(wire=e["wire"], at=float(e.get("at", 0.5)), volts=float(e.get("volts", 1)), deg=float(e.get("deg", 0))))
    if not out:
        raise ToolProblem("say which wire is fed: feed='driven'")
    return out


# ------------------------------------------------------------------ running and reading
def _nec(work: Path, name: str, deck: str) -> str:
    (work / f"{name}.nec").write_text(deck)
    out = run([command("nec2c"), "-i", f"{name}.nec", "-o", f"{name}.out"], work, timeout=600, ok_codes=None)
    res = work / f"{name}.out"
    text = res.read_text(errors="replace") if res.exists() else ""
    res.unlink(missing_ok=True)
    if "ANTENNA INPUT PARAMETERS" not in text or re.search(r"^\s*nec2c: ", out, re.M) and "RADIATION" not in text and "RP" in deck:
        err = [l.strip() for l in (out + "\n" + text).splitlines() if re.search(r"error|fault|incorrect|too|nec2c:", l, re.I)][:3]
        raise ToolProblem(f"nec2c could not solve the antenna: {' | '.join(err) or out[-300:] or 'no result'}")
    return text


def _impedances(text: str) -> list[tuple[float, list[complex], float]]:
    """[(MHz, impedance at each feed, efficiency of the metal and the loads)]"""
    out = []
    for block in text.split("--------- FREQUENCY --------")[1:]:
        f = re.search(r"FREQUENCY\s*:\s*([\d.E+-]+)", block)
        part = block.split("ANTENNA INPUT PARAMETERS")[1:2]
        if not f or not part:
            continue
        z = []
        for line in part[0].splitlines()[3:]:
            v = line.split()
            if len(v) != 11:
                if z:
                    break
                continue
            z.append(complex(float(v[6]), float(v[7])))
        e = re.search(r"EFFICIENCY\s*=\s*([\d.E+-]+)", block)
        out.append((float(f[1]), z, float(e[1]) / 100 if e else 1.0))
    return out


def _patterns(text: str) -> list["np.ndarray"]:
    """One array for each RP card: rows of theta, phi, vertical, horizontal, total gain in dBi, and the axial ratio with its sense"""
    import numpy as np
    out = []
    for block in text.split("---------- RADIATION PATTERNS -----------")[1:]:
        rows = []
        for l in block.splitlines()[5:]:
            v = l.split()
            if len(v) < 8:
                if rows:
                    break
                continue
            try:
                ar = float(v[5]) * (-1 if "LEFT" in l else 1)
                rows.append([float(x) for x in v[:5]] + [ar])
            except ValueError:
                break
        out.append(np.array(rows))
    return out


def swr_of(z: complex, z0: float) -> float:
    g = abs((z - z0) / (z + z0)) if z.real > 0 else 1.0
    return (1 + g) / max(1 - g, 1e-6)


def antenna(work: Path, what: dict | list, freq_mhz: float, feed: object = None, sweep_mhz: tuple | None = None, ground: object = "free", loads: list | None = None, z0: float = 50.0,
            metal: str | float = "copper", tune: str | None = None, swr_limit: float = 2.0, check: bool = True, draw: bool = True) -> dict:
    """Feed impedance, SWR, gain, pattern and bandwidth of an antenna made of wires, rods or tubes. Millimetres, MHz, ohms, dBi. z points up.

    what: one of the usual antennas as a dict, or your own wires as a list. Dimensions that are left out get a usual value; look them up in `dims`.
      {"kind": "dipole", "length_mm": 986, "wire_mm": 2, "height_mm": 5000, "along": "x" flat or "z" upright, "droop_deg": 0 (inverted V), "folded_mm": 0 (gap of a folded dipole)}
      {"kind": "monopole", "length_mm": 500, "wire_mm": 2, "radials": 4, "radial_mm": 520, "droop_deg": 0, "height_mm": 0}: fed at its foot; without radials it needs ground="perfect"
      {"kind": "yagi", "elements": 3, 5, 6 or 12 (after NBS Technical Note 688), or [(position_mm, length_mm), ...] from the reflector forward, "wire_mm": 4, "driven_mm": 470,
       "folded_mm": 0, "height_mm": 5000, "upright": False}: it beams towards +x. For metal booms that touch the elements, add the usual boom correction yourself
      {"kind": "loop", "around_mm": 2100, "shape": "circle", "square" or "delta", "wire_mm": 2, "flat": False, "feed": "bottom" or "side", "height_mm": 5000 (its middle)}
      {"kind": "helix", "turns": 6, "diameter_mm": 100, "pitch_mm": 72, "wire_mm": 2, "plane_mm": 250 (round plate behind it)}: it beams towards +z
      or wires: [{"id": "driven", "from": (x, y, z), "to": (x, y, z), "wire_mm": diameter}, ...]. Wires are joined where the end of one lies on another. Segments are chosen by the tool.
    feed: for your own wires: "driven" (its middle), ("driven", 0.0) (at its start), or for arrays [{"wire": id, "at": 0.5, "volts": 1, "deg": 90}, ...]. The first one is reported and
          all are in `feeds`. Equal volts do not make equal currents: elements that work on each other take different ones.
    sweep_mhz: (from, to) or (from, to, points) for the SWR curve and the bandwidth.
    ground: "free", "perfect" (a large metal plate at z = 0), "average", "good", "poor", "sea", or (relative permittivity, conductivity in S/m).
    loads: coils, capacitors and resistors in a wire: [{"wire": id, "at": 0.5, "l_uh": 5, "r_ohm": 2, "c_pf": 0, "parallel": True for a trap}].
    metal: "copper", "aluminium", "brass", "steel", "stainless", "perfect" or a conductivity in S/m.
    tune: a length to change until the antenna is resonant (no reactance) at freq_mhz: "length_mm", "driven_mm" or "around_mm" for the usual antennas, or the id of a wire, which then grows from its middle
          (or from its feed when that is at an end). The new length comes back in `tuned_mm`.

    Returns r_ohm, x_ohm (feed impedance), swr (at z0), gain_dbi (strongest direction, metal and ground losses included, mismatch not), az_deg and el_deg (where that is: azimuth from +x to +y, None for a beam
    straight up; elevation from the horizon), front_to_back_db (against the opposite azimuth at the same elevation; for a beam straight up or down in free space against the opposite direction), beam_az_deg and beam_el_deg
    (width at -3 dB, None if it is all round), polarisation ("horizontal", "vertical", "circular right", "circular left", "slanted", "linear" for a beam straight up), efficiency_pct (what leaves as radio waves; soil losses count), tuned_mm;
    with sweep_mhz also band_mhz (lowest, highest frequency around freq_mhz with SWR under swr_limit), bandwidth_mhz, best_mhz (lowest SWR);
    sweep {"mhz", "swr", "r_ohm", "x_ohm"}, azimuth {"deg", "dbi"} (0 to 360, at el_deg), elevation {"deg", "dbi"} (through the strongest direction; from the horizon ahead over the top, 0 to 180, and in free
    space on to 360): all ready for d.chart; dims (every dimension of the usual antenna), wires (to draw them: from, to, wire_mm).
    segment_change_pct says how far the impedance moves when the wires are cut into another number of segments, energy_error_pct how far the radiated power misses the fed power (the gain is corrected
    for it): both should be a few per cent at most.
    Files: antenna.nec (runs in any NEC-2 program) and antenna.glb (the wires, coloured by current, inside the gain pattern; metres).
    """
    import numpy as np
    f0 = float(freq_mhz)
    if not 0.01 <= f0 <= 1e5:
        raise ToolProblem(f"freq_mhz is in megahertz, got {freq_mhz}")
    lam = C_MM / f0
    if isinstance(ground, str):
        g = ground.lower().strip()
        if g not in ("free", "perfect", *SOIL):
            raise ToolProblem(f"ground is 'free', 'perfect', {', '.join(repr(s) for s in SOIL)} or (relative permittivity, conductivity in S/m); got '{ground}'")
        ground = SOIL.get(g, g)
    else:
        ground = (float(ground[0]), float(ground[1]))
        if ground[0] < 1 or ground[1] < 0:
            raise ToolProblem("ground=(relative permittivity from 1 to 81, conductivity in S/m)")
    sigma = METAL.get(metal.lower()) if isinstance(metal, str) else float(metal)
    if sigma is None:
        raise ToolProblem(f"metal is one of {', '.join(METAL)} or a conductivity in S/m")
    f_hi = f0
    if sweep_mhz is not None:
        if len(sweep_mhz) not in (2, 3) or not 0 < float(sweep_mhz[0]) < float(sweep_mhz[1]):
            raise ToolProblem("sweep_mhz=(from, to) or (from, to, points)")
        f_hi = max(f0, float(sweep_mhz[1]))
        if f_hi > 4 * f0:
            raise ToolProblem("the sweep goes past four times freq_mhz: ask in two calls, so that each has segments that fit")
    lam_short = C_MM / f_hi
    loads = [dict(l) for l in loads or []]
    spec = dict(what) if isinstance(what, dict) else None
    if spec and "kind" not in spec:
        raise ToolProblem("the dict needs a 'kind': dipole, monopole, yagi, loop or helix")

    def make(change: float | None = None):
        """-> (wires, feed, dims) with the tuned length set to `change`"""
        if spec is not None:
            s = dict(spec)
            if change is not None:
                s[tune] = change
            return build(s, lam, ground != "free", ground == "perfect")
        ws = [dict(w) for w in what]
        if change is not None:
            w = next(x for x in ws if str(x.get("id")) == str(tune))
            a, b = np.array(w["from"], float), np.array(w["to"], float)
            fd = _feeds(feed)
            end = next((e["at"] for e in fd if str(e["wire"]) == str(tune)), 0.5)
            hold = 0.0 if end < 0.02 else 1.0 if end > 0.98 else 0.5
            mid, u = a + (b - a) * hold, (b - a) / np.linalg.norm(b - a)
            w["from"], w["to"] = tuple(mid - u * change * hold), tuple(mid + u * change * (1 - hold))
        return ws, feed, {}
    wires, fd, dims = make()
    if spec is None and feed is None:
        raise ToolProblem("say which wire is fed: feed='driven'")
    if spec is not None and feed is not None:
        fd = feed

    def model(ws, density=1 / 40):
        return Model(ws, fd, loads, ground, lam_short, lam, density)

    def z_at(ws, f, density=1 / 40):
        m = model(ws, density)
        return _impedances(_nec(work, "z", m.deck(_feeds(fd), loads, ground, sigma, [(f, 0, 1)], [])))[0][1][0]

    tuned = None
    if tune:
        if spec is not None:
            if tune not in dims or not isinstance(dims[tune], (int, float)) or tune not in ("length_mm", "driven_mm", "around_mm", "radial_mm", "pitch_mm", "diameter_mm"):
                raise ToolProblem(f"tune='{tune}' is not a length of a {spec['kind']}. Use {', '.join(k for k in dims if k in ('length_mm', 'driven_mm', 'around_mm', 'radial_mm'))}")
            first = float(dims[tune])
        else:
            hit = [w for w in what if str(w.get("id")) == str(tune)]
            if not hit:
                raise ToolProblem(f"tune: there is no wire '{tune}'")
            first = math.dist(hit[0]["from"], hit[0]["to"])
        x = lambda L: z_at(make(L)[0], f0).imag
        tuned = _resonance(x, first)
        wires, _, dims = make(tuned)

    m = model(wires)
    size = max(math.dist(p, q) for p in [w["a"] for w in m.ids.values()] + [w["b"] for w in m.ids.values()] for q in [next(iter(m.ids.values()))["a"]]) / lam
    if ground != "free":
        size = max(size, 2 * max(max(p["a"][2], p["b"][2]) for p in m.pieces) / lam)          # the mirror image in the ground makes narrow lobes
    dt = 1 if size > 12 else 2 if size > 4 else 3 if size > 1.5 else 5
    top = 180 if ground == "free" else 90
    fr = [(f0, 0, 1)]
    text = _nec(work, "antenna", m.deck(_feeds(fd), loads, ground, sigma, fr, [(0, dt, top // dt + 1, 0, dt, 360 // dt)]))
    f_read, z_all, metal_eff = _impedances(text)[0]
    z = z_all[0]
    ball = _patterns(text)[0]
    th, tot = np.radians(ball[:, 0]), 10 ** (ball[:, 4] / 10)
    tot[ball[:, 4] < -900] = 0
    w = np.sin(th) * np.where((ball[:, 0] == 0) | (ball[:, 0] == top), 0.5, 1.0) * math.radians(dt) ** 2
    if ground == "free" or ground == "perfect":
        w[ball[:, 0] == 0] = math.pi * math.radians(dt / 2) ** 2 / (360 // dt)
        if top == 180:
            w[ball[:, 0] == 180] = w[ball[:, 0] == 0][0]
    radiated = float((tot * w).sum() / (4 * math.pi))                                         # share of the fed power that leaves
    best = ball[ball[:, 4] >= ball[:, 4].max() - 0.05]                                        # many directions may be equally strong: take the one nearest to the horizon
    best = best[np.abs(best[:, 0] - 90) == np.abs(best[:, 0] - 90).min()]
    th0, ph0 = best[best[:, 4].argmax(), :2]
    cuts = [(th0, 0, 1, 0, 1, 361), (0, 1, top + 1, ph0, 0, 1), (0, 1, top + 1, ph0 + 180, 0, 1)]
    az, ahead, behind = _patterns(_nec(work, "antenna_cuts", m.deck(_feeds(fd), loads, ground, sigma, fr, cuts)))
    # elevation counted from the horizon ahead (0) over the top (90) to the horizon behind (180), and below in free space
    el = [(90 - r[0], r[4]) for r in ahead if r[0] <= 90] + [(90 + r[0], r[4]) for r in behind if 0 < r[0] <= 90]
    if top == 180:
        el += [(90 + r[0], r[4]) for r in behind if r[0] > 90] + [(450 - r[0], r[4]) for r in ahead if 90 < r[0] < 180]
    el = np.array(sorted(el))
    e_deg, e_db, a_deg, a_db = el[:, 0], el[:, 1], az[:, 1], az[:, 4]
    near = ahead[np.abs(ahead[:, 0] - th0) <= dt]                                              # sharpen the direction to 1 degree
    ax = near[near[:, 4].argmax()]
    if ahead[:, 4].max() > ax[4] + 0.05:
        ax = ahead[ahead[:, 4].argmax()]
    elif ax[4] - ahead[np.abs(ahead[:, 0] - th0).argmin(), 4] < 0.02:
        ax = ahead[np.abs(ahead[:, 0] - th0).argmin()]
    el_max, az_max = 90 - float(ax[0]), float(ph0)
    side = [i for i in range(len(a_deg)) if abs((a_deg[i] - ph0 + 180) % 360 - 180) <= dt]
    i = max(side, key=lambda i: a_db[i])
    if a_db[i] > np.interp(ph0, a_deg, a_db) + 0.02:
        az_max = float(a_deg[i])
    gain = raw = float(max(ax[4], a_db[i]))
    steep = abs(el_max) > 80
    floor = lambda v: max(float(v), -60.0)
    back = (floor(np.interp((el_max + 180) % 360, e_deg, e_db)) if top == 180 else None) if steep else floor(np.interp((az_max + 180) % 360, a_deg, a_db))
    pol = ("circular " + ("left" if ax[5] < 0 else "right") if abs(ax[5]) > 0.7 else "linear" if steep else "horizontal" if ax[3] > ax[2] + 10 else "vertical" if ax[2] > ax[3] + 10 else "slanted")
    if ground in ("free", "perfect"):                                                          # the average gain test: what the feed model gets wrong comes off the gain
        off = radiated / max(metal_eff, 1e-9)
        gain -= 10 * math.log10(off)
        a_db, e_db = a_db - 10 * math.log10(off), e_db - 10 * math.log10(off)
        radiated = metal_eff
    out = dict(r_ohm=z.real, x_ohm=z.imag, swr=swr_of(z, z0), gain_dbi=gain, az_deg=None if steep else az_max % 360, el_deg=el_max, front_to_back_db=None if back is None else raw - back,
               beam_az_deg=None if steep else _width(a_deg, a_db), beam_el_deg=_width(e_deg, e_db, wrap=top == 180), polarisation=pol, efficiency_pct=min(radiated, 1.0) * 100)
    if len(z_all) > 1:
        out["feeds"] = [dict(r_ohm=q.real, x_ohm=q.imag) for q in z_all]
    if tuned is not None:
        out["tuned_mm"] = tuned
    warn = m.warnings
    if z.real <= 0:
        warn.append("the feed takes in no power (negative resistance): look for wires that nearly touch, or feeds that work against each other")
    if ground in ("free", "perfect"):
        out["energy_error_pct"] = abs(off - 1) * 100
        if out["energy_error_pct"] > 8:
            warn.append(f"the radiated power misses the fed power by {out['energy_error_pct']:.0f} %: the gain is corrected for it, the impedance is off by about as much. Look at the feed: wires of different thickness, a sharp angle or a very short wire next to it")
    if check:
        z2 = z_at(wires, f0, 1 / 60 if model(wires, 1 / 60).segments > 1.2 * m.segments else 1 / 22)       # thick wires are already cut as finely as they may be
        out["segment_change_pct"] = abs(z2 - z) / max(abs(z), 1e-9) * 100
        if out["segment_change_pct"] > 8:
            warn.append(f"the impedance moves by {out['segment_change_pct']:.0f} % when the wires are cut differently ({z2.real:.1f} {z2.imag:+.1f}j ohm instead of {z.real:.1f} {z.imag:+.1f}j): treat it as rough")
    if sweep_mhz is not None:
        n = int(sweep_mhz[2]) if len(sweep_mhz) == 3 else 61
        a, b = float(sweep_mhz[0]), float(sweep_mhz[1])
        n = max(2, min(n, 401))
        got = _impedances(_nec(work, "sweep", m.deck(_feeds(fd), loads, ground, sigma, [(a, (b - a) / (n - 1), n)], [])))
        fs, zs = np.array([a + (b - a) / (n - 1) * i for i in range(n)]), [q[1][0] for q in got]
        s = np.array([swr_of(q, z0) for q in zs])
        out |= dict(sweep=dict(mhz=fs, swr=np.minimum(s, 100), r_ohm=[q.real for q in zs], x_ohm=[q.imag for q in zs]), best_mhz=float(fs[s.argmin()]), **_band(np, fs, s, f0, swr_limit))
        if out["band_mhz"] and (out["band_mhz"][0] <= a or out["band_mhz"][1] >= b):
            warn.append("the SWR is still under the limit at the end of the sweep: the band is wider than it says")
    out |= dict(azimuth=dict(deg=a_deg, dbi=np.maximum(a_db, -60)), elevation=dict(deg=e_deg, dbi=np.maximum(e_db, -60)), dims=dims, segments=m.segments,
                wires=[{"id": k, "from": w["a"], "to": w["b"], "wire_mm": 2 * w["r"]} for k, w in m.ids.items()])
    files = {"antenna.nec": work / "antenna.nec"}
    if draw:
        _glb(work / "antenna.glb", m, text, ball, dt, top, float(ball[:, 4].max()))
        files["antenna.glb"] = work / "antenna.glb"
    for n in ("z.nec", "sweep.nec", "antenna_cuts.nec"):
        (work / n).unlink(missing_ok=True)
    return {**out, "files": files, "warnings": warn}


def _resonance(x, first: float) -> float:
    """The length nearest to `first` where the reactance goes through zero from below."""
    from scipy.optimize import brentq
    seen = {first: x(first)}
    step = 0.03
    lo = hi = first
    for _ in range(14):
        for s in (1, -1):
            a = (hi if s > 0 else lo)
            b = a * (1 + s * step)
            seen[b] = x(b)
            if seen[a] * seen[b] <= 0 and abs(seen[a]) + abs(seen[b]) < 2000 and (seen[max(a, b)] >= seen[min(a, b)]):
                return float(brentq(x, min(a, b), max(a, b), xtol=1e-5 * first, rtol=1e-6))
            hi, lo = max(hi, b), min(lo, b)
    raise ToolProblem(f"no resonance between {lo:.4g} and {hi:.4g} mm: the reactance runs from {seen[lo]:+.0f} to {seen[hi]:+.0f} ohm. Start from a length closer to it (half a wavelength in all for a dipole, a quarter for a monopole)")


def _width(deg, db, wrap: bool = True):
    """Width of the main beam at -3 dB, or None when it is all round."""
    import numpy as np
    top = int(db.argmax())
    n = len(deg)
    lim = db[top] - 3.0103
    if db.min() > lim:
        return None

    def side(s):
        a = 0.0
        for i in range(1, n):
            j = top + s * i
            if not wrap and not 0 <= j < n:
                return a
            p, q = (top + s * (i - 1)) % n, j % n
            d = abs((deg[q] - deg[p] + 180) % 360 - 180)
            if db[q] <= lim:
                return a + d * (db[p] - lim) / max(db[p] - db[q], 1e-12)
            a += d
        return a
    return float(side(1) + side(-1))


def _band(np, f, s, f0: float, limit: float) -> dict:
    """The stretch around f0 (or around the best match, if f0 itself is over the limit) where the SWR stays under the limit."""
    ok = s <= limit
    if not ok.any():
        return dict(band_mhz=None, bandwidth_mhz=0.0)
    i = int(np.abs(f - f0).argmin())
    if not ok[i]:
        return dict(band_mhz=None, bandwidth_mhz=0.0)
    a = b = i
    while a > 0 and ok[a - 1]:
        a -= 1
    while b < len(f) - 1 and ok[b + 1]:
        b += 1
    lo = f[a] if a == 0 else f[a] - (f[a] - f[a - 1]) * (limit - s[a]) / (s[a - 1] - s[a])
    hi = f[b] if b == len(f) - 1 else f[b] + (f[b + 1] - f[b]) * (limit - s[b]) / (s[b + 1] - s[b])
    return dict(band_mhz=[float(lo), float(hi)], bandwidth_mhz=float(hi - lo))


def _glb(path: Path, m: Model, text: str, ball, dt: int, top: int, gain: float) -> None:
    """The wires as tubes coloured by current, and the gain pattern around them as a net. Metres, z up."""
    import numpy as np
    import trimesh
    from matplotlib import colormaps
    cur = {}
    part = text.split("CURRENTS AND LOCATION")[1:2]
    for l in (part[0].splitlines()[4:] if part else []):
        v = l.split()
        if len(v) != 10 or not v[0].isdigit():
            if cur:
                break
            continue
        cur[int(v[0])] = float(v[8])
    peak = max(cur.values(), default=1.0) or 1.0
    allp = np.array([q for p in m.pieces for q in (p["a"], p["b"])]) / 1000
    span = float(np.linalg.norm(allp.max(0) - allp.min(0))) or 1.0
    mid = (allp.max(0) + allp.min(0)) / 2
    scene, i, tubes = trimesh.Scene(), 0, []
    for p in m.pieces:
        a, b = np.array(p["a"]) / 1000, np.array(p["b"]) / 1000
        for s in range(p["n"]):
            i += 1
            q0, q1 = a + (b - a) * s / p["n"], a + (b - a) * (s + 1) / p["n"]
            t = trimesh.creation.cylinder(max(p["r"] / 1000, span * 0.004), segment=[q0, q1], sections=8)
            t.visual.vertex_colors = (np.array(colormaps["inferno"](0.15 + 0.8 * cur.get(i, 0) / peak)) * 255).astype(np.uint8)
            tubes.append(t)
    scene.add_geometry(trimesh.util.concatenate(tubes), node_name="wires")
    nt, nph = top // dt + 1, 360 // dt
    g = ball[:, 4].reshape(nph, nt) if ball[0, 0] != ball[1, 0] else ball[:, 4].reshape(nt, nph).T
    r = np.clip(1 + (g - gain) / 30, 0, 1)                                                    # 30 dB from the surface to the middle
    th, ph = np.radians(np.arange(nt) * dt), np.radians(np.arange(nph) * dt)
    P = np.stack([r * np.sin(th)[None] * np.cos(ph)[:, None], r * np.sin(th)[None] * np.sin(ph)[:, None], r * np.cos(th)[None]], -1) * span * 0.9
    P += mid if top == 180 else np.array([mid[0], mid[1], 0])
    idx = np.arange(nph * nt).reshape(nph, nt)
    a, b, c, d = idx[:, :-1], np.roll(idx, -1, 0)[:, :-1], np.roll(idx, -1, 0)[:, 1:], idx[:, 1:]
    F = np.concatenate([np.stack([a, d, b], -1).reshape(-1, 3), np.stack([b, d, c], -1).reshape(-1, 3)])
    col = (colormaps["viridis"](r.reshape(-1)) * 255).astype(np.uint8)
    col[:, 3] = 110
    ball_mesh = trimesh.Trimesh(P.reshape(-1, 3), F, vertex_colors=col, process=False)
    scene.add_geometry(ball_mesh, node_name="gain pattern")
    scene.export(str(path))


# ------------------------------------------------------------------ known answers
def cases(call) -> list[Case]:
    lam = C_MM / 300
    thin = 2e-6 * lam
    d = call({"kind": "dipole", "length_mm": lam / 2, "wire_mm": thin}, 300, metal="perfect", draw=False)
    m = call({"kind": "monopole", "length_mm": lam / 4, "wire_mm": thin, "radials": 0}, 300, ground="perfect", metal="perfect", draw=False)
    res = call({"kind": "dipole", "wire_mm": 0.001 * lam}, 300, tune="length_mm", metal="perfect", draw=False)
    n3 = call({"kind": "yagi", "elements": 3, "wire_mm": 0.0085 * lam}, 300, tune="driven_mm", draw=False)
    n5 = call({"kind": "yagi", "elements": 5, "wire_mm": 0.0085 * lam}, 300, tune="driven_mm", draw=False)
    r = 0.006 * lam
    sm = call({"kind": "loop", "around_mm": 2 * math.pi * r, "wire_mm": 1e-5 * lam}, 300, metal="perfect", draw=False, check=False)
    area = 0.5 * 24 * (2 * math.pi * r / (2 * 24 * math.sin(math.pi / 24))) ** 2 * math.sin(2 * math.pi / 24) / lam ** 2
    f = call({"kind": "dipole", "length_mm": 0.475 * lam, "folded_mm": 0.02 * lam, "wire_mm": 0.001 * lam}, 300, tune="length_mm", metal="perfect", draw=False)
    g = call({"kind": "dipole", "length_mm": lam / 2, "wire_mm": thin, "height_mm": lam / 4}, 300, ground="perfect", metal="perfect", draw=False)
    from scipy.special import sici
    k, far = 2 * math.pi, math.hypot(0.5, 0.5)                                                # mutual impedance of two half-wave dipoles side by side, half a wavelength apart
    (su, cu), (s1, c1), (s2, c2) = sici(k * 0.5), sici(k * (far + 0.5)), sici(k * (far - 0.5))
    r21, x21 = 30 * (2 * cu - c1 - c2), -30 * (2 * su - s1 - s2)
    return [Case("Thin half-wave dipole: resistance", d["r_ohm"], 73.1, 0.05, "Balanis, Antenna Theory: 73 + j42.5 ohm for a wire without thickness; it is higher for a real one", "ohm"), Case("the same: reactance", d["x_ohm"], 42.5, 0.08, "Balanis: 73 + j42.5 ohm", "ohm"),
            Case("the same: gain", d["gain_dbi"], 2.15, 0.02, "1.64 times, 2.15 dBi", "dBi"), Case("the same: beam width", d["beam_el_deg"] or d["beam_az_deg"], 78, 0.02, "Balanis: 78°", "deg"),
            Case("Quarter-wave monopole on a metal plate: resistance", m["r_ohm"], d["r_ohm"] / 2, 0.02, "half of the dipole", "ohm"), Case("the same: gain", m["gain_dbi"], 5.16, 0.02, "3 dB more than the dipole", "dBi"),
            Case("Dipole of 0.001 wavelengths tuned: length", res["tuned_mm"] / lam, 0.482, 0.012, "Stutzman & Thiele: 0.475 at 50 times as long as thick, 0.49 at 5000 times; this one is 480 times", "wavelengths"),
            Case("Yagi, 3 elements on 0.4 wavelengths: gain", n3["gain_dbi"], 7.1 + 2.15, 0.08, "Viezbicke, NBS Technical Note 688, table 1: 7.1 dB over a dipole, measured", "dBi"),
            Case("Yagi, 5 elements on 0.8 wavelengths: gain", n5["gain_dbi"], 9.2 + 2.15, 0.08, "Viezbicke, NBS Technical Note 688, table 1: 9.2 dB over a dipole, measured", "dBi"),
            Case("Small loop: radiation resistance", sm["r_ohm"], 31171 * area ** 2, 0.06, "31 171 (A / λ²)²", "ohm"),
            Case("Folded dipole: resistance at resonance", f["r_ohm"], 4 * 72, 0.06, "four times a dipole's at resonance", "ohm"),
            Case("Dipole a quarter wave over metal: gain", g["gain_dbi"], 7.5, 0.03, "2.15 dBi + 6 dB less the mutual resistance, 73.1 / (73.1 + 12.5) at 0.5 wavelengths from its mirror image (Kraus, Antennas)", "dBi"),
            Case("the same: resistance", g["r_ohm"], d["r_ohm"] - r21, 0.03, "own resistance less the mutual one with the mirror image (induced EMF method, Balanis eq. 8-71)", "ohm"),
            Case("the same: reactance", g["x_ohm"], d["x_ohm"] - x21, 0.03, "own reactance less the mutual one with the mirror image", "ohm")]


TOOL = Tool(id="antenna", title="Wire antennas", field="electromagnetic", call=antenna, engine="nec2c", licence="GPL-2.0 (the NEC-2 code itself is public domain)", url="https://www.qsl.net/5b4az/pkg/nec2/nec2c/",
            version=lambda: first_version(["nec2c", "-v"]), install="apt install nec2c", fast=True, cases=cases,
            example='''r = d.tools.antenna({"kind": "yagi", "elements": 5, "wire_mm": 6}, freq_mhz=433.9, sweep_mhz=(420, 450), tune="driven_mm")
d.check("antenna.gain", "Gain of the Yagi", r.gain_dbi, at_least=10, unit="dBi", domain="electromagnetic", how="NEC-2")
d.chart("swr", "SWR", r.sweep["mhz"], {"SWR": r.sweep["swr"]}, x_unit="MHz")
d.chart("beam", "Gain round the horizon", r.azimuth["deg"], {"gain": r.azimuth["dbi"]}, x_unit="°", y_unit="dBi")''',
            limits="Thin round wires only: no circuit boards, patches, plastic near the wires, or insulation (which shortens a wire by 2 to 5 %). The cable and its choke are not in the model, and wires cannot be buried. "
                   "Build the lengths a little long and trim with an analyser. Small antennas take 10 to 50 ms without the sweep and with draw=False, check=False.")
