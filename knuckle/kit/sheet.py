"""Sheet parts: reads the outlines of parts/*.dxf, lays them out on stock sheets and writes one DXF per sheet. `pack` also lays out printer plates.

    items = [dict(key="side", title="Side", outline=read("parts/side.dxf"), dxf="parts/side.dxf", qty=2, thickness_mm=6, material="plywood", density=0.68)]
    doc = cut(items, folder)      # writes sheets/*.dxf and *.png, returns what cut.json holds

Outlines keep their finished size. The gap between parts has room for the kerf (the width of the cut), and the cutting program or the shop moves the beam to the outside of the line.
"""
from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import shapely
from shapely import affinity
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box
from shapely.ops import linemerge, unary_union

KERF_MM = 0.2                                         # a laser in thin sheet; a waterjet or plasma cutter needs 1 mm or more
MARGIN_MM = 8.0                                       # nothing this close to the edge of a stock sheet
STOCK_MM = ((300, 200), (300, 300), (600, 300), (600, 400), (600, 600), (1000, 500), (1200, 600), (1220, 1220), (2000, 1000), (2440, 1220))   # sizes sheet is usually sold in
CELLS = 420                                           # squares along the longer side of a sheet while looking for a place


class SheetError(ValueError):
    """An outline that cannot be cut, or a part that fits on no sheet. The message says which and why."""


# ------------------------------------------------------------------ layout
@dataclass
class Placed:
    index: int                                        # which of the shapes
    turn: float                                       # degrees about the origin of the shape, before the shift
    dx: float
    dy: float
    shape: Polygon                                    # where it lies


def _mask(p, xs, ys) -> np.ndarray:
    X, Y = np.meshgrid(xs, ys)
    return shapely.contains_xy(p, X.ravel(), Y.ravel()).reshape(X.shape)


class _Page:
    """One sheet or plate: a map of what is taken, on squares, and the exact shapes on it."""

    def __init__(self, region, cell: float, gap: float):
        self.region, self.cell, self.gap = region, cell, gap
        x0, y0, x1, y1 = region.bounds
        self.xs, self.ys = np.arange(x0 + cell / 2, x1, cell), np.arange(y0 + cell / 2, y1, cell)
        self.taken = ~_mask(region.buffer(-0.7072 * cell), self.xs, self.ys)                  # half a diagonal of a square: what the map calls free really is free
        self.size = tuple(_even(2 * n) for n in self.taken.shape)
        self.shapes: list[Polygon] = []
        self._f = None

    def find(self, stamp):
        """Lowest, then leftmost place for a stamp (see _stamp), as (x, y) of its lower left corner, or None."""
        m, ft = stamp
        h, w = m.shape
        H, W = self.taken.shape
        if h > H or w > W:
            return None
        if self._f is None:
            self._f = np.fft.rfft2(self.taken.astype(np.float32), self.size)
        hits = np.fft.irfft2(self._f * ft(self.size), self.size)[h - 1:H, w - 1:W]
        free = np.argwhere(hits < 0.5)
        if not len(free):
            return None
        r, c = free[np.lexsort((free[:, 1], free[:, 0]))[0]]
        return self.xs[c] - self.cell / 2, self.ys[r] - self.cell / 2

    def tight(self, p: Polygon) -> Polygon | None:
        """A place that fits with nothing to spare, which the squares miss: against the edges of the sheet and of the shapes already there."""
        a, b = self.region.bounds, p.bounds
        ys = sorted({a[1] - b[1], a[3] - b[3], *(q.bounds[3] + self.gap - b[1] for q in self.shapes)})
        xs = sorted({a[0] - b[0], a[2] - b[2], *(q.bounds[2] + self.gap - b[0] for q in self.shapes)})
        if len(xs) * len(ys) > 900:
            return None
        room = self.region.buffer(1e-6)
        for y in ys:
            for x in xs:
                s = affinity.translate(p, x, y)
                if room.covers(s) and all(q.distance(s) >= self.gap - 1e-9 for q in self.shapes):
                    return s
        return None

    def settle(self, p: Polygon) -> Polygon | None:
        """Push a shape down and left as far as it goes, with exact distances. None if it does not really fit where the squares said."""
        near = [q for q in self.shapes if q.distance(p) < self.gap + 15 * self.cell]                # it moves at most 10 squares each way
        room = self.region.buffer(1e-6)
        ok = lambda s: room.covers(s) and all(q.distance(s) >= self.gap - 1e-9 for q in near)
        if not ok(p):
            return None
        for _ in range(2):
            for ux, uy in ((0, -1), (-1, 0)):
                far = 2.5 * self.cell
                while far > 0.01:
                    s = affinity.translate(p, ux * far, uy * far)
                    if ok(s):
                        p = s
                    far /= 2
        b = p.bounds
        s = affinity.translate(p, math.floor(b[0] * 20 + 0.5) / 20 - b[0], math.floor(b[1] * 20 + 0.5) / 20 - b[1])         # round numbers, where they fit
        return s if ok(s) else p

    def put(self, p: Polygon) -> None:
        self.shapes.append(p)
        x0, y0, x1, y1 = p.bounds
        g = self.gap + self.cell
        i, j = np.flatnonzero((self.xs > x0 - g) & (self.xs < x1 + g)), np.flatnonzero((self.ys > y0 - g) & (self.ys < y1 + g))
        if len(i) and len(j):
            self.taken[j[0]:j[-1] + 1, i[0]:i[-1] + 1] |= _mask(p.buffer(self.gap + 0.7072 * self.cell), self.xs[i], self.ys[j])
        self._f = None


def _even(n: int) -> int:
    """The next size an FFT likes."""
    while True:
        m = n
        for f in (2, 3, 5):
            while m % f == 0:
                m //= f
        if m == 1:
            return n
        n += 1


def _stamp(p: Polygon, cell: float):
    """Squares a shape touches when its lower left corner sits on a corner of the grid, and its transform for finding places."""
    x0, y0, x1, y1 = p.bounds
    xs, ys = np.arange(x0 + cell / 2, x1 + cell, cell), np.arange(y0 + cell / 2, y1 + cell, cell)
    m = _mask(p.buffer(cell * 0.7072), xs, ys)
    m = m[:max(int(np.flatnonzero(m.any(1))[-1]) + 1, 1), :max(int(np.flatnonzero(m.any(0))[-1]) + 1, 1)]
    memo = {}

    def ft(size):
        if size not in memo:
            memo[size] = np.fft.rfft2(m[::-1, ::-1].astype(np.float32), size)
        return memo[size]
    return m, ft


def pack(shapes: list[Polygon], region, gap: float, turns=(0, 90, 180, 270), pages: int = 60, seconds: float = 40) -> list[list[Placed]]:
    """Lay shapes out on as few copies of `region` as it finds, at least `gap` mm apart. Small ones may land inside the holes of big ones.

    Bottom left first on a grid of squares, tried in several orders, then pushed together with exact distances. Every result is measured again before it is returned.
    Not the best layout there is: a commercial nesting program saves another 5 to 15 % of sheet."""
    if not shapes:
        return []
    x0, y0, x1, y1 = region.bounds
    small = min(min(p.bounds[2] - p.bounds[0], p.bounds[3] - p.bounds[1]) for p in shapes)
    cell = max((x1 - x0) / CELLS, (y1 - y0) / CELLS, min(small / 8, (x1 - x0) / 100))
    alike: dict[bytes, int] = {}
    kind = [alike.setdefault(shapely.normalize(p).wkb, i) for i, p in enumerate(shapes)]
    turned = {}
    for k in set(kind):
        seen, opts = set(), []
        for t in turns:
            q = affinity.rotate(shapes[k], t, origin=(0, 0))
            sig = shapely.normalize(shapely.set_precision(affinity.translate(q, -q.bounds[0], -q.bounds[1]), 0.01)).wkb
            if sig not in seen:                                                               # a disc looks the same whichever way it is turned
                seen.add(sig)
                opts.append((t, q, _stamp(q, cell)))
        turned[k] = opts
    area = lambda i: -shapes[i].area
    side = lambda i: -max(shapes[i].bounds[2] - shapes[i].bounds[0], shapes[i].bounds[3] - shapes[i].bounds[1])
    hull = lambda i: -shapes[i].convex_hull.area
    best, t0 = None, time.time()
    for order in (hull, side, area):
        if best and time.time() - t0 > seconds / 3:
            break
        out: list[tuple[_Page, list[Placed]]] = []
        full: dict[int, int] = {}                                                             # from which page on it is worth trying, per kind of shape
        for i in sorted(range(len(shapes)), key=order):
            k = kind[i]
            for n in range(full.get(k, 0), pages + 1):
                if n == pages:
                    raise SheetError(f"more than {pages} sheets are needed")
                if n == len(out):
                    out.append((_Page(region, cell, gap), []))
                page, placed = out[n]
                tries = []
                for t, q, st in turned[k]:
                    at = page.find(st)
                    found = [page.settle(affinity.translate(q, at[0] - q.bounds[0], at[1] - q.bounds[1]))] if at else []
                    if not found or len(page.shapes) < 16:
                        found.append(page.tight(q))
                    for s in filter(None, found):
                        top = max([s.bounds[3]] + [o.bounds[3] for o in page.shapes])
                        tries.append(((round(top, 1), round(s.bounds[3], 1), round(s.bounds[2], 1)), t, q, s))
                if tries:
                    _, t, q, s = min(tries, key=lambda x: x[0])
                    page.put(s)
                    placed.append(Placed(i, t, s.bounds[0] - q.bounds[0], s.bounds[1] - q.bounds[1], s))
                    break
                if not page.shapes:
                    w, h = (shapes[i].bounds[2] - shapes[i].bounds[0], shapes[i].bounds[3] - shapes[i].bounds[1])
                    raise SheetError(f"shape {i + 1}, {w:.0f} x {h:.0f} mm, does not fit in {x1 - x0:.0f} x {y1 - y0:.0f} mm")
                full[k] = n + 1
        score = (len(out), sum(max(p.shape.bounds[3] for p in pl) - y0 for _, pl in out[-1:]))
        if best is None or score < best[0]:
            best = (score, [pl for _, pl in out])
    for pl in best[1]:                                                                        # measure what came out
        for a in range(len(pl)):
            if not region.buffer(1e-5).covers(pl[a].shape):
                raise SheetError("the layout left the sheet, which must not happen")
            for b in range(a):
                if pl[a].shape.distance(pl[b].shape) < gap - 1e-6:
                    raise SheetError("two parts came too close in the layout, which must not happen")
    return best[1]


# ------------------------------------------------------------------ outlines
def read(path, flat_mm: float = 0.02) -> Polygon:
    """The outline of one part as a polygon with holes, from the lines, arcs, circles, ellipses, splines and polylines of a DXF in millimetres."""
    import ezdxf
    from ezdxf import path as ep
    path = Path(path)
    try:
        doc = ezdxf.readfile(str(path))
    except (IOError, ezdxf.DXFError) as e:
        raise SheetError(f"{path.name} is not a DXF that can be read: {e}") from None
    pieces = []
    for e in doc.modelspace():
        if e.dxftype() in ("LINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE", "LWPOLYLINE", "POLYLINE"):
            pts = [(round(p.x, 4), round(p.y, 4)) for p in ep.make_path(e).flattening(flat_mm)]
            pts = [p for i, p in enumerate(pts) if i == 0 or p != pts[i - 1]]
            if len(pts) > 1:
                pieces.append(LineString(pts))
    if not pieces:
        raise SheetError(f"{path.name} has no outline")
    rings, loose = [], []
    m = linemerge(pieces) if len(pieces) > 1 else pieces[0]
    for g in getattr(m, "geoms", [m]):
        (rings if g.is_ring else loose).append(g)
    if loose:                                                                                 # ends that miss each other by a hundredth of a millimetre
        m = linemerge(shapely.set_precision(unary_union(loose), 0.02))
        for g in getattr(m, "geoms", [m]):
            if not g.is_ring:
                a, b = g.coords[0], g.coords[-1]
                raise SheetError(f"{path.name} has an open outline: it starts at {a[0]:.2f}, {a[1]:.2f} and ends at {b[0]:.2f}, {b[1]:.2f}")
            rings.append(g)
    polys = sorted((Polygon(r) for r in rings), key=lambda p: -p.area)
    outer = polys[0]
    if not outer.is_valid:
        raise SheetError(f"the outline in {path.name} crosses itself")
    if not all(outer.buffer(0.01).contains(p) for p in polys[1:]):
        raise SheetError(f"{path.name} has more than one outline")
    return Polygon(outer.exterior, [p.exterior for p in polys[1:]])


def with_kerf(p: Polygon, kerf_mm: float) -> Polygon:
    """The line the middle of the beam has to follow so that the part comes out at its size: outside grown, holes shrunk by half the kerf."""
    q = p.buffer(kerf_mm / 2, join_style="mitre")
    if isinstance(q, MultiPolygon):
        raise SheetError("the outline falls apart when the kerf is taken off")
    return q


def cut_length(p: Polygon) -> float:
    return p.exterior.length + sum(r.length for r in p.interiors)


def features(p: Polygon, thickness: float) -> dict:
    """What is hard to cut: the smallest hole, and the narrowest strip of material."""
    d = []
    for r in p.interiors:
        q, b = Polygon(r), r.bounds
        d.append(min(b[2] - b[0], b[3] - b[1]) if 4 * math.pi * q.area / r.length ** 2 > 0.97 else 2 * math.sqrt(q.area / math.pi))
    lo, hi = 0.0, max(thickness, 1.0)
    whole = p.area
    for _ in range(12):                                                                       # the width at which a real piece of the part would disappear
        mid = (lo + hi) / 2
        r = mid / 2
        left = p.difference(p.buffer(-r).buffer(r * 1.02))
        lost = max((g.area for g in getattr(left, "geoms", [left]) if not g.is_empty), default=0.0)
        if lost > max(1.2 * mid ** 2, 1e-5 * whole):
            hi = mid
        else:
            lo = mid
    return dict(smallest_hole_mm=round(min(d), 2) if d else None, narrowest_mm=round(lo, 2) if lo < 0.99 * max(thickness, 1.0) else None)


# ------------------------------------------------------------------ sheets
def _safe(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", s).strip("-.") or "sheet"


def _best_stock(shapes, thickness, gap, stock, margin, turns, seconds):
    """The stock size that needs the least sheet, and the layout on it."""
    need = sum(p.area for p in shapes)
    found, why = None, ""
    t0 = time.time()
    for w, h in sorted(stock, key=lambda s: s[0] * s[1]):
        n_min = max(1, math.ceil(need / ((w - 2 * margin) * (h - 2 * margin))))
        if found and (n_min * w * h >= found[0] or time.time() - t0 > seconds):
            continue
        if n_min > 12:
            continue
        try:
            lay = pack(shapes, box(margin, margin, w - margin, h - margin), gap, turns, pages=20, seconds=seconds / 4)
        except SheetError as e:
            why = str(e)
            continue
        cost = w * h * len(lay) * (1 + 0.03 * (len(lay) - 1))                                 # one sheet is easier to buy and cut than two of half the size
        if found is None or cost < found[0]:
            found = (cost, (w, h), lay)
    if not found:
        big = max(shapes, key=lambda p: p.area).bounds
        raise SheetError(f"a part of {big[2] - big[0]:.0f} x {big[3] - big[1]:.0f} mm fits on no stock sheet" + (f" ({why})" if why else ""))
    return found[1], found[2]


def cut(items: list[dict], out: Path, *, kerf_mm: float = KERF_MM, compensate: bool = False, stock: list[dict] | None = None, margin_mm: float = MARGIN_MM, seconds: float = 40) -> dict:
    """Lay the sheet parts out and write sheets/*.dxf and *.png below `out`. Returns the document cut.json.

    items: [dict(key, title, outline, dxf (the file with the exact curves), qty, thickness_mm, material, density g/cm3)]
    stock: [dict(material="" for any, thickness_mm=None for any, size_mm=(w, h))]; without it, the sizes sheet is usually sold in
    compensate: move the lines by half the kerf, for a cutter whose program does not do that itself."""
    out = Path(out)
    (out / "sheets").mkdir(parents=True, exist_ok=True)
    groups: dict[tuple, list[dict]] = {}
    for it in items:
        groups.setdefault((it["material"], round(float(it["thickness_mm"]), 2)), []).append(it)
    sheets, warnings, parts = [], [], []
    for (mat, t), group in sorted(groups.items()):
        gap = max(2.0, min(t, 12.0)) + kerf_mm
        todo = [(it, c) for it in group for c in range(int(it["qty"]))]
        sizes = [tuple(s["size_mm"]) for s in stock or [] if s.get("material", "") in ("", mat) and s.get("thickness_mm") in (None, t)] or [s for s in STOCK_MM]
        try:
            size, layout = _best_stock([it["outline"] for it, _ in todo], t, gap, sizes, margin_mm, (0, 90, 180, 270), seconds / max(len(groups), 1))
        except SheetError as e:
            warnings.append(f"{mat}, {t:g} mm: {e}. It is on no sheet.")
            continue
        for it in group:
            f = features(it["outline"], t)
            notes = []
            if f["smallest_hole_mm"] is not None and f["smallest_hole_mm"] < t - 1e-6:
                notes.append(f"a hole of {f['smallest_hole_mm']:g} mm is smaller than the sheet is thick: a laser or waterjet may not cut it cleanly, so drill it")
            if f["narrowest_mm"] is not None:
                notes.append(f"a strip of {f['narrowest_mm']:g} mm is narrower than the sheet is thick: it can burn or bend while it is cut")
            parts.append(dict(part=f"part:{it['key']}", title=it["title"], material=mat, thickness_mm=t, qty=int(it["qty"]), area_mm2=round(it["outline"].area, 1), cut_length_mm=round(cut_length(it["outline"]), 1), **f, notes=notes))
        for lay in layout:
            n = len(sheets) + 1
            name = f"sheet_{n:02d}_{_safe(mat)}_{t:g}mm"
            rows, used, length = [], 0.0, 0.0
            for p in lay:
                it, c = todo[p.index]
                used += it["outline"].area
                length += cut_length(it["outline"])
                b = p.shape.bounds
                rows.append(dict(part=f"part:{it['key']}", label=it["title"] + (f" {c + 1}" if it["qty"] > 1 else ""), x_mm=round(b[0], 2), y_mm=round(b[1], 2), size_mm=[round(b[2] - b[0], 2), round(b[3] - b[1], 2)], turned_deg=p.turn))
            _write_dxf(out / "sheets" / f"{name}.dxf", size, [(todo[p.index][0], p, r) for p, r in zip(lay, rows)], kerf_mm if compensate else 0.0)
            _picture(out / "sheets" / f"{name}.png", size, [p.shape for p in lay], [r["label"] for r in rows])
            whole = size[0] * size[1]
            sheets.append(dict(index=n, name=f"{mat}, {t:g} mm", material=mat, thickness_mm=t, size_mm=list(size), used_mm2=round(used, 1), used_pct=round(100 * used / whole, 1),
                               top_mm=round(max(p.shape.bounds[3] for p in lay), 1), cut_length_mm=round(length, 1), pierces=sum(1 + len(todo[p.index][0]["outline"].interiors) for p in lay),
                               sheet_g=round(whole * t * group[0]["density"] / 1000, 1), parts_g=round(used * t * group[0]["density"] / 1000, 1), gap_mm=round(gap, 2),
                               file=f"sheets/{name}.dxf", thumbnail=f"sheets/{name}.png", parts=rows))
    how = f"The lines are already moved by half the kerf of {kerf_mm:g} mm: tell the shop." if compensate else f"The lines are the finished size. The cutting program or the shop allows for the kerf (reckoned as {kerf_mm:g} mm)."
    return dict(sheets=sheets, parts=parts, kerf_mm=kerf_mm, compensated=compensate, margin_mm=margin_mm, how=how, stock="from the workshop" if stock else "sizes that sheet is usually sold in, not a quote",
                note="Layers: CUT is what to cut, SHEET the stock and LABEL the names; do not cut those two. The direction of the grain is not considered.",
                totals=dict(sheets=len(sheets), area_mm2=round(sum(s["size_mm"][0] * s["size_mm"][1] for s in sheets), 1), used_mm2=round(sum(s["used_mm2"] for s in sheets), 1), cut_length_mm=round(sum(s["cut_length_mm"] for s in sheets), 1)),
                warnings=warnings)


def _write_dxf(path: Path, size, placed, kerf: float) -> None:
    import ezdxf
    from ezdxf.math import Matrix44
    doc = ezdxf.new("R2010", units=4)                                                         # 4: millimetres
    for name, colour in (("CUT", 1), ("SHEET", 8), ("LABEL", 5)):
        doc.layers.add(name, color=colour)
    msp = doc.modelspace()
    w, h = size
    msp.add_lwpolyline([(0, 0), (w, 0), (w, h), (0, h)], close=True, dxfattribs={"layer": "SHEET"})
    for it, p, row in placed:
        move = Matrix44.z_rotate(math.radians(p.turn)) @ Matrix44.translate(p.dx, p.dy, 0)
        if kerf or not it.get("dxf"):
            q = affinity.translate(affinity.rotate(with_kerf(it["outline"], kerf) if kerf else it["outline"], p.turn, origin=(0, 0)), p.dx, p.dy)
            for r in (q.exterior, *q.interiors):
                msp.add_lwpolyline(list(r.coords)[:-1], close=True, dxfattribs={"layer": "CUT"})
        else:                                                                                 # the exact lines and arcs, moved
            for e in ezdxf.readfile(str(it["dxf"])).modelspace():
                if e.dxftype() in ("LINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE", "LWPOLYLINE", "POLYLINE"):
                    c = e.copy()
                    c.transform(move)
                    msp.add_foreign_entity(c, copy=True)
                    msp[-1].dxf.layer = "CUT"
        at = p.shape.representative_point()
        tall = max(2.0, min(8.0, 0.12 * min(p.shape.bounds[2] - p.shape.bounds[0], p.shape.bounds[3] - p.shape.bounds[1])))
        msp.add_text(row["label"], height=tall, dxfattribs={"layer": "LABEL"}).set_placement((at.x, at.y))
    doc.saveas(str(path))


def _picture(path: Path, size, shapes, labels) -> None:
    from PIL import Image, ImageDraw
    w, h = size
    s = 2 * 900 / max(w, h)
    im = Image.new("RGB", (round(w * s) + 40, round(h * s) + 40), "white")
    g = ImageDraw.Draw(im)
    at = lambda xy: [(20 + x * s, 20 + (h - y) * s) for x, y in xy]
    g.rectangle([20, 20, 20 + w * s, 20 + h * s], fill="#E9E6DC", outline="#8C9098", width=3)
    for p in sorted(shapes, key=lambda p: -Polygon(p.exterior).area):                         # a small part may lie in the hole of a big one
        g.polygon(at(p.exterior.coords), fill="#7E8791", outline="#16161A", width=3)
        for r in p.interiors:
            g.polygon(at(r.coords), fill="#E9E6DC", outline="#16161A", width=3)
    im.resize((im.width // 2, im.height // 2), Image.LANCZOS).save(path, optimize=True)
