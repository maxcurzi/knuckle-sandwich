"""Solids for the shaker, in mm, each where it sits in the machine (z up, the table is z = 0)."""
import math

from build123d import Align, Axis, Box, Cylinder, Polygon, Pos, Rot, extrude, fillet

LOW = (Align.CENTER, Align.CENTER, Align.MIN)


def rod_z(d, h):
    return Cylinder(d / 2, h, align=LOW)


def ring(outer, inner, h):
    return rod_z(outer, h) - rod_z(inner, h)


def plate(x0, x1, y0, y1, z, t, r=8):
    b = Pos((x0 + x1) / 2, (y0 + y1) / 2, z) * Box(x1 - x0, y1 - y0, t, align=LOW)
    return fillet(b.edges().filter_by(Axis.Z), r)


def pulley(d, bore, width):
    """A toothed pulley with two rims."""
    return rod_z(d - 1, width) + ring(d + 4, d - 2, 1.2) + Pos(0, 0, width - 1.2) * ring(d + 4, d - 2, 1.2) - rod_z(bore, width)


def _hull(a, b, ra, rb, h):
    """What a belt around two wheels encloses."""
    ax, ay = a; bx, by = b
    c = math.dist(a, b)
    t = math.atan2(by - ay, bx - ax)
    g = math.acos((ra - rb) / c)
    p = [(ax + ra * math.cos(t + g), ay + ra * math.sin(t + g)), (bx + rb * math.cos(t + g), by + rb * math.sin(t + g)),
         (bx + rb * math.cos(t - g), by + rb * math.sin(t - g)), (ax + ra * math.cos(t - g), ay + ra * math.sin(t - g))]
    return extrude(Polygon(*p, align=None), h, dir=(0, 0, 1)) + Pos(ax, ay, 0) * rod_z(2 * ra, h) + Pos(bx, by, 0) * rod_z(2 * rb, h)


def belt(a, b, da, db, width, t=1.4):
    return _hull(a, b, da / 2 + t, db / 2 + t, width) - _hull(a, b, da / 2 + 0.05, db / 2 + 0.05, width)


def link(x0, x1, bore, t, eye=14, bar=8):
    """A flat rod between two pins on the x axis."""
    body = Pos((x0 + x1) / 2, 0, 0) * Box(x1 - x0, bar, t, align=LOW)
    for x in (x0, x1):
        body = body + Pos(x, 0, 0) * rod_z(eye, t)
    for x in (x0, x1):
        body = body - Pos(x, 0, 0) * rod_z(bore + 0.2, t)
    return body


def shell(x0, x1, y0, y1, z0, z1, t):
    """A box without a floor."""
    out = plate(x0, x1, y0, y1, z0, z1 - z0, 6)
    return out - plate(x0 + t, x1 - t, y0 + t, y1 - t, z0 - 1, z1 - z0 + 1 - t, 4)


__all__ = ["rod_z", "ring", "plate", "pulley", "belt", "link", "shell", "Box", "Cylinder", "Pos", "Rot", "LOW", "fillet", "Axis"]
