"""Print preparation: orientation, plate packing, Bambu project 3MF writing, headless slicing, G-code validation, thumbnails.

NEVER sends or starts a print and never writes G-code: the slicer makes it, `bambu_print.py check` validates it.
Recipe (ARCHITECTURE.md "Printing", memory x1-slicer-cli): flattened system presets, textured PEI plate, zig-zag
(rectilinear) infill never grid; the delivered file is sliced again from itself with no external settings, so what
Bambu Studio reads is exactly what is checked.
"""
from __future__ import annotations
import hashlib, importlib.util, io, json, math, os, re, shutil, subprocess, time, zipfile
from pathlib import Path
from xml.sax.saxutils import quoteattr
import numpy as np

HOME = Path.home()
SLICER = HOME / "bs-test/bambu-studio/AppRun"
TOOLS = HOME / ".claude/tools/bambu"
PRINTER = "Bambu Lab X1 Carbon 0.4 nozzle"
PROCESS = "0.20mm Standard @BBL X1C"
BED_TYPE = "Textured PEI Plate"
FILAMENT_PRESET = {
    "PETG": "Bambu PETG Basic @BBL X1C", "PLA": "Bambu PLA Basic @BBL X1C", "ASA": "Bambu ASA @BBL X1C",
    "PC": "Bambu PC @BBL X1C", "PA6-CF": "Bambu PA6-CF @BBL X1C", "PET-CF": "Bambu PET-CF @BBL X1C",
}
BED = (256.0, 256.0)
MARGIN = 7.0                      # keep-out from the plate edge (skirt and brim live inside it)
GAP = 6.0                         # between footprints
VERSION = "02.08.02.61"

# process defaults written on the project and on every object
DEFAULTS = {"sparse_infill_pattern": "zig-zag", "wall_generator": "arachne", "curr_bed_type": BED_TYPE}


def _load_flatten():
    spec = importlib.util.spec_from_file_location("flatten_preset", TOOLS / "flatten_preset.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ------------------------------------------------------------------------------------------------ orientation
def _rot_up(v):
    """Rotation taking unit vector v (part frame) to +z."""
    v = np.asarray(v, float); v = v / np.linalg.norm(v)
    z = np.array([0, 0, 1.0])
    c = float(v @ z)
    if c > 1 - 1e-9:
        return np.eye(3)
    if c < -1 + 1e-9:
        return np.diag([1.0, -1.0, -1.0])
    k = np.cross(v, z); s = np.linalg.norm(k); k /= s
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + s * K + (1 - c) * K @ K


_UP = {"z_up": (0, 0, 1), "z_down": (0, 0, -1), "x_up": (1, 0, 0), "x_down": (-1, 0, 0), "y_up": (0, 1, 0), "y_down": (0, -1, 0),
       "as_designed": (0, 0, 1), "flip": (0, 0, -1)}


def overhang_score(mesh, rot=np.eye(3), angle_deg=45.0):
    """(overhang area mm2 needing support, bed contact area mm2, height mm) of the mesh turned by rot and dropped to z = 0."""
    v = mesh.vertices @ rot.T
    n = mesh.face_normals @ rot.T
    f = mesh.faces
    tri = v[f]
    z0 = tri[:, :, 2].min()
    zc = tri[:, :, 2].min(axis=1)
    a = mesh.area_faces
    low = zc - z0 < 0.05
    flat = n[:, 2] < -0.995
    over = (n[:, 2] < -math.cos(math.radians(angle_deg))) & ~(low & flat)
    return float(a[over].sum()), float(a[low & flat].sum()), float(tri[:, :, 2].max() - z0)


def choose_orientation(mesh, spec, role_gear: bool):
    """Return (rotation 3x3, label).  spec: Part.print.orientation (str | 3x3 | 4x4 | {'up': vec} | None)."""
    if isinstance(spec, dict) and "up" in spec:
        return _rot_up(spec["up"]), "up=%s" % list(spec["up"])
    if isinstance(spec, (list, tuple)) and len(spec) in (3, 4) and not isinstance(spec[0], (int, float)):
        m = np.array(spec, float)
        return m[:3, :3], "matrix"
    if isinstance(spec, str) and spec in _UP:
        return _rot_up(_UP[spec]), spec
    if role_gear or spec in ("as_designed",):
        return np.eye(3), "as_designed (axis up)"
    best = None
    for name in ("z_up", "z_down", "x_up", "x_down", "y_up", "y_down"):
        r = _rot_up(_UP[name])
        o, c, h = overhang_score(mesh, r)
        score = o - 0.15 * c + 0.02 * h
        if best is None or score < best[0] - 1e-6:
            best = (score, r, name)
    return best[1], best[2] + " (chosen: least overhang)"


# ------------------------------------------------------------------------------------------------ packing
def hull_polygon(vertices_xy):
    from shapely.geometry import MultiPoint
    return MultiPoint(vertices_xy).convex_hull


def pack(polys, usable, gap=GAP):
    """Greedy corner-point packing.  polys: list of shapely polygons about origin (any position).
    usable: shapely polygon of the allowed centre-free region (bed minus margins and exclusions).
    Returns one list per plate of (index, rotation_deg, dx, dy) so that rotated polygon translated by (dx, dy) lies in usable."""
    from shapely import affinity
    from shapely.geometry import box
    order = sorted(range(len(polys)), key=lambda i: -polys[i].convex_hull.area)
    plates = []                                     # each: list of placed polygons with ids
    for i in order:
        base = polys[i]
        done = False
        for pl in plates:
            r = _try_place(base, pl, usable, gap)
            if r:
                pl["items"].append((i,) + r[:3]); pl["polys"].append(r[3]); done = True; break
        if not done:
            pl = {"items": [], "polys": []}
            r = _try_place(base, pl, usable, gap)
            if not r:
                raise ValueError("part %d does not fit on a plate (%.0f x %.0f mm footprint)" % (i, *np.ptp(np.array(base.convex_hull.exterior.coords), axis=0)))
            pl["items"].append((i,) + r[:3]); pl["polys"].append(r[3]); plates.append(pl)
    return [pl["items"] for pl in plates]


def _try_place(base, pl, usable, gap):
    """Bottom-left placement: the first free corner-point or grid position (lowest y, then lowest x) for each rotation, then the best rotation."""
    from shapely import affinity
    from shapely.ops import unary_union
    from shapely.prepared import prep
    minx, miny, maxx, maxy = usable.bounds
    pu = prep(usable)
    occupied = prep(unary_union([q.buffer(gap / 2) for q in pl["polys"]])) if pl["polys"] else None
    best = None
    for rot in (0, 90, 45, 135) if base.bounds[2] - base.bounds[0] > 30 else (0, 90):
        p = affinity.rotate(base, rot, origin=(0, 0))
        b = p.bounds
        w, h = b[2] - b[0], b[3] - b[1]
        step = 4.0
        xs = {minx - b[0] + step * k for k in range(int((maxx - minx - w) / step) + 1)} | {q.bounds[2] + gap - b[0] for q in pl["polys"]}
        ys = {miny - b[1] + step * k for k in range(int((maxy - miny - h) / step) + 1)} | {q.bounds[3] + gap - b[1] for q in pl["polys"]}
        pb = p.buffer(gap / 2)
        found = None
        for y in sorted(ys):
            for x in sorted(xs):
                c = affinity.translate(p, x, y)
                if not pu.contains(c):
                    continue
                if occupied is not None and occupied.intersects(affinity.translate(pb, x, y)):
                    continue
                found = (x, y, c)
                break
            if found:
                break
        if found:
            key = (round(found[2].bounds[3], 1), round(found[2].bounds[2], 1))
            if best is None or key < best[0]:
                best = (key, rot, found[0], found[1], found[2])
    return None if best is None else (best[1], best[2], best[3], best[4])


def usable_region(machine_cfg: dict, margin=MARGIN):
    from shapely.geometry import box, Polygon
    area = machine_cfg.get("printable_area") or ["0x0", "256x0", "256x256", "0x256"]
    pts = [tuple(float(t) for t in a.split("x")) for a in area]
    poly = Polygon(pts).buffer(-margin, join_style=2)
    for ex in [machine_cfg.get("bed_exclude_area")] if machine_cfg.get("bed_exclude_area") else []:
        try:
            q = Polygon([tuple(float(t) for t in a.split("x")) for a in ex]).buffer(margin / 2, join_style=2)
            poly = poly.difference(q)
        except Exception:
            pass
    return poly


# ------------------------------------------------------------------------------------------------ 3MF
_TYPES = ('<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
          '<Default Extension="png" ContentType="image/png"/></Types>')
_RELS = ('<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
         '<Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')


def _object_xml(oid, name, v, f):
    s = io.StringIO()
    s.write(f'<object id="{oid}" name={quoteattr(name)} type="model"><mesh><vertices>')
    for x, y, z in v:
        s.write(f'<vertex x="{x:.4f}" y="{y:.4f}" z="{z:.4f}"/>')
    s.write("</vertices><triangles>")
    for a, b, c in f:
        s.write(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>')
    s.write("</triangles></mesh></object>\n")
    return s.getvalue()


BAD_NAME = re.compile(r'[<>:/\\|?*"&]')


def write_project(path, title, plate_name, objects, project_cfg: dict, thumbnail_png: bytes | None = None):
    """One plate.  objects: [(name, vertices in plate coordinates, faces, {object setting: value})]."""
    for n in [title, plate_name] + [o[0] for o in objects]:
        if BAD_NAME.search(n):
            raise ValueError(f"name Bambu Studio refuses: {n!r}")
    objs, items, cfg, inst = [], [], [], []
    for i, (name, v, f, over) in enumerate(objects, 1):
        objs.append(_object_xml(i, name, v, f))
        items.append(f'<item objectid="{i}" transform="1 0 0 0 1 0 0 0 1 0 0 0" printable="1"/>')
        own = {**DEFAULTS, **over}
        meta = "".join(f'    <metadata key="{k}" value={quoteattr(str(val))}/>\n' for k, val in own.items())
        cfg.append(f'  <object id="{i}">\n    <metadata key="name" value={quoteattr(name)}/>\n    <metadata key="extruder" value="1"/>\n{meta}  </object>')
        inst.append(f'    <model_instance>\n      <metadata key="object_id" value="{i}"/>\n      <metadata key="instance_id" value="0"/>\n'
                    f'      <metadata key="identify_id" value="{1000 + i}"/>\n    </model_instance>')
    model = ('<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" '
             'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:BambuStudio="http://schemas.bambulab.com/package/2021">\n'
             f'<metadata name="Application">BambuStudio-{VERSION}</metadata>\n<metadata name="BambuStudio:3mfVersion">1</metadata>\n'
             f'<metadata name="Title">{title}</metadata>\n<resources>\n{"".join(objs)}</resources>\n<build>\n' + "\n".join(items) + "\n</build>\n</model>\n")
    plate = ('  <plate>\n    <metadata key="plater_id" value="1"/>\n    <metadata key="plater_name" value=%s/>\n    <metadata key="locked" value="false"/>\n%s\n  </plate>'
             % (quoteattr(plate_name), "\n".join(inst)))
    config = '<?xml version="1.0" encoding="UTF-8"?>\n<config>\n%s\n%s\n</config>\n' % ("\n".join(cfg), plate)
    with zipfile.ZipFile(str(path), "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", _TYPES)
        z.writestr("_rels/.rels", _RELS)
        z.writestr("3D/3dmodel.model", model)
        z.writestr("Metadata/model_settings.config", config)
        z.writestr("Metadata/project_settings.config", json.dumps(project_cfg, indent=4))
        if thumbnail_png:
            z.writestr("Metadata/plate_1.png", thumbnail_png)


# ------------------------------------------------------------------------------------------------ slicer
def _run_slicer(args, cwd, timeout=900):
    if not SLICER.exists():
        raise RuntimeError(f"Bambu Studio not found at {SLICER}")
    r = subprocess.run([str(SLICER), *args], cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return r


def base_config(material: str, cache_dir: Path, work: Path, extra_process: dict | None = None) -> tuple[dict, dict]:
    """Studio's own full project config for X1C 0.4 + 0.20 Standard + the material's filament preset, textured PEI,
    zig-zag infill.  Made by the CLI from the flattened presets (cached by hash).  Returns (project config, machine preset)."""
    fl = _load_flatten()
    name = FILAMENT_PRESET[material]
    over = {**DEFAULTS, **(extra_process or {})}
    m = fl.flatten("machine", PRINTER, {"curr_bed_type": BED_TYPE})
    p = fl.flatten("process", PROCESS, {**over})
    f = fl.flatten("filament", name)
    key = hashlib.sha256(json.dumps([m, p, f], sort_keys=True).encode()).hexdigest()[:16]
    cache = cache_dir / f"base_{material}_{key}.json"
    if cache.exists():
        return json.loads(cache.read_text()), m
    work.mkdir(parents=True, exist_ok=True)
    for n, d in (("m", m), ("p", p), ("f", f)):
        (work / f"{n}.json").write_text(json.dumps(d))
    import trimesh
    trimesh.creation.box((20, 20, 10)).export(str(work / "cube.stl"))
    r = _run_slicer(["--load-settings", "m.json;p.json", "--load-filaments", "f.json", "--curr-bed-type", BED_TYPE, "--arrange", "1",
                     "--slice", "0", "--export-3mf", "base.gcode.3mf", "--outputdir", "o", "cube.stl"], str(work))
    out = work / "o" / "base.gcode.3mf"
    if not out.exists():
        raise RuntimeError("Bambu Studio did not write a base config:\n" + (r.stdout + r.stderr)[-1200:])
    cfg = json.loads(zipfile.ZipFile(out).read("Metadata/project_settings.config"))
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(cfg))
    return cfg, m


def slice_project(project: Path, outdir: Path, name: str, timeout=1800) -> dict:
    """Slice a project 3MF with no external settings.  Returns dict(gcode3mf, stats, result)."""
    outdir.mkdir(parents=True, exist_ok=True)
    r = _run_slicer(["--slice", "0", "--export-3mf", name, "--outputdir", str(outdir), str(project)], str(outdir.parent), timeout)
    res = outdir / "result.json"
    if not (outdir / name).exists() or not res.exists():
        raise RuntimeError("slicing failed:\n" + (r.stdout + r.stderr)[-1500:])
    j = json.loads(res.read_text())
    if j.get("return_code", 0) != 0:
        raise RuntimeError("Bambu Studio: %s %s" % (j.get("error_string"), j.get("warning_message", "")))
    sp = j["sliced_plates"][0]
    grams = sum(f.get("total_used_g", 0.0) for f in sp.get("filaments", []))
    return dict(gcode3mf=outdir / name, seconds=float(sp.get("total_predication", 0.0)), grams=float(grams),
                warning=sp.get("warning_message", ""), objects=sp.get("objects", []), result=j)


def gcode_header(gcode3mf: Path, keys) -> dict:
    """Setting values the slicer wrote at the end of plate_1.gcode (`; key = value`) for the given keys, plus M140/M190 bed temp."""
    z = zipfile.ZipFile(gcode3mf)
    text = z.read("Metadata/plate_1.gcode").decode("utf-8", "replace")
    out = {}
    for k in keys:
        m = re.search(r"^; %s = (.*)$" % re.escape(k), text, re.M)
        out[k] = m.group(1).strip() if m else None
    m = re.search(r"^M140 S(\d+)", text, re.M)
    out["M140"] = int(m.group(1)) if m else None
    m = re.search(r"^M104 S(\d+)", text, re.M)
    out["M104_first"] = int(m.group(1)) if m else None
    return out


def check_gcode(gcode3mf: Path) -> tuple[bool, str]:
    """bambu_print.py check: the only validator allowed to bless a file."""
    r = subprocess.run(["python3", str(TOOLS / "bambu_print.py"), "check", str(gcode3mf)], capture_output=True, text=True, timeout=300)
    return r.returncode == 0, (r.stdout + r.stderr).strip()[-400:]


def _gcode_text(gcode3mf: Path) -> str:
    return zipfile.ZipFile(gcode3mf).read("Metadata/plate_1.gcode").decode("utf-8", "replace")


def compare_slices(gz_a: Path, sl_a: dict, gz_b: Path, sl_b: dict, tol_time=0.005, tol_grams=0.002) -> dict:
    """Do two slicings of the same project file agree?  Bambu Studio is not byte-for-byte repeatable (the travel moves and the fan lines of a few layers
    differ), so 'the same' means: same settings block, same layer count, print time within 0.5 %, filament within 0.2 %, same number of extrusion moves within 0.1 %."""
    ta, tb = _gcode_text(gz_a), _gcode_text(gz_b)

    def cfg(t):
        m = re.search(r"; CONFIG_BLOCK_START\n(.*?)\n; CONFIG_BLOCK_END", t, re.S)
        return dict(l[2:].split(" = ", 1) for l in (m.group(1).splitlines() if m else []) if l.startswith("; ") and " = " in l)
    ca, cb = cfg(ta), cfg(tb)
    diff_keys = sorted(k for k in set(ca) | set(cb) if ca.get(k) != cb.get(k))
    la, lb = ta.count("; CHANGE_LAYER"), tb.count("; CHANGE_LAYER")
    ea = sum(1 for l in ta.splitlines() if l.startswith("G1") and " E" in l)
    eb = sum(1 for l in tb.splitlines() if l.startswith("G1") and " E" in l)
    dt = abs(sl_a["seconds"] - sl_b["seconds"]) / max(sl_a["seconds"], 1.0)
    dg = abs(sl_a["grams"] - sl_b["grams"]) / max(sl_a["grams"], 1e-9)
    de = abs(ea - eb) / max(ea, 1)
    ok = (not diff_keys) and la == lb and dt <= tol_time and dg <= tol_grams and de <= 0.001
    return dict(ok=bool(ok), settings_equal=not diff_keys, settings_differing=diff_keys[:10], layers=[la, lb], seconds=[round(sl_a["seconds"], 1), round(sl_b["seconds"], 1)], time_dev_pct=round(dt * 100, 3),
                grams=[round(sl_a["grams"], 3), round(sl_b["grams"], 3)], grams_dev_pct=round(dg * 100, 3), extrusion_moves=[ea, eb], moves_dev_pct=round(de * 100, 4),
                note="byte-identical G-code is not expected: Bambu Studio orders some travel moves differently from run to run")


# ------------------------------------------------------------------------------------------------ thumbnail
def thumbnail(meshes, bed=BED, size=(480, 360), path=None):
    """Oblique shaded render of meshes already placed in plate coordinates.  Returns PNG bytes.  Pure matplotlib painter's algorithm."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import trimesh
    from matplotlib.collections import PolyCollection
    az, el = math.radians(35), math.radians(42)
    ca, sa, ce, se = math.cos(az), math.sin(az), math.cos(el), math.sin(el)
    light = np.array([0.35, -0.45, 0.82]); light /= np.linalg.norm(light)

    def proj(p):
        x, y, z = p[..., 0] - bed[0] / 2, p[..., 1] - bed[1] / 2, p[..., 2]
        xr = x * ca - y * sa
        yr = x * sa + y * ca
        return np.stack([xr, yr * se + z * ce], -1), yr * ce - z * se          # screen xy, depth (larger = farther)

    fig = plt.figure(figsize=(size[0] / 100, size[1] / 100), dpi=100)
    ax = fig.add_axes([0, 0, 1, 1]); ax.set_axis_off()
    bedc = np.array([[0, 0, 0], [bed[0], 0, 0], [bed[0], bed[1], 0], [0, bed[1], 0]], float)
    sb, _ = proj(bedc)
    ax.add_collection(PolyCollection([sb], facecolors="#d9dce1", edgecolors="#9aa0a8", linewidths=0.8))
    polys, cols, depth = [], [], []
    palette = ["#3f7cac", "#e07a5f", "#6a994e", "#9d6fb5", "#d4a017", "#2a9d8f", "#c1666b", "#577590"]
    for k, m in enumerate(meshes):
        q = trimesh.Trimesh(np.round(m.vertices / 0.45) * 0.45, m.faces, process=True)          # quantise: a thumbnail needs no more than 0.45 mm
        q.update_faces(q.nondegenerate_faces())
        vv, ff = trimesh.remesh.subdivide_to_size(q.vertices, q.faces, max_edge=5.0)             # the painter's sort needs small faces
        mm = trimesh.Trimesh(vv, ff, process=False)
        nrm_all = mm.face_normals
        tri = vv[ff]
        ok = (np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1) > 1e-9)
        tri, nrm = tri[ok], nrm_all[ok]
        sp, dp = proj(tri)
        sh = np.clip(nrm @ light, 0, 1) * 0.65 + 0.35
        base = np.array(matplotlib.colors.to_rgb(palette[k % len(palette)]))
        c = np.clip(base[None, :] * sh[:, None], 0, 1)
        polys.append(sp); cols.append(c); depth.append(dp.mean(axis=1))
    if polys:
        P, C, D = np.concatenate(polys), np.concatenate(cols), np.concatenate(depth)
        o = np.argsort(-D)
        ax.add_collection(PolyCollection(P[o], facecolors=C[o], edgecolors="none", antialiaseds=False))
    ax.set_xlim(sb[:, 0].min() - 8, sb[:, 0].max() + 8); ax.set_ylim(sb[:, 1].min() - 8, sb[:, 1].max() + 8); ax.set_aspect("equal")
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=100, facecolor="white")
    plt.close(fig)
    data = buf.getvalue()
    if path:
        Path(path).write_bytes(data)
    return data


def render_colored(mesh, size=(640, 480), az_deg=35, el_deg=35, path=None):
    """Painter's render of a vertex-coloured mesh (stress and temperature GLBs).  Returns PNG bytes."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import trimesh
    from matplotlib.collections import PolyCollection
    az, el = math.radians(az_deg), math.radians(el_deg)
    ca, sa, ce, se = math.cos(az), math.sin(az), math.cos(el), math.sin(el)
    v0, f0 = trimesh.remesh.subdivide_to_size(mesh.vertices, mesh.faces, max_edge=max(1.5, float(np.ptp(mesh.vertices, axis=0).max()) / 40))
    # carry vertex colours through the subdivision by nearest original vertex
    from scipy.spatial import cKDTree
    _, nn = cKDTree(mesh.vertices).query(v0)
    col = np.asarray(mesh.visual.vertex_colors)[nn][:, :3] / 255.0
    ctr = v0.mean(axis=0)
    x, y, z = v0[:, 0] - ctr[0], v0[:, 1] - ctr[1], v0[:, 2] - ctr[2]
    xr, yr = x * ca - y * sa, x * sa + y * ca
    sp = np.stack([xr, yr * se + z * ce], -1)
    dp = yr * ce - z * se
    tri = f0
    P = sp[tri]
    n = np.cross(v0[tri[:, 1]] - v0[tri[:, 0]], v0[tri[:, 2]] - v0[tri[:, 0]])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    light = np.array([0.35, -0.45, 0.82]); light /= np.linalg.norm(light)
    sh = np.abs(n @ light) * 0.4 + 0.6
    C = col[tri].mean(axis=1) * sh[:, None]
    D = dp[tri].mean(axis=1)
    o = np.argsort(-D)
    fig = plt.figure(figsize=(size[0] / 100, size[1] / 100), dpi=100)
    ax = fig.add_axes([0, 0, 1, 1]); ax.set_axis_off()
    ax.add_collection(PolyCollection(P[o], facecolors=np.clip(C[o], 0, 1), edgecolors="none", antialiaseds=False))
    ax.set_xlim(sp[:, 0].min() - 3, sp[:, 0].max() + 3); ax.set_ylim(sp[:, 1].min() - 3, sp[:, 1].max() + 3); ax.set_aspect("equal")
    buf = io.BytesIO(); fig.savefig(buf, format="png", dpi=100, facecolor="white"); plt.close(fig)
    if path:
        Path(path).write_bytes(buf.getvalue())
    return buf.getvalue()
