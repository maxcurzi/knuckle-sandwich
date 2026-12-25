"""Sound: levels and sums, walls and enclosures, absorbers, resonators, rooms, and loudspeakers in their boxes. Closed formulas from the textbooks, in numpy."""
from __future__ import annotations

import inspect
import math
from pathlib import Path

import numpy as np

from . import Case, Tool, ToolProblem, package_version

RHO, C = 1.204, 343.2                                    # air at 20 °C
THIRDS = (50, 63, 80, 100, 125, 160, 200, 250, 315, 400, 500, 630, 800, 1000, 1250, 1600, 2000, 2500, 3150, 4000, 5000)
OCTAVES = (63, 125, 250, 500, 1000, 2000, 4000, 8000)


def _pos(name: str, v, zero: bool = False) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ToolProblem(f"{name} has to be a number, got {v!r}") from None
    if not math.isfinite(x) or x < 0 or (x == 0 and not zero):
        raise ToolProblem(f"{name} has to be above zero, got {v!r}")
    return x


def _list(a, digits: int = 5) -> list:
    return [float(f"{float(x):.{digits}g}") for x in a]


def _sum(db) -> float:
    a = np.atleast_1d(np.array(db, float))
    return float(10 * np.log10((10 ** (a / 10)).sum())) if len(a) else -math.inf


def _weights(f):
    """A and C weighting in dB, the analogue formulas of IEC 61672-1."""
    s = np.atleast_1d(np.array(f, float)) ** 2
    c = 12194.217 ** 2 * s / ((s + 20.598997 ** 2) * (s + 12194.217 ** 2))
    a = c * s / np.sqrt((s + 107.65265 ** 2) * (s + 737.86223 ** 2))
    return 20 * np.log10(a) + 1.9997, 20 * np.log10(c) + 0.0619


def _bands(d, name: str):
    if not isinstance(d, dict) or not d:
        raise ToolProblem(f"{name} is a dict of frequency in Hz to dB: {{125: 60, 250: 62, 500: 58}}")
    f = np.array([_pos(f"a frequency in {name}", k) for k in d])
    o = np.argsort(f)
    return f[o], np.array([float(v) for v in d.values()])[o]


def _air(f, t_c: float = 20.0, humidity: float = 50.0):
    """dB per metre that the air itself takes, ISO 9613-1 at sea level."""
    f, T, T0 = np.atleast_1d(np.array(f, float)), t_c + 273.15, 293.15
    h = humidity * 10 ** (-6.8346 * (273.16 / T) ** 1.261 + 4.6151)
    fo, fn = 24 + 4.04e4 * h * (0.02 + h) / (0.391 + h), (T / T0) ** -0.5 * (9 + 280 * h * math.exp(-4.170 * ((T / T0) ** (-1 / 3) - 1)))
    return 8.686 * f ** 2 * (1.84e-11 * (T / T0) ** 0.5 + (T / T0) ** -2.5 * (0.01275 * math.exp(-2239.1 / T) / (fo + f ** 2 / fo) + 0.1068 * math.exp(-3352.0 / T) / (fn + f ** 2 / fn)))


# ------------------------------------------------------------------ levels
def level(sources: list, at: tuple = (0, 0, 0), volume_m3: float | None = None, surface_m2: float | None = None, alpha: float | None = None, humidity: float = 50, t_c: float = 20) -> dict:
    if isinstance(sources, dict):
        sources = [sources]
    P, out, room, bands = _point(at, "at"), [], None, None
    if any(x is not None for x in (volume_m3, surface_m2, alpha)):
        if surface_m2 is None or alpha is None:
            raise ToolProblem("sound in a room needs surface_m2 (walls, floor and ceiling together) and alpha (their mean absorption, 0 to 1)")
        a = _pos("alpha", alpha)
        if a >= 1:
            raise ToolProblem(f"alpha lies between 0 and 1, got {alpha}")
        room = _pos("surface_m2", surface_m2) * a / (1 - a)
    for i, s in enumerate(sources):
        w = f"source {i + 1}"
        odd = [k for k in s if k not in ("name", "lw_db", "lp_db", "lp_at_m", "at", "distance_m", "q")]
        if odd:
            raise ToolProblem(f"{w} has no '{odd[0]}'. It takes name, lw_db or lp_db with lp_at_m, at=(x, y, z) in m or distance_m, and q")
        if (s.get("lw_db") is None) == (s.get("lp_db") is None):
            raise ToolProblem(f"{w} needs lw_db (sound power level) or lp_db with lp_at_m (sound pressure level, and the distance it was measured at in the open)")
        q = _pos("q", s.get("q", 1))
        d = _pos(f"distance_m of {w}", s["distance_m"]) if s.get("distance_m") is not None else float(np.linalg.norm(_point(s.get("at", (0, 0, 0)), w) - P))
        if d <= 0:
            raise ToolProblem(f"{w} sits where you listen: give its place with at=(x, y, z) in m, or distance_m")
        v = s.get("lw_db", s.get("lp_db"))
        f, x = _bands(v, f"the levels of {w}") if isinstance(v, dict) else (None, np.array([float(v)]))
        if bands is not None and (f is None) != (bands is False) or (bands is not None and f is not None and list(f) != list(bands)):
            raise ToolProblem("give every source either one level or levels in the same bands")
        bands = f if f is not None else False
        lw = x if s.get("lw_db") is not None else x - 10 * np.log10(q / (4 * math.pi * _pos(f"lp_at_m of {w}", s.get("lp_at_m", 1)) ** 2) * RHO * C / 400)
        direct = lw + 10 * np.log10(q / (4 * math.pi * d ** 2) * RHO * C / 400) - (_air(f, t_c, humidity) * d if f is not None else 0)
        out.append(dict(name=s.get("name", f"source {i + 1}"), lw=lw, direct=direct, d=d))
    f = bands if bands is not False else None
    direct = 10 * np.log10(sum(10 ** (o["direct"] / 10) for o in out))
    diffuse = 10 * np.log10(sum(10 ** (o["lw"] / 10) for o in out) * 4 / room * RHO * C / 400) if room else np.full(len(direct), -np.inf)
    both = 10 * np.log10(10 ** (direct / 10) + 10 ** (diffuse / 10))
    r = dict(lp_db=_sum(both), direct_db=_sum(direct), reverberant_db=_sum(diffuse) if room else None, sources={o["name"]: dict(lp_db=_sum(o["direct"]), distance_m=o["d"]) for o in out})
    if f is not None:
        A = _weights(f)[0]
        r = dict(lp_dba=_sum(both + A), **r, f_hz=_list(f), bands_db=_list(both))
        for o in out:
            r["sources"][o["name"]]["lp_dba"] = _sum(o["direct"] + A)
    if room:
        r["critical_distance_m"] = math.sqrt(room / 16 / math.pi)
    near = [o["name"] for o in out if f is not None and o["d"] < C / 2 / math.pi / f[0]]
    return dict(**r, warnings=[f"{near[0]} is closer than a sixth of a wavelength in the lowest band: there the pressure depends on its shape"] if near else [])


def _point(p, what: str):
    try:
        a = np.array([float(x) for x in p])
    except (TypeError, ValueError):
        a = np.zeros(0)
    if len(a) not in (2, 3):
        raise ToolProblem(f"{what} is a place (x, y, z) in metres, got {p!r}")
    return np.r_[a, np.zeros(3 - len(a))]


def add(levels) -> dict:
    """levels: [dB, dB, ...] or {Hz: dB} -> the sum, and for bands the A- and C-weighted sum."""
    if isinstance(levels, dict):
        f, x = _bands(levels, "levels")
        a, c = _weights(f)
        return dict(total_db=_sum(x), total_dba=_sum(x + a), total_dbc=_sum(x + c), f_hz=_list(f), a_weight_db=_list(a), bands_dba=_list(x + a))
    return dict(total_db=_sum([float(x) for x in levels]))


# ------------------------------------------------------------------ walls
def _panel(p: dict, f):
    """Transmission loss of one homogeneous panel, B. H. Sharp's scheme as in Bies and Hansen, Engineering Noise Control: mass law for a diffuse field, the dip at the critical frequency, damping above it."""
    odd = [k for k in p if k not in ("thickness_mm", "density", "e_mpa", "nu", "damping", "mass_kg_m2", "material")]
    if odd:
        raise ToolProblem(f"a panel has no '{odd[0]}'. It takes thickness_mm with density (g/cm3), e_mpa, nu and damping, or material=, or only mass_kg_m2")
    p = dict(p)
    if p.get("material"):
        from ..kit.materials import get
        m = get(p["material"])
        p = {"density": m["density"], "e_mpa": m.get("E_mpa"), "nu": m.get("nu", 0.3), **{k: v for k, v in p.items() if k != "material"}}
    if p.get("mass_kg_m2") is not None:
        m = _pos("mass_kg_m2", p["mass_kg_m2"])
    elif p.get("thickness_mm") is not None and p.get("density") is not None:
        m = _pos("thickness_mm", p["thickness_mm"]) * _pos("density", p["density"])
    else:
        raise ToolProblem("a panel needs mass_kg_m2, or thickness_mm with density in g/cm3 or a material")
    law = 20 * np.log10(np.maximum(math.pi * f * m / RHO / C, 1e-9)) - 5
    law = np.where(math.pi * f * m / RHO / C > 1, np.maximum(law, 0), 0)
    if p.get("e_mpa") is None or p.get("thickness_mm") is None:
        return law, m, None
    h, E, nu, eta = p["thickness_mm"] / 1000, _pos("e_mpa", p["e_mpa"]) * 1e6, float(p.get("nu", 0.3)), _pos("damping", p.get("damping", 0.02))
    fc = C ** 2 / 2 / math.pi * math.sqrt(m * 12 * (1 - nu ** 2) / E / h ** 3)
    above = 20 * np.log10(math.pi * f * m / RHO / C) + 10 * np.log10(2 * eta * f / math.pi / fc)
    half = lambda x: 20 * np.log10(max(math.pi * x * m / RHO / C, 1e-9)) - 5
    at_fc = 20 * math.log10(math.pi * fc * m / RHO / C) + 10 * math.log10(2 * eta / math.pi)
    x = np.log2(np.maximum(f, 1e-9) / (fc / 2))
    R = np.where(f <= fc / 2, law, np.where(f >= fc, np.minimum(above, 20 * np.log10(math.pi * f * m / RHO / C)), half(fc / 2) + (at_fc - half(fc / 2)) * x))
    return np.maximum(R, 0), m, fc


def rating(f, R) -> tuple[int, int, int] | None:
    """Weighted sound reduction index Rw with C and Ctr from third-octave values 100 to 3150 Hz, ISO 717-1."""
    want = np.array(THIRDS[3:19])
    if not set(want) <= {int(x) for x in f}:
        return None
    r = np.round(np.interp(want, f, R), 1)
    ref = np.array([33, 36, 39, 42, 45, 48, 51, 52, 53, 54, 55, 56, 56, 56, 56, 56])
    k = max(k for k in range(-60, 60) if np.maximum(ref + k - r, 0).sum() <= 32.0 + 1e-9)
    rw = int(52 + k)
    pink = np.array([-29, -26, -23, -21, -19, -17, -15, -13, -12, -11, -10, -9, -9, -9, -9, -9.0])
    road = np.array([-20, -20, -18, -16, -15, -14, -13, -12, -11, -9, -8, -9, -10, -11, -13, -15.0])
    adapt = [int(math.floor(-_sum(s - r) + 0.5)) - rw for s in (pink, road)]
    return rw, adapt[0], adapt[1]


def wall(panel: dict, second: dict | None = None, gap_mm: float = 0, filled: bool = True, area_m2: float | None = None, others: list = (), absorption_m2: float | None = None, freqs: list | None = None) -> dict:
    f = np.array([_pos("a frequency", x) for x in (freqs or THIRDS)])
    R, m, fc = _panel(panel, f)
    out = dict(mass_kg_m2=m, critical_hz=fc)
    if second is not None:
        R2, m2, fc2 = _panel(second, f)
        d = _pos("gap_mm", gap_mm) / 1000
        f0 = 80 * math.sqrt((m + m2) / d / m / m2)       # the two panels on the air between them
        fl = C / 2 / math.pi / d
        both = np.where(np.pi * f * (m + m2) / RHO / C > 1, 20 * np.log10(f * (m + m2)) - 47, 0)
        mid = R + R2 + 20 * np.log10(f * d) - 29
        top = R + R2 + 6
        R = np.where(f < f0, np.maximum(both, 0), np.where(f < fl, np.maximum(mid, both), top))
        if not filled:
            R = np.where(f > f0, np.minimum(R, both + 12), R)
        out.update(mass_kg_m2=m + m2, critical_hz=min(x for x in (fc, fc2) if x) if fc or fc2 else None, double_wall_resonance_hz=f0)
    warn = []
    if others:
        if area_m2 is None:
            raise ToolProblem("with others=[dict(area_m2=, loss_db=)] the wall itself needs area_m2")
        S = _pos("area_m2", area_m2)
        leak, tot = S * 10 ** (-R / 10), S
        for o in others:
            if "area_m2" not in o or "loss_db" not in o:
                raise ToolProblem("others is [dict(area_m2=, loss_db=)], one for each window, door or gap; an open hole has loss_db=0")
            a = _pos("area_m2", o["area_m2"])
            leak, tot = leak + a * 10 ** (-float(o["loss_db"]) / 10), tot + a
        R = -10 * np.log10(leak / tot)
        out["area_m2"] = tot
        area_m2 = tot
    if absorption_m2 is not None:
        if area_m2 is None:
            raise ToolProblem("the level difference between two rooms needs area_m2 of the wall between them")
        out["difference_db"] = _list(R - 10 * np.log10(float(area_m2) / _pos("absorption_m2", absorption_m2)))
    r = rating(f, R)
    if r:
        out = dict(rw_db=r[0], c_db=r[1], ctr_db=r[2], **out)
    if out.get("critical_hz") and 100 <= out["critical_hz"] <= 4000:
        warn.append(f"the panel is as fast as sound in air at {out['critical_hz']:.0f} Hz: there it lets a lot through, and how much depends on its damping")
    return dict(loss_db=_list(R), f_hz=_list(f), **out, warnings=warn)


def enclosure(panel: dict, area_m2: float, alpha: float = 0.1, open_m2: float = 0, freqs: list | None = None, lw_db: dict | None = None, distance_m: float = 1) -> dict:
    f = np.array([float(x) for x in (freqs or (lw_db or OCTAVES))])
    R, m, fc = _panel(panel, f)
    S, A = _pos("area_m2", area_m2), _pos("alpha", alpha)
    if A > 1:
        raise ToolProblem(f"alpha is the share of sound that the inside swallows, 0 to 1, got {alpha}")
    hole = _pos("open_m2", open_m2, True)
    tau = (S * 10 ** (-R / 10) + hole) / (S + hole)
    IL = 10 * np.log10(1 + (S * A / (S + hole)) / tau)   # power balance: what goes in is swallowed or comes out
    out = dict(insertion_loss_db=_list(IL), f_hz=_list(f), panel_loss_db=_list(R), critical_hz=fc)
    if lw_db is not None:
        g, x = _bands(lw_db, "lw_db")
        after = x - np.interp(g, f, IL)
        w = _weights(g)[0]
        spread = 10 * math.log10(2 / (4 * math.pi * _pos("distance_m", distance_m) ** 2) * RHO * C / 400)
        out = dict(lp_dba=_sum(after + w) + spread, before_dba=_sum(x + w) + spread, **out)
    warn = ["the opening lets out more than the walls: closing or lining it helps most"] if hole > (S * 10 ** (-R / 10)).max() else []
    return dict(**out, warnings=warn)


# ------------------------------------------------------------------ absorbers and resonators
def absorber(thickness_mm: float, resistivity: float = 10000, gap_mm: float = 0, sheet: dict | None = None, freqs: list | None = None) -> dict:
    f = np.array([_pos("a frequency", x) for x in (freqs or THIRDS)])
    d, s = _pos("thickness_mm", thickness_mm, True) / 1000, _pos("resistivity", resistivity)
    g = _pos("gap_mm", gap_mm, True) / 1000
    if d + g <= 0:
        raise ToolProblem("an absorber needs thickness_mm, or gap_mm behind a perforated sheet")
    w, k0, z0 = 2 * math.pi * f, 2 * math.pi * f / C, RHO * C
    x = f / s
    zc = z0 * (1 + 0.0699 * x ** -0.632 - 1j * 0.107 * x ** -0.632)            # Miki 1990
    kc = k0 * (1 + 0.109 * x ** -0.618 - 1j * 0.160 * x ** -0.618)
    aa = np.zeros((2, len(f)))
    cosines = np.cos(np.radians(np.arange(0.5, 78, 1.0)))                       # a diffuse field up to 78 degrees
    sines = np.sqrt(1 - cosines ** 2)

    def alpha_(si, co):
        kz = k0 * co
        Z = -1j * z0 / co / np.tan(np.maximum(kz * g, 1e-9)) if g else None
        if d:
            kx = np.sqrt(kc ** 2 - (k0 * si) ** 2)
            zz = zc * kc / kx
            t = np.tan(kx * d)
            Z = -1j * zz / t if Z is None else zz * (Z + 1j * zz * t) / (zz + 1j * Z * t)
        if sheet:
            Z = Z + _sheet(sheet, w)
        r = (Z * co - z0) / (Z * co + z0)
        return 1 - np.abs(r) ** 2
    aa[0] = alpha_(0.0, 1.0)
    aa[1] = sum(alpha_(s_, c_) * s_ * c_ for s_, c_ in zip(sines, cosines)) / (sines * cosines).sum()
    warn = []
    if d and ((x < 0.01).any() or (x > 1).any()):
        warn.append("part of the range lies outside what the porous model was fitted to (frequency over resistivity from 0.01 to 1): take those values as rough")
    k = int(aa[0].argmax())
    oct_ = [i for i, v in enumerate(f) if int(v) in (250, 500, 1000, 2000)]
    return dict(alpha=_list(aa[1]), alpha_normal=_list(aa[0]), f_hz=_list(f), nrc=float(np.round(aa[1][oct_].mean() / 0.05) * 0.05) if len(oct_) == 4 else None, best_hz=float(f[k]), best_alpha_normal=float(aa[0][k]), warnings=warn)


def _sheet(p: dict, w):
    """Impedance of a sheet with round holes, D.-Y. Maa: friction in the holes, the air in them, and the end corrections."""
    from scipy.special import jv
    if not {"hole_mm", "thickness_mm", "open_share"} <= set(p):
        raise ToolProblem("sheet is dict(hole_mm=, thickness_mm=, open_share=): the holes' diameter, the sheet's thickness and the open share of its area, such as 0.05")
    d, t, s = _pos("hole_mm", p["hole_mm"]) / 1000, _pos("thickness_mm", p["thickness_mm"]) / 1000, _pos("open_share", p["open_share"])
    if s >= 0.8:
        raise ToolProblem(f"open_share is a share of the area below 0.8, got {s}")
    mu = 1.82e-5
    k = d / 2 * np.sqrt(w * RHO / mu)
    y = k * np.sqrt(-1j)
    hole = 1j * w * RHO * t / (1 - 2 / y * jv(1, y) / jv(0, y))
    ends = math.sqrt(2) * mu * k / d * 2 + 1j * w * RHO * 0.85 * d * (1 - 1.13 * math.sqrt(s) - 0.09 * s + 0.27 * s ** 1.5)
    return (hole + ends) / s


def helmholtz(volume_l: float, neck_d_mm: float | None = None, neck_l_mm: float | None = None, f_hz: float | None = None, necks: int = 1, neck_area_mm2: float | None = None, ends: str = "flanged-free") -> dict:
    V = _pos("volume_l", volume_l) / 1000
    if (neck_d_mm is None) == (neck_area_mm2 is None):
        raise ToolProblem("give neck_d_mm, or neck_area_mm2 for a neck that is not round")
    S1 = math.pi * (_pos("neck_d_mm", neck_d_mm) / 1000) ** 2 / 4 if neck_d_mm is not None else _pos("neck_area_mm2", neck_area_mm2) * 1e-6
    a = math.sqrt(S1 / math.pi)
    fix = {"flanged-free": 0.8488 + 0.6133, "flanged-flanged": 2 * 0.8488, "free-free": 2 * 0.6133}
    if ends not in fix:
        raise ToolProblem(f"ends is one of {', '.join(fix)}: whether the neck ends in a wall or sticks out, inside and outside")
    extra = fix[ends] * a
    if (neck_l_mm is None) == (f_hz is None):
        raise ToolProblem("give neck_l_mm to get the frequency, or f_hz to get the length of the neck")
    S = S1 * int(necks)
    if f_hz is not None:
        L = S * (C / 2 / math.pi / _pos("f_hz", f_hz)) ** 2 / V - extra
        if L < 0:
            raise ToolProblem(f"even a hole without a neck is tuned lower than {f_hz:g} Hz: it gives {C / 2 / math.pi * math.sqrt(S / V / extra):.1f} Hz. Use a larger opening or a smaller volume")
    else:
        L = _pos("neck_l_mm", neck_l_mm, True) / 1000
    f = C / 2 / math.pi * math.sqrt(S / V / (L + extra))
    w, m = 2 * math.pi * f, RHO * (L + extra) / S
    rad = RHO * w ** 2 / (2 * math.pi * C) if ends.startswith("flanged") else RHO * w ** 2 / (4 * math.pi * C)
    rub = 2 * math.sqrt(2 * 1.82e-5 * RHO * w) * (L + a) / a / S * 1.45 / 2                                                                     # viscous and thermal layers on the wall of the neck
    warn = ["the volume is not small against the wavelength (its side is over a tenth of it): the real frequency is lower"] if V ** (1 / 3) > C / f / 10 else []
    return dict(f_hz=f, neck_l_mm=L * 1000, effective_l_mm=(L + extra) * 1000, q=w * m / (rad + rub), warnings=warn)


# ------------------------------------------------------------------ rooms
def room(size_m: tuple, alpha: float | dict | None = None, rt60_s: float | None = None, f_max: float = 200) -> dict:
    L = np.array([_pos("size_m", x) for x in size_m]) if hasattr(size_m, "__len__") and len(size_m) == 3 else None
    if L is None:
        raise ToolProblem(f"size_m is (length, width, height) in metres, got {size_m!r}")
    f_max = _pos("f_max", f_max)
    V, S = float(L.prod()), float(2 * (L[0] * L[1] + L[1] * L[2] + L[0] * L[2]))
    n = (2 * f_max * L / C).astype(int) + 1
    if np.prod(n + 1.0) > 2e6:
        raise ToolProblem(f"a room of {V:.0f} m3 has millions of modes below {f_max:g} Hz: lower f_max")
    N = np.stack(np.meshgrid(*[np.arange(k + 1) for k in n], indexing="ij"), -1).reshape(-1, 3)[1:]
    f = C / 2 * np.linalg.norm(N / L, axis=1)
    keep = np.argsort(f, kind="stable")
    keep = keep[f[keep] <= f_max]
    kind = np.array(["", "axial", "tangential", "oblique"])[(N > 0).sum(1)]
    out = dict(volume_m3=V, surface_m2=S, first_mode_hz=float(f.min()), modes=[dict(hz=float(f"{f[i]:.5g}"), n=N[i].tolist(), kind=str(kind[i])) for i in keep[:60]], modes_below_f_max=int(len(keep)))
    T = rt60_s
    if alpha is not None:
        if isinstance(alpha, dict):
            names = ("floor", "ceiling", "walls")
            if set(alpha) - {*names, "extra_m2"} or not set(names) <= set(alpha):
                raise ToolProblem("alpha is one number for all surfaces, or dict(floor=, ceiling=, walls=, extra_m2= of furniture and people)")
            areas = (L[0] * L[1], L[0] * L[1], 2 * L[2] * (L[0] + L[1]))
            A = sum(a * _pos("alpha", alpha[k], True) for a, k in zip(areas, names)) + float(alpha.get("extra_m2", 0))
        else:
            A = S * _pos("alpha", alpha)
        mean = A / S
        if not 0 < mean < 1:
            raise ToolProblem(f"the mean absorption lies between 0 and 1, got {mean:.2f}")
        k = 24 * math.log(10) / C
        T = k * V / A if mean < 0.2 else k * V / (-S * math.log(1 - mean))
        out.update(rt60_s=T, rt60_sabine_s=k * V / A, rt60_eyring_s=k * V / (-S * math.log(1 - mean)), absorption_m2=A, critical_distance_m=math.sqrt(A / (1 - mean) / 16 / math.pi))
    if T is not None:
        out["schroeder_hz"] = 2000 * math.sqrt(_pos("rt60_s", T) / V)
    g = np.sort(f[f <= f_max])
    warn = []
    if len(g) > 1:
        same = np.nonzero(np.diff(g[:20]) < 0.01 * g[:19][:len(g[:20]) - 1])[0]
        if len(same):
            warn.append(f"two modes fall together at {g[same[0]]:.0f} Hz, which booms: sides that are not multiples of each other spread them")
    return dict(**out, warnings=warn)


# ------------------------------------------------------------------ loudspeakers
def speaker(fs_hz: float, vas_l: float, qts: float | None = None, qes: float | None = None, qms: float | None = None, box: str = "closed", vb_l: float | None = None, qtc: float = 0.7071, fb_hz: float | None = None,
            port_d_mm: float | None = None, ports: int = 1, ql: float = 7, sd_cm2: float | None = None, re_ohm: float = 6, le_mh: float = 0, xmax_mm: float | None = None, watts: float = 1, distance_m: float = 1, fill: float = 0) -> dict:
    fs, Vas, warn = _pos("fs_hz", fs_hz), _pos("vas_l", vas_l) / 1000, []
    if qes is None and qts is None:
        raise ToolProblem("the driver needs qts, or qes and qms, from its datasheet")
    if qms is None:
        qms = 5.0 if qts is None or qes is None else 1 / (1 / qts - 1 / qes) if qes > qts else None
        if qms is None:
            raise ToolProblem(f"qes has to be larger than qts, got {qes} and {qts}")
        if qts is None or qes is None:
            warn.append("qms is not given and taken as 5")
    qms = _pos("qms", qms)
    if qes is None:
        if qts >= qms:
            raise ToolProblem(f"qms has to be larger than qts, got {qms} and {qts}")
        qes = 1 / (1 / qts - 1 / qms)
    qes = _pos("qes", qes)
    qts = qes * qms / (qes + qms)
    if box not in ("closed", "ported"):
        raise ToolProblem(f"box is 'closed' or 'ported', got {box!r}")
    gain = 1 + 0.2 * min(max(float(fill), 0), 1)         # stuffing makes the box act up to a fifth larger
    out = {}
    if box == "closed":
        if vb_l is None:
            if qtc <= qts:
                raise ToolProblem(f"this driver has qts {qts:.2f} by itself, so no closed box brings it down to qtc {qtc:g}: ask for a higher qtc or give vb_l")
            Vb = Vas / ((qtc / qts) ** 2 - 1) / gain
        else:
            Vb = _pos("vb_l", vb_l) / 1000
        k = math.sqrt(1 + Vas / Vb / gain)
        out.update(vb_l=Vb * 1000, fc_hz=fs * k, qtc=qts * k)
        fb = None
    else:
        Vb = _pos("vb_l", vb_l) / 1000 if vb_l is not None else 15 * qts ** 2.87 * Vas                        # Margolis and Small 1981, for ql = 7
        fb = _pos("fb_hz", fb_hz) if fb_hz is not None else 0.42 * qts ** -0.9 * fs
        out.update(vb_l=Vb * 1000, fb_hz=fb)
        if qts > 0.5:
            warn.append(f"qts is {qts:.2f}: drivers above about 0.45 ring in a ported box, a closed one suits them")
        if port_d_mm is not None:
            S1 = math.pi * (_pos("port_d_mm", port_d_mm) / 1000) ** 2 / 4
            L = S1 * int(ports) * C ** 2 / (2 * math.pi * fb) ** 2 / (Vb * gain) - 0.732 * port_d_mm / 1000    # one end in the wall, one free
            if L < 0:
                raise ToolProblem(f"a port of {port_d_mm:g} mm would have to be shorter than nothing to tune this box to {fb:.1f} Hz: use a larger port or a lower fb_hz")
            out["port_l_mm"] = L * 1000
            if L > 0.6 * Vb ** (1 / 3) * 1.5:
                warn.append(f"the port is {L * 1000:.0f} mm long, hard to fit in this box: use a smaller diameter")
    # the circuit: voltage, coil, moving mass and suspension, air in the box, port
    Sd = _pos("sd_cm2", sd_cm2) / 1e4 if sd_cm2 is not None else 0.0133
    Re, u = _pos("re_ohm", re_ohm), math.sqrt(_pos("watts", watts) * re_ohm)
    Cms = Vas / (RHO * C ** 2 * Sd ** 2)
    Mms = 1 / ((2 * math.pi * fs) ** 2 * Cms)
    Rms, Bl = 2 * math.pi * fs * Mms / qms, math.sqrt(2 * math.pi * fs * Mms * Re / qes)
    f = np.geomspace(5, 2000, 400)

    def run(f, le):
        s = 2j * math.pi * f
        Cab = Vb * gain / RHO / C ** 2
        if fb:
            Map = 1 / ((2 * math.pi * fb) ** 2 * Cab)
            Y = s * Cab + 1 / (s * Map) + 2 * math.pi * fb * Cab / ql
        else:
            Y = s * Cab
        Ze = Re + s * le / 1000
        Zm = Rms + s * Mms + 1 / (s * Cms) + Sd ** 2 / Y
        v = Bl * u / Ze / (Zm + Bl ** 2 / Ze)
        p = v * Sd / Y                                   # pressure in the box
        net = p * s * Cab                                # what driver and port push out together
        spl = 20 * np.log10(np.abs(net) * RHO * f / _pos("distance_m", distance_m) / 2e-5)                    # into half a space
        return spl, np.abs(v / s) * math.sqrt(2) * 1000, np.abs(p / (s * Map)) * math.sqrt(2) if fb else None, np.abs(Ze + Bl ** 2 / Zm)
    spl, x, port, Z = run(f, _pos("le_mh", le_mh, True))
    flat = 20 * math.log10(Bl * u / Re * Sd / Mms / 2 / math.pi * RHO / distance_m / 2e-5)
    fine = np.geomspace(3, 2000, 6000)
    sf = run(fine, 0)[0] - flat
    low = np.nonzero(sf < -10 * math.log10(2))[0]
    i = low[-1] if len(low) else 0
    f3 = float(np.interp(-10 * math.log10(2), sf[i:i + 2], fine[i:i + 2])) if len(low) and i + 1 < len(fine) else None
    eta = 4 * math.pi ** 2 / C ** 3 * fs ** 3 * Vas / qes
    out = dict(f3_hz=f3, **out, sensitivity_db=flat - 20 * math.log10(u / math.sqrt(Re)) + 20 * math.log10(distance_m), efficiency_pct=100 * eta, bump_db=float(max(sf.max(), 0)), qts=qts,
               f_hz=_list(f), spl_db=_list(spl), impedance_ohm=_list(Z))
    use = f > (f3 or 20) * 0.7
    if sd_cm2 is not None:
        out.update(excursion_mm=_list(x), max_excursion_mm=float(x[use].max()), bl_tm=Bl, mms_g=Mms * 1000)
        if fb and port_d_mm is not None:
            va = port / (S1 * int(ports))
            out.update(port_ms=float(va[use].max()))
            if va[use].max() > 17:
                warn.append(f"the air in the port reaches {va[use].max():.0f} m/s at {watts:g} W, and above about 17 it can be heard: use a larger port")
        if xmax_mm is not None:
            k = xmax_mm / x[use].max()
            out["watts_at_xmax"] = float(watts * k ** 2)
            if k < 1:
                warn.append(f"at {watts:g} W the cone moves {x[use].max():.1f} mm, more than its xmax of {xmax_mm:g} mm")
    elif xmax_mm is not None or port_d_mm is not None:
        warn.append("give sd_cm2 (the cone's area) for the excursion of the cone and the speed of the air in the port")
    return dict(**out, warnings=warn)


# ------------------------------------------------------------------ the tool
WHAT = {"level": level, "add": add, "wall": wall, "enclosure": enclosure, "absorber": absorber, "helmholtz": helmholtz, "room": room, "speaker": speaker}


def sound(work: Path, what: str, **numbers) -> dict:
    """Sound levels, walls, enclosures, absorbers, resonators, rooms and loudspeaker boxes. The first word says which; the rest are named numbers. Metres, dB re 20 µPa (Lp) and 1 pW (Lw), Hz, air at 20 °C. Milliseconds.

    "level": how loud it is somewhere. sources=[dict(name=, lw_db= sound power, or lp_db= measured at lp_at_m in the open; at=(x, y, z) or distance_m=; q=1 in the open, 2 on the floor, 4 at an edge, 8 in a corner)], at=(x, y, z) where you listen.
      A level is one number, or bands {125: 60, 250: 62, ...}: then dB(A) and the air's own loss follow. In a room add surface_m2= and alpha= (mean absorption). Returns lp_db (lp_dba), direct_db, reverberant_db, critical_distance_m, sources {name: lp_db}, bands_db [] over f_hz [].
    "add": levels=[60, 63] or {Hz: dB}. Returns total_db, and for bands total_dba, total_dbc, bands_dba [].
    "wall": what a panel keeps back. panel=dict(thickness_mm=, density= g/cm3, e_mpa=, nu=0.3, damping=0.02) or dict(material="Aluminium 6082-T6", thickness_mm=) or dict(mass_kg_m2=) for something limp; second= another panel with gap_mm= between them
      (filled=False if there is no wool in it); area_m2= with others=[dict(area_m2=, loss_db=)] for doors, windows and holes (loss_db=0); absorption_m2= of the room behind for the level difference. Returns loss_db [] over f_hz [], rw_db with c_db and ctr_db (ISO 717-1),
      critical_hz, double_wall_resonance_hz, difference_db [].
    "enclosure": a hood over something noisy. panel=, area_m2= of the hood, alpha= of its lining, open_m2= of holes, lw_db={Hz: dB} of the machine, distance_m=1. Returns insertion_loss_db [] over f_hz [], lp_dba with the hood and before_dba without.
    "absorber": foam or wool on a hard wall. thickness_mm=, resistivity=10000 (Pa s/m2: light foam 5000, wool 10000 to 30000), gap_mm= of air behind it, sheet=dict(hole_mm=, thickness_mm=, open_share=) of perforated panel in front. Returns alpha [] (diffuse), alpha_normal [], nrc, best_hz.
    "helmholtz": a bottle. volume_l=, neck_d_mm= (or neck_area_mm2=), necks=1, and neck_l_mm= to get f_hz, or f_hz= to get neck_l_mm. ends="flanged-free" | "flanged-flanged" (a hole through a thick wall) | "free-free". Returns f_hz, neck_l_mm, q.
    "room": size_m=(length, width, height), alpha= one number or dict(floor=, ceiling=, walls=, extra_m2=), or rt60_s=, f_max=200. Returns modes [{hz, n, kind}], first_mode_hz, rt60_s, schroeder_hz (below it single modes rule), critical_distance_m, absorption_m2.
    "speaker": a driver in a box, from its datasheet: fs_hz=, vas_l=, qts= (or qes= and qms=), sd_cm2=, re_ohm=, le_mh=, xmax_mm=. box="closed": vb_l=, or qtc=0.707 to get the box. box="ported": vb_l= and fb_hz=, or neither for the usual tuning; port_d_mm=, ports=1 to get port_l_mm.
      watts=1, distance_m=1, fill=0..1 stuffing. Returns f3_hz, vb_l, qtc and fc_hz or fb_hz and port_l_mm, sensitivity_db (1 W, 1 m, on a wall), bump_db, and over f_hz []: spl_db [], impedance_ohm [], excursion_mm []; max_excursion_mm, port_ms, watts_at_xmax.
    """
    f = WHAT.get(what)
    if f is None:
        raise ToolProblem(f"the first word is one of {', '.join(WHAT)}, got {what!r}")
    sig = inspect.signature(f)
    odd = [k for k in numbers if k not in sig.parameters]
    if odd:
        raise ToolProblem(f"'{what}' has no '{odd[0]}'. It takes {', '.join(sig.parameters)}")
    need = [n for n, p in sig.parameters.items() if p.default is p.empty and n not in numbers]
    if need:
        raise ToolProblem(f"'{what}' needs {', '.join(need)} as well")
    r = f(**numbers)
    return {**{k: v.item() if isinstance(v, np.generic) else v for k, v in r.items()}, "warnings": r.get("warnings", [])}


def cases(call) -> list[Case]:
    out = []
    r = call("level", sources=[dict(lw_db=100, distance_m=10)])
    out.append(Case("100 dB of sound power in the open, 10 m away", r["lp_db"], 100 - 20 - 11, 0.003, "Lw - 20 lg r - 11", "dB"))
    a = call("add", levels={100: 0.0, 1000: -200.0})
    out.append(Case("A-weighting at 100 Hz", a["a_weight_db"][0], -19.1, 0.005, "IEC 61672-1, table of the nominal weightings", "dB"))
    w = call("wall", panel=dict(mass_kg_m2=10), freqs=[500])
    out.append(Case("Limp panel of 10 kg/m² at 500 Hz", w["loss_db"][0], 20 * math.log10(10 * 500) - 47, 0.02, "field incidence mass law, 20 lg(f m) - 47; textbooks differ by 1 dB", "dB"))
    g = call("wall", panel=dict(thickness_mm=6, density=2.5, e_mpa=70000, nu=0.22), freqs=[500])
    out.append(Case("Glass 6 mm: critical frequency", g["critical_hz"], 12000 / 6, 0.05, "f h = 12 000 Hz mm for glass, tables in building acoustics", "Hz"))
    # the worked example of ISO 717-1, annex C
    ex = [20.4, 16.3, 17.7, 22.6, 22.4, 22.7, 24.8, 26.6, 28.0, 30.5, 31.8, 32.5, 33.4, 33.0, 31.0, 25.5]
    out.append(Case("Weighted reduction index of a measured wall", rating(THIRDS[3:19], ex)[0], 30, 0.001, "worked example of ISO 717-1, Rw (C; Ctr) = 30 (-2; -3)", "dB"))
    h = call("helmholtz", volume_l=1.0, neck_d_mm=20, neck_l_mm=0, ends="flanged-flanged")
    out.append(Case("Hole of 20 mm in a thin wall of a one litre box", h["f_hz"], C / 2 / math.pi * math.sqrt(0.02 / 1e-3), 0.05, "Rayleigh: conductance of an opening = its diameter (the end correction 8 r / 3 pi gives 4 % less)", "Hz"))
    m = call("room", size_m=(5, 4, 3), alpha=0.1)
    out += [Case("Room 5 x 4 x 3 m: first mode", m["first_mode_hz"], C / 10, 0.001, "c / 2 L", "Hz"), Case("the same with alpha 0.1: reverberation time", m["rt60_s"], 0.161 * 60 / 9.4, 0.005, "Sabine, 0.161 V / A", "s")]
    b = call("speaker", fs_hz=30, vas_l=100, qts=0.383, qms=1e6, box="ported", vb_l=100 / math.sqrt(2), fb_hz=30, ql=1e6)
    out += [Case("Fourth-order Butterworth box, qts 0.383, Vas / Vb 1.414: lower limit", b["f3_hz"], 30, 0.01, "Thiele 1971, alignment 5: f3 = fb = fs", "Hz"),
            Case("Closed box for qtc 0.707 with qts 0.4: volume", call("speaker", fs_hz=30, vas_l=100, qts=0.4)["vb_l"], 100 / (0.5 / 0.16 - 1), 0.001, "Small 1972, qtc = qts sqrt(1 + Vas / Vb)", "l"),
            Case("the same: lower limit", call("speaker", fs_hz=30, vas_l=100, qts=0.4)["f3_hz"], 30 * math.sqrt(0.5) / 0.4, 0.005, "second-order Butterworth: f3 = fc", "Hz")]
    s = call("speaker", fs_hz=30, vas_l=100, qes=0.4, qms=4)
    out.append(Case("Driver with fs 30 Hz, Vas 100 l, qes 0.4: sensitivity", s["sensitivity_db"], 112.2 + 10 * math.log10(9.64e-10 * 30 ** 3 * 100 / 0.4), 0.003, "Small 1972: efficiency 9.64e-10 fs³ Vas / Qes, 112.2 dB for all of 1 W into half a space", "dB"))
    return out


TOOL = Tool(id="sound", title="Sound, noise and loudspeakers", field="acoustic", call=sound, engine="numpy", licence="BSD-3-Clause", url="https://numpy.org",
            version=lambda: package_version("numpy"), install="uv add numpy", fast=True, cases=cases,
            example='''r = d.tools.sound("level", sources=[dict(name="fan", lw_db={125: 52, 250: 55, 500: 54, 1000: 50, 2000: 46, 4000: 40}, distance_m=1.5, q=2), dict(name="pump", lp_db={125: 40, 250: 44, 500: 45, 1000: 47, 2000: 41, 4000: 35}, lp_at_m=1, distance_m=1.5)])
d.check("noise", "Noise at the chair", r.lp_dba, at_most=45, unit="dB(A)", how="sound power of the fan and the pump, 1.5 m away in the open", domain="acoustic")
b = d.tools.sound("speaker", fs_hz=42, vas_l=18, qts=0.35, sd_cm2=132, re_ohm=5.6, xmax_mm=5, box="ported", port_d_mm=50, watts=20)
d.chart("bass", "Response of the box", b.f_hz, {"loudness": b.spl_db}, "frequency", "Hz", "level", "dB", x_log=True)''',
            limits="Formulas, no wave simulation: rooms are boxes, panels are large and flat, leaks and paths round a wall count only if you give them. Expect 2 to 5 dB between these numbers and a measurement.")
