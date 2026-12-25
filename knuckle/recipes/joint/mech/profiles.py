"""Conjugate tooth profiles, numpy only. Everything here is in the TRANSVERSE plane, because that is the plane the printer draws.

Module, pressure angle and clearance are transverse values: a 72 tooth, module 1.0 ring has a 72 mm pitch circle whatever the helix.
`clearance` is the offset of every flank along its own normal, on both gears of a mesh (0.05 mm per flank by default).
"""
from __future__ import annotations
import math
import numpy as np


def inv(a):
    return np.tan(a) - a


def rot(p, a):
    c, s = math.cos(a), math.sin(a)
    return np.asarray(p) @ np.array([[c, s], [-s, c]])


def gear_tooth(z, m, pa_deg, clearance=0.0, add=1.0, ded=1.25, fillet=0.25, space=False, n=12):
    """One tooth (centred on +x) as a list of (kind, points) from its start to the start of the next tooth, counter-clockwise.

    space=True returns the tooth SPACE of a ring gear as an external shape (the cutter): add/ded are the ring's own.
    """
    pa = math.radians(pa_deg)
    r = z * m / 2; rb = r * math.cos(pa)
    if space:
        rt, rr, grow = r + ded * m, r - add * m, +1
    else:
        rt, rr, grow = r + add * m, r - ded * m, -1
    half = math.pi / (2 * z) + grow * clearance / rb + inv(pa)       # half angle at the base circle; an involute offset is a rotation by c/rb
    ang = lambda q: half - inv(np.arccos(np.clip(rb / q, -1, 1)))
    pitch = 2 * math.pi / z
    P = lambda q, a: np.c_[q * np.cos(a), q * np.sin(a)]
    if space:                                                        # ring: sharp at its tooth tip, rounded at its root
        f = min(fillet, 0.45 * rt * float(ang(rt)))
        rs = np.linspace(max(rb, rr), rt - f, n)
        a = ang(rs)
        ac = a[-1] - math.asin(f / (rt - f))                         # fillet between flank (nearly radial) and root circle
        t = np.linspace(0, 1, 5)
        c = np.array([(rt - f) * math.cos(ac), (rt - f) * math.sin(ac)])
        a0, a1 = a[-1] + math.pi / 2, ac
        fil = c + f * np.c_[np.cos(a0 + (a1 - a0) * t), np.sin(a0 + (a1 - a0) * t)]
        up = P(rs, -a); dn = P(rs, a)[::-1]
        mir = fil * [1, -1]
        up[-1], dn[0] = mir[0], fil[0]
        tip = P(np.full(3, rt), np.linspace(-ac, ac, 3))
        tip[0], tip[-1] = mir[-1], fil[-1]
        root = P(np.full(3, rr), np.linspace(a[0], pitch - a[0], 3))
        seg = [("spline", up), ("spline", mir), ("arc", tip), ("spline", fil[::-1]), ("spline", dn)]
        if rb > rr + 1e-9:
            seg = [("line", np.r_[P(np.array([rr]), np.array([-a[0]])), up[:1]])] + seg + [("line", np.r_[dn[-1:], P(np.array([rr]), np.array([a[0]]))])]
        return seg + [("arc", root)], dict(r=r, rb=rb, rt=rt, rr=rr, pitch=pitch)
    s0 = float(ang(max(rb, rr)))                                      # external gear: radial line below the base circle, then a root fillet
    f = min(fillet, 0.42 * rr * (pitch - 2 * s0))
    rf = math.sqrt((rr + f) ** 2 - f * f)
    start = max(rb, rf)
    rs = np.linspace(start, rt, n); a = ang(rs); a0 = float(a[0])
    ac = a0 + math.asin(f / (rr + f))
    c = np.array([(rr + f) * math.cos(ac), (rr + f) * math.sin(ac)])
    b0, b1 = a0 - math.pi / 2, ac - math.pi
    t = np.linspace(0, 1, 5)
    fil = c + f * np.c_[np.cos(b0 + (b1 - b0) * t), np.sin(b0 + (b1 - b0) * t)]
    nxt = rot(fil * [1, -1], pitch)[::-1]
    up = P(rs, -a); dn = P(rs, a)[::-1]
    root = P(np.full(3, rr), np.linspace(ac, pitch - ac, 3)); root[0], root[-1] = fil[-1], nxt[0]
    tip = P(np.full(3, rt), np.linspace(-a[-1], a[-1], 3))
    seg = [("spline", up), ("arc", tip), ("spline", dn)]
    end = P(np.array([rf]), np.array([a0]))
    if start - rf > 1e-6:
        seg += [("line", np.r_[dn[-1:], end])]
    fil[0] = seg[-1][1][-1]
    seg += [("spline", fil), ("arc", root)]
    first = rot(up[:1], pitch)
    nxt_end = rot(end * [1, -1], pitch)
    if start - rf > 1e-6:
        nxt[-1] = nxt_end[0]; seg += [("spline", nxt), ("line", np.r_[nxt_end, first])]
    else:
        nxt[-1] = first[0]; seg += [("spline", nxt)]
    return seg, dict(r=r, rb=rb, rt=rt, rr=rr, pitch=pitch)


def polygon(seg, z, info, arc_n=6):
    """Closed polygon of the full gear from one tooth (dense enough for micrometre checks)."""
    pts = []
    for kind, p in seg:
        if kind == "arc":
            q = np.hypot(*p[0]); a0, a1 = np.arctan2(p[0][1], p[0][0]), np.arctan2(p[-1][1], p[-1][0])
            if a1 < a0: a1 += 2 * math.pi
            t = np.linspace(a0, a1, arc_n); p = np.c_[q * np.cos(t), q * np.sin(t)]
        pts.append(p[:-1])
    one = np.vstack(pts)
    return np.vstack([rot(one, k * info["pitch"]) for k in range(z)])


def twist_rad(z, m, helix_deg, length):
    return math.tan(math.radians(helix_deg)) * length / (z * m / 2)


def cycloid_disc(R, Rr, E, N, clearance=0.0, n=2000):
    """Disc outline (N ring lobes, N-1 disc lobes); a valley sits on +x. The ring lobe radius is grown by the clearance."""
    t = np.linspace(0, 2 * math.pi, n, endpoint=False)
    psi = np.arctan2(np.sin((1 - N) * t), R / (E * N) - np.cos((1 - N) * t))
    q = Rr + clearance
    x = R * np.cos(t) - q * np.cos(t + psi) - E * np.cos(N * t)
    y = -R * np.sin(t) + q * np.sin(t + psi) + E * np.sin(N * t)
    return np.c_[x, y][::-1]


def cycloid_min_convex_radius(R, E, N):
    """Smallest radius of curvature of the pitch epitrochoid on its convex side: the ring lobe must be smaller, or the disc undercuts."""
    t = np.linspace(0, 2 * math.pi / (N - 1), 4001)
    dx = -R * np.sin(t) + E * N * np.sin(N * t); dy = R * np.cos(t) - E * N * np.cos(N * t)
    ddx = -R * np.cos(t) + E * N * N * np.cos(N * t); ddy = -R * np.sin(t) + E * N * N * np.sin(N * t)
    k = (dx * ddy - dy * ddx) / (dx * dx + dy * dy) ** 1.5
    return float(1 / k.max()) if k.max() > 0 else float("inf")
