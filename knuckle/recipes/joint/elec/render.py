"""Board renders (front and rear view of the carrier) as SVG/PNG, drawn from the model, not from KiCad.

`render` draws one face: the carrier disc, module outlines with their names, the wires in their channels, every pin that is soldered on this face
with its label (placed so no two labels overlap, with a short leader line when it has to stand away from its pin), and the hand-bent through-holes.
`render(..., sheet=True)` is the wiring sheet drawing: the same, larger, with the part list and the net colours beside it and every pin
caption in the form `U2 VM`, so a person soldering can find every pin without any other file.
"""
from __future__ import annotations
import math
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patheffects as pe
from matplotlib.patches import Circle, Polygon as MPoly, Rectangle
from matplotlib.lines import Line2D
from shapely.geometry import Point, box, LineString
from shapely.ops import unary_union

NET_COLOR = {"VM": "#d62728", "GND": "#3a3a3a", "PGND": "#111111", "M1": "#e6a100", "M2": "#c98200", "M3": "#a86a00", "5V_REG": "#9467bd", "5V": "#7b4fb0",
             "3V3": "#ff7f0e", "PWM_A": "#1f77b4", "PWM_B": "#2a8fd0", "PWM_C": "#4aa8e0", "EN": "#17becf", "CS_A": "#2ca02c",
             "CS_B": "#57b957", "SSI_CSN": "#e377c2", "SSI_CLK": "#c75aa8", "SSI_DO": "#a83f8f", "SDA": "#8c564b", "SCL": "#b0705f",
             "CAN_TX": "#7f7f00", "CAN_RX": "#9a9a1a", "CANH": "#bcbd22", "CANL": "#d2d33c"}
ROLE_COLOR = {"mcu": "#2b6cb0", "driver": "#1a365d", "motor_encoder": "#d4a017", "can": "#2f855a", "buck": "#276749", "bulk_cap": "#3182ce",
              "tvs": "#4a5568", "schottky": "#4a5568", "power_in": "#d69e2e", "can_out": "#2b6cb0", "motor_pads": "#b7791f", "harness": "#b7791f"}
INK = "#2d2a26"
PAPER = "#f4efe6"
HALO = [pe.withStroke(linewidth=2.2, foreground=PAPER)]


def _wire_lw(ax, mm):
    fig = ax.figure
    bbox = ax.get_window_extent().transformed(fig.dpi_scale_trans.inverted())
    span = ax.get_xlim()[1] - ax.get_xlim()[0]
    return mm * (bbox.width * 72.0 / span)


def _txt_size(text, pt):
    """approximate size (mm) of a text of `pt` points: width 0.66 em per character (bold sans), height 1.15 em"""
    em = pt * 25.4 / 72.0
    return len(text) * 0.66 * em, 1.15 * em


def place_pin_labels(pins, obstacles, R, pt):
    """pins: [{x, y, r, text}] in drawing coordinates. -> [{x, y, text, leader: (x0,y0,x1,y1) | None}]. Greedy: the most crowded pin first."""
    placed, rects = [], []
    pad_geo = [Point(p["x"], p["y"]).buffer(p["r"] + 0.2) for p in pins]
    base = unary_union(pad_geo) if pad_geo else None
    wires_geo = unary_union(obstacles) if obstacles else None
    rim = Point(0, 0).buffer(R + 40).difference(Point(0, 0).buffer(R - 0.6))
    order = sorted(range(len(pins)), key=lambda i: sum(1 for j in range(len(pins)) if j != i and math.hypot(pins[i]["x"] - pins[j]["x"], pins[i]["y"] - pins[j]["y"]) < 7.0), reverse=True)
    res = [None] * len(pins)
    dirs = [(math.cos(a * math.pi / 8), math.sin(a * math.pi / 8)) for a in range(16)]
    for i in order:
        p = pins[i]
        w, h = _txt_size(p["text"], pt)
        best = None
        for extra in (0.5, 1.4, 2.6, 4.0, 5.8, 8.0):
            for k, (dx, dy) in enumerate(dirs):
                rad = p["r"] + extra
                cx = p["x"] + dx * (rad + abs(dx) * w / 2); cy = p["y"] + dy * (rad + abs(dy) * h / 2)
                rc = box(cx - w / 2 - 0.15, cy - h / 2 - 0.1, cx + w / 2 + 0.15, cy + h / 2 + 0.1)
                if rc.intersects(rim):
                    continue
                bad = 0.0
                if base is not None and rc.intersects(base):
                    own = pad_geo[i]
                    bad += rc.difference(own).intersection(base.difference(own)).area if rc.intersects(base.difference(own)) else 0.0
                if wires_geo is not None and rc.intersects(wires_geo):
                    bad_w = rc.intersection(wires_geo).area * 0.35          # a halo keeps text readable over a wire: only a mild penalty
                else:
                    bad_w = 0.0
                for q in rects:
                    if rc.intersects(q):
                        bad += 100.0 + rc.intersection(q).area
                cost = extra * 1.0 + bad * 4.0 + bad_w + (0.3 if abs(dx) < 0.2 and dy < 0 else 0.0)
                if best is None or cost < best[0]:
                    best = (cost, cx, cy, rc, extra)
                if bad == 0.0 and bad_w < 0.8:
                    break
            if best is not None and best[0] < extra + 0.35 and best[0] < 50:
                break
        cost, cx, cy, rc, extra = best
        rects.append(rc)
        lead = None
        if extra > 2.5:
            nx, ny = rc.exterior.interpolate(rc.exterior.project(Point(p["x"], p["y"]))).coords[0]
            lead = (p["x"], p["y"], nx, ny)
        res[i] = {"x": cx, "y": cy, "text": p["text"], "leader": lead, "w": w, "h": h}
    return res


def render(placement: dict, wires: list[dict], holes: list[dict], face: str, out_svg: str, out_png: str | None = None, title: str = "", sheet=False,
           engraved=None, captions=None):
    """face: 'front' (as seen from the motor side) or 'rear' (as seen from the rear cap, mirrored in x).
    sheet: the wiring sheet drawing (larger, with the part list and the net colours). engraved: set of "key.pin" printed on the carrier.
    captions: {"key.pin": text} for the pin captions (default: the pin's label)."""
    R = placement["radius"]
    sign = 1.0 if face == "front" else -1.0
    X = lambda x: sign * x
    pt = 7.2 if sheet else 6.4
    fig = plt.figure(figsize=(15.5, 11.2) if sheet else (10.5, 11.2), dpi=150 if sheet else 140)
    if sheet:
        ax = fig.add_axes([0.01, 0.02, 0.63, 0.90])
    else:
        ax = fig.add_axes([0.03, 0.03, 0.94, 0.88])
    ax.set_xlim(-R - 3, R + 3); ax.set_ylim(-R - 3, R + 3); ax.set_aspect("equal"); ax.axis("off")
    fig.patch.set_facecolor(PAPER)
    ax.add_patch(Circle((0, 0), R, facecolor="#e9dfc9", edgecolor=INK, lw=1.6, zorder=0))
    ax.add_patch(Circle((0, 0), R - placement["edge_mm"], facecolor="none", edgecolor="#b8a98a", lw=0.6, ls=(0, (3, 3)), zorder=0))
    for k in placement["screws"]:
        ax.add_patch(Circle((X(k["x"]), k["y"]), k["r"], facecolor="#c9b99a", edgecolor="#8b7b5b", lw=0.6, ls=(0, (2, 2)), zorder=1))
        ax.add_patch(Circle((X(k["x"]), k["y"]), k["hole"] / 2, facecolor=PAPER, edgecolor=INK, lw=1.0, zorder=2))
    obstacles = []
    body_labels = []
    for m in placement["modules"]:
        if m["bodyless"]:
            continue
        poly = [(X(x), y) for x, y in m["body"]]
        if m["side"] == face:
            col = ROLE_COLOR.get(m["role"], "#555")
            ax.add_patch(MPoly(poly, closed=True, facecolor=col, alpha=0.20, edgecolor=col, lw=1.4, zorder=1))
            cx = sum(p[0] for p in poly) / len(poly); cy = sum(p[1] for p in poly) / len(poly)
            body_labels.append((cx, cy, f"{m['ref']}  {m['title']}", col))
            for pg in m.get("pegs", []):
                ax.add_patch(Circle((X(pg["x"]), pg["y"]), 0.9, facecolor=col, edgecolor="none", alpha=0.7, zorder=3))
        else:
            ax.add_patch(MPoly(poly, closed=True, facecolor="none", edgecolor="#9a8f7a", lw=0.8, ls=(0, (4, 3)), zorder=1))
    ax.figure.canvas.draw()
    for w in wires:
        if w["side"] != face:
            continue
        xs = [X(p[0]) for p in w["path"]]; ys = [p[1] for p in w["path"]]
        lw = _wire_lw(ax, w.get("chan", w["w"]))
        ax.add_line(Line2D(xs, ys, lw=lw + 1.4, color="#6b5d44", solid_capstyle="round", zorder=4))
        ax.add_line(Line2D(xs, ys, lw=lw, color=NET_COLOR.get(w["net"], "#444"), solid_capstyle="round", zorder=5))
    # pockets and pins
    pins = []
    for m in placement["modules"]:
        for p in m["pads"]:
            far = m["bodyless"] or (m["side"] != face)
            x, y = X(p["x"]), p["y"]
            if far:
                ax.add_patch(Circle((x, y), p["pocket"] / 2, facecolor="#f2d98a", edgecolor="#6b5d44", lw=0.9, zorder=6))
                ax.add_patch(Circle((x, y), p["drill"] / 2, facecolor=INK, edgecolor="none", zorder=7))
                cap = (captions or {}).get(f"{m['key']}.{p['pin']}") or p["label"]
                txt = f"{m['ref']} {cap}" if sheet else cap
                pins.append({"x": x, "y": y, "r": p["pocket"] / 2, "text": txt, "net": p["net"], "key": f"{m['key']}.{p['pin']}"})
            else:
                ax.add_patch(Circle((x, y), p["drill"] / 2, facecolor=INK, edgecolor="none", alpha=0.45, zorder=6))
    for h in holes:
        x, y = X(h["x"]), h["y"]
        ax.add_patch(Circle((x, y), h["drill"] / 2 + 0.55, facecolor="#f2d98a", edgecolor="#6b5d44", lw=0.9, zorder=6))
        ax.add_patch(Circle((x, y), h["drill"] / 2, facecolor=INK, zorder=7))
        pins.append({"x": x, "y": y, "r": h["drill"] / 2 + 0.55, "text": h["id"], "net": h["net"], "key": h["id"], "hole": True})
    # wire geometry as obstacles for labels: labels may sit on a channel only when nothing else is free
    wire_geo = [LineString([(X(a[0]), a[1]) for a in w["path"]]).buffer(w.get("chan", w["w"]) / 2) for w in wires if w["side"] == face]
    for cx, cy, _, _ in body_labels:
        pass
    lab = place_pin_labels(pins, wire_geo, R, pt)
    for pn, L in zip(pins, lab):
        col = "#8a1c1c" if pn.get("hole") else INK
        if L["leader"]:
            x0, y0, x1, y1 = L["leader"]
            ax.add_line(Line2D([x0, x1], [y0, y1], lw=0.6, color="#555", zorder=9))
        eng = engraved and pn["key"] in engraved
        ax.text(L["x"], L["y"], pn["text"], fontsize=pt, ha="center", va="center", color=col, zorder=12, path_effects=HALO,
                weight="bold" if (eng or pn.get("hole")) else "normal")
    for cx, cy, t, col in body_labels:
        ax.text(cx, cy, t, ha="center", va="center", fontsize=pt + 2.2, color=col, weight="bold", zorder=11, path_effects=HALO, alpha=0.95)
    # net names along the middle of the longest wire of each net
    best = {}
    for w in wires:
        if w["side"] != face:
            continue
        L = sum(math.dist(a, b) for a, b in zip(w["path"], w["path"][1:]))
        if L > best.get(w["net"], (0,))[0]:
            best[w["net"]] = (L, w)
    for net, (L, w) in best.items():
        if L < 9:
            continue
        pts = w["path"]; acc = 0; half = L / 2
        for a, b in zip(pts, pts[1:]):
            d = math.dist(a, b)
            if acc + d >= half:
                t = (half - acc) / d
                ax.text(X(a[0] + (b[0] - a[0]) * t), a[1] + (b[1] - a[1]) * t, net, fontsize=pt - 0.6, ha="center", va="center", color="#fff", weight="bold", zorder=11,
                        bbox=dict(boxstyle="round,pad=0.12", fc=NET_COLOR.get(net, "#444"), ec="none"))
                break
            acc += d
    ax.text(0, R + 1.2, ("FRONT  -  motor side" if face == "front" else "REAR  -  cap side  (mirrored: x is flipped)"), ha="center", va="bottom",
            fontsize=11, weight="bold", color=INK)
    ax.plot([0, 0], [R - 2.2, R], color=INK, lw=2.2, zorder=3)
    fig.suptitle(title or "Knuckle circuit carrier", fontsize=13, weight="bold", y=0.985, color=INK)
    if sheet:
        _legend(fig, placement, wires, face, pins, engraved)
    fig.savefig(out_svg)
    if out_png:
        fig.savefig(out_png)
    plt.close(fig)
    return {"pins_drawn": [p["key"] for p in pins if not p.get("hole")], "holes_drawn": [p["key"] for p in pins if p.get("hole")]}


def _legend(fig, placement, wires, face, pins, engraved):
    """part list and net colours beside the drawing"""
    ax = fig.add_axes([0.655, 0.02, 0.335, 0.90]); ax.axis("off"); ax.set_xlim(0, 1); ax.set_ylim(0, 1)
    y = 1.0
    ax.text(0, y, "Parts on this face and pins soldered here", fontsize=10.5, weight="bold", color=INK, va="top"); y -= 0.035
    by_mod = {}
    for p in pins:
        if p.get("hole"):
            continue
        by_mod.setdefault(p["key"].split(".")[0], []).append(p)
    for m in placement["modules"]:
        ps = by_mod.get(m["key"])
        if not ps:
            continue
        ax.text(0, y, f"{m['ref']}  {m['title']}  ({m['name']})", fontsize=8.0, weight="bold", color=ROLE_COLOR.get(m["role"], INK), va="top"); y -= 0.022
        side = "bodyless: open on both faces" if m["bodyless"] else f"{m['side']} face part, pins soldered on this face"
        row = ", ".join(f"{q['text'].split(' ', 1)[-1]}" for q in sorted(ps, key=lambda q: q["text"]))
        ax.text(0.015, y, textwrap(row, 62), fontsize=7.0, color=INK, va="top"); y -= 0.017 * (1 + row.count("\n") + len(row) // 62) + 0.012
    y -= 0.01
    ax.text(0, y, "Net colours (wires on this face)", fontsize=10.5, weight="bold", color=INK, va="top"); y -= 0.03
    seen = []
    for w in wires:
        if w["side"] == face and w["net"] not in seen:
            seen.append(w["net"])
    for n in seen:
        ax.add_patch(Rectangle((0.0, y - 0.012), 0.04, 0.012, facecolor=NET_COLOR.get(n, "#444"), edgecolor="none"))
        ax.text(0.055, y, n, fontsize=7.4, color=INK, va="top"); y -= 0.0185
        if y < 0.04:
            break
    if engraved is not None:
        ax.text(0, 0.015, "Bold = also engraved in the carrier.  Caption: part, name on the part (function).", fontsize=7.0, color="#555", va="bottom")


def textwrap(s, n):
    import textwrap as tw
    return "\n".join(tw.wrap(s, n))
