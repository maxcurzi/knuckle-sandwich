"""Routed tracks -> discrete wires.

A wire is a piece of bare copper between two nodes. Nodes are module pins, junctions (a T where one wire is soldered
to the side of another) and through-holes (a wire passing from one face to the other). Corners are only bend points.
"""
from __future__ import annotations
import math
from collections import defaultdict

Q = 100.0          # snap to 0.01 mm


def _k(x, y):
    return (round(x * Q), round(y * Q))


def _dist_pt_seg(p, a, b):
    ax, ay = a; bx, by = b; px, py = p
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    if L2 < 1e-12:
        return math.hypot(px - ax, py - ay), 0.0
    t = ((px - ax) * dx + (py - ay) * dy) / L2
    t = max(0.0, min(1.0, t))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy)), t


def build_wires(tracks, vias, pads, ref_to_key, tol=0.03):
    """tracks: [{x1,y1,x2,y2,w,layer,net}], vias: [{x,y,drill,d,net}], pads: [{ref,name,x,y,net,size,layers}].
    Returns (wires, holes, issues). wires: [{net, side, path, a, b, w}], holes: [{id, x, y, net, drill}]."""
    wires, holes, issues = [], [], []
    nets = sorted({t["net"] for t in tracks} | {v["net"] for v in vias})
    jn = 0
    hole_id = {}
    for net in nets:
        T = [t for t in tracks if t["net"] == net]
        V = [v for v in vias if v["net"] == net]
        Pn = [p for p in pads if p["net"] == net]
        width = T[0]["w"] if T else 0.0
        for vi, v in enumerate(V):
            holes.append({"id": f"H{len(holes) + 1}", "x": v["x"], "y": v["y"], "net": net, "drill": v["drill"], "d": v["d"]})
            hole_id[(net, _k(v["x"], v["y"]))] = holes[-1]["id"]
        for layer in ("front", "rear"):
            segs = [((t["x1"], t["y1"]), (t["x2"], t["y2"])) for t in T if t["layer"] == layer]
            special = {}                                    # key -> name
            for p in Pn:
                if p["layers"] == "both" or (p["layers"] == "F") == (layer == "front"):
                    special[_k(p["x"], p["y"])] = f"{ref_to_key[p['ref']]}.{p['name']}"
            for v in V:
                special[_k(v["x"], v["y"])] = hole_id[(net, _k(v["x"], v["y"]))]
            pts = {k: (k[0] / Q, k[1] / Q) for k in special}
            # snap track ends that are within a few microns of each other (or of a pad / hole centre) onto one point
            canon: list[tuple[float, float]] = []
            for k in special:
                canon.append((k[0] / Q, k[1] / Q))
            # exact pad and hole centres win over rounded keys
            for p in Pn:
                if p["layers"] == "both" or (p["layers"] == "F") == (layer == "front"):
                    canon.append((p["x"], p["y"]))
            for v in V:
                canon.append((v["x"], v["y"]))
            def snap(pt):
                for c in canon:
                    if abs(c[0] - pt[0]) < 0.02 and abs(c[1] - pt[1]) < 0.02:
                        return c
                canon.append(pt)
                return pt
            segs = [(snap(a), snap(b)) for a, b in segs]
            # stubs from a track end that lands inside a pad pocket to the pad centre
            for p in Pn:
                if not (p["layers"] == "both" or (p["layers"] == "F") == (layer == "front")):
                    continue
                c = (p["x"], p["y"])
                if any(math.dist(c, a) < tol or math.dist(c, b) < tol for a, b in segs):
                    continue
                for a, b in list(segs):
                    for e in (a, b):
                        if math.dist(e, c) <= p["size"] / 2 + 0.01:
                            segs.append((e, c)); break
                    else:
                        continue
                    break
            # split at special points and at foreign end points lying on a segment
            ends = {_k(*e) for s in segs for e in s} | set(special)
            epts = {k: (k[0] / Q, k[1] / Q) for k in ends}
            out = []
            for a, b in segs:
                cuts = []
                for k, q in epts.items():
                    if _k(*a) == k or _k(*b) == k:
                        continue
                    d, t = _dist_pt_seg(q, a, b)
                    if d < tol and 0.001 < t < 0.999:
                        cuts.append((t, k))
                cuts.sort()
                prev = a
                for t, k in cuts:
                    out.append((prev, epts[k])); prev = epts[k]
                out.append((prev, b))
            adj = defaultdict(set)
            P_of = {}
            for a, b in out:
                ka, kb = _k(*a), _k(*b)
                if ka == kb:
                    continue
                P_of[ka] = a; P_of[kb] = b
                adj[ka].add(kb); adj[kb].add(ka)
            # prune dangling ends that are not special
            changed = True
            while changed:
                changed = False
                for k in list(adj):
                    if len(adj[k]) <= 1 and k not in special:
                        for n in adj[k]:
                            adj[n].discard(k)
                        del adj[k]; changed = True
            nodes = {k for k in adj if k in special or len(adj[k]) != 2}
            junction_name = {}
            seen = set()
            for k in sorted(nodes):
                for n in sorted(adj[k]):
                    if (k, n) in seen:
                        continue
                    path = [k, n]; seen.add((k, n))
                    prev, cur = k, n
                    while cur not in nodes:
                        nxt = [m for m in adj[cur] if m != prev]
                        if not nxt:
                            break
                        prev, cur = cur, nxt[0]; path.append(cur)
                    seen.add((path[-1], path[-2]))
                    if cur not in nodes:
                        continue
                    pp = [(P_of[q][0], P_of[q][1]) for q in path]
                    # snap the end points of the path to the exact pad / hole centres
                    ends_named = []
                    for q in (path[0], path[-1]):
                        if q in special:
                            ends_named.append(special[q])
                        else:
                            if (net, layer, q) not in junction_name:
                                jn += 1; junction_name[(net, layer, q)] = f"J{jn}"
                            ends_named.append(junction_name[(net, layer, q)])
                    # remove collinear interior points
                    simp = [pp[0]]
                    for i in range(1, len(pp) - 1):
                        a, b, c = simp[-1], pp[i], pp[i + 1]
                        cr = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
                        dt = (b[0] - a[0]) * (c[0] - b[0]) + (b[1] - a[1]) * (c[1] - b[1])
                        if abs(cr) < 1e-4 and dt > 0:
                            continue
                        simp.append(b)
                    simp.append(pp[-1])
                    wires.append({"net": net, "side": layer, "path": simp, "a": ends_named[0], "b": ends_named[1], "w": width})
        # every junction in the same net on the two layers is distinct by key; through-holes join layers by name
    # a junction on a layer with only two wires is just a through-bend: merge handled by degree check above (degree-2 nodes are corners)
    return wires, holes, issues


def path_len(path):
    return sum(math.dist(a, b) for a, b in zip(path, path[1:]))
