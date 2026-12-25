"""Fit-test coupon: print this first.  Wire channels, pin holes, bearing seats, insert holes, a gear clearance pair.

Everything is generated from the library and the sizing; dimensions are written next to every feature as raised text.
"""
from __future__ import annotations
import math
import numpy as np
import trimesh


def _m3():
    import manifold3d as m3
    return m3


def _to_trimesh(man):
    mesh = man.to_mesh()
    return trimesh.Trimesh(vertices=np.asarray(mesh.vert_properties)[:, :3], faces=np.asarray(mesh.tri_verts), process=True)


def _box(x0, y0, z0, x1, y1, z1):
    m3 = _m3()
    return m3.Manifold.cube([x1 - x0, y1 - y0, z1 - z0], False).translate([x0, y0, z0])


def _cyl(x, y, z0, z1, d, seg=64):
    m3 = _m3()
    return m3.Manifold.cylinder(z1 - z0, d / 2, d / 2, seg, False).translate([x, y, z0])


def _text(s, x, y, z0, h, size=2.4):
    """Raised text as a manifold; origin at the lower left of the string."""
    m3 = _m3()
    from matplotlib.textpath import TextPath
    from matplotlib.font_manager import FontProperties
    tp = TextPath((0, 0), s, size=size, prop=FontProperties(family="DejaVu Sans", weight="bold"))
    polys = [np.asarray(p) for p in tp.to_polygons() if len(p) >= 3]
    if not polys:
        return None
    cs = m3.CrossSection(polys)
    return m3.Manifold.extrude(cs, h).translate([x, y, z0])


def build(sizing: dict, lib: dict, base_t: float = 4.0):
    """Returns (dict name -> trimesh, list of tests).  Meshes are in their own frame with the bed face at z = 0."""
    m3 = _m3()
    hw, bearings = lib["hardware"], lib["bearings"]
    wire = hw["wire"]
    texts = []
    parts = []
    tests = []
    W, L = 152.0, 78.0
    base = _box(0, 0, 0, W, L, base_t)

    def label(s, x, y, size=2.2):
        t = _text(s, x, y, base_t, 0.5, size)
        if t is not None:
            texts.append(t)

    # ---- 1 wire channels (cut into the top face, depth = channel depth)
    cut = []
    y = 6.0
    for key, label_w in (("0.5", "0.5 WIRE"), ("0.8", "0.8 WIRE")):
        w0, d = wire[key]["channel_w"], wire[key]["channel_d"]
        label(label_w, 4, y + 3.8 if False else y + 8.6, 1.9)
        for k, dw in enumerate((-0.1, 0.0, 0.1)):
            w = round(w0 + dw, 2)
            yy = y + k * 3.4
            cut.append(_box(14, yy, base_t - d, 14 + 36, yy + w, base_t + 1))
            label("%.1f" % w, 4, yy - 0.3, 2.0)
        tests.append(dict(id="coupon:channel_" + key, feature="wire channel %s mm wire" % key, sizes_mm=[round(w0 + dw, 2) for dw in (-0.1, 0, 0.1)],
                          depth_mm=d, design_mm=w0, look_for="Press a 40 mm length of the wire into each channel with a fingernail. The right width lets the wire snap in, "
                          "stay down on its own and not need force; too wide and it lifts out, too narrow and it will not seat or the wall splits.",
                          use="smallest width where the wire stays down", sets="hardware.wire.%s.channel_w" % key))
        y += 11.4
    # wall between two nominal channels
    w5, d5 = wire["0.5"]["channel_w"], wire["0.5"]["channel_d"]
    minwall = hw["print"]["min_wall_mm"]
    cut.append(_box(14, y, base_t - d5, 14 + 36, y + w5, base_t + 1))
    cut.append(_box(14, y + w5 + minwall, base_t - d5, 14 + 36, y + 2 * w5 + minwall, base_t + 1))
    label("WALL %.1f" % minwall, 4, y - 0.3, 1.8)
    tests.append(dict(id="coupon:wall", feature="wall between two 0.5 mm wire channels", sizes_mm=[minwall],
                      look_for="Run a fingernail along the wall: it must be one solid printed line, not frayed or split, and the pair of wires must not touch.",
                      use="if frayed, the carrier needs 1.2 mm walls", sets="hardware.print.min_wall_mm"))
    # L corner
    cx, cy = 14 + 40, 6.0
    cut.append(_box(cx, cy, base_t - d5, cx + 14, cy + w5, base_t + 1))
    cut.append(_box(cx + 14 - w5, cy, base_t - d5, cx + 14, cy + 14, base_t + 1))
    label("90", cx + 0.5, cy + 15.5, 1.8)

    # ---- 2 pin holes (dowels 4 and 3 mm), through holes drawn at nominal + 0.0 .. 0.3
    x0, y0 = 70.0, 8.0
    for row, nom in enumerate((4.0, 3.0)):
        for k, dd in enumerate((0.0, 0.1, 0.2, 0.3)):
            d = round(nom + dd, 2)
            cut.append(_cyl(x0 + k * 9, y0 + row * 11, -1, base_t + 1, d))
            label("%.1f" % d, x0 + k * 9 - 3.2, y0 + row * 11 + nom / 2 + 1.2, 1.7)
    tests.append(dict(id="coupon:pins", feature="dowel pin holes 4 mm and 3 mm", sizes_mm=[[round(4 + d, 2) for d in (0, .1, .2, .3)], [round(3 + d, 2) for d in (0, .1, .2, .3)]],
                      look_for="Push a real dowel pin through each hole by hand. Pick the smallest hole where the pin goes in with firm thumb pressure and does not fall out when turned upside down. "
                      "Printed holes come out about %.1f mm small, so the smallest holes may not admit the pin at all." % hw["print"]["hole_undersize_mm"],
                      use="press fit = smallest that takes the pin by hand; sliding fit = one step larger", sets="hardware.print.hole_undersize_mm"))

    # ---- 3 bearing seats (blind pockets), only bearings that fit the coupon
    seen = []
    for role, bid in (sizing.get("bearings") or {}).items():
        b = bearings.get(bid)
        if b and bid not in seen and b["od"] <= 24:
            seen.append(bid)
    bx = 70.0
    by = 30.0
    for bid in seen[:2]:
        b = bearings[bid]
        depth = min(b["w"], base_t - 1.0)
        for k, dd in enumerate((0.0, 0.1, 0.2)):
            d = round(b["od"] + dd, 2)
            cut.append(_cyl(bx + k * (b["od"] + 3.5) + b["od"] / 2, by + b["od"] / 2, base_t - depth, base_t + 1, d))
            label("%.1f" % d, bx + k * (b["od"] + 3.5), by + b["od"] + 0.8, 1.7)
        tests.append(dict(id="coupon:bearing_" + bid, feature="bearing seat for %s (OD %.0f mm)" % (bid, b["od"]), sizes_mm=[round(b["od"] + d, 2) for d in (0, .1, .2)],
                          depth_mm=depth, look_for="Press the real bearing into each pocket with a thumb. It should go in with firm pressure and stay without falling out when the plate is shaken; "
                          "if it drops in freely the pocket is too big, if it needs a tool the pocket is too small.",
                          use="smallest pocket that takes the bearing by hand", sets="bearing seat clearance in mechanics"))
        by += b["od"] + 6.0
    # ---- 4 insert holes on bosses
    ins = hw["inserts"]["M3"]
    ix, iy = 118.0, 8.0
    for k, dd in enumerate((-0.1, 0.0, 0.1)):
        d = round(ins["hole"] + dd, 2)
        bx_, by_ = ix + k * 11.0, iy
        boss_h = ins["len"] + 2.4
        base = base + _cyl(bx_, by_, 0, boss_h, ins["od"] + 3.0)
        cut.append(_cyl(bx_, by_, boss_h - ins["len"] - 0.6, boss_h + 1, d))
        label("%.1f" % d, bx_ - 3.2, by_ - ins["od"] / 2 - 4.2, 1.7)
    tests.append(dict(id="coupon:insert", feature="M3 heat-set insert hole (insert OD %.1f, length %.1f)" % (ins["od"], ins["len"]), sizes_mm=[round(ins["hole"] + d, 2) for d in (-.1, 0, .1)],
                      look_for="Heat an insert with a soldering iron at about 220 C and press it in square until it is flush. It must sit flush, not rise on a bulge of plastic, and an M3 screw "
                      "must turn in smoothly. Pull-test with the screw: the insert must not twist out by hand.",
                      use="the hole that lets the insert sink flush with a slight melt ring", sets="hardware.inserts.M3.hole"))

    body = base
    for c in cut:
        body = body - c
    for t in texts:
        body = body + t
    meshes = {"coupon_plate": _to_trimesh(body)}

    # ---- 5 gear clearance pair: posts on a plate, three pairs of gears printed loose
    red = sizing.get("reducer", {})
    m_ = float(red.get("module", 1.0))
    zs, zp = int(red.get("zs", 12)), int(red.get("zp", 30))
    if sizing.get("reducer_type") == "cycloidal":
        zs, zp, m_ = 12, 18, 1.0
    pa = float(red.get("pa_deg", 20.0))
    face = 6.0
    cdist = m_ * (zs + zp) / 2
    clr = float(red.get("clearance_mm", 0.05))
    post_d, bore = 3.0, 3.4
    plate = _box(-8, -8, 0, cdist + zp * m_ / 2 + 4, 8 + zs * m_ / 2 + 2, 1.6) if False else _box(-zs * m_ / 2 - 4, -zp * m_ / 2 - 4, 0, zp * m_ / 2 + 4, zp * m_ / 2 + 4, 1.6)
    # posts: sun-like gear at (0, 0), planet-like at (cdist, 0)
    plate = _box(-zs * m_ / 2 - 4, -zp * m_ / 2 - 3, 0, cdist + zp * m_ / 2 + 4, zp * m_ / 2 + 3, 1.6)
    plate = plate + _cyl(0, 0, 0, 1.6 + face + 1.0, post_d) + _cyl(cdist, 0, 0, 1.6 + face + 1.0, post_d)
    meshes["gear_posts"] = _to_trimesh(plate)
    from . import gears
    from shapely.geometry import Polygon
    for tag, thin in (("A", 0.0), ("B", clr), ("C", 2 * clr)):
        for zz, name in ((zs, "sun"), (zp, "planet")):
            pts, _ = gears.involute_outline(zz, m_, pa, thin=thin)
            cs = m3.CrossSection([np.asarray(pts, float)])
            g = m3.Manifold.extrude(cs, face)
            g = g - _cyl(0, 0, -1, face + 1, bore)
            tm = _to_trimesh(g)
            meshes["gear_%s_%s" % (tag, name)] = tm
    tests.append(dict(id="coupon:gears", feature="gear pair clearance, module %.1f, %d and %d teeth" % (m_, zs, zp), sizes_mm=[0.0, clr, 2 * clr],
                      look_for="Put pair A, B and C on the posts at the real centre distance (%.1f mm) one after the other and turn one gear by hand. "
                      "A (no clearance) will bind or be stiff, B (design value %.2f mm per flank) should turn smoothly with a little play, C is looser. "
                      "Count the free rock at the pitch circle: that is the backlash." % (cdist, clr),
                      use="pick the smallest clearance that turns freely without binding; set reducer.clearance_mm to it", sets="reducer.clearance_mm"))
    return meshes, tests
