"""Pressure drop, working points, terminal speed and heat transfer coefficients, from the correlations in the packages fluids and ht."""
from __future__ import annotations

import functools
import math
from pathlib import Path

from . import Case, Tool, ToolProblem, package_version

G, PI = 9.80665, math.pi
FT = {"gate valve": "Valve, Gate, Full line size, Beta = 1", "ball valve": "Valve, Ball, Reduced trim, Beta = 0.9", "globe valve": "Valve, Globe, Standard", "angle valve": "Valve, Globe, Angle or Y-type",
      "diaphragm valve": "Valve, Diaphragm, Dam type", "butterfly valve": "Valve, Butterfly,", "check valve": "Valve, Check, Swing", "lift check valve": "Valve, Check, Lift",
      "tee through": "Tee, Through, Flanged or welded", "tee side": "Elbow, Elbow, Standard, Flanged/welded", "elbow": "Elbow, 90°, Standard (R/D = 1), Screwed", "elbow 45": "Elbow, 45°, Standard (R/D = 1), Screwed"}
KINDS = {                                                                                    # kind: (needed, optional)
    "pipe": ("d_mm length_mm", "rough_mm"), "duct": ("w_mm h_mm length_mm", "rough_mm"), "bend": ("", "d_mm w_mm h_mm angle r_mm rough_mm"), "fitting": ("name d_mm", ""),
    "entry": ("", "d_mm w_mm h_mm r_mm"), "exit": ("", "d_mm w_mm h_mm"), "change": ("from_mm to_mm", "length_mm"), "holes": ("hole_mm", "n thick_mm area_mm2"), "orifice": ("hole_mm d_mm", ""),
    "screen": ("area_mm2 wire_mm open_share", ""), "filter": ("area_mm2", "pa at_m_s power permeability_m2 thickness_mm inertia_1_m"), "bed": ("area_mm2 depth_mm grain_mm", "void"),
    "known": ("", "pa at_m3h power kv"), "loss": ("k", "d_mm w_mm h_mm area_mm2"), "rise": ("height_mm", ""), "parallel": ("branches", "")}


@functools.lru_cache(4096)
def _props(name: str, temp_c: float, bar: float, pct: float | None) -> tuple:
    from .fluid import properties
    p = properties(name, temp_c, bar, pct)
    if p["phase"] == "two-phase" or p["viscosity_pa_s"] is None:
        raise ToolProblem(f"{name} at {temp_c} °C and {bar} bar is {p['phase']}, and pipes needs one liquid or gas with a known viscosity")
    beta = p.get("expansion_1_k")
    return p["density_kg_m3"], p["viscosity_pa_s"], p["conductivity_w_mk"], p["cp_j_kgk"], beta, p["phase"], p.get("sound_m_s"), p.get("boils_at_bar")


class Stuff:
    """Density, viscosity and the rest, from a name or given as numbers."""

    def __init__(self, fluid, temp_c, bar, pct):
        if isinstance(fluid, dict):
            odd = set(fluid) - {"density_kg_m3", "viscosity_pa_s", "conductivity_w_mk", "cp_j_kgk", "expansion_1_k"}
            if odd or not {"density_kg_m3", "viscosity_pa_s"} <= set(fluid):
                raise ToolProblem("a fluid given as numbers needs density_kg_m3 and viscosity_pa_s, and for heat also conductivity_w_mk, cp_j_kgk and, in still fluid, expansion_1_k")
            self.rho, self.mu, self.k, self.cp, self.beta = (fluid.get(x) for x in ("density_kg_m3", "viscosity_pa_s", "conductivity_w_mk", "cp_j_kgk", "expansion_1_k"))
            self.gas, self.sound, self.boils = self.rho < 20, None, None
        else:
            self.rho, self.mu, self.k, self.cp, self.beta, ph, self.sound, self.boils = _props(fluid, float(temp_c), float(bar), pct)
            self.gas = ph != "liquid"
        if min(self.rho, self.mu) <= 0:
            raise ToolProblem("density and viscosity have to be above 0")


def _size(e: dict, i: int) -> tuple[float, float, float]:
    """(hydraulic diameter, area, laminar f Re of Fanning) in SI, of something round (d_mm) or rectangular (w_mm, h_mm)."""
    if e.get("d_mm") is not None and e.get("w_mm") is None and e.get("h_mm") is None:
        d = e["d_mm"] / 1e3
        return d, PI * d * d / 4, 16.0
    if e.get("w_mm") is not None and e.get("h_mm") is not None and e.get("d_mm") is None:
        w, h = e["w_mm"] / 1e3, e["h_mm"] / 1e3
        a = min(w, h) / max(w, h)
        return 2 * w * h / (w + h), w * h, 24 * (1 - 1.3553 * a + 1.9467 * a ** 2 - 1.7012 * a ** 3 + 0.9564 * a ** 4 - 0.2537 * a ** 5)      # Shah and London 1978
    raise ToolProblem(f"part {i + 1} of the line ({e['kind']}) needs either d_mm, or w_mm and h_mm")


def friction(re: float, rel: float, fre: float = 16.0) -> float:
    """Darcy friction factor. Ducts that are not round go through the laminar equivalent diameter of Jones 1976."""
    from fluids.friction import LAMINAR_TRANSITION_PIPE, friction_factor
    if re < LAMINAR_TRANSITION_PIPE:
        return 4 * fre / max(re, 1e-12)
    return friction_factor(re * 16 / fre, rel * fre / 16)


def _thick(x: float) -> float:
    """Idelchik's coefficient for the depth of a hole in diameters."""
    xs, ys = (0, .2, .4, .6, .8, 1, 1.2, 1.6, 2, 2.4), (1.35, 1.22, 1.10, .84, .42, .24, .16, .07, .06, .02)
    if x >= 2.4:
        return 0.0
    i = next(j for j in range(1, len(xs)) if x <= xs[j])
    return ys[i - 1] + (ys[i] - ys[i - 1]) * (x - xs[i - 1]) / (xs[i] - xs[i - 1])


def _drop(e: dict, i: int, q: float, s: Stuff, fresh: bool = True) -> dict:
    """Pressure lost in one part at a flow of q m3/s, with the speed it happens at."""
    from fluids import filters, fittings, flow_meter, packed_bed
    kind, rho, mu = e["kind"], s.rho, s.mu
    dyn = lambda v: rho * v * v / 2
    if kind in ("pipe", "duct"):
        dh, A, fre = _size(e, i)
        v = q / A
        re = rho * v * dh / mu
        rel = e.get("rough_mm", 0.0015) / 1e3 / dh
        if rel > 0.05:
            raise ToolProblem(f"part {i + 1}: a roughness of {e.get('rough_mm')} mm is more than 5 % of the {dh * 1e3:.3g} mm across. Take the narrower free width instead")
        L = e["length_mm"] / 1e3
        f = friction(re, rel, fre)
        dp = f * L / dh * dyn(v)
        if fresh and re > 0 and L > 0:                                                       # the run-in of laminar flow, Shah 1978. In a short pipe it counts beyond Re 2040 too
            x = L / dh / re
            K, C = (1.25, 2.12e-4) if fre == 16 else (0.674 + (1.43 - 0.674) * (24 - fre) / 9.773, 2.9e-4 if fre < 19 else 2.9e-5)
            app = 3.44 / math.sqrt(x) + (fre + K / 4 / x - 3.44 / math.sqrt(x)) / (1 + C / x / x)
            dp = max(dp, 4 * app / re * L / dh * dyn(v))
        return dict(drop_pa=dp, speed_m_s=v, reynolds=re, friction=f if re > 0 else None)
    if kind == "bend":
        dh, A, _ = _size(e, i)
        v = q / A
        re, ang, r = rho * v * dh / mu, float(e.get("angle", 90)), e.get("r_mm", 1.5 * dh * 1e3) / 1e3
        rel, hi = e.get("rough_mm", 0.0015) / 1e3 / dh, max(re, 1e4)
        if not 0 < ang <= 180:
            raise ToolProblem(f"part {i + 1}: a bend turns by more than 0 and up to 180 degrees, got {ang}")
        K = fittings.bend_miter(min(ang, 150.0), Di=dh, Re=hi) if r < 0.5 * dh else fittings.bend_rounded(Di=dh, angle=ang, rc=r, fd=friction(hi, rel))
        K += 800 * ang / 90 / max(re, 1e-9)                                                  # Hooper 1981: what slow flow adds
        return dict(drop_pa=K * dyn(v), speed_m_s=v, reynolds=re, k=K)
    if kind == "fitting":
        if e["name"] not in FT:
            raise ToolProblem(f"part {i + 1}: no fitting '{e['name']}'. There is {', '.join(FT)}. For anything else give kind='loss' with k, or kind='known' with pa and at_m3h")
        dh, A, _ = _size(e, i)
        v = q / A
        re = rho * v * dh / mu
        K = fittings.Hooper2K(dh / 0.0254, max(re, 1e-9), name=FT[e["name"]])
        return dict(drop_pa=K * dyn(v), speed_m_s=v, reynolds=re, k=K)
    if kind in ("entry", "exit", "loss"):
        if kind == "loss" and e.get("area_mm2"):
            A = e["area_mm2"] / 1e6
            dh = math.sqrt(4 * A / PI)
        else:
            dh, A, _ = _size(e, i)
        v = q / A
        re = rho * v * dh / mu
        K = 1.0 if kind == "exit" else float(e["k"]) if kind == "loss" else (fittings.entrance_rounded(dh, e["r_mm"] / 1e3) if e.get("r_mm") else 0.5) + 160 / max(re, 1e-9)
        return dict(drop_pa=K * dyn(v), speed_m_s=v, reynolds=re, k=K)
    if kind == "change":
        d1, d2, L = e["from_mm"] / 1e3, e["to_mm"] / 1e3, e.get("length_mm", 0) / 1e3
        d = min(d1, d2)
        v = q / (PI * d * d / 4)
        re = rho * v * d / mu
        if d1 == d2:
            return dict(drop_pa=0.0, speed_m_s=v, reynolds=re, k=0.0)
        up = d2 > d1
        a = (fittings.diffuser_conical(d1, d2, l=L, Re=max(re, 1e4)) if L else fittings.diffuser_sharp(d1, d2)) if up else \
            (fittings.contraction_conical(d1, d2, l=L, Re=max(re, 1e4)) if L else fittings.contraction_sharp(d1, d2))
        K = a + (0 if up else 160 / max(re, 1e-9))                                           # both are given for the speed in the narrow end
        return dict(drop_pa=K * dyn(v), speed_m_s=v, reynolds=re, k=K)
    if kind == "holes":
        d, n, t = e["hole_mm"] / 1e3, float(e.get("n", 1)), e.get("thick_mm", 0) / 1e3
        a = n * PI * d * d / 4
        share = a / (e["area_mm2"] / 1e6) if e.get("area_mm2") else 0.0
        if share >= 0.95:
            raise ToolProblem(f"part {i + 1}: {n:.0f} holes of {e['hole_mm']} mm are {share * 100:.0f} % of area_mm2: there is no plate left")
        v = q / a
        re = rho * v * d / mu
        K = 0.5 * (1 - share) + _thick(t / d) * math.sqrt(1 - share) * (1 - share) + (1 - share) ** 2          # Idelchik, plate with thick-edged holes
        dp = K * dyn(v) + 6 * PI * mu * v / d + (32 * mu * v * t / d / d if re < 2040 else friction(re, 1e-4) * t / d * dyn(v))      # Sampson's creeping flow, and the wall of the hole
        return dict(drop_pa=dp, speed_m_s=v, reynolds=re, k=dp / dyn(v) if v else None, open_share=share or None)
    if kind == "orifice":
        D, d = e["d_mm"] / 1e3, e["hole_mm"] / 1e3
        if not 0.1 <= d / D <= 0.75:
            raise ToolProblem(f"part {i + 1}: ISO 5167 measures with a hole of 0.1 to 0.75 of the pipe, got {d / D:.2f}. For a plain restriction use kind='holes'")
        v = q / (PI * d * d / 4)
        if v <= 0:
            return dict(drop_pa=0.0, speed_m_s=0.0, reynolds=0.0, signal_pa=0.0)
        C = flow_meter.C_Reader_Harris_Gallagher(D, d, rho, mu, q * rho, taps="D and D/2")
        sig = (1 - (d / D) ** 4) * (v / C) ** 2 * rho / 2
        lost = flow_meter.dP_orifice(D, d, sig + 1e5, 1e5, C)
        return dict(drop_pa=lost, speed_m_s=v, reynolds=rho * q / (PI * D * D / 4) * D / mu, signal_pa=sig)
    if kind == "screen":
        a, share = e["area_mm2"] / 1e6, float(e["open_share"])
        if not 0.05 <= share <= 0.8:
            raise ToolProblem(f"part {i + 1}: open_share of a wire screen is known from 0.05 to 0.8, got {share}")
        v, w = q / a, e["wire_mm"] / 1e3
        gap = w * math.sqrt(share) / (1 - math.sqrt(share))
        re = rho * v / share * gap / mu
        K = filters.round_edge_screen(share, max(re, 20)) * (1 if re >= 20 else 20 / max(re, 1e-9))
        return dict(drop_pa=K * dyn(v), speed_m_s=v / share, reynolds=re, k=K)
    if kind == "filter":
        a = e["area_mm2"] / 1e6
        v = q / a
        if e.get("permeability_m2") and e.get("thickness_mm"):
            t = e["thickness_mm"] / 1e3
            dp = mu / e["permeability_m2"] * t * v + e.get("inertia_1_m", 0) * t * dyn(v)
        elif e.get("pa") is not None and e.get("at_m_s"):
            n = float(e.get("power", 1))
            if not 0.9 <= n <= 2:
                raise ToolProblem(f"part {i + 1}: power is 1 for felt and paper and up to 2 for open mesh, got {n}")
            dp = e["pa"] * (v / e["at_m_s"]) ** n
        else:
            raise ToolProblem(f"part {i + 1}: a filter needs pa and at_m_s from its datasheet (pressure drop at a face speed), or permeability_m2 and thickness_mm")
        return dict(drop_pa=dp, speed_m_s=v, reynolds=None)
    if kind == "bed":
        a, void = e["area_mm2"] / 1e6, float(e.get("void", 0.4))
        if not 0.2 < void < 0.95:
            raise ToolProblem(f"part {i + 1}: void is the empty share of the bed, 0.36 to 0.45 for loose grains, got {void}")
        v, g = q / a, e["grain_mm"] / 1e3
        return dict(drop_pa=packed_bed.Ergun(g, void, v, rho, mu, e["depth_mm"] / 1e3) if v > 0 else 0.0, speed_m_s=v / void, reynolds=rho * v * g / mu / (1 - void))
    if kind == "known":
        if e.get("kv"):
            return dict(drop_pa=1e5 * (q * 3600 / e["kv"]) ** 2 * rho / 1000, speed_m_s=None, reynolds=None)
        if e.get("pa") is None or not e.get("at_m3h"):
            raise ToolProblem(f"part {i + 1}: 'known' needs pa and at_m3h (a pressure drop at a flow), or kv (m³/h of water at 1 bar)")
        return dict(drop_pa=e["pa"] * (q * 3600 / e["at_m3h"]) ** float(e.get("power", 2)), speed_m_s=None, reynolds=None)
    if kind == "rise":
        return dict(drop_pa=0.0 if s.gas else rho * G * e["height_mm"] / 1e3, speed_m_s=None, reynolds=None)
    raise AssertionError(kind)


def _checked(line, path="") -> list[dict]:
    if not isinstance(line, (list, tuple)) or not line:
        raise ToolProblem("line is a list of parts in the order of the flow, such as [{'kind': 'pipe', 'd_mm': 13, 'length_mm': 2000}]")
    out = []
    for i, e in enumerate(line):
        at = f"part {path}{i + 1} of the line"
        if not isinstance(e, dict) or e.get("kind") not in KINDS:
            raise ToolProblem(f"{at} needs a kind out of {', '.join(KINDS)}; got {e.get('kind') if isinstance(e, dict) else e!r}")
        need, may = KINDS[e["kind"]][0].split(), KINDS[e["kind"]][1].split()
        odd, miss = set(e) - {"kind", "title", *need, *may}, [k for k in need if e.get(k) is None]
        if odd or miss:
            raise ToolProblem(f"{at} ({e['kind']})" + (f" misses {', '.join(miss)}" if miss else "") + (f" does not know {', '.join(sorted(odd))}" if odd else "") + f". It takes {', '.join(need) or 'nothing'}" +
                              (f", and may have {', '.join(may)}" if may else ""))
        for k, v in e.items():
            if k in ("kind", "title", "name", "branches") or v is None:
                continue
            if not isinstance(v, (int, float)) or not math.isfinite(v) or (v <= 0 and k not in ("height_mm", "rough_mm", "r_mm", "length_mm", "thick_mm", "k", "inertia_1_m", "pa")) or (v < 0 and k != "height_mm"):
                raise ToolProblem(f"{at} ({e['kind']}): {k} = {v!r} does not work, it has to be a number above 0")
        e = dict(e)
        if e["kind"] == "parallel":
            if len(e["branches"]) < 2:
                raise ToolProblem(f"{at}: 'parallel' takes two or more branches, each a line of its own")
            e["branches"] = [_checked(b, f"{path}{i + 1}.{j + 1}.") for j, b in enumerate(e["branches"])]
        out.append(e)
    return out


def _line(line: list, q: float, s: Stuff) -> tuple[float, list[dict]]:
    total, rows, last = 0.0, [], None
    for i, e in enumerate(line):
        if e["kind"] == "parallel":
            dp, qs = _split(e["branches"], q, s)
            r = dict(drop_pa=dp, speed_m_s=None, reynolds=None, branches=[dict(flow_m3h=x * 3600, share=x / q if q else None, parts=_line(b, x, s)[1]) for b, x in zip(e["branches"], qs)])
        else:
            size = tuple(e.get(k) for k in ("d_mm", "w_mm", "h_mm")) if e["kind"] in ("pipe", "duct") else None
            r = _drop(e, i, q, s, fresh=size != last)
            last = size
        total += r["drop_pa"]
        rows.append(dict(kind=e["kind"], title=e.get("title") or e.get("name") or e["kind"], **r))
    return total, rows


def _solve(f, target: float, start: float) -> float:
    """The flow at which a rising f(q) reaches target. Pressure goes with a power of the flow, so a secant in logarithms gets there in a few steps;
    a jump from laminar to turbulent on the way is left to bisection."""
    f0 = f(0.0)
    if f0 >= target:
        return 0.0
    q, n, last = start, 1.8, None
    lo, hi = 0.0, math.inf
    for _ in range(40):
        y = (f(q) - f0) / (target - f0)
        if abs(y - 1) < 1e-10:
            return q
        lo, hi = (max(lo, q), hi) if y < 1 else (lo, min(hi, q))
        if last and y > 0 and y != last[1]:
            n = min(max(math.log(y / last[1]) / math.log(q / last[0]), 0.8), 2.5)
        last = (q, y) if y > 0 else None
        new = q * min(max(y, 1e-12) ** (-1 / n), 1e3)
        q = new if lo < new < hi else (lo + hi) / 2 if hi < math.inf else q * 10
        if hi < math.inf and (hi - lo <= 1e-13 * hi or q in (lo, hi)):
            return q
    if hi == math.inf:
        raise ToolProblem("no flow is big enough to use up that pressure: something in the line that resists is missing")
    from scipy.optimize import brentq
    return brentq(lambda x: f(x) - target, lo, hi, xtol=hi * 1e-12, rtol=1e-10, maxiter=200)


def _split(branches, q, s):
    """Pressure over branches in parallel and the flow in each."""
    if q <= 0:
        return min(_line(b, 0.0, s)[0] for b in branches), [0.0] * len(branches)
    now = [q / len(branches)] * len(branches)

    def through(dp):
        for i, b in enumerate(branches):
            now[i] = _solve(lambda x: _line(b, x, s)[0], dp, now[i] or q / len(branches))
        return sum(now)
    dp = _solve(through, q, min(_line(b, q / len(branches), s)[0] for b in branches) or 1.0)
    through(dp)
    return dp, list(now)


def _curve(points) -> tuple[list, list]:
    try:
        pts = sorted((float(a), float(b)) for a, b in points)
    except (TypeError, ValueError):
        raise ToolProblem("curve is a list of (m³/h, Pa) points off the fan's or pump's datasheet, such as [(0, 60), (40, 35), (80, 0)]. One metre of water is 9807 Pa") from None
    if len(pts) < 2 or len({a for a, _ in pts}) < len(pts) or pts[0][0] < 0:
        raise ToolProblem("curve needs at least two points with different flows of 0 or more")
    return [a for a, _ in pts], [b for _, b in pts]


def pipes(work: Path, line: list | None = None, flow_m3h: float | None = None, pressure_pa: float | None = None, curve: list | None = None, fluid: str | dict = "air", temp_c: float = 20.0,
          pressure_bar: float = 1.01325, pct: float | None = None, fall: dict | None = None, heat: dict | None = None) -> dict:
    """Pressure drop and flow through pipes, ducts, fittings and filters; where a fan or pump settles; terminal speed; heat transfer coefficients. Textbook correlations, milliseconds.

    Give ONE of line, fall, heat. fluid is a name ("air", "water", "ethylene glycol" with pct=30, ... as in the tool `fluid`) at temp_c and pressure_bar (absolute),
    or {"density_kg_m3", "viscosity_pa_s"} for anything else.

    line: the parts in the order of the flow, with ONE of flow_m3h (gives the pressure), pressure_pa (gives the flow) or curve (fan or pump: [(m3/h, Pa), ...], gives both).  1 l/min = 0.06 m3/h.
      {"kind": "pipe", "d_mm": inner, "length_mm", "rough_mm": 0.0015}        roughness: plastic or drawn tube 0.0015, steel 0.045, printed 0.02 to 0.1, galvanised 0.15, flexible hose 1
      {"kind": "duct", "w_mm", "h_mm", "length_mm", "rough_mm"}               rectangular, from wide slots to square
      {"kind": "bend", "d_mm" or "w_mm" and "h_mm", "angle": 90, "r_mm": radius of the centre line, 0 for a sharp corner, 1.5 d if left out}
      {"kind": "entry", "d_mm" or "w_mm" and "h_mm", "r_mm": rounding of the edge}   out of a room or tank;   {"kind": "exit", "d_mm" or "w_mm" and "h_mm"}   into one: the speed is lost
      {"kind": "change", "from_mm", "to_mm", "length_mm": of the cone, 0 for a step}
      {"kind": "holes", "hole_mm", "n": 1, "thick_mm": 0, "area_mm2": of the duct in front, leave out for open space}     orifice, perforated plate, grille, nozzle plate
      {"kind": "orifice", "hole_mm", "d_mm": pipe}                             to measure flow, ISO 5167: signal_pa is what the gauge sees
      {"kind": "screen", "area_mm2", "wire_mm", "open_share": 0.05 to 0.8}
      {"kind": "filter", "area_mm2": of the medium, unfolded, "pa", "at_m_s": datasheet drop at a face speed, "power": 1}  or  {"permeability_m2", "thickness_mm", "inertia_1_m"} (Darcy)
      {"kind": "bed", "area_mm2", "depth_mm", "grain_mm", "void": 0.4}         sand, beads, granules (Ergun)
      {"kind": "fitting", "name", "d_mm"}                                      gate/ball/globe/angle/diaphragm/butterfly/check/lift check valve, tee through, tee side, elbow, elbow 45
      {"kind": "known", "pa", "at_m3h", "power": 2}  or  {"kv": m3/h of water at 1 bar};   {"kind": "loss", "k", "d_mm"};   {"kind": "rise", "height_mm"}   liquids only
      {"kind": "parallel", "branches": [[parts], [parts], ...]}                the flow splits so that every branch loses the same
    Returns drop_pa, flow_m3h, flow_l_min, flow_kg_s, max_speed_m_s, fluid_w (pressure times flow: divide by the efficiency for the shaft), parts [{kind, title, drop_pa, speed_m_s, reynolds, ...}],
    system {flow_m3h, line_pa, curve_pa} for d.chart. The drop is of total pressure: from room to room add an entry and an exit.

    fall: {"d_mm", "density_kg_m3"} for a sphere (drop, bead, bubble), or {"mass_g", "cd", "area_mm2"} for any other body. Returns speed_m_s, up (True if it rises), reynolds, cd.

    heat: {"kind": ..., sizes, "surface_c": of the wall, "area_mm2": if watts are wanted for another area}, with temp_c the fluid's temperature. Kinds with their sizes:
      blown at speed_m_s:  "plate along" length_mm (width_mm);  "cylinder across" d_mm (length_mm);  "sphere" d_mm;  "in pipe" d_mm, length_mm;  "in duct" w_mm, h_mm, length_mm
      still fluid:         "plate upright" height_mm (width_mm);  "plate up", "plate down" w_mm, l_mm: which way the plate faces;  "cylinder lying" d_mm (length_mm);  "cylinder upright" d_mm, height_mm;
                           "sphere still" d_mm;  "fins upright" gap_mm, height_mm
    Returns h_w_m2k, watts (h times area times temperature difference, None without an area), nusselt, reynolds or rayleigh. Radiation is not in it.
    """
    given = [n for n, v in (("line", line), ("fall", fall), ("heat", heat)) if v is not None]
    if len(given) != 1:
        raise ToolProblem(f"give exactly one of line, fall and heat, got {' and '.join(given) or 'none'}")
    if heat is not None:
        return _heat(heat, fluid, temp_c, pressure_bar, pct)
    s = Stuff(fluid, temp_c, pressure_bar, pct)
    if fall is not None:
        return _fall(fall, s)
    how = [n for n, v in (("flow_m3h", flow_m3h), ("pressure_pa", pressure_pa), ("curve", curve)) if v is not None]
    if len(how) != 1:
        raise ToolProblem(f"line needs exactly one of flow_m3h, pressure_pa and curve, got {' and '.join(how) or 'none'}")
    parts, warn = _checked(line), []
    f = lambda q: _line(parts, q, s)[0]
    if flow_m3h is not None:
        if not flow_m3h >= 0:
            raise ToolProblem(f"flow_m3h has to be 0 or more, got {flow_m3h}")
        q = flow_m3h / 3600
    elif pressure_pa is not None:
        q = _solve(f, float(pressure_pa), 1e-4)
        if q == 0:
            warn.append(f"nothing flows: {pressure_pa:g} Pa do not lift the liquid, which takes {f(0.0):.0f} Pa")
    else:
        q, more = _working(f, *_curve(curve))
        warn += more
    dp, rows = _line(parts, q, s)
    flat = [r for r in _flat(rows)]
    vmax = max((r["speed_m_s"] for r in flat if r["speed_m_s"] is not None), default=None)
    odd = [r["title"] for r in flat if r["kind"] in ("pipe", "duct") and r["reynolds"] and 2000 < r["reynolds"] < 4000]
    if odd:
        warn.append(f"{odd[0]}: Reynolds {next(r['reynolds'] for r in flat if r['title'] == odd[0] and r['reynolds']):.0f} lies between laminar and turbulent, where the friction can be up to 40 % lower or higher")
    P = pressure_bar * 1e5
    if s.gas and dp > P:
        raise ToolProblem(f"this line loses {dp / 1e5:.3g} bar, more than the {pressure_bar:g} bar that the gas has. The gas would expand and choke, which this tool does not work out")
    if s.gas and dp > 0.1 * P:
        warn.append(f"the gas loses {dp / P * 100:.0f} % of its pressure and expands on the way, which is left out: expect more pressure drop, and trust this to about {dp / P * 50:.0f} %")
    if s.gas and vmax and vmax > 0.3 * (s.sound or 340):
        warn.append(f"{vmax:.0f} m/s is over 0.3 of the speed of sound, too fast for these formulas")
    if not s.gas and vmax and s.boils and s.rho * vmax ** 2 / 2 > P - s.boils * 1e5:
        warn.append(f"at {vmax:.1f} m/s the pressure can fall to where the liquid boils (cavitation): make the narrowest place wider or raise the pressure")
    if s.gas and any(e["kind"] == "rise" for e in parts):
        warn.append("rise is left out for a gas: only the difference in density to the air outside would count")
    top = max(q * 1.5, max((a for a, _ in curve), default=0) / 3600 if curve else 0)
    qs = [top * i / 16 for i in range(17)] if top > 0 else []
    sys_ = dict(flow_m3h=[x * 3600 for x in qs], line_pa=[f(x) for x in qs])
    if curve:
        c, xs = _interp(*_curve(curve)), _curve(curve)[0]
        sys_["curve_pa"] = [c(x * 3600) if xs[0] <= x * 3600 <= xs[-1] + 1e-9 else None for x in qs]
    return dict(drop_pa=dp, flow_m3h=q * 3600, flow_l_min=q * 6e4, flow_kg_s=q * s.rho, max_speed_m_s=vmax, fluid_w=dp * q, parts=rows, system=sys_, density_kg_m3=s.rho, viscosity_pa_s=s.mu, warnings=warn)


def _flat(rows):
    for r in rows:
        if "branches" in r:
            for b in r["branches"]:
                yield from _flat(b["parts"])
        else:
            yield r


def _interp(xs, ys):
    """A smooth curve through the points that never overshoots."""
    from scipy.interpolate import PchipInterpolator
    if len(xs) == 2:
        return lambda x: ys[0] + (ys[1] - ys[0]) * (x - xs[0]) / (xs[1] - xs[0])
    p = PchipInterpolator(xs, ys)
    return lambda x: float(p(x))


def _working(f, xs, ys) -> tuple[float, list[str]]:
    """Where the line meets the curve: m3/s and warnings."""
    from scipy.optimize import brentq
    c = _interp(xs, ys)
    g = lambda x: c(x) - f(x / 3600)
    n = 1 if all(b <= a for a, b in zip(ys, ys[1:])) else 60                                 # a curve that only falls meets the line once
    grid = [xs[0] + (xs[-1] - xs[0]) * i / n for i in range(n + 1)]
    v = [g(x) for x in grid]
    if v[0] <= 0:
        if xs[0] > 0:
            raise ToolProblem(f"at the first point of the curve ({xs[0]:g} m³/h, {ys[0]:g} Pa) the line already needs {f(xs[0] / 3600):.3g} Pa: give the curve from flow 0")
        return 0.0, [f"nothing flows: at zero flow the line needs {f(0.0):.3g} Pa and the curve gives {ys[0]:.3g} Pa"]
    hits = [i for i in range(n) if v[i] > 0 >= v[i + 1] or v[i] <= 0 < v[i + 1]]
    if not hits:
        raise ToolProblem(f"the curve ends at {xs[-1]:g} m³/h with {ys[-1]:g} Pa, where the line needs only {f(xs[-1] / 3600):.3g} Pa. Give the curve down to 0 Pa")
    q = brentq(g, grid[hits[-1]], grid[hits[-1] + 1], xtol=1e-12 + 1e-10 * xs[-1])
    warn = [f"the line meets the curve in {len(hits)} places, so the flow can jump between them. This is the one with the most flow"] if len(hits) > 1 else []
    if c(min(q * 1.02, xs[-1])) > c(q * 0.98 if q * 0.98 > xs[0] else xs[0]) + 1e-9:
        warn.append("here the curve rises with the flow (a stalled fan): it can surge and be loud")
    return q / 3600, warn


def _fall(e: dict, s: Stuff) -> dict:
    from fluids.drag import drag_sphere
    odd = set(e) - {"d_mm", "density_kg_m3", "mass_g", "cd", "area_mm2"}
    if odd:
        raise ToolProblem(f"fall does not know {', '.join(sorted(odd))}: it takes d_mm and density_kg_m3 or mass_g for a sphere, or mass_g, cd and area_mm2")
    if e.get("d_mm") and (e.get("density_kg_m3") or e.get("mass_g")) and not e.get("cd"):
        d = e["d_mm"] / 1e3
        vol = PI * d ** 3 / 6
        m, A = e["mass_g"] / 1e3 if e.get("mass_g") else e["density_kg_m3"] * vol, PI * d * d / 4
        w, cd = (m - s.rho * vol) * G, None
        L = d
    elif e.get("mass_g") and e.get("cd") and (e.get("area_mm2") or e.get("d_mm")):
        A = e["area_mm2"] / 1e6 if e.get("area_mm2") else PI * (e["d_mm"] / 1e3) ** 2 / 4
        w, cd, L = e["mass_g"] / 1e3 * G, float(e["cd"]), math.sqrt(4 * A / PI)
    else:
        raise ToolProblem("fall needs d_mm with density_kg_m3 or mass_g for a sphere, or mass_g, cd and area_mm2 for another body")
    warn = []
    if w == 0:
        return dict(speed_m_s=0.0, up=False, reynolds=0.0, cd=None, warnings=["it floats"])
    re_of = lambda v: s.rho * v * L / s.mu
    C = lambda v: cd if cd is not None else drag_sphere(max(re_of(v), 1e-12))
    v = _solve(lambda v: s.rho * v * v / 2 * A * C(v) if v > 0 else 0.0, abs(w), 1e-3)
    if cd is None and re_of(v) > 2e5:
        warn.append(f"Reynolds {re_of(v):.3g}: a smooth sphere loses about two thirds of its drag somewhere between 2e5 and 4e5, so it can be a good deal faster")
    if cd is None and w < 0 and re_of(v) > 300 and s.rho > 100:
        warn.append("a bubble or light ball this size wobbles and zigzags, so it is slower than this")
    if cd is None and w > 0 and s.rho < 20 and e.get("density_kg_m3", 0) < 1500 and e["d_mm"] > 2.5 and 900 < e.get("density_kg_m3", 0) < 1100:
        warn.append("a falling drop of water this size flattens: rain does not fall faster than about 9 m/s")
    if s.gas and v > 100:
        warn.append(f"{v:.0f} m/s is too fast to leave out the compression of the air")
    return dict(speed_m_s=v, up=w < 0, reynolds=re_of(v), cd=C(v), warnings=warn)


HEAT = {"plate along": ("length_mm speed_m_s", "width_mm"), "cylinder across": ("d_mm speed_m_s", "length_mm"), "sphere": ("d_mm speed_m_s", ""), "in pipe": ("d_mm length_mm speed_m_s", ""),
        "in duct": ("w_mm h_mm length_mm speed_m_s", ""), "plate upright": ("height_mm surface_c", "width_mm"), "plate up": ("w_mm l_mm surface_c", ""), "plate down": ("w_mm l_mm surface_c", ""),
        "cylinder lying": ("d_mm surface_c", "length_mm"), "cylinder upright": ("d_mm height_mm surface_c", ""), "sphere still": ("d_mm surface_c", ""), "fins upright": ("gap_mm height_mm surface_c", "")}


def _heat(e: dict, fluid, temp_c, bar, pct) -> dict:
    import ht
    kind = e.get("kind")
    if kind not in HEAT:
        raise ToolProblem(f"heat needs a kind out of {', '.join(HEAT)}; got {kind!r}")
    need, may = HEAT[kind][0].split(), [*HEAT[kind][1].split(), "surface_c", "area_mm2"]
    odd, miss = set(e) - {"kind", *need, *may}, [k for k in need if e.get(k) is None]
    if odd or miss:
        raise ToolProblem(f"heat, {kind}:" + (f" misses {', '.join(miss)}" if miss else "") + (f" does not know {', '.join(sorted(odd))}" if odd else "") + f". It takes {', '.join(need)}, and may have {', '.join(may)}")
    for k, v in e.items():
        if k.endswith(("_mm", "_mm2", "_m_s")) and v is not None and not v > 0:
            raise ToolProblem(f"heat, {kind}: {k} has to be above 0, got {v}")
    ts = e.get("surface_c")
    film = temp_c if ts is None or kind in ("in pipe", "in duct") else (ts + temp_c) / 2
    s = Stuff(fluid, film, bar, pct)
    if s.k is None or s.cp is None:
        raise ToolProblem("for heat the fluid also needs conductivity_w_mk and cp_j_kgk")
    m = {k[:-3]: v / 1e3 for k, v in e.items() if k.endswith("_mm")}
    pr, nu, warn, A = s.mu * s.cp / s.k, s.mu / s.rho, [], None
    if "speed_m_s" in need:
        v = e["speed_m_s"]
        L = m.get("d") or (2 * m["w"] * m["h"] / (m["w"] + m["h"]) if kind == "in duct" else m["length"])
        re = v * L / nu
        out = dict(reynolds=re)
        if kind == "plate along":
            Nu = ht.Nu_horizontal_plate_laminar_Baehr(re, pr) if re < 5e5 else (0.037 * re ** 0.8 - 871) * pr ** (1 / 3)          # Incropera 7.38, turbulent from Re 5e5
            A = L * m["width"] if "width" in m else None
            if 1e5 < re < 1e6:
                warn.append(f"Reynolds {re:.2g}: the flow may already be turbulent, which carries off up to two times as much heat")
        elif kind == "cylinder across":
            Nu, A = ht.Nu_cylinder_Churchill_Bernstein(re, pr), PI * L * m["length"] if "length" in m else None
        elif kind == "sphere":
            Nu, A = 2 + (0.4 * re ** 0.5 + 0.06 * re ** (2 / 3)) * pr ** 0.4, PI * L * L                                         # Whitaker 1972
        else:
            x = m["length"]
            if kind == "in duct" and re < 2300:
                Nu = max(ht.Nu_laminar_rectangular_Shan_London(min(m["w"], m["h"]) / max(m["w"], m["h"])), ht.Nu_conv_internal(re, pr, x=x, Di=L) * 2.98 / 3.66)
            else:
                Nu = ht.Nu_conv_internal(re, pr, x=x, Di=L)
            A = PI * L * x if kind == "in pipe" else 2 * (m["w"] + m["h"]) * x
            if 2300 <= re < 1e4:
                warn.append(f"Reynolds {re:.0f} lies between laminar and turbulent: trust this to about 30 %")
        if ts is not None and s.beta and kind not in ("in pipe", "in duct"):
            ri = G * s.beta * abs(ts - temp_c) * L / v ** 2
            if ri > 0.3:
                warn.append(f"the wind is so weak that the rising warm fluid matters as well (Richardson {ri:.2g}): also work out the still-fluid kind and take the larger")
    else:
        if ts == temp_c:
            raise ToolProblem("still fluid moves only because of a temperature difference, and surface_c equals temp_c")
        if s.beta is None:
            raise ToolProblem(f"for still fluid the expansion is needed and is not known for this fluid: give fluid as numbers with expansion_1_k")
        hot = (ts > temp_c) == (s.beta > 0)
        gr = lambda L: G * abs(s.beta) * abs(ts - temp_c) * L ** 3 / nu ** 2
        if kind == "plate upright":
            L = m["height"]
            Nu, A = ht.Nu_vertical_plate_Churchill(pr, gr(L)), L * m["width"] if "width" in m else None
        elif kind in ("plate up", "plate down"):
            A = m["w"] * m["l"]
            L = A / 2 / (m["w"] + m["l"])
            Nu, ra = ht.Nu_horizontal_plate_McAdams(pr, gr(L), buoyancy=hot == (kind == "plate up")), gr(L) * pr
            if not 1e4 < ra < 1e11:
                warn.append(f"Rayleigh {ra:.2g} lies outside 1e4 to 1e11, where the formula was measured")
        elif kind == "cylinder lying":
            L = m["d"]
            Nu, A = ht.Nu_horizontal_cylinder_Churchill_Chu(pr, gr(L)), PI * L * m["length"] if "length" in m else None
        elif kind == "cylinder upright":
            L = m["height"]
            Nu, A = ht.Nu_vertical_cylinder(pr, gr(L), L=L, D=m["d"]), PI * m["d"] * L
        elif kind == "sphere still":
            L = m["d"]
            Nu, A = ht.Nu_sphere_Churchill(pr, gr(L)), PI * L * L
        else:                                                                                # Bar-Cohen and Rohsenow 1984, both walls at one temperature; h is for the wall against the fluid outside
            L = m["gap"]
            el = gr(L) * pr * L / m["height"]
            Nu = (576 / el ** 2 + 2.873 / math.sqrt(el)) ** -0.5
            best = 2.714 / (el / L ** 4) ** 0.25
            warn += [f"the gap that gets rid of the most heat from fins this high is about {best * 1e3:.1f} mm"] if not 0.6 < L / best < 1.6 else []
        out = dict(rayleigh=gr(L) * pr) | (dict(best_gap_mm=best * 1e3) if kind == "fins upright" else {})
    h = Nu * s.k / L
    area = e["area_mm2"] / 1e6 if e.get("area_mm2") else A
    return dict(h_w_m2k=h, watts=h * area * (ts - temp_c) if area and ts is not None else None, area_mm2=area * 1e6 if area else None, nusselt=Nu, **out, prandtl=pr, film_c=film, warnings=warn)


def cases(call) -> list[Case]:
    mu, d, L, Q = 0.1, 0.010, 5.0, 1e-5
    oil = dict(density_kg_m3=900, viscosity_pa_s=mu)
    lam = call([dict(kind="pipe", d_mm=10, length_mm=5000)], flow_m3h=Q * 3600, fluid=oil)
    crude = dict(density_kg_m3=900, viscosity_pa_s=900 * 1e-5)
    white = call([dict(kind="pipe", d_mm=200, length_mm=500e3, rough_mm=0.26)], flow_m3h=0.2 * 3600, fluid=crude)
    back = call([dict(kind="pipe", d_mm=200, length_mm=500e3, rough_mm=0.26)], pressure_pa=white["drop_pa"], fluid=crude)
    re = lambda re_, rel: call([dict(kind="pipe", d_mm=100, length_mm=1e6, rough_mm=100 * rel)], flow_m3h=re_ * 1e-6 * math.pi / 4 * 0.1 * 3600, fluid=dict(density_kg_m3=1000, viscosity_pa_s=1e-3))["parts"][0]["friction"]
    sq = call([dict(kind="duct", w_mm=10, h_mm=10, length_mm=1e5)], flow_m3h=0.01 * 1e-4 * 3600, fluid=dict(density_kg_m3=900, viscosity_pa_s=0.01))
    duo = call([dict(kind="parallel", branches=[[dict(kind="pipe", d_mm=4, length_mm=50000)], [dict(kind="pipe", d_mm=8, length_mm=50000)]])], flow_m3h=0.01, fluid=dict(density_kg_m3=900, viscosity_pa_s=0.1))
    fan = call([dict(kind="known", pa=40, at_m3h=100)], curve=[(0, 60), (100, 0)])
    water = dict(density_kg_m3=998.2, viscosity_pa_s=1.0016e-3)
    q = 5e-3 * 3600
    iso, plate = call([dict(kind="orifice", hole_mm=50, d_mm=100)], flow_m3h=q, fluid=water), call([dict(kind="holes", hole_mm=50, area_mm2=math.pi * 2500)], flow_m3h=q, fluid=water)
    grain = call(fall=dict(d_mm=0.05, density_kg_m3=2650), fluid=water)
    ball = call(fall=dict(d_mm=40, mass_g=2.7))
    rod = call(heat=dict(kind="cylinder across", d_mm=12.7, speed_m_s=10, surface_c=128.4), temp_c=26.2)
    glass = call(heat=dict(kind="plate upright", height_mm=710, width_mm=1020, surface_c=232), temp_c=23)
    return [Case("Laminar flow in a tube", lam["drop_pa"], 128 * mu * L * Q / math.pi / d ** 4, 0.01, "Hagen and Poiseuille", "Pa"),
            Case("Oil in a 200 mm cast iron pipe, 500 m: head", white["drop_pa"] / 900 / 9.80665, 117, 0.02, "White, Fluid Mechanics, example 6.7", "m"), Case("the same, asked for the flow", back["flow_m3h"], 720, 1e-3, "the same problem backwards", "m³/h"),
            Case("Moody chart, Re 1e5, roughness 0.001: friction factor", re(1e5, 1e-3), 0.0222, 0.01, "Moody 1944, Colebrook's equation", ""), Case("Moody chart, Re 1e6, smooth: friction factor", re(1e6, 0), 0.01165, 0.01, "Moody 1944", ""),
            Case("Square duct, laminar: f times Re", sq["parts"][0]["friction"] * sq["parts"][0]["reynolds"], 56.91, 0.005, "Shah and London 1978", ""),
            Case("Two tubes side by side, one twice as wide: flow ratio", duo["parts"][0]["branches"][1]["share"] / duo["parts"][0]["branches"][0]["share"], 16, 0.01, "Hagen and Poiseuille, d⁴", ""),
            Case("Straight fan curve against a square law: flow", fan["flow_m3h"], 100 * (-60 + math.sqrt(3600 + 4 * 40 * 60)) / 80, 0.001, "quadratic equation", "m³/h"),
            Case("Hole of half the pipe's width: lasting pressure loss", plate["drop_pa"], iso["drop_pa"], 0.05, "Idelchik's formula against ISO 5167-2", "Pa"),
            Case("Grain of sand of 0.05 mm sinking in water", grain["speed_m_s"], (2650 - 998.2) * 9.80665 * (5e-5) ** 2 / 18 / 1.0016e-3, 0.03, "Stokes' law", "m/s"),
            Case("Table tennis ball: drag coefficient at its terminal speed", ball["cd"], 0.42, 0.08, "standard drag curve of the sphere at Re 24000, Clift, Grace and Weber 1978", ""),
            Case("Cylinder in a wind of 10 m/s: h", rod["h_w_m2k"], 102, 0.10, "measured, Incropera, example 7.4", "W/m²K"), Case("Glass fire screen in still air: heat", glass["watts"], 1060, 0.03, "Incropera, example 9.2", "W")]


TOOL = Tool(id="pipes", title="Pipes, ducts, fans, falling bodies and convection", field="fluid", call=pipes, engine="fluids + ht", licence="MIT", url="https://github.com/CalebBell/fluids",
            version=lambda: package_version("ht") and f"{package_version('fluids')}, ht {package_version('ht')}, CoolProp {package_version('CoolProp')}", install="uv add fluids ht coolprop", fast=True, cases=cases,
            example='''r = d.tools.pipes([{"kind": "entry", "w_mm": 80, "h_mm": 40}, {"kind": "filter", "area_mm2": 20000, "pa": 30, "at_m_s": 0.5}, {"kind": "duct", "w_mm": 80, "h_mm": 40, "length_mm": 300}, {"kind": "exit", "w_mm": 80, "h_mm": 40}],
                  curve=[(0, 60), (30, 48), (60, 30), (90, 0)], temp_c=30)
d.check("air", "Air through the box", r.flow_m3h, at_least=40, unit="m³/h", domain="fluid", how="fan curve against the ducts and the filter")
d.chart("fan", "Fan against the box", r.system["flow_m3h"], {"box": r.system["line_pa"], "fan": r.system["curve_pa"]}, "flow", "m³/h", "pressure", "Pa")
h = d.tools.pipes(heat={"kind": "plate upright", "height_mm": 120, "width_mm": 80, "surface_c": 60}, temp_c=25)''',
            limits="Steady flow, gases without expansion, fittings far enough apart not to disturb each other (about ten diameters). Fittings are good to about 20 %, friction to 5 %, heat transfer to 20 %.")
