"""Steady flow of air or liquid through a passage or around a body, with OpenFOAM: snappyHexMesh for the mesh, simpleFoam for the flow. Everything is solved on two meshes, the first one coarser."""
from __future__ import annotations

import functools
import math
import os
import re
import signal
import subprocess
import time
from pathlib import Path

import numpy as np

from . import Case, Tool, ToolProblem, command

SIDES = {f"{s}{a}": np.array([(1.0 if s == "+" else -1.0) * (a == b) for b in "xyz"]) for s in "+-" for a in "xyz"}
WORDS = {"top": "+z", "up": "+z", "bottom": "-z", "down": "-z", "x": "+x", "y": "+y", "z": "+z"}
ETC = ("/usr/share/openfoam", "/usr/lib/openfoam/openfoam2412", "/usr/lib/openfoam/openfoam2312", "/usr/lib/openfoam/openfoam2212")
STEPS = 0.62                                                   # the first mesh has cells this much of the second one's number per length


# ------------------------------------------------------------------ OpenFOAM
def _env() -> dict:
    home = os.environ.get("WM_PROJECT_DIR") or next((p for p in ETC if (Path(p) / "etc/controlDict").exists()), "")
    return {**os.environ, "WM_PROJECT_DIR": home, "OMP_NUM_THREADS": "1", "OMPI_ALLOW_RUN_AS_ROOT": "1", "OMPI_ALLOW_RUN_AS_ROOT_CONFIRM": "1", "OMPI_MCA_btl": "self,vader", "OMPI_MCA_rmaps_base_oversubscribe": "1",
            "OMPI_MCA_btl_vader_single_copy_mechanism": "none", "OMPI_MCA_hwloc_base_binding_policy": "none"}


def _version() -> str:
    if not all(command(x) for x in ("simpleFoam", "snappyHexMesh", "blockMesh", "topoSet")) or not _env()["WM_PROJECT_DIR"]:
        return ""
    r = subprocess.run([command("simpleFoam"), "-help"], capture_output=True, text=True, timeout=30, env=_env())
    m = re.search(r"\((\d{4})\)|v(\d{4})", r.stdout)
    return (m.group(1) or m.group(2)) if m else ""


def _foam(case: Path, *cmd: str, timeout: float = 300, ok: bool = True) -> str:
    """Run one OpenFOAM program in the case and return what it printed."""
    try:
        r = subprocess.run([command(cmd[0]) or cmd[0], *cmd[1:]], cwd=case, env=_env(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ToolProblem(f"{cmd[0]} did not finish in {timeout:.0f} s. A larger cell_mm makes it quicker") from None
    (case / f"log.{cmd[0]}").write_text(r.stdout)
    if ok and (r.returncode or "FOAM FATAL" in r.stdout):
        m = re.search(r"FOAM FATAL (?:IO )?ERROR.*?\n(.*?)(?:\n\s*From|\nFOAM|$)", r.stdout, re.S)
        raise ToolProblem(f"{cmd[0]} stopped: {(m.group(1) if m else r.stdout[-500:]).strip()[:600]}")
    return r.stdout


def _dict(x, deep: int = 0) -> str:
    """A Python dict in OpenFOAM's own notation. Strings go in as they are."""
    pad = "    " * deep
    if isinstance(x, dict):
        return "".join(f"{pad}{k}\n{pad}{{\n{_dict(v, deep + 1)}{pad}}}\n" if isinstance(v, dict) else f"{pad}{k} {_dict(v)};\n" for k, v in x.items())
    if isinstance(x, bool):
        return "true" if x else "false"
    if isinstance(x, (float, np.floating)):
        return f"{x:.9g}"
    if isinstance(x, (list, tuple, np.ndarray)):
        return "(" + " ".join(f"{{ {' '.join(_dict(v).split())} }}" if isinstance(v, dict) else _dict(v) for v in x) + ")"
    return str(x)


def _write(case: Path, name: str, body: dict | str, cls: str = "dictionary") -> None:
    p = case / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"FoamFile\n{{\n    version 2.0;\n    format ascii;\n    class {cls};\n    object {p.name};\n}}\n" + (body if isinstance(body, str) else _dict(body)))


# ------------------------------------------------------------------ the shape
class Surface:
    """Triangles of a solid in millimetres, and which face each one belongs to."""

    def __init__(self, solid, tol: float):
        fs = list(solid.faces())
        solid.mesh(tol, 0.2)
        V, F, own, n = [], [], [], 0
        for i, f in enumerate(fs):
            v, t = f.tessellate(tol, 0.2)
            if not t:
                continue
            V.append(np.array([(p.X, p.Y, p.Z) for p in v])); F.append(np.array(t) + n); own += [i] * len(t)
            n += len(v)
        v, f = np.vstack(V), np.vstack(F)
        _, first, inv = np.unique(np.round(v / 1e-5).astype(np.int64), axis=0, return_index=True, return_inverse=True)
        self.v, f = v[first], inv.reshape(-1)[f]
        good = (f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])
        self.f, self.own, self.faces = f[good], np.array(own)[good], fs
        a, b, c = (self.v[self.f[:, i]] for i in range(3))
        x = np.cross(b - a, c - a)
        self.area = np.linalg.norm(x, axis=1) / 2
        self.n = x / np.maximum(2 * self.area, 1e-30)[:, None]
        self.volume = abs(float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6))

    def stl(self, path: Path, keep: np.ndarray) -> None:
        t = self.v[self.f[keep]] / 1e3
        with path.open("w") as out:
            out.write(f"solid {path.stem}\n")
            for (a, b, c), n in zip(t, self.n[keep]):
                out.write("facet normal %.6g %.6g %.6g\nouter loop\n" % tuple(n) + "".join("vertex %.9g %.9g %.9g\n" % tuple(p) for p in (a, b, c)) + "endloop\nendfacet\n")
            out.write(f"endsolid {path.stem}\n")

    def edges(self, path: Path, patch: np.ndarray, angle: float = 25.0) -> None:
        """The sharp edges, and those between patches, for the mesh to snap to."""
        e = np.sort(np.vstack([self.f[:, [0, 1]], self.f[:, [1, 2]], self.f[:, [2, 0]]]), axis=1)
        t = np.tile(np.arange(len(self.f)), 3)
        order = np.lexsort((e[:, 1], e[:, 0]))
        e, t = e[order], t[order]
        two = np.flatnonzero((e[1:] == e[:-1]).all(1))
        sharp = (np.einsum("ij,ij->i", self.n[t[two]], self.n[t[two + 1]]) < math.cos(math.radians(angle))) | (patch[t[two]] != patch[t[two + 1]])
        E = e[two[sharp]]
        used, inv = np.unique(E, return_inverse=True)
        P = self.v[used] / 1e3
        text = f"{len(P)}\n(\n" + "\n".join("(%.9g %.9g %.9g)" % tuple(p) for p in P) + f"\n)\n{len(E)}\n(\n" + "\n".join(f"({a} {b})" for a, b in inv.reshape(-1, 2)) + "\n)\n"
        path.write_text(f"FoamFile\n{{\n    version 2.0;\n    format ascii;\n    class featureEdgeMesh;\n    location \"constant/triSurface\";\n    object {path.name};\n}}\n{text}")


def _solid(x, what: str):
    if hasattr(x, "part") and not hasattr(x, "wrapped"):                                     # a BuildPart
        x = x.part
    if isinstance(x, (str, Path)):
        from build123d import import_step
        x = import_step(str(x))
    if not hasattr(x, "solids") or not x.solids():
        raise ToolProblem(f"{what} has to be a build123d solid in mm, got {type(x).__name__}")
    s = x.solids()
    if len(s) > 1:
        raise ToolProblem(f"{what} is {len(s)} separate solids. Join them (a + b) so that they touch and become one")
    return s[0]


def _list_faces(faces) -> str:
    rows = []
    for f in sorted(faces, key=lambda f: -f.area)[:14]:
        c, n = f.center(), f.normal_at()
        flat = str(f.geom_type).endswith("PLANE")
        rows.append(f"({c.X:.4g}, {c.Y:.4g}, {c.Z:.4g}) {f.area:.4g} mm² " + (f"flat, facing ({n.X:.2g}, {n.Y:.2g}, {n.Z:.2g})" if flat else "curved"))
    return "; ".join(rows)


def _pick(faces, at, name: str) -> list[int]:
    """Numbers of the faces of the solid that an opening means."""
    if isinstance(at, str):
        w = WORDS.get(at, at)
        if w not in SIDES:
            raise ToolProblem(f"opening '{name}': '{at}' is not a side. Use +x, -x, +y, -y, +z, -z, a point (x, y, z) on the face, or a face of the solid")
        d, hits = SIDES[w], []
        for i, f in enumerate(faces):
            if str(f.geom_type).endswith("PLANE"):
                n, c = f.normal_at(), f.center()
                if n.X * d[0] + n.Y * d[1] + n.Z * d[2] > 0.999:
                    hits.append((c.X * d[0] + c.Y * d[1] + c.Z * d[2], i))
        if not hits:
            raise ToolProblem(f"opening '{name}': the solid has no flat face looking towards {w}. Its faces: {_list_faces(faces)}")
        top = max(h for h, _ in hits)
        return [i for h, i in hits if h > top - 1e-3]
    if hasattr(at, "wrapped"):
        out = [i for i, f in enumerate(faces) if f.is_same(at)]
        if not out:
            c = at.center()
            out = [i for i, f in enumerate(faces) if abs(f.area - at.area) < 1e-3 * at.area and (f.center() - c).length < 1e-2]
        if not out:
            raise ToolProblem(f"opening '{name}': that face is not a whole face of the solid. Its faces: {_list_faces(faces)}")
        return out
    if isinstance(at, (list, tuple)) and len(at) == 3 and all(isinstance(v, (int, float)) for v in at):
        from build123d import Vector, Vertex
        p = Vertex(*(float(v) for v in at))
        d = [f.distance_to(p) for f in faces]
        i = int(np.argmin(d))
        if d[i] > 0.05 * math.sqrt(faces[i].area) + 1e-3:
            raise ToolProblem(f"opening '{name}': the nearest face is {d[i]:.3g} mm away from {tuple(at)}. The faces of the solid: {_list_faces(faces)}")
        return [i]
    if isinstance(at, (list, tuple)) or hasattr(at, "__iter__"):
        return sorted({i for a in at for i in _pick(faces, a, name)})
    raise ToolProblem(f"opening '{name}': at is a side such as '-x', a point (x, y, z) on the face, a face of the solid, or a list of those")


def _inside_point(solid, seeds, h: float) -> np.ndarray:
    """A point well inside the solid that lies on no plane of cells."""
    from build123d import Vector
    rng = np.random.default_rng(1)
    b = solid.bounding_box()
    lo, hi = np.array([*b.min]), np.array([*b.max])
    tries = [*seeds, *(lo + (hi - lo) * rng.random((400, 3)))]
    best, room = None, -1.0
    shell = solid.shell() if len(solid.shells()) == 1 else solid.shells()[0]
    n = 0
    for p in tries:
        if solid.is_inside(Vector(*p), 1e-6):
            from build123d import Vertex
            d = shell.distance_to(Vertex(*p))
            if d > room:
                best, room = p, d
            n += 1
            if n > 25 and room > 1.5 * h or n > 60:
                break
    if best is None:
        raise ToolProblem("found no point inside the solid. Is it closed?")
    return np.asarray(best, float)


# ------------------------------------------------------------------ the mesh
QUALITY = dict(maxNonOrtho=65, maxBoundarySkewness=20, maxInternalSkewness=4, maxConcave=80, minVol="1e-18", minTetQuality="1e-15", minArea=-1, minTwist=0.02, minDeterminant=0.001, minFaceWeight=0.05,
               minVolRatio=0.01, minTriangleTwist=-1, nSmoothScale=4, errorReduction=0.75, relaxed=dict(maxNonOrtho=75))


def _mesh(case: Path, g: dict, h: float) -> dict:
    """blockMesh and snappyHexMesh with cells of h mm (h/2 at the walls). Returns what checkMesh says."""
    lo, hi = g["box"]
    size = hi - lo
    n = np.maximum(np.round(size / h).astype(int), 2 if g["inside"] else 4)
    step = size / n
    if g["inside"]:                                                                          # one cell more on every side, so that the walls of a box lie between cells
        lo, hi, n = lo - step, hi + step, n + 2
    if n.prod() > 4_000_000:
        raise ToolProblem(f"cells of {h:.3g} mm are too small for a space of {size[0]:.4g} x {size[1]:.4g} x {size[2]:.4g} mm: that is {n.prod() / 1e6:.0f} million. Give a larger cell_mm")
    x = np.array([(a, b, c) for c in (0, 1) for b in (0, 1) for a in (0, 1)])[[0, 1, 3, 2, 4, 5, 7, 6]]
    P = (lo + x * (hi - lo)) / 1e3
    quad = dict(xmin=(0, 4, 7, 3), xmax=(1, 2, 6, 5), ymin=(0, 1, 5, 4), ymax=(3, 7, 6, 2), zmin=(0, 3, 2, 1), zmax=(4, 5, 6, 7))
    walls = "\n".join(f"{k} {{ type {g['far'].get(k, 'patch')}; faces (({' '.join(map(str, q))})); }}" for k, q in quad.items())
    _write(case, "system/blockMeshDict", f"scale 1;\nvertices ({' '.join('(%.9g %.9g %.9g)' % tuple(p) for p in P)});\nblocks (hex (0 1 2 3 4 5 6 7) ({n[0]} {n[1]} {n[2]}) simpleGrading (1 1 1));\nedges ();\nboundary\n(\n{walls}\n);\nmergePatchPairs ();\n")
    lvl = g["level"]
    geo = {f"{k}.stl": dict(type="triSurfaceMesh", name=k) for k in g["patches"]}
    regions = {}
    for i, (a, b, l) in enumerate(g["boxes"]):
        geo[f"near{i}"] = dict(type="searchableBox", min=a / 1e3, max=b / 1e3)
        regions[f"near{i}"] = dict(mode="inside", levels=f"((1e15 {l}))")
    for i, f in enumerate(g["filters"]):
        geo[f"filter{i}.stl"] = dict(type="triSurfaceMesh", name=f"filter{i}")
        l = max(0, math.ceil(math.log2(max(float(step.max()) / (f["thick"] / 3), 1))))
        regions[f"filter{i}"] = dict(mode="inside", levels=f"((1e15 {min(l, 3)}))")
    _write(case, "system/snappyHexMeshDict", dict(
        castellatedMesh=True, snap=True, addLayers=False, geometry=geo,
        castellatedMeshControls=dict(maxLocalCells=3_000_000, maxGlobalCells=3_000_000, minRefinementCells=5, maxLoadUnbalance=0.1, nCellsBetweenLevels=3, features=[dict(file='"edges.eMesh"', level=lvl)],
                                     refinementSurfaces={k: dict(level=f"({lvl} {lvl})", patchInfo=dict(type=t)) for k, t in g["patches"].items()}, resolveFeatureAngle=30, refinementRegions=regions,
                                     locationInMesh=(g["point"] + step * np.array([0.0137, 0.0091, 0.0119])) / 1e3, allowFreeStandingZoneFaces=True),
        snapControls=dict(nSmoothPatch=3, tolerance=2.0, nSolveIter=40, nRelaxIter=5, nFeatureSnapIter=12, implicitFeatureSnap=False, explicitFeatureSnap=True, multiRegionFeatureSnap=True),
        addLayersControls=dict(relativeSizes=True, layers={}, expansionRatio=1.2, finalLayerThickness=0.4, minThickness=0.1, nGrow=0, featureAngle=60, nRelaxIter=3, nSmoothSurfaceNormals=1, nSmoothNormals=3,
                               nSmoothThickness=10, maxFaceThicknessRatio=0.5, maxThicknessToMedialRatio=0.3, minMedianAxisAngle=90, nBufferCellsNoExtrude=0, nLayerIter=20),
        meshQualityControls=QUALITY, writeFlags="()", mergeTolerance="1e-6"))
    _foam(case, "blockMesh")
    _foam(case, "snappyHexMesh", "-overwrite", timeout=600)
    if g["filters"]:
        acts = []
        for i, f in enumerate(g["filters"]):
            far = (g["box"][0] - 10 * size) / 1e3
            acts += [dict(name=f"filter{i}", type="cellSet", action="new", source="surfaceToCell", file=f'"constant/triSurface/filter{i}.stl"', outsidePoints=f"(({far[0]:.6g} {far[1]:.6g} {far[2]:.6g}))",
                          includeCut=False, includeInside=True, includeOutside=False, nearDistance=-1, curvature=-100),
                     dict(name=f"filter{i}", type="cellZoneSet", action="new", source="setToCellZone", set=f"filter{i}")]
        _write(case, "system/topoSetDict", dict(actions=acts))
        _foam(case, "topoSet")
    out = _foam(case, "checkMesh", ok=False)
    num = lambda pat, d=0.0: float(m.group(1).rstrip(".")) if (m := re.search(pat, out)) else d
    made = set(re.findall(r"^\s{4}(\w+)\n\s{4}\{", (case / "constant/polyMesh/boundary").read_text(), re.M))
    r = dict(cells=int(num(r"cells:\s+(\d+)")), volume=num(r"Total volume = ([\d.eE+-]+)") * 1e9, nonortho=num(r"non-orthogonality Max: ([\d.eE+-]+)"), skew=num(r"Max skewness = ([\d.eE+-]+)"), regions=int(num(r"Number of regions: (\d+)", 1)),
             step=step)
    lost = [k for k in g["patches"] if k not in made]
    if lost:
        raise ToolProblem(f"the mesh lost {', '.join(lost)}: smaller than a cell of {h / 2 ** lvl:.3g} mm at the walls. Give a smaller cell_mm, or simplify the shape")
    if not r["cells"] or r["regions"] > 1:
        raise ToolProblem(f"the mesh fell apart into {r['regions']} pieces: some passage is thinner than a cell ({h / 2 ** lvl:.3g} mm at the walls). Give a smaller cell_mm")
    return r


# ------------------------------------------------------------------ the case
def _numerics(case: Path, laminar: bool) -> None:
    turb = {} if laminar else {"div(phi,k)": "bounded Gauss limitedLinear 1", "div(phi,omega)": "bounded Gauss limitedLinear 1"}
    _write(case, "system/fvSchemes", dict(ddtSchemes=dict(default="steadyState"), gradSchemes={"default": "Gauss linear", "grad(U)": "cellLimited Gauss linear 1", "grad(k)": "cellLimited Gauss linear 1", "grad(omega)": "cellLimited Gauss linear 1"},
                                          divSchemes={"default": "none", "div(phi,U)": "bounded Gauss linearUpwind grad(U)", **turb, "div((nuEff*dev2(T(grad(U)))))": "Gauss linear", "div(div(phi,U))": "Gauss linear"},
                                          laplacianSchemes=dict(default="Gauss linear limited 0.5"), interpolationSchemes=dict(default="linear"), snGradSchemes=dict(default="limited 0.5"), wallDist=dict(method="meshWave")))
    _write(case, "system/fvSolution", dict(
        solvers={"p": dict(solver="GAMG", smoother="GaussSeidel", tolerance="1e-9", relTol=0.03), "Phi": dict(solver="GAMG", smoother="GaussSeidel", tolerance="1e-8", relTol=0.01),
                 '"(U|k|omega)"': dict(solver="smoothSolver", smoother="symGaussSeidel", tolerance="1e-10", relTol=0.05)},
        SIMPLE=dict(nNonOrthogonalCorrectors=1, consistent="yes", pRefCell=0, pRefValue=0), potentialFlow=dict(nNonOrthogonalCorrectors=5),
        relaxationFactors=dict(fields=dict(p=0.7), equations={"U": 0.8, '"(k|omega)"': 0.7})))


def _control(case: Path, g: dict, end: int) -> None:
    fo = {"stopper": dict(type="abort", libs='("libutilityFunctionObjects.so")', file=f'"{case.resolve()}/stop"', action="writeNow"),
          "uu": dict(type="magSqr", libs='("libfieldFunctionObjects.so")', field="U", result="uu", writeControl="none"),
          "fastest": dict(type="fieldMinMax", libs='("libfieldFunctionObjects.so")', fields="(U)", mode="magnitude", location=False, writeControl="timeStep", writeInterval=1, log=False),
          "yPlus": dict(type="yPlus", libs='("libfieldFunctionObjects.so")', executeControl="writeTime", writeControl="writeTime", log=False)}
    if g["laminar"]:
        fo.pop("yPlus")
    each = dict(type="surfaceFieldValue", libs='("libfieldFunctionObjects.so")', writeFields=False, log=False, writeControl="timeStep", writeInterval=1, regionType="patch")
    if g["inside"]:
        for k in g["open"]:
            fo[f"q_{k}"] = dict(**each, name=k, operation="sum", fields="(phi)")
            fo[f"p_{k}"] = dict(**each, name=k, operation="areaAverage", fields="(p)")
            fo[f"t_{k}"] = dict(**each, name=k, operation="weightedAverage", weightField="phi", fields="(p uu)")
        for i, f in enumerate(g["filters"]):
            for op in ("volAverage", "CoV", "max"):
                fo[f"f{i}_{op}"] = dict(type="volFieldValue", libs='("libfieldFunctionObjects.so")', writeFields=False, log=False, writeControl="writeTime", regionType="cellZone", name=f"filter{i}", operation=op, fields="(uu)")
    else:
        fo["force"] = dict(type="forces", libs='("libforces.so")', patches="(body)", rho="rhoInf", rhoInf=g["rho"], CofR="(0 0 0)", writeControl="timeStep", writeInterval=1, log=False)
    _write(case, "system/controlDict", dict(application="simpleFoam", startFrom="startTime", startTime=0, stopAt="endTime", endTime=end, deltaT=1, writeControl="timeStep", writeInterval=end, purgeWrite=1, writeFormat="ascii",
                                            writePrecision=8, timeFormat="general", timePrecision=8, runTimeModifiable="false", functions=fo))


def _fields(case: Path, g: dict) -> None:
    nu, lam = g["nu"], g["laminar"]
    U, p, k, w, nut = {}, {}, {}, {}, {}
    k0 = max(1.5 * (0.05 * g["speed"]) ** 2, 1e-12) if g["inside"] else 1.5 * (0.005 * g["speed"]) ** 2
    w0 = math.sqrt(k0) / (0.548 * 0.07 * g["size"] / 1e3) if g["inside"] else k0 / nu / 0.3
    wall = lambda name: (k.update({name: dict(type="kqRWallFunction", value=f"uniform {k0:.6g}")}), w.update({name: dict(type="omegaWallFunction", value=f"uniform {w0:.6g}")}),
                         nut.update({name: dict(type="nutUSpaldingWallFunction", value="uniform 0")}), p.update({name: dict(type="zeroGradient")}))
    if g["inside"]:
        U["walls"] = dict(type="noSlip")
        wall("walls")
        for n, o in g["open"].items():
            if o["flow"] is not None:
                U[n] = dict(type="flowRateInletVelocity", volumetricFlowRate=o["flow"], extrapolateProfile="false", value="uniform (0 0 0)") if o["flow"] > 0 else dict(type="flowRateOutletVelocity", volumetricFlowRate=-o["flow"], value="uniform (0 0 0)")
                p[n] = dict(type="zeroGradient")
            else:
                U[n] = dict(type="pressureInletOutletVelocity", value="uniform (0 0 0)")
                p[n] = dict(type="totalPressure", p0=f"uniform {o['pa'] / g['rho']:.9g}", value=f"uniform {o['pa'] / g['rho']:.9g}")
            for f, v in ((k, k0), (w, w0)):
                f[n] = dict(type="inletOutlet", inletValue=f"uniform {v:.6g}", value=f"uniform {v:.6g}")
            nut[n] = dict(type="calculated", value="uniform 0")
        u0 = "uniform (0 0 0)"
    else:
        u0 = "uniform (%.9g %.9g %.9g)" % tuple(g["wind"])
        U["body"] = dict(type="noSlip")
        wall("body")
        for n in ("xmin", "xmax", "ymin", "ymax", "zmin", "zmax"):
            t = g["far"].get(n, "patch")
            if t == "symmetryPlane":
                for f in (U, p, k, w, nut):
                    f[n] = dict(type="symmetryPlane")
            elif t == "wall":                                                                # a road that moves with the air
                U[n] = dict(type="fixedValue", value=u0)
                wall(n)
            else:
                U[n] = dict(type="freestreamVelocity", freestreamValue=u0)
                p[n] = dict(type="freestreamPressure", freestreamValue="uniform 0")
                for f, v in ((k, k0), (w, w0)):
                    f[n] = dict(type="inletOutlet", inletValue=f"uniform {v:.6g}", value=f"uniform {v:.6g}")
                nut[n] = dict(type="calculated", value=f"uniform {k0 / w0:.6g}")
    for name, dim, cls, start, bc in (("U", "[0 1 -1 0 0 0 0]", "volVectorField", u0, U), ("p", "[0 2 -2 0 0 0 0]", "volScalarField", "uniform 0", p), ("k", "[0 2 -2 0 0 0 0]", "volScalarField", f"uniform {k0:.6g}", k),
                                      ("omega", "[0 0 -1 0 0 0 0]", "volScalarField", f"uniform {w0:.6g}", w), ("nut", "[0 2 -1 0 0 0 0]", "volScalarField", "uniform 0" if g["inside"] else f"uniform {k0 / w0:.6g}", nut)):
        if lam and name in ("k", "omega", "nut"):
            continue
        _write(case, f"0/{name}", dict(dimensions=dim, internalField=start, boundaryField=bc), cls)
    _write(case, "constant/transportProperties", dict(transportModel="Newtonian", nu=f"[0 2 -1 0 0 0 0] {nu:.9g}"))
    _write(case, "constant/turbulenceProperties", dict(simulationType="laminar") if lam else dict(simulationType="RAS", RAS=dict(RASModel="kOmegaSST", turbulence="on", printCoeffs="off")))


def _resist(case: Path, g: dict) -> None:
    """Filters as porous zones. What the datasheet says belongs to the real thickness; the zone is made of whole cells, so the resistance is scaled to its volume."""
    if not g["filters"]:
        return
    out = {}
    log = _foam(case, "postProcess", "-func", "writeCellVolumes", "-constant", ok=False)
    for i, f in enumerate(g["filters"]):
        vol = _zone_volume(case, f"filter{i}")
        if not vol:
            raise ToolProblem(f"filter {i + 1} holds no cell. It has to lie inside the solid; make it thicker or give a smaller cell_mm. {log[-0:0]}")
        s = f["volume"] / vol
        f["cells_ratio"] = 1 / s
        a, b = f["a"] / (g["nu"] * g["rho"]) * s, f["b"] / (g["rho"] / 2) * s                # Pa per m: a v + b v²
        out[f"filter{i}"] = dict(type="explicitPorositySource", active="yes", explicitPorositySourceCoeffs=dict(
            type="DarcyForchheimer", selectionMode="cellZone", cellZone=f"filter{i}", d=f"({a:.8g} {a:.8g} {a:.8g})", f=f"({b:.8g} {b:.8g} {b:.8g})",
            coordinateSystem=dict(type="cartesian", origin="(0 0 0)", rotation=dict(type="axesRotation", e1="(1 0 0)", e2="(0 1 0)"))))
    for p in case.glob("constant/V"), case.glob("0/V"):
        for q in p:
            q.unlink()
    _write(case, "constant/fvOptions", out)


def _numbers(text: str) -> np.ndarray:
    return np.array(re.findall(r"[-+]?\d+(?:\.\d*)?(?:[eE][-+]?\d+)?", text), float)


def _zone_volume(case: Path, zone: str) -> float:
    """mm³ of the cells of a zone."""
    f = next((p for p in (case / "constant/V", case / "0/V", *case.glob("*/V")) if p.exists()), None)
    z = (case / "constant/polyMesh/cellZones")
    if f is None or not z.exists():
        return 0.0
    m = re.search(r"internalField\s+nonuniform List<scalar>\s*\d+\s*\((.*?)\)", f.read_text(), re.S)
    c = re.search(rf"{zone}\s*\{{.*?cellLabels\s+List<label>\s*\d+\s*\((.*?)\)", z.read_text(), re.S)
    return float(_numbers(m.group(1))[_numbers(c.group(1)).astype(int)].sum() * 1e9) if m and c else 0.0


# ------------------------------------------------------------------ running it
def _series(case: Path, name: str) -> np.ndarray:
    """What a function object wrote, one row per iteration."""
    rows = []
    for f in sorted((case / "postProcessing" / name).glob("*/*.dat")):
        for line in f.read_text(errors="replace").splitlines():
            if line and not line.lstrip().startswith("#"):
                v = _numbers(line)
                if len(v) and (not rows or len(v) == len(rows[0])):
                    rows.append(v)
    return np.array(rows)


def _watch(case: Path, g: dict) -> dict[str, np.ndarray]:
    """The numbers that matter, per iteration: total pressures and flows, or forces."""
    out = {}
    if g["inside"]:
        for k, o in g["open"].items():
            q, t = _series(case, f"q_{k}"), _series(case, f"t_{k}")
            n = min(len(q), len(t))
            if n:
                out[f"q:{k}"], out[f"t:{k}"] = q[:n, 1], (t[:n, 1] + t[:n, 2] / 2) * g["rho"]
    else:
        f = _series(case, "force")
        for i, a in enumerate("xyz"):
            if len(f):
                out[a] = f[:, 1 + i]
    n = min((len(v) for v in out.values()), default=0)
    return {k: v[:n] for k, v in out.items()}


def _key(w: dict, g: dict) -> dict[str, np.ndarray]:
    """What has to settle, each divided by its own scale."""
    if not g["inside"]:
        q = g["rho"] / 2 * float(g["wind"] @ g["wind"]) * g["area"] / 1e6 * (0.5 if g["mirror"] else 1)
        d = g["wind"] / np.linalg.norm(g["wind"])
        F = np.stack([w[a] for a in "xyz"], 1)
        drag = F @ d
        side = F - drag[:, None] * d
        if g["mirror"]:
            side[:, "xyz".index(g["mirror"])] = 0
        s = max(abs(drag[-1]), 0.02 * q)
        return {"drag": drag / s, "across": np.linalg.norm(side, axis=1) / max(s, 0.2 * q)}
    ins = [k for k in g["open"] if w[f"q:{k}"][-1] < 0]
    moved = max(sum(-w[f"q:{k}"][-1] for k in ins), 1e-30)
    totals = np.stack([w[f"t:{k}"] for k in g["open"]], 1)
    span = np.maximum(totals.max(1) - totals.min(1), 1e-30)
    out = {"pressure": span / span[-1]}
    for k in g["open"]:
        if g["open"][k]["flow"] is None:
            out[f"flow {k}"] = w[f"q:{k}"] / moved
    return out


def _solve(case: Path, g: dict, end: int, seconds: float, cells: int, least: int) -> dict:
    """simpleFoam on two processes, stopped as soon as the numbers stand still."""
    two = cells > 15_000 and command("mpirun") and (os.cpu_count() or 1) > 1
    if two:
        size = g["box"][1] - g["box"][0]
        n = ["1", "1", "1"]; n[int(size.argmax())] = "2"
        _write(case, "system/decomposeParDict", dict(numberOfSubdomains=2, method="simple", simpleCoeffs=dict(n=f"({' '.join(n)})", delta=0.001)))
        _foam(case, "decomposePar", "-force")
    cmd = [command("mpirun"), "-np", "2", "simpleFoam", "-parallel"] if two else ["simpleFoam"]
    (case / "stop").unlink(missing_ok=True)
    t0, why, late = time.time(), "", False
    with (case / "log.simpleFoam").open("w") as log:
        proc = subprocess.Popen(cmd, cwd=case, env=_env(), stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            while proc.poll() is None:
                time.sleep(0.4)
                w = _watch(case, g)
                n = len(next(iter(w.values()), ()))
                win = max(40, least // 3)
                if n >= least + win and not why:
                    k = _key(w, g)
                    if all(np.isfinite(v[-win:]).all() and np.ptp(v[-win:]) < 0.004 for v in k.values()):
                        why = "settled"
                        (case / "stop").touch()
                if time.time() - t0 > seconds and not why:
                    why, late = "time", True
                    (case / "stop").touch()
                if time.time() - t0 > seconds + 60:
                    break
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
    text = (case / "log.simpleFoam").read_text(errors="replace")
    if proc.returncode or "FOAM FATAL" in text or "Floating point exception" in text:
        if "Floating point exception" in text or "sigFpe" in text or "nan" in text[-3000:]:
            raise ToolProblem("the solution blew up. Look for a passage that is only a cell or two wide (smaller cell_mm), an opening right behind a sharp corner (make that duct longer), or pressures far too high for the fluid")
        raise ToolProblem(f"simpleFoam stopped: {text[-600:]}")
    if two:
        _foam(case, "reconstructPar", "-latestTime", timeout=120)
    w = _watch(case, g)
    k = _key(w, g)
    n = len(next(iter(w.values())))
    half = max(min(n // 3, 250), 20)
    wobble = max(float(np.ptp(v[-half:])) for v in k.values()) * 100
    res = re.findall(r"Solving for p, Initial residual = ([\d.eE+-]+)", text)
    return dict(iterations=n, settled=why == "settled" or wobble < 1.0, wobble_pct=wobble, late=late, half=1 if why == "settled" else half, w=w, key=k, residual=float(res[-2 if len(res) > 1 else -1]) if res else None)


def _last(case: Path) -> str:
    return max((p.name for p in case.iterdir() if re.fullmatch(r"\d+(\.\d+)?", p.name)), key=float)


def _read(case: Path, g: dict, s: dict) -> dict:
    """Averages over the end of the run, in the units of the answer."""
    mean = {k: float(v[-s["half"]:].mean()) for k, v in s["w"].items()}
    if not g["inside"]:
        return mean | dict(value=float(np.array([mean[a] for a in "xyz"]) @ g["wind"]) / g["speed"])
    out = {}
    for k, o in g["open"].items():
        p = _series(case, f"p_{k}")
        out[k] = dict(flow=-mean[f"q:{k}"], total=mean[f"t:{k}"], static=float(p[-s["half"]:, 1].mean()) * g["rho"])
    ins, outs = [v for v in out.values() if v["flow"] > 0], [v for v in out.values() if v["flow"] <= 0]
    q = sum(v["flow"] for v in ins)
    lost = abs(q + sum(v["flow"] for v in outs)) / max(q, 1e-30)
    avg = lambda vs, key: sum(v[key] * abs(v["flow"]) for v in vs) / max(sum(abs(v["flow"]) for v in vs), 1e-30)
    drop = avg(ins, "total") - avg(outs, "total")
    fixed = any(o["flow"] is not None for o in g["open"].values())
    return dict(open=out, flow=q, drop=drop, static=avg(ins, "static") - avg(outs, "static"), room=avg(ins, "total") - avg(outs, "static"), lost=lost, value=drop if fixed else q)


# ------------------------------------------------------------------ pictures and lines
def _after(case: Path, g: dict, work: Path, lines: dict | None, cut: str | None) -> tuple[dict, dict]:
    """A slice coloured by speed, the walls coloured by pressure, and values along lines."""
    lo, hi = g["body_box"]
    size = hi - lo
    if cut is None:
        if g["inside"]:
            ax = int(np.argmin(size))
        else:
            d = np.abs(g["wind"])
            ax = 1 if d[1] < 0.5 * d.max() else 2
    else:
        if cut not in ("x", "y", "z"):
            raise ToolProblem(f"cut is the direction square to the slice: x, y or z, got {cut!r}")
        ax = "xyz".index(cut)
    mid = g["point"].copy() if g["inside"] else (lo + hi) / 2
    c = (lo + hi) / 2
    if g["inside"] and abs(mid[ax] - c[ax]) > 0:
        mid[ax] = c[ax] + 1e-4 * size[ax]
    if g["mirror"] == "xyz"[ax]:
        mid[ax] = 1e-3 * size[ax]
    wall = "walls" if g["inside"] else "body"
    fmt = dict(surfaceFormat="raw", interpolationScheme="cellPoint")
    n = "(%d %d %d)" % tuple(int(i == ax) for i in range(3))
    fo = dict(shots=dict(type="surfaces", libs='("libsampling.so")', writeControl="writeTime", fields="(p U)", surfaceFormat="vtk", formatOptions=dict(vtk=dict(format="ascii", legacy="true")), interpolationScheme="cellPoint",
                         surfaces=[]))
    surf = f"(slice {{ type cuttingPlane; planeType pointAndNormal; pointAndNormalDict {{ point ({' '.join(f'{v / 1e3:.9g}' for v in mid)}); normal {n}; }} interpolate true; }} {wall} {{ type patch; patches ({wall}); interpolate true; }})"
    fo["shots"]["surfaces"] = surf
    if lines:
        sets = []
        for name, (a, b) in lines.items():
            sets.append(f"{name} {{ type uniform; axis distance; start ({' '.join(f'{v / 1e3:.9g}' for v in a)}); end ({' '.join(f'{v / 1e3:.9g}' for v in b)}); nPoints 41; }}")
        fo["lines"] = dict(type="sets", libs='("libsampling.so")', writeControl="writeTime", fields="(p U)", setFormat="raw", interpolationScheme="cellPoint", sets="(" + " ".join(sets) + ")")
    _write(case, "system/shotsDict", dict(functions=fo))
    text = _foam(case, "postProcess", "-latestTime", "-dict", "system/shotsDict", timeout=180, ok=False)
    files, along = {}, {}
    for name, key, colours in (("slice", "speed", "turbo"), (wall, "pressure", "coolwarm")):
        f = next(iter(sorted((case / "postProcessing/shots").glob(f"*/{name}.vtk"))), None)
        got = _vtk(f) if f else None
        if got is None or not len(got["f"]):
            continue
        val = np.linalg.norm(got["U"], axis=1) if key == "speed" else got["p"] * g["rho"]
        V, F = got["v"] * 1e3, got["f"]
        if name == "slice" and not g["inside"]:                                              # only the part near the body
            D = g["size"]
            near = ((V > lo - 1.0 * D) & (V < hi + 1.0 * D + 2.5 * D * np.maximum(g["wind"], 0) / g["speed"])).all(1)
            F = F[near[F].all(1)]
        lohi = (0.0, float(np.percentile(val[np.unique(F)], 99.8))) if key == "speed" else tuple(float(x) for x in np.percentile(val, (0.5, 99.5)))
        files[f"{key}.glb"] = _glb(work / f"{key}.glb", V, F, val, *lohi, colours)
        along[f"{key}_range"] = lohi
    for name in lines or {}:
        f = next(iter(sorted((case / "postProcessing/lines").glob(f"*/{name}_*.xy"))), None)
        if f is None:
            continue
        rows = np.array([_numbers(x) for x in f.read_text().splitlines() if x.strip()])
        rows = np.array([r for r in rows if len(r) == 5])
        if len(rows):
            along[name] = dict(mm=[float(x) for x in rows[:, 0] * 1e3], speed_m_s=[float(x) for x in np.linalg.norm(rows[:, 2:5], axis=1)], pressure_pa=[float(x) for x in rows[:, 1] * g["rho"]])
    along["_log"] = text[-400:]
    return files, along


def _vtk(path: Path) -> dict | None:
    """A legacy ASCII VTK surface as triangles with values at the points."""
    t = path.read_text().split()
    if "POINTS" not in t:
        return None
    i = t.index("POINTS")
    n = int(t[i + 1])
    v = np.array(t[i + 3:i + 3 + 3 * n], float).reshape(-1, 3)
    i = t.index("POLYGONS")
    k = int(t[i + 2])
    raw, F, j = np.array(t[i + 3:i + 3 + k], int), [], 0
    while j < k:
        m = raw[j]
        q = raw[j + 1:j + 1 + m]
        F += [(q[0], q[a], q[a + 1]) for a in range(1, m - 1)]
        j += m + 1
    out = dict(v=v, f=np.array(F, int).reshape(-1, 3))
    for name, w in (("p", 1), ("U", 3)):
        i = next((a for a in range(len(t) - 3) if t[a] == name and t[a + 1] == str(w) and t[a + 2] == str(n)), None)
        if i is None:
            return None
        x = np.array(t[i + 4:i + 4 + w * n], float)
        out[name] = x if w == 1 else x.reshape(-1, 3)
    return out


def _glb(path: Path, v, f, val, lo, hi, colours: str) -> Path:
    import trimesh
    from matplotlib import colormaps
    used, inv = np.unique(f, return_inverse=True)
    c = (colormaps[colours](np.clip((val[used] - lo) / max(hi - lo, 1e-12), 0, 1)) * 255).astype(np.uint8)
    trimesh.Trimesh(v[used], inv.reshape(-1, 3), vertex_colors=c, process=False).export(path)
    return path


# ------------------------------------------------------------------ what the caller sees
def _openings(openings, faces, rho: float) -> dict:
    if not isinstance(openings, dict) or len(openings) < 2:
        raise ToolProblem('openings needs at least two, by name: {"in": {"at": "-x", "flow_m3h": 40}, "out": {"at": "+x", "pressure_pa": 0}}')
    out, taken = {}, {}
    for name, o in openings.items():
        if not re.fullmatch(r"[A-Za-z]\w{0,24}", str(name)) or name in ("walls", "slice", "body") or name.startswith("filter"):
            raise ToolProblem(f"opening '{name}': take a short name of letters and digits, other than walls, body, slice and filter")
        if not isinstance(o, dict) or "at" not in o or set(o) - {"at", "flow_m3h", "pressure_pa"} or (o.get("flow_m3h") is None) == (o.get("pressure_pa") is None):
            raise ToolProblem(f"opening '{name}' needs `at` and one of flow_m3h (in is positive, out is negative) and pressure_pa (of the room there, above atmosphere): {{\"at\": \"+x\", \"pressure_pa\": 0}}")
        ids = _pick(faces, o["at"], name)
        for i in ids:
            if i in taken:
                raise ToolProblem(f"openings '{taken[i]}' and '{name}' are the same face")
            taken[i] = name
        area = sum(faces[i].area for i in ids)
        around = sum(e.length for i in ids for e in faces[i].edges())
        q = o.get("flow_m3h")
        if q == 0:
            raise ToolProblem(f"opening '{name}' with a flow of 0 is a wall: leave it out")
        out[name] = dict(faces=ids, area=area, dh=4 * area / around, flow=None if q is None else float(q) / 3600, pa=None if q is not None else float(o["pressure_pa"]))
    if all(o["pa"] is None for o in out.values()):
        raise ToolProblem("one opening has to have a pressure (usually the outlet, pressure_pa=0), otherwise nothing fixes where the flow goes")
    if all(o["flow"] is None for o in out.values()) and len({o["pa"] for o in out.values()}) == 1:
        raise ToolProblem("every opening has the same pressure, so nothing flows. Give one a flow_m3h or a higher pressure_pa")
    if len(taken) == len(faces):
        raise ToolProblem("every face is an opening, so there is no wall. Give the solid of the fluid, with its walls")
    return out


def _filters(filters, solid, rho, mu) -> list[dict]:
    out = []
    for i, f in enumerate(filters or []):
        what = f"filter {i + 1}"
        if not isinstance(f, dict) or "solid" not in f or set(f) - {"solid", "thickness_mm", "pa", "at_m_s", "power", "permeability_m2", "inertia_1_m"}:
            raise ToolProblem(f"{what} is {{\"solid\": its volume, \"thickness_mm\": along the flow, \"pa\", \"at_m_s\", \"power\": 1}} or with permeability_m2 instead of pa and at_m_s")
        s = _solid(f["solid"], what)
        cut = solid & s
        vol = float(sum(x.volume for x in cut.solids())) if cut is not None and hasattr(cut, "solids") else 0.0
        if vol < 1e-3 * s.volume:
            raise ToolProblem(f"{what} does not lie inside the fluid")
        b = s.bounding_box().size
        t = float(f.get("thickness_mm") or min(b.X, b.Y, b.Z))
        if f.get("permeability_m2"):
            a, c = mu / f["permeability_m2"], f.get("inertia_1_m", 0) * rho / 2
        elif f.get("pa") and f.get("at_m_s"):
            n, v = float(f.get("power", 1)), float(f["at_m_s"])
            if not 1 <= n <= 2:
                raise ToolProblem(f"{what}: power is 1 for felt, paper and foam, up to 2 for mesh, got {n}")
            a, c = (2 - n) * f["pa"] / v / (t / 1e3), (n - 1) * f["pa"] / v ** 2 / (t / 1e3)
        else:
            raise ToolProblem(f"{what} needs pa and at_m_s from its datasheet (pressure drop at a speed through it), or permeability_m2")
        out.append(dict(solid=s, volume=vol, thick=t, a=a, b=c))
    return out


def _front(surf: Surface, wind: np.ndarray) -> tuple[float, float]:
    """Area in mm² that the body shows to the wind, and its width there."""
    import shapely
    d = wind / np.linalg.norm(wind)
    a = np.cross(d, [0, 0, 1.0]) if abs(d[2]) < 0.9 else np.cross(d, [1.0, 0, 0])
    a /= np.linalg.norm(a)
    b = np.cross(a, d)
    p = np.stack([surf.v @ a, surf.v @ b], 1)
    t = p[surf.f[(surf.n @ d) < -1e-3]]
    if not len(t):
        raise ToolProblem("the body shows no face to the wind")
    u = shapely.unary_union(shapely.buffer(shapely.polygons(np.concatenate([t, t[:, :1]], 1)), 1e-6 * float(np.ptp(p))))
    x0, y0, x1, y1 = u.bounds
    return float(u.area), max(x1 - x0, y1 - y0)


def flow(work: Path, solid, openings: dict | None = None, wind: dict | None = None, filters: list | None = None, lines: dict | None = None, fluid: str | dict = "air", temp_c: float = 20.0, cell_mm: float | None = None,
         turbulence: str = "auto", cut: str | None = None, minutes: float = 4.0) -> dict:
    """Steady flow of air or a liquid through a passage (pressure drop, how the flow splits) or around a body (drag and lift), in 3D with OpenFOAM. 1 to 8 minutes, so estimate with d.tools.pipes first.

    solid: a build123d solid in mm. With `openings` it is the space that the FLUID fills (the inside of the duct, not its walls). With `wind` it is the BODY that stands in the air.
    PASSAGE: openings={"in": {"at": where, "flow_m3h": 40}, "left": {"at": where, "pressure_pa": 0}, "right": {...}}
      at: "-x", "+x", "-y", "+y", "-z", "+z" (the flat faces furthest to that side), a point (x, y, z) on the face, a face of the solid, or a list of those.
      flow_m3h: positive goes in, negative is sucked out, evenly over the face. pressure_pa: of the open room there, above atmosphere. At least one opening needs a pressure. 1 l/min = 0.06 m3/h.
      Give the duct 2 to 5 diameters behind the last bend before the outlet: flow that swirls back in at an outlet spoils the answer.
      filters=[{"solid": the volume the filter fills, "thickness_mm": along the flow, "pa": 30, "at_m_s": 0.5, "power": 1}]: resistance off a datasheet; or "permeability_m2" (and "inertia_1_m") instead of pa and at_m_s.
      Returns drop_pa (total pressure in minus out: what d.tools.pipes calls the drop), drop_room_pa (from the total pressure at the inlet to the still pressure behind the outlet: what a fan has to give when the air leaves
      into a room), flow_m3h, openings {name: {flow_m3h, share, pressure_pa, total_pa, speed_m_s}}, filters [{speed_m_s, spread_pct}] (how unevenly the air goes through), max_speed_m_s, reynolds.
    BODY: wind={"speed_m_s": 20, "toward": "+x" or (1, 0, 0), "road_mm": z of a road that moves with the air, or leave out, "mirror": "y" if the body is the same on both sides of y = 0, which halves the work}
      Returns drag_n, lift_n (up along z), side_n, force_n (x, y, z), cd and cl on front_mm2 (the area the body shows to the wind, returned too), max_speed_m_s, reynolds (on the width seen from the front).
    BOTH: fluid is "air", "water" or any name of d.tools.fluid at temp_c, or {"density_kg_m3", "viscosity_pa_s"}. cell_mm: size of the cells away from the walls (half of that at the walls); left out it is chosen.
      turbulence: "auto", "laminar" or "sst" (k-omega SST with wall functions). minutes: the most time for solving. cut: "x", "y" or "z", the direction square to the slice in speed.glb.
      lines={"centre": [(x, y, z), (x, y, z)]}: returns lines {"centre": {mm, speed_m_s, pressure_pa}} as lists for d.chart.
      Checks of itself: mesh_change_pct (how much the main answer moved from the coarser mesh to this one; the rest of the error is often about as large), wobble_pct (how much it still moves at the end), converged,
      flow_lost_pct, y_plus, cells. history {iteration, value} for d.chart. Files: speed.glb (a slice, blue still, red fast), pressure.glb (the walls or the body).
    """
    from .pipes import Stuff
    if (openings is None) == (wind is None):
        raise ToolProblem("give either openings (flow through the solid) or wind (flow around it)")
    if turbulence not in ("auto", "laminar", "sst"):
        raise ToolProblem(f"turbulence is auto, laminar or sst, got {turbulence!r}")
    s = Stuff(fluid, temp_c, 1.01325, None)
    rho, nu = s.rho, s.mu / s.rho
    body = _solid(solid, "solid")
    b = body.bounding_box()
    lo, hi = np.array([*b.min]), np.array([*b.max])
    warn: list[str] = []
    lines = _lines(lines)
    g = dict(rho=rho, nu=nu, body_box=(lo, hi), filters=[], mirror="", boxes=[], far={})
    inside = openings is not None
    if inside:
        faces = list(body.faces())
        op = _openings(openings, faces, rho)
        fil = _filters(filters, body, rho, s.mu)
        wet = sum(f.area for i, f in enumerate(faces) if not any(i in o["faces"] for o in op.values()))
        dh = min([4 * body.volume / wet, *(o["dh"] for o in op.values())])
        budget = 110_000.0
        h = cell_mm or max(dh / 10, (body.volume * 2.2 / budget) ** (1 / 3))
        surf = Surface(body, min(h / 12, float((hi - lo).max()) / 400))
        patch = np.zeros(len(surf.f), int)
        for i, o in enumerate(op.values()):
            patch[np.isin(surf.own, o["faces"])] = i + 1
        pa = [o["pa"] for o in op.values() if o["pa"] is not None]
        speeds = [abs(o["flow"]) / o["area"] * 1e6 for o in op.values() if o["flow"]] or [0.7 * math.sqrt(2 * (max(pa) - min(pa)) / rho)]
        speed, size = max(speeds), min(o["dh"] for o in op.values())
        if fil and not any(o["flow"] for o in op.values()):                                  # a filter holds the flow back: do not start from the speed of an open duct
            speed *= 0.3
        seeds = []
        for o in op.values():
            f = faces[o["faces"][0]]
            n, c = f.normal_at(), f.center()
            seeds += [np.array([c.X - n.X * k, c.Y - n.Y * k, c.Z - n.Z * k]) for k in (dh / 3, dh)]
        g |= dict(inside=True, open=op, box=(lo, hi), point=_inside_point(body, seeds, h), level=1, patches={"walls": "wall", **{k: "patch" for k in op}}, filters=fil, size=size, speed=speed)
    else:
        if filters:
            raise ToolProblem("filters belong to a passage with openings")
        odd = set(wind) - {"speed_m_s", "toward", "road_mm", "mirror"}
        if odd or not (wind.get("speed_m_s") or 0) > 0:
            raise ToolProblem(f"wind takes speed_m_s (above 0), toward, road_mm and mirror" + (f"; it does not know {', '.join(sorted(odd))}" if odd else ""))
        to = wind.get("toward", "+x")
        d = SIDES.get(WORDS.get(to, to)) if isinstance(to, str) else np.array([float(v) for v in to])
        if d is None or d.shape != (3,) or not np.linalg.norm(d) > 0:
            raise ToolProblem(f"wind: toward is where the air goes, '+x' or (1, 0, 0), got {to!r}")
        d = d / np.linalg.norm(d)
        speed = float(wind["speed_m_s"])
        ext = hi - lo
        surf = Surface(body, float(ext.max()) / 400)
        area, width = _front(surf, d)
        long = float(np.abs(ext @ np.abs(d)))
        D = max(width, 0.35 * long)
        h = cell_mm * 8 if cell_mm else D / 3.0
        level = 4 if cell_mm is None else 4
        a, c = lo - D * (5 - 1.0 * np.maximum(d, 0) + 5 * np.maximum(-d, 0)), hi + D * (5 + 5 * np.maximum(d, 0) - 1.0 * np.maximum(-d, 0))
        far = {}
        if wind.get("road_mm") is not None:
            z = float(wind["road_mm"])
            if z > lo[2] + 1e-6:
                raise ToolProblem(f"the road at z = {z:g} mm lies above the lowest point of the body ({lo[2]:.4g} mm)")
            if lo[2] - z < 0.02 * D:
                raise ToolProblem(f"leave a gap of at least {0.02 * D:.3g} mm between the body and the road, or sink wheels into it by cutting them off there")
            a[2] = z
            far["zmin"] = "wall"
        mir = wind.get("mirror") or ""
        if mir:
            if mir not in "xyz" or len(mir) != 1 or abs(d["xyz".index(mir)]) > 1e-6:
                raise ToolProblem("mirror is x, y or z, the direction square to the plane of symmetry, and the wind has to blow along that plane")
            i = "xyz".index(mir)
            if abs(lo[i] + hi[i]) > 1e-3 * ext[i]:
                raise ToolProblem(f"the body is not the same on both sides of {mir} = 0: it runs from {lo[i]:.4g} to {hi[i]:.4g} mm")
            a[i] = 0.0
            far[f"{mir}min"] = "symmetryPlane"
        wake = lambda front, side, back: (lo - D * (side + (front - side) * np.maximum(d, 0) + (back - side) * np.maximum(-d, 0)), hi + D * (side + (back - side) * np.maximum(d, 0) + (front - side) * np.maximum(-d, 0)))
        boxes = [(*wake(0.8, 0.8, 4.0), 1), (*wake(0.35, 0.35, 1.8), 2), (*wake(0.12, 0.12, 0.5), 3)]
        corner = np.array([a[i] + 0.31 * h if d[i] >= 0 else c[i] - 0.31 * h for i in range(3)])
        g |= dict(inside=False, box=(a, c), point=corner, level=level, patches={"body": "wall"}, boxes=boxes, far=far, size=D, speed=speed, wind=d * speed, area=area, mirror=mir)
        patch = np.zeros(len(surf.f), int)
        dh = width
    re_ = speed * (size if inside else width) / 1e3 / nu
    g["laminar"] = turbulence == "laminar" or (turbulence == "auto" and re_ < (2000 if inside else 400))
    if turbulence == "auto" and (1500 < re_ < 4000 if inside else 200 < re_ < 3000):
        warn.append(f"Reynolds {re_:.0f} lies between laminar and turbulent, and was worked out as {'laminar' if g['laminar'] else 'turbulent'}: the answer can be 20 to 40 % off")
    if s.gas and speed > 0.3 * (s.sound or 340):
        warn.append(f"{speed:.0f} m/s is over 0.3 of the speed of sound, where air no longer behaves as if its density were fixed")
    # two meshes: a coarse one from rest, and the real one from there
    runs, prev, t0 = [], None, time.time()
    for name, k in (("coarse", 1 / STEPS), ("fine", 1.0)):
        case = work / name
        tri = case / "constant/triSurface"
        tri.mkdir(parents=True)
        for i, q in enumerate(g["patches"]):
            surf.stl(tri / f"{q}.stl", patch == i)
        surf.edges(tri / "edges.eMesh", patch)
        for i, f in enumerate(g["filters"]):
            fs = Surface(f["solid"], h / 12)
            fs.stl(tri / f"filter{i}.stl", np.ones(len(fs.f), bool))
        _numerics(case, g["laminar"])
        end = 700 if name == "coarse" else 900
        _control(case, g, end)
        m = _mesh(case, g, h * k)
        if inside:
            off = m["volume"] / body.volume - 1
            if abs(off) > 0.08 and name == "fine":
                raise ToolProblem(f"the mesh fills {m['volume'] / body.volume * 100:.0f} % of the solid: passages thinner than a cell were lost. Give a smaller cell_mm than {h:.3g} (needs about 3 cells at the walls across the narrowest gap), "
                                  "or leave details out")
            if abs(off) > 0.02 and name == "fine":
                warn.append(f"the mesh fills {m['volume'] / body.volume * 100:.1f} % of the solid: narrow corners are rounded off. A smaller cell_mm than {h:.3g} follows them better")
        _fields(case, g)
        _resist(case, g)
        if prev is not None:
            _foam(case, "mapFields", str(prev.resolve()), "-consistent", "-sourceTime", "latestTime", timeout=240)
        elif not inside or all(o["flow"] or o["pa"] == 0 for o in g["open"].values()):
            _foam(case, "potentialFoam", ok=False)                                           # a first guess without friction
            if not g["laminar"] or True:
                _fields_keep_u(case)
        left = minutes * 60 - sum(r["s"]["seconds"] for r in runs)
        t1 = time.time()
        sol = _solve(case, g, end, max(left * (0.35 if name == "coarse" else 1.0), 20), m["cells"], 90 if name == "coarse" else 60)
        sol["seconds"] = time.time() - t1
        runs.append(dict(case=case, mesh=m, s=sol, r=_read(case, g, sol)))
        prev = case
    a, z = runs
    case, r, sol = z["case"], z["r"], z["s"]
    change = abs(z["r"]["value"] / a["r"]["value"] - 1) * 100 if a["r"]["value"] else math.inf
    if sol["wobble_pct"] > 25:
        raise ToolProblem(f"the flow did not settle: the answer still moves by {sol['wobble_pct']:.0f} % after {sol['iterations']} iterations. A steady calculation may not exist here (vortices that shed, jets that flap). "
                          "Try mirror for a symmetric body, a longer duct before the outlet, a smaller cell_mm or more minutes")
    if not sol["settled"]:
        warn.append(f"not fully settled: the answer still moves by {sol['wobble_pct']:.1f} % after {sol['iterations']} iterations" + (", stopped by `minutes`" if sol["late"] else "") + ". It is the average over the last of them")
    if change > 10:
        warn.append(f"the answer moved by {change:.0f} % between the two meshes: give a smaller cell_mm than {h / (1 if inside else 8):.3g} and compare")
    if z["mesh"]["nonortho"] > 78:
        warn.append(f"some cells are badly bent ({z['mesh']['nonortho']:.0f} degrees), usually at a sharp wedge in the shape")
    fast = _series(case, "fastest")
    out = dict(max_speed_m_s=float(fast[-1, -1]) if len(fast) else None, reynolds=re_, turbulence="laminar" if g["laminar"] else "sst", converged=bool(sol["settled"]), mesh_change_pct=change, wobble_pct=sol["wobble_pct"], iterations=sol["iterations"],
               cells=z["mesh"]["cells"], cell_mm=h if inside else h / 8, density_kg_m3=rho)
    yp = _series(case, "yPlus") if not g["laminar"] else []
    if len(yp):
        out["y_plus"] = float(yp[-1, -1])
    if inside:
        names = list(op)
        q = r["flow"]
        rows = {}
        for k in names:
            o = r["open"][k]
            rows[k] = dict(flow_m3h=o["flow"] * 3600, share=abs(o["flow"]) / q if q else 0.0, pressure_pa=o["static"], total_pa=o["total"], speed_m_s=abs(o["flow"]) / op[k]["area"] * 1e6)
        first = dict(drop_pa=r["drop"], drop_room_pa=r["room"], flow_m3h=q * 3600, openings=rows, flow_lost_pct=r["lost"] * 100)
        if r["lost"] > 0.01:
            warn.append(f"{r['lost'] * 100:.1f} % of the flow got lost in the calculation: it has not converged")
        across = dh / h
        if across < 7 and cell_mm is None:
            warn.append(f"only {across:.0f} cells across the narrowest opening or passage ({dh:.3g} mm): the space is large for its details. Cut it into pieces, or give cell_mm and more minutes")
        if g["filters"]:
            fr = []
            for i in range(len(g["filters"])):
                av, cv = _series(case, f"f{i}_volAverage"), _series(case, f"f{i}_CoV")
                fr.append(dict(speed_m_s=math.sqrt(float(av[-1, -1])) if len(av) else None, spread_pct=float(cv[-1, -1]) * 50 if len(cv) else None))
            first["filters"] = fr
        vals = sol["key"]["pressure"] * abs(r["drop"])
    else:
        k = 2.0 if g["mirror"] else 1.0
        F = np.array([r[a] for a in "xyz"]) * k
        if g["mirror"]:
            F["xyz".index(g["mirror"])] = 0.0
        q = rho / 2 * speed ** 2 * g["area"] / 1e6
        e = g["wind"] / speed
        drag = float(F @ e)
        up = np.array([0, 0, 1.0]) - e[2] * e
        lift = float(F @ up / np.linalg.norm(up)) if np.linalg.norm(up) > 1e-6 else 0.0
        sv = np.cross(up, e)
        side = float(F @ sv / np.linalg.norm(sv)) if np.linalg.norm(up) > 1e-6 else 0.0
        first = dict(drag_n=drag, lift_n=lift, side_n=side, force_n=[float(x) for x in F], cd=drag / q, cl=lift / q, front_mm2=g["area"])
        if not g["laminar"] and drag / q < 0.25:
            warn.append("a slender shape: most of its drag is friction in a layer much thinner than these cells, so take the drag as good to about 30 %. For wings use d.tools.foil")
        vals = (np.stack([sol["w"][a] for a in "xyz"], 1) @ e) * k
    n = len(vals)
    pick = np.unique(np.linspace(0, n - 1, min(n, 60)).astype(int))
    files, along = _after(case, g, work, lines, cut)
    log = along.pop("_log", "")
    if len(files) < 2:
        warn.append(f"no picture of the {'slice' if 'speed.glb' not in files else 'walls'}: {log[-160:]}")
    missing = [k for k in lines or {} if k not in along]
    if missing:
        warn.append(f"nothing along {', '.join(missing)}: the line has to run through the fluid")
    import shutil
    for c in ("coarse", "fine"):
        shutil.rmtree(work / c, ignore_errors=True)
    return dict(**first, **out, **{k: v for k, v in along.items() if k.endswith("_range")}, lines={k: v for k, v in along.items() if not k.endswith("_range")}, history=dict(iteration=[int(i) + 1 for i in pick], value=[float(vals[i]) for i in pick]),
                files=files, warnings=warn)


def _fields_keep_u(case: Path) -> None:
    """potentialFoam leaves its phi behind; the solver makes its own."""
    for f in ("phi", "Phi"):
        (case / "0" / f).unlink(missing_ok=True)


def _lines(lines) -> dict:
    out = {}
    for k, v in (lines or {}).items():
        try:
            a, b = (np.array([float(x) for x in p]) for p in v)
            assert a.shape == b.shape == (3,) and re.fullmatch(r"[A-Za-z]\w{0,24}", k) and np.linalg.norm(a - b) > 0
        except (TypeError, ValueError, AssertionError):
            raise ToolProblem(f"lines['{k}'] is [(x, y, z), (x, y, z)] in mm, from one point to another, with a short name of letters and digits") from None
        out[k] = (a, b)
    return out


def cases(call) -> list[Case]:
    return []


TOOL = Tool(id="flow", title="Air and liquid flow in 3D", field="fluid", call=flow, engine="OpenFOAM", licence="GPL-3.0", url="https://www.openfoam.com", version=_version, install="apt install openfoam", cases=cases,
            example='''...''', limits="")
