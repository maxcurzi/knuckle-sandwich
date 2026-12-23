"""The printable circuit carrier as a solid: a 3 mm disc with wire channels and pin pockets on both faces, pin and through-holes,
screw holes, ledges, pegs and retaining posts that hold the modules at their standoff, engraved pin labels and face marks.

Everything is planned in 2D (shapely) and built as a STACK OF LAYERS: every layer is one flat region (the disc minus whatever is cut at that
height, or the ledges and posts that reach that high), extruded once. The mesh (STL, GLB, measurements) is the boolean union of those layers
in manifold3d, which takes milliseconds; the STEP file is the same layers fused in OpenCascade, one extrusion per layer instead of hundreds of cuts.

Local frame while planning: z = 0 is the REAR face, z = T the FRONT face. The result is moved to joint coordinates before export.

Rules for ledges, pegs and posts (checked again in 3D by carrier_impl against the module bodies and the USB plug):
  clear of every channel, pocket and hole, clear of the bodies of ALL OTHER modules on their face, clear of the USB plug corridor on the rear face,
  and nothing higher than the room under a motor screw head stands over a screw head on the front face.
"""
from __future__ import annotations
import math
from functools import lru_cache, reduce
from shapely.geometry import LineString, Point, Polygon, box, MultiPolygon
from shapely.ops import unary_union
from shapely import affinity

from . import place as PL

HOLE_COMP = 0.2          # printed holes come out this much too small
LEDGE = 2.2
TEXT_H = 1.6             # engraved text size (em, mm); a bold stem is about 0.27 mm: this is the smallest text a 0.4 mm nozzle can still show as a groove
TEXT_DEPTH = 0.4
BODY_MARGIN = 0.35       # mm kept between a ledge or post and the body of another module
FACE_MARK_H = 2.6


def _polys(g):
    if g.is_empty:
        return []
    return list(g.geoms) if hasattr(g, "geoms") else [g]


# ------------------------------------------------------------------------------------------------ text as polygons
@lru_cache(maxsize=512)
def text_poly(txt: str, size: float):
    """outline of `txt` (DejaVu Sans Bold, `size` mm em) as a shapely geometry centred on its bounding box"""
    from matplotlib.textpath import TextPath
    from matplotlib.font_manager import FontProperties
    tp = TextPath((0, 0), txt, size=size, prop=FontProperties(family="DejaVu Sans", weight="bold"))
    rings = [Polygon(r).buffer(0) for r in tp.to_polygons() if len(r) >= 3]
    g = reduce(lambda a, b: a.symmetric_difference(b), rings) if rings else Polygon()
    if g.is_empty:
        return g
    c = box(*g.bounds).centroid
    return affinity.translate(g, -c.x, -c.y)


def place_text(txt, size, x, y, mirrored):
    g = text_poly(txt, size)
    if mirrored:
        g = affinity.scale(g, xfact=-1.0, yfact=1.0, origin=(0, 0))
    return affinity.translate(g, x, y)


# ------------------------------------------------------------------------------------------------ channels
def channel_shapes(pl: dict):
    """per face and depth class: shapely geometry of everything cut as a channel or pocket; plus all through holes"""
    shapes = {("front", 0.8): [], ("front", 1.1): [], ("rear", 0.8): [], ("rear", 1.1): []}
    holes = []
    for w in pl["wires"]:
        d = 1.1 if w["w"] > 0.6 else 0.8
        shapes[(w["side"], d)].append(LineString(w["path"]).buffer(w["chan"] / 2, quad_segs=3))
    for r in pl["modules"]:
        for p in r["pads"]:
            d = 1.1 if p["wire_mm"] > 0.6 else 0.8
            faces = ["front", "rear"] if r["bodyless"] else [p["layers"]]
            for f in faces:
                shapes[(f, d)].append(Point(p["x"], p["y"]).buffer(p["pocket"] / 2, quad_segs=6))
            holes.append(Point(p["x"], p["y"]).buffer((p["drill"] + HOLE_COMP) / 2, quad_segs=8))
    for h in pl["through_holes"]:
        d = 1.1 if h["d"] > 1.9 else 0.8
        for f in ("front", "rear"):
            shapes[(f, d)].append(Point(h["x"], h["y"]).buffer(h["d"] / 2, quad_segs=6))       # exactly the via pad the router kept its distance from
        holes.append(Point(h["x"], h["y"]).buffer((h["drill"] + HOLE_COMP) / 2, quad_segs=8))
    for s in pl["screws"]:
        holes.append(Point(s["x"], s["y"]).buffer((s["hole"] + HOLE_COMP) / 2, quad_segs=14))
    return {k: unary_union(v) if v else Polygon() for k, v in shapes.items()}, unary_union(holes)


def occupied(pl, shapes, holes, face, margin=0.45):
    parts = [shapes[(face, 0.8)], shapes[(face, 1.1)], holes]
    for s in pl["screws"]:
        parts.append(Point(s["x"], s["y"]).buffer(s["r"]))
    g = unary_union(parts).buffer(margin)
    R = pl["radius"]
    outside = Point(0, 0).buffer(R + 5).difference(Point(0, 0).buffer(R - 1.0))
    return unary_union([g, outside])


def edge_angle(body):
    c = list(body.exterior.coords)
    return math.degrees(math.atan2(c[1][1] - c[0][1], c[1][0] - c[0][0]))


def usb_corridors(pl):
    """plan footprint of the USB plug (metal part and grip) for every microcontroller board, on the rear face"""
    out = []
    for r in pl["modules"]:
        if r.get("usb"):
            tip = r["usb"]["tip"]; c = r["usb"]["centre"]
            d = (tip[0] - c[0], tip[1] - c[1]); n = math.hypot(*d) or 1.0
            out += PL.corridor_polygons(tip, (d[0] / n, d[1] / n))
    return out


def plan_ledges(pl, shapes, holes):
    """ledge blocks, mount pegs and retaining posts per module, on the module's own face, clear of channels, of every other module's body,
    of the USB plug corridor (rear) and of the motor screw heads where they would be too tall (front)"""
    out = {"front": [], "rear": []}
    occ = {f: occupied(pl, shapes, holes, f) for f in ("front", "rear")}
    bodies = {f: {r["key"]: Polygon(r["body"]) for r in pl["modules"] if not r["bodyless"] and r["side"] == f} for f in ("front", "rear")}
    corr = unary_union(usb_corridors(pl)) if usb_corridors(pl) else Polygon()
    heads = [Point(h["x"], h["y"]).buffer(h["r"] + 0.3) for h in pl.get("screw_heads", [])]
    head_free = pl.get("head_free_mm", 99.0)
    used = {"front": [], "rear": []}
    report = []
    for r in pl["modules"]:
        if r["bodyless"]:
            continue
        face = r["side"]
        body = Polygon(r["body"])
        ang = edge_angle(body)
        standoff = r["standoff"]
        others = unary_union([b.buffer(BODY_MARGIN) for k, b in bodies[face].items() if k != r["key"]] or [Polygon()])
        keep_out = [others]
        if face == "rear":
            keep_out.append(corr.buffer(0.3))
        h_post = standoff + pl["pcb_t_mm"] + 0.4
        h_peg = standoff + pl["pcb_t_mm"] + 0.6
        if face == "front":
            if h_post > head_free:                   # too tall to stand over a screw head
                keep_out += heads
        got = []
        for mh in r["mount_holes"]:
            peg_d = max(0.8, mh["d"] - HOLE_COMP)
            base = Point(mh["x"], mh["y"]).buffer(mh["d"] / 2 + 1.0)
            out[face].append({"kind": "peg", "shape": Point(mh["x"], mh["y"]).buffer(peg_d / 2, quad_segs=10), "h": h_peg, "mod": r["key"]})
            out[face].append({"kind": "ledge", "shape": base, "h": standoff, "mod": r["key"]})
            got.append(base)
        has_pcb = r["role"] in ("mcu", "driver", "motor_encoder", "can", "buck")
        want = 4 if r["size"][0] * r["size"][1] > 150 else (3 if has_pcb else 2)
        inner = body.buffer(-LEDGE / 2 - 0.1)
        blocks, free = [], unary_union([occ[face]] + used[face] + keep_out)
        pts_in = []
        if not inner.is_empty:
            minx, miny, maxx, maxy = inner.bounds
            gx = minx
            while gx <= maxx:
                gy = miny
                while gy <= maxy:
                    if inner.contains(Point(gx, gy)):
                        pts_in.append((gx, gy))
                    gy += 1.0
                gx += 1.0
        cx, cy = body.centroid.x, body.centroid.y
        pts_in.sort(key=lambda q: (-math.hypot(q[0] - cx, q[1] - cy), q))
        for px, py in pts_in:
            sq = affinity.rotate(box(px - LEDGE / 2, py - LEDGE / 2, px + LEDGE / 2, py + LEDGE / 2), ang, origin=(px, py))
            if sq.intersects(free):
                continue
            if blocks and min(sq.centroid.distance(b.centroid) for b in blocks) < 0.45 * max(body.bounds[2] - body.bounds[0], body.bounds[3] - body.bounds[1]):
                continue
            blocks.append(sq); free = unary_union([free, sq])
            if len(blocks) >= want:
                break
        for b in blocks:
            out[face].append({"kind": "ledge", "shape": b, "h": standoff, "mod": r["key"]})
            got.append(b)
        # two retaining posts on opposite corners outside the body (a post is a 1.8 mm column that stops the board lifting)
        posts = []
        pts = list(body.exterior.coords)[:-1]
        cands_p = []
        for i, c in enumerate(pts):
            cands_p.append(c)
            nx = pts[(i + 1) % len(pts)]
            cands_p.append(((c[0] + nx[0]) / 2, (c[1] + nx[1]) / 2))
        far_first = sorted(range(len(cands_p)), key=lambda i: (-math.hypot(cands_p[i][0] - cx, cands_p[i][1] - cy), i))
        for i in far_first:
            c = cands_p[i]
            v = _unit((c[0] - cx, c[1] - cy))
            for off in (1.3, 2.0, 2.7, 3.5):
                q = Point(c[0] + v[0] * off, c[1] + v[1] * off).buffer(0.9, quad_segs=8)
                if not q.intersects(free) and R_ok(q, pl["radius"]):
                    if posts and min(q.distance(o) for o in posts) < 3.0:
                        break
                    posts.append(q); free = unary_union([free, q]); break
            if len(posts) >= 2:
                break
        for q in posts:
            out[face].append({"kind": "post", "shape": q, "h": h_post, "mod": r["key"]})
        used[face].extend([b["shape"] for b in out[face] if b["mod"] == r["key"]])
        report.append({"module": r["key"], "ledges": len(blocks), "pegs": len(r["mount_holes"]), "posts": len(posts)})
    return out, report


def R_ok(q, R):
    return max(math.hypot(x, y) for x, y in q.exterior.coords) < R - 1.0


def _unit(v):
    n = math.hypot(*v) or 1.0
    return (v[0] / n, v[1] / n)


# ------------------------------------------------------------------------------------------------ labels
def pin_caption(r, p):
    """what a person reads for a pin: the name printed on the part (silkscreen name) and, when it differs, what it is for"""
    name = p["pin"]
    return name if p["label"] == name else f"{name} ({p['label']})"


def plan_labels(pl, shapes, holes, ledges):
    """pin labels next to their pockets on the face where the wire is soldered, plus the face marks. -> labels per face, list of pins left out"""
    labels = {"front": [], "rear": []}
    occ = {}
    for f in ("front", "rear"):
        parts = [occupied(pl, shapes, holes, f, margin=0.3)] + [l["shape"].buffer(0.3) for l in ledges[f]]
        # a label sits on the carrier face where the wires are soldered: it must stay out of the footprints of the plug corridor only on the rear
        occ[f] = unary_union(parts)
    left_out = []
    placed_pin = {}
    dirs = [(0, 1), (0, -1), (1, 0), (-1, 0), (0.7, 0.7), (-0.7, 0.7), (0.7, -0.7), (-0.7, -0.7)]
    first_of_module = set()
    for r in pl["modules"]:
        pads = sorted(r["pads"], key=lambda p: (p["y"], p["x"]))
        for p in pads:
            faces = ["front", "rear"] if r["bodyless"] else [p["layers"]]
            for face in faces:
                txt = p["label"]
                if (r["key"], face) not in first_of_module:
                    txt = f"{r['ref']} {txt}"
                    first_of_module.add((r["key"], face))
                g0 = text_poly(txt, TEXT_H)
                w = g0.bounds[2] - g0.bounds[0]; h = g0.bounds[3] - g0.bounds[1]
                placed = False
                for dist_extra in (0.4, 0.9, 1.6, 2.4):
                    for dx, dy in dirs:
                        rad = p["pocket"] / 2 + dist_extra
                        cx = p["x"] + dx * (rad + (w / 2 if abs(dx) > 0.5 else 0.0))
                        cy = p["y"] + dy * (rad + (h / 2 if abs(dy) > 0.5 else 0.0))
                        rect = box(cx - w / 2 - 0.1, cy - h / 2 - 0.1, cx + w / 2 + 0.1, cy + h / 2 + 0.1)
                        if not rect.intersects(occ[face]) and math.hypot(cx, cy) + max(w, h) / 2 < pl["radius"] - 1.2:
                            labels[face].append({"text": txt, "x": cx, "y": cy, "size": TEXT_H, "mod": r["key"], "pin": p["pin"], "mirrored": face == "rear"})
                            occ[face] = unary_union([occ[face], rect.buffer(0.25)])
                            placed = True
                            placed_pin[(r["key"], p["pin"])] = face
                            break
                    if placed:
                        break
                if not placed:
                    left_out.append({"mod": r["key"], "pin": p["pin"], "face": face, "text": txt})
    R = pl["radius"]
    for face, word in (("front", "FRONT"), ("rear", "REAR")):
        g0 = text_poly(word, FACE_MARK_H)
        w = g0.bounds[2] - g0.bounds[0]; h = g0.bounds[3] - g0.bounds[1]
        for a in [90, 75, 105, 60, 120, 45, 135, 30, 150, 15, 165]:
            cx, cy = (R - 5.2) * math.cos(math.radians(a)), (R - 5.2) * math.sin(math.radians(a))
            rect = box(cx - w / 2 - 0.2, cy - h / 2 - 0.2, cx + w / 2 + 0.2, cy + h / 2 + 0.2)
            if not rect.intersects(occ[face]):
                labels[face].append({"text": word, "x": cx, "y": cy, "size": FACE_MARK_H, "mod": "", "pin": "", "mirrored": face == "rear"})
                occ[face] = unary_union([occ[face], rect.buffer(0.3)])
                break
    return labels, left_out


# ------------------------------------------------------------------------------------------------ layers
def plan(pl: dict, do_labels=True):
    shapes, holes = channel_shapes(pl)
    ledges, ledge_report = plan_ledges(pl, shapes, holes)
    labels, left_out = plan_labels(pl, shapes, holes, ledges) if do_labels else ({"front": [], "rear": []}, [])
    return {"shapes": shapes, "holes": holes, "ledges": ledges, "labels": labels, "labels_left_out": left_out, "ledge_report": ledge_report}


def label_geoms(plan_, face):
    return [place_text(lb["text"], lb["size"], lb["x"], lb["y"], lb["mirrored"]) for lb in plan_["labels"][face]]


def layers(pl: dict, plan_: dict, T: float, text=True, simplify=0.0):
    """-> list of (z0, z1, shapely geometry) in the local frame (z = 0 rear face, z = T front face). Disc layers first, then rear and front features."""
    R = pl["radius"]
    disc = Point(0, 0).buffer(R, quad_segs=32)
    sh, holes = plan_["shapes"], plan_["holes"]
    txt = {f: unary_union(label_geoms(plan_, f)) if (text and plan_["labels"][f]) else Polygon() for f in ("front", "rear")}
    # (depth, region) for each face; the text is engraved TEXT_DEPTH deep
    cuts = {"rear": [(TEXT_DEPTH, txt["rear"]), (0.8, sh[("rear", 0.8)]), (1.1, sh[("rear", 1.1)])],
            "front": [(TEXT_DEPTH, txt["front"]), (0.8, sh[("front", 0.8)]), (1.1, sh[("front", 1.1)])]}
    zs = sorted({0.0, T} | {d for d, _ in cuts["rear"]} | {T - d for d, _ in cuts["front"]})
    out = []
    prev = None
    for a, b in zip(zs, zs[1:]):
        if b - a < 1e-6:
            continue
        m = (a + b) / 2
        cut = [g for d, g in cuts["rear"] if d > m and not g.is_empty] + [g for d, g in cuts["front"] if T - d < m and not g.is_empty] + [holes]
        reg = disc.difference(unary_union(cut))
        out.append((a, b, reg.simplify(simplify) if simplify else reg))
    # ledges, pegs and posts: stacked by height so every layer is one region
    for face in ("rear", "front"):
        items = plan_["ledges"][face]
        if not items:
            continue
        hs = sorted({round(i["h"], 3) for i in items})
        lo = 0.0
        for h in hs:
            reg = unary_union([i["shape"] for i in items if i["h"] >= h - 1e-6])
            if simplify:
                reg = reg.simplify(simplify)
            if face == "rear":
                out.append((-h, -lo, reg))
            else:
                out.append((T + lo, T + h, reg))
            lo = h
    return out


def rings_of(pg):
    """contours of a shapely polygon for manifold3d: counter-clockwise outside, clockwise holes (its default fill rule is 'positive')"""
    import numpy as np
    from shapely.geometry.polygon import orient
    pg = orient(pg, 1.0)
    return [np.asarray(pg.exterior.coords)[:-1]] + [np.asarray(i.coords)[:-1] for i in pg.interiors]


def to_manifold(lay, z_shift=0.0):
    import manifold3d as m3
    parts = []
    for z0, z1, g in lay:
        for pg in _polys(g):
            if pg.area < 1e-5:
                continue
            cs = m3.CrossSection(rings_of(pg))
            parts.append(m3.Manifold.extrude(cs, z1 - z0).translate((0.0, 0.0, z0 + z_shift)))
    return m3.Manifold.batch_boolean(parts, m3.OpType.Add)


def manifold_mesh(man):
    import numpy as np, trimesh
    mm = man.to_mesh()
    return trimesh.Trimesh(vertices=np.asarray(mm.vert_properties)[:, :3].astype(float), faces=np.asarray(mm.tri_verts), process=True)


def build_step(lay, z_shift, path, log=lambda m: None, fuse=True):
    """one extruded face per layer (OpenCascade), fused into one solid when `fuse`; returns (valid, solids, volume)"""
    from build123d import Solid, Face, Wire, Vector, export_step, Compound
    solids = []
    for z0, z1, g in lay:
        for pg in _polys(g):
            if pg.area < 1e-5:
                continue
            z = z0 + z_shift
            outer = Wire.make_polygon([Vector(x, y, z) for x, y in list(pg.exterior.coords)[:-1]])
            inner = [Wire.make_polygon([Vector(x, y, z) for x, y in list(i.coords)[:-1]]) for i in pg.interiors]
            solids.append(Solid.extrude(Face(outer, inner), Vector(0, 0, z1 - z0)))
    body = solids[0].fuse(*solids[1:], glue=True) if fuse else Compound(solids)
    export_step(body, str(path), write_pcurves=False)
    return bool(body.is_valid), len(body.solids()), float(body.volume)
