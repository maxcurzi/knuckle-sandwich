"""Controllers for things with one input and one output, with python-control: tuning, margins, sampling, delay, and a simulation with the limits of the actuator."""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np

from . import Case, Tool, ToolProblem, package_version

KINDS = ("P", "PI", "PD", "PID", "lead", "LQR", "none")
PLANT = ("num", "den", "zeros", "poles", "gain", "dc_gain", "time_constants", "A", "B", "C", "D", "t", "y", "u", "t_step", "delay_s")
FILTER = 10.0                                            # the derivative stops at this many times the crossover
POINTS = 240


# ------------------------------------------------------------------ the plant
def _floats(v, what: str) -> np.ndarray:
    try:
        a = np.atleast_1d(np.array(v, float))
    except (TypeError, ValueError):
        raise ToolProblem(f"{what} has to be numbers, got {v!r}") from None
    if a.ndim != 1 or not len(a) or not np.isfinite(a).all():
        raise ToolProblem(f"{what} has to be a list of finite numbers, got {v!r}")
    return a


def _roots(v, what: str) -> np.ndarray:
    try:
        a = np.array([complex(*x) if isinstance(x, (list, tuple)) else complex(x) for x in v])
    except (TypeError, ValueError):
        raise ToolProblem(f"{what} is a list of numbers in rad/s, a complex one as (real, imaginary)") from None
    if len(a) and abs(np.imag(np.poly(a))).max() > 1e-9 * abs(np.poly(a)).max():
        raise ToolProblem(f"{what}: complex ones come in pairs, (-3, 4) and (-3, -4)")
    return a


def _identify(p: dict) -> dict:
    """A model from a recorded step: first order, second order, or first order that keeps running (a motor's position), each with a delay. Gain and offset follow by linear least squares."""
    from scipy.optimize import least_squares
    t, y = _floats(p["t"], "t of the plant"), _floats(p["y"], "y of the plant")
    u = float(p.get("u", 1.0))
    if len(t) != len(y) or len(t) < 8 or (np.diff(t) <= 0).any() or not u:
        raise ToolProblem("a recorded step needs t and y of the same length, at least 8 points with the time rising, and u: the size of the step that was applied")
    if len(t) > 400:                                     # means of neighbours: as good, and quicker
        k = len(t) // 200
        t, y = (a[:len(a) // k * k].reshape(-1, k).mean(1) for a in (t, y))
    s = t - float(p.get("t_step", 0.0))
    if s[-1] <= 0:
        raise ToolProblem("the record ends before the step at t_step")
    T, spread = s[-1], np.ptp(y)
    if spread <= 0:
        raise ToolProblem("y does not move, so there is nothing to identify")

    def first(q):
        x = np.maximum(s - q[1], 0)
        return 1 - np.exp(-x / q[0])

    def runs(q):
        x = np.maximum(s - q[1], 0)
        return x - q[0] * (1 - np.exp(-x / q[0]))

    def second(q):
        w, z, x = q[0], q[2], np.maximum(s - q[1], 0)
        r = np.sqrt(complex(z * z - 1)) if abs(z - 1) > 1e-6 else 1e-3 + 0j
        a, b = w * (-z + r), w * (-z - r)
        return np.real(1 + (b * np.exp(a * x) - a * np.exp(b * x)) / (a - b))

    def fit(shape, q):
        A = np.c_[shape(q), np.ones(len(s))]
        c = np.linalg.lstsq(A, y, rcond=None)[0]
        return A @ c - y, c
    step = np.median(np.diff(s))
    best = {}
    for name, shape, starts, lo, hi in (
            ("first order", first, [(T * k, d) for k in (.03, .1, .3) for d in (0, .05 * T)], (step * .02, 0), (20 * T, .9 * T)),
            ("runs on", runs, [(T * k, d) for k in (.03, .2) for d in (0, .05 * T)], (step * .02, 0), (5 * T, .9 * T)),
            ("second order", second, [(k / T, d, z) for k in (5, 25) for d in (0, .03 * T) for z in (.3, 1.2)], (.05 / T, 0, .01), (6 / step, .9 * T, 20))):
        for q0 in starts:
            try:
                r = least_squares(lambda q: fit(shape, q)[0] / spread, np.clip(q0, np.array(lo) * 1.01 + 1e-12, np.array(hi) * .99), bounds=(lo, hi), x_scale=np.maximum(np.abs(q0), 1e-3 * np.array(hi)), max_nfev=80)
            except ValueError:
                continue
            if name not in best or r.cost < best[name][0]:
                best[name] = (r.cost, r.x, fit(shape, r.x)[1])
    name = "first order"                                 # the simplest that explains the record nearly as well as the best
    for k in ("runs on", "second order"):
        if k in best and best[k][0] < 0.7 * best[name][0] and best[name][0] > 1e-12 * len(s):
            name = k
    cost, q, c = best[name]
    K = float(c[0]) / u
    out = dict(kind=name, gain=K, delay_s=float(q[1]) if q[1] > 0.02 * step else 0.0, offset=float(c[1]), fit_pct=float(100 * (1 - math.sqrt(2 * cost) * spread / np.linalg.norm(y - y.mean()))))
    if name == "second order":
        out.update(wn_rad_s=float(q[0]), damping=float(q[2]), num=[K * q[0] ** 2], den=[1, 2 * q[2] * q[0], q[0] ** 2])
    elif name == "first order":
        out.update(tau_s=float(q[0]), num=[K], den=[q[0], 1])
    else:
        out.update(tau_s=float(q[0]), num=[K], den=[q[0], 1, 0])
    out.update(t=t, y=y, y_model=fit({"first order": first, "runs on": runs, "second order": second}[name], q)[0] + y)
    return out


def _plant(p) -> tuple:
    """(python-control state space, delay, numerator, denominator, what was identified)."""
    import control as ct
    if not isinstance(p, dict):
        raise ToolProblem("plant is a dict: dict(num=[...], den=[...]), dict(poles=[...], zeros=[...], gain=), dict(dc_gain=, time_constants=[...]), dict(A=, B=, C=) or a recorded step dict(t=[...], y=[...], u=)")
    odd = [k for k in p if k not in PLANT]
    if odd:
        raise ToolProblem(f"the plant has no '{odd[0]}'. It takes {', '.join(PLANT)}")
    delay, seen = float(p.get("delay_s", 0)), None
    if "t" in p or "y" in p:
        if "t" not in p or "y" not in p:
            raise ToolProblem("a recorded step needs both t and y")
        seen = _identify(p)
        num, den, delay = seen["num"], seen["den"], delay + seen["delay_s"]
    elif "A" in p:
        if "B" not in p:
            raise ToolProblem("a state space plant needs A and B, and C for its output")
        A = np.atleast_2d(np.array(p["A"], float))
        n = len(A)
        B = np.array(p["B"], float).reshape(n, -1) if np.size(p["B"]) % n == 0 else np.zeros((0, 0))
        C = np.atleast_2d(np.array(p.get("C", np.eye(1, n)), float))
        if A.shape != (n, n) or B.shape[0] != n or C.shape[1] != n:
            raise ToolProblem(f"A has to be square, B needs {n} rows and C {n} columns")
        D = np.array(p["D"], float).reshape(len(C), B.shape[1]) if p.get("D") is not None else np.zeros((len(C), B.shape[1]))
        return ct.ss(A, B, C, D), delay, None, None, None
    elif "num" in p or "den" in p:
        if "num" not in p or "den" not in p:
            raise ToolProblem("a transfer function needs num and den: the coefficients of powers of s, highest first")
        num, den = _floats(p["num"], "num"), _floats(p["den"], "den")
    elif "time_constants" in p:
        tc = _floats(p["time_constants"], "time_constants")
        num, den = [float(p.get("dc_gain", p.get("gain", 1.0)))], np.array([1.0])
        for x in tc:
            den = np.polymul(den, [x, 1])
    elif "poles" in p:
        P, Z = _roots(p["poles"], "poles"), _roots(p.get("zeros", []), "zeros")
        num, den = np.real(np.poly(Z)) * np.ones(1), np.real(np.poly(P)) * np.ones(1)
        if "dc_gain" in p:
            if not num[-1] or not den[-1]:
                raise ToolProblem("a plant with a pole or a zero at 0 has no dc_gain: give gain, the k in k (s - z1).../((s - p1)...)")
            num = num * float(p["dc_gain"]) * den[-1] / num[-1]
        else:
            num = num * float(p.get("gain", 1.0))
    else:
        raise ToolProblem("the plant is empty: give num and den, poles and gain, dc_gain and time_constants, A, B and C, or a recorded step t, y and u")
    num, den = np.trim_zeros(np.atleast_1d(np.array(num, float)), "f"), np.trim_zeros(np.atleast_1d(np.array(den, float)), "f")
    if not len(num) or not len(den):
        raise ToolProblem("the plant has no gain, or its denominator is zero")
    if len(num) > len(den):
        raise ToolProblem("the plant has more zeros than poles, which nothing real has: check num and den, highest power of s first")
    num, den = num / den[0], den / den[0]
    if len(den) == 1:
        return ct.ss(np.zeros((1, 1)) - 1e6, [[0.0]], [[0.0]], [[num[0]]]), delay, num, den, seen
    n = len(den) - 1                                     # companion form, scaled so that its states are of the same size
    b = np.r_[np.zeros(n + 1 - len(num)), num]
    A = np.zeros((n, n)); A[0], A[1:, :-1] = -den[1:], np.eye(n - 1)
    w = max(abs(np.roots(den)).max(), 1e-9)
    S = w ** -np.arange(n, dtype=float)
    A, B, C = A * S[None] / S[:, None], np.eye(n, 1), (b[1:] - b[0] * den[1:]) * S
    return ct.ss(A, B, C[None], [[b[0]]]), delay, num, den, seen


# ------------------------------------------------------------------ the loop seen in frequency
def _held(A, B, T: float):
    """exp(A T) and the integral of exp(A t) B over T."""
    n, m = B.shape
    M = np.zeros((n + m, n + m)); M[:n, :n], M[:n, n:] = A * T, B * T
    k = max(int(math.ceil(math.log2(max(np.abs(M).sum(1).max(), 1e-300)))) + 5, 0)            # halve until the norm is under 1/32, sum the series, square back
    M = M / 2.0 ** k
    E = P = np.eye(n + m)
    for i in range(1, 9):
        P = P @ M / i
        E = E + P
    for _ in range(k):
        E = E @ E
    return E[:n, :n], E[:n, n:]


def _sampled(A, B, T: float, delay: float):
    """x[k+1] = Ad x[k] + B0 u[k-m] + B1 u[k-m-1] for an input that is held for T and arrives `delay` later. Exact."""
    m = int(math.floor(delay / T + 1e-9))
    f = max(delay / T - m, 0.0)
    Ad, whole = _held(A, B, T)
    if f < 1e-9:
        return Ad, whole, np.zeros_like(whole), m
    E, B0 = _held(A, B, (1 - f) * T)
    return Ad, B0, E @ _held(A, B, f * T)[1], m


class _Loop:
    """Plant with delay, and the hold of a sampled controller."""

    def __init__(self, sys, delay, Ts):
        self.A, self.B, self.C, self.D = (np.asarray(x, float) for x in (sys.A, sys.B, sys.C, sys.D))
        self.delay, self.Ts = delay, Ts
        self.disc = _sampled(self.A, self.B, Ts, delay) if Ts else None
        self.n = len(self.A)

    def states(self, w):
        """From the input to the states, over w."""
        if not self.Ts:
            return np.linalg.solve(1j * w[:, None, None] * np.eye(self.n) - self.A, np.broadcast_to(self.B.astype(complex), (len(w), *self.B.shape))) * np.exp(-1j * w * self.delay)[:, None, None]
        z = np.exp(1j * w * self.Ts)
        Ad, B0, B1, m = self.disc
        return np.linalg.solve(z[:, None, None] * np.eye(self.n) - Ad, B0[None] * (z ** -m)[:, None, None] + B1[None] * (z ** -(m + 1.0))[:, None, None])

    def plant(self, w):
        late = np.exp(-1j * w * self.delay) if not self.Ts else np.exp(-1j * w * self.Ts * math.ceil(self.delay / self.Ts - 1e-9))
        return (self.C @ self.states(w))[:, 0, 0] + self.D[0, 0] * late


class _Law:
    """u = gain_r r - C(s) y. For a PID the derivative sees the measurement only, so that a step in the target does not kick."""

    def __init__(self, kind, kp=0.0, ki=0.0, kd=0.0, tf=0.0, wz=None, wp=None, Ts=None):
        self.kind, self.kp, self.ki, self.kd, self.wz, self.wp, self.Ts = kind, kp, ki, kd, wz, wp, Ts
        self.tf = max(tf, Ts or 0.0) if kd else 0.0      # a filter faster than the sampling would ring

    def _s(self, w):
        return 1j * w if not self.Ts else 2 / self.Ts * 1j * np.tan(w * self.Ts / 2)          # the bilinear rule, as in the code that runs

    def back(self, w):
        s = self._s(w)
        if self.kind == "lead":
            return self.kp * (1 + s / self.wz) / (1 + s / self.wp)
        return self.kp + self.ki / s + self.kd * s / (1 + s * self.tf)

    def ahead(self, w):
        return self.back(w) if self.kind == "lead" else self.kp + self.ki / self._s(w)

    def gains(self) -> dict:
        if self.kind == "lead":
            return dict(kp=float(self.kp), zero_rad_s=float(self.wz), pole_rad_s=float(self.wp))
        return dict(kp=float(self.kp), ki=float(self.ki), kd=float(self.kd), filter_s=float(self.tf))


def _tune(kind: str, P: complex, wc: float, pm: float, Ts, runs: bool) -> _Law:
    """The controller that makes |C P| = 1 at wc with a phase of pm - 180 degrees there. For a plant that integrates by itself (`runs`) the integral stays weak, because two of them make every step overshoot."""
    from scipy.optimize import brentq
    f = wc / 2 / math.pi
    if not np.isfinite(P) or abs(P) < 1e-300:
        raise ToolProblem(f"the plant does not answer at {f:.4g} Hz")
    need = (math.degrees(-np.angle(P)) + pm - 180 + 180) % 360 - 180           # phase the controller has to add
    w = wc if not Ts else 2 / Ts * math.tan(wc * Ts / 2)
    have = pm - need                                                           # what is left when the controller adds nothing
    if kind == "P":
        return _Law("P", kp=1 / abs(P) * (1 if abs(np.angle(P)) <= math.pi else 1), Ts=Ts)
    if kind == "PI":
        if need > -0.5:
            raise ToolProblem(f"at {f:.4g} Hz the plant with its delay leaves {have:.0f} degrees of phase margin before the integral takes its part, so a PI cannot give {pm:.0f}. Ask for a lower crossover, less margin, or use PID")
        th = math.radians(max(need, -9.5 if runs else -84))
        kp = math.cos(th) / abs(P)
        return _Law("PI", kp=kp, ki=-math.tan(th) * kp * w, Ts=Ts)
    tf = max(1 / (FILTER * w), Ts or 0)
    d = 1j / (1 + 1j * w * tf)                                                 # derivative of a sine at wc through its filter, per wc
    if kind == "lead":
        if need < 1:
            raise ToolProblem(f"at {f:.4g} Hz the plant has {have:.0f} degrees of margin by itself: it does not need a lead for {pm:.0f}. Use P or PI, or ask for a higher crossover")
        if need > 72:
            raise ToolProblem(f"a lead would have to add {need:.0f} degrees at {f:.4g} Hz, more than one stage can (about 70). Ask for a lower crossover or less margin")
        a = (1 - math.sin(math.radians(need))) / (1 + math.sin(math.radians(need)))
        return _Law("lead", kp=math.sqrt(a) / abs(P), wz=w * math.sqrt(a), wp=w / math.sqrt(a), Ts=Ts)
    if kind == "PD":
        if need < 0.5:
            raise ToolProblem(f"at {f:.4g} Hz the plant has {have:.0f} degrees of margin by itself: a derivative is not needed for {pm:.0f}. Use P or PI, or ask for a higher crossover")
        g = lambda x: np.angle(1 + x * d, deg=True) - need
    else:
        slow = lambda x: 1 / max(4 * x, 6.0 if runs else 0.0)                  # integral time four times the derivative time
        g = lambda x: np.angle(1 - 1j * slow(x) + x * d, deg=True) - need
    top = np.angle(d, deg=True)
    if need > top - 3:
        raise ToolProblem(f"at {f:.4g} Hz the controller would have to add {need:.0f} degrees of phase and a {kind} can add about {top - 3:.0f}. Ask for a lower crossover, less margin, a shorter delay or faster sampling")
    if g(1e-3) > 0:                                                            # more than enough phase: the derivative is not worth having
        th = math.radians(max(need, -84) if not runs else math.degrees(-math.atan(1 / 6)))
        return _Law("PID", kp=math.cos(th) / abs(P), ki=-math.tan(th) * math.cos(th) / abs(P) * w, Ts=Ts)
    x = brentq(g, 1e-3, 1e4)
    i = slow(x) if kind == "PID" else 0.0
    kp = 1 / abs(P) / abs(1 + x * d - 1j * i)
    return _Law(kind, kp=kp, ki=kp * w * i, kd=kp * x / w, tf=tf, Ts=Ts)


def _cross(x, y, level: float = 0.0):
    """Where y passes `level`, by straight lines between the points: (x, index, rising)."""
    s = np.sign(y - level)
    i = np.nonzero(s[:-1] * s[1:] < 0)[0]
    return [(x[k] + (x[k + 1] - x[k]) * (level - y[k]) / (y[k + 1] - y[k]), k, y[k + 1] > y[k]) for k in i]


def _margins(L, w) -> dict:
    """From the open loop over a dense grid of w: phase margin, gain margins, delay margin and the peak of the sensitivity."""
    lw, db, ph = np.log(w), 20 * np.log10(np.maximum(np.abs(L), 1e-300)), np.unwrap(np.angle(L))
    pm, wc, dm = None, None, None
    for x, k, _ in _cross(lw, db):
        a = np.interp(x, lw[k:k + 2], ph[k:k + 2])
        m = (math.degrees(a) + 180 + 180) % 360 - 180
        if pm is None or abs(m) < abs(pm):
            pm, wc = m, math.exp(x)
        if m > 0 and (dm is None or math.radians(m) / math.exp(x) < dm):
            dm = math.radians(m) / math.exp(x)
    up, down, wu = None, None, None
    turn = (ph + math.pi) / (2 * math.pi)                                      # a whole number where the phase is -180 (mod 360)
    if abs(turn[-1] - round(turn[-1])) < 1e-6:                                 # a sampled loop can get there right at half its sampling rate
        turn[-1] = round(turn[-1]) + math.copysign(1e-9, turn[-1] - turn[-2])
    for k in np.nonzero(np.floor(turn[:-1]) != np.floor(turn[1:]))[0]:
        f = (max(math.floor(turn[k]), math.floor(turn[k + 1])) - turn[k]) / (turn[k + 1] - turn[k])
        g = -(db[k] + f * (db[k + 1] - db[k]))
        if g > 0 and (up is None or g < up):
            up, wu = g, math.exp(lw[k] + f * (lw[k + 1] - lw[k]))
        if g < 0 and (down is None or g > down):
            down = g
    return dict(pm=pm, wc=wc, dm=dm, up=up, down=down, wu=wu, ms=float(1 / np.abs(1 + L).min()))


# ------------------------------------------------------------------ in time
class _Closed:
    """The closed loop as one linear recursion z[k+1] = M z[k] + g r + gd d with steps of `T`. z holds the plant's states, the inputs still on their way through the delay, and the memory of the controller."""

    def __init__(self, loop: _Loop, law, K, integral, kr, T: float):
        self.T, n = T, loop.n
        A, B0, B1, m = loop.disc if loop.Ts else _sampled(loop.A, loop.B, T, loop.delay - T / 2 if loop.delay >= T / 2 else 0.0)       # a continuous controller has no hold: take its half step off the delay
        if law is not None and not loop.Ts:
            law = _Law(law.kind, law.kp, law.ki, law.kd, law.tf, law.wz, law.wp, T)
        lines = m + 1                                    # u[k-1] ... u[k-m-1]
        a = _recipe(law) if law is not None else None
        kinds = (["lead"] if a["b"] is not None else ["I"] * bool(a["ki"]) + ["D"] * bool(a["kd"])) if a else ["I"] * bool(integral)
        N = n + lines + len(kinds)
        at = {k: n + lines + i for i, k in enumerate(kinds)}
        M, g, y, u = np.zeros((N, N)), np.zeros(N), np.zeros(N), np.zeros(N)
        y[:n] = loop.C[0]                                # y[k] = C x[k] + D u[k - max(m, 1)]: what passes straight through is seen one sample later at the earliest
        y[n + max(m, 1) - 1] += loop.D[0, 0]
        self.y = y.copy()
        if not loop.Ts and loop.delay < T / 2:           # or, with next to no delay, look ahead
            E, G = _held(loop.A, loop.B, T / 2 - loop.delay)
            y[:n], y[n] = loop.C[0] @ E, y[n] + (loop.C @ G)[0, 0]
        out = np.zeros(N)                                # what one unit of u[k] does to z[k+1]
        if a is None:
            u[:n], ur = -K[:n], kr
            if not loop.Ts and loop.delay < T / 2:
                u[:n], u[n] = -K[:n] @ E, -K[:n] @ G[:, 0]
            if integral:
                u[at["I"]] = -K[n]
                M[at["I"]] = -y * T; M[at["I"], at["I"]] += 1
                g[at["I"]] = T
        elif "lead" in at:                               # u = b0 e + s, s' = b1 e - a u
            i = at["lead"]
            u, ur = -a["b"][0] * y, a["b"][0]
            u[i] += 1
            M[i], g[i], out[i] = -a["b"][1] * y, a["b"][1], -a["a"]
        else:                                            # u = kp e + (s + ki e) + (w - kd y), s' = s + 2 ki e, w' = p w + kd (1 - p) y
            u, ur = -(a["kp"] + a["ki"] + a["kd"]) * y, a["kp"] + a["ki"]
            if "I" in at:
                i = at["I"]
                u[i] += 1
                M[i], g[i] = -2 * a["ki"] * y, 2 * a["ki"]
                M[i, i] += 1
            if "D" in at:
                i = at["D"]
                u[i] += 1
                M[i] = a["kd"] * (1 - a["pole"]) * y
                M[i, i] += a["pole"]
        M[:n, :n] = A
        for back, B in ((m, B0), (m + 1, B1)):
            if back == 0:
                out[:n] += B[:, 0]
            else:
                M[:n, n + back - 1] += B[:, 0]
        out[n] = 1
        for k in range(1, lines):
            M[n + k, n + k - 1] = 1
        self.M, self.g, self.gd = M + np.outer(out, u), g + out * ur, np.r_[(B0 + B1)[:, 0], np.zeros(N - n)]
        self.seen, self.u, self.ur, self.out, self.at, self.n, self.m, self.loop, self.hold = y, u, ur, out, at, n, m, loop, a is None

    def poles(self) -> np.ndarray:
        """As rates in rad/s."""
        z = np.linalg.eigvals(self.M)
        z = z[np.abs(z) > 1e-6]
        e = np.log(z.astype(complex)) / self.T
        return e[np.argsort(-e.real)]

    def rest(self, r, limit):
        """y after a long time with the target at r, if the loop gets there without its actuator at the limit."""
        try:
            z = np.linalg.solve(np.eye(len(self.M)) - self.M, self.g * r)
        except np.linalg.LinAlgError:
            return None
        u = float(self.u @ z) + self.ur * r
        return float(self.seen @ z) if np.isfinite(z).all() and (not limit or limit[0] <= u <= limit[1]) else None

    def _linear(self, z, c, N):
        """N more states, by doubling: the second half follows from the first through M to the power of its length."""
        Z, P, s = z[:, None], self.M, c
        while Z.shape[1] < N + 1:
            Z = np.hstack([Z, P @ Z + s[:, None]])
            s = P @ s + s
            P = P @ P
        return Z[:, :N + 1]

    def run(self, r, d, k_d, N, limit) -> tuple:
        """(states, u, samples at the limit) with a step r at 0 and a disturbance d on the plant's input from sample k_d on."""
        Z, U, full, z, k = np.zeros((len(self.M), N + 1)), np.zeros(N + 1), 0, np.zeros(len(self.M)), 0
        lo, hi = limit if limit else (-math.inf, math.inf)
        bounds = [(0, min(k_d, N), 0.0)] + ([(k_d, N, d)] if k_d < N else [])
        for a, b, dist in bounds:
            c = self.g * r + self.gd * dist
            while k < b or (b == N and k == b):
                S = self._linear(z, c, b - k)
                u = self.u @ S + self.ur * r
                bad = np.nonzero((u < lo) | (u > hi) | ~np.isfinite(u))[0]
                ok = int(bad[0]) if len(bad) else S.shape[1]
                Z[:, k:k + ok], U[k:k + ok] = S[:, :ok], u[:ok]
                if not len(bad):
                    k, z = b, S[:, -1]
                    break
                if not np.isfinite(S[:, ok]).all():
                    Z[:, k + ok:], U[k + ok:] = np.nan, np.nan
                    return Z, U, full
                k, z, calm = k + ok, S[:, ok], 0
                while k < b or (b == N and k == b):      # sample by sample while the actuator gives all it has
                    want = float(self.u @ z) + self.ur * r
                    v = min(max(want, lo), hi)
                    Z[:, k], U[k] = z, v
                    nz = self.M @ z + c + self.out * (v - want)
                    if v != want:
                        full, calm = full + 1, 0
                        e = r - float(self.seen @ z)
                        if "I" in self.at and (self.hold or (want - v) * e > 0):      # the integral waits while the actuator is at its limit and the error pushes further
                            nz[self.at["I"]] = z[self.at["I"]]
                    else:
                        calm += 1
                    z, k = nz, k + 1
                    if not abs(z).max() < 1e15:
                        Z[:, k:], U[k:] = np.nan, np.nan
                        return Z, U, full
                    if calm >= 5:
                        break
                if b == N and k > b:
                    break
            k = min(k, b)
        return Z, U, full

    def output(self, Z, U, d, k_d, want: int) -> tuple:
        """(t, y, u) with points between the samples when there are few of them."""
        N = Z.shape[1]
        sub = min(max(int(math.ceil(want / N)), 1), 20)
        y = self.y @ Z
        if self.loop.D[0, 0] and self.m == 0:            # after the sample the new input shows at once
            y = self.loop.C[0] @ Z[:self.n] + self.loop.D[0, 0] * U
        t = np.arange(N) * self.T
        if sub == 1:
            return t, y, U
        L, n, m = self.loop, self.n, self.m
        f = max(L.delay / self.T - m, 0.0) * self.T
        line = np.vstack([U[None], Z[n:n + m + 1]])      # u[k], u[k-1], ...
        first, then = line[m + 1] if m + 1 < len(line) else line[-1], line[m]
        dist = np.where(np.arange(N) >= k_d, d, 0.0)
        ys = [y]
        for j in range(1, sub):
            a = j * self.T / sub
            E1, G1 = _held(L.A, L.B, min(a, f)) if f > 0 else (np.eye(n), np.zeros((n, 1)))
            X = E1 @ Z[:n] + G1 * (first + dist)
            now = first
            if a > f:
                E2, G2 = _held(L.A, L.B, a - f)
                X, now = E2 @ X + G2 * (then + dist), then
            ys.append(L.C[0] @ X + L.D[0, 0] * now)
        tt = (t[:, None] + np.arange(sub)[None] * self.T / sub).ravel()
        cut = (N - 1) * sub + 1
        return tt[:cut], np.array(ys).T.ravel()[:cut], np.repeat(U, sub)[:cut]


def _recipe(law: _Law) -> dict:
    """The numbers the code needs for one sample: ki and kd already contain the sampling time."""
    T = law.Ts
    if law.kind == "lead":
        a0 = 1 + 2 / (T * law.wp)
        return dict(kp=0.0, ki=0.0, kd=0.0, pole=0.0, b=[law.kp * (1 + 2 / (T * law.wz)) / a0, law.kp * (1 - 2 / (T * law.wz)) / a0], a=(1 - 2 / (T * law.wp)) / a0)
    return dict(kp=law.kp, ki=law.ki * T / 2, kd=2 * law.kd / (2 * law.tf + T) if law.kd else 0.0, pole=(2 * law.tf - T) / (2 * law.tf + T) if law.kd else 0.0, b=None, a=0.0)


def _step_numbers(t, y, r, last) -> dict:
    """Overshoot, rise from 10 to 90 %, time until it stays within 2 %. `last` is where it ends up, if that is known."""
    if not np.isfinite(y).all():
        return dict(overshoot_pct=None, rise_s=None, settle_s=None, end=None)
    z = y / r
    end = last / r if last is not None else float(np.mean(z[-max(len(z) // 50, 1):]))
    if abs(end) < 1e-9:
        return dict(overshoot_pct=None, rise_s=None, settle_s=None, end=end * r)
    q = z / end
    k = int(q.argmax())
    top = q[k]
    if 0 < k < len(q) - 1:                               # the top lies between the samples
        a, b, c = q[k - 1:k + 2]
        if a - 2 * b + c < 0:
            top = b - (a - c) ** 2 / 8 / (a - 2 * b + c)
    at = lambda v: next((x for x, _, up in _cross(t, q, v) if up), None)
    a, b = at(0.1), at(0.9)
    out = np.nonzero(np.abs(q - 1) > 0.02)[0]
    settle = 0.0 if not len(out) else None if out[-1] >= len(q) - 2 else float(t[out[-1]] + (t[out[-1] + 1] - t[out[-1]]) * (abs(q[out[-1]] - 1) - 0.02) / max(abs(q[out[-1]] - 1) - abs(q[out[-1] + 1] - 1), 1e-12))
    return dict(overshoot_pct=float(max(top - 1, 0) * 100), rise_s=b - a if a is not None and b is not None else None, settle_s=settle, end=end * r)


# ------------------------------------------------------------------ the tool
def control(work: Path, plant: dict, kind: str = "PID", crossover_hz: float | None = None, bandwidth_hz: float | None = None, phase_margin_deg: float = 60, gains: dict | None = None, sample_hz: float | None = None,
            limit: tuple | float | None = None, target: float = 1.0, disturbance: float = 0.0, seconds: float | None = None, q: list | None = None, r: float | None = None, integral: bool = False) -> dict:
    """Finds the gains of a controller for something with one input and one output, and says how good the loop is: margins, step response, what a disturbance does, with delay, sampling and the actuator's limits.

    plant: what is controlled, from its input u (volts, newtons, watts, ...) to the output y that is measured. One of
      dict(num=[...], den=[...])                      coefficients of powers of s, highest first: 5 / (0.1 s² + s) is num=[5], den=[0.1, 1, 0]
      dict(poles=[...], zeros=[...], gain=k)          k (s - z1).../((s - p1)...) in rad/s, complex ones as (real, imaginary) in pairs; dc_gain= instead of gain= gives y per u at rest
      dict(dc_gain=2, time_constants=[0.5, 0.05])     2 / ((0.5 s + 1)(0.05 s + 1)), seconds
      dict(A=, B=, C=)                                state space
      dict(t=[...], y=[...], u=5, t_step=0)           a recorded step of size u at t_step: first or second order with a delay is fitted, and comes back as `model` with fit_pct
      Add delay_s= for dead time anywhere in the loop: sensor, computing, a pipe.
    kind: "PID" (integral time four times the derivative time), "PI", "PD", "P", "lead", "LQR", or "none" with gains=dict(kp=, ki=, kd=, filter_s=) to look at gains you already have.
    crossover_hz: where the open loop passes 1. This is the speed of the loop: the closed loop is about 1.3 to 2 times as fast. Or bandwidth_hz: where the closed loop has lost 3 dB; the crossover is then searched for.
      With neither, the fastest crossover that keeps phase_margin_deg and a gain margin of 2 (needs a delay, a sample_hz or enough poles, otherwise nothing sets a limit). phase_margin_deg: 60 is calm, 45 is brisk with about 20 % overshoot.
    sample_hz: how often the controller runs. Its hold is counted exactly; add computing time to delay_s. Without it the controller is continuous.
    limit: (lowest, highest) u the actuator can give, or one number for both ways. target: size of the step that is simulated. disturbance: a step added to u in the second half of the simulation, in the units of u.
    LQR: plant with A and B. q: weight of every state (a list, or a matrix), r: weight of the input. A good start is 1 / largest² of each. integral=True adds the integral of (target - y), with its weight as one more number in q.

    The controller is u = kp (target - y) + ki integral(target - y) - kd dy/dt, with dy/dt smoothed over filter_s. For LQR u = kr target - K x [- ki integral]. A lead is kp (1 + s / zero_rad_s) / (1 + s / pole_rad_s) on the error.
    Returns stable, gains {kp, ki, kd, filter_s}, phase_margin_deg, gain_margin (how many times the gain may grow), delay_margin_s, crossover_hz, bandwidth_hz, ms (peak of the sensitivity; under 2 is robust), overshoot_pct, rise_s (10 to 90 %),
    settle_s (stays within 2 %; None = not within the simulated time), end_error, peak_u, at_limit_s, and with a disturbance dip (largest deviation it causes), dip_end and recover_s (back within a tenth of the dip).
    poles [(rad/s real, imaginary)]. For charts: t, y, u; f_hz, loop_db, loop_deg. discrete {...} has the numbers for code that runs at sample_hz, and the file controller is that code in C.
    """
    import control as ct
    if kind not in KINDS:
        raise ToolProblem(f"kind is one of {', '.join(KINDS)}, got {kind!r}")
    sys, delay, num, den, seen = _plant(plant)
    if delay < 0:
        raise ToolProblem("delay_s cannot be negative")
    Ts = 1 / float(sample_hz) if sample_hz else None
    if sample_hz is not None and not 0 < float(sample_hz) < math.inf:
        raise ToolProblem(f"sample_hz has to be above zero, got {sample_hz}")
    if not 5 <= float(phase_margin_deg) <= 89.5:
        raise ToolProblem(f"phase_margin_deg has to lie from 5 to 89, got {phase_margin_deg}")
    if not target:
        raise ToolProblem("target is the size of the step that is simulated and cannot be zero")
    if limit is not None:
        limit = (-abs(float(limit)), abs(float(limit))) if isinstance(limit, (int, float)) else tuple(float(x) for x in limit)
        if len(limit) != 2 or not limit[0] < limit[1] or limit[0] > 0 or limit[1] < 0:
            raise ToolProblem(f"limit is (lowest, highest) around zero, such as (-12, 12) or (0, 100), got {limit}")
    warn = []
    loop = _Loop(sys, delay, Ts)
    if (loop.B.shape[1] != 1 or loop.C.shape[0] != 1) and kind != "LQR":
        raise ToolProblem("this plant has several inputs or outputs: pick one of each, or use LQR")
    p_open = np.linalg.eigvals(loop.A)
    if den is not None and len(den) == 1:
        p_open = np.zeros(0)
    top = math.pi / Ts * (1 - 1e-12) if Ts else math.inf
    law, K, kr, wc = None, None, 0.0, None

    if kind == "LQR":
        if "A" not in plant:
            raise ToolProblem("LQR feeds back every state, so it needs the plant as A, B and C. For a transfer function use PID or lead")
        n, nu = loop.B.shape
        want = n + (1 if integral else 0)
        if q is None or r is None:
            raise ToolProblem(f"LQR needs q=[...] with {want} weights, one for each state{' and one for the integral' if integral else ''}, and r=, the weight of the input. A good start is 1 / (largest value you accept)² of each")
        Q = np.array(q, float)
        Q = np.diag(Q) if Q.ndim == 1 else Q
        R = np.diag(np.atleast_1d(np.array(r, float)) * np.ones(nu)) if np.ndim(r) < 2 else np.array(r, float)
        if Q.shape != (want, want) or R.shape != (nu, nu):
            raise ToolProblem(f"q needs {want} weights and r {nu}, got {Q.shape} and {R.shape}")
        A, B = loop.A, loop.B
        if Ts:
            A, B = _held(A, B, Ts)
        if integral:
            step = Ts or 1.0
            A = np.block([[A, np.zeros((n, 1))], [-loop.C[:1] * step, np.eye(1) if Ts else np.zeros((1, 1))]])
            B = np.vstack([B, -loop.D[:1] * step])
        try:
            K = np.asarray((ct.dlqr if Ts else ct.lqr)(A, B, Q * (Ts or 1), R * (Ts or 1))[0], float)
        except Exception as e:
            raise ToolProblem(f"there is no LQR for this plant: {str(e)[:200]}. The input has to reach every unstable state, and q must not leave one of them without a weight") from None
        if not np.isfinite(K).all():
            raise ToolProblem("there is no LQR for this plant: the input has to reach every unstable state")
        if nu > 1 or loop.C.shape[0] > 1:
            e = np.linalg.eigvals(A - B @ K)
            e = np.log(e.astype(complex)) / Ts if Ts else e
            return dict(stable=bool(e.real.max() < 0), gains=dict(K=K.tolist()), poles=[[float(x.real), float(x.imag)] for x in sorted(e, key=lambda x: -x.real)],
                        warnings=["several inputs or outputs: only the gains and the poles without delay are worked out"])
        K = K[0]
        if not integral:
            dc = np.linalg.solve(loop.A - loop.B @ K[None, :n], loop.B)
            gain = float((loop.C @ dc)[0, 0])                                   # y per target at rest is minus this
            gain = float((-(loop.C - loop.D @ K[None, :n]) @ dc + loop.D)[0, 0])
            kr = 1 / gain if abs(gain) > 1e-12 else 0.0
            if not kr:
                warn.append("this input cannot move y at rest, so there is no gain for the target: the loop only holds zero")
    elif kind == "none" or gains is not None:
        if not gains:
            raise ToolProblem("give the gains to look at: gains=dict(kp=, ki=, kd=, filter_s=)")
        odd = [k for k in gains if k not in ("kp", "ki", "kd", "filter_s")]
        if odd:
            raise ToolProblem(f"gains has no '{odd[0]}'. It takes kp, ki, kd, filter_s")
        g = {k: float(v) for k, v in gains.items()}
        tf = g.get("filter_s", 0.0)
        if g.get("kd") and not tf:
            tf = 0.1 * abs(g["kd"] / g["kp"]) if g.get("kp") else 1e-3
        law = _Law("PID", g.get("kp", 0.0), g.get("ki", 0.0), g.get("kd", 0.0), tf, Ts=Ts)
        if not (law.kp or law.ki or law.kd):
            raise ToolProblem("all gains are zero")
        kind = "PID"
    else:
        if crossover_hz is not None and bandwidth_hz is not None:
            raise ToolProblem("give crossover_hz or bandwidth_hz, one of them")
        pm = float(phase_margin_deg)
        runs = bool(len(p_open)) and abs(p_open).min() < 1e-6 * max(abs(p_open).max(), 1.0)
        flip = -1.0 if num is not None and num[-1] * den[np.nonzero(den)[0][-1]] < 0 and not (p_open.real > 0).any() else 1.0    # a plant that goes down when u goes up takes gains with a minus sign

        def make(w0):
            law = _tune(kind, complex(loop.plant(np.array([w0]))[0]) * flip, w0, pm, Ts, runs)
            law.kp, law.ki, law.kd = law.kp * flip, law.ki * flip, law.kd * flip
            return law
        if crossover_hz is not None or bandwidth_hz is not None:
            f = float(crossover_hz if crossover_hz is not None else bandwidth_hz)
            if f <= 0:
                raise ToolProblem(f"the crossover has to be above zero, got {f} Hz")
            if 2 * math.pi * f > (0.6 * top if Ts else math.inf):
                raise ToolProblem(f"{f:g} Hz is too fast for a controller that runs {sample_hz:g} times a second: stay under a tenth of that if you can")
            wc = 2 * math.pi * f
        if bandwidth_hz is not None:
            from scipy.optimize import brentq

            def miss(lw):
                b = _bandwidth(loop, make(math.exp(lw)), None, 0.0, False, math.exp(lw), top)
                return math.log(b / (2 * math.pi * f)) if b else -5.0
            lo, hi = math.log(wc / 5), math.log(wc * 1.2)
            grid, vals, why = np.linspace(lo, hi, 9), [], None
            for x in grid:
                try:
                    vals.append(miss(x))
                except ToolProblem as e:
                    vals.append(None); why = e
            pair = next(((i, i + 1) for i in range(8) if vals[i] is not None and vals[i + 1] is not None and vals[i] * vals[i + 1] <= 0), None)
            if pair is None:
                got = [v for v in vals if v is not None]
                raise ToolProblem(f"no {kind} gives a bandwidth of {f:g} Hz with {pm:.0f} degrees. " + (str(why) if why else f"The ones with this margin reach from {f * math.exp(min(got)):.3g} to {f * math.exp(max(got)):.3g} Hz"))
            wc = math.exp(brentq(miss, grid[pair[0]], grid[pair[1]], xtol=1e-4))
        if wc is None:
            law = _fastest(make, loop, p_open, kind, pm, top)
        else:
            law = make(wc)

    # ---------------------------------------------------- how the loop looks in frequency
    fast = max([abs(p) for p in p_open if abs(p) > 0] + [wc or 0, 1 / delay if delay else 0, law.wp or 0 if law else 0] + ([abs(x) for x in np.linalg.eigvals(loop.A - loop.B @ K[None, :loop.n])] if K is not None else []))
    slow = min([abs(p) for p in p_open if abs(p) > 1e-9 * max(fast, 1)] + [wc or fast or 1.0] + ([abs(law.ki / law.kp)] if law and law.ki and law.kp else []))
    w = _grid(slow, fast, wc, top)

    def open_loop(w):
        if K is None:
            return loop.plant(w) * law.back(w)
        X = loop.states(w)[:, :, 0]
        L = X @ K[:loop.n]
        if integral:
            s = 1j * w if not Ts else (np.exp(1j * w * Ts) - 1) / Ts
            L = L - K[loop.n] / s * loop.plant(w)
        return L
    L = open_loop(w)
    for _ in range(2):                                   # widen until the crossover lies inside
        if np.abs(L[0]) < 1 and np.abs(L).max() > 1 and not Ts:
            break
        if np.abs(L[-1]) > 1 and w[-1] < 0.99 * top:
            w = np.unique(np.r_[w, np.geomspace(w[-1], min(w[-1] * 1e3, top), 300)]); L = open_loop(w)
        else:
            break
    g = _margins(L, w)
    wc_real = g["wc"]
    bw = _bandwidth(loop, law, K, kr, integral, wc_real or fast, top)

    # ---------------------------------------------------- the closed loop in time
    h = Ts or min(x for x in (0.03 / (wc_real or fast), 0.15 / fast if fast else math.inf, law.tf / 2 if law and law.kd else math.inf) if x > 0)
    if not Ts and delay > h / 2:
        h = delay / min(max(math.ceil(delay / h), 1), 30)
    if delay / h > 500:
        raise ToolProblem(f"the delay is {delay / h:.0f} samples long: sample more slowly, or is delay_s in seconds?")
    closed = _Closed(loop, law, K, integral, kr, h)
    rate = closed.poles()
    stable = bool(rate.real.max() < -1e-9 * max(abs(rate).max(), 1e-12)) if len(rate) else True
    near = rate[(rate.real < 0) & (np.abs(rate) < 200 * (wc_real or fast))]
    base = 1 / (wc_real or fast)
    if seconds is not None:
        half = float(seconds) / (2 if disturbance else 1)
        if half <= 0:
            raise ToolProblem("seconds has to be above zero")
    else:
        half = min(max(6 / abs(near.real).min() if len(near) else 0, 8 * base, 10 * delay), 150 * base + 20 * delay) if stable else 20 * base + 5 * delay
    n_half = max(int(round(half / h)), 4)
    N = n_half * (2 if disturbance else 1)
    if N > 200_000:
        raise ToolProblem(f"{half:.3g} s are {n_half} steps of {h:.3g} s, too many to simulate: give a shorter seconds=" + (" or a lower sample_hz" if Ts else ""))
    Z, U, full = closed.run(float(target), float(disturbance), n_half if disturbance else N + 1, N, limit)
    tt, yy, uu = closed.output(Z, U, float(disturbance), n_half if disturbance else N + 1, 2 * POINTS)
    s = dict(t=tt, y=yy, u=uu, full=full * h)
    T = N * h
    k_d = int(np.searchsorted(tt, (n_half - 1e-6) * h)) if disturbance else len(tt)
    nums = _step_numbers(s["t"][:k_d], s["y"][:k_d], float(target), closed.rest(float(target), limit) if stable else None)
    no_target = K is not None and not kr and not integral
    out = dict(stable=stable, gains=law.gains() if law else dict(K=K[:loop.n].tolist(), **({"ki": float(K[loop.n])} if integral else {"kr": kr})), phase_margin_deg=g["pm"], gain_margin=10 ** (g["up"] / 20) if g["up"] is not None else None,
               delay_margin_s=g["dm"] if stable else 0.0, crossover_hz=wc_real / 2 / math.pi if wc_real else None, bandwidth_hz=bw / 2 / math.pi if bw and stable else None, ms=g["ms"],
               overshoot_pct=nums["overshoot_pct"], rise_s=nums["rise_s"], settle_s=nums["settle_s"], end_error=float(target) - nums["end"] if nums["end"] is not None and not no_target else None,
               peak_u=float(np.nanmax(np.abs(s["u"][:max(k_d, 1)]))), at_limit_s=s["full"])
    if g["down"] is not None:
        out["lowest_gain"] = 10 ** (g["down"] / 20)      # below this share of the gain the loop is unstable as well
    if disturbance:
        y1, before = s["y"][k_d:], s["y"][k_d - 1]
        dev = y1 - before
        if np.isfinite(dev).all():
            k = int(np.abs(dev).argmax())
            off = np.nonzero(np.abs(dev - dev[-1]) > 0.1 * abs(dev[k]))[0]
            out.update(dip=float(dev[k]), dip_end=float(dev[-1]), recover_s=float(tt[k_d + off[-1]] - tt[k_d]) if len(off) else 0.0)
        else:
            out.update(dip=None, dip_end=None, recover_s=None)
    out["poles"] = [[float(x.real), float(x.imag)] for x in rate[:12]]
    keep = np.unique(np.linspace(0, len(s["t"]) - 1, POINTS + 1).round().astype(int))
    pick = np.unique(np.linspace(0, len(w) - 1, 160).round().astype(int))
    tidy = lambda a: [None if not math.isfinite(x) else float(f"{x:.6g}") for x in a]
    out.update(t=tidy(s["t"][keep]), y=tidy(s["y"][keep]), u=tidy(s["u"][keep]), f_hz=tidy(w[pick] / 2 / math.pi), loop_db=tidy(20 * np.log10(np.maximum(np.abs(L[pick]), 1e-30))), loop_deg=tidy(np.degrees(_unwrap_from(L))[pick]))
    files = {}
    if Ts:
        out["discrete"] = _numbers(law, K, integral, kr, Ts, loop.n)
        (work / "controller.c").write_text(_c_code(law, K, integral, kr, Ts, limit, loop.n))
        files["controller"] = work / "controller.c"
    if seen:
        kt = np.unique(np.linspace(0, len(seen["t"]) - 1, 200).round().astype(int))
        out["model"] = {k: v for k, v in seen.items() if k not in ("t", "y", "y_model")} | dict(num=[float(x) for x in seen["num"]], den=[float(x) for x in seen["den"]], t=tidy(seen["t"][kt]), y=tidy(seen["y"][kt]), y_model=tidy(seen["y_model"][kt]))
        if seen["fit_pct"] < 85:
            warn.append(f"the fitted model explains only {seen['fit_pct']:.0f} % of the recorded step: the plant is not first or second order, the record is noisy, or it ends too early")
    if not stable:
        warn.append("the closed loop is unstable")
    else:
        if g["pm"] is not None and g["pm"] < 30:
            warn.append(f"the phase margin is only {g['pm']:.0f} degrees: small changes make it ring")
        if g["up"] is not None and g["up"] < 6:
            warn.append(f"the gain margin is only {10 ** (g['up'] / 20):.2f}: a plant with a little more gain is unstable")
        want = closed.rest(float(target), None)
        if limit and want is not None and closed.rest(float(target), limit) is None and abs(want - float(s["y"][max(k_d - 1, 0)])) > 0.02 * abs(float(target)):
            warn.append(f"the target needs more than the actuator can give: y ends at {float(s['y'][max(k_d - 1, 0)]):.4g} and not at {want:.4g}")
        elif s["full"] > 0.02 * T and limit:
            warn.append(f"the actuator is at its limit for {s['full']:.3g} s, so this step is slower than the linear numbers say")
        if nums["settle_s"] is None and nums["end"] is not None and not no_target:
            warn.append("it has not settled when the simulation ends: give a longer seconds=")
        if Ts and wc_real and 2 * math.pi / Ts < 15 * wc_real:
            warn.append(f"{sample_hz:g} samples a second are few for a crossover at {wc_real / 2 / math.pi:.3g} Hz: 20 to 40 times as many is usual")
    out = {k: float(v) if isinstance(v, np.floating) else v for k, v in out.items()}
    return dict(**out, files=files, warnings=warn)


def _unwrap_from(L):
    """The phase over frequency as people draw it: starting between -270 and 90 degrees."""
    ph = np.unwrap(np.angle(L))
    return ph - 2 * math.pi * math.ceil((ph[0] - math.pi / 2 - 1e-6) / 2 / math.pi)


def _grid(slow, fast, wc, top) -> np.ndarray:
    fast = fast or wc or 1.0
    hi = min(100 * max(fast, wc or 0), top)
    return np.unique(np.r_[np.geomspace(min(slow, fast) / 30, hi, 700), np.geomspace(max((wc or fast) / 5, slow / 30), min((wc or fast) * 5, top), 500) if (wc or fast) / 5 < top else []])


def _bandwidth(loop, law, K, kr, integral, wc, top):
    """Where the closed loop from target to y first falls 3 dB under its value at rest."""
    w = np.r_[wc / 1e4, np.geomspace(wc / 100, min(wc * 60, top), 420)]
    P = loop.plant(w)
    if law is not None:
        H = P * law.ahead(w) / (1 + P * law.back(w))
    else:
        X = loop.states(w)[:, :, 0] @ K[:loop.n]
        s = 1j * w if not loop.Ts else (np.exp(1j * w * loop.Ts) - 1) / loop.Ts
        H = -K[loop.n] / s * P / (1 + X - K[loop.n] / s * P) if integral else kr * P / (1 + X)
    db = 20 * np.log10(np.maximum(np.abs(H), 1e-300))
    x = next((x for x, _, up in _cross(np.log(w), db - db[0], -10 * math.log10(2)) if not up), None)
    return math.exp(x) if x is not None else None


def _fastest(make, loop, p_open, kind, pm, top) -> _Law:
    """The best loop that has the phase margin asked for, a gain margin of 2, a sensitivity peak under 2.2 and is stable: with an integral the one with the strongest integral, which gets rid of a disturbance soonest; otherwise the fastest."""
    fast = max([abs(p) for p in p_open] + [1e-9])
    ends = [x for x in (1 / loop.delay if loop.delay else None, top / 3 if loop.Ts else None) if x]
    hi = min(min(ends) * 3 if ends else 100 * fast, 0.6 * top)
    lo = min(fast, hi) / 1e4
    w = np.geomspace(lo / 10, min(hi * 30, top), 700)
    P, why, found = loop.plant(w), None, []
    coarse = np.geomspace(hi, lo, 36)
    todo = list(coarse)
    while todo or len(coarse):
        if not todo:                                     # once more, finer, around the best so far
            if not found:
                break
            best = max(found, key=lambda f: f[0])[1]
            todo, coarse = list(np.geomspace(min(best * 1.35, hi), best / 1.35, 12)), ()
        w0 = todo.pop(0)
        try:
            law = make(w0)
        except ToolProblem as e:
            why = e
            continue
        g = _margins(P * law.back(w), w)
        if g["pm"] is None or g["pm"] < pm - 2 or (g["up"] is not None and g["up"] < 6.0) or g["ms"] > 2.2:
            continue
        found.append((abs(law.ki) if law.ki else w0, w0, law))
        if len(coarse) and (not law.ki or w0 < 0.1 * max(found, key=lambda f: f[0])[1]):
            todo = []                                    # slower ones are only worse
    for _, w0, law in sorted(found, key=lambda f: -f[0])[:20]:
        h = loop.Ts or min(0.03 / w0, 0.15 / fast, law.tf / 2 if law.kd else math.inf)
        if loop.delay > h / 2 and not loop.Ts:
            h = loop.delay / min(max(math.ceil(loop.delay / h), 1), 16)
        if _Closed(loop, law, None, False, 0.0, h).poles().real.max() < 0:
            if w0 == hi and not ends:
                raise ToolProblem("nothing in this plant sets a limit to the speed: give crossover_hz or bandwidth_hz, or its delay_s, or sample_hz")
            return law
    raise ToolProblem(f"no {kind} keeps {pm:.0f} degrees and a gain margin of 2 with this plant" + (f". At the slowest crossover: {why}" if why else ""))


def _numbers(law, K, integral, kr, Ts, n) -> dict:
    if law is None:
        return dict(sample_s=Ts, K=K[:n].tolist(), **({"ki_ts": float(K[n] * Ts)} if integral else {"kr": kr}))
    a = _recipe(law)
    if a["b"] is not None:
        return dict(sample_s=Ts, b0=a["b"][0], b1=a["b"][1], a1=a["a"])
    return dict(sample_s=Ts, kp=a["kp"], ki_half=a["ki"], kd=a["kd"], d_pole=a["pole"])


def _c_code(law, K, integral, kr, Ts, limit, n) -> str:
    f = lambda x: f"{x:.9g}" + ("" if any(c in f"{x:.9g}" for c in ".e") else ".0") + "f"
    lo, hi = limit if limit else (-3.4e38, 3.4e38)
    head = f"/* Written by KnuckleSandwich. Call it every {Ts * 1000:.6g} ms ({1 / Ts:.6g} Hz). Set the static values to 0 when the loop is switched on. */\n"
    clip = f"    float out = want < {f(lo)} ? {f(lo)} : want > {f(hi)} ? {f(hi)} : want;\n" if limit else "    float out = want;\n"
    if law is None:
        fb = " - ".join(f"{f(k)} * x[{i}]" for i, k in enumerate(K[:n]))
        if integral:
            return head + f"float control_step(float target, float y, const float x[{n}]) {{\n    static float sum;\n    float want = -{fb} - {f(K[n])} * sum;\n{clip}    if (out == want) sum += (target - y) * {f(Ts)};   /* waits at the limit */\n    return out;\n}}\n"
        return head + f"float control_step(float target, const float x[{n}]) {{\n    float want = {f(kr)} * target - {fb};\n{clip}    return out;\n}}\n"
    a = _recipe(law)
    if a["b"] is not None:
        return head + f"float control_step(float target, float y) {{\n    static float s;\n    float e = target - y, want = {f(a['b'][0])} * e + s;\n{clip}    s = {f(a['b'][1])} * e - {f(a['a'])} * out;\n    return out;\n}}\n"
    return head + (f"float control_step(float target, float y) {{\n    static float sum, slope;\n    static int running;\n    float e = target - y;\n    if (!running) {{ slope = {f(a['kd'])} * y; running = 1; }}      /* no kick when it starts */\n"
                   f"    float want = {f(a['kp'] + a['ki'])} * e + sum + slope - {f(a['kd'])} * y;\n{clip}    slope = {f(a['pole'])} * slope + {f(a['kd'] * (1 - a['pole']))} * y;   /* the derivative of the measurement, smoothed */\n"
                   f"    if ((want - out) * e <= 0) sum += {f(2 * a['ki'])} * e;         /* the integral waits at the limit */\n    return out;\n}}\n")


def cases(call) -> list[Case]:
    # the loop every textbook solves: wn² / (s (s + 2 z wn)) with a gain of 1
    wn, z = 10.0, 0.4
    r = call(dict(num=[wn ** 2], den=[1, 2 * z * wn, 0]), "none", gains=dict(kp=1))
    a = math.sqrt(math.sqrt(1 + 4 * z ** 4) - 2 * z * z)
    out = [Case("Second order, damping 0.4: overshoot", r["overshoot_pct"], 100 * math.exp(-math.pi * z / math.sqrt(1 - z * z)), 0.01, "exp(-pi z / sqrt(1 - z²))", "%"),
           Case("the same: phase margin", r["phase_margin_deg"], math.degrees(math.atan2(2 * z, a)), 0.005, "atan(2 z / sqrt(sqrt(1 + 4 z⁴) - 2 z²))", "deg"),
           Case("the same: crossover", r["crossover_hz"], wn * a / 2 / math.pi, 0.005, "wn sqrt(sqrt(1 + 4 z⁴) - 2 z²)", "Hz"),
           Case("the same: bandwidth", r["bandwidth_hz"], wn * math.sqrt(1 - 2 * z * z + math.sqrt(2 - 4 * z * z + 4 * z ** 4)) / 2 / math.pi, 0.005, "wn sqrt(1 - 2 z² + sqrt(2 - 4 z² + 4 z⁴))", "Hz")]
    # an integrator behind a delay
    k, d = 2.0, 0.2
    r = call(dict(num=[1], den=[1, 0], delay_s=d), "none", gains=dict(kp=k))
    out += [Case("Integrator with 0.2 s delay: gain margin", r["gain_margin"], math.pi / 2 / k / d, 0.005, "pi / (2 K L)", ""), Case("the same: phase margin", r["phase_margin_deg"], 90 - math.degrees(k * d), 0.005, "90 - K L", "deg")]
    # a PI by hand: first order, crossover at 5 rad/s, 60 degrees
    K, tau, w, pm = 2.0, 0.5, 5.0, 60.0
    r = call(dict(dc_gain=K, time_constants=[tau]), "PI", crossover_hz=w / 2 / math.pi, phase_margin_deg=pm)
    th = math.radians(pm - 180) + math.atan(w * tau)
    M = math.sqrt(1 + (w * tau) ** 2) / K
    out += [Case("PI for a first-order plant: kp", r["gains"]["kp"], M * math.cos(th), 0.002, "|C| cos(phase needed)", ""), Case("the same: ki", r["gains"]["ki"], -M * math.sin(th) * w, 0.002, "-w |C| sin(phase needed)", "1/s")]
    # sampled control of a first-order plant
    Ts = 0.1
    r = call(dict(dc_gain=1, time_constants=[1]), "none", gains=dict(kp=2), sample_hz=1 / Ts)
    e = math.exp(-Ts)
    out.append(Case("First-order plant sampled ten times a time constant: gain margin", r["gain_margin"], (1 + e) / (1 - e) / 2, 0.005, "the pole e - K (1 - e) reaches -1", ""))
    # LQR of a double integrator
    r = call(dict(A=[[0, 1], [0, 0]], B=[0, 1], C=[1, 0]), "LQR", q=[1, 0], r=1)
    out.append(Case("LQR of a double integrator, q = (1, 0), r = 1: speed gain", r["gains"]["K"][1], math.sqrt(2), 0.001, "K = (1, sqrt 2), Astrom and Murray, Feedback Systems", ""))
    # a recorded step
    t = np.linspace(0, 4, 161)
    y = 20 + 3 * 1.7 * (1 - np.exp(-np.maximum(t - 0.3, 0) / 0.6))
    r = call(dict(t=t.tolist(), y=y.tolist(), u=3), "PI", crossover_hz=0.2)
    out += [Case("Recorded step of a first-order plant with a delay: gain", r["model"]["gain"], 1.7, 0.01, "the numbers the record was made with", ""), Case("the same: delay", r["model"]["delay_s"], 0.3, 0.01, "the numbers the record was made with", "s")]
    return out


TOOL = Tool(id="control", title="Tuning and checking a control loop", field="control", call=control, engine="python-control + numpy", licence="BSD-3-Clause", url="https://github.com/python-control/python-control",
            version=lambda: package_version("control"), install="uv add control", fast=True, cases=cases,
            example='''r = d.tools.control(dict(dc_gain=1.8, time_constants=[90, 6], delay_s=2), "PI", phase_margin_deg=60, sample_hz=2, limit=(0, 60), target=40, disturbance=-5)
d.check("heater.margin", "Phase margin of the heater loop", r.phase_margin_deg, at_least=45, unit="deg", how="python-control, with the delay and the sampling", domain="control")
d.chart("heater", "Warming up", r.t, {"above room": r.y}, "time", "s", "temperature", "°C")''',
            limits="Linear plants with one input and one output; the actuator's limit is the only thing in the simulation that is not linear. No friction, play, noise or rounding of the sensor. LQR takes every state as known: an estimator costs margin.")
