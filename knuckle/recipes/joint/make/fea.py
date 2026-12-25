"""gmsh + CalculiX plumbing: STEP -> quadratic tet mesh, nodal loads, ccx run and read, vertex-coloured GLB.

Measured recipe from bench-fea: C3D10 (quadratic tets) with local refinement at holes, consistent nodal loads on
tri6 faces, `ccx` with OMP threads.  Units: millimetre, newton, megapascal, kelvin; conductivity in W/(mm K) is NOT
used: thermal runs use mW/mm2K for film and W/mK x 1e-3 for conductivity so heat comes out in mW (see `thermal_inp`).
"""
from __future__ import annotations
import math, os, subprocess, time
from pathlib import Path
from dataclasses import dataclass
import numpy as np

G2C = [0, 1, 2, 3, 4, 5, 6, 7, 9, 8]         # gmsh tet10 node order -> CalculiX C3D10 order
THREADS = 4                                    # house rule: at most 8 threads outside short benchmarks


@dataclass
class Mesh:
    nodes: np.ndarray                          # (N, 3) mm
    tets10: np.ndarray                         # (M, 10) gmsh order, 0-based
    face_of: dict                              # surface tag -> (K, 6) tri6
    cyl: list                                  # z-axis cylinders: dict(tag, cx, cy, r, z0, z1, arc)
    body_elems: list                           # per source STEP: element indices
    t_mesh: float = 0.0
    h: float = 0.0

    @property
    def tets4(self):
        return self.tets10[:, :4]

    @property
    def surf6(self):
        return np.vstack(list(self.face_of.values()))

    def volume(self, elems=None) -> float:
        t = self.tets4 if elems is None else self.tets4[elems]
        p = self.nodes[t]
        return float(np.abs(np.einsum("ij,ij->i", p[:, 1] - p[:, 0], np.cross(p[:, 2] - p[:, 0], p[:, 3] - p[:, 0]))).sum() / 6)


# ------------------------------------------------------------------------------------------ geometry helpers
def fit_circle(xy: np.ndarray):
    """Algebraic circle fit; returns centre x, y, radius, rms residual."""
    A = np.column_stack([2 * xy[:, 0], 2 * xy[:, 1], np.ones(len(xy))])
    b = (xy ** 2).sum(axis=1)
    c, *_ = np.linalg.lstsq(A, b, rcond=None)
    r = math.sqrt(max(c[2] + c[0] ** 2 + c[1] ** 2, 0.0))
    res = np.sqrt(np.mean((np.hypot(xy[:, 0] - c[0], xy[:, 1] - c[1]) - r) ** 2))
    return float(c[0]), float(c[1]), r, float(res)


def _cylinders(gmsh):
    """Cylindrical surfaces with axis along z, measured from a coarse surface mesh (circle fit in xy)."""
    out = []
    for _, tag in gmsh.model.getEntities(2):
        if gmsh.model.getType(2, tag) != "Cylinder":
            continue
        _, coords, _ = gmsh.model.mesh.getNodes(2, tag, True)
        p = np.asarray(coords).reshape(-1, 3)
        if len(p) < 6 or np.ptp(p[:, 2]) < 1e-6:
            continue
        cx, cy, r, res = fit_circle(p[:, :2])
        if r > 1e4 or res > 0.03 * max(r, 0.2):
            continue                                              # tilted cylinder: the xy circle fit fails
        ang = np.sort(np.arctan2(p[:, 1] - cy, p[:, 0] - cx))
        gaps = np.diff(np.concatenate([ang, [ang[0] + 2 * math.pi]]))
        out.append(dict(tag=int(tag), cx=cx, cy=cy, r=r, z0=float(p[:, 2].min()), z1=float(p[:, 2].max()),
                        arc=float(2 * math.pi - gaps.max())))
    return out


def _mesh_solids_impl(steps, h: float, hole_r_max: float = 6.0, threads: int = THREADS, refine: float = 2.5,
                algo3d: int = 1, tol: float = 0.05, size_fields=None, linear_midnodes: bool = False, h_min: float | None = None, detect_cylinders: bool = True, size_from_points: bool = False, algo2d: int = 6) -> Mesh:
    """Import one or several STEP files (several are fragmented into one conformal mesh) and mesh with tets10.

    h: global size.  Small z-axis cylinders (holes, pins; radius <= hole_r_max) are meshed at h/refine.
    size_fields(field_module, first_free_id) may add fields and return their ids; all are min-combined."""
    import gmsh
    from . import GMSH_LOCK
    steps = [steps] if isinstance(steps, (str, os.PathLike)) else list(steps)
    t0 = time.time()
    GMSH_LOCK.acquire()
    gmsh.initialize(interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("General.NumThreads", threads)
        gmsh.option.setNumber("Mesh.MaxNumThreads3D", threads)
        gmsh.option.setNumber("Geometry.Tolerance", tol)
        gmsh.option.setNumber("Mesh.Algorithm3D", algo3d)
        gmsh.option.setNumber("Mesh.Algorithm", algo2d)
        occ = gmsh.model.occ
        groups = [[t for d, t in occ.importShapes(str(s), highestDimOnly=True) if d == 3] for s in steps]
        if len(steps) > 1:                                           # conformal interfaces between the files
            flat = [(3, t) for g in groups for t in g]
            _, mp = occ.fragment(flat, [], removeObject=True, removeTool=True)
            sizes, new, k, seen = [len(g) for g in groups], [], 0, set()
            for n_i in sizes:                                         # a volume shared by two files (they overlap) belongs to the FIRST one listed
                g = sorted({t for ch in mp[k:k + n_i] for d, t in ch if d == 3} - seen)
                seen |= set(g); new.append(g); k += n_i
            groups = new
        occ.synchronize()
        gmsh.option.setNumber("Mesh.MeshSizeMax", h)
        gmsh.option.setNumber("Mesh.MeshSizeMin", h_min if h_min else h / (refine * 2.5))
        gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 1 if size_from_points else 0)         # (with 0, fused real parts with thin features fail with "PLC error": see thermal.build)
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 0)
        gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
        if detect_cylinders:                                         # a first surface mesh finds the holes, which are then meshed finer
            gmsh.model.mesh.generate(2)
            cyl = _cylinders(gmsh)
            gmsh.model.mesh.clear()
        else:                                                        # (the thermal model has no use for them, and one surface mesh is more robust on fused real parts)
            cyl = []
        f = gmsh.model.mesh.field
        ids, n = [], 0
        small = [c["tag"] for c in cyl if c["r"] <= hole_r_max]
        if small:
            f.add("Distance", 1); f.setNumbers(1, "SurfacesList", small); f.setNumber(1, "Sampling", 40)
            f.add("Threshold", 2); f.setNumber(2, "InField", 1)
            f.setNumber(2, "SizeMin", h / refine); f.setNumber(2, "SizeMax", h)
            f.setNumber(2, "DistMin", 0.6); f.setNumber(2, "DistMax", 0.6 + 2.2 * h)
            ids.append(2); n = 2
        if size_fields:
            ids += list(size_fields(f, n + 1) or [])
        if ids:
            m = max(ids) + 1
            f.add("Min", m); f.setNumbers(m, "FieldsList", ids); f.setAsBackgroundMesh(m)
        else:
            gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 1)
        gmsh.model.mesh.generate(3)
        gmsh.option.setNumber("Mesh.SecondOrderLinear", 1 if linear_midnodes else 0)       # straight edges: no inverted curved elements on a coarse mesh
        gmsh.model.mesh.setOrder(2)
        ntag, ncoord, _ = gmsh.model.mesh.getNodes()
        table = np.full(int(ntag.max()) + 1, -1, np.int64)
        table[ntag.astype(np.int64)] = np.arange(len(ntag))
        nodes = np.asarray(ncoord).reshape(-1, 3)
        tets, off, per_vol = [], 0, {}
        for _, vt in gmsh.model.getEntities(3):
            et, _, en = gmsh.model.mesh.getElements(3, vt)
            for e, nn in zip(et, en):
                if e == 11:
                    t = table[np.asarray(nn, np.int64).reshape(-1, 10)]
                    tets.append(t); per_vol[int(vt)] = np.arange(off, off + len(t)); off += len(t)
        tets10 = np.vstack(tets)
        body = [np.concatenate([per_vol[v] for v in g if v in per_vol]) for g in groups]
        # fusing overlapping parts leaves a few zero-volume slivers that make CalculiX stop ("nonpositive jacobian"): drop them
        pp = np.asarray(ncoord).reshape(-1, 3)[tets10[:, :4]]
        vol = np.einsum("ij,ij->i", pp[:, 1] - pp[:, 0], np.cross(pp[:, 2] - pp[:, 0], pp[:, 3] - pp[:, 0])) / 6.0
        keep = np.abs(vol) > 1e-6
        if not keep.all():
            newidx = -np.ones(len(tets10), np.int64)
            newidx[keep] = np.arange(int(keep.sum()))
            tets10 = tets10[keep]
            body = [newidx[b][newidx[b] >= 0] for b in body]
        face_of = {}
        for _, st in gmsh.model.getEntities(2):
            et, _, en = gmsh.model.mesh.getElements(2, st)
            for e, nn in zip(et, en):
                if e == 9:
                    face_of[int(st)] = table[np.asarray(nn, np.int64).reshape(-1, 6)]
    finally:
        gmsh.finalize()
        GMSH_LOCK.release()
    return Mesh(nodes, tets10, face_of, cyl, body, time.time() - t0, h)


def face_tags_of_cylinder(mesh: Mesh, c: dict):
    return mesh.face_of[c["tag"]]


# ------------------------------------------------------------------------------------------ loads
_a, _b = 0.445948490915965, 0.091576213509771
_QUAD = [(_a, _a, 0.223381589678011 / 2), (1 - 2 * _a, _a, 0.223381589678011 / 2), (_a, 1 - 2 * _a, 0.223381589678011 / 2),
         (_b, _b, 0.109951743655322 / 2), (1 - 2 * _b, _b, 0.109951743655322 / 2), (_b, 1 - 2 * _b, 0.109951743655322 / 2)]


def _tri6_shape(xi, eta):
    L = np.array([1 - xi - eta, xi, eta])
    N = np.array([L[0] * (2 * L[0] - 1), L[1] * (2 * L[1] - 1), L[2] * (2 * L[2] - 1), 4 * L[0] * L[1], 4 * L[1] * L[2], 4 * L[2] * L[0]])
    dNdL = np.array([[4 * L[0] - 1, 0, 0], [0, 4 * L[1] - 1, 0], [0, 0, 4 * L[2] - 1],
                     [4 * L[1], 4 * L[0], 0], [0, 4 * L[2], 4 * L[1]], [4 * L[2], 0, 4 * L[0]]])
    return N, dNdL @ np.array([[-1, -1], [1, 0], [0, 1]], float)


_SHAPES = [(_tri6_shape(xi, eta), w) for xi, eta, w in _QUAD]


def face_loads(nodes, tris6, traction, scale_total=None):
    """Consistent nodal loads {node: (3,)} for traction(x (3,), n (3,) outward-ish normal) -> (3,) force per mm2.
    scale_total (3,) optionally rescales so the resultant force equals it exactly (the resultant of a cosine
    bearing pressure on a coarse mesh is a few per cent off)."""
    f, tot = {}, np.zeros(3)
    for tri in tris6:
        X = nodes[tri]
        for (N, dN), w in _SHAPES:
            J = X.T @ dN
            cr = np.cross(J[:, 0], J[:, 1])
            dA = np.linalg.norm(cr)
            t = np.asarray(traction(N @ X, cr / max(dA, 1e-30)), float)
            tot += t * w * dA
            for a, n in enumerate(tri):
                f[n] = f.get(n, 0) + N[a] * t * w * dA
    if scale_total is not None and np.linalg.norm(tot) > 1e-12:
        s = np.dot(scale_total, tot) / np.dot(tot, tot)
        f = {n: v * s for n, v in f.items()}
        tot = tot * s
    return f, tot


def face_area(nodes, tris6) -> float:
    a = 0.0
    for tri in tris6:
        X = nodes[tri]
        for (N, dN), w in _SHAPES:
            J = X.T @ dN
            a += np.linalg.norm(np.cross(J[:, 0], J[:, 1])) * w
    return a


def merge_loads(*ds):
    out = {}
    for d in ds:
        for n, v in d.items():
            out[n] = out.get(n, 0) + v
    return out


# ------------------------------------------------------------------------------------------ CalculiX
def _node_block(fh, nodes):
    fh.write("*NODE, NSET=NALL\n")
    np.savetxt(fh, np.column_stack([np.arange(1, len(nodes) + 1), nodes]), fmt="%d,%.8g,%.8g,%.8g")


def _elem_block(fh, name, tets10, ids, etype):
    fh.write(f"*ELEMENT, TYPE={etype}, ELSET={name}\n")
    c = tets10[ids][:, G2C] + 1
    np.savetxt(fh, np.column_stack([ids + 1, c]), fmt="%d", delimiter=",")


def _nset(fh, name, nodes_idx):
    fh.write(f"*NSET, NSET={name}\n")
    a = np.asarray(sorted(set(int(i) + 1 for i in nodes_idx)))
    for i in range(0, len(a), 10):
        fh.write(",".join(map(str, a[i:i + 10])) + "\n")


def static_inp(path, mesh: Mesh, E, nu, fixed, loads):
    """fixed: list of (node index array, first dof, last dof) with dofs 1..3; loads {node: (fx, fy, fz)}."""
    with open(path, "w") as fh:
        _node_block(fh, mesh.nodes)
        _elem_block(fh, "EALL", mesh.tets10, np.arange(len(mesh.tets10)), "C3D10")
        fh.write("*MATERIAL, NAME=M\n*ELASTIC\n%g,%g\n*SOLID SECTION, ELSET=EALL, MATERIAL=M\n" % (E, nu))
        fh.write("*BOUNDARY\n")
        for nd, d0, d1 in fixed:
            for n in sorted(set(int(i) for i in nd)):
                fh.write(f"{n + 1},{d0},{d1}\n")
        fh.write("*STEP\n*STATIC\n*CLOAD\n")
        for n, v in loads.items():
            for d in range(3):
                if abs(v[d]) > 1e-14:
                    fh.write("%d,%d,%.10g\n" % (n + 1, d + 1, v[d]))
        fh.write("*NODE FILE\nU, RF\n*EL FILE\nS\n*END STEP\n")


CCX_THREADS = 1                                 # bench-fea: four threads gave a wrong answer in 1 of 12 loaded runs. The solver always runs on ONE thread.


def run_ccx(job: str, threads: int = CCX_THREADS, timeout: int = 900):
    """Run CalculiX on job.inp.  `threads` is kept for old callers and ignored: see CCX_THREADS."""
    threads = CCX_THREADS
    env = dict(os.environ, OMP_NUM_THREADS=str(threads), CCX_NPROC_EQUATION_SOLVER=str(threads))
    t = time.time()
    r = subprocess.run(["ccx", job], env=env, capture_output=True, text=True, timeout=timeout)
    if not os.path.exists(job + ".frd"):
        raise RuntimeError("ccx produced no result:\n" + (r.stdout + r.stderr)[-1500:])
    return time.time() - t


def read_frd(path, nnodes):
    """{'DISP'|'STRESS'|'NDTEMP': (nnodes, k)} of the last increment in an ASCII .frd."""
    out, cur = {}, None
    with open(path) as fh:
        for line in fh:
            if line.startswith(" -4"):
                cur = line.split()[1]; out[cur] = np.full((nnodes, 6), np.nan)
            elif cur and line.startswith(" -1"):
                n = int(line[3:13])
                k = (len(line.rstrip("\n")) - 13) // 12
                out[cur][n - 1, :k] = [float(line[13 + 12 * i:25 + 12 * i]) for i in range(k)]
            elif line.startswith(" -3"):
                cur = None
    return out


def stress_tensor(s):
    """(N, 6) sxx syy szz sxy syz szx -> (N, 3, 3)"""
    S = np.zeros((len(s), 3, 3))
    S[:, 0, 0], S[:, 1, 1], S[:, 2, 2] = s[:, 0], s[:, 1], s[:, 2]
    S[:, 0, 1] = S[:, 1, 0] = s[:, 3]
    S[:, 1, 2] = S[:, 2, 1] = s[:, 4]
    S[:, 2, 0] = S[:, 0, 2] = s[:, 5]
    return S


def von_mises(s):
    sxx, syy, szz, sxy, syz, szx = [s[:, i] for i in range(6)]
    return np.sqrt(0.5 * ((sxx - syy) ** 2 + (syy - szz) ** 2 + (szz - sxx) ** 2) + 3 * (sxy ** 2 + syz ** 2 + szx ** 2))


def max_principal(s):
    ok = ~np.isnan(s).any(axis=1)
    out = np.full(len(s), np.nan)
    out[ok] = np.linalg.eigvalsh(stress_tensor(s[ok]))[:, -1]
    return out


def hill_index(s, Xt, Zt, zdir=(0, 0, 1)):
    """Transversely isotropic (Hill) failure index of printed layers: in-plane strength Xt, layer-normal strength Zt (MPa).
    Layers are normal to `zdir` (the print Z in the part frame).  1.0 = failure; stresses scale it by the square,
    so the safety factor on load is 1/sqrt(index).  Shear strengths follow von Mises of the weaker direction."""
    z = np.asarray(zdir, float); z /= np.linalg.norm(z)
    a = np.cross(z, [1.0, 0, 0]) if abs(z[0]) < 0.9 else np.cross(z, [0, 1.0, 0])
    a /= np.linalg.norm(a); b = np.cross(z, a)
    R = np.array([a, b, z])                               # rows: new axes in the part frame
    S = np.einsum("ij,njk,lk->nil", R, stress_tensor(s), R)
    sx, sy, sz = S[:, 0, 0], S[:, 1, 1], S[:, 2, 2]
    txy, tyz, tzx = S[:, 0, 1], S[:, 1, 2], S[:, 2, 0]
    X = Y = Xt
    F = 0.5 * (1 / Y ** 2 + 1 / Zt ** 2 - 1 / X ** 2)
    G = 0.5 * (1 / Zt ** 2 + 1 / X ** 2 - 1 / Y ** 2)
    H = 0.5 * (1 / X ** 2 + 1 / Y ** 2 - 1 / Zt ** 2)
    Nn = 1.5 / Xt ** 2                                    # in-plane shear (von Mises)
    L = 1.5 / Zt ** 2                                     # shear across layers: as weak as tension across layers
    return F * (sy - sz) ** 2 + G * (sz - sx) ** 2 + H * (sx - sy) ** 2 + 2 * L * (tyz ** 2 + tzx ** 2) + 2 * Nn * txy ** 2


# ------------------------------------------------------------------------------------------ thermal
def boundary_face_ids(tets4, tris_corner):
    """CalculiX face ids (element number 1-based, face number 1-4) of boundary triangles (corner node triples)."""
    N = int(tets4.max()) + 2
    face_corners = [(0, 1, 2), (0, 3, 1), (1, 3, 2), (2, 3, 0)]
    keys, elem, face = [], [], []
    for k, fc in enumerate(face_corners):
        tri = np.sort(tets4[:, fc], axis=1)
        keys.append(tri[:, 0].astype(np.int64) * N * N + tri[:, 1].astype(np.int64) * N + tri[:, 2])
        elem.append(np.arange(len(tets4))); face.append(np.full(len(tets4), k + 1))
    keys, elem, face = np.concatenate(keys), np.concatenate(elem), np.concatenate(face)
    o = np.argsort(keys); keys, elem, face = keys[o], elem[o], face[o]
    q = np.sort(tris_corner[:, :3], axis=1)
    qk = q[:, 0].astype(np.int64) * N * N + q[:, 1].astype(np.int64) * N + q[:, 2]
    pos = np.searchsorted(keys, qk)
    ok = (pos < len(keys)) & (keys[np.minimum(pos, len(keys) - 1)] == qk)
    return elem[pos[ok]] + 1, face[pos[ok]], ok


def thermal_inp(path, mesh: Mesh, bodies, films):
    """Steady heat transfer.  bodies: [(element indices, k [W/mK], volumetric heat [W/mm3] or 0)].
    films: [(tri6 array, h [W/m2K], sink temperature C)].  Internally mm, mW (power x1000), so k_mW/(mm K) = k x 1 and h_mW/(mm2 K) = h x 1e-3."""
    with open(path, "w") as fh:
        _node_block(fh, mesh.nodes)
        for i, (ids, k, q) in enumerate(bodies):
            _elem_block(fh, f"B{i}", mesh.tets10, np.asarray(ids), "DC3D10")
            fh.write(f"*MATERIAL, NAME=K{i}\n*CONDUCTIVITY\n{k:.8g}\n*SOLID SECTION, ELSET=B{i}, MATERIAL=K{i}\n")
        fh.write("*STEP\n*HEAT TRANSFER, STEADY STATE\n")
        if any(q for _, _, q in bodies):
            fh.write("*DFLUX\n")
            for i, (_, _, q) in enumerate(bodies):
                if q:
                    fh.write(f"B{i},BF,{q * 1e3:.10g}\n")
        fh.write("*FILM\n")
        for tris, h, tsink in films:
            e, f, _ = boundary_face_ids(mesh.tets4, tris)
            for a, b in zip(e, f):
                fh.write(f"{a},F{b},{tsink:g},{h * 1e-3:.8g}\n")
        fh.write("*NODE FILE\nNT\n*END STEP\n")


# ------------------------------------------------------------------------------------------ output
def colored_glb(path, nodes, tris6, scalar, lo, hi, cmap="turbo"):
    """Boundary surface (tri6 split into four linear triangles so mid-side values show) with vertex colours."""
    import trimesh
    from matplotlib import colormaps
    t = tris6
    sub = np.vstack([t[:, [0, 3, 5]], t[:, [3, 1, 4]], t[:, [5, 4, 2]], t[:, [3, 4, 5]]])
    used, inv = np.unique(sub, return_inverse=True)
    v = nodes[used]
    s = np.nan_to_num(scalar[used], nan=lo)
    rgba = (colormaps[cmap](np.clip((s - lo) / max(hi - lo, 1e-12), 0, 1)) * 255).astype(np.uint8)
    m = trimesh.Trimesh(vertices=v, faces=inv.reshape(-1, 3), vertex_colors=rgba, process=False)
    m.export(path)
    return len(v), len(sub)


def free_faces(mesh: Mesh, tris6: np.ndarray) -> np.ndarray:
    """Mask of the given tri6 faces that lie on the OUTSIDE of the meshed solids: a face between two fused bodies (or two elements) belongs to two
    tetrahedra and must never carry a film."""
    t4 = mesh.tets4
    N = int(t4.max()) + 2
    keys = []
    for fc in ((0, 1, 2), (0, 3, 1), (1, 3, 2), (2, 3, 0)):
        tri = np.sort(t4[:, fc], axis=1)
        keys.append(tri[:, 0].astype(np.int64) * N * N + tri[:, 1].astype(np.int64) * N + tri[:, 2])
    keys = np.concatenate(keys)
    u, cnt = np.unique(keys, return_counts=True)
    q = np.sort(tris6[:, :3], axis=1)
    qk = q[:, 0].astype(np.int64) * N * N + q[:, 1].astype(np.int64) * N + q[:, 2]
    pos = np.searchsorted(u, qk)
    pos = np.minimum(pos, len(u) - 1)
    return (u[pos] == qk) & (cnt[pos] == 1)

def mesh_solids(steps, h: float, *a, **kw) -> Mesh:
    return _mesh_solids_impl(steps, h, *a, **kw)


def mesh_solids_isolated(steps, h: float, **kw) -> Mesh:
    """The same meshing in a fresh Python process.  gmsh keeps global state: after a "PLC error" every later mesh in the same process fails the same way,
    so retrying with other settings only works in a new process.  (A child started with -c does not re-run the calling script.)"""
    import pickle, subprocess, sys, tempfile
    from . import tmpdir
    work = tmpdir("meshiso")
    try:
        inp, outp = work / "in.pkl", work / "out.pkl"
        inp.write_bytes(pickle.dumps(([str(x) for x in ([steps] if isinstance(steps, (str, os.PathLike)) else steps)], h, kw)))
        code = ("import pickle,sys\nfrom knuckle.recipes.joint.make import fea\nsteps,h,kw=pickle.load(open(sys.argv[1],'rb'))\n"
                "try:\n    m=fea._mesh_solids_impl(steps,h,**kw)\nexcept Exception as e:\n    pickle.dump(('error',str(e)),open(sys.argv[2],'wb')); sys.exit(0)\npickle.dump(('ok',m),open(sys.argv[2],'wb'))\n")
        r = subprocess.run([sys.executable, "-c", code, str(inp), str(outp)], cwd=str(Path(__file__).resolve().parents[4]), capture_output=True, text=True, timeout=1200)
        if not outp.exists():
            raise RuntimeError("meshing process died:\n" + (r.stdout + r.stderr)[-800:])
        kind, val = pickle.loads(outp.read_bytes())
        if kind != "ok":
            raise Exception(val)
        return val
    finally:
        import shutil
        shutil.rmtree(work, ignore_errors=True)

