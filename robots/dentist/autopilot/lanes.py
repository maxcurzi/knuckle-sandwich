"""Parallel passes over the lawn, and the order in which to drive them."""
import math

SHORTEST = 0.15                         # m, shorter pieces are not worth a visit
STEP = 0.04
ACROSS = 5.0                            # a metre sideways counts as this many metres more


def best_angle(outline):
    """Lane direction that needs the fewest lanes: along the edge direction with the smallest width across."""
    def width(a):
        across = [-x * math.sin(a) + y * math.cos(a) for x, y in outline]
        return max(across) - min(across)
    return min((math.radians(d) for d in range(0, 180, 3)), key=width)


def split(lawn, a, b):
    """The parts of the line a-b where the robot may drive."""
    d = math.dist(a, b)
    n = max(1, math.ceil(d / STEP))
    pts = [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n + 1)]
    parts, run = [], []
    for p in pts + [None]:
        if p is not None and lawn.room(*p) >= 0:
            run.append(p)
        elif run:
            if math.dist(run[0], run[-1]) >= SHORTEST:
                parts.append((run[0], run[-1]))
            run = []
    return parts


def passes(a, b, p, r):
    """Does the line a-b come within r of p?"""
    dx, dy = b[0] - a[0], b[1] - a[1]
    u = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)))
    return math.hypot(a[0] + u * dx - p[0], a[1] + u * dy - p[1]) < r


def plan(lawn, spacing, angle=None):
    a = best_angle(lawn.outline) if angle is None else angle
    c, s = math.cos(a), math.sin(a)
    along = [x * c + y * s for x, y in lawn.outline]
    across = [-x * s + y * c for x, y in lawn.outline]
    lanes, v = [], min(across) + lawn.margin + 0.03
    while v < max(across) - lawn.margin:
        ends = [(u * c - v * s, u * s + v * c) for u in (min(along), max(along))]
        lanes += split(lawn, *ends)
        v += spacing
    return lanes


def take_nearest(lanes, pos):
    """Remove and return the best next lane, pointing away from pos: near, and rather on the same line than across, so
    that a lane cut in two by a small object is finished first."""
    def cost(q):
        a, b = lanes[q[0]][::-1 if q[1] else 1]
        across = abs((b[0] - a[0]) * (pos[1] - a[1]) - (b[1] - a[1]) * (pos[0] - a[0])) / math.dist(a, b)
        return math.dist(a, pos) + ACROSS * across
    i, flip = min(((i, k) for i in range(len(lanes)) for k in (0, 1)), key=cost)
    a, b = lanes.pop(i)
    return (b, a) if flip else (a, b)
