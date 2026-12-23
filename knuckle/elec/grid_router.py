"""Own two-face grid router: the second opinion next to Freerouting.

A* on a 0.25 mm grid, 8 neighbours, both faces, per-net wire width, through-holes (vias) only where it pays, pads that exist
on one face only, hole and keepout areas, string-pulled to straight runs. Nets are routed one after the other (widest and
most pins first); when one fails the order is changed and everything is routed again, within a time budget.
Result is plain tracks and vias; kicad-cli judges it exactly like it judges Freerouting's.
"""
from __future__ import annotations
import heapq, math, random, time
import numpy as np
from scipy.ndimage import binary_dilation

G = 0.25
WH = 1.6          # weighted A*: a little greedy, much faster, slightly longer wires


class Router:
    def __init__(self, prob: dict, via_cost_mm=40.0, log=lambda m: None):
        self.p = prob
        self.log = log
        self.R = prob["radius"]
        self.C = prob["clearance"]
        self.edge = prob["edge"]
        self.n = int(2 * self.R / G) + 5
        self.o = -self.R - 2 * G
        idx = (np.arange(self.n) * G + self.o)
        self.X, self.Y = np.meshgrid(idx, idx)               # [i (y), j (x)]
        self.via_cost = via_cost_mm / G
        self.margin = 0.6 * G
        self.nets = {k: v for k, v in prob["nets"].items()}
        self.pads = prob["pads"]
        self.by_net: dict[str, list] = {}
        for pd in self.pads:
            if pd["net"] in self.nets:
                self.by_net.setdefault(pd["net"], []).append(pd)
        self.widths = sorted({v["w"] for v in self.nets.values()})
        self._static = {}
        self._build_static()

    # ------------------------------------------------------------------ painting helpers
    def cell(self, x, y):
        return int(round((y - self.o) / G)), int(round((x - self.o) / G))

    def paint_disc(self, m, x, y, r):
        i, j = self.cell(x, y)
        k = int(r / G) + 2
        i0, i1, j0, j1 = max(i - k, 0), min(i + k + 1, self.n), max(j - k, 0), min(j + k + 1, self.n)
        sub = np.hypot(self.X[i0:i1, j0:j1] - x, self.Y[i0:i1, j0:j1] - y) < r
        m[i0:i1, j0:j1] |= sub

    def paint_seg(self, m, a, b, r):
        L = math.dist(a, b)
        steps = max(1, int(L / (G * 0.8)))
        for q in range(steps + 1):
            t = q / steps
            self.paint_disc(m, a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, r)

    def _build_static(self):
        """per face and wire width: where the CENTRE of a wire may not be because of net-less things"""
        P = self.p
        for l in ("front", "rear"):
            for w in self.widths:
                m = np.hypot(self.X, self.Y) > (self.R - self.edge - w / 2 - self.margin)
                for ko in P["keepouts"]:
                    if l[0].upper() in ko["layers"]:
                        self.paint_disc(m, ko["x"], ko["y"], ko["r"] + w / 2 + self.margin)
                for pd in self.pads:
                    far = pd["layers"] == "both" or (pd["layers"] == "F") == (l == "front")
                    if not far:                           # the hole is open on this face and KiCad counts the barrel as copper here: nobody may come near
                        self.paint_disc(m, pd["x"], pd["y"], pd["size"] / 2 + self.C + w / 2 + self.margin)
                self._static[(l, w)] = m

    def _stamp_pad_masks(self, net, l, w):
        m = np.zeros((self.n, self.n), bool)
        for pd in self.pads:
            if pd["net"] == net:
                continue
            self.paint_disc(m, pd["x"], pd["y"], pd["size"] / 2 + self.C + w / 2 + self.margin)    # a plated hole counts on both faces
        return m

    # ------------------------------------------------------------------ one net
    def _blocked(self, net, stamps):
        w = self.nets[net]["w"]
        blk = {}
        for l in ("front", "rear"):
            m = self._static[(l, w)] | self._stamp_pad_masks(net, l, w)
            for other, st in stamps.items():
                if other != net:
                    sm = st.get((l, w))
                    if sm is not None:
                        m = m | sm
            blk[l] = m
        return blk

    def _route_net(self, net, stamps, tree=None, pads=None):
        info = self.nets[net]; w = info["w"]
        blk = self._blocked(net, stamps)
        layers = ("front", "rear")
        L = {"front": 0, "rear": 1}
        B = np.stack([blk["front"], blk["rear"]])
        k = int(math.ceil((info["via_d"] - w) / 2 / G)) + 1
        viaok = ~(binary_dilation(B[0] | B[1], iterations=k))
        join = tree is not None
        pads = self.by_net[net] if pads is None else pads
        def pcells(pd):
            i, j = self.cell(pd["x"], pd["y"])
            ls = [0, 1] if pd["layers"] == "both" else ([0] if pd["layers"] == "F" else [1])
            return [(l, i, j) for l in ls]
        if not join:
            tree = set(pcells(pads[0]))
        left = list(pads) if join else list(pads[1:])
        segs, vias = [], []
        while left:
            tgt = {}
            for pd in left:
                for c in pcells(pd):
                    tgt[c] = pd
            tarr = np.array([[c[1], c[2]] for c in tgt])
            def h(i, j):
                return float(np.min(np.hypot(tarr[:, 0] - i, tarr[:, 1] - j)))
            g = {}; par = {}
            openq = []
            for s in tree:
                g[s] = 0.0
                heapq.heappush(openq, (WH * h(s[1], s[2]), 0.0, s))
            found = None
            n = self.n
            ii = [s[1] for s in tree] + [c[1] for c in tgt]; jj = [s[2] for s in tree] + [c[2] for c in tgt]
            pad = int(14.0 / G)
            wi0, wi1, wj0, wj1 = min(ii) - pad, max(ii) + pad, min(jj) - pad, max(jj) + pad
            while openq:
                f, gc, s = heapq.heappop(openq)
                if gc > g.get(s, 1e18):
                    continue
                if s in tgt:
                    found = s; break
                l, i, j = s
                Bl = B[l]
                for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                    a, b = i + di, j + dj
                    if a < wi0 or b < wj0 or a >= wi1 or b >= wj1 or a < 0 or b < 0 or a >= n or b >= n or Bl[a, b]:
                        continue
                    c = gc + (1.4142 if di and dj else 1.0)
                    t = (l, a, b)
                    if c < g.get(t, 1e18):
                        g[t] = c; par[t] = s
                        heapq.heappush(openq, (c + WH * h(a, b), c, t))
                if viaok[i, j]:
                    t = (1 - l, i, j); c = gc + self.via_cost
                    if c < g.get(t, 1e18) and not B[1 - l][i, j]:
                        g[t] = c; par[t] = s
                        heapq.heappush(openq, (c + WH * h(i, j), c, t))
            if not found:
                return None
            path = [found]
            while path[-1] in par and path[-1] not in tree:
                path.append(par[path[-1]])
            path.reverse()
            pd = tgt[found]
            left.remove(pd)
            for c in pcells(pd):
                tree.add(c)
            for s in path:
                tree.add(s)
            segs.append(self._pull(path, B, w))
        return segs

    def _pull(self, path, B, w):
        """string-pulling: replace runs on one layer by straight lines when every sample is free"""
        out = [path[0]]
        k = 0
        n = self.n
        while k < len(path) - 1:
            l = path[k][0]
            m = k + 1
            while m + 1 < len(path) and path[m + 1][0] == l:
                m += 1
            best = k + 1
            if path[k + 1][0] != l:
                out.append(path[k + 1]); k += 1; continue
            for e in range(m, k, -1):
                a, b = path[k], path[e]
                ok = True
                st = max(abs(b[1] - a[1]), abs(b[2] - a[2])) * 2
                for q in range(1, st):
                    ti = a[1] + (b[1] - a[1]) * q / st; tj = a[2] + (b[2] - a[2]) * q / st
                    i0, j0 = int(math.floor(ti)), int(math.floor(tj))
                    if B[l][i0, j0] or B[l][min(i0 + 1, n - 1), j0] or B[l][i0, min(j0 + 1, n - 1)] or B[l][min(i0 + 1, n - 1), min(j0 + 1, n - 1)]:
                        ok = False; break
                if ok:
                    best = e; break
            out.append(path[best]); k = best
        return out

    # ------------------------------------------------------------------ all nets
    def _pos(self, s):
        return (self.o + s[2] * G, self.o + s[1] * G)

    def _stamp_of(self, net, segs):
        st = {}
        for l in ("front", "rear"):
            for w in self.widths:
                st[(l, w)] = np.zeros((self.n, self.n), bool)
        wn = self.nets[net]["w"]
        for path in segs:
            pts = [(s[0], *self._pos(s)) for s in path]
            for a, b in zip(pts, pts[1:]):
                if a[0] != b[0]:
                    for l in ("front", "rear"):
                        for w in self.widths:
                            self.paint_disc(st[(l, w)], a[1], a[2], self.nets[net]["via_d"] / 2 + self.C + w / 2 + self.margin)
                    continue
                l = ("front", "rear")[a[0]]
                for w in self.widths:
                    self.paint_seg(st[(l, w)], a[1:], b[1:], wn / 2 + self.C + w / 2 + self.margin)
        return st

    def _victims(self, net, segs, stamps):
        """nets whose copper (with its clearance) the optimistic route of `net` runs through"""
        w = self.nets[net]["w"]
        hit = set()
        for path in segs:
            pts = [(s[0], *self._pos(s)) for s in path]
            for a, b in zip(pts, pts[1:]):
                if a[0] != b[0]:
                    continue
                l = ("front", "rear")[a[0]]
                steps = max(1, int(math.dist(a[1:], b[1:]) / (G * 0.5)))
                for q in range(steps + 1):
                    t = q / steps
                    i, j = self.cell(a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t)
                    for other, st in stamps.items():
                        if other != net and st[(l, w)][i, j]:
                            hit.add(other)
        return hit

    def solve(self, budget_s=150.0, seed=3):
        """sequential routing with rip-up and reroute: a net that cannot get through is routed ignoring the others, the nets it
        crosses are ripped up and queued again (each at most 6 times), then the whole thing restarts with a new order."""
        rng = random.Random(seed)
        order = sorted(self.by_net, key=lambda k: (-self.nets[k]["w"], -len(self.by_net[k])))
        t0 = time.time(); tries = 0
        while time.time() - t0 < budget_s:
            tries += 1
            queue = list(order); routed = {}; stamps = {}; rips = {k: 0 for k in order}
            guard = 0
            while queue and time.time() - t0 < budget_s and guard < 400:
                guard += 1
                net = queue.pop(0)
                segs = self._route_net(net, stamps)
                if segs is None:
                    opt = self._route_net(net, {})
                    if opt is None:
                        self.log(f"grid router: {net} cannot be routed even alone")
                        return {"ok": False, "tries": tries, "seconds": time.time() - t0, "tracks": [], "vias": [], "error": f"{net} unroutable alone"}
                    victims = self._victims(net, opt, stamps)
                    victims = {v for v in victims if rips[v] < 6}
                    if not victims:
                        queue = None; break
                    for v in victims:
                        rips[v] += 1; routed.pop(v, None); stamps.pop(v, None)
                    queue = [q for q in queue if q not in victims]
                    routed[net] = opt; stamps[net] = self._stamp_of(net, opt)
                    queue += sorted(victims, key=lambda k: (-self.nets[k]["w"], -len(self.by_net[k])))
                    continue
                routed[net] = segs; stamps[net] = self._stamp_of(net, segs)
            if queue == [] and len(routed) == len(order):
                return self._emit(routed, tries, time.time() - t0)
            self.log(f"grid router: ordering {tries} did not finish ({len(routed)}/{len(order)} nets)")
            rest = list(order); rng.shuffle(rest)
            order = sorted(rest, key=lambda k: (-self.nets[k]["w"], rng.random()))
        return {"ok": False, "tries": tries, "seconds": time.time() - t0, "tracks": [], "vias": []}

    # ------------------------------------------------------------------ completing another router's board
    def _raw_stamp(self, net, tracks, vias):
        st = {}
        for l in ("front", "rear"):
            for w in self.widths:
                st[(l, w)] = np.zeros((self.n, self.n), bool)
        for t in tracks:
            for w in self.widths:
                self.paint_seg(st[(t["layer"], w)], (t["x1"], t["y1"]), (t["x2"], t["y2"]), t["w"] / 2 + self.C + w / 2 + self.margin)
        for v in vias:
            for l in ("front", "rear"):
                for w in self.widths:
                    self.paint_disc(st[(l, w)], v["x"], v["y"], v["d"] / 2 + self.C + w / 2 + self.margin)
        return st

    def components(self, ex):
        """copper connected components per net: {net: [{"pads": [...], "tracks": [...], "vias": [...]}]}"""
        out = {}
        for net in self.by_net:
            T = [t for t in ex["tracks"] if t["net"] == net]
            V = [v for v in ex["vias"] if v["net"] == net]
            P = self.by_net[net]
            parent = {}
            def find(x):
                parent.setdefault(x, x)
                while parent[x] != x:
                    parent[x] = parent[parent[x]]; x = parent[x]
                return x
            def union(a, b):
                parent[find(a)] = find(b)
            def segdist(t, q):
                ax, ay, bx, by = t["x1"], t["y1"], t["x2"], t["y2"]
                dx, dy = bx - ax, by - ay
                L2 = dx * dx + dy * dy
                u = 0.0 if L2 < 1e-12 else max(0.0, min(1.0, ((q[0] - ax) * dx + (q[1] - ay) * dy) / L2))
                return math.hypot(q[0] - (ax + u * dx), q[1] - (ay + u * dy))
            for i, t in enumerate(T):
                find(("t", i))
                for j in range(i):
                    u = T[j]
                    if u["layer"] != t["layer"]:
                        continue
                    if any(segdist(u, e) < 0.03 for e in ((t["x1"], t["y1"]), (t["x2"], t["y2"]))) or \
                            any(segdist(t, e) < 0.03 for e in ((u["x1"], u["y1"]), (u["x2"], u["y2"]))):
                        union(("t", i), ("t", j))
            for vi, v in enumerate(V):
                find(("v", vi))
                for i, t in enumerate(T):
                    if segdist(t, (v["x"], v["y"])) < 0.05:
                        union(("v", vi), ("t", i))
            for pi, pd in enumerate(P):
                find(("p", pi))
                for i, t in enumerate(T):
                    on = pd["layers"] == "both" or (pd["layers"] == "F") == (t["layer"] == "front")
                    if on and segdist(t, (pd["x"], pd["y"])) < 0.05:
                        union(("p", pi), ("t", i))
            groups = {}
            for key in list(parent):
                groups.setdefault(find(key), []).append(key)
            comps = []
            for g in groups.values():
                comps.append({"pads": [P[k[1]] for k in g if k[0] == "p"], "tracks": [T[k[1]] for k in g if k[0] == "t"], "vias": [V[k[1]] for k in g if k[0] == "v"]})
            out[net] = [c for c in comps if c["pads"]]
        return out

    def _cells_of(self, tracks, vias):
        cells = set()
        for t in tracks:
            l = 0 if t["layer"] == "front" else 1
            L = math.hypot(t["x2"] - t["x1"], t["y2"] - t["y1"])
            steps = max(1, int(L / (G * 0.5)))
            for q in range(steps + 1):
                u = q / steps
                i, j = self.cell(t["x1"] + (t["x2"] - t["x1"]) * u, t["y1"] + (t["y2"] - t["y1"]) * u)
                cells.add((l, i, j))
        for v in vias:
            i, j = self.cell(v["x"], v["y"])
            cells.add((0, i, j)); cells.add((1, i, j))
        return cells

    def complete(self, ex, budget_s=60.0):
        """route only what the other router left open: join each stray pad to the main piece of its net, everything else stays"""
        t0 = time.time()
        comps = self.components(ex)
        open_nets = {n: c for n, c in comps.items() if len(c) > 1}
        if not open_nets:
            return {"ok": True, "tracks": [], "vias": [], "tries": 0, "seconds": 0.0, "open_nets": []}
        stamps = {n: self._raw_stamp(n, [t for t in ex["tracks"] if t["net"] == n], [v for v in ex["vias"] if v["net"] == n]) for n in self.nets}
        routed = {}
        for net, cs in sorted(open_nets.items(), key=lambda kv: -self.nets[kv[0]]["w"]):
            cs = sorted(cs, key=lambda c: -len(c["pads"]))
            main, others = cs[0], cs[1:]
            tree = self._cells_of(main["tracks"], main["vias"])
            for pd in main["pads"]:
                i, j = self.cell(pd["x"], pd["y"])
                for l in ([0, 1] if pd["layers"] == "both" else ([0] if pd["layers"] == "F" else [1])):
                    tree.add((l, i, j))
            targets = [pd for c in others for pd in c["pads"]]
            segs = self._route_net(net, stamps, tree=tree, pads=targets)
            if segs is None or time.time() - t0 > budget_s:
                return {"ok": False, "tracks": [], "vias": [], "tries": 1, "seconds": time.time() - t0, "error": f"could not join {net}", "open_nets": sorted(open_nets)}
            routed[net] = segs
            add = self._stamp_of(net, segs)
            for k in stamps[net]:
                stamps[net][k] |= add[k]
        res = self._emit(routed, 1, time.time() - t0)
        # new copper must END exactly on the old copper (a pad centre, a via or a point on an existing track), not 0.1 mm beside it
        pads = [(pd["x"], pd["y"]) for pd in self.pads]
        def snap(pt, layer, net):
            if any(math.dist(pt, q) < 0.02 for q in pads):
                return pt
            best, bd = pt, 0.45
            for v in ex["vias"]:
                if v["net"] == net and math.dist(pt, (v["x"], v["y"])) < bd:
                    best, bd = (v["x"], v["y"]), math.dist(pt, (v["x"], v["y"]))
            for t in ex["tracks"]:
                if t["net"] != net or t["layer"] != layer:
                    continue
                ax, ay, bx, by = t["x1"], t["y1"], t["x2"], t["y2"]
                dx, dy = bx - ax, by - ay
                L2 = dx * dx + dy * dy
                u = 0.0 if L2 < 1e-12 else max(0.0, min(1.0, ((pt[0] - ax) * dx + (pt[1] - ay) * dy) / L2))
                q = (ax + u * dx, ay + u * dy)
                if math.dist(pt, q) < bd:
                    best, bd = q, math.dist(pt, q)
            return best
        newt = res["tracks"]
        ends = {}
        for t in newt:
            for k in (("x1", "y1"), ("x2", "y2")):
                ends[(round(t[k[0]], 4), round(t[k[1]], 4), t["layer"], t["net"])] = None
        for key in list(ends):
            ends[key] = snap((key[0], key[1]), key[2], key[3])
        for t in newt:
            for k in (("x1", "y1"), ("x2", "y2")):
                e = ends[(round(t[k[0]], 4), round(t[k[1]], 4), t["layer"], t["net"])]
                t[k[0]], t[k[1]] = e
        res["open_nets"] = sorted(open_nets)
        return res

    def _emit(self, routed, tries, secs):
        tracks, vias = [], []
        padat = {}
        for pd in self.pads:
            padat[self.cell(pd["x"], pd["y"])] = (pd["x"], pd["y"])
        for net, segs in routed.items():
            info = self.nets[net]
            for path in segs:
                pts = [(("front", "rear")[s[0]], *self._pos(s)) for s in path]
                for e in (0, -1):
                    c = (path[e][1], path[e][2])
                    if c in padat:
                        pts[e] = (pts[e][0], *padat[c])
                k = 0
                while k < len(pts) - 1:
                    a, b = pts[k], pts[k + 1]
                    if a[0] != b[0]:
                        vias.append({"x": a[1], "y": a[2], "drill": info["via_drill"], "d": info["via_d"], "net": net}); k += 1; continue
                    if math.dist(a[1:], b[1:]) > 1e-6:
                        tracks.append({"x1": a[1], "y1": a[2], "x2": b[1], "y2": b[2], "w": info["w"], "layer": a[0], "net": net})
                    k += 1
        return {"ok": True, "tries": tries, "seconds": secs, "tracks": tracks, "vias": vias}
