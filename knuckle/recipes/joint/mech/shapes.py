"""Part builders: g (see spec.py) -> build123d solids in the part's local frame.

Local frame = joint frame (mm, z along the axis), except planets, discs and the pinion, whose local z axis is their own axis.
Every builder returns a list of (solid, colour key). Builders only read `g`, so the part cache can key on what they read.
Edges are built into the profiles (revolved chamfers) instead of being filleted afterwards: faster, and it cannot fail.
"""
from __future__ import annotations
import math
from build123d import (Axis, Edge, Face, GeomType, Location, Plane, Shell, Solid, Vector, Wire, Compound)
from . import profiles as P, hardware as H

BUILDERS = {}


def part(fn):
    BUILDERS[fn.__name__] = fn
    return fn


# ---------------------------------------------------------------- helpers
def pol(r, a):
    return r * math.cos(math.radians(a)), r * math.sin(math.radians(a))


def cyl(r, z0, z1, x=0.0, y=0.0):
    return Solid.make_cylinder(r, z1 - z0, Plane((x, y, z0)))


def cone(r0, r1, z0, z1, x=0.0, y=0.0):
    return Solid.make_cone(r0, r1, z1 - z0, Plane((x, y, z0)))


def rev(pts, x=0.0, y=0.0):
    """Revolve a closed (r, z) polygon about z."""
    q = [Vector(float(r), 0, float(z)) for r, z in pts]
    s = Solid.revolve(Face(Wire.make_polygon(q, close=True)), 360, Axis.Z)
    return s.moved(Location((x, y, 0))) if x or y else s


def prism(face, z0, z1):
    return Solid.extrude(face.moved(Location((0, 0, z0))), Vector(0, 0, z1 - z0))


def box(x0, x1, y0, y1, z0, z1):
    return Solid.make_box(x1 - x0, y1 - y0, z1 - z0, Plane((x0, y0, z0)))


def spin(s, a):
    return s.moved(Location((0, 0, 0), (0, 0, 1), a))


def cut(body, *tools):
    tools = [t for t in tools if t is not None]
    return one(body.cut(*tools)) if tools else body


def fuse(body, *others):
    return one(body.fuse(*others))


def one(s):
    """Boolean results come back as Solid, Compound or list: keep the single solid, or a compound of the big ones."""
    sol = list(s.solids()) if not isinstance(s, (list, tuple)) else [x for q in s for x in q.solids()]
    sol = [x for x in sol if x.volume > 1e-3]
    return sol[0] if len(sol) == 1 else Compound(children=sol)


def rrect(w, h, r, x=0.0, y=0.0):
    f = Face(Wire.make_rect(w, h))
    if r > 0:
        f = f.fillet_2d(r, f.vertices())
    return f.moved(Location((x, y, 0)))


def stadium(p0, p1, w):
    """Slot face: centre line p0-p1, width w, round ends."""
    (x0, y0), (x1, y1) = p0, p1
    L = math.hypot(x1 - x0, y1 - y0); a = math.degrees(math.atan2(y1 - y0, x1 - x0)); r = w / 2
    if L < 1e-6:
        return Face(Wire.make_circle(r)).moved(Location((x0, y0, 0)))
    v = lambda x, y: Vector(x, y, 0)
    w_ = Wire([Edge.make_line(v(0, -r), v(L, -r)), Edge.make_three_point_arc(v(L, -r), v(L + r, 0), v(L, r)), Edge.make_line(v(L, r), v(0, r)),
               Edge.make_three_point_arc(v(0, r), v(-r, 0), v(0, -r))])
    return Face(w_).moved(Location((x0, y0, 0), (0, 0, 1), a))


def arc_slot(r, w, a0, a1):
    """Curved slot face on radius r between angles a0 and a1 (degrees), width w, round ends."""
    v = lambda q, a: Vector(*pol(q, a), 0)
    m, h = (a0 + a1) / 2, w / 2
    tip = lambda a, s: Vector(*(c + s * h * d for c, d in zip(pol(r, a), pol(1, a + 90))), 0)
    return Face(Wire([Edge.make_three_point_arc(v(r - h, a0), v(r - h, m), v(r - h, a1)), Edge.make_three_point_arc(v(r - h, a1), tip(a1, 1), v(r + h, a1)),
                      Edge.make_three_point_arc(v(r + h, a1), v(r + h, m), v(r + h, a0)), Edge.make_three_point_arc(v(r + h, a0), tip(a0, -1), v(r - h, a0))]))


def tooth_wire(seg, z, info):
    V = lambda p: Vector(float(p[0]), float(p[1]), 0)
    ed = []
    for k in range(z):
        for kind, p in seg:
            q = P.rot(p, k * info["pitch"])
            if kind == "line":
                ed.append(Edge.make_line(V(q[0]), V(q[-1])))
            elif kind == "arc":
                ed.append(Edge.make_three_point_arc(V(q[0]), V(q[len(q) // 2]), V(q[-1])))
            else:
                ed.append(Edge.make_spline([V(x) for x in q]))
    return Wire(ed)


def twisted(face, z_ref, z_end, twist_rad):
    """Extrude `face` (its phase is right at z_ref) to z_end while turning by twist_rad. Built upwards so OCC sees one convention."""
    lo, hi = min(z_ref, z_end), max(z_ref, z_end)
    a_lo = twist_rad if z_end < z_ref else 0.0
    a_hi = 0.0 if z_end < z_ref else twist_rad
    f = spin(face, math.degrees(a_lo)).moved(Location((0, 0, lo)))
    if abs(twist_rad) < 1e-9:
        return Solid.extrude(f, Vector(0, 0, hi - lo))
    return Solid.extrude_linear_with_rotation(f, (0, 0, lo), (0, 0, hi - lo), math.degrees(a_hi - a_lo), tolerance=1e-2)


def herringbone(face, zm, half, twist_rad):
    """Double-helical solid of length 2 x half about z = zm. The halves are sewn along the shared mid-plane outline (a boolean fuse is 10x slower)."""
    up = twisted(face, zm, zm + half, twist_rad)
    keep = [f for f in up.faces() if not (f.geom_type == GeomType.PLANE and abs(f.center().Z - zm) < 1e-6)]
    lo = [f.mirror(Plane((0, 0, zm))) for f in keep]
    s = Solid(Shell(Face.sew_faces(keep + lo)[0]))
    return s if s.volume > 0 else Solid(s.wrapped.Reversed())


def csk_hole(x, y, z_top, depth_thru, r, head_r, up=1):
    """Countersunk hole: 90 degree cone from the surface z_top into the part; up = +1 when the head faces +z."""
    s = -up
    c = cone(head_r, r, z_top, z_top + (head_r - r), x, y) if s > 0 else cone(r, head_r, z_top - (head_r - r), z_top, x, y)
    lo, hi = sorted((z_top, z_top + s * depth_thru))
    return fuse(c, cyl(r, lo, hi, x, y))


def head_pocket(g, r_at, a, z0, z1):
    """Counterbore for an M3 head on the circle r_at. If less than 0.8 mm of wall would be left outside, it opens to the side instead."""
    x, y = pol(r_at, a)
    if g.Ro - r_at - g.r_cb >= 0.8 - 1e-6:
        return cyl(g.r_cb, z0, z1, x, y)
    X, Y = pol(g.Ro + 6, a)
    return prism(stadium((x, y), (X, Y), 2 * g.r_cb + 0.3), z0, z1)


def ycyl(r, x, z, y0, y1):
    return Solid.make_cylinder(r, abs(y1 - y0), Plane((x, min(y0, y1), z), x_dir=(1, 0, 0), z_dir=(0, 1, 0)))


def bearing_solid(b, z0, x=0.0, y=0.0):
    ri, ro, w = b["id"] / 2, b["od"] / 2, b["w"]
    a, c = ri + (ro - ri) * 0.30, ro - (ro - ri) * 0.30
    e = min(0.3, w * 0.08); d = min(0.35, w * 0.09)
    return rev([(ri + e, z0), (a, z0), (a, z0 + d), (c, z0 + d), (c, z0), (ro - e, z0), (ro, z0 + e), (ro, z0 + w - e), (ro - e, z0 + w),
                (c, z0 + w), (c, z0 + w - d), (a, z0 + w - d), (a, z0 + w), (ri + e, z0 + w), (ri, z0 + w - e), (ri, z0 + e)], x, y)


def hexagon(af, x=0.0, y=0.0):
    r = af / math.sqrt(3)
    return Face(Wire.make_polygon([Vector(x + r * math.cos(math.radians(60 * k)), y + r * math.sin(math.radians(60 * k)), 0) for k in range(6)], close=True))


def cap_screw(size, length, x, y, z_head, up=1):
    """Socket head screw with the underside of its head at z_head; the shank points to -up."""
    d = float(size[1:]); hd, hh = {"M2": (3.8, 2.0), "M3": (5.5, 3.0)}[size]
    r = d / 2 - 0.05
    s = rev([(0, 0), (hd / 2 - 0.25, 0), (hd / 2, 0.25), (hd / 2, hh - 0.35), (hd / 2 - 0.35, hh), (0, hh)])
    s = fuse(s, rev([(0, -length), (r - 0.3, -length), (r, -length + 0.3), (r, 0.01), (0, 0.01)]))
    s = cut(s, prism(hexagon(H.KEY[size]), hh - hh * 0.55, hh + 1))
    return _place(s, x, y, z_head, up)


def csk_screw(length, x, y, z_top, up=1):
    """M3 countersunk screw; length includes the head; its flat top is at z_top."""
    s = rev([(0, 0), (2.75, 0), (1.45, -1.3), (1.45, -length + 0.3), (1.15, -length), (0, -length)])
    s = cut(s, prism(hexagon(2.0), -1.0, 1))
    return _place(s, x, y, z_top, up)


def _place(s, x, y, z, up):
    if up < 0:
        s = s.moved(Location((0, 0, 0), (1, 0, 0), 180))
    return s.moved(Location((x, y, z)))


def insert(size, x, y, z_face, up=1):
    """Heat-set insert flush with a face at z_face; the hole goes towards -up."""
    od, L, ri = {"M3": (4.6, 5.7, 1.5), "M2": (3.6, 3.0, 1.0)}[size]
    ro = od / 2
    s = rev([(ri, 0), (ro - 0.35, 0), (ro - 0.35, -0.6), (ro, -0.9), (ro, -L * 0.85), (ro - 0.4, -L), (ri, -L)])
    return _place(s, x, y, z_face, up)


def yinsert(x, z, y_face):
    """M3 insert in the underside (-y) of the joint."""
    s = insert("M3", 0, 0, 0)
    return s.moved(Location((x, y_face, z), (1, 0, 0), 90))


def dowel(d, L, x, y, z0):
    c = min(0.5, d * 0.12); r = d / 2 - 0.02                        # a hair under size, so that touching steel is not counted as overlap
    return rev([(0, 0), (r - c, 0), (r, c), (r, L - c), (r - c, L), (0, L)]).moved(Location((x, y, z0)))


def group(solids, colour):
    return [(Compound(children=[q for s in solids for q in s.solids()]), colour)]


def y_on_circle(R, x):
    return -math.sqrt(R * R - x * x)


# ---------------------------------------------------------------- rear cap: the back slice
@part
def rear_cap(g):
    Ro, ri, z1, t, gr = g.Ro, g.r_cap_in, g.z_rim, g.z_cap1, g.groove
    b = 2.4
    body = rev([(0, 0), (Ro - b, 0), (Ro, b), (Ro, z1 - gr), (Ro - gr, z1), (ri, z1), (ri, t + 2), (ri - 2, t), (0, t)])
    zs = g.z_board0 - 10.0                                          # brass standoffs are 10 mm
    posts = [cyl(g.post, t - 0.5, zs, *pol(g.r_post, a)) for a in g.a_post]
    body = fuse(body, *posts)
    tools = []
    zh = 3.4
    for a in g.a_post:
        x, y = pol(g.r_post, a)
        tools += [cyl(g.r_cb, -1, zh, x, y), cyl(g.r_m3, zh - 0.1, zs + 1, x, y)]
    keep = [(*pol(g.r_post, a), g.post + 1.4) for a in g.a_post]
    for o in g.cap_openings:                                        # plugs: rectangles in the rear face
        tools.append(spin_at(rrect(o["w"], o["h"], min(1.2, o["w"] / 3)), o["x"], o["y"], o["rot"], -1, t + 3))
        tools.append(chamfer_rim(o, 0.5))
        keep.append((o["x"], o["y"], 0.5 * math.hypot(o["w"], o["h"]) + 1.6))
    for s in grill_slots(33.5, 2.6, 6.6, 45.0, keep):
        tools.append(prism(stadium(*s, 2.6), -1, t + 1))
    for o in g.wall_openings:                                       # USB and side exits: a tunnel through the wall
        bx = prism(rrect(o["w"], o["h"], min(2.0, o["h"] / 2 - 0.1)), 30.0, Ro + 5)     # along local z, then turned to point outwards
        big = prism(rrect(o["w"] + 3.0, o["h"] + 3.0, 2.5), Ro * 0.6, Ro + 5)
        loc = Location(Plane((o["dx"], o["dy"], o["z"]), x_dir=(-math.sin(o["a"]), math.cos(o["a"]), 0), z_dir=(math.cos(o["a"]), math.sin(o["a"]), 0)))
        tools += [bx.moved(loc), cut(big.moved(loc), cyl(Ro - 1.0, -5, z1 + 5))]      # shallow recess of even depth, following the wall
    return [(cut(body, *tools), "bread")]


def spin_at(face, x, y, a, z0, z1):
    return prism(face.moved(Location((x, y, 0), (0, 0, 1), a)), z0, z1)


def chamfer_rim(o, c):
    """45 degree lead-in around a rectangular opening in the rear face."""
    w, h = o["w"], o["h"]
    lo = Wire.make_rect(w + 2 * c, h + 2 * c); hi = Wire.make_rect(w, h).moved(Location((0, 0, c)))
    return Solid.make_loft([lo, hi], ruled=True).moved(Location((o["x"], o["y"], 0), (0, 0, 1), o["rot"]))


def grill_slots(R, w, pitch, angle, keep, min_len=5.0):
    """Parallel slots clipped to a disc and to keep-out circles. Returns centre-line end points."""
    out = []
    ca, sa = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    n = int(R // pitch)
    for i in range(-n, n + 1):
        d = i * pitch
        half = math.sqrt(max(R * R - d * d, 0)) - w / 2
        iv = [(-half, half)]
        for kx, ky, kr in keep:
            u, v = kx * ca + ky * sa, -kx * sa + ky * ca
            q = kr + w / 2
            if abs(v - d) >= q:
                continue
            h = math.sqrt(q * q - (v - d) ** 2) + w * 0.15
            nxt = []
            for a, b in iv:
                nxt += [(a, min(b, u - h)), (max(a, u + h), b)]
            iv = [(a, b) for a, b in nxt if b - a > min_len]
        for a, b in iv:
            out.append(((a * ca - d * sa, a * sa + d * ca), (b * ca - d * sa, b * sa + d * ca)))
    return out


# ---------------------------------------------------------------- mount plate
@part
def mount(g):
    if g.hr:
        return mount_open(g)
    Ro, z0, z1, zr, gr = g.Ro, g.z_mount0, g.z_mount1, g.z_rim, g.groove
    ri = g.r_bolt - 2.7
    # rim, a lip that centres the rear cap, and a pilot step that centres the motor housing (all printable front face down)
    body = rev([(0, z0), (ri, z0), (ri, zr), (g.r_cap_in - 1.8, zr), (g.r_cap_in - 1.8, zr - 2.0), (g.r_cap_in - 0.6, zr - 2.0), (g.r_cap_in - 0.15, zr - 1.5), (g.r_cap_in - 0.15, zr),
                (Ro - gr, zr), (Ro, zr + gr), (Ro, z1 - 2.4), (Ro - 1.2, z1 - 1.2), (Ro - 1.2, z1), (0, z1)])
    body = fuse(body, *[cyl(g.post, g.z_board1, z0 + 0.5, *pol(g.r_post, a)) for a in g.a_post])
    t = [cyl(11.0, z0 - 1, z1 + 1)]
    hs = g.stator_h
    for k in range(hs["n"]):
        x, y = pol(hs["bcd_mm"] / 2, hs["angle0_deg"] + 360 / hs["n"] * k)
        t += [cyl(g.r_m3, z0 - 1, z1 + 1, x, y), cyl(g.r_cb, z0 - 1, z0 + g.sink, x, y)]      # sunk heads: more air to the sensor board and the solder points
    for a in g.a_post:
        x, y = pol(g.r_post, a); t.append(cyl(g.r_ins3, g.z_board1 - 1, g.z_board1 + g.d_ins3, x, y))
    for a in g.a_mount:
        x, y = pol(g.r_bolt, a)
        if Ro - 1.2 - g.r_bolt - g.r_m3 < 0.8:                     # too little left beside the hole in the pilot step: open it
            t.append(prism(stadium((x, y), pol(Ro + 4, a), 2 * g.r_m3 + 0.5), z1 - 2.7, z1 + 1))      # wider than the hole: tangent faces break the solid
        t += [cyl(g.r_m3, zr - 1, z1 + 1, x, y), head_pocket(g, g.r_bolt, a, zr, zr + 3.2), cyl(g.r_cb, zr - 3, zr + 0.1, x, y)]
    # cooling: air passes from the bay through the plate to the motor and out of its slots
    t += [prism(arc_slot(24.0, 4.6, 45 + 90 * q - 27, 45 + 90 * q + 27), z0 - 1, z1 + 1) for q in range(4)]
    busy = [wire_angle(g), g.a_duct]
    for a in g.a_post:                                             # outer slots between the posts, except where the wires come through
        if not any(-10 < (w - a) % 360 < 100 for w in busy):
            t.append(prism(arc_slot(31.4, 4.6, a + 13, a + 77), z0 - 1, z1 + 1))
    ex, ey = g.wire_exit; a = math.atan2(ey, ex); tx, ty = -math.sin(a) * 3.6, math.cos(a) * 3.6
    t.append(prism(stadium((ex - tx, ey - ty), (ex + tx, ey + ty), 5.0), z0 - 1, z1 + 1))
    t += duct_cuts(g, z1)
    return [(cut(body, *t), "lettuce")]


def wire_angle(g):
    return math.degrees(math.atan2(g.wire_exit[1], g.wire_exit[0]))


def duct_cuts(g, z1):
    """Sensor cable: down through the rim, then inwards over the edge of the circuit carrier."""
    zr = g.z_rim; dx, dy = g.duct; k = 33.5 / math.hypot(dx, dy)
    return [cyl(g.r_duct, zr - 3, z1 + 1, dx, dy), prism(stadium((dx, dy), (dx * k, dy * k), 2 * g.r_duct), zr - 2.5, g.z_mount0 + 0.6), prism(stadium((dx, dy), (dx * 1.12, dy * 1.12), 2 * g.r_duct), zr - 2.5, zr)]


LEAD_W, LEAD_L = 4.0, 10.0                                          # clear slot for the three phase leads, across and along
SLOT_W, SLOT_L = LEAD_W + 2.0, LEAD_L + 2.0                          # slot in the metal: room for a printed sleeve, so that no lead touches an aluminium edge


def lead_slot(g, w, l, grow=0.0):
    """Slot face at the phase leads, long side along the circumference."""
    ex, ey = g.wire_exit; a = math.atan2(ey, ex); h = (l - w) / 2; tx, ty = -math.sin(a) * h, math.cos(a) * h
    return stadium((ex - tx, ey - ty), (ex + tx, ey + ty), w + 2 * grow)


def mount_open(g):
    """Mount for a joint with a heat ring: an open frame. It carries the circuit carrier and the clamp screws; the aluminium carries the motor."""
    Ro, z0, z1, zr, gr = g.Ro, g.z_mount0, g.z_mtop, g.z_rim, g.groove
    ri = g.r_bolt - 2.7
    body = rev([(ri, z1), (ri, zr), (g.r_cap_in - 1.8, zr), (g.r_cap_in - 1.8, zr - 2.0), (g.r_cap_in - 0.6, zr - 2.0), (g.r_cap_in - 0.15, zr - 1.5), (g.r_cap_in - 0.15, zr), (Ro - gr, zr), (Ro, zr + gr), (Ro, z1 - gr), (Ro - gr, z1)])
    more = []
    for a in g.a_post:                                              # posts, tied to the rim over their full width
        more += [cyl(g.post, g.z_board1, z1, *pol(g.r_post, a)), prism(stadium(pol(g.r_post, a), pol(ri + 1.0, a), 2 * g.post), z0, z1)]
    clip = cyl(Ro - 1.5, zr, z1)
    more += [one(cyl(g.r_cb + 1.0, zr, z1, *pol(g.r_bolt, a)).intersect(clip)) for a in g.a_mount]      # plastic all round the screw heads
    more.append(one(cyl(g.r_duct + 1.3, zr, z1, *g.duct).intersect(clip)))
    r = math.hypot(*g.wire_exit); r0 = r - SLOT_W / 2 - 1.6; r1 = ri + 1.0
    more.append(prism(rrect(r1 - r0, SLOT_L + 3.2, 1.6).moved(Location((*pol((r0 + r1) / 2, wire_angle(g)), 0), (0, 0, 1), wire_angle(g))), z0, z1))      # seat of the wire sleeve
    body = fuse(body, *more)
    t = [cyl(g.r_ins3, g.z_board1 - 1, z1 + 1, *pol(g.r_post, a)) for a in g.a_post]
    for a in g.a_mount:
        x, y = pol(g.r_bolt, a); t += [cyl(g.r_m3, zr - 1, z1 + 1, x, y), head_pocket(g, g.r_bolt, a, zr, zr + 3.2), cyl(g.r_cb, zr - 3, zr + 0.1, x, y)]
    t += [prism(lead_slot(g, SLOT_W, SLOT_L), z0 - 1, z1 + 1), *duct_cuts(g, z1)]
    return [(cut(body, *t), "lettuce")]


# ---------------------------------------------------------------- heat ring: the only metal slice
def heat_ring_plan(g):
    """The flat outline, once, for the solid, the DXF and the drawing: outer radius, round holes (x, y, r, what), slots (p0, p1, width, what)."""
    hs = g.stator_h
    holes = [(0.0, 0.0, 11.6, "middle: magnet and air to the windings")]
    holes += [(*pol(hs["bcd_mm"] / 2, hs["angle0_deg"] + 360 / hs["n"] * k), g.r_m3, "motor screw") for k in range(hs["n"])]
    holes += [(*pol(g.r_bolt, a), 1.9, "clamp screw") for a in g.a_mount]                                   # the plastic holes locate; these only let the screw through
    holes += [(*g.duct, round(g.r_duct + 0.8, 2), "sensor cable")]
    w = wire_angle(g)
    holes += [(*pol(28.0, w + 45 * k), 4.0, "air") for k in range(1, 8)]
    ex, ey = g.wire_exit; a = math.radians(w); h = (SLOT_L - SLOT_W) / 2; tx, ty = -math.sin(a) * h, math.cos(a) * h
    return dict(r=g.Ro, holes=holes, slots=[((ex - tx, ey - ty), (ex + tx, ey + ty), SLOT_W, "motor leads")])


@part
def heat_ring(g):
    p = heat_ring_plan(g); z0, z1 = g.z_mtop, g.z_mount1; c = 0.25  # the edge is broken with a file
    body = rev([(0, z0), (p["r"] - c, z0), (p["r"], z0 + c), (p["r"], z1 - c), (p["r"] - c, z1), (0, z1)])
    return [(cut(body, *[cyl(r, z0 - 1, z1 + 1, x, y) for x, y, r, _ in p["holes"]], *[prism(stadium(a, b, w), z0 - 1, z1 + 1) for a, b, w, _ in p["slots"]]), "aluminium")]


@part
def wire_grommet(g):
    """Printed sleeve in the slot of the heat ring: keeps the motor leads off the metal edge."""
    z0, z1 = g.z_mount0, g.z_mount1
    tube = fuse(prism(lead_slot(g, SLOT_W, SLOT_L, -0.1), z0, z1 + 0.5), prism(lead_slot(g, SLOT_W, SLOT_L, 1.1), z1, z1 + 1.0))
    tube = cut(tube, *[cyl(4.6, z1, z1 + 9, *pol(g.r_bolt, a)) for a in g.a_mount])                       # the flange gives way to the screw bosses of the motor housing
    return [(cut(tube, prism(lead_slot(g, LEAD_W, LEAD_L), z0 - 1, z1 + 2)), "accent")]


# ---------------------------------------------------------------- motor housing with the rear bearing seat
def vent_angles(g, zones, pitch_mm=8.6):
    """Slot angles that fill the gaps between solid zones [(angle, half width deg)] evenly."""
    z = sorted(zones); out = []
    for i, (a, h) in enumerate(z):
        b, hb = z[(i + 1) % len(z)]
        b += 360 if i == len(z) - 1 else 0
        lo, hi = a + h, b - hb
        span = math.radians(hi - lo) * g.Ro
        n = int((span + (pitch_mm - g.vent)) // pitch_mm)
        if n > 0:
            step = (hi - lo) / n
            out += [lo + step * (k + 0.5) for k in range(n)]
    return out


def foot_depth(g):
    """Inner face (y) of the block that holds the cradle screws."""
    return y_on_circle(g.Ro, g.foot_dx) + g.d_ins3 + 1.4 + 1.2


def vent_zones(g):
    """Where the motor housing stays closed: the six screw bosses, the cradle block at the bottom and the sensor cable duct. (angle, half width) in degrees."""
    foot = math.degrees(math.asin((g.foot_dx + g.r_ins3 + 2.0 + 0.8) / g.Ro))
    return [(a, foot if a == 270 else 6.6) for a in g.a_main] + [(g.a_duct, 5.6)]


def vent_span(g):
    """(z0, z1) of the slots: they start right above the heat ring, so that the incoming air washes over it."""
    return g.z_mount1 + 3.2, g.z_bearing_rear1 - 3.3 - 2.5


@part
def housing(g):
    Ro, z0, z1, gr = g.Ro, g.z_mount1, g.z_bearing_rear1, g.groove
    foot = [(Ro - gr, z0), (Ro, z0 + gr)] if g.hr else [(Ro - 1.1, z0), (Ro - 1.1, z0 - 1.05), (Ro - gr, z0 - 1.35), (Ro, z0 - 0.55)]      # flat on the metal, or a lip that centres on the plastic mount
    rw = Ro - 3.4; rs = g.r_o + g.seat / 2; b0 = g.z_bearing_rear0
    zw = z1 - 3.3
    body = rev(foot + [(Ro, z1 - gr), (Ro - gr, z1), (rs, z1), (rs, b0), (rs - 0.9, b0), (rs - 1.6, b0 - 0.7),
                (rs - 1.6, b0 - 1.6), (rs + 3.0, b0 - 1.6), (rs + 3.0, zw), (rw, zw), (rw, z0)])
    clip = cyl(Ro - 1.65, z0, z1 - gr)
    bosses = [cyl(4.4, z0, z1 - 1, *pol(g.r_bolt, a)) for a in g.a_main] + [cyl(g.r_duct + 1.5, z0, z1 - 1, *g.duct)]
    # block for the two cradle screws; its front side slopes at 45 degrees, so it prints without support
    hx, y0, zf = g.foot_dx + g.r_ins3 + 2.0, foot_depth(g), z0 + g.foot_h
    sec = Face(Wire.make_polygon([Vector(0, y, z) for y, z in ((-Ro, z0), (y0, z0), (y0, zf), (-rw - 0.5, zf + y0 + rw + 0.5), (-Ro, zf + y0 + rw + 0.5))], close=True))
    bosses.append(Solid.extrude(sec.moved(Location((-hx, 0, 0))), Vector(2 * hx, 0, 0)))
    body = fuse(body, *[one(b.intersect(clip)) for b in bosses])
    t = [rev([(g.r_sp0 - 0.2, z1 - 1.6), (g.r_sp1 + 0.05, z1 - 1.6), (g.r_sp1 + 0.05, z1 + 1), (g.r_sp0 - 0.2, z1 + 1)])]
    t += [cyl(g.r_ins3, z1 - 10.5, z1 + 1, *pol(g.r_bolt, a)) for a in g.a_main]
    t += [cyl(g.r_ins3, z0 - 1, z0 + g.d_ins3 + 1, *pol(g.r_bolt, a)) for a in g.a_mount]
    t.append(cyl(g.r_duct, z0 - 3, z1 + 1, *g.duct))
    for s in (-1, 1):
        x = s * g.foot_dx; y = y_on_circle(Ro, x); t.append(ycyl(g.r_ins3, x, g.z_foot[0], y - 3, y + g.d_ins3 + 1.4))
    lo, hi = vent_span(g)
    w = g.vent
    slot = Solid.extrude(stadium((lo + w / 2, 0), (hi - w / 2, 0), w).moved(Location((0, 0, 30.0))), Vector(0, 0, Ro - 28.0))
    slot = slot.moved(Location(Plane((0, 0, 0), x_dir=(0, 0, 1), z_dir=(1, 0, 0))))
    t += [spin(slot, a) for a in vent_angles(g, vent_zones(g))]
    return [(cut(body, *t), "patty")]


# ---------------------------------------------------------------- ring gear in two halves
def toothed_bore(g, blank, z_ref, z_end):
    """Give `blank` (plain bore of radius r_in + 0.05 from z_ref to z_end, z_ref being one of its flat ends) its ring teeth.

    Done by exchanging faces and sewing, not by a boolean: 0.5 s instead of 20 s, and exact.
    """
    rb = g.r_in + 0.05
    seg, info = P.gear_tooth(g.zr, g.m, g.pa, g.flank, fillet=g.fillet, space=True)
    f = spin(Face(tooth_wire(seg, g.zr, info)), 180.0 / g.zr if g.zp % 2 == 0 else 0.0)
    tool = twisted(f, z_ref, z_end, -P.twist_rad(g.zr, g.m, g.helix, abs(z_end - z_ref)))
    ends, side = {}, []
    for q in tool.faces():
        if q.geom_type == GeomType.PLANE and (abs(q.center().Z - z_ref) < 1e-6 or abs(q.center().Z - z_end) < 1e-6):
            ends[abs(q.center().Z - z_ref) < 1e-6] = q
        else:
            side.append(q)
    keep, cap, extra = [], None, []
    for q in blank.faces():
        c = q.center().Z; bb = q.bounding_box()
        if q.geom_type == GeomType.PLANE and abs(c - z_ref) < 1e-6:
            cap = q
        elif q.geom_type == GeomType.CYLINDER and abs(bb.max.X - rb) < 1e-3 and bb.min.X < 0:
            lo, hi = bb.min.Z, bb.max.Z                              # the plain bore; whatever lies beyond the teeth stays
            far = hi if z_ref < z_end else lo
            if abs(far - z_end) > 1e-6:
                extra = [x for x in cyl(rb, min(far, z_end), max(far, z_end)).faces() if x.geom_type == GeomType.CYLINDER]
        else:
            keep.append(q)
    circ = lambda w: abs(w.bounding_box().max.X - rb) < 1e-3
    new_cap = Face(cap.outer_wire(), [w for w in cap.inner_wires() if not circ(w)] + [ends[True].outer_wire()])
    ring = Face(Wire.make_circle(rb, Plane((0, 0, z_end))), [ends[False].outer_wire()])
    s = Solid(Shell(Face.sew_faces(keep + extra + side + [new_cap, ring])[0]))
    return s if s.volume > 0 else Solid(s.wrapped.Reversed())


def ring_holes(g, z0, z1):
    return [cyl(g.r_m3, z0 - 3, z1 + 3, *pol(g.r_bolt, a)) for a in g.a_main] + [cyl((3 + g.comp) / 2, z0 - 3, z1 + 3, *pol(g.r_bolt, a)) for a in g.a_dowel] + \
           [cyl(g.r_duct, z0 - 3, z1 + 3, *g.duct)]


def ring_rear_profile(g, z1):
    Ro, z0, gr, zt = g.Ro, g.z_ring0, g.groove, g.z_gears0 - g.gap
    c = g.r_in + 0.05 - g.r_sp0
    return [(g.r_sp0, z0 - 1.4), (g.r_sp1 - 0.3, z0 - 1.4), (g.r_sp1, z0 - 1.1), (g.r_sp1, z0), (Ro - gr, z0), (Ro, z0 + gr), (Ro, z1 - gr), (Ro - gr, z1)], c, zt


def chin(g, z1):
    """Closes the underside of the sensor lobe: grows out of the ring at 45 degrees, so it prints without support."""
    L = g.lobe - g.Ro + 0.6; zlow = (g.z_apex if g.kind == "planetary" else g.z_ring0) + g.groove
    zc = max(z1 - L - 1.2, zlow); zt = min(zc + L, z1 - 1.2)      # steeper than 45 degrees only if the ring is too short
    s = prism(lobe_outline(g), zc, z1)
    s = one(s.chamfer(g.groove, None, [e for e in s.edges() if abs(e.center().Z - z1) < 1e-6]))
    s = one(s.intersect(rev([(g.r_in + 1.5, zc), (g.Ro, zc), (g.Ro + L, zt), (g.Ro + L, z1), (g.r_in + 1.5, z1)])))
    return one(s.intersect(box(20, g.lobe + 5, -30, 30, zc, z1)))


@part
def ring_rear(g):
    z1, rb = g.z_apex, g.r_in + 0.05
    pts, c, zt = ring_rear_profile(g, z1)
    body = cut(rev(pts + [(rb, z1), (rb, zt), (g.r_sp0, zt - c)]), *ring_holes(g, g.z_ring0, z1))
    return [(toothed_bore(g, body, z1, zt), "cheese")]


@part
def ring_front(g):
    z0, z1, Ro, gr, rb = g.z_apex, g.z_ring1, g.Ro, g.groove, g.r_in + 0.05
    body = fuse(rev([(rb, z0), (Ro - gr, z0), (Ro, z0 + gr), (Ro, z1 - gr), (Ro - gr, z1), (rb, z1)]), chin(g, z1))
    body = cut(body, *ring_holes(g, z0, z1))
    return [(toothed_bore(g, body, z0, g.z_gears1), "cheese2")]


# ---------------------------------------------------------------- sun, planets, planet carrier
def flange_screw_xy(g):
    h = g.rotor_h
    return [pol(h["bcd_mm"] / 2, h["angle0_deg"] + 360 / h["n"] * k) for k in range(h["n"])]


@part
def sun(g):
    seg, info = P.gear_tooth(g.zs, g.m, g.pa, g.flank, fillet=g.fillet)
    f = Face(tooth_wire(seg, g.zs, info))
    half = g.face / 2 + g.gap
    teeth = herringbone(f, g.z_apex, half, P.twist_rad(g.zs, g.m, g.helix, half))
    rf, z0, zt, rt = g.r_flange, g.z_bell, g.z_apex - half, info["rt"]
    rn = max(info["rr"], g.pin_R - (g.zp / 2 + 1) * g.m - 0.4) + 0.05
    head_in = g.rotor_h["bcd_mm"] / 2 - 3.05
    hub = rev([(0, z0), (rf - 0.4, z0), (rf, z0 + 0.4), (rf, z0 + g.fl - 0.4), (rf - 0.4, z0 + g.fl), (max(head_in, rn), z0 + g.fl), (rn, z0 + g.fl + 1.2), (rn, max(zt - (rt - rn), z0 + g.fl + 1.25)), (rt, zt), (0, zt)])
    rb = (g.mech["front_stub_d_mm"] + g.comp) / 2; h = g.mech["front_stub_mm"] + 0.5
    t = [rev([(0, z0 - 1), (rb + 0.4, z0 - 1), (rb + 0.4, z0), (rb, z0 + 0.4), (rb, z0 + h), (0, z0 + h + rb)])]
    t += [csk_hole(x, y, z0 + g.fl, g.fl + 1, g.r_m3, 2.95) for x, y in flange_screw_xy(g)]
    return [(fuse(cut(hub, *t), teeth), "accent")]


@part
def planet(g):
    """Local frame: its own axis, z as in the joint."""
    seg, info = P.gear_tooth(g.zp, g.m, g.pa, g.flank, fillet=g.fillet)
    f = Face(tooth_wire(seg, g.zp, info))
    body = herringbone(f, g.z_apex, g.face / 2, -P.twist_rad(g.zp, g.m, g.helix, g.face / 2))
    z0, z1, rb = g.z_gears0, g.z_gears1, (g.pb["od"] + g.seat) / 2
    d = g.pb["w"] - g.gap; rt = g.pin_d / 2 + 0.6; rl = rb - 0.75
    bore = rev([(0, z0 - 1), (rb + 0.3, z0 - 1), (rb + 0.3, z0), (rb, z0 + 0.3), (rb, z0 + d), (rl, z0 + d), (rt, z0 + d + (rl - rt)), (rt, z1 - d - (rl - rt)), (rl, z1 - d), (rb, z1 - d), (rb, z1 - 0.3),
                (rb + 0.3, z1), (rb + 0.3, z1 + 1), (0, z1 + 1)])
    return [(cut(body, bore), "planet")]


def journal_rear(g, rb):
    """Rear plate: a journal in the rear bearing whose back follows the cone of the motor bell, 1 mm away from it."""
    z0, z1, r = g.z_rear_plate0, g.z_rear_plate1, g.r_i - 0.03
    zc = lambda q: g.z_bell - H.bell_drop(g.shape, q) + 1.0
    rel = g.r_race_i + 0.2
    return [(rb, zc(rb)), (r - 0.4, zc(r - 0.4)), (r, zc(r) + 0.4), (r, z0), (rel, z0), (rel, z0 + 0.4), (g.r_plate_r - 0.5, z0 + 0.4), (g.r_plate_r, z0 + 0.9), (g.r_plate_r, z1 - 0.5),
            (g.r_plate_r - 0.5, z1), (rb, z1)]


def pin_angles(g):
    return [360 / g.n * k for k in range(g.n)]


def web_angles(g):
    return [360 / g.n * (k + 0.5) for k in range(g.n)]


@part
def planet_carrier_rear(g):
    z0, z1 = g.z_rear_plate0, g.z_rear_plate1
    body = rev(journal_rear(g, g.r_flange + 0.8))
    t = []
    for a in pin_angles(g):
        x, y = pol(g.C, a)
        t += [cyl((g.pin_d + g.comp) / 2, z0, z1 + 1, x, y), rev([(g.pin_d / 2 + 0.95, z1 - 0.4), (g.pb["od"] / 2 + 0.5, z1 - 0.4), (g.pb["od"] / 2 + 0.5, z1 + 1), (g.pin_d / 2 + 0.95, z1 + 1)], x, y)]
    rb, q = g.r_flange + 0.8, g.C - g.pin_d / 2 - 1.6
    if g.C - g.pb["od"] / 2 - 0.5 - rb < 0.85:                     # wide planet bearings: their recesses would leave a paper-thin rim at the bore
        t.append(rev([(rb - 1, z1 - 0.4), (q, z1 - 0.4), (q, z1 + 1), (rb - 1, z1 + 1)]))
    for a in web_angles(g):
        x, y = pol(g.r_web, a)
        t += [csk_hole(x, y, z0 + 0.4, 6, g.r_m3, 2.95, up=-1), cyl(2.95, z0 - 9, z0 + 0.41, x, y)]
    return [(cut(body, *t), "metal_print")]


def cone_front(g, z):
    """Radius of the 50 degree cone under the front bearing shoulder (printable hub-down, and the seat of the sensor gear)."""
    za, zb = g.z_front_plate0 + g.cone_from, g.z_front_plate1
    ra, rb = g.r_plate_f, g.r_shoulder
    return ra if z <= za else rb if z >= zb else ra + (rb - ra) * (z - za) / (zb - za)


def hub_profile(g, bore):
    z0, zs, z1, r = g.z_front_plate0, g.z_front_plate1, g.z_out, g.r_i - 0.03
    za = z0 + g.cone_from
    out = [(r - 0.8, z1), (r, z1 - 0.8), (r, zs), (g.r_shoulder, zs), (g.r_plate_f, za)]
    if g.kind == "planetary":                                      # rim set back 0.4 mm, so the bearing recesses do not leave a sliver at the edge
        q = g.C + g.pin_d / 2 + 1.6
        out += [(g.r_plate_f, z0 + 0.4), (q, z0 + 0.4), (q, z0)] if q < g.r_plate_f - 0.5 else [(g.r_plate_f, z0)]
    else:
        out += [(g.r_plate_f, z0)]
    return bore + out


def notch_angles(g):
    """Three drive notches between hub and sensor gear, kept away from the pin holes."""
    far = lambda a: min(abs((a + 120 * k - 360 / g.n * j + 180) % 360 - 180) for k in range(3) for j in range(g.n))
    a = 30 if far(30) >= 25 else max(range(0, 120, 5), key=far)
    return [a, a + 120, a + 240]


def output_holes(g):
    t = []
    for k in range(g.n_obc):
        t.append(cyl(g.r_ins3, g.z_out - g.d_ins3 - 3.0, g.z_out + 1, *pol(g.r_obc, 360 / g.n_obc * k)))
    # drive notches for the sensor gear, and a zero mark on the output face
    for a in notch_angles(g):
        t.append(spin(box(g.r_plate_f - 1.6, g.r_plate_f + 3, -1.5, 1.5, g.z_front_plate0 - 1, g.z_front_plate0 + 3.7), a))
    t.append(spin(box(g.r_i - 2.9, g.r_i + 1, -0.6, 0.6, g.z_out - 0.6, g.z_out + 1), -90))
    return t


@part
def planet_carrier(g):
    """Front plate, three webs and the output hub in one piece: the torque path has no joint."""
    z0, z1 = g.z_front_plate0, g.z_out
    b = g.r_bore
    body = rev(hub_profile(g, [(b, z0), (b, z1 - 5.0), (b + 0.6, z1 - 4.4), (b + 0.6, z1 - 0.4), (b + 1.0, z1)]))
    zr = g.z_rear_plate1
    blank = rev([(13.6, zr), (g.r_plate_f, zr), (g.r_plate_f, z0 + 0.5), (13.6, z0 + 0.5)])
    rp = (g.zp / 2 + 1) * g.m + 0.6
    webs = one(blank.cut(*[cyl(rp, zr - 1, z0 + 2, *pol(g.C, a)) for a in pin_angles(g)]))
    try:
        ed = [e for e in webs.edges() if e.geom_type == GeomType.LINE and abs(e.tangent_at(0.5).Z) > 0.99]
        webs = webs.fillet(1.0, ed)
    except Exception:
        pass                                                       # sharp webs still work
    body = fuse(body, *webs.solids())
    t = output_holes(g)
    for a in pin_angles(g):
        x, y = pol(g.C, a)
        t += [cyl((g.pin_d + g.comp) / 2, z0 - 1, z0 + g.pin_front, x, y),
              rev([(g.pin_d / 2 + 0.95, z0 - 1), (g.pb["od"] / 2 + 0.5, z0 - 1), (g.pb["od"] / 2 + 0.5, z0 + 0.4), (g.pin_d / 2 + 0.95, z0 + 0.4)], x, y)]
    t += [cyl(g.r_ins3, zr - 1, zr + g.d_ins3 + 0.6, *pol(g.r_web, a)) for a in web_angles(g)]
    return [(cut(body, *t), "metal_print")]


# ---------------------------------------------------------------- output sensor drive
@part
def sensor_gear(g):
    seg, info = P.gear_tooth(g.e_zo, g.e_m, g.e_pa, g.flank, fillet=0.25)
    body = prism(Face(tooth_wire(seg, g.e_zo, info)), g.z_en0, g.z_en1)
    za, c, top = g.z_front_plate0 + g.cone_from, 0.1, g.z_front_plate1
    if not g.cone_support:                                          # collar up to the shoulder: the bearing shim holds the gear down, so it needs no glue
        body = fuse(body, cyl(g.r_shoulder + 3.1, g.z_en1 - 0.5, top - 0.1))
    zs = [g.z_en0 - 1, za, top] if top > za else [g.z_en0 - 1, za]
    zs.append(max(g.z_en1, top) + 1)
    plug = rev([(0, zs[0])] + [(cone_front(g, z) + c, z) for z in zs] + [(0, zs[-1])])
    plug = cut(plug, *[spin(box(g.r_plate_f - 1.35, g.r_plate_f + 3, -1.35, 1.35, zs[0] - 1, zs[-1] + 1), a) for a in notch_angles(g)])
    return [(cut(body, plug), "accent")]


@part
def pinion(g):
    seg, info = P.gear_tooth(g.e_zp, g.e_m, g.e_pa, g.flank, fillet=0.25)
    body = prism(Face(tooth_wire(seg, g.e_zp, info)), g.z_en0, g.z_en1)
    z2, r = g.z_shaft1, g.p6["id"] / 2 - 0.02
    shaft = rev([(0, g.z_en1 - 0.5), (r + 0.9, g.z_en1 - 0.5), (r + 0.9, g.z_pk), (r, g.z_pk), (r, z2 - 0.4), (r - 0.4, z2), (0, z2)])
    pocket = cyl((g.mag["d"] + 0.1) / 2, z2 - g.mag["h"], z2 + 1)
    return [(cut(fuse(body, shaft), pocket), "accent")]


def lobe_outline(g, grow=0.0):
    """Housing outline: the round body plus the sensor lobe, blended with radii as large as the lobe allows."""
    x1, hw = g.lobe + grow, g.lobe_hw + grow
    R = g.Ro + grow
    if x1 < R + 0.4:
        return Face(Wire.make_circle(R))
    # tangent blend, exact: circle R, box side y = hw, fillet f outside both, corner c
    for f, c in ((5, 4.5), (5, 3), (4, 3), (3, 3), (2, 2.5), (1.5, 2), (1, 1.5), (0.5, 1), (0.3, 0.6)):
        yc = hw + f; xc = math.sqrt((R + f) ** 2 - yc ** 2)
        if xc <= x1 - c - 0.05:
            break
    else:
        return Face(Wire.make_circle(R))
    ang = math.atan2(yc, xc)
    p_circ = (R * math.cos(ang), R * math.sin(ang))
    V = lambda x, y: Vector(x, y, 0)
    mid = lambda cx, cy, r, a0, a1: V(cx + r * math.cos((a0 + a1) / 2), cy + r * math.sin((a0 + a1) / 2))
    e = [Edge.make_three_point_arc(V(*p_circ), V(-R, 0), V(p_circ[0], -p_circ[1])),
         Edge.make_three_point_arc(V(p_circ[0], -p_circ[1]), mid(xc, -yc, f, math.pi - ang, math.pi / 2), V(xc, -hw))]
    if x1 - c - xc > 1e-6:
        e.append(Edge.make_line(V(xc, -hw), V(x1 - c, -hw)))
    e += [Edge.make_three_point_arc(V(x1 - c, -hw), mid(x1 - c, -hw + c, c, -math.pi / 2, 0), V(x1, -hw + c)), Edge.make_line(V(x1, -hw + c), V(x1, hw - c)),
          Edge.make_three_point_arc(V(x1, hw - c), mid(x1 - c, hw - c, c, 0, math.pi / 2), V(x1 - c, hw))]
    if x1 - c - xc > 1e-6:
        e.append(Edge.make_line(V(x1 - c, hw), V(xc, hw)))
    e.append(Edge.make_three_point_arc(V(xc, hw), mid(xc, yc, f, -math.pi / 2, ang - math.pi), V(*p_circ)))
    return Face(Wire(e))


def slab(face, z0, z1, c0, c1):
    """Extruded outline with chamfers c0 (at z0) and c1 (at z1) around its outer edge."""
    s = prism(face, z0, z1)
    for c, z in ((c0, z0), (c1, z1)):
        if c > 0:
            s = one(s.chamfer(c, None, [e for e in s.edges() if abs(e.center().Z - z) < 1e-6]))
    return s


def main_screw(g):
    """(length, z of the head seat) for the six long screws that clamp ring, front housing and motor housing."""
    tip_hi, tip_lo = g.z_ring0 - 5.4, g.z_ring0 - 9.5
    L = H.pick_length("M3", g.z_front_housing0 + 3.0 - tip_hi, g.z_front_housing1 - 3.3 - tip_lo)
    zh = min(g.z_front_housing1 - 3.3, tip_hi + L)
    return L, zh


@part
def front_housing(g):
    z0, z1, gr = g.z_front_housing0, g.z_front_housing1, g.groove
    body = slab(lobe_outline(g), z0, z1, gr, gr)
    rs = g.r_o + g.seat / 2
    ax = g.ax
    # wide pin plates reach past the bearing seat: follow their cone with 0.6 mm of air until the seat begins
    wide = []
    if cone_front(g, g.z_pk) + 0.6 > rs:
        zs = [g.z_pk + (g.z_bearing_front0 - g.z_pk) * i / 40 for i in range(41)]
        zc = next(z for z in zs if cone_front(g, z) + 0.6 <= rs)
        wide = [(cone_front(g, g.z_pk) + 0.6, g.z_pk)] + ([(g.r_plate_f + 0.6, g.z_front_plate0 + g.cone_from)] if g.z_front_plate0 + g.cone_from > g.z_pk else []) + [(rs, zc)]
    t = [rev([(0, z0 - 1), (g.e_zo / 2 * g.e_m + 1.6, z0 - 1), (g.e_zo / 2 * g.e_m + 1.6, g.z_pk), *(wide or [(rs, g.z_pk)]), (rs, g.z_bearing_front1), (rs - 0.9, g.z_bearing_front1),
              (rs - 1.7, g.z_bearing_front1 + 0.3), (rs - 1.7, z1 + 1), (0, z1 + 1)])]
    r6 = (g.p6["od"] + g.seat) / 2
    rp = max(r6 + 0.1, g.e_zp / 2 * g.e_m + g.e_m + 0.6)               # pinion tips or bearing, whichever is wider
    t.append(rev([(0, z0 - 1), (rp, z0 - 1), (rp, g.z_pk), (r6, g.z_pk), (r6, g.z_pb1), (7.6, g.z_pb1), (7.6, z1 + 1), (0, z1 + 1)], ax))
    # pockets for the sockets and solder points of the sensor board, down to the bearing: the lip stays only where there is plastic under it to print on
    t += [prism(rrect(6.8, g.as_w + 0.6, 1.0, ax, 0), g.z_pb1, z1 + 1), prism(rrect(4.0, 14.6, 1.0, ax + 6.35, 0), g.z_pb1, z1 + 1)]
    t += [cyl(g.r_ins2, z1 - g.d_ins2, z1 + 1, ax + hy, hx) for hx, hy in g.as_holes]
    L, zh = main_screw(g)
    for a in g.a_main:
        x, y = pol(g.r_bolt, a); t += [cyl(g.r_m3, z0 - 1, z1, x, y), head_pocket(g, g.r_bolt, a, zh, z1 + 1)]
    t += [cyl(g.r_ins3, z1 - g.d_ins3, z1 + 1, *pol(g.r_face, a)) for a in g.a_face]
    t += [cyl((3 + g.comp) / 2, z0 - 1, g.z_dowel + 20.3, *pol(g.r_bolt, a)) for a in g.a_dowel]
    t.append(cyl(g.r_duct, z0 - 1, z1 + 1, *g.duct))
    for s in (-1, 1):
        x = s * g.foot_dx; y = y_on_circle(g.Ro, x); t.append(ycyl(g.r_ins3, x, g.z_foot[1], y - 3, y + g.d_ins3 + 1.4))
    return [(cut(body, *t), "tomato")]


@part
def face_plate(g):
    z0, z1, gr = g.z_face_plate0, g.z_face_plate1, g.groove
    body = slab(lobe_outline(g), z0, z1, gr, 1.6)
    r = g.r_i + 0.6
    t = [rev([(0, z0 - 1), (r, z0 - 1), (r, z1 - 0.5), (r + 0.5, z1), (r + 0.5, z1 + 1), (0, z1 + 1)])]
    ax = g.ax
    t.append(prism(rrect(g.as_h + 0.6, g.as_w + 0.6, 1.0, ax, 0), z0 - 1, z0 + 3.3))
    t += [cyl(2.3, z0, z0 + 3.75, ax + hy, hx) for hx, hy in g.as_holes]
    dx, dy = g.duct
    t.append(prism(stadium((dx, dy), (dx, dy - 6), 2 * g.r_duct), z0 - 1, z0 + 3.3))
    for a in g.a_face:
        x, y = pol(g.r_face, a); t += [cyl(g.r_m3, z0 - 1, z1 + 1, x, y), cyl(g.r_cb, z1 - 3.2, z1 + 1, x, y)]
    for k in range(36):                                            # degree scale around the output, zero = arm hanging down
        l = 4.4 if k % 9 == 0 else 3.0 if k % 3 == 0 else 1.9
        t.append(spin(box(r + 1.4, r + 1.4 + l, -0.35, 0.35, z1 - 0.5, z1 + 1), 10 * k))
    return [(cut(body, *t), "bread")]


@part
def hub_cap(g):
    b, z1 = g.r_bore + 0.6, g.z_out
    s = rev([(0, z1 - 4.2), (b - 0.35, z1 - 4.2), (b - 0.05, z1 - 3.9), (b - 0.05, z1 - 0.3), (b - 0.35, z1), (4.0, z1), (3.2, z1 - 0.8), (0, z1 - 0.8)])
    return [(s, "accent")]


@part
def preload_shim(g):
    return [(rev([(g.r_i + 0.15, g.z_front_plate1), (g.r_race_i - 0.2, g.z_front_plate1), (g.r_race_i - 0.2, g.z_bearing_front0), (g.r_i + 0.15, g.z_bearing_front0)]), "accent")]


# ---------------------------------------------------------------- cycloidal stage
def cyc_z(g):
    """(z0, z1) of both discs and of their bearings."""
    a0 = g.z_gears0; b0 = a0 + g.t + g.dgap
    w = g.eb["w"]; lip = g.t - w - 1.0
    return dict(d=[(a0, a0 + g.t), (b0, b0 + g.t)], b=[(a0 + 1.0, a0 + 1.0 + w), (b0 + lip, b0 + lip + w)], lip=lip)


@part
def ring(g):
    """Cycloidal ring: twelve half-round lobes printed in one piece with the wall."""
    z1 = g.z_ring1; Ro, gr, rc = g.Ro, g.groove, g.r_in
    pts, _, _ = ring_rear_profile(g, z1)
    rb = g.r_plate_r + 1.0
    body = fuse(rev(pts + [(rb, z1), (rb, g.z_ring0), (g.r_sp0, g.z_ring0)]), chin(g, z1))
    disc = Face(Wire.make_circle(rc))
    lob = [Face(Wire.make_circle(g.Rr - g.flank * 0)).moved(Location((*pol(g.R, 360 / g.N * k), 0))) for k in range(g.N)]
    cav = disc.cut(*lob)
    cav = max(cav.faces(), key=lambda f: f.area)
    t = [prism(cav, g.z_ring0 + 3.6, z1 + 1), cone(rb, rc, g.z_ring0 + 3.61 - (rc - rb), g.z_ring0 + 3.61)]
    return [(cut(body, *t, *ring_holes(g, g.z_ring0, z1)), "cheese")]


def disc_solid(g, turn=0.0):
    pts = P.rot(P.cycloid_disc(g.R, g.Rr, g.E, g.N, g.flank, n=(g.N - 1) * 40), math.radians(turn))
    n = len(pts); per = 40
    V = [Vector(float(a), float(b), 0) for a, b in pts]; V.append(V[0])
    body = prism(Face(Wire([Edge.make_spline(V[i:i + per + 1]) for i in range(0, n, per)])), 0, g.t)
    t = g.t; rs = (g.eb["od"] + g.seat) / 2
    tools = [rev([(0, 1.0), (rs, 1.0), (rs, t - 0.3), (rs + 0.3, t), (rs + 0.3, t + 1), (0, t + 1)]), cyl(rs - 1.2, -1, 2)]
    tools += [cyl(g.r_hole, -1, t + 1, *pol(g.pin_R, 360 / g.n * k)) for k in range(g.n)]
    return cut(body, *tools)


@part
def disc(g):
    """Local frame: disc centre, z from the disc's rear face (z = 0 .. t)."""
    return [(disc_solid(g), "planet")]


@part
def disc_b(g):
    """Second disc for lobe counts where turning the first one round does not line up its pin holes. Drawn already flipped."""
    return [(disc_solid(g, g.disc2_phase), "planet")]


R_CORE = 4.6


def core_face(r, flat):
    """Double-D section."""
    y = math.sqrt(r * r - flat * flat); V = lambda a, b: Vector(a, b, 0)
    return Face(Wire([Edge.make_line(V(flat, -y), V(flat, y)), Edge.make_three_point_arc(V(flat, y), V(0, r), V(-flat, y)), Edge.make_line(V(-flat, y), V(-flat, -y)),
                      Edge.make_three_point_arc(V(-flat, -y), V(0, -r), V(flat, -y))]))


@part
def eccentric_shaft(g):
    z0 = g.z_bell; q = cyc_z(g); (a0, a1), (b0, b1) = q["b"]; rj = g.eb["id"] / 2
    rf = g.r_flange; rn = g.rotor_h["bcd_mm"] / 2 - 3.05
    body = rev([(0, z0), (rf - 0.4, z0), (rf, z0 + 0.4), (rf, z0 + g.fl - 0.4), (rf - 0.4, z0 + g.fl), (rn, z0 + g.fl), (rn, z0 + g.fl + 0.5), (0, z0 + g.fl + 0.5)])
    zsh = a0 - 0.05
    zk = z0 + g.fl + 2.6
    if zsh < zk + 0.5:
        raise ValueError("no room for the shoulder of the first eccentric bearing")
    body = fuse(body, cone(rn, rj + 0.9, z0 + g.fl + 0.4, zk), cyl(rj + 0.9, zk - 0.1, zsh, g.E, 0),
                rev([(0, zsh - 0.5), (rj - 0.02, zsh - 0.5), (rj - 0.02, a1 - 0.35), (rj - 0.3, a1 - 0.05), (0, a1 - 0.05)], g.E), prism(core_face(R_CORE, 3.7), a1 - 0.5, b1 - 0.1))
    rb = (g.mech["front_stub_d_mm"] + g.comp) / 2
    t = [cyl(rb, z0 - 1, z0 + g.mech["front_stub_mm"] + 0.5), cyl((4 + g.comp) / 2, g.z_spine - 0.2, b1 + 1)]
    t += [csk_hole(x, y, z0 + g.fl, g.fl + 1, g.r_m3, 2.95) for x, y in flange_screw_xy(g)]
    t += [cyl(1.45, z0 + g.fl - 0.01, zsh + 9, x, y) for x, y in flange_screw_xy(g)]      # straight path for the 2 mm key
    return [(cut(body, *t), "accent")]


@part
def eccentric_sleeve(g):
    """Second eccentric: slides over the flats of the shaft after the first disc is on."""
    q = cyc_z(g); (a0, a1), (b0, b1) = q["b"]; rj = g.eb["id"] / 2
    rs = rj + 0.75
    body = fuse(rev([(0, a1), (rs, a1), (rs, b0), (0, b0)]), rev([(0, b0 - 0.5), (rj - 0.02, b0 - 0.5), (rj - 0.02, b1 - 0.3), (rj - 0.3, b1), (0, b1)], -g.E))
    return [(cut(body, prism(core_face(R_CORE + 0.12, 3.82), a1 - 1, b1 + 1)), "accent")]


@part
def pin_plate_rear(g):
    z0, z1 = g.z_rear_plate0, g.z_rear_plate1
    body = rev(journal_rear(g, g.r_flange + 0.8))
    zp, rh = (g.z_pin0 - 0.05 if g.pin_blind else z0), (g.pin_d + g.comp) / 2
    t = [cyl(rh, zp, z1 + 1, *pol(g.pin_R, a)) for a in pin_angles(g)]
    if not g.pin_blind:                                             # clear the bearing shoulder round each hole, or a paper-thin sliver is left
        t += [cut(cyl(rh + 0.9, z0 - 0.01, z0 + 0.4, *pol(g.pin_R, a)), cyl(g.r_i - 0.03, z0 - 1, z0 + 1)) for a in pin_angles(g)]
    return [(cut(body, *t), "metal_print")]


@part
def pin_plate_front(g):
    """Front pin plate and output hub in one piece, with a small bearing for the nose of the eccentric shaft."""
    z0, z1, rb = g.z_front_plate0, g.z_out, (g.fb["od"] + g.seat) / 2
    zb = g.z_nose0 + g.fb["w"]
    body = rev(hub_profile(g, [(0, z0), (0, z0 + 7.0), (2.5, z0 + 7.0), (g.r_bore, max(z0 + 8.0, z1 - 5.2)), (g.r_bore, z1 - 5.0), (g.r_bore + 0.6, z1 - 4.4), (g.r_bore + 0.6, z1 - 0.4), (g.r_bore + 1.0, z1)]))
    t = output_holes(g) + [rev([(0, z0 - 1), (rb + 1.0, z0 - 1), (rb + 1.0, g.z_nose0), (rb, g.z_nose0), (rb, zb), (rb - 0.8, zb), (rb - 0.8, zb + 0.6), (0, zb + 0.6)])]
    t += [cyl((g.pin_d + g.comp) / 2, z0 - 1, z0 + g.pin_front, *pol(g.pin_R, a)) for a in pin_angles(g)]
    return [(cut(body, *t), "metal_print")]


def roller_z(g):
    q = cyc_z(g)["d"]; w = g.rb["w"]
    return [((a + b) / 2 - w / 2, (a + b) / 2 + w / 2) for a, b in q]


@part
def rollers(g):
    return group([bearing_solid(g.rb, z0, *pol(g.pin_R, a)) for a in pin_angles(g) for z0, _ in roller_z(g)], "steel")


def spacer_z(g):
    """(z0, z1) of the short tubes (rear, front) and of the long one between the discs."""
    (a0, a1), (b0, b1) = roller_z(g)
    return [(g.z_rear_plate1, a0), (b1, g.z_front_plate0)], [(a1, b0)]


def tube(g, z0, z1, x=0.0, y=0.0):
    ri, ro = g.pin_d / 2 + 0.1, g.pin_d / 2 + 0.95
    return rev([(ri, z0 + 0.03), (ro, z0 + 0.03), (ro, z1 - 0.03), (ri, z1 - 0.03)], x, y)


@part
def roller_spacers_short(g):
    return group([tube(g, a, b, *pol(g.pin_R, w)) for w in pin_angles(g) for a, b in spacer_z(g)[0]], "accent")


@part
def roller_spacers_long(g):
    return group([tube(g, a, b, *pol(g.pin_R, w)) for w in pin_angles(g) for a, b in spacer_z(g)[1]], "accent")


@part
def spacer_short_one(g):
    """One piece, for printing."""
    a, b = spacer_z(g)[0][0]; return [(tube(g, 0, b - a), "accent")]


@part
def spacer_long_one(g):
    a, b = spacer_z(g)[1][0]; return [(tube(g, 0, b - a), "accent")]


@part
def nose_spacer(g):
    b1 = cyc_z(g)["b"][1][1]
    return [(rev([(2.1, b1 + 0.05), (2.95, b1 + 0.05), (2.95, g.z_nose0 - 0.05), (2.1, g.z_nose0 - 0.05)]), "accent")]


# ---------------------------------------------------------------- motor
@part
def motor_stator(g):
    s, m = g.shape, g.mech; z0 = g.z_mount1; zb = g.z_bell - s["bell_len"]
    base = cyl(s["base_r"], z0, z0 + s["base_t"])
    hs = [h for h in m["stator_holes"]]
    if s["lug_r"] > s["base_r"] + 0.5:
        lug = max(hs, key=lambda h: h["bcd_mm"])
        base = fuse(base, *[spin(prism(rrect(8.0, 7.6, 1.2, s["lug_r"] - 4.0, 0), z0, z0 + s["base_t"]), lug["angle0_deg"] + 360 / lug["n"] * k) for k in range(lug["n"])])
    base = fuse(base, cyl(13.0, z0 + s["base_t"] - 0.5, zb + 1))
    t = []
    for h in hs:
        t += [cyl(1.5, z0 - 1, z0 + s["base_t"] + 2.0, *pol(h["bcd_mm"] / 2, h["angle0_deg"] + 360 / h["n"] * k)) for k in range(h["n"])]
    t += [prism(arc_slot(9.4, 4.4, 90 * k - 26, 90 * k + 26), z0 - 1, z0 + s["base_t"] + 0.5) for k in range(4)]
    base = cut(base, *t, cyl(6.6, z0 - 1, z0 + 1.2))
    shaft = rev([(0, z0 - m["rear_shaft_mm"]), (g.rear_shaft / 2 - 0.3, z0 - m["rear_shaft_mm"]), (g.rear_shaft / 2, z0 - m["rear_shaft_mm"] + 0.3), (g.rear_shaft / 2, z0 + 1.3), (0, z0 + 1.3)])
    # windings: 24 copper bobbins, seen through the housing slots
    zc = zb + 0.9; r1 = m["od_mm"] / 2 - 3.6; hc = min(11.0, s["bell_len"] - s["bell"][-1][1] - 3.2)
    core = rev([(12.9, zc), (17.0, zc), (17.0, zc + hc), (12.9, zc + hc)])
    bob = box(16.8, r1 - 1.0, -1.55, 1.55, zc + 0.8, zc + hc - 0.8)
    coils = one(core.fuse(*[spin(bob, 15 * k) for k in range(24)]))
    tips = rev([(r1 - 1.0, zc), (r1, zc), (r1, zc + hc), (r1 - 1.0, zc + hc)])
    return [(base, "motor_dark"), (coils, "copper"), (tips, "steel"), (shaft, "steel_rot")]


@part
def motor_bell(g):
    s, m = g.shape, g.mech; z1 = g.z_bell; zb = z1 - s["bell_len"]; R = m["od_mm"] / 2
    p = s["bell"]
    hub = min(12.0, p[0][0])
    outer = [(r, z1 - d) for r, d in p]
    inner = [(R - 1.3, zb), (R - 1.3, z1 - p[-1][1] - 2.8)] + ([(r - 0.2, z1 - d - 3.0) for r, d in p[::-1][1:]] if len(p) > 1 else []) + [(0, z1 - 3.0)]
    body = rev([(0, z1)] + outer + [(R, zb)] + inner)
    body = fuse(body, rev([(0, z1 - 7.3), (hub - 3.4, z1 - 7.3), (hub - 3.4, z1 - 2.5), (0, z1 - 2.5)]))
    t = []
    for h in m["rotor_holes"]:
        depth = 7.0 if h["bcd_mm"] / 2 < hub - 4 else 4.0
        t += [cyl(1.5, z1 - depth, z1 + 1, *pol(h["bcd_mm"] / 2, h["angle0_deg"] + 360 / h["n"] * k)) for k in range(h["n"])]
    if len(p) > 1:
        win = Face(Wire.make_polygon([Vector(x, y, 0) for x, y in ((13.4, -2.0), (21.5, -5.6), (24.8, -5.6), (24.8, 5.6), (21.5, 5.6), (13.4, 2.0))], close=True))
        win = win.fillet_2d(1.6, win.vertices())
        t += [spin(prism(win, z1 - 12, z1 + 1), 22.5 + 45 * k) for k in range(8)]
    body = cut(body, *t)
    stub = rev([(0, z1 - 0.2), (m["front_stub_d_mm"] / 2, z1 - 0.2), (m["front_stub_d_mm"] / 2, z1 + m["front_stub_mm"] - 0.4), (m["front_stub_d_mm"] / 2 - 0.4, z1 + m["front_stub_mm"]), (0, z1 + m["front_stub_mm"])])
    mag = rev([(R - 3.0, zb + 0.6), (R - 1.32, zb + 0.6), (R - 1.32, zb + 12.6), (R - 3.0, zb + 12.6)])
    return [(body, "motor_dark"), (stub, "steel"), (mag, "steel_rot")]


@part
def motor_leads(g):
    """Three phase leads: out of the stator base at 45 degrees, through the mount, to the pads on the circuit carrier."""
    ex, ey = g.wire_exit; a = math.degrees(math.atan2(ey, ex)); R = math.hypot(ex, ey); r = 1.05
    z0 = g.z_mount1 + 2.4; out = []
    for s in (-1, 0, 1):
        y = 3.5 * s
        run = [Solid.make_cylinder(r, R - g.shape["base_r"] - 0.4, Plane((g.shape["base_r"] + 0.4, y, z0), x_dir=(0, 1, 0), z_dir=(1, 0, 0))), Solid.make_sphere(r, angle1=-90, angle2=90).moved(Location((R, y, z0))),
               cyl(r, g.z_board1 + 0.1, z0, R, y)]
        out.append(spin(fuse(*run), a))
    return group(out, "wire")


@part
def magnet_cup(g):
    """Centres the 6 mm magnet on the motor's rear shaft and sets the sensor gap."""
    z_end = g.z_mount1 - g.mech["rear_shaft_mm"]; z0 = g.z_mag0
    ro = max(g.mag["d"] / 2 + 1.25, g.rear_shaft / 2 + 1.4); rm = (g.mag["d"] + 0.1) / 2; rs = (g.rear_shaft + g.comp / 2) / 2
    top = g.z_mount1 - 0.25; zm = z0 + g.mag["h"]
    inner = [(rs, z_end), (0, z_end), (0, zm), (rm, zm)] if g.cup_web > 0 else [(rs, z_end), (rm, z_end)]      # no floor when the magnet sits on the shaft
    return [(rev([(rm, z0), (ro - 0.4, z0), (ro, z0 + 0.4), (ro, top - 0.3), (ro - 0.3, top), (rs, top)] + inner), "accent")]


@part
def magnet_motor(g):
    return [(cyl(g.mag["d"] / 2, g.z_mag0, g.z_mag0 + g.mag["h"]), "magnet")]


@part
def magnet_output(g):
    return [(cyl(g.mag["d"] / 2, g.z_shaft1 - g.mag["h"], g.z_shaft1), "magnet")]


# ---------------------------------------------------------------- bearings, pins, screws, inserts
@part
def bearing_rear(g):
    return [(bearing_solid(g.ob, g.z_bearing_rear0), "steel")]


@part
def bearing_front(g):
    return [(bearing_solid(g.ob, g.z_bearing_front0), "steel")]


@part
def bearing_pinion(g):
    return [(bearing_solid(g.p6, g.z_pk, g.ax), "steel")]


@part
def planet_bearings(g):
    return group([bearing_solid(g.pb, g.z_gears0 - g.gap), bearing_solid(g.pb, g.z_gears1 + g.gap - g.pb["w"])], "steel")


@part
def disc_bearing(g):
    """Local frame of the disc."""
    return [(bearing_solid(g.eb, 1.0), "steel")]


@part
def bearing_nose(g):
    return [(bearing_solid(g.fb, g.z_nose0), "steel")]


@part
def output_pins(g):
    L = int(g.pin_name.split("x")[1])
    R = g.C if g.kind == "planetary" else g.pin_R
    return group([dowel(g.pin_d, L, *pol(R, a), g.z_pin0) for a in pin_angles(g)], "steel")


@part
def shaft_spine(g):
    return [(dowel(4.0, 20, 0, 0, g.z_spine), "steel")]


@part
def ring_dowels(g):
    return group([dowel(3.0, 20, *pol(g.r_bolt, a), g.z_dowel) for a in g.a_dowel], "steel")


@part
def screws_motor(g):
    hs = g.stator_h
    return group([cap_screw("M3", g.L_motor, *pol(hs["bcd_mm"] / 2, hs["angle0_deg"] + 360 / hs["n"] * k), g.z_mseat, -1) for k in range(hs["n"])], "screw")


@part
def screws_rotor(g):
    return group([csk_screw(6, x, y, g.z_bell + g.fl) for x, y in flange_screw_xy(g)], "screw")


@part
def screws_carrier(g):
    return group([csk_screw(10, *pol(g.r_web, a), g.z_rear_plate0 + 0.4, -1) for a in web_angles(g)], "screw")


@part
def screws_mount(g):
    return group([cap_screw("M3", 8, *pol(g.r_bolt, a), g.z_rim + 3.2, -1) for a in g.a_mount], "screw")


@part
def screws_main(g):
    L, zh = main_screw(g)
    return group([cap_screw("M3", L, *pol(g.r_bolt, a), zh) for a in g.a_main], "screw")


@part
def screws_face(g):
    return group([cap_screw("M3", 8, *pol(g.r_face, a), g.z_face_plate1 - 3.2) for a in g.a_face], "screw")


@part
def screws_sensor(g):
    return group([cap_screw("M2", 5, g.ax + hy, hx, g.z_pcb + 1.6) for hx, hy in g.as_holes], "screw")


@part
def screws_cap(g):
    return group([cap_screw("M3", 8, *pol(g.r_post, a), 3.4, -1) for a in g.a_post], "screw")


@part
def standoffs(g):
    z1 = g.z_board0; out = []
    for a in g.a_post:
        x, y = pol(g.r_post, a)
        s = prism(hexagon(5.5), z1 - 10, z1)
        s = one(s.intersect(rev([(0, z1 - 10), (2.75, z1 - 10), (3.3, z1 - 9.6), (3.3, z1 - 0.4), (2.75, z1), (0, z1)])))
        s = fuse(cut(s, cyl(1.5, z1 - 11, z1 - 3.0)), cyl(1.45, z1 - 0.1, z1 + 6))
        out.append(s.moved(Location((x, y, 0))))
    return group(out, "brass")


@part
def inserts_mount(g):
    return group([insert("M3", *pol(g.r_post, a), g.z_board1, -1) for a in g.a_post], "brass")


@part
def inserts_housing(g):
    s = [insert("M3", *pol(g.r_bolt, a), g.z_bearing_rear1) for a in g.a_main] + [insert("M3", *pol(g.r_bolt, a), g.z_mount1, -1) for a in g.a_mount]
    s += [yinsert(k * g.foot_dx, g.z_foot[0], y_on_circle(g.Ro, g.foot_dx) + 0.6) for k in (-1, 1)]
    return group(s, "brass")


@part
def inserts_front(g):
    s = [insert("M3", *pol(g.r_face, a), g.z_front_housing1) for a in g.a_face]
    s += [yinsert(k * g.foot_dx, g.z_foot[1], y_on_circle(g.Ro, g.foot_dx) + 0.6) for k in (-1, 1)]
    return group(s, "brass")


@part
def inserts_sensor(g):
    return group([insert("M2", g.ax + hy, hx, g.z_front_housing1) for hx, hy in g.as_holes], "brass")


@part
def inserts_output(g):
    return group([insert("M3", *pol(g.r_obc, 360 / g.n_obc * k), g.z_out) for k in range(g.n_obc)], "brass")


@part
def inserts_carrier(g):
    return group([insert("M3", *pol(g.r_web, a), g.z_rear_plate1, -1) for a in web_angles(g)], "brass")


# ---------------------------------------------------------------- electronics as simple bodies (module frame: component side +z, origin on the board's underside)
@part
def sensor_board(g):
    """Adafruit AS5600 board in place: chip towards the magnet (-z), solder points on the outside."""
    ax, z0 = g.ax, g.z_pcb
    pcb = prism(rrect(g.as_h, g.as_w, 1.5, ax, 0), z0, z0 + 1.6)
    pcb = cut(pcb, *[cyl(1.25, z0 - 1, z0 + 3, ax + hy, hx) for hx, hy in g.as_holes], *[cyl(0.5, z0 - 1, z0 + 3, ax + 6.35, -6.35 + 2.54 * k) for k in range(6)])
    chip = box(ax - 1.95, ax + 1.95, -2.45, 2.45, g.z_shaft1 + g.air, z0)
    con = [box(ax - 3.0, ax + 3.0, s * 10.7 - 2.0, s * 10.7 + 2.0, z0 - 2.9, z0) for s in (-1, 1)]
    return [(pcb, "pcb_blue"), (chip, "chip"), (one(con[0].fuse(con[1])), "connector")]


@part
def sensor_cable(g):
    """Four thin leads from the output sensor, down the duct, into the electronics bay."""
    dx, dy = g.duct; z1 = g.z_pcb + 2.05; r = min(1.3, g.r_duct - 0.3)
    k = 34.5 / math.hypot(dx, dy); z0 = g.z_rim + 1.2
    ball = lambda x, y, z, q=r: Solid.make_sphere(q, angle1=-90, angle2=90).moved(Location((x, y, z)))

    def rod(p, q, rr):
        d = Vector(*q) - Vector(*p); u = d.normalized()
        return Solid.make_cylinder(rr, d.length, Plane(p, x_dir=(0, 0, 1) if abs(u.Z) < 0.9 else (1, 0, 0), z_dir=(u.X, u.Y, u.Z)))
    ex, ey = dx * k, dy * k
    out = [cyl(r, z0, z1 - 0.4, dx, dy), ball(dx, dy, z0), rod((dx, dy, z0), (ex, ey, z0), r), ball(ex, ey, z0)]
    if g.harness_xy:                                                # on to the four pads on the circuit carrier
        hx, hy = g.harness_xy; out += [rod((ex, ey, z0), (hx, hy, z0), r), ball(hx, hy, z0)]; ex, ey = hx, hy
    out.append(cyl(r, g.z_board1 + 0.1, z0, ex, ey))
    thin = 0.42
    for i, y in enumerate((-3.81, -1.27, 1.27, 6.35)):              # SDA, SCL, GND, VIN of the Adafruit board
        a = (dx - 1.35 + 0.9 * i, dy - 0.4, z1); b = (g.ax - 2.6 + 0.95 * i, 6.35, z1); c = (g.ax + 6.35, y, z1)
        e = (b[0], y, z1); out += [rod(a, b, thin), ball(*b, thin)] + ([rod(b, e, thin), ball(*e, thin)] if y < 6 else []) + [rod(e, c, thin), ball(*c, thin), rod(c, (c[0], c[1], g.z_pcb + 1.62), thin)]
    return group(out, "wire")


# ---------------------------------------------------------------- test rig
@part
def test_arm(g):
    """Bolts to the output, hangs towards -y at zero. Printed flat."""
    z0, t, L = g.z_out, g.arm_t, g.arm_L
    r0, r1 = g.r_i, 15.0
    zr = z0 + 1.0                                                   # 1 mm hub step keeps the arm off the face plate
    w0, w1 = 13.0, 9.5
    al = math.asin((w0 - w1) / L); ca, sa = math.cos(al), math.sin(al)
    V = lambda x, y: Vector(x, y, 0)
    beam = Face(Wire([Edge.make_three_point_arc(V(w0 * ca, -w0 * sa), V(0, w0), V(-w0 * ca, -w0 * sa)), Edge.make_line(V(-w0 * ca, -w0 * sa), V(-w1 * ca, -L - w1 * sa)),
                      Edge.make_three_point_arc(V(-w1 * ca, -L - w1 * sa), V(0, -L - w1), V(w1 * ca, -L - w1 * sa)), Edge.make_line(V(w1 * ca, -L - w1 * sa), V(w0 * ca, -w0 * sa))]))
    body = fuse(prism(beam, zr, zr + t), cyl(r0, zr, zr + t), cyl(r1, zr, zr + t, 0, -L))
    body = one(body.fillet(9.0, [e for e in body.edges() if e.geom_type == GeomType.LINE and abs(e.tangent_at(0.5).Z) > 0.99]))
    for zc in (zr, zr + t):
        body = one(body.chamfer(0.8, None, [e for e in body.edges() if abs(e.bounding_box().min.Z - zc) < 1e-4 and abs(e.bounding_box().max.Z - zc) < 1e-4]))
    body = fuse(body, rev([(0, z0), (g.r_i - 0.8, z0), (g.r_i - 0.8, zr + 0.5), (0, zr + 0.5)]))
    t_ = [cyl(g.r_bore + 0.6, z0 - 1, zr + t + 1)]
    for k in range(g.n_obc):
        x, y = pol(g.r_obc, 360 / g.n_obc * k); t_ += [cyl(g.r_m3, z0 - 1, zr + t + 1, x, y), cyl(g.r_cb, zr + t - 3.4, zr + t + 1, x, y)]
    # lightening windows: triangles would need more ribs, long rounded slots print cleaner
    n = max(1, int((L - 60) // 42)); y0, y1 = -(r0 + 7), -(L - r1 - 7); s = (y1 - y0) / n
    for k in range(n):
        a, b = y0 + s * k - 2.5, y0 + s * (k + 1) + 2.5
        w = 2 * (w0 + (w1 - w0) * abs(b) / L) - 7.0
        t_.append(prism(rrect(w, abs(b - a) - 1.0, w / 2 - 0.6, 0, (a + b) / 2), z0 - 1, zr + t + 1))
    for k in range(3):
        x, y = pol(9.0, 90 + 120 * k); t_.append(cyl(g.r_m3, z0 - 1, zr + t + 1, x, y - L)); t_.append(cyl(g.r_cb, zr - 1, zr + 3.4, x, y - L))
    return [(cut(body, *t_), "patty")]


@part
def payload_cup(g):
    z0 = g.z_out + 1.0 + g.arm_t; L, r, h = g.arm_L, g.r_cup, g.h_cup
    w = 2.0
    body = rev([(0, z0), (r + w - 1.2, z0), (r + w, z0 + 1.2), (r + w, z0 + h + 2.4), (r, z0 + h + 2.4), (r, z0 + 3.4), (r - 1, z0 + 2.4), (0, z0 + 2.4)])
    bos = [cyl(4.0, z0 + 1, z0 + 8.6, *pol(9.0, 90 + 120 * k)) for k in range(3)] + [cyl(4.0, z0 + 1, z0 + h + 1.2, *pol(r - 3.0, 30 + 120 * k)) for k in range(3)]
    env = cyl(r + 0.5, z0, z0 + 60)
    body = fuse(body, *[one(b.intersect(env)) for b in bos])
    t = [cyl(g.r_ins3, z0 - 1, z0 + g.d_ins3, *pol(9.0, 90 + 120 * k)) for k in range(3)] + [cyl(g.r_ins3, z0 + h + 1.2 - g.d_ins3 - 1, z0 + h + 9, *pol(r - 3.0, 30 + 120 * k)) for k in range(3)]
    return [(cut(body, *t).moved(Location((0, -L, 0))), "accent")]


@part
def payload_lid(g):
    z0 = g.z_out + 1.0 + g.arm_t + g.h_cup + 1.25; r = g.r_cup - 0.2
    body = rev([(0, z0), (r, z0), (r, z0 + 1.6), (r - 0.8, z0 + 2.4), (0, z0 + 2.4)])
    t = [cyl(g.r_m3, z0 - 1, z0 + 4, *pol(g.r_cup - 3.0, 30 + 120 * k)) for k in range(3)]
    return [(cut(body, *t).moved(Location((0, -g.arm_L, 0))), "patty")]


@part
def screws_arm(g):
    zh = g.z_out + 1.0 + g.arm_t - 3.4
    L = H.pick_length("M3", zh - g.z_out + 4.5, zh - g.z_out + g.d_ins3 + 2.6)
    return group([cap_screw("M3", L, *pol(g.r_obc, 360 / g.n_obc * k), zh) for k in range(g.n_obc)], "screw")


@part
def screws_payload(g):
    zr = g.z_out + 1.0
    a = [cap_screw("M3", H.pick_length("M3", g.arm_t - 3.4 + 4, g.arm_t - 3.4 + 6.4), *pol(9.0, 90 + 120 * k), zr + 3.4, -1) for k in range(3)]
    zl = zr + g.arm_t + g.h_cup + 1.25 + 2.4
    a += [cap_screw("M3", 8, *pol(g.r_cup - 3.0, 30 + 120 * k), zl) for k in range(3)]
    return [(Compound(children=a).moved(Location((0, -g.arm_L, 0))), "screw")]


@part
def inserts_payload(g):
    z0 = g.z_out + 1.0 + g.arm_t
    s = [insert("M3", *pol(9.0, 90 + 120 * k), z0, -1) for k in range(3)] + [insert("M3", *pol(g.r_cup - 3.0, 30 + 120 * k), z0 + g.h_cup + 1.2) for k in range(3)]
    return [(Compound(children=s).moved(Location((0, -g.arm_L, 0))), "brass")]


@part
def bench_stand(g):
    """Cradle for the table edge: the joint overhangs, so the arm can swing full circles. Four screws from below, ears for clamps."""
    R = g.Ro; H0 = g.stand_h; yb = -(R + H0); tb = 6.0
    zf = [g.z_foot[0], g.z_foot[1]]; hw = [4.6, 4.6]
    z0, z1 = zf[0] - 5.0, g.z_front_housing1 - 1.0
    W = 32.0
    base = box(-66, 66, yb, yb + tb, z0, z1)
    base = one(base.fillet(9.0, [e for e in base.edges() if abs(e.tangent_at(0.5).Y) > 0.99]))
    blk = [box(-W, W, yb + tb - 1, yb + tb + 24, z - h, z + h) for z, h in zip(zf, hw)]
    rib = [box(s * 26 - 2.5, s * 26 + 2.5, yb + tb - 1, yb + tb + 8, zf[0], zf[1]) for s in (-1, 1)]
    body = fuse(base, *blk, *rib)
    t = [cyl(R + 0.25, z0 - 60, z1 + 60)]
    for z in zf:
        for s in (-1, 1):
            x = s * g.foot_dx; t += [ycyl(g.r_m3, x, z, yb - 1, yb + 30), ycyl(3.2, x, z, yb - 1, yb + 4.0)]
    for s in (-1, 1):                                              # slots for wood screws or clamp pads
        for z in (z0 + 12, z1 - 12):
            t.append(Solid.extrude(stadium((s * 51, -4), (s * 51, 4), 5.2), Vector(0, 0, 30)).moved(Location(Plane((0, yb - 5, z), x_dir=(1, 0, 0), z_dir=(0, 1, 0)))))
    mid = (zf[0] + zf[1]) / 2
    win = Solid.extrude(rrect(38, zf[1] - zf[0] - 26, 6), Vector(0, 0, 30)).moved(Location(Plane((0, yb - 5, mid), x_dir=(1, 0, 0), z_dir=(0, 1, 0))))
    return [(cut(body, *t, win), "patty")]


@part
def screws_stand(g):
    yb = -(g.Ro + g.stand_h) + 4.0; y1 = y_on_circle(g.Ro, g.foot_dx) + 0.6
    L = H.pick_length("M3", y1 - yb + 4.0, y1 - yb + g.d_ins3 + 0.6)
    s = cap_screw("M3", L, 0, 0, 0)
    out = []
    for z in g.z_foot:
        for k in (-1, 1):
            out.append(s.moved(Location(Plane((k * g.foot_dx, yb, z), x_dir=(1, 0, 0), z_dir=(0, -1, 0)))))
    return group(out, "screw")


# ---------------------------------------------------------------- plug-in modules on the circuit carrier
def module_solids(m, h_off):
    """A module as board + chips, in the module frame (component side +z, underside of its board at z = h_off)."""
    w, l, h = m["size_mm"]; role = m["role"]
    if role == "bulk_cap":
        c = Solid.make_cylinder(w / 2, h, Plane((0, 0.5, w / 2 + h_off), x_dir=(1, 0, 0), z_dir=(0, 1, 0)))
        return [(c, "capacitor")]
    if role in ("schottky", "tvs"):
        c = Solid.make_cylinder(l / 2, w, Plane((-w / 2, 0, l / 2 + h_off), x_dir=(0, 1, 0), z_dir=(1, 0, 0)))
        px = abs(m["pins"]["K"][0]); r = max(0.3, (m.get("hole_d_mm", 0.9) - 0.2) / 2); za = l / 2 + h_off      # leads: out of the body, one round bend, straight down into their holes
        rb = max(r + 0.1, min(px - w / 2, za - 0.5, 2.5))
        lead = Solid.make_cylinder(r, 2 * (px - rb), Plane((rb - px, 0, za), x_dir=(0, 1, 0), z_dir=(1, 0, 0)))
        ring_ = Face(Wire.make_circle(r))
        bend = [Solid.revolve(ring_.moved(Location((s * px, 0, za - rb))), -90 * s, Axis((s * (px - rb), 0, za - rb), (0, 1, 0))) for s in (-1, 1)]
        lead = fuse(lead, *bend, *[cyl(r, 0.02, za - rb, s * px, 0) for s in (-1, 1)])
        return [(c, "chip"), (cut(lead, c), "steel")]
    if role == "power_in":
        z1 = h_off + h
        b = prism(rrect(w, l, 1.6), h_off, z1)
        b = cut(b, prism(rrect(w - 1.8, l - 1.8, 1.0), z1 - 9, z1 + 1))
        pins = [cyl(1.0, z1 - 9.1, z1 - 1.0, x, 0) for x in (-2.5, 2.5)]
        return [(b, "xt30"), (one(pins[0].fuse(pins[1])), "brass")]
    if role == "can_out":
        z1 = h_off + h; b = box(-w / 2, w / 2, -l / 2, l / 2, h_off, z1)
        return [(cut(b, *[cyl(1.3, z1 - 2, z1 + 1, x, 0) for x in (-1.27, 1.27)]), "terminal")]
    t = 1.2 if role == "mcu" else 1.6
    pcb = prism(rrect(w, l, 1.0), h_off, h_off + t)
    holes = [cyl(0.5, h_off - 1, h_off + 3, *q) for k, q in m["pins"].items() if k not in m.get("smd_back_pads", [])]
    holes += [cyl(m.get("mount_hole_d_mm", 2) / 2, h_off - 1, h_off + 3, *q) for q in m.get("mount_holes", [])]
    pcb = cut(pcb, *holes)
    top = h_off + h
    zc = h_off + t
    if role == "mcu":
        can = prism(rrect(12.0, 10.5, 0.6, 0, -2.5), zc, zc + 2.2)
        ov = m["usb"]["overhang_mm"]
        usb = Solid.extrude(rrect(8.94, 3.2, 1.5), Vector(0, 0, 7.35)).moved(Location(Plane((0, l / 2 + ov, zc + 1.62), x_dir=(1, 0, 0), z_dir=(0, -1, 0))))
        return [(pcb, "pcb_black"), (can, "steel"), (usb, "steel")]
    if role == "driver":
        chip = [box(-3.5, 3.5, -4.0, 3.0, zc, zc + 1.0), box(-10, -6.6, -2.0, 1.4, zc, min(top, zc + 3.0)), box(6.5, 9.7, 0.0, 3.2, zc, min(top, zc + 2.0))]
        return [(pcb, "pcb_red"), (Compound(children=chip), "chip")]
    if role in ("motor_encoder", "output_encoder"):
        return [(pcb, "pcb_yellow"), (box(-1.95, 1.95, -2.45, 2.45, zc, top), "chip")]
    if role == "buck":
        return [(pcb, "pcb_green"), (box(-2.6, 2.6, -1.0, 4.4, zc, top), "chip")]
    chip = [box(-2.5, 2.5, -2.0, 2.0, zc, zc + 1.6), box(-6, -2.9, 5, 8.5, zc, min(top, zc + 3.2))]
    return [(pcb, "pcb_blue"), (Compound(children=chip), "chip")]
