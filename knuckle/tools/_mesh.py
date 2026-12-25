"""Shared by the tools for solid parts, stress and heat: from build123d solids to a mesh of quadratic tetrahedra, picking faces in words, spreading loads over them,
running CalculiX, and writing a coloured model.

gmsh runs in a process of its own (`python -m knuckle.tools._mesh job.json`): after one failed mesh it keeps failing in the same process.
"""
from __future__ import annotations

import json
import math
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from . import ToolProblem, command, package_version, run

ROOT = Path(__file__).resolve().parents[2]
CCX_ORDER = [0, 1, 2, 3, 4, 5, 6, 7, 9, 8]                     # gmsh's order of the ten nodes -> the order of CalculiX and VTK
EDGES = np.array([(0, 1), (1, 2), (2, 0), (3, 0), (3, 2), (3, 1)])   # corners at the ends of the mid-side nodes 4..9 of a gmsh tetrahedron
FACES = ((0, 1, 2), (0, 3, 1), (1, 3, 2), (2, 3, 0))           # CalculiX faces 1..4
MESH_TRIES = ((6, 1), (5, 1), (1, 1), (6, 10), (5, 4))         # gmsh 2D and 3D algorithms, in the order they are tried
MAX_TETS = 60_000


# ------------------------------------------------------------------ what comes in
@dataclass
class Body:
    name: str
    shape: Any
    mat: dict
    up: np.ndarray


def direction(v, what: str) -> np.ndarray:
    named = {"top": (0, 0, 1), "up": (0, 0, 1), "bottom": (0, 0, -1), "down": (0, 0, -1), **{f"{s}{a}": tuple((1 if s != "-" else -1) * (a == b) for b in "xyz") for s in ("", "+", "-") for a in "xyz"}}
    if isinstance(v, str):
        if v not in named:
            raise ToolProblem(f"{what}: '{v}' is not a direction. Use top, bottom, +x, -x, +y, -y, +z, -z or (x, y, z)")
        v = named[v]
    v = vector(v, what)
    if np.linalg.norm(v) < 1e-12:
        raise ToolProblem(f"{what}: a direction cannot be (0, 0, 0)")
    return v / np.linalg.norm(v)


def vector(v, what: str) -> np.ndarray:
    try:
        a = np.array([float(x) for x in v])
    except (TypeError, ValueError):
        a = np.zeros(0)
    if a.shape != (3,) or not np.isfinite(a).all():
        raise ToolProblem(f"{what} needs three numbers (x, y, z), got {v!r}")
    return a


def is_point(x) -> bool:
    return isinstance(x, (list, tuple, np.ndarray)) and len(x) == 3 and all(isinstance(v, (int, float, np.number)) and not isinstance(v, bool) for v in x)


def material(m, need: tuple[str, ...]) -> dict:
    """A material of the library by name, or a dict with its own numbers."""
    if isinstance(m, str):
        from ..kit import materials
        try:
            return materials.get(m)
        except ValueError as e:
            raise ToolProblem(f"{str(e).split('. For another one')[0]}. For another one give its numbers: {{{', '.join(repr(n) + ': ...' for n in need)}}}") from None
    if not isinstance(m, dict):
        raise ToolProblem(f"a material is a name such as \"steel\" or a dict of numbers, got {m!r}")
    out = {"name": "own material", "printed": False, **m}
    lost = [n for n in need if n not in out]
    if lost:
        raise ToolProblem(f"the material needs {', '.join(lost)} as well. Known names: E_mpa, nu, yield_mpa, tensile_mpa, density (g/cm3), k_w_mk, cp_j_kgk, t_max_c")
    return out


def bodies(part, mat, up, need: tuple[str, ...]) -> list[Body]:
    """The `part` argument as a list: one solid, or {"name": (solid, material, up)} for several that are bonded where they touch."""
    many = part if isinstance(part, dict) else {"part": (part,)}
    if not many:
        raise ToolProblem("there is no part")
    out = []
    for name, v in many.items():
        v = v if isinstance(v, (list, tuple)) else (v,)
        shape, m, u = v[0], v[1] if len(v) > 1 else mat, v[2] if len(v) > 2 else up
        if not hasattr(shape, "wrapped") and hasattr(shape, "part"):
            shape = shape.part
        if not hasattr(shape, "wrapped") or not hasattr(shape, "volume"):
            raise ToolProblem(f"'{name}' has to be a build123d solid, got {type(shape).__name__}. Several parts go in as {{\"name\": (solid, \"material\")}}")
        if abs(float(shape.volume)) < 1e-9:
            raise ToolProblem(f"'{name}' has no volume: it is empty, a sketch or a surface")
        if m is None:
            raise ToolProblem(f"'{name}' has no material")
        out.append(Body(str(name), shape, material(m, need), direction(u, "up, the direction that points up on the printer,")))
    return out


# ------------------------------------------------------------------ the mesh
@dataclass
class Mesh:
    nodes: np.ndarray                                          # (N, 3) mm
    tets: np.ndarray                                           # (T, 10), gmsh's order
    body: np.ndarray                                           # (T,) which body
    tri: np.ndarray                                            # (K, 6) triangles on the surface and between bodies, the outside on the side the normal points to
    tag: np.ndarray                                            # (K,) which face of the solid
    inner: np.ndarray                                          # (K,) between two bodies
    tet_of: np.ndarray                                         # (K,) the tetrahedron behind it
    tet_2: np.ndarray                                          # (K,) the one in front of it when `inner`, otherwise the same
    face_no: np.ndarray                                        # (K,) CalculiX's number of that side of the tetrahedron
    round_: dict                                               # tag -> dict(axis, point, r, arc) of cylinders
    h: float
    names: list[str]
    notes: list[str]
    vol: np.ndarray = field(default=None)                      # (T,) mm3
    n: np.ndarray = field(default=None)                        # (K, 3) unit normal of the flat triangle, outwards
    area: np.ndarray = field(default=None)                     # (K,)
    mid: np.ndarray = field(default=None)                      # (K, 3)

    def __post_init__(self):
        p = self.nodes[self.tets[:, :4]]
        self.vol = np.einsum("ij,ij->i", p[:, 1] - p[:, 0], np.cross(p[:, 2] - p[:, 0], p[:, 3] - p[:, 0])) / 6
        q = self.nodes[self.tri[:, :3]]
        c = np.cross(q[:, 1] - q[:, 0], q[:, 2] - q[:, 0])
        a = np.linalg.norm(c, axis=1)
        self.n, self.area, self.mid = c / np.maximum(a, 1e-30)[:, None], a / 2, q.mean(1)

    @property
    def size(self) -> float:
        return float(np.linalg.norm(np.ptp(self.nodes, axis=0)))

    @property
    def wall(self) -> float:
        """Mean wall thickness: twice the volume over the surface."""
        return 2 * float(self.vol.sum()) / float(self.area[~self.inner].sum())


def make_mesh(work: Path, parts: list[Body], label: str, h: float | None = None, tets: tuple[int, int] = (2500, 5000), curve: int = 12, field_: tuple | None = None, boxes=()) -> Mesh:
    """Mesh the bodies, bonded where they touch. h: largest element; left out, one element through the mean wall, with the number of elements kept within `tets`.
    field_: (corner coordinates (M, 4, 3), sizes (M, 4)) from an earlier mesh. boxes: [(lo, hi)] that need small elements."""
    from build123d import export_brep
    files = []
    for i, b in enumerate(parts):
        f = work / f"body{i}.brep"
        if not f.exists():
            export_brep(b.shape, str(f))
        files.append(str(f))
    vol = sum(abs(float(b.shape.volume)) for b in parts)
    wall = 2 * vol / sum(float(b.shape.area) for b in parts)
    job = dict(files=files, h=h or wall, fixed=h is not None, tets=tets, curve=curve, boxes=[[list(map(float, lo)), list(map(float, hi))] for lo, hi in boxes], out=str(work / f"{label}.npz"), volume=vol)
    if field_ is not None:
        np.savez(work / f"{label}_size.npz", x=field_[0], s=field_[1])
        job["field"] = str(work / f"{label}_size.npz")
    said = ""
    for k, (a2, a3) in enumerate(MESH_TRIES):
        (work / f"{label}.json").write_text(json.dumps({**job, "algo": [a2, a3], "shrink": 0.9 ** k, "heal": k >= 3}))
        try:
            said = run([sys.executable, "-m", "knuckle.tools._mesh", str(work / f"{label}.json")], work, timeout=240, env={"PYTHONPATH": str(ROOT), "OMP_NUM_THREADS": "1"})
            break
        except ToolProblem as e:
            said = str(e)
            if "TOO MANY" in said:
                raise ToolProblem(said[said.index("TOO MANY"):].replace("TOO MANY", "too many elements").splitlines()[0]) from None
    else:
        raise ToolProblem(f"gmsh could not mesh the part. Look for faces that nearly touch, very thin slivers, or parts that overlap by a hair. gmsh says: {said[-300:]}")
    z = np.load(work / f"{label}.npz", allow_pickle=False)
    about = json.loads(str(z["about"]))
    (work / f"{label}.npz").unlink()
    return Mesh(z["nodes"], z["tets"], z["body"], z["tri"], z["tag"], z["inner"], z["tet_of"], z["tet_2"], z["face_no"], {int(k): v for k, v in about["round"].items()}, about["h"], [b.name for b in parts], about["notes"])


def _mesher(job: dict) -> None:
    """In its own process: import, bond, mesh, straighten what is bent too far, write arrays."""
    import gmsh
    gmsh.initialize([], readConfigFiles=False, interruptible=False)
    opt = gmsh.option.setNumber
    for k, v in {"General.Terminal": 0, "General.NumThreads": 1, "Mesh.Algorithm": job["algo"][0], "Mesh.Algorithm3D": job["algo"][1], "Mesh.MeshSizeExtendFromBoundary": 0, "Mesh.MeshSizeFromPoints": 0}.items():
        opt(k, v)
    if job["heal"]:
        for k in ("OCCFixDegenerated", "OCCFixSmallEdges", "OCCFixSmallFaces", "OCCSewFaces"):
            opt(f"Geometry.{k}", 1)
    occ, notes = gmsh.model.occ, []
    groups = [[t for d, t in occ.importShapes(f, highestDimOnly=True) if d == 3] for f in job["files"]]
    flat = [(3, t) for g in groups for t in g]
    if not flat:
        raise SystemExit("the file holds no solid")
    if len(flat) > 1:
        before = sum(occ.getMass(3, t) for _, t in flat)
        _, came = occ.fragment(flat, [])
        k, seen = 0, set()
        for i, g in enumerate(groups):
            mine = {t for part in came[k:k + len(g)] for d, t in part if d == 3} - seen                    # where two parts overlap, the first one listed has the space
            k += len(g)
            seen |= mine
            groups[i] = sorted(mine)
        after = sum(occ.getMass(3, t) for t in seen)
        if before - after > 1e-3 * before:
            notes.append(f"parts overlap by {before - after:.3g} mm3; the space counts for the first one listed")
        job["volume"] = after
    occ.synchronize()
    owner = {t: i for i, g in enumerate(groups) for t in g}
    f = gmsh.model.mesh.field
    ids = []
    if job.get("field"):
        z = np.load(job["field"])
        v = gmsh.view.add("size")
        gmsh.view.addListData(v, "SS", len(z["x"]), np.concatenate([z["x"].transpose(0, 2, 1).reshape(-1, 12), z["s"]], axis=1).ravel())
        f.add("PostView", 1); f.setNumber(1, "ViewTag", v)
        ids.append(1)
    for lo, hi in job["boxes"]:
        n = 10 + len(ids)
        s = max(sorted(b - a for a, b in zip(lo, hi))[1] / 5, 1e-3)                                        # the middle side: the patch is often a thin slab over a face
        f.add("Box", n)
        for k, a, b in zip("XYZ", lo, hi):
            f.setNumber(n, f"{k}Min", a); f.setNumber(n, f"{k}Max", b)
        f.setNumber(n, "VIn", s); f.setNumber(n, "VOut", 1e9); f.setNumber(n, "Thickness", 4 * s)
        ids.append(n)
    h, scale, count = job["h"] * job["shrink"], 1.0, 0
    lo, hi = job["tets"]
    if ids:
        f.add("Min", 100); f.setNumbers(100, "FieldsList", ids); f.add("MathEval", 101); f.setAsBackgroundMesh(101)
    for turn in range(6):
        if ids:
            f.setString(101, "F", f"{scale:.6g}*F100")
        opt("Mesh.MeshSizeMax", h * scale)
        opt("Mesh.MeshSizeMin", h * scale / 12)
        opt("Mesh.MeshSizeFromCurvature", max(round(job["curve"] / scale), 6))
        opt("Mesh.ElementOrder", 1)
        gmsh.model.mesh.clear()
        gmsh.model.mesh.generate(3)
        count = sum(len(gmsh.model.mesh.getElementsByType(4, t)[0]) for _, t in gmsh.model.getEntities(3))
        if count == 0:
            raise SystemExit("gmsh made no elements")
        if count > 1.25 * hi and not job["fixed"]:
            scale *= min((count / hi) ** (1 / 2.4), 3.0)
        elif count < 0.8 * lo and not job["fixed"]:
            scale *= max((count / lo) ** (1 / 2.8), 0.4)
        else:
            break
    if count > MAX_TETS:
        raise SystemExit(f"TOO MANY: {count:,} at {h:.3g} mm, the most this tool takes is {MAX_TETS:,}. Give a larger mesh_mm, or leave out small detail far from the load")
    gmsh.model.mesh.setOrder(2)
    tag, xyz, _ = gmsh.model.mesh.getNodes()
    table = np.full(int(tag.max()) + 1, -1, np.int64)
    table[tag.astype(np.int64)] = np.arange(len(tag))
    nodes = np.asarray(xyz).reshape(-1, 3).copy()
    tets, body, tri, face = [], [], [], []
    for _, t in gmsh.model.getEntities(3):
        q = table[np.asarray(gmsh.model.mesh.getElementsByType(11, t)[1], np.int64).reshape(-1, 10)]
        tets.append(q); body.append(np.full(len(q), owner[t]))
    for _, t in gmsh.model.getEntities(2):
        q = table[np.asarray(gmsh.model.mesh.getElementsByType(9, t)[1], np.int64).reshape(-1, 6)]
        tri.append(q); face.append(np.full(len(q), t))
    rounds = {}
    for _, t in gmsh.model.getEntities(2):
        if gmsh.model.getType(2, t) == "Cylinder":
            rounds[t] = _cylinder(gmsh, t)
    gmsh.finalize()
    tets, body, tri, face = np.vstack(tets), np.concatenate(body), np.vstack(tri), np.concatenate(face)
    p = nodes[tets[:, :4]]
    v = np.einsum("ij,ij->i", p[:, 1] - p[:, 0], np.cross(p[:, 2] - p[:, 0], p[:, 3] - p[:, 0])) / 6
    flip = v < 0
    if flip.any():
        tets[flip] = tets[flip][:, [1, 0, 2, 3, 4, 6, 5, 9, 8, 7]]
    keep = np.abs(v) > 1e-9 * np.median(np.abs(v))                                                         # slivers without volume stop CalculiX
    tets, body = tets[keep], body[keep]
    for _ in range(4):
        bad = _worst_jacobian(nodes[tets]) < 0.05
        if not bad.any():
            break
        for m, (a, b) in enumerate(EDGES):                                                                 # an element bent through itself gets straight edges
            nodes[tets[bad, 4 + m]] = (nodes[tets[bad, a]] + nodes[tets[bad, b]]) / 2
    p = nodes[tets[:, :4]]
    got = np.abs(np.einsum("ij,ij->i", p[:, 1] - p[:, 0], np.cross(p[:, 2] - p[:, 0], p[:, 3] - p[:, 0]))).sum() / 6
    if abs(got - job["volume"]) > 0.03 * job["volume"]:
        notes.append(f"the mesh has {100 * got / job['volume'] - 100:+.1f} % of the volume of the part: round shapes are coarse in it")
    tri, inner, tet_of, tet_2, face_no = _sides(nodes, tets, body, tri)
    np.savez(job["out"], nodes=nodes, tets=tets, body=body, tri=tri, tag=face, inner=inner, tet_of=tet_of, tet_2=tet_2, face_no=face_no, about=json.dumps(dict(round=rounds, h=h * scale, notes=notes)))


def _cylinder(gmsh, t: int) -> dict:
    """Axis, radius and how far round a cylindrical face goes, from its normals."""
    (u0, v0), (u1, v1) = gmsh.model.getParametrizationBounds(2, t)
    uv = np.array([(u0 + a * (u1 - u0), v0 + b * (v1 - v0)) for a in (0.0, 0.31, 0.77) for b in (0.0, 1.0)])
    x = np.array(gmsh.model.getValue(2, t, uv.ravel())).reshape(-1, 3)
    n = np.array(gmsh.model.getNormal(t, uv.ravel())).reshape(-1, 3)
    ax = np.linalg.svd(n)[2][2]
    A = np.vstack([np.column_stack([np.eye(3) - np.outer(ax, ax), (n - np.outer(n @ ax, ax))[i]]) for i in range(len(x))])   # x - r n lies on the axis: solve for its foot and r
    b = np.concatenate([(np.eye(3) - np.outer(ax, ax)) @ q for q in x])
    s = np.linalg.lstsq(A, b, rcond=None)[0]
    return dict(axis=ax.tolist(), point=s[:3].tolist(), r=abs(float(s[3])), arc=abs(u1 - u0))


def _sides(nodes, tets, body, tri):
    """For each surface triangle the tetrahedron behind it, and its nodes in the order that makes the normal point out."""
    N = len(nodes) + 1
    key = lambda a: (lambda s: s[:, 0].astype(np.int64) * N * N + s[:, 1].astype(np.int64) * N + s[:, 2])(np.sort(a, axis=1))
    k = np.concatenate([key(tets[:, f]) for f in FACES])
    el = np.tile(np.arange(len(tets)), 4)
    no = np.repeat(np.arange(1, 5), len(tets))
    o = np.argsort(k, kind="stable")
    k, el, no = k[o], el[o], no[o]
    q = key(tri[:, :3])
    i = np.minimum(np.searchsorted(k, q), len(k) - 1)
    if not (k[i] == q).all():
        raise SystemExit("a surface triangle has no element behind it")
    two = (i + 1 < len(k)) & (k[np.minimum(i + 1, len(k) - 1)] == q)
    t = el[i]
    p = nodes[tri[:, :3]]
    n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    into = np.einsum("ij,ij->i", n, nodes[tets[t, :4]].mean(1) - p.mean(1)) > 0
    tri = tri.copy()
    tri[into] = tri[into][:, [0, 2, 1, 5, 4, 3]]
    return tri, two, t, np.where(two, el[np.minimum(i + 1, len(k) - 1)], t), no[i]


def _shape_tet(L):
    """Shape functions of the ten nodes (gmsh's order) and their derivatives to L1, L2, L3 with L0 = 1 - L1 - L2 - L3, at barycentric points (Q, 4)."""
    L = np.atleast_2d(L)
    N = np.concatenate([L * (2 * L - 1), np.stack([4 * L[:, a] * L[:, b] for a, b in EDGES], 1)], 1)
    d = np.zeros((len(L), 10, 4))
    for i in range(4):
        d[:, i, i] = 4 * L[:, i] - 1
    for m, (a, b) in enumerate(EDGES):
        d[:, 4 + m, a], d[:, 4 + m, b] = 4 * L[:, b], 4 * L[:, a]
    return N, d[:, :, 1:] - d[:, :, :1]


GA, GB = 0.5854101966249685, 0.1381966011250105
GAUSS4 = np.full((4, 4), GB) + np.eye(4) * (GA - GB)            # CalculiX's points of a C3D10: point k lies next to corner k


def _worst_jacobian(X):
    """Smallest Jacobian over the straight element's, at the corners and the points where CalculiX looks."""
    _, dN = _shape_tet(np.vstack([GAUSS4, np.eye(4)]))
    J = np.einsum("tai,qaj->tqij", X, dN)
    straight = np.linalg.det(np.stack([X[:, i] - X[:, 0] for i in (1, 2, 3)], 2))
    return np.linalg.det(J).min(1) / np.maximum(straight, 1e-30)


# ------------------------------------------------------------------ picking faces
@dataclass
class Patch:
    """Faces that somebody picked. `box` keeps only what lies inside it."""
    name: str
    tris: np.ndarray
    boxes: list                                                 # one (lo, hi) or None for each triangle, by index in `kinds`
    kinds: np.ndarray
    about: str = ""
    round_: dict | None = None                                  # the cylinder, when it is just one

    def nodes(self, m: Mesh) -> np.ndarray:
        out = []
        for k, b in enumerate(self.boxes):
            n = np.unique(m.tri[self.tris[self.kinds == k]])
            if b is not None:
                n = n[_inside(m.nodes[n], b)]
            out.append(n)
        return np.unique(np.concatenate(out)) if out else np.zeros(0, int)


def _inside(x, box):
    return ((x >= box[0]) & (x <= box[1])).all(-1)


WAYS = ('"top", "bottom", "+x", "-x", "+y", "-y" (the outermost flat face that looks that way), (x, y, z) (the face nearest to a point), {"hole": (x, y, z)}, {"shaft": (x, y, z)}, '
        '{"box": ((x0, y0, z0), (x1, y1, z1))}, {"facing": (0, 1, 1)}, {"part": "name"}, "all", or a list of these')


def faces_of(m: Mesh) -> list[dict]:
    """The faces of the solid in words, for messages."""
    out = []
    for t in np.unique(m.tag[~m.inner]):
        i = np.flatnonzero(m.tag == t)
        a = float(m.area[i].sum())
        c = (m.mid[i] * m.area[i, None]).sum(0) / max(a, 1e-30)
        n = (m.n[i] * m.area[i, None]).sum(0) / max(a, 1e-30)
        flat = bool((m.n[i] @ (n / max(np.linalg.norm(n), 1e-12)) > math.cos(math.radians(0.6))).all())
        rd = m.round_.get(int(t))
        out.append(dict(tag=int(t), area=a, centre=c, n=n / np.linalg.norm(n) if flat else None, flat=flat, round=rd, body=int(m.body[m.tet_of[i[0]]]),
                        hollow=bool(rd and np.mean(np.einsum("ij,ij->i", m.n[i], m.mid[i] - np.array(rd["point"]) - np.outer((m.mid[i] - rd["point"]) @ rd["axis"], rd["axis"]))) < 0)))
    return out


def say_xyz(p) -> str:
    return "(" + ", ".join(f"{float(x) + 0.0:.4g}" if abs(x) > 1e-6 else "0" for x in p) + ")"


def _word(f: dict) -> str:
    kind = f"flat, looks to {say_xyz(np.round(f['n'], 3))}" if f["flat"] else (f"{'hole' if f['hollow'] else 'round'} of {2 * f['round']['r']:.4g} mm" if f["round"] else "curved")
    return f"{kind}, centre {say_xyz(f['centre'])}, {f['area']:.4g} mm2"


def list_faces(m: Mesh, only=lambda f: True) -> str:
    f = sorted((f for f in faces_of(m) if only(f)), key=lambda f: -f["area"])
    return "; ".join(_word(x) for x in f[:10]) + (f"; and {len(f) - 10} smaller ones" if len(f) > 10 else "")


def rounds(m: Mesh) -> list[dict]:
    """Holes and shafts: cylindrical faces with the same axis and radius that touch each other count as one."""
    fs = [f for f in faces_of(m) if f["round"]]
    own = {f["tag"]: set(np.unique(m.tri[m.tag == f["tag"]])) for f in fs}
    groups: list[dict] = []
    for f in fs:
        ax, p, r = np.array(f["round"]["axis"]), np.array(f["round"]["point"]), f["round"]["r"]
        hit = [g for g in groups if g["hollow"] == f["hollow"] and abs(g["r"] - r) < 1e-3 * r + 1e-4 and abs(abs(g["axis"] @ ax) - 1) < 1e-6
               and np.linalg.norm(np.cross(p - g["point"], g["axis"])) < 1e-3 * r + 1e-4 and any(own[f["tag"]] & own[t] for t in g["tags"])]
        g = dict(tags=[f["tag"]], axis=ax, point=p, r=r, hollow=f["hollow"], arc=f["round"]["arc"], body=f["body"])
        for o in hit:
            g["tags"] += o["tags"]
            g["arc"] += o["arc"]
            groups.remove(o)
        groups.append(g)
    for g in groups:
        s = (m.nodes[np.unique(m.tri[np.isin(m.tag, g["tags"])])] - g["point"]) @ g["axis"]
        g["from"], g["to"] = float(s.min()), float(s.max())
        g["centre"] = g["point"] + g["axis"] * (g["from"] + g["to"]) / 2
    return groups


def pick(m: Mesh, sel, name: str) -> Patch:
    """The faces that a selector means, with an error that says how to put it right when it means none or two."""
    if isinstance(sel, (list, tuple)) and not is_point(sel):
        if not sel:
            raise ToolProblem(f"{name}: an empty list picks no face. Use {WAYS}")
        got = [pick(m, s, name) for s in sel]
        tris, boxes, kinds = [], [], []
        for g in got:
            for k, b in enumerate(g.boxes):
                t = np.setdiff1d(g.tris[g.kinds == k], np.concatenate(tris) if tris else [])
                tris.append(t); kinds.append(np.full(len(t), len(boxes))); boxes.append(b)
        return Patch(name, np.concatenate(tris), boxes, np.concatenate(kinds), " + ".join(g.about for g in got), got[0].round_ if len(got) == 1 else None)
    d = dict(sel) if isinstance(sel, dict) else {"facing": sel} if isinstance(sel, str) and sel != "all" else {"at": sel} if is_point(sel) else {} if isinstance(sel, str) and sel == "all" else None
    if d is None:
        raise ToolProblem(f"{name}: cannot pick a face with {sel!r}. Use {WAYS}")
    ok, who = ~m.inner, ""
    if "part" in d:
        if d["part"] not in m.names:
            raise ToolProblem(f"{name}: there is no part '{d['part']}'. There is {', '.join(m.names)}")
        ok = ok & (m.body[m.tet_of] == m.names.index(d["part"]))
        who = f"of '{d['part']}' "
        if not ok.any():
            raise ToolProblem(f"{name}: '{d['part']}' has no face on the outside")
    ways = [k for k in ("at", "facing", "hole", "shaft", "box") if k in d]
    odd = [k for k in d if k not in ("at", "facing", "hole", "shaft", "box", "part", "d")]
    if len(ways) > 1 or odd or (isinstance(sel, dict) and not ways and "part" not in d):
        raise ToolProblem(f"{name}: cannot pick a face with {sel!r}. Use {WAYS}")
    way = ways[0] if ways else "all"

    def patch(mask, about, box=None, rd=None):
        i = np.flatnonzero(mask)
        return Patch(name, i, [box], np.zeros(len(i), int), about, rd)

    fs = {f["tag"]: f for f in faces_of(m) if ok[m.tag == f["tag"]].any()}
    if way == "all":
        return patch(ok, f"the whole outside {who}".strip() + f", {m.area[ok].sum():.4g} mm2")
    if way == "facing":
        want = direction(d["facing"], name)
        hit = [f for f in fs.values() if f["flat"] and f["n"] @ want > math.cos(math.radians(2))]
        if not hit:
            raise ToolProblem(f"{name}: no flat face {who}looks to {d['facing'] if isinstance(d['facing'], str) else say_xyz(want)}. Use a point, a hole or a box instead. The faces are: {list_faces(m, lambda f: f['tag'] in fs)}")
        far = max(f["centre"] @ want for f in hit)
        hit = [f for f in hit if f["centre"] @ want > far - 1e-4 * m.size - 1e-3]
        mask = ok & np.isin(m.tag, [f["tag"] for f in hit])
        beyond = float((m.nodes[np.unique(m.tri[ok])] @ want).max()) - far
        about = "; ".join(_word(f) for f in hit[:4])
        if beyond > 1e-3 * m.size + 1e-3:
            about += f" (the part goes {beyond:.3g} mm further that way without a flat face)"
        return patch(mask, about)
    if way == "at":
        p = vector(d["at"], name)
        i = np.flatnonzero(ok)
        dist = _distance(m, i, p)
        by = sorted(((float(dist[m.tag[i] == t].min()), t) for t in fs), key=lambda x: x[0])
        group = next((g["tags"] for g in rounds(m) if by[0][1] in g["tags"]), [by[0][1]])
        rest = [x for x in by if x[1] not in group]
        if rest and rest[0][0] - by[0][0] < 1e-4 * m.size + 1e-3:
            near = [fs[t] for s, t in by if s - by[0][0] < 1e-4 * m.size + 1e-3][:4]
            raise ToolProblem(f"{name}: the point {say_xyz(p)} is as near to one face as to another. Move it onto the middle of the face you mean, or use {{\"hole\": ...}} for the wall of a hole. The candidates are: {'; '.join(_word(f) for f in near)}")
        about = _word(fs[by[0][1]]) + (f" ({by[0][0]:.3g} mm from the point)" if by[0][0] > 0.02 * m.size else "")
        rd = next((g for g in rounds(m) if by[0][1] in g["tags"]), None)
        return patch(ok & np.isin(m.tag, group), about, rd=rd)
    if way in ("hole", "shaft"):
        p = vector(d[way], name)
        all_ = [g for g in rounds(m) if g["hollow"] == (way == "hole") and g["tags"][0] in fs and g["arc"] > math.radians(165)]
        some = [g for g in all_ if "d" not in d or abs(2 * g["r"] - float(d["d"])) < 0.02 * float(d["d"]) + 0.02]
        words = "; ".join(f"{2 * g['r']:.4g} mm at {say_xyz(g['centre'])} along {say_xyz(np.round(g['axis'], 3))}" for g in all_[:12])
        if not some:
            raise ToolProblem(f"{name}: there is no round {way}{' of %g mm' % float(d['d']) if 'd' in d else ''} {who}. " + (f"There is {words}" if all_ else "Slots and square openings are picked with points or a box"))

        def gap(g):
            s = (p - g["point"]) @ g["axis"]
            rho = np.linalg.norm(p - g["point"] - s * g["axis"])
            return math.hypot(max(g["from"] - s, s - g["to"], 0), max(rho - g["r"], 0))
        some.sort(key=gap)
        if len(some) > 1 and gap(some[1]) - gap(some[0]) < 1e-4 * m.size + 1e-3:
            raise ToolProblem(f"{name}: two {way}s are equally near to {say_xyz(p)}. Move the point into the one you mean, or add \"d\", its diameter in mm. There is {words}")
        g = some[0]
        return patch(ok & np.isin(m.tag, g["tags"]), f"{way} of {2 * g['r']:.4g} mm at {say_xyz(g['centre'])} along {say_xyz(np.round(g['axis'], 3))}, {g['to'] - g['from']:.4g} mm long", rd=g)
    try:
        lo, hi = (vector(x, name) for x in d["box"])
    except (TypeError, ValueError):
        raise ToolProblem(f"{name}: a box is two corners, ((x0, y0, z0), (x1, y1, z1)), got {d['box']!r}") from None
    lo, hi = np.minimum(lo, hi) - 1e-4 * m.size, np.maximum(lo, hi) + 1e-4 * m.size
    q = m.nodes[m.tri]
    mask = ok & (q.max(1) >= lo).all(1) & (q.min(1) <= hi).all(1)
    p = patch(mask, "", (lo, hi))
    a = float(spread(m, p, None)[2]) if mask.any() else 0.0
    if a <= 0:
        x = m.nodes[np.unique(m.tri[ok])]
        raise ToolProblem(f"{name}: the box {say_xyz(lo)} to {say_xyz(hi)} holds nothing of the surface. The part reaches from {say_xyz(x.min(0))} to {say_xyz(x.max(0))}")
    p.about = f"{a:.4g} mm2 of the surface inside the box"
    return p


def _distance(m: Mesh, i, p) -> np.ndarray:
    """Distance of a point to each of the triangles i, taken as four flat ones."""
    import trimesh
    t = m.tri[i]
    sub = m.nodes[np.concatenate([t[:, [0, 3, 5]], t[:, [3, 1, 4]], t[:, [5, 4, 2]], t[:, [3, 4, 5]]])]
    c = trimesh.triangles.closest_point(sub, np.tile(p, (len(sub), 1)))
    return np.linalg.norm(c - p, axis=1).reshape(4, -1).min(0)


# ------------------------------------------------------------------ spreading loads
_a, _b = 0.445948490915965, 0.091576213509771
_SIX = np.array([(_a, _a), (1 - 2 * _a, _a), (_a, 1 - 2 * _a), (_b, _b), (1 - 2 * _b, _b), (_b, 1 - 2 * _b)])
_SIX_W = np.array([0.223381589678011] * 3 + [0.109951743655322] * 3) / 2


def _shape_tri(x, e):
    """Shape functions (Q, 6) and derivatives (Q, 6, 2) of the six-node triangle."""
    L = np.stack([1 - x - e, x, e], 1)
    N = np.column_stack([L * (2 * L - 1), 4 * L[:, 0] * L[:, 1], 4 * L[:, 1] * L[:, 2], 4 * L[:, 2] * L[:, 0]])
    d = np.zeros((len(x), 6, 3))
    for k in range(3):
        d[:, k, k] = 4 * L[:, k] - 1
    for k, (a, b) in enumerate(((0, 1), (1, 2), (2, 0))):
        d[:, 3 + k, a], d[:, 3 + k, b] = 4 * L[:, b], 4 * L[:, a]
    return N, d @ np.array([[-1, -1], [1, 0], [0, 1]], float)


def _rule(n: int):
    """The six-point rule on n x n smaller triangles: shape functions (Q, 6), derivatives (Q, 6, 2), weights."""
    pts, w = [], []
    for i in range(n):
        for j in range(n - i):
            pts.append((np.array([i, j]) + _SIX) / n); w.append(_SIX_W / n ** 2)
            if j < n - i - 1:
                pts.append((np.array([i + 1, j + 1]) - _SIX) / n); w.append(_SIX_W / n ** 2)
    return *_shape_tri(*np.vstack(pts).T), np.concatenate(w)


_RULES = {1: _rule(1), 4: _rule(4)}


def points_of(m: Mesh, p: Patch):
    """Integration points of a patch: [(triangles (K, 6), N (Q, 6), x (K, Q, 3), outward normals (K, Q, 3), dA (K, Q))]."""
    out = []
    for k, box in enumerate(p.boxes):
        t = m.tri[p.tris[p.kinds == k]]
        if not len(t):
            continue
        N, dN, w = _RULES[1 if box is None else 4]
        X = m.nodes[t]
        J = np.einsum("kai,qaj->kqij", X, dN)
        c = np.cross(J[..., 0], J[..., 1])
        dA = np.linalg.norm(c, axis=-1)
        n = c / np.maximum(dA, 1e-30)[..., None]
        x = np.einsum("qa,kai->kqi", N, X)
        dA = dA * w
        if box is not None:
            dA = dA * _inside(x, box)
        out.append((t, N, x, n, dA))
    return out


def spread(m: Mesh, p: Patch, traction) -> tuple[np.ndarray, np.ndarray, float]:
    """Loads at the nodes from traction(x, n) -> N/mm2. Returns (nodal forces (N, 3), their sum, the area)."""
    F, tot, area = np.zeros((len(m.nodes), 3)), np.zeros(3), 0.0
    for t, N, x, n, dA in points_of(m, p):
        area += float(dA.sum())
        if traction is None:
            continue
        f = traction(x, n) * dA[..., None]
        tot += f.sum((0, 1))
        np.add.at(F, t, np.einsum("qa,kqi->kai", N, f))
    return F, tot, area


def side_normals(m: Mesh) -> np.ndarray:
    """(K, 3, 3) outward normals at the middle of the three sides of each surface triangle, on the curved triangle."""
    _, dN = _shape_tri(np.array([0.5, 0.5, 0.0]), np.array([0.0, 0.5, 0.5]))
    J = np.einsum("kai,qaj->kqij", m.nodes[m.tri], dN)
    c = np.cross(J[..., 0], J[..., 1])
    return c / np.maximum(np.linalg.norm(c, axis=-1), 1e-30)[..., None]


def centre_of(m: Mesh, p: Patch) -> tuple[np.ndarray, float]:
    a, s = 0.0, np.zeros(3)
    for _, _, x, _, dA in points_of(m, p):
        a += float(dA.sum()); s += (x * dA[..., None]).sum((0, 1))
    return s / max(a, 1e-30), a


def force_on(m: Mesh, p: Patch, force, moment, through) -> np.ndarray:
    """A force and a moment as a traction that changes linearly over the patch: the same push and the same turn as the real one, without making the face rigid."""
    c, A = centre_of(m, p)
    M = np.asarray(moment, float) + (np.cross(np.asarray(through) - c, force) if through is not None else 0)
    a, b = np.asarray(force, float) / A, np.zeros(3)
    if np.abs(M).max() > 0:
        I = np.zeros((3, 3))
        for _, _, x, _, dA in points_of(m, p):
            r = x - c
            I += np.einsum("kq,kqi,kqi->", dA, r, r) * np.eye(3) - np.einsum("kq,kqi,kqj->ij", dA, r, r)
        b = np.linalg.lstsq(I, M, rcond=1e-9)[0]
        if np.linalg.norm(I @ b - M) > 1e-6 * np.linalg.norm(M):
            raise ToolProblem(f"{p.name}: the face is too narrow to take that moment")
    return spread(m, p, lambda x, n: a + np.cross(b, x - c))[0]


def body_force(m: Mesh, f) -> np.ndarray:
    """Loads at the nodes from f(x, element) -> N/mm3 in the volume."""
    N, dN = _shape_tet(GAUSS4)
    X = m.nodes[m.tets]
    dV = np.abs(np.linalg.det(np.einsum("tai,qaj->tqij", X, dN))) / 24
    x = np.einsum("qa,tai->tqi", N, X)
    F = np.zeros((len(m.nodes), 3))
    np.add.at(F, m.tets, np.einsum("qa,tqi->tai", N, f(x, np.arange(len(m.tets))) * dV[..., None]))
    return F


# ------------------------------------------------------------------ CalculiX
def ccx_version() -> str:
    from . import first_version
    a, b = first_version(["ccx", "-v"]), package_version("gmsh")
    return f"{b} + {a}" if a and b else ""


INSTALL = "apt install calculix-ccx libglu1-mesa && uv add gmsh"


def write_mesh(fh, m: Mesh, kind: str, extra_nodes=()) -> None:
    fh.write("*NODE,NSET=NALL\n")
    np.savetxt(fh, np.column_stack([np.arange(1, len(m.nodes) + 1), m.nodes]), fmt="%d,%.12g,%.12g,%.12g")
    if len(extra_nodes):
        fh.write("*NODE\n" + "".join(f"{n},0,0,0\n" for n in extra_nodes))
    for b in range(len(m.names)):
        i = np.flatnonzero(m.body == b)
        if len(i):
            fh.write(f"*ELEMENT,TYPE={kind},ELSET=B{b}\n")
            np.savetxt(fh, np.column_stack([i + 1, m.tets[i][:, CCX_ORDER] + 1]), fmt="%d", delimiter=",")


def node_set(fh, name: str, ids) -> None:
    fh.write(f"*NSET,NSET={name}\n")
    ids = np.asarray(ids) + 1
    for i in range(0, len(ids), 12):
        fh.write(",".join(map(str, ids[i:i + 12])) + ",\n")


def ccx(work: Path, job: str, timeout: float = 600) -> dict[str, list]:
    """Run job.inp and read job.dat: {"displacements": [(time, rows)], "stresses": ..., ...}, plus the whole text under "text".
    One thread: with several, the equation solver of CalculiX 2.21 has given a wrong answer now and then."""
    if not command("ccx"):
        raise ToolProblem(f"CalculiX is not installed. {INSTALL}")
    said = run(["ccx", "-i", job], work, timeout=timeout, env={"OMP_NUM_THREADS": "1", "CCX_NPROC_EQUATION_SOLVER": "1", "NUMBER_OF_CPUS": "1"}, ok_codes=None)
    if "*ERROR" in said or "Job finished" not in said:
        i = said.find("*ERROR")
        raise ToolProblem("CalculiX stopped: " + (said[i:i + 500] if i >= 0 else said[-400:]).strip())
    txt = (work / f"{job}.dat").read_text(errors="replace") if (work / f"{job}.dat").is_file() else ""
    for x in ("12d", "cvg", "sta", "frd", "dat", "eig", "stm"):
        (work / f"{job}.{x}").unlink(missing_ok=True)
    (work / "spooles.out").unlink(missing_ok=True)
    out: dict[str, list] = {"text": txt}
    for head, t, rows in re.findall(r"^ ([a-z][^\n]*?) for set \w+ and time\s+(\S+)\n\s*\n((?:[ \t]+[-\d][^\n]*\n?)*)", txt, re.M):
        rows = re.sub(r"(\d)([+-]\d{3})\b", r"\1E\2", rows)                                                # Fortran drops the E of 1.0E-100
        n = len(rows.split("\n", 1)[0].split())
        out.setdefault(head.split(" (")[0].strip(), []).append((float(t), np.array(rows.split(), float).reshape(-1, n)))
    return out


# ------------------------------------------------------------------ numbers at the nodes
class Nodal:
    """Values at the nodes of each body on its own, so that a jump between two materials stays a jump."""

    def __init__(self, m: Mesh):
        self.m = m
        key = m.tets.astype(np.int64) * len(m.names) + m.body[:, None]
        u, inv = np.unique(key, return_inverse=True)
        self.of = inv.reshape(m.tets.shape)                                                                # (T, 10) into the arrays below
        self.node, self.body = (u // len(m.names)).astype(int), (u % len(m.names)).astype(int)

    def mean(self, corner: np.ndarray) -> np.ndarray:
        """(T, 4, k) values at the corners of each element -> means at the nodes, weighted by volume; mid-side nodes take the mean of their two corners."""
        k = corner.shape[2]
        s, w = np.zeros((len(self.node), k)), np.zeros(len(self.node))
        v = np.abs(self.m.vol)
        np.add.at(s, self.of[:, :4], corner * v[:, None, None])
        np.add.at(w, self.of[:, :4], np.repeat(v[:, None], 4, 1))
        got = w > 0
        s[got] /= w[got, None]
        for e, (a, b) in enumerate(EDGES):
            s[self.of[:, 4 + e]] = (s[self.of[:, a]] + s[self.of[:, b]]) / 2
        return s

    def tri(self, i) -> np.ndarray:
        """The surface triangles i, as indices into the nodal arrays."""
        N = len(self.m.names)
        key = self.node.astype(np.int64) * N + self.body
        return np.searchsorted(key, self.m.tri[i].astype(np.int64) * N + self.m.body[self.m.tet_of[i]][:, None])


def to_corners(ip: np.ndarray) -> np.ndarray:
    """(T, 4, k) at CalculiX's integration points -> at the corners, by the straight line through them."""
    return (ip - GB * ip.sum(1, keepdims=True)) / (GA - GB)


def element_size(m: Mesh) -> np.ndarray:
    p = m.nodes[m.tets[:, :4]]
    return np.mean([np.linalg.norm(p[:, a] - p[:, b], axis=1) for a, b in EDGES], axis=0)


def finer(m: Mesh, err: np.ndarray, least: np.ndarray, tets: int, wanted: float = 0.02, all_: float = 0.8) -> tuple:
    """Element sizes for the next mesh: `all_` times the present ones everywhere, smaller where the error `err` (as a fraction of the answer) is more than wanted, never under `least`,
    and scaled so that about `tets` elements come out."""
    h = element_size(m)
    new = h * np.clip((wanted / np.maximum(err, 1e-9)) ** 0.5, 0.22, all_)
    new = np.maximum(new, np.minimum(least, h * all_))
    grow = (((h / new) ** 3).sum() / tets) ** (1 / 3)
    if grow > 1:
        new = new * grow
    s = np.full(len(m.nodes), np.inf)
    np.minimum.at(s, m.tets[:, :4], new[:, None])
    return m.nodes[m.tets[:, :4]], s[m.tets[:, :4]]


class Finder:
    """Where a point lies in the mesh: for values at a point and along a line."""

    def __init__(self, m: Mesh):
        from scipy.spatial import cKDTree
        self.m, self.tree = m, cKDTree(m.nodes[m.tets[:, :4]].mean(1))
        p = m.nodes[m.tets[:, :4]]
        self.inv = np.linalg.inv(np.stack([p[:, i] - p[:, 0] for i in (1, 2, 3)], 2))

    def weights(self, x):
        """(element, shape functions of its ten nodes), or None outside the part."""
        _, c = self.tree.query(x, min(60, len(self.m.tets)))
        c = np.atleast_1d(c)
        L = np.einsum("tij,tj->ti", self.inv[c], x - self.m.nodes[self.m.tets[c, 0]])
        L = np.column_stack([1 - L.sum(1), L])
        k = int(L.min(1).argmax())
        if L[k].min() < -0.03:
            return None
        l = np.clip(L[k], 0, 1)
        return int(c[k]), _shape_tet(l / l.sum())[0][0]


def along(line, n: int = 61) -> tuple[np.ndarray, np.ndarray]:
    a, b = (vector(p, "line") for p in line)
    s = np.linspace(0, 1, n)
    if np.linalg.norm(b - a) < 1e-9:
        raise ToolProblem("line needs two different points")
    return s * np.linalg.norm(b - a), a + s[:, None] * (b - a)


# ------------------------------------------------------------------ files
def write_glb(path: Path, m: Mesh, nod: Nodal, value: np.ndarray, lo: float, hi: float, colours: str = "turbo") -> Path:
    """The surface with a colour at every node: blue is lo, red is hi and above. Millimetres, z up, like every model of a design."""
    import trimesh
    from matplotlib import colormaps
    t = nod.tri(np.flatnonzero(~m.inner))
    sub = np.concatenate([t[:, [0, 3, 5]], t[:, [3, 1, 4]], t[:, [5, 4, 2]], t[:, [3, 4, 5]]])
    used, inv = np.unique(sub, return_inverse=True)
    c = (colormaps[colours](np.clip((value[used] - lo) / max(hi - lo, 1e-12), 0, 1)) * 255).astype(np.uint8)
    trimesh.Trimesh(m.nodes[nod.node[used]], inv.reshape(-1, 3), vertex_colors=c, process=False).export(path)
    return path


def write_vtu(path: Path, m: Mesh, nod: Nodal, data: dict[str, np.ndarray]) -> Path:
    """The whole mesh with its results, for ParaView."""
    import meshio
    meshio.Mesh(m.nodes[nod.node].astype(np.float32), [("tetra10", nod.of[:, CCX_ORDER].astype(np.int32))], point_data={k: np.asarray(v, np.float32) for k, v in data.items()},
                cell_data={"part": [m.body.astype(np.int32)]}).write(path, file_format="vtu", compression="zlib")
    return path


def neighbours(m: Mesh, parts: list[Body]) -> np.ndarray:
    """For each node the number of the lump it belongs to: parts that do not touch are separate lumps."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    t = m.tets
    i, j = np.repeat(t[:, 0], 9), t[:, 1:].ravel()
    return connected_components(coo_matrix((np.ones(len(i)), (i, j)), shape=(len(m.nodes),) * 2), directed=False)[1]


if __name__ == "__main__":
    t0 = time.time()
    _mesher(json.loads(Path(sys.argv[1]).read_text()))
    print(f"meshed in {time.time() - t0:.2f} s")
