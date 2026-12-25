"""Numeric checks on the finished meshes. Nothing here trusts the CAD model's intentions: it measures the exported geometry.

A "scene" is a list of items {id, folder, T (4x4), role, index, pressed, builder}. Poses follow the same kinematics the viewer uses.
"""
from __future__ import annotations
import math
import numpy as np
import manifold3d as m3
from . import build as B, profiles as P

EPS = 0.02                                                          # mm3; tessellation noise of touching faces stays far below this


def manifold(v, f):
    return m3.Manifold(m3.Mesh64(vert_properties=np.ascontiguousarray(v), tri_verts=np.ascontiguousarray(f).astype(np.uint64)))


_cache = {}


def solid(folder):
    """The part as one manifold (its coloured pieces are separate bodies that touch at most)."""
    if folder not in _cache:
        ms = [manifold(v, f) for v, f in B.load_mesh(folder)]
        bad = [str(m.status()) for m in ms if m.status() != m3.Error.NoError or m.is_empty()]
        if bad:
            raise RuntimeError(f"mesh of {folder} is not watertight: {bad}")
        _cache[folder] = ms[0] if len(ms) == 1 else m3.Manifold.batch_boolean(ms, m3.OpType.Add)
    return _cache[folder]


def rz(a, x=0.0, y=0.0, z=0.0):
    c, s = math.cos(a), math.sin(a)
    m = np.eye(4); m[:2, :2] = [[c, -s], [s, c]]; m[:3, 3] = x, y, z
    return m


def kin(g):
    """Everything needed to move the parts. qm = motor angle (rad)."""
    k = dict(kind=g["kind"], ratio=g["ratio"], sign=g["sign"], ax=g["ax"], e_ratio=g["e_ratio"])
    if g["kind"] == "planetary":
        k.update(C=g["C"], n=g["n"], planet_abs=(1 - g["zr"] / g["zp"]) / g["ratio"])
    else:
        k.update(E=g["E"], disc_phase=[0.0, math.pi])
    return k


def motion(k, role, index, qm):
    """4x4 that takes a part from its rest pose to its pose at motor angle qm."""
    qo = k["sign"] * qm / k["ratio"]
    if role == "motor":
        return rz(qm)
    if role == "output":
        return rz(qo)
    if role == "planet":
        f = 2 * math.pi * index / k["n"]; c = np.array([k["C"] * math.cos(f), k["C"] * math.sin(f)])
        q = rz(qo)[:2, :2] @ c
        return rz(0, *q) @ rz(k["planet_abs"] * qm) @ rz(0, *(-c))
    if role == "disc":
        p = k["disc_phase"][index]; c0 = k["E"] * np.array([math.cos(p), math.sin(p)]); c1 = k["E"] * np.array([math.cos(p + qm), math.sin(p + qm)])
        return rz(0, *c1) @ rz(qo) @ rz(0, *(-c0))
    if role == "encoder_gear":
        return rz(0, k["ax"]) @ rz(-k["e_ratio"] * qo) @ rz(0, -k["ax"])
    return np.eye(4)


def placed(it, k, qm, extra=None):
    M = motion(k, it["role"], it["index"], qm) @ np.array(it["T"])
    if extra is not None:
        M = extra @ M
    return solid(it["folder"]).transform(M[:3])


def bbox(m):
    b = m.bounding_box(); return np.array(b[:3]), np.array(b[3:])


def hits(A, Bs, allowed):
    """Overlap volumes between two lists of (item, manifold, bbox); allowed(a, b) marks modelled press fits."""
    out = []
    for a, ma, (la, ha) in A:
        for b, mb, (lb, hb) in Bs:
            if a is b or (la > hb - 1e-4).any() or (lb > ha - 1e-4).any():
                continue
            v = (ma ^ mb).volume()
            if v > 1e-6:
                out.append((a["id"], b["id"], float(v), bool(allowed(a, b))))
    return out


def allowed_pair(a, b):
    return b["builder"] in a["pressed"] or a["builder"] in b["pressed"]


def group_key(it):
    return (it["role"], it["index"] if it["role"] in ("planet", "disc") else 0)


def task_static(items):
    """Pairs that never move against each other: one pose is enough."""
    k = dict(kind="", ratio=1, sign=1, ax=0, e_ratio=1, C=0, n=1, planet_abs=0, E=0, disc_phase=[0, 0])
    gr = {}
    for it in items:
        m = placed(it, k, 0.0); gr.setdefault(group_key(it), []).append((it, m, bbox(m)))
    out = []
    for L in gr.values():
        for i in range(len(L)):
            out += hits([L[i]], L[i + 1:], allowed_pair)
    return out


def task_pose(items, k, qm):
    """Pairs from different moving groups at one motor angle."""
    gr = {}
    for it in items:
        m = placed(it, k, qm); gr.setdefault(group_key(it), []).append((it, m, bbox(m)))
    K = list(gr); out = []
    for i in range(len(K)):
        for j in range(i + 1, len(K)):
            out += hits(gr[K[i]], gr[K[j]], lambda a, b: False)
    return out


def task_gap(items, k, pairs, qms):
    """Smallest 3D distance between named pairs over several poses."""
    by = {it["id"]: it for it in items}; out = {}
    for name, a, b in pairs:
        out[name] = min(float(placed(by[a], k, q).min_gap(placed(by[b], k, q), 6.0 if "planet-planet" in name else 1.0)) for q in qms)
    return out


# ---------------------------------------------------------------- can it be put together?
def task_insert(items, k, name, moving, against, path, qm=0.0):
    """Slide `moving` along `path` [(dz, turn about z, dx, dy)] past `against`; returns the worst overlap."""
    by = {it["id"]: it for it in items}
    Ag = [(by[b], (m := placed(by[b], k, qm)), bbox(m)) for b in against if b in by]
    worst = (0.0, "", "", 0.0)
    for dz, a, dx, dy in path:
        X = rz(0, dx, dy, dz) @ rz(a)
        Mv = [(by[b], (m := placed(by[b], k, qm, X)), bbox(m)) for b in moving if b in by]
        for x, y, v, ok in hits(Mv, Ag, allowed_pair):
            if not ok and v > worst[0]:
                worst = (v, x, y, dz)
    return name, worst


def task_access(items, k, name, qm, keys, against):
    """A straight hex key (cylinder) from every screw head outwards. keys: [(x, y, z head face, direction +1/-1, key radius, length)]."""
    by = {it["id"]: it for it in items}
    Ag = [(by[b], (m := placed(by[b], k, qm)), bbox(m)) for b in against if b in by]
    worst = (0.0, "")
    for x, y, z, d, r, L in keys:
        c = m3.Manifold.cylinder(L, r, r, 24).translate([x, y, z if d > 0 else z - L])
        lo, hi = bbox(c)
        for it, m, (la, ha) in Ag:
            if (la > hi).any() or (lo > ha).any():
                continue
            v = float((c ^ m).volume())
            if v > worst[0]:
                worst = (v, it["id"])
    return name, worst


def task_plug(items, k, name, x, y, z, a, against, y_table=None):
    """Push a USB-C plug along direction a (rad) onto a socket whose mouth is at (x, y, z): 6.65 mm of metal, then a 11 x 6.5 mm grip and room for the cable to bend.
    y_table: height of the table top under the cradle."""
    by = {it["id"]: it for it in items}
    c, s = math.cos(a), math.sin(a)
    M = np.array([[c, -s, 0, x], [s, c, 0, y], [0, 0, 1, z]])
    box = lambda x0, x1, w, h: m3.Manifold.cube([x1 - x0, w, h]).translate([x0, -w / 2, -h / 2])
    plug = (box(0.05, 6.7, 8.3, 2.5) + box(6.65, 45, 11.0, 6.5)).transform(M)
    hit = {b: float((plug ^ placed(by[b], k, 0.0)).volume()) for b in against if b in by}
    if y_table is not None:
        hit["table"] = float((plug ^ m3.Manifold.cube([600, 300, 600]).translate([-300, y_table - 300, -300])).volume())
    b = max(hit, key=hit.get) if hit else ""
    return name, (hit.get(b, 0.0), b if hit.get(b, 0) > 0 else "")


# ---------------------------------------------------------------- heat: which faces touch, which see the air
def task_heat(items, g):
    """Contact and air faces around the motor seat, measured on the finished shapes. mm2."""
    by = {it["id"]: it for it in items}; still = dict(kind="", ratio=1, sign=1, ax=0, e_ratio=1, C=0, n=1, planet_abs=0, E=0, disc_phase=[0, 0])
    P_ = lambda i: placed(by[i], still, 0.0)
    cs = lambda i, z: P_(i).slice(z)
    e = 0.02; seat, top = g["z_mount1"], g["z_mtop"]; out = dict(contacts=[], air_faces=[])

    def touch(a, za, b, zb, z, kind):
        A = float((cs(a, za) ^ cs(b, zb)).area()) if a in by and b in by else 0.0
        if A > 1:
            out["contacts"].append(dict(a=a, b=b, z_mm=z, area_mm2=round(A, 1), kind=kind))
        return A
    if "part:heat_ring" in by:
        ring = "part:heat_ring"
        a1 = touch("part:motor", seat + e, ring, seat - e, seat, "metal_paste"); a2 = touch("part:housing", seat + e, ring, seat - e, seat, "plastic"); a3 = touch(ring, top + e, "part:mount", top - e, top, "plastic")
        front, rear = float(cs(ring, seat - e).area()), float(cs(ring, top + e).area())
        s4 = float((cs("part:screws_motor", top - e) ^ cs(ring, top + e)).area()); gr = float((cs("part:wire_grommet", seat + e) ^ cs(ring, seat - e)).area())
        out["air_faces"] = [dict(part=ring, face="front, motor compartment", z_mm=seat, area_mm2=round(front - a1 - a2 - gr, 1)), dict(part=ring, face="rear, electronics bay", z_mm=top, area_mm2=round(rear - a3 - s4, 1)),
                            dict(part=ring, face="rim, outside air", z_mm=(seat + top) / 2, area_mm2=round(2 * math.pi * g["Ro"] * g["hr"], 1))]
        full = float((m3.CrossSection.circle(g["Ro"], 256) - cs(ring, (seat + top) / 2)).area())
        out["through_mm2"] = round(full - sum(float((cs(i, (seat + top) / 2) - cs(ring, (seat + top) / 2)).area()) for i in ("part:screws_motor", "part:screws_mount", "part:wire_grommet", "part:magnet_cup") if i in by))
    else:
        touch("part:motor", seat + e, "part:mount", seat - e, seat, "plastic"); touch("part:housing", seat + e, "part:mount", seat - e, seat, "plastic")
        ro = m3.CrossSection.circle(g["Ro"] - 1.2, 256); out["through_mm2"] = round(float((ro - cs("part:mount", seat - 0.6)).area()))
    cap = cs("part:rear_cap", 1.5); solid_ = m3.CrossSection([max(cap.to_polygons(), key=lambda q: abs(float(np.sum(q[:, 0] * np.roll(q[:, 1], -1) - np.roll(q[:, 0], -1) * q[:, 1]))))])
    out["grill_mm2"] = round(float(solid_.area()) - float(cap.area()) - sum(o["w"] * o["h"] for o in g["cap_openings"]) - len(g["a_post"]) * math.pi * g["r_cb"] ** 2)
    s = g["shape"]; r = [(0.0, 0.0), *s["bell"], (g["mech"]["od_mm"] / 2, s["bell_len"])]
    out["bell_mm2"] = round(sum(math.pi * (a[0] + b[0]) * math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(r, r[1:])))
    return out


# ---------------------------------------------------------------- walls
def task_wall(folder, skip=None, n=2600, seed=1):
    """Thinnest wall between two roughly parallel faces, by ray casting from the surface inwards. skip = (r0, r1, z0, z1, x, y): toothed zone left out."""
    rng = np.random.default_rng(seed); best = (1e9, None)
    for v, f in B.load_mesh(folder):
        m = manifold(v, f); a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
        nn = np.cross(b - a, c - a); A = np.linalg.norm(nn, axis=1); nn = nn / A[:, None]
        # half of the rays follow the area, half visit triangles evenly so that small features are not missed
        idx = np.r_[rng.choice(len(f), n // 2, p=A / A.sum()), rng.integers(0, len(f), n // 2)]
        u, w = rng.random((2, len(idx))); s = u + w > 1; u[s], w[s] = 1 - u[s], 1 - w[s]
        p = a[idx] + u[:, None] * (b - a)[idx] + w[:, None] * (c - a)[idx]
        for q, nrm in zip(p, nn[idx]):
            if skip is not None and any(z0 <= q[2] <= z1 and r0 <= math.hypot(q[0], q[1]) <= r1 for r0, r1, z0, z1 in skip):
                continue
            e = q - nrm * 8.0
            for h in m.ray_cast(tuple(q - nrm * 1e-4), tuple(e)):
                d = math.dist(h.position, q)
                if d < 2e-3:
                    continue
                if np.dot(h.normal, nrm) < -0.9 and d < best[0]:     # opposite, nearly parallel face: a wall, not a wedge
                    best = (d, [round(float(t), 2) for t in q])
                break
    return best


# ---------------------------------------------------------------- mesh quality in the plane, from the exact profiles
def _window(A, Bp, c, guess, span=0.05):
    """Free rotation window [lo, hi] (rad) of polygon Bp about its own centre c, next to fixed polygon A."""
    from shapely import affinity
    from shapely.prepared import prep
    pa = prep(A)
    free = lambda a: not pa.intersects(affinity.translate(affinity.rotate(Bp, a, origin=(0, 0), use_radians=True), *c))
    if not free(guess):
        return None
    out = []
    for s in (-1, 1):
        lo, hi = 0.0, span
        for _ in range(22):
            m = (lo + hi) / 2
            if free(guess + s * m): lo = m
            else: hi = m
        out.append(guess + s * lo)
    return out


def task_mesh_planetary(g, phases=16):
    """Backlash and transmission error of both meshes, from the same profiles the solids are made of."""
    from shapely.geometry import Polygon, box as sbox
    seg = lambda z, space=False: P.gear_tooth(z, g["m"], g["pa"], g["flank"], fillet=g["fillet"], space=space, n=60)
    pol = lambda z, space=False: Polygon(P.polygon(*(lambda s: (s[0], z, s[1]))(seg(z, space)), arc_n=9))
    sun, pl, cut = pol(g["zs"]), pol(g["zp"]), pol(g["zr"], True)
    C = g["C"]; rp = g["zp"] * g["m"] / 2
    near_s = sbox(C - rp - 2.5 * g["m"], -7 * g["m"], C - rp + 2.5 * g["m"], 7 * g["m"])
    near_r = sbox(C + rp - 3 * g["m"], -9 * g["m"], C + rp + 3 * g["m"], 9 * g["m"])
    from shapely import affinity
    R = lambda q, a: affinity.rotate(q, a, origin=(0, 0), use_radians=True)
    p0 = math.pi - math.pi / g["zp"]; rph = math.pi / g["zr"] if g["zp"] % 2 == 0 else 0.0
    ws, wr = [], []
    for i in range(phases):                                         # one tooth pitch, planet axis fixed
        t = 2 * math.pi / g["zs"] * i / phases; ap = p0 - t * g["zs"] / g["zp"]
        a = _window(R(sun, t).intersection(near_s), pl, (C, 0), ap); b = _window(near_r.difference(R(cut, rph + (ap - p0) * g["zp"] / g["zr"])), pl, (C, 0), ap)
        if a is None or b is None:
            return dict(error="the teeth overlap at phase %d" % i)
        ws.append([a[0] - ap, a[1] - ap]); wr.append([b[0] - ap, b[1] - ap])
    ws, wr = np.array(ws), np.array(wr)
    ts, tr = (ws[:, 1] - ws[:, 0]).mean(), (wr[:, 1] - wr[:, 0]).mean()
    # carrier play with the sun and the ring held: x = rp (Ws + Wr) / 2, angle = x / C  (derivation in the docstring of tests/test_mech.py)
    play = rp * (ts + tr) / 2 / C
    te_s, te_r = np.ptp(ws, axis=0).max(), np.ptp(wr, axis=0).max()
    return dict(play_deg=math.degrees(play), sun_mesh_deg=math.degrees(ts), ring_mesh_deg=math.degrees(tr), te_arcmin=60 * math.degrees((te_s + te_r) * rp / 2 / C))


def task_mesh_cycloid(g, phases=24):
    """Play and transmission error of disc against ring lobes, plus the play of the output rollers in the disc holes."""
    from scipy.optimize import minimize_scalar
    N, R, Rr, E = g["N"], g["R"], g["Rr"], g["E"]
    Pd = P.cycloid_disc(R, Rr, E, N, g["flank"], n=6600)
    a = 2 * math.pi * np.arange(N) / N; pins = np.c_[R * np.cos(a), R * np.sin(a)]

    def gap(q, eps):
        w = P.rot(Pd, eps) + [E * math.cos(q), E * math.sin(q)]
        return min(np.hypot(w[:, 0] - x, w[:, 1] - y).min() for x, y in pins) - Rr
    edges, gmin = [], 1e9
    for q in np.linspace(0, 2 * math.pi, phases, endpoint=False):
        e0 = -q / (N - 1); g0 = gap(q, e0); gmin = min(gmin, g0); ed = []
        if g0 < 0:
            return dict(error="disc and ring overlap")
        for s in (-1, 1):
            lo, hi = 0.0, 0.03
            for _ in range(20):
                m = (lo + hi) / 2
                if gap(q, e0 + s * m) > 0: lo = m
                else: hi = m
            ed.append(s * lo)
        edges.append(ed)
    ed = np.array(edges); lobe = (ed[:, 1] - ed[:, 0]).mean()
    b = 2 * math.pi * np.arange(g["n"]) / g["n"]; lim = g["r_hole"] - g["rb"]["od"] / 2

    def room(q, eps):                                               # smallest distance left between any roller and its hole
        p = g["pin_R"] * np.c_[np.cos(b), np.sin(b)]; d = P.rot(p, eps) - p - [E * math.cos(q), E * math.sin(q)]
        return lim - np.hypot(d[:, 0], d[:, 1]).max()
    hole = []
    for q in np.linspace(0, 2 * math.pi, phases, endpoint=False):
        lo, hi = 0.0, 0.05
        for _ in range(24):
            m = (lo + hi) / 2
            if room(q, m) > 0: lo = m
            else: hi = m
        hole.append(2 * lo)
    return dict(play_deg=math.degrees(lobe + np.mean(hole)), lobe_deg=math.degrees(lobe), hole_deg=math.degrees(np.mean(hole)), te_arcmin=60 * math.degrees(np.ptp(ed, axis=0).max()), gap_mm=gmin)


def task_mass(folder, density):
    """[volume, area, mass if solid, inertia tensor about the local origin (kg m2, solid)] summed over coloured pieces. mm5 x g/cm3 x 1e-12 = kg m2."""
    from knuckle.kit.mesh import mass_props
    V = A = 0.0; I = np.zeros((3, 3)); c = np.zeros(3)
    for v, f in B.load_mesh(folder):
        a, s, cc, J = mass_props(v, f); V += a; A += s; I += J; c += a * cc
    return dict(volume=V, area=A, centroid=(c / V).tolist(), I=(I * density * 1e-6 * 1e-6).tolist())
