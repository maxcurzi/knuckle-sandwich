"""Map of the lawn: outline, places to stay out of, and routes between two points.

Everything is judged by the corkscrew axis. "Room" is how far that axis may still move before it reaches the
nearest limit; each limit is an edge plus its safety margin. Negative room means too close.
"""
import heapq
import math
from dataclasses import dataclass
from functools import lru_cache


@lru_cache
def _edges(pts):
    out = []
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        dx, dy = x2 - x1, y2 - y1
        out.append((x1, y1, y2, dx, dy, 1 / (dx * dx + dy * dy)))
    return out


def polygon_distance(pts, x, y):
    """Distance to the edge of a polygon (a tuple of points), positive inside. Not a number for a place that is none:
    no comparison with it would be true, and "far outside" would look like a place that cannot get worse."""
    if not math.isfinite(x + y):
        return math.nan
    best, inside = 1e18, False
    for x1, y1, y2, dx, dy, k in _edges(pts):
        px, py = x - x1, y - y1
        u = (px * dx + py * dy) * k
        if u > 1:
            px, py = px - dx, py - dy
        elif u > 0:
            px, py = px - u * dx, py - u * dy
        d = px * px + py * py
        if d < best:
            best = d
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * dx / dy:
            inside = not inside
    return math.sqrt(best) if inside else -math.sqrt(best)


@dataclass(frozen=True)
class Zone:
    """A place to stay out of: a polygon, or a circle given by centre and radius."""
    kind: str                           # "bed", "trunk", "drop", "dock", "mat", "heap", "object" or "no fix"
    margin: float
    points: tuple = ()
    centre: tuple = ()
    radius: float = 0.0

    def distance(self, x, y):
        if self.points:
            return -polygon_distance(self.points, x, y)
        return math.hypot(x - self.centre[0], y - self.centre[1]) - self.radius


class LawnMap:
    CELL = 0.25                         # m, routing grid

    def __init__(self, outline, zones=(), margin=0.25):
        self.outline, self.zones, self.margin = tuple(tuple(p) for p in outline), list(zones), margin
        xs, ys = zip(*self.outline)
        self.x0, self.y0 = min(xs), min(ys)
        self.nx, self.ny = (int((max(v) - min(v)) / self.CELL) + 1 for v in (xs, ys))
        self._cells = {}

    def add(self, zone):
        self.zones.append(zone)
        self._cells = {}

    def forget(self, kind):
        """Drop all zones of one kind."""
        self.zones = [z for z in self.zones if z.kind != kind]
        self._cells = {}

    def room(self, x, y, soft=True, on=()):
        """soft=False leaves out the areas that are only avoided for their poor position fix. on: kinds of zones that the robot has
        business on just now, so that they are no obstacle."""
        r = polygon_distance(self.outline, x, y) - self.margin
        for z in self.zones:
            if (soft or z.kind != "no fix") and z.kind not in on:
                q = z.distance(x, y) - z.margin
                if q < r:
                    r = q
        return r

    def on(self, kind, x, y):
        """Is this place inside a zone of this kind?"""
        return any(z.kind == kind and z.distance(x, y) < 0 for z in self.zones)

    def clear(self, a, b, soft=True):
        """True when the straight line from a to b keeps its room. Steps are as long as the room allows."""
        d, s = math.dist(a, b), 0.0
        while s < d:
            r = self.room(a[0] + (b[0] - a[0]) * s / d, a[1] + (b[1] - a[1]) * s / d, soft)
            if r < 0:
                return False
            s += max(r, 0.03)
        return self.room(*b, soft) >= 0

    def _xy(self, c):
        return self.x0 + (c[0] + 0.5) * self.CELL, self.y0 + (c[1] + 0.5) * self.CELL

    def _free(self, c, soft):
        k = c, soft
        if k not in self._cells:
            self._cells[k] = 0 <= c[0] < self.nx and 0 <= c[1] < self.ny and self.room(*self._xy(c), soft) >= 0
        return self._cells[k]

    def _nearest_cell(self, p, soft):
        i, j = int((p[0] - self.x0) / self.CELL), int((p[1] - self.y0) / self.CELL)
        ring = [(i + a, j + b) for a in range(-4, 5) for b in range(-4, 5) if self._free((i + a, j + b), soft)]
        floor = min(0.0, self.room(*p, soft=False)) - 0.01     # from inside a margin, only straight out of it
        for c in sorted(ring, key=lambda c: math.dist(self._xy(c), p)):
            x, y = self._xy(c)
            if all(self.room(p[0] + (x - p[0]) * k / 20, p[1] + (y - p[1]) * k / 20, soft=False) >= floor for k in range(21)):
                return c
        return None

    def route(self, a, b, soft=True):
        """Way points from a to b (b included), or None when there is no way."""
        if self.clear(a, b, soft):
            return [b]
        start, goal = self._nearest_cell(a, soft), self._nearest_cell(b, soft)
        if start is None or goal is None:
            return None
        came, cost, queue = {start: None}, {start: 0.0}, [(0.0, start)]
        while queue:
            _, c = heapq.heappop(queue)
            if c == goal:
                break
            for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                n = (c[0] + di, c[1] + dj)
                if not self._free(n, soft) or (di and dj and not (self._free((n[0], c[1]), soft) and self._free((c[0], n[1]), soft))):
                    continue
                g = cost[c] + math.hypot(di, dj)
                if g < cost.get(n, 1e18):
                    cost[n], came[n] = g, c
                    heapq.heappush(queue, (g + math.dist(n, goal), n))
        if goal not in came:
            return None
        cells = []
        c = goal
        while c is not None:
            cells.append(self._xy(c))
            c = came[c]
        points, path, i = [a, *reversed(cells), b], [], 0
        while i < len(points) - 1:      # pull the string tight
            j = len(points) - 1
            while j > i + 1 and not self.clear(points[i], points[j], soft):
                j -= 1
            path.append(points[j])
            i = j
        return path
