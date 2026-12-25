"""Parallel, cached part build.

Each part is built once per set of dimensions it actually read (the geometry dictionary records reads), so moving the USB hole rebuilds
the rear cap and nothing else. Workers come from one fork server that has already imported the CAD kernel.
"""
from __future__ import annotations
import hashlib, json, multiprocessing as mp, os, shutil, sys, threading, time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import numpy as np
from knuckle.engine import CACHE

HERE = Path(__file__).resolve().parent
STORE = CACHE.parent / "mech-parts"
SRC = ("shapes.py", "profiles.py", "hardware.py", "meshes.py", "build.py")
_START = threading.Lock()
TOOTHED = {"sun", "planet", "ring_rear", "ring_front", "ring", "disc", "sensor_gear", "pinion"}


def src_hash():
    h = hashlib.sha256()
    for s in SRC:
        h.update((HERE / s).read_bytes())
    return h.hexdigest()[:12]


def canon(v):
    return json.loads(json.dumps(v, default=float))


def init_worker():
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    import build123d  # noqa: F401
    from nanocct.OSD import OSD_ThreadPool
    OSD_ThreadPool.DefaultPool_s().Init(1)                          # many small workers instead of one that grabs every core


def _ready(hold=0.0):
    time.sleep(hold)
    return os.getpid()


def pool(workers=6):
    """Worker processes with the CAD kernel loaded.

    New processes normally import the caller's __main__ again. A script that calls the engine without an `if __name__ == "__main__"` guard would then run
    itself once per worker, so __main__ is hidden while the workers start.
    """
    ctx = mp.get_context("forkserver")
    ctx.set_forkserver_preload(["build123d", "knuckle.recipes.joint.mech.shapes", "knuckle.kit.mesh", "manifold3d", "shapely.geometry"])
    ex = ProcessPoolExecutor(workers, mp_context=ctx, initializer=init_worker)
    main = sys.modules.get("__main__"); keep = {k: getattr(main, k) for k in ("__spec__", "__file__") if hasattr(main, k)}
    with _START:
        try:
            main.__spec__ = None
            if "__file__" in keep:
                del main.__file__
            for _ in range(workers):                                # workers start on demand, one per waiting task: keep them all waiting
                ex.submit(_ready, 0.3)
        finally:
            for k, v in keep.items():
                setattr(main, k, v)
    return ex


def shade(shape, tol, ang):
    """Per-face triangulation with exact surface normals: (pos, normal, faces)."""
    from build123d.topology.shape_core import BRep_Tool, TopLoc_Location, BRepMesh_IncrementalMesh, BRepTools, TopAbs_Orientation
    from nanocct.BRepLib import BRepLib_ToolTriangulatedShape
    BRepTools.Clean_s(shape.wrapped)
    BRepMesh_IncrementalMesh(shape.wrapped, tol, False, ang, False)
    P, N, F, n0 = [], [], [], 0
    for f in shape.faces():
        loc = TopLoc_Location(); tri = BRep_Tool.Triangulation_s(f.wrapped, loc)
        if tri is None:
            continue
        BRepLib_ToolTriangulatedShape.ComputeNormals_s(f.wrapped, tri)
        p = np.array(tri.InternalNodes(), float).reshape(-1, 3); n = np.array(tri.InternalNormals(), float).reshape(-1, 3); t = np.array(tri.InternalTriangles(), np.int64) - 1
        tr = loc.Transformation()
        M = np.array([[tr.Value(i, j) for j in range(1, 5)] for i in range(1, 4)])
        p = p @ M[:, :3].T + M[:, 3]; n = n @ M[:, :3].T
        if f.wrapped.Orientation() == TopAbs_Orientation.TopAbs_REVERSED:
            t = t[:, [0, 2, 1]]
        g = np.cross(p[t[:, 1]] - p[t[:, 0]], p[t[:, 2]] - p[t[:, 0]])          # make the normals agree with the winding
        if np.einsum("ij,ij->", g, n[t].mean(1)) < 0:
            n = -n
        P.append(p); N.append(n); F.append(t + n0); n0 += len(p)
    return np.vstack(P), np.vstack(N), np.vstack(F)


def _find(name, g, folder):
    if folder.is_dir():
        for m in folder.glob("*/meta.json"):
            try:
                d = json.loads(m.read_text())
            except (OSError, ValueError):
                continue
            if all(k in g and canon(g[k]) == v for k, v in d["deps"].items()):
                return m.parent, d
    return None


def build_part(name, g, module=None, step=True):
    """Build (or fetch) one part. Returns (folder, meta). Files: mesh.npz (fine, watertight), view.npz (coarse with normals), part.brep, part.step."""
    from .spec import G
    from . import shapes
    from knuckle.kit import mesh as meshes
    from build123d import Compound, export_brep, export_step
    g = G(g)
    key = name if module is None else f"module-{module['library_id']}"
    base = STORE / f"{key}-{src_hash()}"
    if module is not None:
        g = G(module["data"], h_off=module["h_off"])
    hit = _find(key, g, base)
    if hit:
        return str(hit[0]), hit[1], True
    t0 = time.time()
    if module is not None:
        res = shapes.module_solids(module["data"], module["h_off"]); reads = {k: canon(v) for k, v in g.items()}
    else:
        g.reads = set(); res = shapes.BUILDERS[name](g); reads = {k: canon(g[k]) for k in g.reads}
    kid = hashlib.sha256(json.dumps(reads, sort_keys=True).encode()).hexdigest()[:12]
    tmp = base / f".{kid}.{os.getpid()}"; tmp.mkdir(parents=True, exist_ok=True)
    fine = (0.008, 0.35) if name in TOOTHED else (0.02, 0.25)
    # The 3D view gets a coarser mesh with exact normals. Coarsest where it does not show: tooth flanks (many small, nearly flat faces), threads and knurls.
    small = module is None and name.split("_")[0] in ("screws", "inserts", "standoffs", "sensor", "planet", "rollers", "output", "motor", "roller") and name not in TOOTHED | {"planet_carrier", "planet_carrier_rear", "motor_bell", "motor_stator"}
    look = (0.05, 1.2) if name in TOOTHED else (0.05, 0.85) if small else (0.035, 0.42)
    arr, view, vol, valid, ns, cols = {}, {}, 0.0, True, 0, []
    for i, (s, col) in enumerate(res):
        valid &= bool(s.is_valid); vol += s.volume; ns += len(s.solids()); cols.append(col)
        pv = shade(s, *look); view.update({f"p{i}": pv[0].astype(np.float32), f"n{i}": pv[1].astype(np.float32), f"f{i}": pv[2].astype(np.int32)})
        v, _, f = shade(s, *fine); v, f = meshes.weld(v, f); arr[f"v{i}"], arr[f"f{i}"] = v, f.astype(np.int32)
        if name in ("ring_rear", "ring_front", "sensor_gear", "pinion"):                         # mostly hidden teeth: half the triangles, at most 0.03 mm off
            pv = meshes.light(v, f, 0.03); view.update({f"p{i}": pv[0].astype(np.float32), f"n{i}": pv[1].astype(np.float32), f"f{i}": pv[2].astype(np.int32)})
    shape = res[0][0] if len(res) == 1 else Compound(children=[q for s, _ in res for q in s.solids()])
    np.savez(tmp / "mesh.npz", **arr); np.savez(tmp / "view.npz", **view)
    export_brep(shape, str(tmp / "part.brep"), triangulation=False)
    if step:
        export_step(shape, str(tmp / "part.step")); fixed_time(tmp / "part.step")
    import manifold3d as m3
    for i in range(len(res)):
        try:
            closed = m3.Manifold(m3.Mesh64(vert_properties=np.ascontiguousarray(arr[f"v{i}"]), tri_verts=np.ascontiguousarray(arr[f"f{i}"]).astype(np.uint64))).status() == m3.Error.NoError
        except Exception:
            closed = False
        valid &= closed
    bb = shape.bounding_box()
    meta = dict(name=key, deps=reads, volume=vol, valid=valid, solids=ns, colours=cols, seconds=round(time.time() - t0, 3), bbox=[list(bb.min), list(bb.max)])
    (tmp / "meta.json").write_text(json.dumps(meta))
    dst = base / kid
    try:
        tmp.rename(dst)
    except OSError:
        shutil.rmtree(tmp, ignore_errors=True)                      # another worker was faster
    return str(dst), meta, False


def load_mesh(folder):
    """List of (vertices, faces) of the fine watertight mesh, one per colour."""
    d = np.load(Path(folder) / "mesh.npz")
    return [(d[f"v{i}"], d[f"f{i}"]) for i in range(len(d.files) // 2)]


def load_view(folder):
    d = np.load(Path(folder) / "view.npz")
    return [(d[f"p{i}"], d[f"n{i}"], d[f"f{i}"]) for i in range(len(d.files) // 3)]


def assembly_step(items, path):
    """items: [(id, brep folder, 4x4)]. One STEP file with named instances; repeated parts share geometry."""
    from build123d import Compound, Location, Plane, Vector, import_brep, export_step
    base, kids = {}, []
    for pid, folder, M in items:
        if folder not in base:
            base[folder] = import_brep(str(Path(folder) / "part.brep"))
        M = np.array(M)
        pl = Plane(origin=tuple(M[:3, 3]), x_dir=tuple(M[:3, 0]), z_dir=tuple(M[:3, 2]))
        s = base[folder].moved(Location(pl)); s.label = pid; kids.append(s)
    c = Compound(label="knuckle", children=kids)
    export_step(c, str(path)); fixed_time(path)
    import re                                                       # OCC numbers the instances with a counter that lives as long as the worker process: number them afresh
    n = iter(range(1, 10 ** 6)); raw = Path(path).read_bytes()
    raw = re.sub(rb"NEXT_ASSEMBLY_USAGE_OCCURRENCE\('\d+',(.*?)\);", lambda m: b"NEXT_ASSEMBLY_USAGE_OCCURRENCE('%d',%s);" % (next(n), re.sub(rb"\n\s*", b"", m.group(1))), raw, flags=re.S)
    Path(path).write_bytes(raw)
    return len(raw)


def fixed_time(path):
    """Overwrite the time stamp in a STEP header, so that equal shapes give equal files and the stages after this one need not run again."""
    import re
    with open(path, "r+b") as f:
        head = f.read(4096); m = re.search(rb"FILE_NAME\([^;]*?'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)", head)
        if m:
            f.seek(m.start(1)); f.write(b"2026-01-01T00:00:00")


def prune(keep=400):
    """Keep the store small: drop the oldest entries."""
    d = sorted(STORE.glob("*/*/meta.json"), key=lambda p: p.stat().st_mtime)
    for p in d[:-keep]:
        shutil.rmtree(p.parent, ignore_errors=True)
