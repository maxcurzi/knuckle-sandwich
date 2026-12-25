"""Gear strength: closed-form Lewis and Hertz numbers, and a 2D plane-stress CalculiX check of one tooth root.

Why 2D: bench-fea measured the 2D section at 0.5 % of the full 3D tooth (27.9 vs 28.1 MPa) in 1 s instead of 50 s and 3.8 GB.
The section is the transverse end face of the real gear (a herringbone end face is the transverse tooth shape), loaded as a spur
tooth: tip load, no sharing between teeth and no help from the helix, which is conservative for a herringbone.
"""
from __future__ import annotations
import math, os, time
import numpy as np
from . import fea

# Lewis form factor Y (20 deg full depth, load at the tip); the table is the usual textbook one.
_LEWIS = [(12, .245), (13, .264), (14, .276), (15, .289), (17, .302), (20, .320), (21, .328), (24, .337), (28, .353),
          (30, .359), (34, .371), (38, .384), (43, .397), (50, .409), (60, .422), (75, .435), (100, .447), (150, .460), (300, .472)]


def fit_circle_xy(xy):
    from .fea import fit_circle
    return fit_circle(np.asarray(xy, float))


def lewis_y(z: float) -> float:
    zs, ys = zip(*_LEWIS)
    return float(np.interp(z, zs, ys))


def lewis_stress(ft_n: float, b_mm: float, module: float, z: int) -> float:
    """Nominal tooth root bending stress, MPa (load at the tip, one tooth carrying)."""
    return ft_n / (b_mm * module * lewis_y(z))


def hertz_pressure(fn_n: float, b_mm: float, r1: float, r2: float, e_mpa: float, nu: float = 0.38) -> float:
    """Peak Hertz line-contact pressure between two cylinders (r2 negative for an internal gear), MPa."""
    rho = 1 / r1 + 1 / r2
    estar = 1 / (2 * (1 - nu ** 2) / e_mpa)
    return math.sqrt(fn_n * rho * estar / (math.pi * b_mm))


def involute_outline(z: int, m: float, pa_deg: float = 20.0, clearance: float = 0.25, thin: float = 0.0, n=14, root_pts=6, fillet=0.35):
    """One gear's outline (counter-clockwise polygon, mm) as an (N, 2) array.  thin = tooth thinning per flank (mm).
    The root corners are rounded with radius fillet x m (a closing of the polygon), as a hobbed or printed root would be."""
    r = z * m / 2
    rb = r * math.cos(math.radians(pa_deg))
    ra, rf = r + m, r - (1 + clearance) * m
    inv = lambda a: math.tan(a) - a
    alpha_p = math.radians(pa_deg)
    half = math.pi / (2 * z) + inv(alpha_p) - thin / r             # half tooth angle at the base circle side reference
    r0 = max(rb, rf)
    rs = np.linspace(r0, ra, n)
    t = np.sqrt(np.maximum((rs / rb) ** 2 - 1, 0))
    inv_a = t - np.arctan(t)
    pts = []
    for k in range(z):
        c = 2 * math.pi * k / z
        right = [(rr, c - half + (ia - 0.0)) for rr, ia in zip(rs, inv_a)]   # flank on the clockwise side...
        # tooth centre at c: the right flank rises from c - half (at the base circle) counter-clockwise to the tip
        right = [(rr, c - half + ia) for rr, ia in zip(rs, inv_a)]
        left = [(rr, c + half - ia) for rr, ia in zip(rs, inv_a)]
        seq = []
        if r0 > rf + 1e-9:
            seq.append((rf, right[0][1]))
        seq += right + left[::-1]
        if r0 > rf + 1e-9:
            seq.append((rf, left[0][1]))
        pts.append(seq)
    out = []
    for k in range(z):
        out += [(rr * math.cos(a), rr * math.sin(a)) for rr, a in pts[k]]
        a0 = pts[k][-1][1]
        a1 = pts[(k + 1) % z][0][1] + (2 * math.pi if k == z - 1 else 0)
        for j in range(1, root_pts):
            a = a0 + (a1 - a0) * j / root_pts
            out.append((rf * math.cos(a), rf * math.sin(a)))
    if fillet > 0:
        from shapely.geometry import Polygon
        poly = Polygon(out).buffer(fillet * m, quad_segs=8, join_style=1).buffer(-fillet * m, quad_segs=8, join_style=1)
        poly = poly.simplify(0.004)
        out = list(poly.exterior.coords)[:-1]
    out = np.array(out)
    x, y = out[:, 0], out[:, 1]
    if 0.5 * np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y) < 0:
        out = out[::-1]                                                  # counter-clockwise
    return out, dict(r=r, rb=rb, ra=ra, rf=rf)


# ---------------------------------------------------------------------------------------------------- 2D FE
def _section_mesh(step, ra, m, z, hf, hc, threads=fea.THREADS):
    """Mesh the transverse tooth face of `step` (planar, normal z, outer radius ~ ra, many boundary vertices)."""
    import gmsh
    from . import GMSH_LOCK
    t0 = time.time()
    GMSH_LOCK.acquire()
    gmsh.initialize(interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("General.NumThreads", threads)
        occ = gmsh.model.occ
        occ.importShapes(str(step))
        occ.synchronize()
        best = None
        for _, t in gmsh.model.getEntities(2):
            if gmsh.model.getType(2, t) != "Plane":
                continue
            bb = gmsh.model.getBoundingBox(2, t)
            if bb[5] - bb[2] > 1e-4:
                continue
            rmax = max(math.hypot(max(abs(bb[0]), abs(bb[3])), max(abs(bb[1]), abs(bb[4]))), 0)
            nv = len(gmsh.model.getBoundary([(2, t)], oriented=False, recursive=True))
            if abs(max(bb[3] - bb[0], bb[4] - bb[1]) / 2 - ra) < 0.06 * ra and nv >= 2 * z:
                if best is None or nv > best[1]:
                    best = (t, nv, bb[2])
        if best is None:
            raise RuntimeError("no planar tooth end face with tip radius %.2f mm and >= %d vertices in %s" % (ra, 2 * z, step))
        face, _, zf = best
        gmsh.model.occ.remove([(3, t) for _, t in gmsh.model.getEntities(3)], recursive=False)
        occ.remove([(2, t) for _, t in gmsh.model.getEntities(2) if t != face], recursive=False)
        occ.synchronize()
        # the surviving boundary: 1D mesh gives the tooth tips, to choose the loaded tooth and refine around it
        gmsh.option.setNumber("Mesh.MeshSizeMax", m / 3)
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 0)
        gmsh.model.mesh.generate(1)
        bcurves = [abs(cv) for _, cv in gmsh.model.getBoundary([(2, face)], oriented=False)]
        P = np.vstack([np.asarray(gmsh.model.mesh.getNodes(1, cv, True)[1]).reshape(-1, 3) for cv in bcurves])
        # the gear need not be centred on the origin (a planet sits at the pin circle): find its centre from the tips
        bb = gmsh.model.getBoundingBox(2, face)
        c = np.array([(bb[0] + bb[3]) / 2, (bb[1] + bb[4]) / 2])
        for _ in range(3):
            d = np.hypot(P[:, 0] - c[0], P[:, 1] - c[1])
            c = np.array(fit_circle_xy(P[d > 0.9 * d.max(), :2])[:2])
        rr = np.hypot(P[:, 0] - c[0], P[:, 1] - c[1])
        tips = P[rr > ra - 0.08 * m]
        ang = np.arctan2(tips[:, 1] - c[1], tips[:, 0] - c[0])
        th0 = ang[np.argmin(np.abs(ang))]
        near = np.abs(((ang - th0 + math.pi) % (2 * math.pi)) - math.pi) < math.pi / z
        th = float(np.angle(np.exp(1j * ang[near]).mean()))
        gmsh.model.mesh.clear()
        f = gmsh.model.mesh.field
        rm = ra - 0.8 * m
        f.add("Ball", 1)
        f.setNumber(1, "XCenter", c[0] + rm * math.cos(th)); f.setNumber(1, "YCenter", c[1] + rm * math.sin(th)); f.setNumber(1, "ZCenter", zf)
        f.setNumber(1, "Radius", 1.5 * m); f.setNumber(1, "Thickness", 2.5 * m)
        f.setNumber(1, "VIn", hf); f.setNumber(1, "VOut", hc)
        f.setAsBackgroundMesh(1)
        for k, v in dict(MeshSizeFromPoints=0, MeshSizeFromCurvature=0, MeshSizeExtendFromBoundary=0).items():
            gmsh.option.setNumber("Mesh." + k, v)
        gmsh.option.setNumber("Mesh.MeshSizeMax", hc)
        gmsh.option.setNumber("Mesh.Algorithm", 6)
        gmsh.model.mesh.generate(2)
        gmsh.model.mesh.setOrder(2)
        ntag, ncoord, _ = gmsh.model.mesh.getNodes()
        tab = np.full(int(ntag.max()) + 1, -1, np.int64); tab[ntag.astype(np.int64)] = np.arange(len(ntag))
        nodes = np.asarray(ncoord).reshape(-1, 3)
        et, _, en = gmsh.model.mesh.getElements(2, face)
        tris = tab[np.asarray(en[list(et).index(9)], np.int64).reshape(-1, 6)]
        lines = []
        for _, cv in gmsh.model.getBoundary([(2, face)], oriented=False):
            cv = abs(cv)
            et1, _, en1 = gmsh.model.mesh.getElements(1, cv)
            for e, nn in zip(et1, en1):
                if e == 8:
                    lines.append(tab[np.asarray(nn, np.int64).reshape(-1, 3)])
        lines = np.vstack(lines)
        t_mesh = time.time() - t0
    finally:
        gmsh.finalize()
        GMSH_LOCK.release()
    xy = nodes[:, :2] - c                                          # gear centre at the origin from here on
    P = xy[tris[:, :3]]                                         # ccx wants counter-clockwise corners
    area = (P[:, 1, 0] - P[:, 0, 0]) * (P[:, 2, 1] - P[:, 0, 1]) - (P[:, 2, 0] - P[:, 0, 0]) * (P[:, 1, 1] - P[:, 0, 1])
    neg = area < 0
    tris[neg] = tris[neg][:, [0, 2, 1, 5, 4, 3]]
    return dict(xy=xy, tris=tris, lines=lines, theta=th, z=zf, t_mesh=t_mesh, center=c)


def _line_loads(xy, lines, sel, force):
    gp = [(-math.sqrt(3 / 5), 5 / 9), (0.0, 8 / 9), (math.sqrt(3 / 5), 5 / 9)]
    lens = []
    for i in sel:
        a, b, mid = lines[i]
        l = 0.0
        for xi, w in gp:
            dN = np.array([xi - 0.5, xi + 0.5, -2 * xi])
            l += w * np.linalg.norm(dN @ xy[[a, b, mid]])
        lens.append(l)
    tot = sum(lens)
    out = {}
    for i, l in zip(sel, lens):
        a, b, mid = lines[i]
        for n, w in ((a, 1 / 6), (b, 1 / 6), (mid, 4 / 6)):
            out[n] = out.get(n, 0) + force * (l / tot) * w
    return out, tot


def root_stress_2d(step, z: int, m: float, pa_deg: float, face_mm: float, ft_n: float, e_mpa: float, nu: float,
                   job: str, hf: float = 0.12, hc: float = 0.9, threads: int = fea.THREADS, load_frac: float = 0.45, fix_r: float | None = None):
    """Peak first principal stress in the loaded tooth's tension-side root fillet for tangential pitch-circle force ft_n.

    Returns dict(s1_root, vm, xy, tris, nodal_vm, t_mesh, t_solve, nodes, ...)."""
    r = z * m / 2
    ra = r + m
    sec = _section_mesh(step, ra, m, z, hf, hc, threads)
    xy, tris, lines, th = sec["xy"], sec["tris"], sec["lines"], sec["theta"]
    rn = np.hypot(xy[:, 0], xy[:, 1])
    rb = r * math.cos(math.radians(pa_deg))
    a_tip = math.acos(min(rb / ra, 1.0))
    fn = ft_n / math.cos(math.radians(pa_deg))
    er, et = np.array([math.cos(th), math.sin(th)]), np.array([-math.sin(th), math.cos(th)])
    force = -fn * math.cos(a_tip) * et - fn * math.sin(a_tip) * er          # on the +theta flank, pushing the tooth toward -theta
    mid = xy[lines[:, 2]]
    rm_, am = np.hypot(mid[:, 0], mid[:, 1]), np.arctan2(mid[:, 1], mid[:, 0])
    dth = ((am - th + math.pi) % (2 * math.pi)) - math.pi
    sel = np.where((rm_ > ra - load_frac * m) & (rm_ < ra - 0.03 * m) & (dth > 0) & (dth < math.pi / z * 0.6))[0]
    if len(sel) == 0:
        raise RuntimeError("no flank elements found for the tip load")
    loads, plen = _line_loads(xy, lines, sel, force)
    bnd = np.zeros(len(xy), bool); bnd[np.unique(lines)] = True
    rf_ = r - 1.25 * m
    inner = bnd & (rn < 0.85 * rf_)                                       # a bore, if the face has one: constrain its wall
    r_fix = (float(rn[inner].max()) + 0.05) if inner.any() else 0.45 * rf_    # else a small disc at the centre
    if fix_r is not None:
        r_fix = fix_r
    fixed = np.where(rn <= r_fix)[0]
    # CalculiX plane stress (CPS6)
    inp = job + ".inp"
    with open(inp, "w") as fh:
        fh.write("*NODE, NSET=NALL\n")
        np.savetxt(fh, np.column_stack([np.arange(1, len(xy) + 1), xy, np.zeros(len(xy))]), fmt="%d,%.8g,%.8g,%.8g")
        fh.write("*ELEMENT, TYPE=CPS6, ELSET=EALL\n")
        np.savetxt(fh, np.column_stack([np.arange(1, len(tris) + 1), tris + 1]), fmt="%d", delimiter=",")
        fh.write("*MATERIAL, NAME=M\n*ELASTIC\n%g,%g\n*SOLID SECTION, ELSET=EALL, MATERIAL=M\n%g\n" % (e_mpa, nu, face_mm))
        fh.write("*BOUNDARY\n")
        for n in fixed:
            fh.write(f"{n + 1},1,2\n")
        fh.write("*STEP\n*STATIC\n*CLOAD\n")
        for n, v in loads.items():
            fh.write("%d,1,%.10g\n%d,2,%.10g\n" % (n + 1, v[0], n + 1, v[1]))
        fh.write("*NODE FILE\nU\n*EL FILE\nS\n*END STEP\n")
    ts = fea.run_ccx(job, threads)
    res = fea.read_frd(job + ".frd", len(xy))["STRESS"]
    sxx, syy, sxy = res[:, 0], res[:, 1], res[:, 3]
    a = 0.5 * (sxx + syy); b = np.sqrt((0.5 * (sxx - syy)) ** 2 + sxy ** 2)
    s1 = a + b
    vm = np.sqrt(sxx ** 2 - sxx * syy + syy ** 2 + 3 * sxy ** 2)
    ang = np.arctan2(xy[:, 1], xy[:, 0])
    dn = ((ang - th + math.pi) % (2 * math.pi)) - math.pi
    rf = r - 1.25 * m
    root = bnd & (rn < rf + 0.55 * m) & (dn > 0) & (dn < 1.3 * math.pi / z)       # tension-side root fillet of the loaded tooth
    s1_root = float(np.nanmax(s1[root]))
    return dict(s1_root=s1_root, vm_max=float(np.nanmax(vm)), xy=xy, tris=tris, lines=lines, vm=vm, s1=s1, theta=th, z=sec["z"],
                center=sec["center"], t_mesh=sec["t_mesh"], t_solve=ts, n_nodes=len(xy), n_elem=len(tris), n_root=int(root.sum()),
                patch_mm=plen, h_fine=hf, fn=fn, root_mask=root)
