"""From the shapes a design program drew to what people need: STEP and STL per part, one 3D model for the studio, masses, sizes, a flat drawing for cut parts, and which parts bump into each other."""
from __future__ import annotations

import itertools
from pathlib import Path

import numpy as np

from . import materials, mesh as M
from .design import DesignError

MAX_TRIANGLES = 600_000                               # of the whole model: it has to open on a phone
BOUGHT_COLOUR = {"bought": "#8C9098", "module": "#1F6B43", "fastener": "#4A4C52", "wire": "#B3231F"}


def _mesh(shape, tol: float):
    """(vertices, faces) of a build123d solid or a trimesh mesh."""
    if hasattr(shape, "wrapped"):
        return M.tessellate(shape, tol, 0.35)
    if hasattr(shape, "vertices") and hasattr(shape, "faces"):
        return M.weld(np.asarray(shape.vertices, float), np.asarray(shape.faces, np.int64))
    raise DesignError(f"a part needs a build123d solid or a trimesh mesh, got {type(shape).__name__}")


def _solid(shape, key: str):
    """What a builder context or a sketch returned, as one shape that has a volume."""
    if hasattr(shape, "part") and not hasattr(shape, "wrapped"):                              # `with BuildPart() as p` was passed itself
        shape = shape.part
    if shape is None or materials.volume_mm3(shape) < 1e-6:
        raise DesignError(f"part '{key}' has no volume: it is empty, a surface or a sketch")
    return shape


def _flat(shape, thickness_dir=None):
    """The outline of a sheet part: its largest flat face, as (outer, [holes]) polylines in mm, and the thickness."""
    faces = [f for f in shape.faces() if str(f.geom_type).endswith("PLANE")]
    if not faces:
        return None
    f = max(faces, key=lambda f: f.area)
    from build123d import Plane
    local = Plane(f).to_local_coords(f)
    t = materials.volume_mm3(shape) / f.area
    return local, t


def build(d) -> dict:
    """Write the files of every part and fill in volume, mass and size. Returns what the check and the manifest need."""
    out: Path = d.out
    (out / "parts").mkdir(parents=True, exist_ok=True)
    nodes, meshes, world, tri = [], {}, [], 0
    drawn = [(k, p, d._shapes[k], True) for k, p in d.r["parts"].items()] + [(k, b, d._shapes[k], False) for k, b in d.r["bought"].items() if d._shapes.get(k) is not None]
    for key, p, shape, own in drawn:
        shape = _solid(shape, key)
        diag = _diagonal(shape)
        v, f = _mesh(shape, max(min(diag * 0.0012, 0.12), 0.008))
        vol, area, cen, _ = M.mass_props(v, f)
        lo, hi = v.min(0), v.max(0)
        p.update(volume_mm3=round(abs(vol), 3), area_mm2=round(area, 2), centre=[round(float(x), 4) for x in cen], box=[[round(float(x), 4) for x in lo], [round(float(x), 4) for x in hi]], triangles=len(f))
        name = key.replace("/", "-")
        files = {}
        if own:
            if hasattr(shape, "wrapped"):
                from build123d import export_step
                export_step(shape, str(out / "parts" / f"{name}.step"))
                files["step"] = f"parts/{name}.step"
            M.write_stl(out / "parts" / f"{name}.stl", v, f)
            files["stl"] = f"parts/{name}.stl"
            if p["mass_g"] is None:
                p["mass_g"] = round(materials.mass_g(shape, p), 3)
            else:
                p["mass_given"] = True
            if p["kind"] == "cut" and hasattr(shape, "wrapped"):
                flat = _flat(shape)
                if flat is None:
                    raise DesignError(f"part '{key}' is made by cutting and has no flat face to cut from a sheet")
                from build123d import ExportDXF, Unit
                x = ExportDXF(unit=Unit.MM)
                x.add_shape(flat[0])
                x.write(str(out / "parts" / f"{name}.dxf"))
                files["dxf"], p["sheet_mm"] = f"parts/{name}.dxf", round(flat[1], 3)
        budget = max(diag * 0.0012, 0.02)
        view = M.light(v, f, budget) if len(f) > 3000 and _closed(v, f) else M.split_normals(v, f)
        tri += len(view[2]) * len(p["places"])
        colour = p["colour"] or (materials.get(p["material"]).get("colour", "#7FA83C") if own else BOUGHT_COLOUR[p["kind"]])
        meshes[key] = [(*view, colour)]
        for i, T in enumerate(p["places"]):
            nodes.append((f"part:{key}" if i == 0 else f"part:{key}.{i + 1}", key, T, dict(part=f"part:{key}", copy=i + 1)))
            world.append((key, i, v, f, np.array(T, float).reshape(4, 4)))
        files["glb"] = f"part:{key}"
        p["files"] = files
    if tri > MAX_TRIANGLES:
        raise DesignError(f"the model has {tri:,} triangles, more than {MAX_TRIANGLES:,}: leave out threads, knurls and other small detail, or draw fewer copies")
    doc = dict(triangles=tri, overlaps=[], checked=0)
    if nodes:
        M.write_glb(out / "assembly.glb", nodes, meshes, dict(units="mm", up="z"))
        allv = np.vstack([v @ T[:3, :3].T + T[:3, 3] for _, _, v, _, T in world])
        doc["box"] = [allv.min(0).round(3).tolist(), allv.max(0).round(3).tolist()]
        doc.update(overlaps_of(d, world))
        _assembly_step(d, drawn, out)
    return doc


def _diagonal(shape) -> float:
    if hasattr(shape, "bounding_box"):
        s = shape.bounding_box().size
        return float((s.X ** 2 + s.Y ** 2 + s.Z ** 2) ** 0.5)
    return float(np.linalg.norm(np.ptp(np.asarray(shape.vertices), axis=0)))


def _closed(v, f) -> bool:
    e = np.sort(np.vstack([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    _, n = np.unique(e, axis=0, return_counts=True)
    return bool((n == 2).all())


def overlaps_of(d, world, tol_mm3: float = 1.0) -> dict:
    """Pairs of parts that share space, by more than 1 mm3 and 0.02 % of the smaller one."""
    import manifold3d as m3
    solids, boxes, bad = [], [], []
    for key, i, v, f, T in world:
        w = v @ T[:3, :3].T + T[:3, 3]
        s = m3.Manifold(m3.Mesh64(vert_properties=np.ascontiguousarray(w), tri_verts=np.ascontiguousarray(f).astype(np.uint64)))
        if s.status() != m3.Error.NoError or s.is_empty():
            bad.append(key)
            s = None
        solids.append(s); boxes.append((w.min(0), w.max(0)))
    found, n = {}, 0
    for a, b in itertools.combinations(range(len(world)), 2):
        if solids[a] is None or solids[b] is None or (boxes[a][0] > boxes[b][1] - 0.01).any() or (boxes[b][0] > boxes[a][1] - 0.01).any():
            continue
        n += 1
        vol = (solids[a] ^ solids[b]).volume()
        if vol > max(tol_mm3, 2e-4 * min(solids[a].volume(), solids[b].volume())):
            ka, kb = world[a][0], world[b][0]
            why = d._overlaps.get(frozenset((ka, kb)))
            k = tuple(sorted((ka, kb)))
            if k not in found or found[k]["mm3"] < vol:
                found[k] = dict(a=ka, b=kb, mm3=round(vol, 2), meant=why or "")
    return dict(overlaps=sorted(found.values(), key=lambda o: (bool(o["meant"]), -o["mm3"])), checked=n, open_meshes=sorted(set(bad)))


def _assembly_step(d, drawn, out: Path) -> None:
    """The whole thing as one STEP file, for any CAD program. Left out when it would be huge or has parts that are only meshes."""
    from build123d import Compound, Location, export_step
    from build123d import gp_Trsf
    kids = []
    for key, p, shape, _ in drawn:
        if not hasattr(shape, "wrapped"):
            return
        for T in p["places"][:60]:
            t = gp_Trsf()
            t.SetValues(*T[:12])
            c = shape.moved(Location(t))
            c.label = key
            kids.append(c)
    if len(kids) <= 200:
        export_step(Compound(children=kids, label=d.name or "design"), str(out / "assembly.step"))
