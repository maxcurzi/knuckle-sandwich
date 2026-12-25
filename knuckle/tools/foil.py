"""Airfoils with XFOIL, and propellers and axial fans from blade elements that use those airfoils."""
from __future__ import annotations

import contextlib
import math
import os
import re as regex
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from . import Case, Tool, ToolProblem, command, first_version, run


COLUMNS = ("alpha_deg", "cl", "cd", "cm", "xtr_top", "xtr_bottom")


# ------------------------------------------------------------------ shapes
def naca(code: str, n: int = 90) -> np.ndarray:
    """Points of a NACA 4 or 5 digit airfoil of chord 1: trailing edge, over the top to the nose, back along the bottom."""
    c = regex.sub(r"(?i)naca|\s|-", "", str(code))
    if not regex.fullmatch(r"\d{4,5}", c):
        raise ToolProblem(f"'{code}' is not a NACA code of 4 or 5 digits, such as '2412' or '23012'. For any other airfoil give its points: [(1, 0), ..., (0, 0), ..., (1, 0)]")
    t = int(c[-2:]) / 100
    if not 0.02 <= t <= 0.4:
        raise ToolProblem(f"NACA {c} is {t * 100:.0f} % thick; XFOIL needs 2 to 40 %")
    x = (1 - np.cos(np.linspace(0, math.pi, n))) / 2
    half = 5 * t * (0.2969 * np.sqrt(x) - 0.1260 * x - 0.3516 * x ** 2 + 0.2843 * x ** 3 - 0.1015 * x ** 4)
    y, dy = np.zeros_like(x), np.zeros_like(x)
    if len(c) == 4:
        m, p = int(c[0]) / 100, int(c[1]) / 10
        if m and not p:
            raise ToolProblem(f"NACA {c}: the second digit says where the camber is highest and cannot be 0 for a cambered airfoil")
        if m:
            y = np.where(x < p, m / p ** 2 * (2 * p * x - x ** 2), m / (1 - p) ** 2 * (1 - 2 * p + 2 * p * x - x ** 2))
            dy = np.where(x < p, 2 * m / p ** 2 * (p - x), 2 * m / (1 - p) ** 2 * (p - x))
    else:
        table = {"210": (0.0580, 361.400), "220": (0.1260, 51.640), "230": (0.2025, 15.957), "240": (0.2900, 6.643), "250": (0.3910, 3.230)}
        if c[:3] not in table:
            raise ToolProblem(f"NACA {c}: of the 5 digit airfoils only 210xx, 220xx, 230xx, 240xx and 250xx are known")
        m, k = table[c[:3]]
        y = np.where(x < m, k / 6 * (x ** 3 - 3 * m * x ** 2 + m ** 2 * (3 - m) * x), k * m ** 3 / 6 * (1 - x))
        dy = np.where(x < m, k / 6 * (3 * x ** 2 - 6 * m * x + m ** 2 * (3 - m)), -k * m ** 3 / 6)
    a = np.arctan(dy)
    up, lo = np.c_[x - half * np.sin(a), y + half * np.cos(a)], np.c_[x + half * np.sin(a), y - half * np.cos(a)]
    return np.vstack([up[::-1], lo[1:]])


def outline(shape) -> np.ndarray:
    """Points of any airfoil, chord 1, in XFOIL's order."""
    if isinstance(shape, (str, int)):
        return naca(str(shape) if isinstance(shape, str) else f"{shape:04d}")
    try:
        p = np.array([(float(a), float(b)) for a, b in shape])
    except (TypeError, ValueError):
        raise ToolProblem("shape is a NACA code such as '4412' or a list of (x, y) points that starts and ends at the trailing edge") from None
    if len(p) < 20:
        raise ToolProblem(f"{len(p)} points are too few for an airfoil: give at least 20, better 60 to 150, closer together at the nose")
    p = p[np.r_[True, np.linalg.norm(np.diff(p, axis=0), axis=1) > 1e-9]]
    tail, nose = p[:, 0].max(), p[:, 0].min()
    c = tail - nose
    if min(p[0, 0], p[-1, 0]) < tail - 0.05 * c:
        raise ToolProblem("the points have to run once around the airfoil: from the trailing edge (largest x) to the nose and back to the trailing edge")
    p = (p - [nose, (p[0, 1] + p[-1, 1]) / 2]) / c
    area = 0.5 * np.sum(p[:, 0] * np.roll(p[:, 1], -1) - np.roll(p[:, 0], -1) * p[:, 1])
    if abs(area) < 1e-3:
        raise ToolProblem("the points enclose no area")
    return p if area > 0 else p[::-1]


def _body(p: np.ndarray) -> tuple[float, float]:
    """(thickness, camber) as fractions of the chord."""
    k = int(p[:, 0].argmin())
    x = np.linspace(0.01, 0.99, 99)
    top, bot = np.interp(x, p[:k + 1][::-1, 0], p[:k + 1][::-1, 1]), np.interp(x, p[k:, 0], p[k:, 1])
    mid = (top + bot) / 2
    return float((top - bot).max()), float(mid[np.abs(mid).argmax()])


# ------------------------------------------------------------------ XFOIL
_ON = {"display": None}


@contextlib.contextmanager
def _screen():
    """XFOIL draws every point it works out, and the Debian and Ubuntu build crashes when its plots are switched off. So it gets a screen that exists only in memory."""
    if _ON["display"] is not None or not command("Xvfb"):
        yield
        return
    r, w = os.pipe()
    x = subprocess.Popen([command("Xvfb"), "-displayfd", str(w), "-screen", "0", "640x480x24", "-nolisten", "tcp"], pass_fds=(w,), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    os.close(w)
    try:
        n = os.read(r, 20).decode().strip()
        if not n:
            raise ToolProblem("the screen in memory that XFOIL draws on (Xvfb) did not start")
        _ON["display"] = f":{n}"
        yield
    finally:
        _ON["display"] = None
        os.close(r)
        x.terminate()
        x.wait()


def _version() -> str:
    """Only a version if a point really comes out."""
    if not command("xfoil"):
        return ""
    import tempfile
    with tempfile.TemporaryDirectory(prefix="xfoil-") as tmp, _screen():
        if not _xfoil(Path(tmp), "v", naca("0012"), 1e6, 0.0, [0.0, 1.0, 4.0], 9, None):
            return ""
    return first_version(["xfoil"], r"XFOIL\s+Version\s+([\d.]+)")


def _xfoil(work: Path, tag: str, p: np.ndarray, re: float, mach: float, alphas, ncrit: float, trip, cp: bool = False, panels: int = 180) -> dict[float, tuple]:
    """Run a list of angles one after another. {angle: (cl, cd, cm, xtr top, xtr bottom)} of those that converged."""
    if not len(alphas):
        return {}
    (work / f"{tag}.dat").write_text("foil\n" + "\n".join(f"{x:.6f} {y:.6f}" for x, y in p) + "\n")
    (work / f"{tag}.pol").unlink(missing_ok=True)
    s = [*([] if _ON["display"] else ["PLOP", "G F", ""]), f"LOAD {tag}.dat", "PPAR", f"N {panels}", "", "", "OPER", f"VISC {re:.0f}", f"MACH {mach:.4f}", "ITER 70", "VPAR", f"N {ncrit:g}"]
    s += [f"XTR {trip[0]:g} {trip[1]:g}"] if trip else []
    s += ["", "PACC", f"{tag}.pol", ""]
    for a in alphas:
        s += [f"ALFA {a:.4f}"]
    s += [f"CPWR {tag}.cp"] if cp else []
    s += ["PACC", "", "QUIT", ""]
    try:
        run([command("xfoil")], work, timeout=60, stdin="\n".join(s), ok_codes=None, env={"DISPLAY": _ON["display"] or ""})
    except ToolProblem:                                                                      # hangs now and then on a separated point; what it wrote until then counts
        pass
    out = {}
    f = work / f"{tag}.pol"
    if f.exists():
        for line in f.read_text(errors="replace").splitlines():
            v = line.split()
            if len(v) >= 7:
                try:
                    v = [float(x) for x in v[:7]]
                except ValueError:
                    continue
                if all(math.isfinite(x) for x in v) and 0 < v[2] < 1.5 and abs(v[1]) < 4:
                    out[round(v[0], 3)] = (v[1], v[2], v[4], v[5], v[6])
        f.unlink()
    return out


def _polar(work: Path, tag: str, p: np.ndarray, re: float, mach: float, alphas: list[float], ncrit: float, trip) -> dict[float, tuple]:
    """XFOIL carries the boundary layer from one angle to the next, so sweep away from the middle in both directions, then come back to what did not converge in smaller steps."""
    alphas = sorted({round(a, 3) for a in alphas})
    mid = min(alphas, key=lambda a: abs(a - 2))
    run_up = [round(mid * i / 4, 3) for i in range(4)] if abs(mid) > 3 else []               # start from an easy angle
    up, down = [a for a in alphas if a >= mid], [a for a in alphas if a < mid][::-1]
    got = _xfoil(work, f"{tag}u", p, re, mach, run_up + up, ncrit, trip) | _xfoil(work, f"{tag}d", p, re, mach, run_up + ([mid] if down else []) + down, ncrit, trip)
    for t, panels in enumerate((180, 150, 210)):                                             # a point that swings between two states settles with other panels
        miss = [a for a in alphas if a not in got]
        if not miss:
            break
        for name, side in (("r", [a for a in miss if a >= mid]), ("s", [a for a in miss if a < mid][::-1])):
            path = []
            for a in side:
                near = min((g for g in got if (g <= a) == (name == "r")), key=lambda g: abs(g - a), default=0.0)
                path += [near, *(round(near + (a - near) * k / 3, 3) for k in (1, 2, 3))]
            got |= {k: v for k, v in _xfoil(work, f"{tag}{name}{t}", p, re, mach, path[:60], ncrit, trip, panels=panels).items() if k not in got}
    return {a: got[a] for a in alphas if a in got}


def _air(fluid: str, temp_c: float) -> tuple[float, float, float]:
    from .fluid import properties
    q = properties(fluid, temp_c, 1.01325)
    return q["density_kg_m3"], q["viscosity_pa_s"], q["sound_m_s"] or 1e9


def _angles(alpha) -> list[float]:
    if isinstance(alpha, (int, float)):
        return [float(alpha)]
    try:
        a = [float(x) for x in alpha]
    except (TypeError, ValueError):
        raise ToolProblem("alpha is one angle in degrees, or (from, to, step)") from None
    if len(a) != 3 or a[2] <= 0 or a[1] <= a[0]:
        raise ToolProblem(f"alpha is one angle in degrees, or (from, to, step) such as (-4, 14, 0.5); got {alpha}")
    n = int(round((a[1] - a[0]) / a[2])) + 1
    if n > 120:
        raise ToolProblem(f"{n} angles are too many: 120 at most")
    return [a[0] + i * a[2] for i in range(n)]


def foil(work: Path, shape: str | list = "4412", re: float | None = None, alpha: float | list = (-6, 16, 0.5), mach: float | None = None, chord_mm: float | None = None, speed_m_s: float | None = None,
         fluid: str = "air", temp_c: float = 20.0, ncrit: float | None = None, trip: list | None = None, rotor: dict | None = None, polars: list | None = None) -> dict:
    """Lift, drag and moment of an airfoil (XFOIL), and thrust, torque, power, flow and pressure of a propeller or axial fan built from it. An airfoil takes 2 to 10 s, a rotor 10 to 40 s.

    shape: a NACA code of 4 or 5 digits ("0012", "4412", "23012"), or the points of any other airfoil [(x, y), ...] once around from the trailing edge over the nose and back, any scale.
    AIRFOIL: re (Reynolds number on the chord) with mach, or chord_mm and speed_m_s in `fluid` ("air", "water") at temp_c. alpha: one angle in degrees, or (from, to, step).
      ncrit: how calm the air is, 9 quiet wind tunnel (left out: 9, and 5 for a rotor), 5 to 7 outside or behind a grille, 4 very rough. trip: [top, bottom] as fractions of the chord where the flow is made turbulent, e.g. [0.05, 0.05] for a rough blade.
      Returns polar {alpha_deg, cl, cd, cm, xtr_top, xtr_bottom} as lists for d.chart (cm about a quarter of the chord; xtr where the flow turns turbulent), cl_max, stall_deg, best_ld with best_ld_deg and
      best_ld_cl, cd_min, slope_per_deg, zero_lift_deg, thickness, camber, outline [(x, y)] of chord 1 to draw the shape with. With one angle also cl, cd, cm, and surface {x, cp}.
      With chord_mm and speed_m_s and one angle also lift_n_per_m and drag_n_per_m of span. A real wing of finite span has less lift and more drag.
    ROTOR: rotor={"d_mm", "hub_mm", "blades", "chord_mm": number or list from hub to tip, "angle_deg": blade angle from the plane of rotation, number or list from hub to tip, or "pitch_mm" instead,
      "r_mm": radii that the lists belong to (left out: evenly from hub to tip), "rpm": number, or list for a table, or "thrust_n" instead to find the rpm, "speed_m_s": 0 (forward speed),
      "duct": False for a propeller in the open, True for a fan in a close ring or tube, "flow_m3h": of a ducted fan, left out: where it is most efficient}
      shape is used for the whole blade. polars: the `polars` of an earlier answer with the same shape; the rotor then takes a fraction of a second, so try many blades with it.
      Returns thrust_n, torque_nm, power_w (on the shaft), rpm, flow_m3h, tip_mach, stalled_pct (share of the blade), stations {r_mm, chord_mm, angle_deg, alpha_deg, cl, reynolds} as lists.
      Propeller: ct and cp (thrust and power over rho n^2 D^4 and rho n^3 D^5), advance, efficiency when it flies, figure_of_merit when it stands (ideal power over real power).
      Fan in a duct: pressure_pa (static, from room to room, the speed at the outlet is lost), total_pa, efficiency (pressure times flow over power), and curve {flow_m3h, pressure_pa, power_w, efficiency,
      stalled_pct}: list(zip(curve["flow_m3h"], curve["pressure_pa"])) is the curve that d.tools.pipes takes. With a list of rpm: table.
    """
    with _screen():
        return _foil(work, shape, re, alpha, mach, chord_mm, speed_m_s, fluid, temp_c, ncrit, trip, rotor, polars)


def _foil(work, shape, re, alpha, mach, chord_mm, speed_m_s, fluid, temp_c, ncrit, trip, rotor, polars) -> dict:
    p = outline(shape)
    ncrit = float(ncrit) if ncrit is not None else 9.0 if rotor is None else 5.0
    if not 1 <= ncrit <= 14:
        raise ToolProblem(f"ncrit goes from 1 to 14, got {ncrit}")
    if trip is not None:
        if len(trip) != 2 or not all(0 < t <= 1 for t in trip):
            raise ToolProblem("trip is [top, bottom] as fractions of the chord, such as [0.05, 0.05]")
    rho, mu, sound = _air(fluid, temp_c)
    if rotor is not None:
        return _rotor(work, p, rotor, rho, mu, sound, ncrit, trip, polars)
    if (re is None) == (chord_mm is None or speed_m_s is None):
        raise ToolProblem("say how big and fast it is: either re=, or chord_mm= and speed_m_s=")
    if re is None:
        if min(chord_mm, speed_m_s) <= 0:
            raise ToolProblem("chord_mm and speed_m_s have to be above 0")
        re = rho * speed_m_s * chord_mm / 1e3 / mu
        mach = speed_m_s / sound if mach is None else mach
    mach = mach or 0.0
    if not 1e3 <= re <= 1e9:
        raise ToolProblem(f"Reynolds number {re:.3g} is outside 1e3 to 1e9")
    if not 0 <= mach <= 0.75:
        raise ToolProblem(f"XFOIL is for subsonic flow: Mach 0 to 0.7, got {mach}")
    a = _angles(alpha)
    if min(a) < -30 or max(a) > 30:
        raise ToolProblem("alpha has to stay between -30 and 30 degrees: beyond the stall an airfoil is a flat plate, and XFOIL does not work it out")
    got = _polar(work, "p", p, re, mach, a, ncrit, trip)
    warn, miss = [], [x for x in a if round(x, 3) not in got]
    if not got:
        raise ToolProblem(f"XFOIL did not converge at any angle (Re {re:.3g}, {len(p)} points). Look at the points of the shape: evenly spaced, no kinks, a sharp or slightly open trailing edge")
    if miss:
        warn.append(f"no answer at {', '.join(f'{x:g}' for x in miss[:8])}{' ...' if len(miss) > 8 else ''} degrees: the flow there is separated and XFOIL did not settle")
    if re < 5e4:
        warn.append(f"Reynolds {re:.2g}: under about 5e4 the laminar flow comes off easily and XFOIL is only a rough guide")
    if mach > 0.6:
        warn.append("close to the speed of sound: XFOIL knows no shocks, so the drag is too low")
    P = {k: [float(x) if i == 0 else got[x][i - 1] for x in got] for i, k in enumerate(COLUMNS)}
    t, camber = _body(p)
    out = dict(re=re, mach=mach, thickness=t, camber=camber, polar=P, outline=[(float(x), float(y)) for x, y in p])
    if len(a) == 1:
        cl, cd, cm = (P[k][0] for k in ("cl", "cd", "cm"))
        _xfoil(work, "c", p, re, mach, [*(round(a[0] * i / 4, 3) for i in range(4) if abs(a[0]) > 3), a[0]], ncrit, trip, cp=True)
        out |= dict(cl=cl, cd=cd, cm=cm, ld=cl / cd, surface=_cp(work / "c.cp"))
        if speed_m_s and chord_mm:
            q = rho * speed_m_s ** 2 / 2 * chord_mm / 1e3
            out |= dict(lift_n_per_m=cl * q, drag_n_per_m=cd * q)
    else:
        A, L, D = (np.array(P[k]) for k in ("alpha_deg", "cl", "cd"))
        top = int(L.argmax())
        stalls = top < len(A) - 1 and L[top] - L[-1] > 0.005
        best = int((L / D).argmax())
        mid = (L > -0.2) & (L < 0.8) & (A < A[top]) if ((L > -0.2) & (L < 0.8)).sum() >= 4 else np.ones(len(A), bool)
        k, b = np.polyfit(A[mid], L[mid], 1) if mid.sum() > 1 else (0.0, 0.0)
        cross = [i for i in range(len(A) - 1) if L[i] < 0 <= L[i + 1]]
        spots = [A[i] - L[i] * (A[i + 1] - A[i]) / (L[i + 1] - L[i]) for i in cross]
        zero = min(spots, key=lambda x: abs(x + b / k)) if spots and k else -b / k if k else None
        out |= dict(cl_max=float(L[top]) if stalls else None, stall_deg=float(A[top]) if stalls else None, best_ld=float(L[best] / D[best]), best_ld_deg=float(A[best]), best_ld_cl=float(L[best]),
                    cd_min=float(D.min()), slope_per_deg=float(k), zero_lift_deg=None if zero is None else float(zero))
        if k < 0.05:
            warn.append("the lift hardly grows with the angle: the flow over this shape is separated at most of these angles, and the numbers mean little")
        if not stalls:
            warn.append(f"the lift still rises at {A[-1]:g} degrees, so the stall was not reached: cl_max is left empty")
        else:
            warn.append("XFOIL gives 5 to 20 % too much lift at the stall and stalls one to three degrees late: stay well below cl_max")
        with (work / "polar.csv").open("w") as f:
            f.write(",".join(COLUMNS) + "\n" + "\n".join(",".join(f"{P[c][i]:.6g}" for c in COLUMNS) for i in range(len(A))) + "\n")
        out["files"] = {"polar.csv": work / "polar.csv"}
    for f in work.glob("*.cp"):
        f.unlink()
    return dict(**out, warnings=warn)


def _cp(f: Path) -> dict | None:
    if not f.exists():
        return None
    x, c = [], []
    for line in f.read_text(errors="replace").splitlines():
        v = line.split()
        try:
            v = [float(q) for q in v]
        except ValueError:
            continue
        if len(v) >= 2:
            x.append(v[0]); c.append(v[-1])
    return dict(x=x, cp=c)


# ------------------------------------------------------------------ blade elements
HOVER = 0.25                                     # what a contracting wake and neighbouring blades add to the induced speed when a rotor stands still. Fitted to the power that two model
#                                                  rotors took for their thrust (Knight and Hefner, NACA TN 626; Ramasamy, in NASA CR-20205001147), and fades out with forward speed


class Section:
    """cl and cd at any angle and Reynolds number: XFOIL up to the stall, Viterna and Corrigan 1982 from there to 90 degrees, a flat plate behind that."""
    A = np.concatenate([np.arange(-180, -30, 5.0), np.arange(-30, 30, 0.25), np.arange(30, 180.1, 5.0)])

    def __init__(self, polars: list[dict]):
        polars = sorted(polars, key=lambda q: q["re"])
        self.lre = np.log([q["re"] for q in polars])
        self.cl, self.cd = [], []
        for q in polars:
            a, L, D = (np.array(q[k], float) for k in ("alpha_deg", "cl", "cd"))
            hi, lo = int(L.argmax()), int(L.argmin())
            hi = max(k for k in range(len(a)) if a[k] <= a[hi] + 2)                          # XFOIL's stall is too gentle: leave it two degrees after its highest lift
            a, L, D = a[lo:hi + 1], L[lo:hi + 1], D[lo:hi + 1]
            cl, cd = np.interp(self.A, a, L), np.interp(self.A, a, D)
            up, dn = self.A > a[-1], self.A < a[0]
            cl[up], cd[up] = self._deep(self.A[up], a[-1], L[-1], D[-1])
            l2, d2 = self._deep(-self.A[dn], max(-a[0], 2.0), max(-L[0], 0.05), D[0])
            cl[dn], cd[dn] = -l2, d2
            self.cl.append(cl); self.cd.append(cd)
        self.stall = [float(self.A[np.argmax(np.where(np.abs(self.A) < 30, c, -9))]) for c in self.cl]
        self.zero = [float(np.interp(0, c[(self.A > -12) & (self.A < 8)], self.A[(self.A > -12) & (self.A < 8)])) for c in self.cl]

    @staticmethod
    def _deep(a, s, cls, cds):
        a, r = np.minimum(a, 180.0), math.radians(s)
        top = 1.3
        b = np.radians(np.minimum(a, 90.0))
        A2 = (cls - top * math.sin(r) * math.cos(r)) * math.sin(r) / math.cos(r) ** 2
        B2 = (cds - top * math.sin(r) ** 2) / math.cos(r)
        cl = top / 2 * np.sin(2 * b) + A2 * np.cos(b) ** 2 / np.maximum(np.sin(b), 1e-3)
        cd = top * np.sin(b) ** 2 + B2 * np.cos(b)
        back = np.radians(a)
        return np.where(a <= 90, cl, 0.7 * top / 2 * np.sin(2 * back)), np.maximum(np.where(a <= 90, cd, top * np.sin(back) ** 2 + 0.05), 0.005)

    def at(self, alpha, re, mach):
        a, lr = (alpha + 180) % 360 - 180, np.clip(np.log(np.maximum(re, 1.0)), self.lre[0], self.lre[-1])
        k = np.clip(np.searchsorted(self.lre, lr) - 1, 0, max(len(self.lre) - 2, 0))
        cl, cd = np.array([np.interp(a, self.A, c) for c in self.cl]), np.array([np.interp(a, self.A, c) for c in self.cd])
        i = np.arange(len(a))
        if len(self.lre) == 1:
            L, D = cl[0], cd[0]
        else:
            w = (lr - self.lre[k]) / (self.lre[k + 1] - self.lre[k])
            L, D = cl[k, i] * (1 - w) + cl[k + 1, i] * w, cd[k, i] * (1 - w) + cd[k + 1, i] * w
        return L / np.sqrt(1 - np.minimum(mach, 0.7) ** 2), D

    def stalled(self, alpha, re):
        return alpha > np.interp(np.log(np.maximum(re, 1.0)), self.lre, self.stall) + 0.5


class Blade:
    def __init__(self, q: dict):
        need, may = {"d_mm", "blades", "chord_mm"}, {"hub_mm", "angle_deg", "pitch_mm", "r_mm", "rpm", "thrust_n", "speed_m_s", "duct", "flow_m3h"}
        odd, miss = set(q) - need - may, [k for k in need if q.get(k) is None]
        if odd or miss:
            raise ToolProblem("rotor" + (f" misses {', '.join(sorted(miss))}" if miss else "") + (f" does not know {', '.join(sorted(odd))}" if odd else "") + f". It takes {', '.join(sorted(need | may))}")
        self.R, self.R0, self.B = q["d_mm"] / 2e3, (q.get("hub_mm") or 0.15 * q["d_mm"]) / 2e3, int(q["blades"])
        if not 0 < self.R0 < 0.95 * self.R or self.B < 1:
            raise ToolProblem(f"rotor: hub_mm ({q.get('hub_mm')}) has to be smaller than d_mm ({q['d_mm']}), and there has to be at least one blade")
        n = 36
        e = np.linspace(self.R0, self.R, n + 1)
        self.r, self.dr = (e[1:] + e[:-1]) / 2, np.diff(e)

        def along(key, v):
            if isinstance(v, (int, float)):
                return np.full(n, float(v))
            v = [float(x) for x in v]
            at = [float(x) / 1e3 for x in q["r_mm"]] if q.get("r_mm") else list(np.linspace(self.R0, self.R, len(v)))
            if len(at) != len(v) or len(v) < 2 or any(b <= a for a, b in zip(at, at[1:])):
                raise ToolProblem(f"rotor: {key} has {len(v)} values" + (f" and r_mm has {len(at)}: they belong together, from the hub outwards" if q.get("r_mm") else ": give one number or at least two from hub to tip"))
            return np.interp(self.r, at, v)
        self.c = along("chord_mm", q["chord_mm"]) / 1e3
        if (q.get("angle_deg") is None) == (q.get("pitch_mm") is None):
            raise ToolProblem("rotor needs either angle_deg or pitch_mm (how far one turn would screw it forward)")
        self.beta = np.degrees(np.arctan2(q["pitch_mm"] / 1e3, 2 * math.pi * self.r)) if q.get("pitch_mm") is not None else along("angle_deg", q["angle_deg"])
        if self.c.min() <= 0:
            raise ToolProblem("rotor: chord_mm has to be above 0 everywhere")
        self.solidity = self.B * self.c / (2 * math.pi * self.r)
        self.area = math.pi * (self.R ** 2 - self.R0 ** 2)


def _bisect(f, lo, hi, n=46):
    """Root of a rising f, for every station at once."""
    for _ in range(n):
        m = (lo + hi) / 2
        up = f(m) > 0
        lo, hi = np.where(up, lo, m), np.where(up, m, hi)
    return (lo + hi) / 2


def _forces(b, s, phi, W, rho, mu, sound):
    re, al = rho * W * b.c / mu, b.beta - np.degrees(phi)
    cl, cd = s.at(al, re, W / sound)
    q = rho * W * W / 2 * b.B * b.c
    dT, dF = q * (cl * np.cos(phi) - cd * np.sin(phi)) * b.dr, q * (cl * np.sin(phi) + cd * np.cos(phi)) * b.dr
    bad = s.stalled(al, re)
    return dict(thrust=float(dT.sum()), torque=float((dF * b.r).sum()), alpha=al, cl=cl, re=re, stalled=float(b.dr[bad].sum() / b.dr.sum()), dT=dT)


def _open(b: Blade, s: Section, rpm: float, V: float, rho, mu, sound) -> dict:
    """A propeller in the open. Classical vortex theory in the form of Drela's QPROP: the induced speed stands square to the flow over the blade, the tip loss is Prandtl's."""
    om = rpm * math.pi / 30
    Ua, Ut = np.full_like(b.r, V), om * b.r
    U = np.hypot(Ua, Ut)

    def state(psi):
        Wa, Wt = (Ua + U * np.sin(psi)) / 2, (Ut + U * np.cos(psi)) / 2
        lam = np.maximum(b.r / b.R * Wa / np.maximum(Wt, 1e-9), 1e-6)
        F = 2 / math.pi * np.arccos(np.exp(-np.minimum(b.B / 2 * (1 - b.r / b.R) / lam, 50)))
        k = 1 + HOVER * np.clip((Wa - Ua) / np.maximum(Wa, 1e-9), 0, 1)
        return Wa, Wt, np.hypot(Wa, Wt), (Ut - Wt) * 4 * math.pi * b.r / b.B * F * np.sqrt(1 + (4 * lam * b.R / (math.pi * b.B * b.r)) ** 2) / k

    def gap(psi):                                                                            # circulation the wake needs minus circulation the blade makes
        Wa, Wt, W, G = state(psi)
        cl, _ = s.at(b.beta - np.degrees(np.arctan2(Wa, Wt)), rho * W * b.c / mu, W / sound)
        return G - W * b.c * cl / 2
    p0 = np.arctan2(Ua, Ut)
    pushes = gap(p0) < 0
    lo, hi = np.where(pushes, p0, 0.0), np.where(pushes, math.radians(89.9), p0)
    psi = _bisect(gap, lo, hi)
    Wa, Wt, W, _ = state(psi)
    f = _forces(b, s, np.arctan2(Wa, Wt), W, rho, mu, sound)
    return f | dict(flow=float((2 * math.pi * b.r * Wa * b.dr).sum()))


def _ducted(b: Blade, s: Section, rpm: float, Q: float, rho, mu, sound) -> dict:
    """A fan in a tube: the same axial speed everywhere, and the swirl that the blade's torque needs."""
    om, Vx = rpm * math.pi / 30, Q / b.area

    def gap(phi):
        Wt = Vx / np.tan(phi)
        W = np.hypot(Vx, Wt)
        cl, cd = s.at(b.beta - np.degrees(phi), rho * W * b.c / mu, W / sound)
        swirl = b.B * b.c * W * W * (cl * np.sin(phi) + cd * np.cos(phi)) / (8 * math.pi * b.r * Vx)
        return om * b.r - Wt - swirl
    phi0 = np.arctan2(Vx, om * b.r)
    phi = _bisect(gap, phi0 * 0.3, np.full_like(b.r, math.radians(89.0)))
    f = _forces(b, s, phi, np.hypot(Vx, Vx / np.tan(phi)), rho, mu, sound)
    total = f["thrust"] / b.area
    P = f["torque"] * om
    static = total - rho * Vx * Vx / 2
    return f | dict(flow=Q, total=total, static=static, power=P, eta=static * Q / P if P > 0 else 0.0)


def _rotor(work, p, q, rho, mu, sound, ncrit, trip, polars) -> dict:
    b = Blade(q)
    V, duct = float(q.get("speed_m_s") or 0), bool(q.get("duct"))
    if (q.get("rpm") is None) == (q.get("thrust_n") is None):
        raise ToolProblem("rotor needs either rpm or thrust_n")
    if duct and V:
        raise ToolProblem("a fan in a duct has flow_m3h; speed_m_s is for a propeller in the open")
    if q.get("flow_m3h") is not None and not duct:
        raise ToolProblem('flow_m3h belongs to a fan in a duct: add "duct": True. A propeller in the open finds its own flow')
    many = isinstance(q.get("rpm"), (list, tuple))
    rpms = [float(x) for x in q["rpm"]] if many else [float(q["rpm"])] if q.get("rpm") is not None else None
    if rpms and (min(rpms) <= 0 or len(rpms) > 40):
        raise ToolProblem("rpm has to be above 0, and a list may have 40 values")
    if rpms is None:
        if q["thrust_n"] <= 0:
            raise ToolProblem("thrust_n has to be above 0")
        guess = 60 * math.sqrt(q["thrust_n"] / (0.1 * rho * (2 * b.R) ** 4))
        top = math.sqrt(max((0.9 * sound) ** 2 - V ** 2, 1.0)) / b.R * 30 / math.pi
        rpms = [min(guess, top) * 0.5, min(guess * 2.0, top)]
    tip = lambda n: math.hypot(n * math.pi / 30 * b.R, V)
    if max(map(tip, rpms if q.get("rpm") else [0])) > 0.95 * sound:
        raise ToolProblem(f"the tips would run at {max(map(tip, rpms)):.0f} m/s, as fast as sound ({sound:.0f} m/s). Use a lower rpm or a smaller rotor")
    warn = []
    if polars is None:
        res = [rho * n * math.pi / 30 * x * b.R * c / mu for n in (min(rpms), max(rpms)) for x, c in ((0.35, np.interp(0.35 * b.R, b.r, b.c)), (0.75, np.interp(0.75 * b.R, b.r, b.c)), (0.97, np.interp(0.97 * b.R, b.r, b.c)))]
        lo, hi = max(min(res), 8e3), max(max(res), 2e4)
        n = 2 if hi / lo < 2 else 3 if hi / lo < 8 else 4
        want = [lo * (hi / lo) ** (i / (n - 1)) for i in range(n)]
        A = [*np.arange(-10, 20.01, 1.0)]
        with ThreadPoolExecutor(2) as ex:
            got = list(ex.map(lambda k: _polar(work, f"r{k}", p, want[k], 0.0, A, ncrit, trip), range(n)))
        polars = [dict(re=float(w), **{k: [float(x) if i == 0 else g[x][i - 1] for x in g] for i, k in enumerate(COLUMNS[:3])}) for w, g in zip(want, got) if len(g) >= 12]
        if not polars:
            raise ToolProblem("XFOIL did not converge well enough for this shape and size to work out a rotor. Try a thinner or less cambered airfoil, or a larger ncrit")
        if len(polars) < n:
            warn.append("XFOIL did not converge at every Reynolds number of the blade, so some are taken from the nearest")
    s = Section(polars)

    def point(n, flow=None):
        if not duct:
            return _open(b, s, n, V, rho, mu, sound)
        return _ducted(b, s, n, flow, rho, mu, sound)

    def free(n):
        """The most a ducted fan moves: static pressure 0."""
        lo, hi = 0.02 * b.area * tip(n), 1.5 * b.area * tip(n)
        if point(n, lo)["static"] <= 0:
            raise ToolProblem("this fan makes no pressure even with little flow: a larger blade angle, more chord or more blades")
        for _ in range(40):
            m = (lo + hi) / 2
            lo, hi = (m, hi) if point(n, m)["static"] > 0 else (lo, m)
        return lo

    def curve(n):
        top = free(n)
        rows = [point(n, top * (0.2 + 0.8 * i / 16)) for i in range(17)]
        return top, rows

    def best(n):
        return max(curve(n)[1], key=lambda r: r["eta"])["flow"]
    if q.get("thrust_n") is not None:
        lo, hi = rpms
        need = q["thrust_n"]
        T = lambda n: point(n, None if not duct else (q["flow_m3h"] / 3600 if q.get("flow_m3h") else best(n)))["thrust"]
        for _ in range(12):
            if T(hi) >= need or tip(hi) > 0.9 * sound:
                break
            lo, hi = hi, min(hi * 1.4, top)
        if T(hi) < need:
            raise ToolProblem(f"{need:g} N are out of reach: at {hi:.0f} rpm, with the tips close to the speed of sound, it gives {T(hi):.3g} N. A larger rotor or more blade is needed")
        while T(lo) > need:
            lo /= 2
        for _ in range(40):
            m = (lo + hi) / 2
            lo, hi = (m, hi) if T(m) < need else (lo, m)
        rpms = [(lo + hi) / 2]

    def answer(n) -> dict:
        flow = (q["flow_m3h"] / 3600 if q.get("flow_m3h") else best(n)) if duct else None
        r = point(n, flow)
        om, D = n * math.pi / 30, 2 * b.R
        P = r["torque"] * om
        out = dict(rpm=n, thrust_n=r["thrust"], torque_nm=r["torque"], power_w=P, flow_m3h=r["flow"] * 3600, tip_mach=tip(n) / sound, stalled_pct=r["stalled"] * 100)
        if duct:
            out |= dict(pressure_pa=r["static"], total_pa=r["total"], efficiency=r["eta"])
        else:
            rps = n / 60
            out |= dict(ct=r["thrust"] / rho / rps ** 2 / D ** 4, cp=P / rho / rps ** 3 / D ** 5, advance=V / rps / D, efficiency=r["thrust"] * V / P if V and P > 0 else None,
                        figure_of_merit=r["thrust"] ** 1.5 / math.sqrt(2 * rho * math.pi * b.R ** 2) / P if not V and r["thrust"] > 0 and P > 0 else None)
        return out | dict(_r=r)
    rows = [answer(n) for n in rpms]
    one = rows[-1]
    r = one.pop("_r")
    if r["stalled"] > 0.15:
        warn.append(f"{r['stalled'] * 100:.0f} % of the blade is stalled: less blade angle" + (" or more flow" if duct else " there") + ". The numbers of a stalled blade are rough")
    if b.solidity.max() > 1:
        warn.append(f"near the hub the blades cover the whole circle (solidity {b.solidity.max():.2g}): there they work as a grid of blades and lift less than this says")
    if one["tip_mach"] > 0.65:
        warn.append(f"tips at Mach {one['tip_mach']:.2f}: shocks add drag and noise that are left out")
    lows = [x for x in (r["re"][len(b.r) * 3 // 4],) if x < 3e4]
    if lows:
        warn.append(f"Reynolds {lows[0]:.2g} at three quarters of the radius: at this size measured and calculated drag can differ by 30 % or more")
    if r["thrust"] <= 0:
        warn.append("it does not push: the blade angle is too small for this speed")
    if rho > 100 and rho * tip(one["rpm"]) ** 2 / 2 > 1e5:
        warn.append(f"the tips run at {tip(one['rpm']):.0f} m/s: near the surface the water can boil on the blades (cavitation)")
    if duct:
        warn.append("the gap at the tips, struts, guard and motor are left out. With a gap of 1 % of the radius expect a few percent less pressure, with 3 % a good deal less")
    st = dict(r_mm=[float(x) for x in b.r * 1e3], chord_mm=[float(x) for x in b.c * 1e3], angle_deg=[float(x) for x in b.beta], alpha_deg=[float(x) for x in r["alpha"]], cl=[float(x) for x in r["cl"]],
              reynolds=[float(x) for x in r["re"]])
    out = dict(**one, stations=st, solidity=float(b.solidity[len(b.r) * 3 // 4]), polars=polars, outline=[(float(x), float(y)) for x, y in p])
    if duct:
        top, c = curve(rpms[-1])
        out["curve"] = dict(flow_m3h=[x["flow"] * 3600 for x in c], pressure_pa=[x["static"] for x in c], power_w=[x["power"] for x in c], efficiency=[x["eta"] for x in c], stalled_pct=[x["stalled"] * 100 for x in c])
        out["free_flow_m3h"] = top * 3600
        if one["pressure_pa"] <= 0:
            warn.append(f"at this flow the fan holds the air back: it moves {top * 3600:.3g} m³/h at most")
    if many:
        out["table"] = {k: [x[k] for x in rows] for k in rows[0] if k != "_r"}
    return dict(**out, warnings=warn)


def cases(call) -> list[Case]:
    s, c = call("0012", re=6e6, alpha=(-2, 23, 1)), call("4412", re=6e6, alpha=(-6, 21, 1))
    cm = c["polar"]["cm"][c["polar"]["alpha_deg"].index(0.0)]
    plate = call("0006", re=1e6, alpha=0.0, trip=(0.02, 0.02))
    # three model rotors that stand still, all with straight untwisted blades. Helicopter coefficients: thrust over rho A (omega R)^2, power over rho A (omega R)^3
    book, know = "measured, Abbott and von Doenhoff, Theory of Wing Sections", "measured, Knight and Hefner, NACA TN 626, 1937"
    turn = lambda ft_s, r: ft_s * 0.3048 / r * 30 / math.pi
    kh = lambda a, pol=None: call("0015", temp_c=15, polars=pol, rotor=dict(d_mm=1524, hub_mm=229, blades=2, chord_mm=50.8, angle_deg=a, rpm=turn(251.3, 0.762)))
    ra = lambda a, pol=None: call("0012", temp_c=15, polars=pol, rotor=dict(d_mm=1323.3, hub_mm=253, blades=3, chord_mm=58.17, angle_deg=a, rpm=turn(272, 0.66167)))
    ct, cp = lambda r: r["ct"] * 4 / math.pi ** 3, lambda r: r["cp"] * 4 / math.pi ** 4

    def power_at(f, t):                                                                      # at the measured thrust
        lo = f(6)
        hi = f(11, lo["polars"])
        w = (t - ct(lo)) / (ct(hi) - ct(lo))
        mid = f(6 + 5 * w, lo["polars"])
        return cp(mid) * (t / ct(mid)) ** 1.5
    k8 = kh(8)
    wide = call("0012", rotor=dict(d_mm=2286, hub_mm=389, blades=2, chord_mm=190.5, angle_deg=8, rpm=1250))
    return [Case("NACA 0012 at Re 6e6: lift per degree", s["slope_per_deg"], 0.108, 0.05, book, "1/°"), Case("the same: least drag", s["cd_min"], 0.0058, 0.15, book, ""), Case("the same: highest lift", s["cl_max"], 1.6, 0.2, book + "; XFOIL gives more", ""),
            Case("NACA 4412 at Re 6e6: angle of no lift", c["zero_lift_deg"], -4.0, 0.1, book, "°"), Case("the same: moment", cm, -0.093, 0.15, book, ""), Case("the same: highest lift", c["cl_max"], 1.67, 0.2, book + "; XFOIL gives more", ""),
            Case("NACA 0006 turbulent from the nose, Re 1e6: drag", plate["cd"], 2 * 0.074 * 1e6 ** -0.2 * (1 + 2 * 0.06 + 60 * 0.06 ** 4), 0.1, "Prandtl's flat plate with Hoerner's form factor", ""),
            Case("Two narrow blades at 8°, standing still: thrust", ct(k8), 0.00325, 0.06, know, ""), Case("the same: power for that thrust", power_at(kh, 0.00325), 0.000247, 0.06, know, ""),
            Case("Three blades, standing still: power for a thrust of 0.0048", power_at(ra, 0.004807), 0.0004215, 0.06, "measured, Ramasamy, tabulated by Harris, NASA CR-20205001147", ""),
            Case("Two wide blades at 8°, standing still: thrust", ct(wide), 0.00459, 0.25, "measured, Caradonna and Tung, NASA TM 81232, 1981; blade elements give too much for blades this wide", "")]


TOOL = Tool(id="foil", title="Airfoils, propellers and axial fans", field="fluid", call=foil, engine="XFOIL", licence="GPL-2.0", url="https://web.mit.edu/drela/Public/web/xfoil/",
            version=_version, install="apt install xfoil xvfb xfonts-base", cases=cases,
            example='''r = d.tools.foil("4412", chord_mm=60, speed_m_s=12, alpha=(-4, 14, 1))
d.chart("polar", "Lift and drag", r.polar["alpha_deg"], {"cl": r.polar["cl"]}, "angle", "°", "lift coefficient")
fan = d.tools.foil("4412", rotor={"d_mm": 120, "hub_mm": 40, "blades": 7, "chord_mm": [18, 24], "angle_deg": [42, 24], "rpm": 2800, "duct": True})
box = d.tools.pipes([{"kind": "holes", "hole_mm": 6, "n": 90, "thick_mm": 3}], curve=list(zip(fan.curve["flow_m3h"], fan.curve["pressure_pa"])))
d.check("air", "Air through the grille", box.flow_m3h, at_least=30, unit="m³/h", domain="fluid", how="blade elements on XFOIL polars against the grille")''',
            limits="Subsonic, steady, attached or lightly separated flow over one airfoil without flaps or slots. Rotors: one airfoil along the blade, no tip gap, no struts, no noise. "
                   "Standing still, thrust at a given blade angle comes out 0 to 20 % high, most for wide blades; power for a given thrust was within 6 % on the two model rotors that the wake was fitted to. "
                   "Forward flight and ducted fans follow theory only and have not been compared with a measurement.")
