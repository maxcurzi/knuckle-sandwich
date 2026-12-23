"""Cut list (wire_sheet.json): wires merged into physical pieces, in fitting order, with bends and continuity checks."""
from __future__ import annotations
import math
from shapely.geometry import LineString

TAIL = 3.0


def _dir(path, at_start: bool):
    a, b = (path[0], path[1]) if at_start else (path[-1], path[-2])
    d = (b[0] - a[0], b[1] - a[1]); n = math.hypot(*d) or 1.0
    return (d[0] / n, d[1] / n)


def build_pieces(wires: list[dict]):
    """merge wires that pass straight through a node (hole, pin with two wires, T junction) into one piece of copper"""
    by_net: dict[str, list[dict]] = {}
    for w in wires:
        by_net.setdefault(w["net"], []).append(w)
    pieces = []
    for net, ws in by_net.items():
        nodes: dict[str, list[tuple[dict, str]]] = {}
        for w in ws:
            nodes.setdefault(w["a"], []).append((w, "a"))
            nodes.setdefault(w["b"], []).append((w, "b"))
        pair: dict[tuple[str, str], tuple[str, str]] = {}          # (wire id, end) -> (wire id, end) it continues into

        def link(x, y):
            pair[(x[0]["id"], x[1])] = (y[0]["id"], y[1]); pair[(y[0]["id"], y[1])] = (x[0]["id"], x[1])
        for node, inc in nodes.items():
            if node.startswith("H") and len(inc) == 2:
                link(inc[0], inc[1])
            elif node.startswith("J"):
                rest = list(inc)
                while len(rest) >= 2:
                    best = None
                    for i in range(len(rest)):
                        for j in range(i + 1, len(rest)):
                            wi, ei = rest[i]; wj, ej = rest[j]
                            di = _dir(wi["path"], ei == "a"); dj = _dir(wj["path"], ej == "a")
                            dot = di[0] * dj[0] + di[1] * dj[1]
                            if wi["side"] == wj["side"] and (best is None or dot < best[0]):
                                best = (dot, i, j)
                    if best is None:
                        break
                    _, i, j = best
                    link(rest[i], rest[j])
                    rest = [r for k, r in enumerate(rest) if k not in (i, j)]
                    if len(inc) == 3:
                        break
            elif len(inc) == 2 and inc[0][0]["side"] == inc[1][0]["side"] and inc[0][0]["id"] != inc[1][0]["id"]:
                link(inc[0], inc[1])                               # a wire passing a pin: soldered there, not cut there
        byid = {w["id"]: w for w in ws}
        used = set()
        for w in ws:
            if w["id"] in used:
                continue
            # walk to one end of the chain
            cur, end = w, "a"
            seen = set()
            while (cur["id"], end) in pair and cur["id"] not in seen:
                seen.add(cur["id"])
                nid, nend = pair[(cur["id"], end)]
                cur = byid[nid]; end = "b" if nend == "a" else "a"
            # now cur's `end` side is the free start; walk the other way collecting
            chain = []
            start_end = end
            e = end
            c = cur
            while True:
                used.add(c["id"])
                chain.append((c, e))
                far = "b" if e == "a" else "a"
                if (c["id"], far) in pair:
                    nid, nend = pair[(c["id"], far)]
                    c = byid[nid]; e = nend
                    if c["id"] in used:
                        break
                else:
                    break
            pieces.append((net, chain))
    return pieces


def piece_record(net, chain, tail=TAIL):
    pts, faces = [], []
    cut = 0.0
    nodes = []
    for k, (w, e) in enumerate(chain):
        path = w["path"] if e == "a" else list(reversed(w["path"]))
        a_node, b_node = (w["a"], w["b"]) if e == "a" else (w["b"], w["a"])
        if k == 0:
            nodes.append(a_node)
        nodes.append(b_node)
        for q in path:
            if pts and abs(pts[-1][0] - q[0]) < 1e-6 and abs(pts[-1][1] - q[1]) < 1e-6 and faces[-1] == w["side"]:
                continue
            pts.append(q); faces.append(w["side"])
        cut += w["cut_mm"]
    n_merge = sum(1 for n in nodes[1:-1] if not n.startswith("H"))
    cut -= 2 * tail * n_merge
    return pts, faces, cut, nodes


def bends(pts, faces, lead):
    """interior vertices with the signed turn angle and the distance along the copper from its cut end"""
    out, s = [], lead
    for i in range(1, len(pts) - 1):
        s += math.dist(pts[i - 1], pts[i]) if faces[i - 1] == faces[i] else 0.0
    out = []
    s = lead
    for i in range(1, len(pts) - 1):
        d1 = (pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]); d2 = (pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
        s += math.hypot(*d1)
        if faces[i] != faces[i - 1] or faces[i] != faces[i + 1]:
            out.append({"x": round(pts[i][0], 2), "y": round(pts[i][1], 2), "s_mm": round(s, 1), "kind": "through the hole", "face": f"{faces[i - 1]}>{faces[i + 1]}"})
            continue
        a1 = math.atan2(d1[1], d1[0]); a2 = math.atan2(d2[1], d2[0])
        turn = (math.degrees(a2 - a1) + 180) % 360 - 180
        if abs(turn) < 1.0:
            continue
        out.append({"x": round(pts[i][0], 2), "y": round(pts[i][1], 2), "s_mm": round(s, 1), "turn_deg": round(turn, 1), "face": faces[i]})
    return out


def fitting_order(records):
    """front-face work first (rear modules and their tails are in, the encoder is not), then the rear face.
    Thick wire first, then power and phases before signals, long before short; a branch after its trunk."""
    kind_rank = {"phase": 0, "power": 1, "ground": 2, "signal": 3}
    def key(r):
        phase = 0 if "front" in r["faces"] else 1
        return (phase, -r["diameter_mm"], kind_rank.get(r["kind"], 3), -r["cut_mm"])
    recs = sorted(records, key=key)
    # a piece that ends on a junction goes after the piece the junction sits on
    where = {}
    for r in recs:
        for n in r["through_nodes"]:
            where[n] = r["piece"]
    placed, out = set(), []
    pending = list(recs)
    guard = 0
    while pending and guard < 10000:
        guard += 1
        for r in list(pending):
            need = [where[n] for n in r["ends_on_junction"] if n in where and where[n] != r["piece"]]
            if all(x in placed for x in need):
                out.append(r); placed.add(r["piece"]); pending.remove(r)
                break
        else:
            out.extend(pending); break
    return out


def adjacent_nets(records, wires, dist=2.5):
    """for each piece, the other nets whose copper comes closer than `dist` mm on the same face: the likely solder shorts"""
    geoms = {}
    for w in wires:
        geoms.setdefault((w["side"], w["net"]), []).append(LineString(w["path"]).buffer(w.get("chan", w["w"]) / 2))
    from shapely.ops import unary_union
    G = {k: unary_union(v) for k, v in geoms.items()}
    for r in records:
        near = set()
        for (side, net), g in G.items():
            if net == r["net"]:
                continue
            for face in set(r["faces"]):
                if face == side and r["_geom"][face].distance(g) < dist:
                    near.add(net)
        r["near_nets"] = sorted(near)
