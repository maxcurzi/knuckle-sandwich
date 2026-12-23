"""Electronics checks (every design claim is a Check) and the entity list that drives the knock-on view."""
from __future__ import annotations
import math
from shapely.geometry import LineString, Point
from shapely.ops import unary_union

from . import electrical as EL
from .parts import WALL_MM, EDGE_MM, PCB_T_MM

PHASE_ENC_MIN_MM = 5.0         # stated distance between a motor phase wire and the angle-sensor lines
WALL_MIN_MM = 0.4
FLOOR_MIN_MM = 0.8             # library print.min_wall_mm
CARRIER_T = 3.0


def chk(id, title, value, limit, unit, sense, method, conf="calculated", entities=(), evidence="", domain="electrical", warn_at=0.10):
    if sense == "info":
        status, margin = "pass", None
    elif value is None:
        status, margin = "unknown", None
    else:
        if sense == "max":
            margin = (limit - value) / abs(limit) if limit else (1.0 if value <= limit else -1.0)
            status = "pass" if value <= limit + 1e-12 else "fail"
        else:
            margin = (value - limit) / abs(limit) if limit else (1.0 if value >= limit else -1.0)
            status = "pass" if value >= limit - 1e-12 else "fail"
        if status == "pass" and margin is not None and margin < warn_at:
            status = "warn"
    return {"id": id, "domain": domain, "title": title, "value": None if value is None else round(float(value), 4), "limit": limit,
            "unit": unit, "sense": sense, "status": status, "margin": None if margin is None else round(margin, 4), "method": method,
            "confidence": conf, "entities": list(entities), "evidence": evidence}


# ------------------------------------------------------------------------------------------------ geometry checks
def channel_polys(wires, recs):
    """shapely polygons per face with the net, channel width and depth: wires, pin pockets and through-hole pockets"""
    out = {"front": [], "rear": []}
    for w in wires:
        key = f"{w['w']:.1f}"
        out[w["side"]].append({"net": w["net"], "geom": LineString(w["path"]).buffer(w["chan"] / 2, cap_style="round", join_style="round"),
                               "depth": 1.1 if w["w"] > 0.6 else 0.8, "id": w["id"]})
    for r in recs:
        for p in r["pads"]:
            faces = ["front", "rear"] if r["bodyless"] else [p["layers"]]
            for f in faces:
                out[f].append({"net": p["net"], "geom": Point(p["x"], p["y"]).buffer(p["pocket"] / 2), "depth": 1.1 if p["wire_mm"] > 0.6 else 0.8,
                               "id": f"pocket:{r['key']}.{p['pin']}"})
    return out


def min_wall(polys, R, screws):
    """smallest plastic between two channels of different nets on one face, channel to rim and to screw holes"""
    best = {"wall": 1e9, "pair": None}
    for face, items in polys.items():
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i], items[j]
                if a["net"] == b["net"]:
                    continue
                d = a["geom"].distance(b["geom"])
                if d < best["wall"]:
                    best = {"wall": d, "pair": (a["id"], b["id"], face)}
    rim = 1e9
    for items in polys.values():
        for a in items:
            r = max(math.hypot(x, y) for x, y in a["geom"].exterior.coords)
            rim = min(rim, R - r)
    scr = 1e9
    for items in polys.values():
        for a in items:
            for s in screws:
                scr = min(scr, a["geom"].distance(Point(s["x"], s["y"])) - s["hole"] / 2)
    return best, rim, scr


def min_floor(polys, holes, recs, thickness=CARRIER_T):
    """plastic left between a front channel and a rear channel where they overlap in plan (holes excluded)"""
    skip = []
    for h in holes:
        skip.append(Point(h["x"], h["y"]).buffer(h["drill"] / 2 + 0.6))
    for r in recs:
        for p in r["pads"]:
            skip.append(Point(p["x"], p["y"]).buffer(p["pocket"] / 2 + 0.05))
    skipu = unary_union(skip) if skip else None
    worst = thickness - 1.1 - 1.1
    where = None
    deepest = 0.0
    for a in polys["front"]:
        for b in polys["rear"]:
            if a["geom"].intersects(b["geom"]):
                inter = a["geom"].intersection(b["geom"])
                if skipu is not None:
                    inter = inter.difference(skipu)
                if inter.area > 1e-3:
                    fl = thickness - a["depth"] - b["depth"]
                    if where is None or fl < worst:
                        worst, where = fl, (a["id"], b["id"])
    # if nothing overlaps, the floor is the plate minus the deepest channel on either face
    if where is None:
        deepest = max([i["depth"] for f in polys.values() for i in f] or [0.0])
        worst = thickness - deepest
    return worst, where


def connectivity_3d(recs, wires, holes, nets, tol=0.35):
    """Independent of KiCad: union-find over pins, through-holes and wires using only the model's coordinates.
    Returns (issues, n_nets_ok)."""
    parent = {}
    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]; x = parent[x]
        return x
    def union(a, b):
        parent[find(a)] = find(b)
    pinpos = {}
    for r in recs:
        for p in r["pads"]:
            pinpos[f"{r['key']}.{p['pin']}"] = (p["x"], p["y"], p["layers"], p["net"])
    holepos = {h["id"]: (h["x"], h["y"]) for h in holes}
    issues = []
    for w in wires:
        union(("w", w["id"]), ("w", w["id"]))
        for end, node, pt in (("a", w["a"], w["path"][0]), ("b", w["b"], w["path"][-1])):
            if node in pinpos:
                x, y, lay, net = pinpos[node]
                if math.dist((x, y), pt) > tol:
                    issues.append(f"{w['id']} end {end} is {math.dist((x, y), pt):.2f} mm from pin {node}")
                elif lay != "both" and lay != w["side"]:
                    issues.append(f"{w['id']} reaches pin {node} on the {w['side']} face but that pin only exists on the {lay} face")
                elif net != w["net"]:
                    issues.append(f"{w['id']} ({w['net']}) ends on pin {node} of net {net}")
                else:
                    union(("w", w["id"]), ("pin", node))
            elif node in holepos:
                if math.dist(holepos[node], pt) > tol:
                    issues.append(f"{w['id']} end {end} misses hole {node}")
                else:
                    union(("w", w["id"]), ("hole", node))
    # copper touching copper on the same face and net (T joints, wires meeting at a junction)
    geoms = {w["id"]: LineString(w["path"]) for w in wires}
    for i, a in enumerate(wires):
        for b in wires[i + 1:]:
            if a["side"] != b["side"]:
                continue
            d = geoms[a["id"]].distance(geoms[b["id"]])
            if a["net"] == b["net"]:
                if d < 0.06:
                    union(("w", a["id"]), ("w", b["id"]))
            else:
                if d < (a["w"] + b["w"]) / 2 + 0.01:
                    issues.append(f"short: {a['id']} ({a['net']}) touches {b['id']} ({b['net']}) on the {a['side']} face")
    comp: dict = {}
    for key in list(parent):
        comp.setdefault(find(key), []).append(key)
    ok = 0
    for n in nets:
        pins = [f"{p}" for p in n.pins if p in pinpos]
        roots = {find(("pin", p)) for p in pins if ("pin", p) in parent}
        if len(roots) == 1 and len([p for p in pins if ("pin", p) in parent]) == len(pins):
            ok += 1
        else:
            issues.append(f"net {n.key}: pins {pins} are in {len(roots)} separate pieces of copper")
    for root, members in comp.items():
        owners = {pinpos[m[1]][3] for m in members if m[0] == "pin"}
        if len(owners) > 1:
            issues.append(f"short between nets {sorted(owners)}")
    return issues, ok


def phase_enc_distance(wires):
    ph = [LineString(w["path"]) for w in wires if w["net"] in ("M1", "M2", "M3")]
    en = [LineString(w["path"]) for w in wires if w["net"] in ("SSI_CSN", "SSI_CLK", "SSI_DO")]
    if not ph or not en:
        return None
    return min(a.distance(b) for a in ph for b in en)
