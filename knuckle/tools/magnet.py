"""Magnets and coils: field, force, inductance. Formulas (magpylib) in air, finite elements (gmsh and GetDP) as soon as there is steel."""
from __future__ import annotations

import math
import re
from pathlib import Path

from . import Case, Tool, ToolProblem, command, first_version, package_version, run

MU0 = 4e-7 * math.pi
# remanence T and intrinsic coercivity kA/m at 20 °C, change of both per kelvin, usual limit °C, density g/cm3. Middle of the ranges that magnet makers publish for each grade
GRADES = {"N35": (1.19, 955, -0.0012, -0.006, 80, 7.5), "N38": (1.24, 955, -0.0012, -0.006, 80, 7.5), "N42": (1.30, 955, -0.0012, -0.006, 80, 7.5), "N45": (1.35, 955, -0.0012, -0.006, 80, 7.5),
          "N48": (1.40, 915, -0.0012, -0.006, 80, 7.5), "N50": (1.43, 875, -0.0012, -0.006, 70, 7.5), "N52": (1.45, 875, -0.0012, -0.006, 65, 7.5),
          "N35H": (1.19, 1353, -0.0012, -0.006, 120, 7.5), "N42H": (1.30, 1353, -0.0012, -0.006, 120, 7.5), "N42SH": (1.30, 1592, -0.0012, -0.0055, 150, 7.5),
          "SMCO": (1.05, 1500, -0.00035, -0.003, 300, 8.4), "FERRITE": (0.39, 240, -0.002, 0.003, 250, 4.9), "BONDED": (0.68, 700, -0.001, -0.004, 120, 6.0)}
MU_R = 1.05                                               # of every one of these, along the direction of magnetisation
# B(H) of low-carbon steel 1010 as used in many field programs, and of non-oriented electrical steel of the M-27 kind: typical curves, H in A/m, B in T
STEELS = {"mild steel": [(238.7, 0.2003), (318.3, 0.3204), (358.1, 0.40045), (437.7, 0.50055), (477.5, 0.5606), (636.6, 0.7908), (795.8, 0.931), (1114.1, 1.1014), (1273.2, 1.2016), (1591.5, 1.302),
                         (2228.2, 1.4028), (3183.1, 1.524), (4774.6, 1.626), (6366.2, 1.698), (7957.7, 1.73), (15915.5, 1.87), (31831, 1.99), (47746.5, 2.04), (63662, 2.07), (79577.5, 2.095),
                         (159155, 2.2), (318310, 2.4)],
          "electrical steel": [(40, 0.2), (55, 0.4), (70, 0.6), (90, 0.8), (125, 1.0), (200, 1.2), (450, 1.4), (1500, 1.55), (4000, 1.68), (10000, 1.82), (25000, 1.97), (60000, 2.08), (150000, 2.22), (318310, 2.44)]}
KNOWN = {"magnet": {"id", "kind", "shape", "d_mm", "hole_mm", "h_mm", "size_mm", "at", "axis", "grade", "br_t", "flip"},
         "coil": {"id", "kind", "d_mm", "hole_mm", "h_mm", "turns", "amps", "at", "axis", "wire_mm"},
         "steel": {"id", "kind", "d_mm", "hole_mm", "h_mm", "at", "material", "mu_r"}, "wire": {"id", "kind", "points", "amps"}, "wall": {"id", "kind", "z_mm"}}


# ------------------------------------------------------------------ what was asked
def _parts(parts, temp_c: float) -> tuple[list[dict], list[str]]:
    if not isinstance(parts, (list, tuple)) or not parts:
        raise ToolProblem("parts is a list such as [{'id': 'm', 'kind': 'magnet', 'd_mm': 10, 'h_mm': 5, 'grade': 'N42'}]")
    out, warn, ids = [], [], set()
    for i, p in enumerate(parts):
        if not isinstance(p, dict) or p.get("kind") not in KNOWN:
            raise ToolProblem(f"part {i + 1} needs a 'kind': {', '.join(KNOWN)}")
        k, name = p["kind"], str(p.get("id", f"{p['kind']}{i + 1}"))
        if name in ids:
            raise ToolProblem(f"two parts are called '{name}'")
        ids.add(name)
        extra = set(p) - KNOWN[k]
        if extra:
            raise ToolProblem(f"'{name}': a {k} has no {', '.join(sorted(extra))}. It takes {', '.join(sorted(KNOWN[k] - {'id', 'kind'}))}")
        q = dict(id=name, kind=k, at=[float(x) / 1000 for x in p.get("at", (0, 0, 0))])
        ax = [float(x) for x in p.get("axis", (0, 0, 1))]
        n = math.hypot(*ax)
        if len(q["at"]) != 3 or len(ax) != 3 or n == 0:
            raise ToolProblem(f"'{name}': at is its middle (x, y, z) in mm, axis a direction (x, y, z)")
        q["axis"] = [x / n for x in ax]
        if k == "wall":
            q["z"] = float(p.get("z_mm", 0)) / 1000
        elif k == "wire":
            pts = [[float(x) / 1000 for x in r] for r in p.get("points", [])]
            if len(pts) < 2 or any(len(r) != 3 for r in pts):
                raise ToolProblem(f"'{name}': a wire needs points=[(x, y, z), (x, y, z), ...] in mm")
            q |= dict(points=pts, amps=float(p.get("amps", 0)))
        else:
            shape = p.get("shape", "block" if "size_mm" in p else "cylinder") if k == "magnet" else "cylinder"
            if shape not in ("cylinder", "ring", "block", "sphere"):
                raise ToolProblem(f"'{name}': shape is cylinder, ring, block or sphere")
            q["shape"] = "cylinder" if shape == "ring" else shape
            need = {"cylinder": ("d_mm", "h_mm"), "block": ("size_mm",), "sphere": ("d_mm",)}[q["shape"]]
            lost = [x for x in need if x not in p]
            if lost:
                raise ToolProblem(f"'{name}' needs {' and '.join(lost)}")
            if q["shape"] == "block":
                q["size"] = [float(x) / 1000 for x in p["size_mm"]]
                if len(q["size"]) != 3 or min(q["size"]) <= 0:
                    raise ToolProblem(f"'{name}': size_mm is (x, y, z), all above 0")
                vol = math.prod(q["size"])
            elif q["shape"] == "sphere":
                q["ro"] = float(p["d_mm"]) / 2000
                vol = 4 / 3 * math.pi * q["ro"] ** 3
            else:
                q |= dict(ro=float(p["d_mm"]) / 2000, ri=float(p.get("hole_mm", 0)) / 2000, h=float(p["h_mm"]) / 1000)
                if not q["ro"] > q["ri"] >= 0 or q["h"] <= 0:
                    raise ToolProblem(f"'{name}': d_mm has to be larger than hole_mm, and h_mm above 0")
                vol = math.pi * (q["ro"] ** 2 - q["ri"] ** 2) * q["h"]
            q["vol"] = vol
        if k == "magnet":
            g = str(p.get("grade", "")).upper()
            if "br_t" in p:
                q |= dict(br=float(p["br_t"]), hcj=None, rho=7.5)
            elif g in GRADES:
                br, hcj, ab, ah, hot, rho = GRADES[g]
                q |= dict(br=br * (1 + ab * (temp_c - 20)), hcj=hcj * 1e3 * max(0.0, 1 + ah * (temp_c - 20)), rho=rho)
                if temp_c > hot:
                    warn.append(f"{temp_c:g} °C is over the usual limit of {hot} °C for {g}: part of '{name}''s magnetisation is lost for good")
            else:
                raise ToolProblem(f"'{name}' needs a grade ({', '.join(GRADES)}) or br_t, its remanence in tesla")
            q["sign"] = -1.0 if p.get("flip") else 1.0
        if k == "coil":
            if "turns" not in p or q["ri"] <= 0:
                raise ToolProblem(f"the coil '{name}' needs turns, d_mm (outside), hole_mm (inside, above 0), h_mm and amps")
            q |= dict(turns=float(p["turns"]), amps=float(p.get("amps", 0)), wire=float(p.get("wire_mm", 0)))
            area = (q["ro"] - q["ri"]) * q["h"] * 1e6
            if q["wire"]:
                fill = q["turns"] * math.pi * q["wire"] ** 2 / 4 / area
                if fill > 0.75:
                    warn.append(f"coil '{name}': {q['turns']:g} turns of {q['wire']:g} mm fill {fill * 100:.0f} % of the winding with copper. About 60 % is what a neat winding reaches, 75 % a perfect one")
        if k == "steel":
            mat = str(p.get("material", "mild steel")).lower()
            if "mu_r" in p:
                q["mu"] = float(p["mu_r"])
            elif mat not in STEELS:
                raise ToolProblem(f"'{name}': material is {', '.join(STEELS)}, or give mu_r for a steel that never saturates")
            q["mat"] = mat
        out.append(q)
    return out, warn


# ------------------------------------------------------------------ in air: magpylib
def _source(m, q: dict, mirror: float | None = None):
    """The magpylib object of a part. A coil is a set of thin tubes carrying current, which magnetised cylinders describe exactly. mirror: height of a steel wall, for the image behind it."""
    import numpy as np
    from scipy.spatial.transform import Rotation
    at, ax, s = np.array(q.get("at", (0, 0, 0)), float), np.array(q["axis"], float), 1.0
    if mirror is not None:                                                                    # the image of a dipole behind steel: same height below, sideways part reversed
        at = at * [1, 1, -1] + [0, 0, 2 * mirror]
        ax = ax * [-1, -1, 1]
    if q["kind"] == "wire":
        pts = np.array(q["points"])
        if mirror is not None:
            pts, s = pts * [1, 1, -1] + [0, 0, 2 * mirror], 1.0                               # a current along the wall runs the same way in the image, one towards it too
            return m.current.Polyline(current=q["amps"], vertices=pts * [1, 1, 1])
        return m.current.Polyline(current=q["amps"], vertices=pts)
    z = np.array([0, 0, 1.0])
    c = np.cross(z, ax)
    rot = Rotation.from_rotvec(c / np.linalg.norm(c) * math.acos(np.clip(ax[2], -1, 1))) if np.linalg.norm(c) > 1e-12 else Rotation.from_rotvec([math.pi, 0, 0] if ax[2] < 0 else [0, 0, 0])
    if q["kind"] == "magnet":
        J = (0, 0, q["br"] * q["sign"])
        if q["shape"] == "block":
            if mirror is not None and abs(abs(ax[2]) - 1) > 1e-9:
                raise ToolProblem(f"'{q['id']}': next to a wall, a block magnet has to be magnetised straight at the wall (axis (0, 0, 1))")
            return m.magnet.Cuboid(polarization=J, dimension=q["size"], position=at, orientation=rot)
        if q["shape"] == "sphere":
            return m.magnet.Sphere(polarization=J, diameter=2 * q["ro"], position=at, orientation=rot)
        if q["ri"] > 0:
            return m.magnet.CylinderSegment(polarization=J, dimension=(q["ri"], q["ro"], q["h"], 0, 360), position=at, orientation=rot)
        return m.magnet.Cylinder(polarization=J, dimension=(2 * q["ro"], q["h"]), position=at, orientation=rot)
    n = max(1, min(16, round((q["ro"] - q["ri"]) / q["ri"] * 12)))
    r = q["ri"] + (q["ro"] - q["ri"]) * (np.arange(n) + 0.5) / n
    J = MU0 * q["turns"] * q["amps"] / n / q["h"]
    return m.Collection(*[m.magnet.Cylinder(polarization=(0, 0, J), dimension=(2 * x, q["h"]), position=at, orientation=rot) for x in r])


def _loops(m, q: dict, k: float):
    """A coil as single loops, for the force on it."""
    import numpy as np
    from scipy.spatial.transform import Rotation
    nr, nz = max(1, round(3 * k * (q["ro"] - q["ri"]) / q["ri"])), max(3, round(8 * k * min(4, max(0.5, q["h"] / q["ro"]))))
    ax = np.array(q["axis"])
    c = np.cross([0, 0, 1.0], ax)
    rot = Rotation.from_rotvec(c / np.linalg.norm(c) * math.acos(np.clip(ax[2], -1, 1))) if np.linalg.norm(c) > 1e-12 else Rotation.from_rotvec([math.pi, 0, 0] if ax[2] < 0 else [0, 0, 0])
    out = []
    for r in q["ri"] + (q["ro"] - q["ri"]) * (np.arange(nr) + 0.5) / nr:
        for z in q["h"] * ((np.arange(nz) + 0.5) / nz - 0.5):
            out.append(m.current.Circle(current=q["turns"] * q["amps"] / nr / nz, diameter=2 * r, position=np.array(q["at"]) + rot.apply([0, 0, z]), orientation=rot))
    return out


def _air_force(m, ps: list[dict], body: list[str], shift, k: float):
    """Force N and torque Nm on the parts in `body`, moved by `shift`, from all the others and from the image in a wall."""
    import numpy as np
    moved = [dict(p, at=[a + b for a, b in zip(p["at"], shift)]) if p["id"] in body and p["kind"] != "wire" else dict(p, points=[[a + b for a, b in zip(r, shift)] for r in p["points"]]) if p["id"] in body else p
             for p in ps if p["kind"] != "wall"]
    wall = next((p["z"] for p in ps if p["kind"] == "wall"), None)
    src = [_source(m, p) for p in moved if p["id"] not in body]
    if wall is not None:
        _over_wall(moved, wall)
        src += [_source(m, p, wall) for p in moved]
    if not src:
        raise ToolProblem("force_on names every part, so there is nothing left to pull on it")
    F, T = np.zeros(3), np.zeros(3)
    mine = [p for p in moved if p["id"] in body]
    mid = np.mean([p["at"] if p["kind"] != "wire" else np.mean(p["points"], 0) for p in mine], 0)
    for p in mine:
        if p["kind"] == "coil":
            for o in _loops(m, p, k):
                f, t = m.getFT(src, o, meshing=int(48 * k), pivot=mid)
                F, T = F + np.reshape(f, (-1, 3)).sum(0), T + np.reshape(t, (-1, 3)).sum(0)
            continue
        o = _source(m, p)
        f, t = m.getFT(src, o, meshing=int(700 * k ** 3) if p["kind"] == "magnet" else int(200 * k), pivot=mid)
        F, T = F + np.reshape(f, (-1, 3)).sum(0), T + np.reshape(t, (-1, 3)).sum(0)
    return F, T


def _over_wall(ps, wall: float) -> None:
    for p in ps:
        if p["kind"] == "wire":
            low = min(r[2] for r in p["points"])
        else:
            half = p["size"] if p.get("shape") == "block" else None
            low = p["at"][2] - (half[2] / 2 if half else p["ro"] if p["shape"] == "sphere" else p["h"] / 2 * abs(p["axis"][2]) + p["ro"] * math.sqrt(max(0, 1 - p["axis"][2] ** 2)))
        if low < wall + 1e-9:
            raise ToolProblem(f"'{p['id']}' touches or passes the wall at z = {wall * 1000:g} mm. Everything sits above it with a gap: a coat of paint is 0.05 to 0.1 mm")


def _mutual(a: dict, b: dict, apart: float) -> float:
    """Inductance between two windings on one axis, or of one winding with itself, in henry: Maxwell's formula for circular filaments, summed over the windings."""
    import numpy as np
    from scipy.special import ellipe, ellipk

    def cut(q):
        w = q["ro"] - q["ri"]
        nr = max(1, min(12, round(24 * w / (w + q["h"]))))
        nz = max(1, min(60, round(nr * q["h"] / w)))
        r, z = np.meshgrid(q["ri"] + w * (np.arange(nr) + 0.5) / nr, q["h"] * ((np.arange(nz) + 0.5) / nz - 0.5))
        return r.ravel(), z.ravel(), w / nr, q["h"] / nz
    r1, z1, dr, dz = cut(a)
    r2, z2, _, _ = cut(b)
    R1, R2, D = r1[:, None], r2[None], (z1[:, None] - z2[None] + apart)
    same = a is b
    k2 = 4 * R1 * R2 / ((R1 + R2) ** 2 + D ** 2)
    if same:
        np.fill_diagonal(k2, 0.5)
    k = np.sqrt(k2)
    M = MU0 * np.sqrt(R1 * R2) * ((2 / k - k) * ellipk(k2) - 2 / k * ellipe(k2))
    if same:
        np.fill_diagonal(M, MU0 * r1 * (np.log(8 * r1 / (0.2235 * (dr + dz))) - 2))
    return float(M.mean() * a["turns"] * b["turns"])


# ------------------------------------------------------------------ with steel: gmsh + GetDP, a slice that is turned round the z axis
PRO = """
Group {{ Air = Region[1]; Inf = Region[2]; Axis = Region[3]; Ext = Region[4]; Mag = Region[{{{mag}}}]; Coil = Region[{{{coil}}}]; NL = Region[{{{nl}}}]; Lin = Region[{{1, 2{lin}}}];
  Dom = Region[{{Lin, NL}}]; Body = Region[{{{body}}}]; Rest = Region[{{{rest}}}]; }}
Function {{ mu0 = 4e-7*Pi; nu[Region[{{1, 2{coil_c}}}]] = 1/mu0;
{laws}
}}
Jacobian {{ {{ Name Vol; Case {{ {{ Region Inf; Jacobian VolAxiSquSphShell{{{R:.10g}, {Rx:.10g}}}; }} {{ Region All; Jacobian VolAxiSqu; }} }} }} {{ Name Flat; Case {{ {{ Region All; Jacobian Vol; }} }} }} }}
Integration {{ {{ Name I1; Case {{ {{ Type Gauss; Case {{ {{ GeoElement Triangle; NumberOfPoints 6; }} {{ GeoElement Line; NumberOfPoints 4; }} }} }} }} }} }}
Constraint {{ {{ Name a; Case {{ {{ Region Axis; Value 0; }} {{ Region Ext; Value 0; }} }} }}
  {{ Name g; Case {{ {{ Region Body; Value 1; }} {{ Region Rest; Value 0; }} {{ Region Inf; Value 0; }} }} }} }}
FunctionSpace {{
  {{ Name A; Type Form1P; BasisFunction {{ {{ Name s; NameOfCoef a1; Function BF_PerpendicularEdge; Support Dom; Entity NodesOf[All]; }}
      {{ Name s2; NameOfCoef a2; Function BF_PerpendicularEdge_2E; Support Dom; Entity EdgesOf[All]; }} }}
    Constraint {{ {{ NameOfCoef a1; EntityType NodesOf; NameOfConstraint a; }} {{ NameOfCoef a2; EntityType EdgesOf; NameOfConstraint a; }} }} }}
  {{ Name G; Type Form0; BasisFunction {{ {{ Name s; NameOfCoef g; Function BF_Node; Support Dom; Entity NodesOf[All]; }} }} Constraint {{ {{ NameOfCoef g; EntityType NodesOf; NameOfConstraint g; }} }} }} }}
Formulation {{ {{ Name M; Type FemEquation; Quantity {{ {{ Name a; Type Local; NameOfSpace A; }} {{ Name g; Type Local; NameOfSpace G; }} }} Equation {{
    Galerkin {{ [ nu[{{d a}}] * Dof{{d a}}, {{d a}} ]; In Dom; Jacobian Vol; Integration I1; }}
    {newton}
    {magnets}
    {currents}
    Galerkin {{ [ Dof{{d g}}, {{d g}} ]; In Dom; Jacobian Flat; Integration I1; }} }} }} }}
Resolution {{ {{ Name R; System {{ {{ Name S; NameOfFormulation M; }} }} Operation {{ InitSolution[S]; {solve} SaveSolution[S]; }} }} }}
PostProcessing {{ {{ Name Q; NameOfFormulation M; Quantity {{
    {{ Name b; Value {{ Term {{ [ {{d a}} ]; In Dom; Jacobian Vol; }} }} }}
    {{ Name f; Value {{ Integral {{ [ 2*Pi/mu0 * ( 0.5*SquNorm[{{d a}}]*CompY[{{d g}}] - ({{d g}}*{{d a}})*CompY[{{d a}}] ) ]; In Air; Jacobian Vol; Integration I1; }} }} }}
    {link} }} }} }}
PostOperation {{ {{ Name O; NameOfPostProcessing Q; Operation {{ Print[ b, OnElementsOf Dom, File "be.txt", Format Table ]; Print[ f[Air], OnGlobal, File "f.txt", Format Table ]; {prints} }} }} }}
"""


def _slice(work: Path, name: str, ps: list[dict], body: list[str], points, detail: float) -> dict:
    """One solution. Lengths in metres, the middle of everything at z = 0. -> force N on `body`, B at (r, z) points, flux linkage of the coils, B in the parts, and the mesh with its field."""
    import gmsh
    import numpy as np
    w = work / name
    w.mkdir(exist_ok=True)
    zs = [z for p in ps for z in (p["at"][2] - p["h"] / 2, p["at"][2] + p["h"] / 2)]
    z0 = (min(zs) + max(zs)) / 2
    box = [(p["ri"], p["ro"], p["at"][2] - p["h"] / 2 - z0, p["at"][2] + p["h"] / 2 - z0) for p in ps]
    big = max(math.hypot(r2, max(abs(a), abs(b))) for _, r2, a, b in box)
    far = max((math.hypot(r, z - z0) for r, z in points), default=0)
    R = max(3.0 * big, 1.1 * far)
    small = min(min(b[1] - b[0], b[3] - b[2]) for b in box)
    gmsh.initialize(interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("General.NumThreads", 1)
        gmsh.model.add("m")
        o = gmsh.model.occ
        half = o.addRectangle(0, -2 * R, 0, 2 * R, 4 * R)
        discs, _ = o.intersect([(2, o.addDisk(0, 0, 0, 1.25 * R, 1.25 * R)), (2, o.addDisk(0, 0, 0, R, R))], [(2, half)])
        rects = [(2, o.addRectangle(b[0], b[2], 0, b[1] - b[0], b[3] - b[2])) for b in box]
        _, where = o.fragment(discs, rects)
        o.synchronize()
        own = {t: i for i in range(len(ps)) for _, t in where[len(discs) + i]}
        groups: dict[int, list[int]] = {}
        for _, t in gmsh.model.getEntities(2):
            e = gmsh.model.getBoundingBox(2, t)
            groups.setdefault(100 + own[t] if t in own else 2 if max(abs(e[1]), abs(e[4])) > 1.1 * R else 1, []).append(t)
        axis, ext = [], []
        for _, t in gmsh.model.getEntities(1):
            a, b = gmsh.model.getParametrizationBounds(1, t)
            x = gmsh.model.getValue(1, t, [(a[0] + b[0]) / 2])
            if abs(x[0]) < 1e-6 * R:
                axis.append(t)
            elif abs(math.hypot(x[0], x[1]) - 1.25 * R) < 1e-4 * R:
                ext.append(t)
        for k, v in groups.items():
            gmsh.model.addPhysicalGroup(2, v, k)
        gmsh.model.addPhysicalGroup(1, axis, 3)
        gmsh.model.addPhysicalGroup(1, ext, 4)
        F, use = gmsh.model.mesh.field, []

        def area(x1, x2, y1, y2, size):                                                       # `size` inside a box, growing outside it
            t = F.add("Box")
            for k, v in dict(XMin=x1, XMax=x2, YMin=y1, YMax=y2, VIn=size, VOut=R / 6, Thickness=max((R / 6 - size) / 0.25, 1e-9)).items():
                F.setNumber(t, k, v)
            use.append(t)
        for b in box:
            s = detail * min(min(b[1] - b[0], b[3] - b[2]) / 5, max(b[1] - b[0], b[3] - b[2]) / 14)
            area(b[0], b[1], b[2], b[3], s)
            for x in b[:2]:                                                                   # the field changes fastest at the edges
                for y in b[2:]:
                    area(x - s, x + s, y - s, y + s, s / 3)
        for i, a in enumerate(box):                                                           # at least four elements across a gap
            for b in box[:i]:
                dr, dz = max(a[0], b[0]) - min(a[1], b[1]), max(a[2], b[2]) - min(a[3], b[3])
                g = max(dr, dz)
                if g > 1e-9 and min(dr, dz) < 0 and g < small * 3:
                    if dz > dr:
                        area(max(a[0], b[0]) - g, min(a[1], b[1]) + 2 * g, min(a[3], b[3]), max(a[2], b[2]), detail * g / 4)
                    else:
                        area(min(a[1], b[1]), max(a[0], b[0]), max(a[2], b[2]) - 2 * g, min(a[3], b[3]) + 2 * g, detail * g / 4)
        t = F.add("Min")
        F.setNumbers(t, "FieldsList", use)
        F.setAsBackgroundMesh(t)
        for k in ("MeshSizeExtendFromBoundary", "MeshSizeFromPoints", "MeshSizeFromCurvature"):
            gmsh.option.setNumber("Mesh." + k, 0)
        gmsh.option.setNumber("Mesh.Algorithm", 6)
        gmsh.model.mesh.generate(2)
        if len(gmsh.model.mesh.getElementsByType(2)[0]) > 400_000:
            raise ToolProblem("the gap is too thin for the size of the parts: over 400 000 elements. Make the gap larger, or raise detail")
        gmsh.option.setNumber("Mesh.MshFileVersion", 2.2)
        gmsh.write(str(w / "m.msh"))
        tag, xyz, _ = gmsh.model.mesh.getNodes()
        nodes = np.zeros((int(max(tag)) + 1, 2))
        nodes[tag.astype(int)] = xyz.reshape(-1, 3)[:, :2]
    finally:
        gmsh.finalize()
    ids = {k: [100 + i for i, p in enumerate(ps) if p["kind"] == k] for k in ("magnet", "coil", "steel")}
    hard = [100 + i for i, p in enumerate(ps) if p["kind"] == "steel" and "mu" not in p]
    lst = lambda v: ", ".join(map(str, v))
    laws = []
    for i, p in enumerate(ps):
        t = f"Region[{100 + i}]"
        if p["kind"] == "magnet":
            laws.append(f"nu[{t}] = 1/(mu0*{MU_R}); hc[{t}] = Vector[0, {-p['br'] * p['sign'] * p['axis'][2] / (MU0 * MU_R):.10g}, 0];")
        elif p["kind"] == "coil":
            # looking along +z a positive current goes round from +x to +y; in the slice (x = r, y = z) that is into the page, -z of the drawing
            laws.append(f"js[{t}] = Vector[0, 0, {-p['turns'] * p['amps'] * p['axis'][2] / ((p['ro'] - p['ri']) * p['h']):.10g}]; ws[{t}] = {-p['turns'] * p['axis'][2] / ((p['ro'] - p['ri']) * p['h']):.10g};")
        elif "mu" in p:
            laws.append(f"nu[{t}] = 1/(mu0*{p['mu']:.10g});")
        else:
            bh = STEELS[p["mat"]]
            bh = bh + [(bh[-1][0] + (b - bh[-1][1]) / MU0, b) for b in (3.0, 4.0, 6.0, 10.0)]
            tab = [(0.0, bh[0][0] / bh[0][1])] + [(b * b, h / b) for h, b in bh]
            laws.append(f"tab{i}() = {{ {', '.join(f'{x:.9g}, {y:.9g}' for x, y in tab)} }};\nnu[{t}] = InterpolationAkima[SquNorm[$1]]{{tab{i}()}}; dhdb[{t}] = 2*dInterpolationAkima[SquNorm[$1]]{{tab{i}()}}*SquDyadicProduct[$1];")
    pts = [(max(r, 1e-6 * R), z - z0) for r, z in points]
    rest = [100 + i for i, p in enumerate(ps) if p["id"] not in body]
    pro = PRO.format(mag=lst(ids["magnet"]), coil=lst(ids["coil"]), nl=lst(hard), lin="".join(f", {100 + i}" for i in range(len(ps)) if 100 + i not in hard), body=lst([100 + i for i, p in enumerate(ps) if p["id"] in body]),
                     rest=lst(rest), coil_c="".join(f", {t}" for t in ids["coil"]), laws="\n".join(laws), R=R, Rx=1.25 * R,
                     newton="Galerkin { JacNL[ dhdb[{d a}] * Dof{d a}, {d a} ]; In NL; Jacobian Vol; Integration I1; }" if hard else "",
                     magnets="Galerkin { [ hc[], {d a} ]; In Mag; Jacobian Vol; Integration I1; }" if ids["magnet"] else "",
                     currents="Galerkin { [ -js[], {a} ]; In Coil; Jacobian Vol; Integration I1; }" if ids["coil"] else "",
                     solve="IterativeLoop[60, 1e-6, 0.8] { GenerateJac[S]; SolveJac[S]; }" if hard else "Generate[S]; Solve[S];",
                     link="{ Name link; Value { Integral { [ 2*Pi*ws[]*CompZ[{a}] ]; In Coil; Jacobian Vol; Integration I1; } } }" if ids["coil"] else "",
                     prints=" ".join([f'Print[ link[Region[{t}]], OnGlobal, File "link{t}.txt", Format Table ];' for t in ids["coil"]]
                                     + [f'Print[ b, OnPoint {{{r:.10g}, {z:.10g}, 0}}, File "p{k}.txt", Format Table ];' for k, (r, z) in enumerate(pts)]))
    (w / "m.pro").write_text(pro)
    said = run([command("getdp"), "m.pro", "-msh", "m.msh", "-solve", "R", "-pos", "O", "-v", "4"], w, timeout=600, ok_codes=None, env={"OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "OMPI_ALLOW_RUN_AS_ROOT": "1", "OMPI_ALLOW_RUN_AS_ROOT_CONFIRM": "1"})
    if not (w / "f.txt").exists() or re.search(r"^\s*Error", said, re.M):
        raise ToolProblem(f"GetDP could not solve it: {' | '.join(l.strip() for l in said.splitlines() if 'rror' in l)[:400] or said[-400:]}")
    last = lambda f: [float(x) for x in (w / f).read_text().split()]
    settled = "not converge" not in said.lower() and not re.search(r"IterativeLoop did NOT", said)
    E = np.loadtxt(w / "be.txt", ndmin=2)                                                      # type, number, then for each corner x y z and b
    n = (E.shape[1] - 2) // 6
    co = E[:, 2:2 + 3 * 1]
    return dict(raw=E, n=n, co=co, z0=z0, R=R, force=last("f.txt")[-1], links={ps[t - 100]["id"]: last(f"link{t}.txt")[-1] for t in ids["coil"]}, b=[last(f"p{k}.txt")[-3:] for k in range(len(pts))], settled=settled, box=box, said=said)
