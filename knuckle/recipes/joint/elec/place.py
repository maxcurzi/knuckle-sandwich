"""Automatic placement on the round carrier: simulated annealing on wire length with hard geometric rules as penalties.

Rules (all measured on the result and re-checked by checks.py and the carrier stage):
  everything inside the rim, clear of the screw keepouts, rear bodies do not overlap each other, rear bodies do not sit on the
  encoder's pin tails, pin pockets keep a wall between them, USB end of the microcontroller points at the rim (never towards -y),
  the USB plug corridor (11 mm wide grip, 6.5 mm high, straight out through the wall) is free of every other body, the
  output encoder lead pads sit towards the output encoder lobe, phase wires stay away from the encoder lines, and nothing
  tall stands over a motor screw head on the front face.

Two cost functions with the same terms: `cost_ref` (shapely, the reference) and `cost` (plain arithmetic on axis-aligned boxes: every
body is a rectangle and every turn is a multiple of 90 degrees, so no polygon library is needed; about 40 times faster). A test keeps
them equal. A pose with another angle falls back to the reference.

Warm start: `run(seed=...)` starts from a stored placement of the same module set (library/templates/*.json, see template.py);
when that placement already satisfies every hard rule on the current layout it is used as it is, so the same input always gives the same result.
"""
from __future__ import annotations
import math, random, time
import numpy as np
from dataclasses import dataclass
from shapely.geometry import Point, LineString, Polygon, box as sbox
from shapely.ops import unary_union

from .parts import part, to_board, body_polygon, WALL_MM, EDGE_MM, TAIL_MM, STANDOFF_MM
from .netlist import ModSpec, NetSpec

BODY_GAP = 1.0            # mm between two bodies on the same face
PAD_WALL = WALL_MM + 0.7  # centre-to-centre pocket spacing beyond the pocket radii: leaves a channel's width of room
# USB-C plug as the mechanics check pushes it onto the socket: 6.65 mm of 8.3 mm wide metal, then an 11 mm wide grip (6.5 mm high)
PLUG_METAL = (0.05, 6.70, 8.3)
PLUG_GRIP = (6.65, 45.0, 11.0)
USB_DOWN_LIMIT = -0.5     # direction y component below which the socket "points at the table" (mechanics warns at -0.6)
HARD_SOFT = ("oenc_lobe", "usb_angle", "usb_depth")      # penalties that steer but never veto a placement


@dataclass
class Pose:
    x: float
    y: float
    theta: float


def _pad_positions(p, pose, side):
    return {k: to_board(q, (pose.x, pose.y), pose.theta, side) for k, q in p.pins.items()}


def usb_geometry(p, pose, side="rear"):
    """tip of the USB socket, unit direction pointing out of the board (board frame)"""
    ox, oy = p.body_off
    tip = to_board((ox, oy + p.size[1] / 2 + p.usb_edge["overhang_mm"]), (pose.x, pose.y), pose.theta, side)
    ctr = to_board((ox, oy + p.size[1] / 2 - 1.0), (pose.x, pose.y), pose.theta, side)
    d = (tip[0] - ctr[0], tip[1] - ctr[1]); n = math.hypot(*d) or 1.0
    return tip, (d[0] / n, d[1] / n)


def corridor_polygons(tip, u):
    """the plug's footprint in plan (two rectangles) as shapely polygons"""
    v = (-u[1], u[0])
    out = []
    for s0, s1, w in (PLUG_METAL, PLUG_GRIP):
        a = (tip[0] + u[0] * s0, tip[1] + u[1] * s0); b = (tip[0] + u[0] * s1, tip[1] + u[1] * s1)
        h = w / 2
        out.append(Polygon([(a[0] + v[0] * h, a[1] + v[1] * h), (b[0] + v[0] * h, b[1] + v[1] * h),
                            (b[0] - v[0] * h, b[1] - v[1] * h), (a[0] - v[0] * h, a[1] - v[1] * h)]))
    return out


def _box_dist(a, b):
    dx = max(0.0, a[0] - b[2], b[0] - a[2]); dy = max(0.0, a[1] - b[3], b[1] - a[3])
    return math.hypot(dx, dy)


def _box_pt(a, x, y):
    dx = max(0.0, a[0] - x, x - a[2]); dy = max(0.0, a[1] - y, y - a[3])
    return math.hypot(dx, dy)


def _ov(a, b):
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def _seg_seg(p, q, r, s):
    """distance between segments pq and rs"""
    def pt(a, b, c):
        dx, dy = b[0] - a[0], b[1] - a[1]; L = dx * dx + dy * dy
        t = 0.0 if L < 1e-12 else max(0.0, min(1.0, ((c[0] - a[0]) * dx + (c[1] - a[1]) * dy) / L))
        return math.hypot(a[0] + t * dx - c[0], a[1] + t * dy - c[1])
    def ccw(a, b, c):
        return (c[1] - a[1]) * (b[0] - a[0]) - (b[1] - a[1]) * (c[0] - a[0])
    if ccw(p, q, r) * ccw(p, q, s) < 0 and ccw(r, s, p) * ccw(r, s, q) < 0:
        return 0.0
    return min(pt(p, q, r), pt(p, q, s), pt(r, s, p), pt(r, s, q))


class Placer:
    def __init__(self, mods: list[ModSpec], nets: list[NetSpec], layout: dict, overrides=None, seed=7, heads=None, head_free_mm=3.4):
        self.mods = {m.key: m for m in mods}
        self.nets = nets
        self.R = layout["board_radius_mm"]
        self.keep = layout["board_keepouts"]
        self.heads = heads or []                           # motor screw heads in front of the carrier: [{"x","y","r"}]
        self.head_free = head_free_mm
        self.exit = tuple(layout["motor_wire_exit"])
        self.lobe = (layout.get("output_encoder") or {}).get("x", 44.0), (layout.get("output_encoder") or {}).get("y", 0.0)
        self.parts = {k: part(m.lib, overrides) for k, m in self.mods.items()}
        self.seed = seed
        self.rng = random.Random(seed)
        self.cache = {}
        self.fixed = {}
        for k, m in self.mods.items():
            if k == "motor":
                a = math.degrees(math.atan2(self.exit[1], self.exit[0]))
                self.fixed[k] = Pose(self.exit[0], self.exit[1], a + 90.0)       # row runs tangentially
            if k == "enc":
                self.fixed[k] = Pose(*layout.get("encoder_axis_mm", (0.0, 0.0)), 0.0)
        self.free = [k for k in self.mods if k not in self.fixed or k == "enc"]
        self.pw = 1.0                                      # weight of the hard-rule penalties (ramped up while annealing)
        self._prep()

    # ---------------------------------------------------------------- tables for the fast cost
    def _prep(self):
        self.keys = list(self.mods)
        self.kidx = {k: i for i, k in enumerate(self.keys)}
        self.rel = {}             # (k, th) -> (pads (n,2), box rel or None)
        self.pin_i = {}
        self.pocket = {}
        for k in self.keys:
            p, m = self.parts[k], self.mods[k]
            names = list(p.pins)
            self.pin_i[k] = {n: i for i, n in enumerate(names)}
            self.pocket[k] = np.array([p.pocket_d(n) for n in names])
            for th in (0, 90, 180, 270):
                pads = np.array([to_board(p.pins[n], (0.0, 0.0), th, m.side) for n in names])
                if p.bodyless:
                    bx = None
                else:
                    b = body_polygon(p, (0.0, 0.0), th, m.side).bounds
                    bx = np.array(b)
                self.rel[(k, th)] = (pads, bx)
        self.net_pins = []
        for net in self.nets:
            ref = [(self.kidx[s.split(".")[0]], self.pin_i[s.split(".")[0]][s.split(".")[1]]) for s in net.pins if s.split(".")[0] in self.kidx]
            wt = 5.0 if net.kind in ("power", "phase", "ground") and net.wire_mm > 0.6 else 1.0
            self.net_pins.append((ref, wt, 0.3 if len(net.pins) >= 5 else 1.0))
        self.pair_idx = [(i, j) for i in range(len(self.keys)) for j in range(i + 1, len(self.keys))]
        self.mst_cache = {}

    def used_pins(self, k):
        return [n for net in self.nets for n in (s.split(".")[1] for s in net.pins if s.split(".")[0] == k)]

    # ---------------------------------------------------------------- reference cost (shapely)
    def geom(self, k, pose):
        key = (k, round(pose.x, 2), round(pose.y, 2), round(pose.theta, 1))
        g = self.cache.get(key)
        if g:
            return g
        m, p = self.mods[k], self.parts[k]
        pads = _pad_positions(p, pose, m.side)
        body = Polygon() if p.bodyless else body_polygon(p, (pose.x, pose.y), pose.theta, m.side)
        names = list(pads)
        # KiCad treats a through-hole pad as plated on every layer, so pockets must keep their spacing across faces as well
        arr = {"all": (np.array([pads[n][0] for n in names]), np.array([pads[n][1] for n in names]), np.array([p.pocket_d(n) for n in names]))} if names else {}
        g = {"body": body, "pads": pads, "arr": arr}
        if len(self.cache) > 200000:
            self.cache.clear()
        self.cache[key] = g
        return g

    def cost_ref(self, poses: dict[str, Pose], detail=False):
        R = self.R
        G = {k: self.geom(k, poses[k]) for k in poses}
        c, parts_cost = 0.0, {}
        wl = 0.0
        for net in self.nets:
            pts = [G[s.split(".")[0]]["pads"][s.split(".")[1]] for s in net.pins if s.split(".")[0] in G]
            if len(pts) < 2:
                continue
            if len(pts) == 2:
                d = math.dist(pts[0], pts[1])
            else:
                xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
                d = (max(xs) - min(xs)) + (max(ys) - min(ys))
            w = 5.0 if net.kind in ("power", "phase", "ground") and net.wire_mm > 0.6 else 1.0
            wl += w * d
        c += wl; parts_cost["wire"] = wl
        segs, owner = [], []
        for ni, net in enumerate(self.nets):
            pts = [G[s.split(".")[0]]["pads"][s.split(".")[1]] for s in net.pins if s.split(".")[0] in G]
            if len(pts) < 2:
                continue
            left = pts[1:]; tree = [pts[0]]
            while left:
                bi, bj, bd = 0, 0, 1e18
                for i, q in enumerate(left):
                    for j, t in enumerate(tree):
                        d = (q[0] - t[0]) ** 2 + (q[1] - t[1]) ** 2
                        if d < bd: bd, bi, bj = d, i, j
                segs.append((tree[bj][0], tree[bj][1], left[bi][0], left[bi][1])); owner.append(ni)
                tree.append(left.pop(bi))
        cross = 0
        if segs:
            S = np.array(segs); O = np.array(owner)
            a = S[:, None, :2]; b = S[:, None, 2:]; c_ = S[None, :, :2]; d_ = S[None, :, 2:]
            def ccw(p, q, r):
                return (r[..., 1] - p[..., 1]) * (q[..., 0] - p[..., 0]) - (q[..., 1] - p[..., 1]) * (r[..., 0] - p[..., 0])
            inter = (ccw(a, c_, d_) * ccw(b, c_, d_) < 0) & (ccw(a, b, c_) * ccw(a, b, d_) < 0)
            inter &= (O[:, None] != O[None, :])
            wt = np.array([0.3 if len(self.nets[o].pins) >= 5 else 1.0 for o in owner])
            cross = float((inter * (wt[:, None] * wt[None, :])).sum() / 2)
        c += 25.0 * cross; parts_cost["crossings"] = round(cross, 1)
        def pp(s):
            mk, pk = s.split("."); return G[mk]["pads"][pk]
        adj = [("cap.P", "driver.VM", 6), ("cap.N", "driver.PGND", 6), ("tvs.K", "driver.VM", 4), ("tvs.A", "driver.PGND", 4), ("buck.VIN", "driver.VM", 1.5)]
        a_cost = sum(w * math.dist(pp(a), pp(b)) for a, b, w in adj if a.split(".")[0] in G and b.split(".")[0] in G)
        c += a_cost; parts_cost["adj"] = a_cost
        if "driver" in G and "motor" in G:
            mc = [G["driver"]["pads"][k] for k in ("M1", "M2", "M3")]
            cxy = (sum(q[0] for q in mc) / 3, sum(q[1] for q in mc) / 3)
            dm = G["motor"]["pads"]["V"]
            c += 60.0 * max(0.0, math.dist(cxy, dm) - math.dist((poses["driver"].x, poses["driver"].y), dm) + 3.0)
        P = 0.0
        pen = {}
        def add(tag, v):
            nonlocal P
            P += v * self.pw; pen[tag] = pen.get(tag, 0.0) + v
        disc = Point(0, 0).buffer(R - 0.3, 64)
        for k, g in G.items():
            p = self.parts[k]
            if not g["body"].is_empty:
                out = g["body"].difference(disc)
                add('rim_body', 40 * out.area + (500 if out.area > 1e-6 else 0))
            for n, q in g["pads"].items():
                r = math.hypot(*q) + p.pocket_d(n) / 2
                if r > R - EDGE_MM:
                    add('rim_pad', 200 * (r - (R - EDGE_MM)) + 50)
            for ko in self.keep:
                rk = ko["r"] + 0.5
                d = g["body"].distance(Point(ko["x"], ko["y"])) if not g["body"].is_empty else 1e9
                for n, q in g["pads"].items():
                    d = min(d, math.hypot(q[0] - ko["x"], q[1] - ko["y"]) - p.pocket_d(n) / 2)
                if d < rk:
                    add('screw_keepout', 300 * (rk - d) + 100)
        keys = list(G)
        for i in range(len(keys)):
            for j in range(i + 1, len(keys)):
                a, b = keys[i], keys[j]
                ma, mb = self.mods[a], self.mods[b]
                ga, gb = G[a], G[b]
                if ma.side == mb.side and not ga["body"].is_empty and not gb["body"].is_empty:
                    if ga["body"].distance(gb["body"]) < BODY_GAP:
                        ov = ga["body"].buffer(BODY_GAP / 2).intersection(gb["body"].buffer(BODY_GAP / 2)).area
                        add('body_overlap', 300 + 100 * ov)
                for (x, y) in ((a, b), (b, a)):
                    mx, my = self.mods[x], self.mods[y]
                    if mx.side != my.side and not self.parts[x].bodyless and not G[y]["body"].is_empty and not self.parts[y].bodyless:
                        if TAIL_MM > self.parts[y].standoff - 0.3:
                            for n, q in G[x]["pads"].items():
                                if G[y]["body"].distance(Point(q)) < self.parts[x].pocket_d(n) / 2 + 0.5:
                                    add('tail_under_body', 400)
                A = ga["arr"].get("all"); B = gb["arr"].get("all")
                if A is None or B is None: continue
                d = np.hypot(A[0][:, None] - B[0][None, :], A[1][:, None] - B[1][None, :])
                short = (A[2][:, None] + B[2][None, :]) / 2 + PAD_WALL - d
                if (short > 0).any():
                    add('pocket_spacing', float((200 * short[short > 0] + 50).sum()))
        if "mcu" in G:
            pm = self.parts["mcu"]; pose = poses["mcu"]
            c0 = to_board((0, 0), (pose.x, pose.y), pose.theta, "rear")
            tip, u = usb_geometry(pm, pose)
            v = (tip[0] - c0[0], tip[1] - c0[1]); rad = (c0[0], c0[1])
            nv, nr = math.hypot(*v), math.hypot(*rad)
            ang = math.degrees(math.acos(max(-1, min(1, (v[0] * rad[0] + v[1] * rad[1]) / (nv * nr + 1e-9)))))
            add('usb_angle', 25 * max(0.0, ang - 30.0))
            if math.hypot(*tip) > R - 0.3:
                add('usb_rim', 300)
            parts_cost["usb_angle"] = ang
            if u[1] < USB_DOWN_LIMIT:
                add('usb_dir', 500 + 200 * (USB_DOWN_LIMIT - u[1]))
            for pg in corridor_polygons(tip, u):
                for k, g in G.items():
                    if k == "mcu" or self.mods[k].side != "rear" or g["body"].is_empty:
                        continue
                    a = pg.intersection(g["body"]).area
                    if a > 1e-6:
                        add('usb_corridor', 300 + 40 * a)
                for ko in self.keep:
                    dd = pg.distance(Point(ko["x"], ko["y"]))
                    if dd < ko["r"]:
                        add('usb_corridor', 300 + 100 * (ko["r"] - dd))
        for k, rmin in (("xt30", 24.0), ("canout", 24.0)):
            if k in G:
                add('connector_radius', 10 * max(0.0, rmin - math.hypot(poses[k].x, poses[k].y)))
        if "oenc" in G:
            ro = math.hypot(poses["oenc"].x, poses["oenc"].y)
            ao = abs((math.degrees(math.atan2(poses["oenc"].y, poses["oenc"].x) - math.atan2(self.lobe[1], self.lobe[0])) + 180) % 360 - 180)
            add('oenc_lobe', 30 * max(0.0, (R - 12) - ro) + 6 * max(0.0, ao - 45))
        if all(k in G for k in ("driver", "enc", "mcu", "motor")):
            ph = LineString([G["driver"]["pads"]["M2"], G["motor"]["pads"]["V"]])
            dmin = min(ph.distance(LineString([G["enc"]["pads"][e], G["mcu"]["pads"][m]])) for e, m in (("Z", "D2"), ("B", "D6"), ("A", "D7")))
            add('phase_enc', 40 * max(0.0, 8.0 - dmin))
            parts_cost["phase_enc_dist"] = dmin
        for k, g in G.items():                                  # nothing tall in front of a motor screw head
            m, p = self.mods[k], self.parts[k]
            if m.side == "front" and not g["body"].is_empty and k != "enc_never":
                top = (self.enc_standoff if k == "enc" else p.standoff) + p.height
                if top > self.head_free:
                    for h in self.heads:
                        d = g["body"].distance(Point(h["x"], h["y"])) - h["r"]
                        if d < 0.3:
                            add('screw_head', 400 + 100 * (0.3 - d))
        c += P
        parts_cost["penalty"] = P; parts_cost["pen"] = {k: round(v, 1) for k, v in pen.items()}
        return (c, parts_cost) if detail else c

    enc_standoff = 1.2

    # ---------------------------------------------------------------- fast cost (axis-aligned boxes, one pass of array arithmetic)
    def _tables(self):
        K = self.keys; nm = len(K)
        self.pad_start = np.cumsum([0] + [len(self.pin_i[k]) for k in K])
        npad = int(self.pad_start[-1])
        self.pad_mod = np.concatenate([np.full(len(self.pin_i[k]), i) for i, k in enumerate(K)])
        self.PR = np.concatenate([self.pocket[k] / 2 for k in K])
        self.has_body = np.array([not self.parts[k].bodyless for k in K])
        self.side_rear = np.array([self.mods[k].side == "rear" for k in K])
        mi, mj = np.meshgrid(np.arange(nm), np.arange(nm), indexing="ij")
        self.body_pair = (mi < mj) & (self.side_rear[mi] == self.side_rear[mj]) & self.has_body[mi] & self.has_body[mj]
        self.pad_pair = self.pad_mod[:, None] < self.pad_mod[None, :]
        self.pad_need = self.PR[:, None] + self.PR[None, :] + PAD_WALL
        self.tail_pairs = [(i, j) for i in range(nm) for j in range(nm) if i != j and self.side_rear[i] != self.side_rear[j] and self.has_body[i] and self.has_body[j]
                           and TAIL_MM > self.parts[K[j]].standoff - 0.3]
        self.ko = np.array([(ko["x"], ko["y"], ko["r"] + 0.5) for ko in self.keep]) if self.keep else np.zeros((0, 3))
        self.net_mods = []
        for ni, (ref, wt, cw) in enumerate(self.net_pins):
            self.net_mods.append(sorted({i for i, _ in ref}))
        multi = [(ni, ref, wt) for ni, (ref, wt, cw) in enumerate(self.net_pins) if len(ref) > 2]
        two = [(ni, ref, wt) for ni, (ref, wt, cw) in enumerate(self.net_pins) if len(ref) == 2]
        gi = lambda ij: int(self.pad_start[ij[0]] + ij[1])
        self.two_net = [ni for ni, _, _ in two]
        self.two_a = np.array([gi(r[0]) for _, r, _ in two]); self.two_b = np.array([gi(r[1]) for _, r, _ in two]); self.two_w = np.array([w for _, _, w in two])
        self.m_idx = np.array([gi(x) for _, r, _ in multi for x in r], dtype=int)
        self.m_start = np.cumsum([0] + [len(r) for _, r, _ in multi])[:-1].astype(int)
        self.m_w = np.array([w for _, _, w in multi])
        self.m_net = [ni for ni, _, _ in multi]
        self.adj_idx = []
        for a_, b_, w in (("cap.P", "driver.VM", 6), ("cap.N", "driver.PGND", 6), ("tvs.K", "driver.VM", 4), ("tvs.A", "driver.PGND", 4), ("buck.VIN", "driver.VM", 1.5)):
            ma, pa = a_.split("."); mb, pb = b_.split(".")
            if ma in self.kidx and mb in self.kidx:
                self.adj_idx.append((self.kidx[ma], self.kidx[mb], gi((self.kidx[ma], self.pin_i[ma][pa])), gi((self.kidx[mb], self.pin_i[mb][pb])), w))
        self.PXb = np.zeros(npad); self.PYb = np.zeros(npad); self.BXb = np.zeros((nm, 4)); self._pres = np.zeros(nm, bool); self._last = {}

    def _tab(self, k, pose):
        th = pose.theta % 360.0
        ti = int(round(th / 90.0)) % 4
        if abs(th - round(th / 90.0) * 90.0) > 1e-6:
            if not self.parts[k].bodyless:
                return None                                  # a body at an odd angle is not a box: use the reference
            key = (k, round(th, 4))
            r = self.rel.get(key)
            if r is None:
                p, m = self.parts[k], self.mods[k]
                r = (np.array([to_board(p.pins[n], (0.0, 0.0), th, m.side) for n in p.pins]), None)
                self.rel[key] = r
            return r
        return self.rel[(k, ti * 90)]

    def _mst(self, ni, poses):
        key = (ni, tuple((poses[self.keys[i]].x, poses[self.keys[i]].y, poses[self.keys[i]].theta) for i in self.net_mods[ni] if self.keys[i] in poses))
        r = self.mst_cache.get(key)
        if r is None:
            ref = [x for x in self.net_pins[ni][0] if self.keys[x[0]] in poses]
            pts = [tuple(self._pad(poses, i, j)) for i, j in ref]
            left = list(range(1, len(pts))); tree = [0]; r = []
            while left:
                bd, bi, bj = 1e18, 0, 0
                for ii, i in enumerate(left):
                    for j in tree:
                        d = (pts[i][0] - pts[j][0]) ** 2 + (pts[i][1] - pts[j][1]) ** 2
                        if d < bd: bd, bi, bj = d, ii, j
                i = left.pop(bi); r.append((pts[bj][0], pts[bj][1], pts[i][0], pts[i][1])); tree.append(i)
            if len(self.mst_cache) > 200000:
                self.mst_cache.clear()
            self.mst_cache[key] = r
        return r

    def _pad(self, poses, i, j):
        k = self.keys[i]; t = self._tab(k, poses[k])
        return (t[0][j][0] + poses[k].x, t[0][j][1] + poses[k].y)

    def cost(self, poses: dict[str, Pose], detail=False):
        if not hasattr(self, "PXb"):
            self._tables()
        K = self.keys; nm = len(K); R = self.R; pw = self.pw
        PX, PY, BX = self.PXb, self.PYb, self.BXb
        last = self._last
        for i, k in enumerate(K):
            ps = poses.get(k)
            sig = None if ps is None else (ps.x, ps.y, ps.theta)
            if last.get(k, 0) == sig:                        # unchanged since the previous call (the search moves one part at a time)
                continue
            a0, a1 = self.pad_start[i], self.pad_start[i + 1]
            if ps is None:
                PX[a0:a1] = 1e5 * (i + 2); PY[a0:a1] = 1e5 * (i + 2); BX[i] = (1e5 * (i + 2),) * 4
                self._pres[i] = False
            else:
                t = self._tab(k, ps)
                if t is None:
                    last.clear()
                    return self.cost_ref(poses, detail)
                pads, bx = t
                PX[a0:a1] = pads[:, 0] + ps.x; PY[a0:a1] = pads[:, 1] + ps.y
                BX[i] = (1e5 * (i + 2),) * 4 if bx is None else (bx[0] + ps.x, bx[1] + ps.y, bx[2] + ps.x, bx[3] + ps.y)
                self._pres[i] = True
            last[k] = sig
        pres = self._pres
        presp = pres[self.pad_mod]
        c = 0.0
        # wire length
        if len(self.two_a):
            ok = presp[self.two_a] & presp[self.two_b]
            c += float((self.two_w * ok * np.hypot(PX[self.two_a] - PX[self.two_b], PY[self.two_a] - PY[self.two_b])).sum())
        if len(self.m_idx):
            pm = presp[self.m_idx]; xs = PX[self.m_idx]; ys = PY[self.m_idx]
            cnt = np.add.reduceat(pm.astype(int), self.m_start)
            hp = (np.maximum.reduceat(np.where(pm, xs, -1e9), self.m_start) - np.minimum.reduceat(np.where(pm, xs, 1e9), self.m_start)
                  + np.maximum.reduceat(np.where(pm, ys, -1e9), self.m_start) - np.minimum.reduceat(np.where(pm, ys, 1e9), self.m_start))
            c += float((self.m_w * (cnt >= 2) * np.where(cnt >= 2, hp, 0.0)).sum())
        # crossings of the ratsnest: a 2-pin net is one segment, the bigger nets use their (cached) spanning tree
        segs, own, wts = [], [], []
        if len(self.two_a):
            ok = presp[self.two_a] & presp[self.two_b]
            for t_, (ga, gb) in enumerate(zip(self.two_a, self.two_b)):
                if ok[t_]:
                    segs.append((PX[ga], PY[ga], PX[gb], PY[gb])); own.append(self.two_net[t_]); wts.append(1.0)
        for ni in self.m_net:
            if sum(1 for x in self.net_pins[ni][0] if K[x[0]] in poses) >= 2:
                for sgm in self._mst(ni, poses):
                    segs.append(sgm); own.append(ni); wts.append(self.net_pins[ni][2])
        cross = 0.0
        if segs:
            S = np.array(segs); O = np.array(own); W = np.array(wts)
            a = S[:, None, :2]; b = S[:, None, 2:]; c_ = S[None, :, :2]; d_ = S[None, :, 2:]
            def ccw(p, q, r):
                return (r[..., 1] - p[..., 1]) * (q[..., 0] - p[..., 0]) - (q[..., 1] - p[..., 1]) * (r[..., 0] - p[..., 0])
            inter = (ccw(a, c_, d_) * ccw(b, c_, d_) < 0) & (ccw(a, b, c_) * ccw(a, b, d_) < 0) & (O[:, None] != O[None, :])
            cross = float((inter * (W[:, None] * W[None, :])).sum() / 2)
        c += 25.0 * cross
        for ia, ib, ga, gb, w in self.adj_idx:
            if pres[ia] and pres[ib]:
                c += w * math.hypot(PX[ga] - PX[gb], PY[ga] - PY[gb])
        if pres[self.kidx.get("driver", 0)] and "driver" in self.kidx and "motor" in self.kidx and pres[self.kidx["motor"]]:
            di = self.kidx["driver"]; ix = self.pin_i["driver"]; s0 = int(self.pad_start[di])
            g = [s0 + ix[n] for n in ("M1", "M2", "M3")]
            cx, cy = float(PX[g].mean()), float(PY[g].mean())
            mg = int(self.pad_start[self.kidx["motor"]]) + self.pin_i["motor"]["V"]
            c += 60.0 * max(0.0, math.hypot(cx - PX[mg], cy - PY[mg]) - math.hypot(poses["driver"].x - PX[mg], poses["driver"].y - PY[mg]) + 3.0)
        # ---- hard rules
        pen = {}; Pt = 0.0
        def add(tag, v):
            nonlocal Pt
            Pt += v; pen[tag] = pen.get(tag, 0.0) + v
        Rb = R - 0.3
        # rim: bodies
        bodyp = pres & self.has_body
        if bodyp.any():
            cx = np.stack([BX[:, 0], BX[:, 0], BX[:, 2], BX[:, 2]], 1); cy = np.stack([BX[:, 1], BX[:, 3], BX[:, 1], BX[:, 3]], 1)
            far = np.hypot(cx, cy).max(1)
            for i in np.nonzero(bodyp & (far > Rb))[0]:
                xs = np.linspace(BX[i, 0], BX[i, 2], 14); ys = np.linspace(BX[i, 1], BX[i, 3], 14)
                X, Y = np.meshgrid(xs, ys)
                area = float(((X * X + Y * Y) > Rb * Rb).mean()) * (BX[i, 2] - BX[i, 0]) * (BX[i, 3] - BX[i, 1])
                add('rim_body', 40 * area + 500)
        rp = np.hypot(PX, PY) + self.PR - (R - EDGE_MM)
        m_ = presp & (rp > 0)
        if m_.any():
            add('rim_pad', float((200 * rp[m_] + 50).sum()))
        for kx, ky, rk in self.ko:
            dpad = np.hypot(PX - kx, PY - ky) - self.PR
            dpad = np.where(presp, dpad, 1e9)
            dmod = np.minimum.reduceat(dpad, self.pad_start[:-1])
            dx = np.maximum(0.0, np.maximum(BX[:, 0] - kx, kx - BX[:, 2])); dy = np.maximum(0.0, np.maximum(BX[:, 1] - ky, ky - BX[:, 3]))
            dmod = np.minimum(dmod, np.where(bodyp, np.hypot(dx, dy), 1e9))
            v = pres & (dmod < rk)
            if v.any():
                add('screw_keepout', float((300 * (rk - dmod[v]) + 100).sum()))
        # bodies on one face
        dx = np.maximum(0.0, np.maximum(BX[:, None, 0] - BX[None, :, 2], BX[None, :, 0] - BX[:, None, 2]))
        dy = np.maximum(0.0, np.maximum(BX[:, None, 1] - BX[None, :, 3], BX[None, :, 1] - BX[:, None, 3]))
        near = self.body_pair & (np.hypot(dx, dy) < BODY_GAP) & pres[:, None] & pres[None, :]
        if near.any():
            h = BODY_GAP / 2
            ox = np.maximum(0.0, np.minimum(BX[:, None, 2], BX[None, :, 2]) + h - np.maximum(BX[:, None, 0], BX[None, :, 0]) + h)
            oy = np.maximum(0.0, np.minimum(BX[:, None, 3], BX[None, :, 3]) + h - np.maximum(BX[:, None, 1], BX[None, :, 1]) + h)
            add('body_overlap', float((300 + 100 * ox[near] * oy[near]).sum()))
        for i, j in self.tail_pairs:
            if pres[i] and pres[j]:
                sl = slice(self.pad_start[i], self.pad_start[i + 1])
                dxx = np.maximum(0.0, np.maximum(BX[j, 0] - PX[sl], PX[sl] - BX[j, 2])); dyy = np.maximum(0.0, np.maximum(BX[j, 1] - PY[sl], PY[sl] - BX[j, 3]))
                add('tail_under_body', 400 * int((np.hypot(dxx, dyy) < self.PR[sl] + 0.5).sum()))
        d = np.hypot(PX[:, None] - PX[None, :], PY[:, None] - PY[None, :])
        short = self.pad_need - d
        m_ = self.pad_pair & (short > 0) & presp[:, None] & presp[None, :]
        if m_.any():
            add('pocket_spacing', float((200 * short[m_] + 50).sum()))
        if pres[self.kidx.get("mcu", 0)] and "mcu" in self.kidx:
            pm_ = self.parts["mcu"]; pose = poses["mcu"]
            c0 = to_board((0, 0), (pose.x, pose.y), pose.theta, "rear")
            tip, u = usb_geometry(pm_, pose)
            v = (tip[0] - c0[0], tip[1] - c0[1]); nv, nr = math.hypot(*v), math.hypot(*c0)
            ang = math.degrees(math.acos(max(-1, min(1, (v[0] * c0[0] + v[1] * c0[1]) / (nv * nr + 1e-9)))))
            add('usb_angle', 25 * max(0.0, ang - 30.0))
            if math.hypot(*tip) > R - 0.3:
                add('usb_rim', 300)
            if u[1] < USB_DOWN_LIMIT:
                add('usb_dir', 500 + 200 * (USB_DOWN_LIMIT - u[1]))
            vv = (-u[1], u[0]); mi = self.kidx["mcu"]
            others = pres & self.side_rear & self.has_body
            others[mi] = False
            for s0, s1, w in (PLUG_METAL, PLUG_GRIP):
                xs = [tip[0] + u[0] * s + vv[0] * sg * w / 2 for s in (s0, s1) for sg in (1, -1)]
                ys = [tip[1] + u[1] * s + vv[1] * sg * w / 2 for s in (s0, s1) for sg in (1, -1)]
                cb = (min(xs), min(ys), max(xs), max(ys))
                if others.any():
                    ovx = np.maximum(0.0, np.minimum(cb[2], BX[:, 2]) - np.maximum(cb[0], BX[:, 0])); ovy = np.maximum(0.0, np.minimum(cb[3], BX[:, 3]) - np.maximum(cb[1], BX[:, 1]))
                    ar = ovx * ovy
                    hit = others & (ar > 1e-6)
                    if hit.any():
                        add('usb_corridor', float((300 + 40 * ar[hit]).sum()))
                for kx, ky, rk in self.ko:
                    ddx = max(0.0, cb[0] - kx, kx - cb[2]); ddy = max(0.0, cb[1] - ky, ky - cb[3])
                    dd = math.hypot(ddx, ddy)
                    if dd < rk - 0.5:
                        add('usb_corridor', 300 + 100 * (rk - 0.5 - dd))
        for k, rmin in (("xt30", 24.0), ("canout", 24.0)):
            if k in poses:
                add('connector_radius', 10 * max(0.0, rmin - math.hypot(poses[k].x, poses[k].y)))
        if "oenc" in poses:
            ro = math.hypot(poses["oenc"].x, poses["oenc"].y)
            ao = abs((math.degrees(math.atan2(poses["oenc"].y, poses["oenc"].x) - math.atan2(self.lobe[1], self.lobe[0])) + 180) % 360 - 180)
            add('oenc_lobe', 30 * max(0.0, (R - 12) - ro) + 6 * max(0.0, ao - 45))
        if all(k in poses for k in ("driver", "enc", "mcu", "motor")):
            pin = lambda mk, pk: (float(PX[self.pad_start[self.kidx[mk]] + self.pin_i[mk][pk]]), float(PY[self.pad_start[self.kidx[mk]] + self.pin_i[mk][pk]]))
            p1, p2 = pin("driver", "M2"), pin("motor", "V")
            dmin = min(_seg_seg(p1, p2, pin("enc", e), pin("mcu", m)) for e, m in (("Z", "D2"), ("B", "D6"), ("A", "D7")))
            add('phase_enc', 40 * max(0.0, 8.0 - dmin))
            self._last_phase_enc = dmin
        if self.heads:
            for i, k in enumerate(K):
                m, p = self.mods[k], self.parts[k]
                if m.side == "front" and bodyp[i]:
                    top = (self.enc_standoff if k == "enc" else p.standoff) + p.height
                    if top > self.head_free:
                        for h in self.heads:
                            dd = _box_pt(BX[i], h["x"], h["y"]) - h["r"]
                            if dd < 0.3:
                                add('screw_head', 400 + 100 * (0.3 - dd))
        total = c + Pt * pw
        if not detail:
            return total
        return total, {"wire": c, "crossings": round(cross, 1), "penalty": Pt * pw, "pen": {k: round(v, 1) for k, v in pen.items()}}

    # ---------------------------------------------------------------- search
    def initial(self):
        poses = {}
        for k in self.mods:
            if k in self.fixed:
                poses[k] = Pose(self.fixed[k].x, self.fixed[k].y, self.fixed[k].theta)
                continue
            poses[k] = Pose(self.rng.uniform(-25, 25), self.rng.uniform(-25, 25), self.rng.choice([0, 90, 180, 270]))
        return poses

    def greedy(self, log=lambda m: None, n_scale=0.3):
        """Constructive seed: driver on the ray to the motor wire exit with its motor-pin edge facing it, then each part
        by sampling poses around an anchor and keeping the cheapest feasible one."""
        rng = self.rng
        ang = math.atan2(self.exit[1], self.exit[0])
        poses = {k: Pose(v.x, v.y, v.theta) for k, v in self.fixed.items()}
        poses["enc"] = Pose(0.0, 0.0, 0.0)

        def best_of(k, anchor, sigma, n=500, thetas=None):
            thetas = thetas or [0.0, 90.0, 180.0, 270.0]
            bestc, bestp = 1e18, None
            for _ in range(max(40, int(n * n_scale))):
                th = rng.choice(thetas)
                x = rng.gauss(anchor[0], sigma); y = rng.gauss(anchor[1], sigma)
                poses[k] = Pose(round(x, 2), round(y, 2), th)
                c = self.cost(poses)
                if c < bestc:
                    bestc, bestp = c, poses[k]
            poses[k] = bestp
            return bestc

        R = self.R
        rad = lambda a, r: (r * math.cos(a), r * math.sin(a))
        best_of("driver", rad(ang, 17.0), 4.0, n=900)
        dpose = poses["driver"]
        pm = self.parts["driver"]
        vm = to_board(pm.pins["VM"], (dpose.x, dpose.y), dpose.theta, "rear")
        gnd = to_board(pm.pins["PGND"], (dpose.x, dpose.y), dpose.theta, "rear")
        mid = ((vm[0] + gnd[0]) / 2, (vm[1] + gnd[1]) / 2)
        out = math.atan2(mid[1], mid[0])
        for k, anchor, sg in (("cap", mid, 7.0), ("tvs", mid, 6.0), ("xt30", rad(out, R - 10), 7.0), ("buck", mid, 9.0),
                              ("mcu", rad(ang + math.pi, 22.0), 8.0), ("d5v", mid, 12.0), ("can", rad(ang + math.pi * 0.5, 22.0), 10.0),
                              ("canout", rad(ang - math.pi * 0.5, R - 10), 8.0), ("oenc", self.lobe_anchor(), 6.0)):
            if k in self.mods:
                c = best_of(k, anchor, sg, n=500 if k not in ("mcu",) else 900)
                log(f"seed {k}: cost {c:.0f}")
        return poses

    def lobe_anchor(self):
        a = math.atan2(self.lobe[1], self.lobe[0])
        return (math.cos(a) * (self.R - 8), math.sin(a) * (self.R - 8))

    def anneal(self, poses, iters, T0, repair=2500, log=lambda m: None):
        free = [k for k in self.mods if not (k in self.fixed and k != "enc")]
        cur = self.cost(poses); best = {k: Pose(v.x, v.y, v.theta) for k, v in poses.items()}; bestc = cur
        for it in range(iters):
            T = T0 * (1 - it / iters) ** 2 + 0.01
            npw = 0.4 + 3.6 * it / iters
            if abs(npw - self.pw) > 0.05:                  # penalties get heavier as the search cools: explore first, then obey the rules
                self.pw = npw; cur = self.cost(poses); bestc = 1e18
            k = self.rng.choice(free)
            old = poses[k]
            r = self.rng.random()
            if k == "enc":
                new = Pose(0.0, 0.0, (old.theta + self.rng.choice([90, -90, 180])) % 360)
            elif r < 0.07 and it < 0.8 * iters:                # a jump somewhere else on the disc
                a_, r_ = self.rng.uniform(0, 2 * math.pi), (self.R - 5.0) * math.sqrt(self.rng.random())
                new = Pose(r_ * math.cos(a_), r_ * math.sin(a_), self.rng.choice([0, 90, 180, 270]))
            elif r < 0.7:
                sg = 3.0 * (1 - it / iters) + 0.3
                new = Pose(old.x + self.rng.gauss(0, sg), old.y + self.rng.gauss(0, sg), old.theta)
            else:
                new = Pose(old.x, old.y, (old.theta + self.rng.choice([90, -90, 180])) % 360)
            poses[k] = Pose(round(new.x, 2), round(new.y, 2), new.theta)
            nc = self.cost(poses)
            if nc <= cur or self.rng.random() < math.exp(-(nc - cur) / T):
                cur = nc
                if cur < bestc:
                    bestc = cur; best = {kk: Pose(v.x, v.y, v.theta) for kk, v in poses.items()}
            else:
                poses[k] = old
        self.pw = 6.0                                      # repair: small moves with the rules at full weight
        poses = best; cur = self.cost(poses)
        for it in range(repair):
            k = self.rng.choice(free)
            if k == "enc":
                continue
            old = poses[k]
            poses[k] = Pose(round(old.x + self.rng.gauss(0, 0.8), 2), round(old.y + self.rng.gauss(0, 0.8), 2), old.theta if self.rng.random() < 0.9 else (old.theta + 90) % 360)
            nc = self.cost(poses)
            if nc < cur: cur = nc
            else: poses[k] = old
        self.pw = 1.0
        log(f"anneal: cost {self.cost(poses):.1f}")
        return poses

    def hard(self, poses):
        c, d = self.cost(poses, detail=True)
        return c, d, sum(v for k, v in d["pen"].items() if k not in HARD_SOFT)

    def run(self, iters=4000, restarts=2, repair=1500, max_restarts=8, log=lambda m: None, seed=None):
        """-> (poses, (cost, detail)). `seed`: a stored placement {key: (x, y, theta)} tried first: it is used as it is when it already
        satisfies every hard rule; otherwise it is the starting point of one low-temperature search. Then `restarts` independent
        searches (more, up to `max_restarts`, only while none of them satisfies every hard rule). No clock is involved: the same input gives the same result."""
        t0 = time.time()
        if seed and set(seed) == set(self.mods):
            poses = {k: Pose(*seed[k]) for k in self.mods}
            c, d, hard = self.hard(poses)
            log(f"stored placement: hard penalty {hard:.1f}")
            if hard < 0.5:
                return poses, self.cost_ref(poses, detail=True)
            self.pw = 4.0
            poses = self.anneal(poses, max(400, iters // 6), 0.3, repair=repair, log=log)
            c, d, hard = self.hard(poses)
            if hard < 0.5:
                return poses, self.cost_ref(poses, detail=True)
        best, bestc = None, 1e18
        for rs in range(max_restarts):
            self.rng = random.Random(self.seed * 1000 + rs)
            poses = self.greedy(log=log)
            poses = self.anneal(poses, iters, 1.5, repair=repair, log=log)
            c, d, hard = self.hard(poses)
            c = c + 1e5 * (hard > 0.5)                      # a placement that breaks a hard rule never beats one that does not
            log(f"placement restart {rs}: cost {c:.1f}, hard penalty {hard:.0f}, after {time.time() - t0:.1f}s")
            if c < bestc:
                bestc, best = c, {k: Pose(v.x, v.y, v.theta) for k, v in poses.items()}
            if rs + 1 >= restarts and bestc < 1e5:
                break
        return best, self.cost_ref(best, detail=True)
