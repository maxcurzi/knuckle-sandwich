"""Getting printed parts onto the printer: what is hard to print about a mesh, a better way up, plates, 3MF files that slicers open, and real time and grams if a slicer is installed.

    m = Mesh(v, f)                               # closed mesh in mm, as drawn
    look = printability(m, up=(0, 0, 1))         # overhangs, bridges, thin walls, first layer, tiny holes
    better = best_up(m, up=(0, 0, 1))            # another way up that saves support, or None
    write_3mf(path, "plate 1", objects)          # Bambu Studio, OrcaSlicer and PrusaSlicer open it with names and settings per part
    slicer = find_slicer(); slice_plate(slicer, path, "PETG", printer, work)      # seconds, grams, warnings

It never writes G-code and never talks to a printer. G-code that a slicer makes here is read for its time and weight, and deleted.
"""
from __future__ import annotations

import functools
import io
import json
import math
import os
import re
import shutil
import subprocess
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import quoteattr

import numpy as np

OVERHANG_DEG = 45.0                                   # steeper than this from the vertical, and a layer hangs over the one below by more than half a line
THIN_MM = 0.8                                         # two lines of a 0.4 mm nozzle
LIP_MM = 1.0                                          # a ledge this short prints without support, a little rough underneath
BRIDGE_MM = 20.0                                      # a gap this wide is printed across without support
TINY_HOLE_MM = 2.0                                    # smaller holes come out too small or closed
SLENDER = 5.0                                         # height over the narrowest width of the first layer: above it a part gets a brim
MIN_CONTACT_MM2 = 40.0
SUPPORT_FILL = 0.06                                   # share of the space under an overhang that tree support fills: 4 to 8 % in trial slicing

# What Bambu Studio's own presets for the X1C and a 0.4 mm nozzle say, read from its public profiles: nozzle C, textured plate C, mm3/s, density of the preset, shortest layer s
FILAMENT = {
    "PLA": dict(preset="Bambu PLA Basic @BBL X1C", nozzle_c=220, bed_c=55, flow=21.0, layer_s=4, min_speed=20, fan=100),
    "PETG": dict(preset="Bambu PETG Basic @BBL X1C", nozzle_c=255, bed_c=70, flow=15.0, layer_s=12, min_speed=10, fan=40),
    "ASA": dict(preset="Bambu ASA @BBL X1C", nozzle_c=270, bed_c=100, flow=18.0, layer_s=12, min_speed=20, fan=35),
    "PC": dict(preset="Bambu PC @BBL X1C", nozzle_c=280, bed_c=110, flow=18.0, layer_s=12, min_speed=20, fan=40),
    "PAHT-CF": dict(preset="Bambu PAHT-CF @BBL X1C", nozzle_c=290, bed_c=100, flow=8.0, layer_s=2, min_speed=20, fan=30),
    "TPU": dict(preset="Bambu TPU 95A @BBL X1C", nozzle_c=230, bed_c=35, flow=3.6, layer_s=8, min_speed=10, fan=100),
}
OTHER = dict(preset="", nozzle_c=0, bed_c=0, flow=8.0, layer_s=8, min_speed=15, fan=40)
BAMBU_PRINTER = "Bambu Lab X1 Carbon 0.4 nozzle"
BAMBU_PROCESS = "0.20mm Standard @BBL X1C"


class PrintError(ValueError):
    """Something cannot be printed or sliced. The message says what and why."""


def filament(material: str) -> dict:
    return FILAMENT.get(material) or next((v for k, v in FILAMENT.items() if material.upper().startswith(k)), OTHER)


# ------------------------------------------------------------------ mesh
def _manifold(v, f):
    import manifold3d as m3
    return m3.Manifold(m3.Mesh64(vert_properties=np.ascontiguousarray(v, float), tri_verts=np.ascontiguousarray(f).astype(np.uint64)))


class Mesh:
    """A closed triangle mesh in millimetres."""

    def __init__(self, v, f, name: str = "part"):
        import manifold3d as m3
        self.v, self.f, self.name = np.asarray(v, float), np.asarray(f, np.int64), name
        self.solid = _manifold(self.v, self.f)
        if self.solid.status() != m3.Error.NoError or self.solid.is_empty():
            raise PrintError(f"the surface of {name} is not closed, so nothing can be said about its layers")

    @classmethod
    def stl(cls, path, name: str = "") -> "Mesh":
        import trimesh
        from .mesh import weld
        m = trimesh.load(str(path), force="mesh")
        return cls(*weld(np.asarray(m.vertices, float), np.asarray(m.faces, np.int64)), name or Path(path).stem)

    def turned(self, up) -> "Mesh":
        """The same part with `up` pointing up, standing on z = 0, centred in x and y."""
        v = self.v @ rot_up(up).T
        lo, hi = v.min(0), v.max(0)
        return Mesh(v - [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]], self.f, self.name)

    @property
    def size(self) -> np.ndarray:
        return np.ptp(self.v, axis=0)


def rot_up(up) -> np.ndarray:
    """The turn that brings the direction `up` to +z."""
    u = np.asarray(up, float)
    n = np.linalg.norm(u)
    if n < 1e-9:
        raise PrintError("the direction `up` has no length")
    u = u / n
    c = u[2]
    if c > 1 - 1e-12:
        return np.eye(3)
    if c < -1 + 1e-12:
        return np.diag([1.0, -1.0, -1.0])
    k = np.cross(u, [0, 0, 1.0])
    s = np.linalg.norm(k)
    k /= s
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + s * K + (1 - c) * K @ K


# ------------------------------------------------------------------ printability
def _round(cs, r):
    import manifold3d as m3
    return cs.offset(r, m3.JoinType.Round, 2.0, 24)


def _perimeter(cs) -> float:
    return float(sum(np.linalg.norm(p - np.roll(p, 1, 0), axis=1).sum() for p in map(np.asarray, cs.to_polygons())))


def _narrow(points) -> float:
    """The smaller side of the smallest rectangle around some points."""
    from shapely.geometry import MultiPoint
    r = MultiPoint(points).minimum_rotated_rectangle
    if r.geom_type != "Polygon":
        return 0.0
    c = np.array(r.exterior.coords)
    return float(min(np.linalg.norm(c[1] - c[0]), np.linalg.norm(c[2] - c[1])))


def _overhang_faces(m: Mesh) -> float:
    """Area of the faces that lean out further than 45 degrees from the vertical and do not lie on the bed."""
    t = m.v[m.f]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    a = np.linalg.norm(n, axis=1)
    ok = a > 1e-12
    nz = np.where(ok, n[:, 2] / np.where(ok, a, 1), 0)
    down = nz < -math.sin(math.radians(OVERHANG_DEG + 0.8))
    on_bed = (t[:, :, 2].max(1) < 0.02) & (nz < -0.999)
    return float(a[down & ~on_bed].sum() / 2)


def _reach(comp, anchors, top: float) -> float:
    """The furthest a point of `comp` is from the anchors, up to `top`."""
    lo, hi = 0.0, top
    if (comp - _round(anchors, top)).area() > 0.02 * comp.area():
        return math.inf
    for _ in range(7):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if (comp - _round(anchors, mid)).area() > 0.02 * comp.area() else (lo, mid)
    return hi


def _layers(m: Mesh, step: float):
    n = max(1, round(m.size[2] / step))
    return [m.solid.slice(step * (k + 0.5)).simplify(0.01) for k in range(n)]


def _supports(S, step: float, detail: bool = True) -> dict:
    """Walk up through the layers and see what hangs in the air. A layer may lean out 45 degrees over what is held below it, bridge a gap, or stick out by a lip."""
    import manifold3d as m3
    d = step * math.tan(math.radians(OVERHANG_DEG + 0.8)) + 0.01
    held, need, bridges, islands = S[0], {}, [], 0
    for i in range(1, len(S)):
        hang = S[i] - _round(held, d)
        lips = []
        if hang.area() > 0.05:
            for c in hang.decompose():
                if c.area() < 0.3:
                    continue
                if (c - _round(held, d + LIP_MM)).area() < 0.05:
                    lips.append(c)
                    continue
                anchors = held ^ _round(c, d + 1.0)
                if not anchors.is_empty() and (c ^ anchors.hull()).area() > 0.9 * c.area():
                    span = 2 * _reach(c, anchors, 60.0)
                    if span <= BRIDGE_MM:
                        bridges.append((span, i))
                        continue
                islands += bool(anchors.is_empty())
                need.setdefault(i, []).append(c)
        held = S[i]
        for c in lips:
            held = held - c
    area = float(sum(c.area() for cs in need.values() for c in cs))
    vol, on_part, col = 0.0, False, None
    for i in range(max(need, default=0), 0, -1):                                              # down again: the space the support has to fill
        rest = None if col is None else col - S[i - 1]
        on_part = on_part or col is not None and col.area() - rest.area() > 2.0
        for c in need.get(i, []):
            c = c - S[i - 1]
            rest = c if rest is None else rest + c
        if rest is None:
            continue
        col = rest
        vol += col.area() * step
    return dict(support_mm2=area, support_mm3=vol, on_part=on_part, bridge_mm=max((b for b, _ in bridges), default=0.0), bridges=len(bridges), islands=islands)


def _thin(S, step: float) -> dict:
    """Walls thinner than two lines: what disappears when every layer is shrunk and grown again by 0.4 mm. Corners disappear too, so a wall counts only from 3 mm length and 0.8 mm height."""
    r = THIN_MM / 2 - 0.006
    back = max(1, math.ceil(0.8 / step) - 1)
    keep, found = [], []
    for i, s in enumerate(S):
        rest = s - _round(_round(s, -r), r + 0.004)
        big = []
        for c in rest.decompose() if rest.area() > 0.3 else []:
            a, p = c.area(), _perimeter(c)
            w = (p / 2 - math.sqrt(max(p * p / 4 - 4 * a, 0))) / 2                            # width and length of the rectangle with this area and outline
            if a / max(w, 1e-6) > 3.0:
                big.append((c, w, a / max(w, 1e-6)))
        keep.append(big)
        if big and i >= back and keep[i - back]:
            for c, w, long in big:
                if any((c ^ _round(o, 0.4)).area() > 0.2 * c.area() for o, _, _ in keep[i - back]):
                    found.append((w, long, step * (i + 0.5)))
    if not found:
        return dict(thin_mm=None, thin_at_mm=None, thin_long_mm=0.0)
    w, _, z = min(found)
    return dict(thin_mm=round(float(w), 2), thin_at_mm=round(float(z), 1), thin_long_mm=round(float(max(x[1] for x in found)), 1))


def _holes(m: Mesh, S, step: float) -> list[float]:
    """Diameters of round holes under 2 mm, along the three axes of the part as it stands."""
    out = set()

    def scan(layers, h):
        last: list = []
        for s in layers:
            now = []
            for p in map(np.asarray, s.to_polygons()):
                x, y = p[:, 0], p[:, 1]
                a = 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))
                if a < 0:                                                                     # inside outlines run the other way round
                    per = float(np.linalg.norm(p - np.roll(p, 1, 0), axis=1).sum())
                    dia = math.sqrt(-4 * a / math.pi)
                    if dia < TINY_HOLE_MM - 0.02 and 4 * math.pi * -a / per ** 2 > 0.75:
                        c = p.mean(0)
                        now.append((c, dia))
                        if any(np.linalg.norm(c - q) < 0.3 + h for q, _ in last):
                            out.add(round(dia, 1))
            last = now
    scan(S, step)
    for ax in (0, 1):
        R = np.array([[[0, 1.0, 0], [0, 0, 1.0], [1.0, 0, 0]], [[0, 0, 1.0], [1.0, 0, 0], [0, 1.0, 0]]][ax])                # look along x, then along y
        q = m.v @ R.T
        q = q - q.min(0)
        h = max(0.35, float(np.ptp(q[:, 2])) / 160)
        k = _manifold(q, m.f)
        scan([k.slice(h * (j + 0.5)) for j in range(int(np.ptp(q[:, 2]) / h))], h)
    return sorted(out)


def printability(m: Mesh, up=(0, 0, 1), layer_mm: float = 0.2) -> dict:
    """What is hard to print about a part that stands with `up` pointing up. Millimetres.

    overhang_mm2   faces that lean out further than 45 degrees, not counting the one on the bed
    support_mm2    the part of them that hangs in the air: no lip under 1 mm, no bridge under 20 mm. support_cm3 is the space under it; support_on_part: some support has to stand on the part
    bridge_mm      longest gap that is printed across; islands: spots where a layer starts in mid-air
    contact_mm2    first layer; stands_on_mm the narrowest width of it; slender = height over that; tip_deg how far it can lean before it falls (negative: falls over by itself)
    thin_mm        thinnest wall under 0.8 mm that is at least 3 mm long, at height thin_at_mm; None if there is none
    tiny_holes_mm  round holes under 2 mm
    layers         what the estimate of time and grams needs"""
    t = m.turned(up)
    height = float(t.size[2])
    step = max(layer_mm, height / 260)
    S = _layers(t, step)
    first = t.solid.slice(min(layer_mm / 2, height / 4))
    sup = _supports(S, step)
    points = np.vstack([np.asarray(p) for p in first.to_polygons()]) if not first.is_empty() else np.zeros((0, 2))
    stands, tip = 0.0, -90.0
    if len(points) > 2:
        from shapely.geometry import MultiPoint, Point
        from .mesh import mass_props
        stands = _narrow(points)
        hull, com = MultiPoint(points).convex_hull, mass_props(t.v, t.f)[2]
        if hull.geom_type == "Polygon":
            c = Point(com[0], com[1])
            d = hull.exterior.distance(c) * (1 if hull.contains(c) else -1)
            tip = math.degrees(math.atan2(d, max(com[2], 1e-6)))
    out = dict(up=[round(float(x), 6) for x in np.asarray(up, float) / np.linalg.norm(up)], size_mm=[round(float(x), 2) for x in t.size], height_mm=round(height, 2),
               overhang_mm2=round(_overhang_faces(t), 1), support_mm2=round(sup["support_mm2"], 1), support_cm3=round(sup["support_mm3"] / 1000, 2), support_on_part=bool(sup["on_part"]),
               bridge_mm=round(sup["bridge_mm"], 1), islands=int(sup["islands"]), contact_mm2=round(float(first.area()), 1), stands_on_mm=round(stands, 1),
               slender=round(height / max(stands, 0.1), 2), tip_deg=round(tip, 1), **_thin(S, step), tiny_holes_mm=_holes(t, S, step))
    out["layers"] = _layer_table(S, step)
    return out


def _layer_table(S, step: float) -> dict:
    """Per slice: area, length of the outlines, and the area that lies near a top or a bottom and is printed solid."""
    top, bottom, n = max(1, round(1.0 / step)), max(1, round(0.6 / step)), len(S)
    area = [float(s.area()) for s in S]
    edge = [_perimeter(s) for s in S]
    skin = []
    for i, s in enumerate(S):
        if i < bottom or i + top >= n:
            skin.append(area[i])
        else:
            skin.append(max(0.0, area[i] - float((s ^ S[i - bottom] ^ S[i + top]).area())))
    return dict(step=step, area=area, edge=edge, skin=skin, outlines=[int(s.num_contour()) for s in S])


def _ways(m: Mesh) -> list[tuple[float, float, float]]:
    """Ways up worth looking at: the axes of the part, and its largest flat sides on the bed."""
    out = [(0, 0, 1), (0, 0, -1), (1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0)]
    h = m.solid.hull().to_mesh64()
    v, f = np.array(h.vert_properties)[:, :3], np.array(h.tri_verts).astype(np.int64)
    n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    a = np.linalg.norm(n, axis=1)
    n, a = n[a > 1e-9] / a[a > 1e-9][:, None], a[a > 1e-9] / 2
    sides: dict[tuple, float] = {}
    for k, w in zip(map(tuple, np.round(n, 3)), a):
        sides[k] = sides.get(k, 0) + w
    for k, w in sorted(sides.items(), key=lambda x: -x[1])[:6]:
        u = tuple(-x + 0.0 for x in k)
        if w > 0.03 * a.sum() and all(np.dot(u, o) < 0.999 for o in out):
            out.append(u)
    return out


def best_up(m: Mesh, up=(0, 0, 1), bed_mm=(256, 256, 256), look: dict | None = None) -> dict | None:
    """A way up that needs clearly less support than `up` and stands well, or None. The layers then run another way, and with them the strength: it is a suggestion."""
    def judge(u, n=70):
        t = m.turned(u)
        step = max(0.3, float(t.size[2]) / n)
        S = _layers(t, step)
        s = _supports(S, step)
        first = S[0]
        pts = np.vstack([np.asarray(p) for p in first.to_polygons()]) if not first.is_empty() else np.zeros((0, 2))
        w = _narrow(pts) if len(pts) > 2 else 0.0
        fits = sorted(t.size[:2]) <= sorted(bed_mm[:2]) and t.size[2] <= bed_mm[2]
        return dict(up=[round(float(x), 4) for x in u], support_mm2=s["support_mm2"], support_cm3=s["support_mm3"] / 1000, contact_mm2=float(first.area()), slender=float(t.size[2]) / max(w, 0.1), height_mm=float(t.size[2]), fits=fits)
    now = judge(np.asarray(up, float) / np.linalg.norm(up))
    if now["support_mm2"] < 25 and now["fits"]:
        return None
    others = [judge(u) for u in _ways(m) if np.dot(u, np.asarray(up, float) / np.linalg.norm(up)) < 0.999]
    good = [o for o in others if o["fits"] and o["contact_mm2"] >= min(MIN_CONTACT_MM2 * 2, 0.6 * now["contact_mm2"]) and o["slender"] <= max(SLENDER, now["slender"])]
    if not good:
        return None
    b = min(good, key=lambda o: (round(o["support_cm3"], 1), round(o["support_mm2"], -1), -o["contact_mm2"]))
    if now["fits"] and not (b["support_cm3"] < 0.5 * now["support_cm3"] and b["support_mm2"] < 0.6 * now["support_mm2"]):
        return None
    return {k: round(v, 2) if isinstance(v, float) else v for k, v in b.items()} | dict(was_support_mm2=round(now["support_mm2"], 1), was_support_cm3=round(now["support_cm3"], 2), was_fits=now["fits"])


def direction(up) -> str:
    """'the +y side up' for an axis, or the numbers."""
    for i, a in enumerate("xyz"):
        if abs(abs(up[i]) - 1) < 1e-3:
            return f"{'+' if up[i] > 0 else '-'}{a} of the part points up"
    return "up is ({:.2f}, {:.2f}, {:.2f}) of the part".format(*up)


# ------------------------------------------------------------------ settings
@dataclass
class Settings:
    """How one part is printed, in words that every slicer has."""
    walls: int = 3
    infill: float = 15.0                              # percent
    supports: bool = False
    supports_on_part: bool = True                     # False: support stands on the bed only
    brim_mm: float = 0.0
    layer_mm: float = 0.2
    notes: list[str] = field(default_factory=list)

    def bambu(self) -> dict:
        s = {"layer_height": f"{self.layer_mm:g}", "wall_loops": self.walls, "sparse_infill_density": f"{self.infill:g}%", "sparse_infill_pattern": "zig-zag", "enable_support": int(self.supports)}
        if self.supports:
            s |= {"support_type": "tree(auto)", "support_on_build_plate_only": int(not self.supports_on_part)}
        if self.brim_mm:
            s |= {"brim_type": "outer_only", "brim_width": f"{self.brim_mm:g}", "brim_object_gap": "0.1"}
        return s

    def prusa(self) -> dict:
        s = {"layer_height": f"{self.layer_mm:g}", "perimeters": self.walls, "fill_density": f"{self.infill:g}%", "support_material": int(self.supports)}
        if self.supports:
            s |= {"support_material_auto": 1, "support_material_buildplate_only": int(not self.supports_on_part), "support_material_style": "organic", "support_material_contact_distance": "0.2"}
        if self.brim_mm:
            s |= {"brim_type": "outer_only", "brim_width": f"{self.brim_mm:g}", "brim_separation": "0.1"}
        return s


def settings(asked: dict, look: dict, layer_mm: float = 0.2) -> Settings:
    """From what the design asked for (`print` of a part: walls, infill, supports) and what the mesh needs."""
    s = Settings(layer_mm=layer_mm)
    if asked.get("walls"):
        s.walls = int(asked["walls"])
    if asked.get("infill") is not None:
        s.infill = float(min(max(asked["infill"], 0), 100))
    else:                                                                                     # the design reckons its mass and strength as solid when it gives no infill
        s.infill = 100.0
        s.notes.append("Solid, because the design gives no infill and counts its mass and strength as solid.")
    need = look["support_mm2"] >= 15 or look["islands"] > 0
    if asked.get("supports") is None:
        s.supports = need
        if need:
            s.notes.append(f"Support is on: {look['support_mm2']:.0f} mm² hang in the air.")
    else:
        s.supports = bool(asked["supports"])
        if need and not s.supports:
            s.notes.append(f"The design turns support off, and {look['support_mm2']:.0f} mm² hang in the air.")
    s.supports_on_part = bool(look["support_on_part"])
    if look["slender"] > SLENDER or look["contact_mm2"] < MIN_CONTACT_MM2:
        s.brim_mm = 5.0
        s.notes.append("A brim of 5 mm holds it on the bed: " + (f"it is {look['slender']:.0f} times as tall as it is wide at the bottom." if look["slender"] > SLENDER else f"only {look['contact_mm2']:.0f} mm² touch the bed."))
    return s


# ------------------------------------------------------------------ estimate
def estimate(layers: dict, s: Settings, density: float, support_cm3: float = 0.0, material: str = "PETG") -> dict:
    """Grams and seconds per slice from the volume, for when no slicer is installed. {grams, support_g, z, seconds_per_mm}"""
    q, line = filament(material), 0.44
    step, lay = layers["step"], s.layer_mm
    area, edge, skin = (np.array(layers[k]) for k in ("area", "edge", "skin"))
    walls = np.minimum(edge * s.walls * line, area)
    core = np.maximum(area - walls, 0)
    solid = core * np.where(area > 0, np.clip(skin / np.maximum(area, 1e-9), 0, 1), 0)
    fill = (core - solid) * s.infill / 100
    mm3 = float((walls + solid + fill).sum() * step)
    sup = support_cm3 * SUPPORT_FILL if s.supports else 0.0
    brim = edge[0] * s.brim_mm * lay if s.brim_mm else 0.0
    speed = lambda v, w: min(v, q["flow"] / w / lay)                                          # mm/s, as fast as the plastic melts
    first = np.arange(len(area)) < max(1, round(lay / step))
    vo, vi, vs, vf = speed(200, 0.42), speed(300, 0.45), speed(250, 0.42), speed(270, 0.45)
    outer = np.minimum(edge * line, area)
    long = np.maximum(np.sqrt(core), 2.0)                                                     # mm: how far a line of infill runs before it turns round
    rim = (outer / vo * (1 + CORNER * vo / 200) + (walls - outer) / vi * (1 + CORNER * vi / 200)) / line
    lines = (solid / vs * (1 + TURN_MM * (vs / 250) ** 2 / long) + fill / vf * (1 + TURN_MM * (vf / 250) ** 2 / long)) / line
    per_layer = np.where(first, (walls + solid + fill) / line / 90, rim + lines) + LAYER_S + OUTLINE_S * np.array(layers["outlines"])
    if sup:
        per_layer = per_layer + sup * 1000 / (speed(150, 0.42) * 0.42 * lay) * SUPPORT_LOSS / max(len(area) * step / lay, 1)
    path = (walls + solid + fill) / line + sup * 1000 / max(len(area) * step, 1) / line       # mm of plastic line in a layer
    return dict(grams=(mm3 + brim) * density / 1000, support_g=sup * density, z=(np.arange(len(area)) + 0.5) * step, seconds_per_mm=per_layer / lay, path=path)


# How far from full speed a print really is. Fitted to PrusaSlicer 2.7.2 at the X1C's speeds, 13 parts in 4 settings each: time 0.74 to 1.41 of the slicer's (spread 16 %), weight 0.76 to 1.12 (spread 6 %)
CORNER, TURN_MM, LAYER_S, OUTLINE_S, SUPPORT_LOSS = 0.38, 15.4, 0.72, 1.50, 3.23


def plate_seconds(parts: list[dict], layer_mm: float, material: str) -> float:
    """All parts of a plate are printed layer by layer together. A layer that would be over too soon is printed slower, so that it can cool, down to the slowest speed of the plastic."""
    q = filament(material)
    top = max(float(p["z"][-1] + p["z"][0]) for p in parts)
    z = np.arange(layer_mm / 2, top, layer_mm)
    t, path = np.zeros(len(z)), np.zeros(len(z))
    for p in parts:
        here = z <= p["z"][-1] + p["z"][0]
        t += np.interp(z, p["z"], p["seconds_per_mm"]) * here * layer_mm
        path += np.interp(z, p["z"], p["path"]) * here
    return float(np.maximum(t, np.minimum(q["layer_s"], path / q["min_speed"])).sum())


# ------------------------------------------------------------------ plates
def free_corner(printer: dict) -> list[tuple[float, float, float, float]]:
    """Places on the bed that stay empty, (x0, y0, x1, y1) in mm: `keep_free_mm` of the printer in library/workshop.json, or its note, or what Bambu Studio excludes on the X1 and P1."""
    given = printer.get("keep_free_mm")
    if given:
        return [tuple(float(x) for x in b) for b in (given if isinstance(given[0], (list, tuple)) else [given])]
    m = re.search(r"corner of (\d+(?:\.\d+)?) ?x ?(\d+(?:\.\d+)?) mm at the front left", printer.get("note", ""))
    if m:
        return [(0.0, 0.0, float(m[1]), float(m[2]))]
    return [(0.0, 0.0, 18.0, 28.0)] if re.search(r"\b(X1|P1)", printer.get("name", "")) else []


def usable(printer: dict, margin: float = 5.0):
    """The part of the bed where parts may stand, as a polygon."""
    from shapely.geometry import box
    w, d = printer["bed_mm"][:2]
    area = box(margin, margin, w - margin, d - margin)
    for x0, y0, x1, y1 in free_corner(printer):
        area = area.difference(box(x0 - 1, y0 - 1, x1 + 2, y1 + 2))
    return area


def footprint(m: Mesh, s: Settings):
    """What a part (turned, see Mesh.turned) covers on the bed, with its brim and the room support needs."""
    import manifold3d as m3
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    cs = m.solid.project()
    polys = [np.asarray(p) for p in cs.simplify(0.05).to_polygons()]
    shape = Polygon()
    for p in sorted(polys, key=lambda p: -abs(Polygon(p).area)):                              # outer outlines first, then the holes in them
        x, y = p[:, 0], p[:, 1]
        a = np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y)
        shape = shape.union(Polygon(p).buffer(0)) if a > 0 else shape.difference(Polygon(p).buffer(0))
    grow = max(s.brim_mm + 0.5 if s.brim_mm else 0.0, 3.0 if s.supports else 0.0)
    if grow:
        shape = shape.buffer(grow)
    if shape.geom_type != "Polygon":
        shape = unary_union([shape]).convex_hull
    return shape.simplify(0.05)


def lay_out(shapes, printer: dict, gap: float = 5.0) -> list[list]:
    """Parts onto as few plates as it finds, each plate then moved to the middle of the bed. -> [[sheet.Placed]]"""
    from shapely import affinity
    from .sheet import Placed, pack
    area = usable(printer)
    out = []
    for pl in pack(shapes, area, gap):
        x0, y0 = min(p.shape.bounds[0] for p in pl), min(p.shape.bounds[1] for p in pl)
        x1, y1 = max(p.shape.bounds[2] for p in pl), max(p.shape.bounds[3] for p in pl)
        bx, by = printer["bed_mm"][0] / 2 - (x0 + x1) / 2, printer["bed_mm"][1] / 2 - (y0 + y1) / 2
        for share in (1.0, 0.75, 0.5, 0.25, 0.0):                                             # as far towards the middle as the corner that stays free allows
            sx, sy = bx * share, by * share
            if all(area.buffer(1e-6).covers(affinity.translate(p.shape, sx, sy)) for p in pl):
                break
        else:
            sx = sy = 0.0
        out.append([Placed(p.index, p.turn, p.dx + sx, p.dy + sy, affinity.translate(p.shape, sx, sy)) for p in pl])
    return out


# ------------------------------------------------------------------ 3MF
_TYPES = ('<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/><Default Extension="png" ContentType="image/png"/></Types>')
_RELS = ('<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
         '<Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
_FILE_VERSION = "01.09.07.50"                         # older than any Bambu Studio in use, so that none of them says the file is from the future


def clean_name(s: str) -> str:
    """A name that Bambu Studio, file systems and XML all accept."""
    return re.sub(r"\s+", " ", re.sub(r'[<>:/\\|?*"&\x00-\x1f]', " ", s)).strip()[:60] or "part"


def write_3mf(path, title: str, objects: list[dict], project: dict | None = None, png: bytes | None = None) -> None:
    """One plate as 3MF. objects: [{name, v, f (part standing on z = 0 around the origin), turn (degrees), x, y, settings (Settings), material, colour}].

    The settings of each part are written twice, in the words of Bambu Studio and OrcaSlicer and in those of PrusaSlicer; each program reads its own.
    project: the full settings of printer and filament as Bambu Studio's command line writes them. Without them Bambu Studio and OrcaSlicer say that they
    load the geometry only, keep names, places and the settings per part, and use the printer and filament that you have selected."""
    objs, items, bambu, prusa, inst = [], [], [], [], []
    for i, o in enumerate(objects, 1):
        name, s = clean_name(o["name"]), o["settings"]
        x = io.StringIO()
        x.write(f'<object id="{i}" name={quoteattr(name)} type="model"><mesh><vertices>')
        x.write("".join(f'<vertex x="{a:.4f}" y="{b:.4f}" z="{c:.4f}"/>' for a, b, c in np.asarray(o["v"]).tolist()))
        x.write("</vertices><triangles>")
        x.write("".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in np.asarray(o["f"]).tolist()))
        x.write("</triangles></mesh></object>\n")
        objs.append(x.getvalue())
        c, n = math.cos(math.radians(o["turn"])), math.sin(math.radians(o["turn"]))
        items.append(f'<item objectid="{i}" transform="{c:.8f} {n:.8f} 0 {-n:.8f} {c:.8f} 0 0 0 1 {o["x"]:.4f} {o["y"]:.4f} 0" printable="1"/>')
        meta = "".join(f'    <metadata key="{k}" value={quoteattr(str(v))}/>\n' for k, v in {"name": name, "extruder": 1, **s.bambu()}.items())
        bambu.append(f'  <object id="{i}">\n{meta}    <part id="{i}" subtype="normal_part">\n      <metadata key="name" value={quoteattr(name)}/>\n    </part>\n  </object>')
        meta = "".join(f'  <metadata type="object" key="{k}" value={quoteattr(str(v))}/>\n' for k, v in {"name": name, **s.prusa()}.items())
        prusa.append(f' <object id="{i}" instances_count="1">\n{meta}  <volume firstid="0" lastid="{len(o["f"]) - 1}">\n   <metadata type="volume" key="name" value={quoteattr(name)}/>\n   <metadata type="volume" key="volume_type" value="ModelPart"/>\n  </volume>\n </object>')
        inst.append(f'    <model_instance>\n      <metadata key="object_id" value="{i}"/>\n      <metadata key="instance_id" value="0"/>\n      <metadata key="identify_id" value="{1000 + i}"/>\n    </model_instance>')
    title = clean_name(title)
    head = ('<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" '
            f'xmlns:BambuStudio="http://schemas.bambulab.com/package/2021">\n<metadata name="Application">BambuStudio-{_FILE_VERSION}</metadata>\n<metadata name="BambuStudio:3mfVersion">1</metadata>\n'
            f'<metadata name="Title">{title}</metadata>\n')
    model = head + "<resources>\n" + "".join(objs) + "</resources>\n<build>\n" + "\n".join(items) + "\n</build>\n</model>\n"
    plate = f'  <plate>\n    <metadata key="plater_id" value="1"/>\n    <metadata key="plater_name" value={quoteattr(title)}/>\n    <metadata key="locked" value="false"/>\n' + "\n".join(inst) + "\n  </plate>"
    xml = '<?xml version="1.0" encoding="UTF-8"?>\n<config>\n'
    with zipfile.ZipFile(str(path), "w", zipfile.ZIP_DEFLATED) as z:
        def put(name, data):                                                                  # a fixed date: the same plate is the same file
            i = zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0))
            i.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(i, data)
        put("[Content_Types].xml", _TYPES)
        put("_rels/.rels", _RELS)
        put("3D/3dmodel.model", model)
        put("Metadata/model_settings.config", xml + "\n".join(bambu) + "\n" + plate + "\n</config>\n")
        put("Metadata/Slic3r_PE_model.config", xml + "\n".join(prusa) + "\n</config>\n")
        if project:
            put("Metadata/project_settings.config", json.dumps(project, indent=1))
        if png:
            put("Metadata/plate_1.png", png)


# ------------------------------------------------------------------ picture
def picture(objects: list[dict], printer: dict, path=None, size=(720, 520)) -> bytes:
    """The plate from above and in front, on white."""
    from PIL import Image
    from . import look
    from .mesh import light, linear
    w, d = printer["bed_mm"][:2]

    def slab(x0, y0, x1, y1, z0, z1):
        v = np.array([(x, y, z) for z in (z0, z1) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))], float)
        f = np.array([(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)])
        return v, f
    items = [("bed", *slab(0, 0, w, d, -3, -0.05), np.array(linear("#D7D8D2")))]
    for i, b in enumerate(free_corner(printer)):
        items.append((f"free{i}", *slab(*b, -0.05, 0.05), np.array(linear("#B9705F"))))
    for i, o in enumerate(objects):
        v, _, f = light(np.asarray(o["v"], float), np.asarray(o["f"], np.int64), 0.15)
        c, s = math.cos(math.radians(o["turn"])), math.sin(math.radians(o["turn"]))
        v = v @ np.array([[c, s, 0], [-s, c, 0], [0, 0, 1.0]]) + [o["x"], o["y"], 0]
        items.append((f"p{i}", v, f, np.array(linear(o.get("colour") or "#3E7CB1"))))
    im = look.render(items, 20, 48, size=size)
    im[(im == look.PAPER).all(-1)] = 255
    b = io.BytesIO()
    Image.fromarray(im).save(b, "PNG", optimize=True)
    if path:
        Path(path).write_bytes(b.getvalue())
    return b.getvalue()


# ------------------------------------------------------------------ slicers
@dataclass
class Slicer:
    path: str
    kind: str                                         # "prusa", "bambu" or "orca"
    name: str
    version: str
    profiles: str = ""                                # Bambu Studio and OrcaSlicer: folder with their own presets, needed to slice from the command line

    @property
    def title(self) -> str:
        return f"{self.name} {self.version}".strip()


_NAMES = (("bambu", ("bambu-studio", "BambuStudio", "bambu_studio", "bambustudio")), ("orca", ("orca-slicer", "OrcaSlicer", "orcaslicer")),
          ("prusa", ("prusa-slicer", "PrusaSlicer", "prusa-slicer-console", "prusaslicer")))
_APPS = (("bambu", "/Applications/BambuStudio.app/Contents/MacOS/BambuStudio"), ("orca", "/Applications/OrcaSlicer.app/Contents/MacOS/OrcaSlicer"), ("prusa", "/Applications/PrusaSlicer.app/Contents/MacOS/PrusaSlicer"))


@functools.lru_cache(4)
def find_slicer(only: str = "") -> Slicer | None:
    """The slicer of this computer: KNUCKLE_SLICER (a path) first, then Bambu Studio, OrcaSlicer and PrusaSlicer on the PATH. KNUCKLE_SLICER=none turns it off."""
    given = os.environ.get("KNUCKLE_SLICER", "")
    if given.lower() == "none":
        return None
    tries = [("", given)] if given else [(k, shutil.which(n) or "") for k, names in _NAMES for n in names] + [(k, p) for k, p in _APPS]
    for kind, p in tries:
        p = shutil.which(p) or p if p else ""
        if not p or not os.path.exists(p):
            continue
        try:
            r = subprocess.run([p, "--help"], capture_output=True, text=True, errors="replace", timeout=30, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            continue
        said = r.stdout + r.stderr
        kind = kind or next((k for k, w in (("prusa", "PrusaSlicer"), ("orca", "OrcaSlicer"), ("bambu", "BambuStudio")) if w in said), "")
        if not kind or only and kind != only:
            continue
        v = re.search(r"(?:PrusaSlicer|OrcaSlicer|BambuStudio)[- ]v?(\d+(?:\.\d+)+)", said)
        name = {"prusa": "PrusaSlicer", "orca": "OrcaSlicer", "bambu": "Bambu Studio"}[kind]
        return Slicer(p, kind, name, v[1] if v else "", _profiles(p) if kind != "prusa" else "")
    return None


def _profiles(program: str) -> str:
    """The folder profiles/BBL that comes with Bambu Studio or OrcaSlicer."""
    here = Path(os.path.realpath(program)).parent
    tries = [os.environ.get("KNUCKLE_SLICER_PROFILES", ""), here / "resources/profiles", here.parent / "resources/profiles", here.parent / "Resources/profiles",
             *(here.parent / f"share/{n}/profiles" for n in ("BambuStudio", "OrcaSlicer")), *(here.parent / f"share/{n}/resources/profiles" for n in ("BambuStudio", "OrcaSlicer"))]
    for t in tries:
        if t and (Path(t) / "BBL" / "machine").is_dir():
            return str(Path(t) / "BBL")
    return ""


def flat_preset(folder: str, kind: str, name: str) -> dict:
    """One preset of Bambu Studio or OrcaSlicer with everything it inherits, as the command line wants it. kind: machine, process or filament."""
    def read(n):
        p = Path(folder) / kind / f"{n}.json"
        if not p.is_file():
            raise PrintError(f"the slicer has no {kind} preset '{n}'")
        return json.loads(p.read_text())

    def whole(n, depth=0):
        if depth > 12:
            raise PrintError(f"the preset '{name}' inherits in a circle")
        j = read(n)
        base = whole(j["inherits"], depth + 1) if j.get("inherits") else {}
        for extra in j.get("include") or []:                                                  # shared pieces, such as the start G-code of a printer
            base.update({k: v for k, v in read(extra).items() if k not in ("name", "type", "from", "inherits", "instantiation", "setting_id", "include")})
        return base | j
    out = whole(name)
    for k in ("inherits", "include", "instantiation"):
        out.pop(k, None)
    return out | {"name": name, "from": "system"}


def slice_plate(s: Slicer, project: Path, material: str, printer: dict, work: Path, density: float = 1.25, layer_mm: float = 0.2, timeout: float = 900, objects: list[dict] | None = None) -> dict:
    """Slice one plate for its time and weight: {seconds, grams, warning, how}. The G-code is read and deleted."""
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    return _prusa(s, project, material, printer, work, density, layer_mm, timeout) if s.kind == "prusa" else _bambu(s, project, material, printer, work, layer_mm, timeout, objects)


def _run(cmd, cwd, timeout) -> str:
    env = {**os.environ, "HOME": str(cwd)}                                                    # it finds no settings of the person, so the result is the same everywhere
    try:
        r = subprocess.run([str(c) for c in cmd], cwd=cwd, capture_output=True, text=True, errors="replace", timeout=timeout, stdin=subprocess.DEVNULL, env=env)
    except subprocess.TimeoutExpired:
        raise PrintError(f"{Path(str(cmd[0])).name} did not finish in {timeout:.0f} s") from None
    out = r.stdout + r.stderr
    if r.returncode:
        raise PrintError(f"{Path(str(cmd[0])).name} stopped with code {r.returncode}: {out.strip()[-500:]}")
    return out


def _seconds(text: str) -> float:
    return sum(float(n) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[u] for n, u in re.findall(r"(\d+(?:\.\d+)?)\s*([dhms])", text))


def _prusa(s, project, material, printer, work, density, layer_mm, timeout) -> dict:
    """PrusaSlicer does not know the X1C, so it gets its size and the speeds of Bambu's 0.20 mm Standard process. Good for time and weight; the G-code would not start that printer."""
    q = filament(material)
    w, d, h = printer["bed_mm"]
    fast = bool(re.search(r"Bambu|X1|P1|A1|K1|Voron|CORE One", printer.get("name", ""), re.I))
    v = dict(external_perimeter_speed=200, perimeter_speed=300, infill_speed=270, solid_infill_speed=250, top_solid_infill_speed=200, gap_fill_speed=250, travel_speed=500, first_layer_speed=90,
             support_material_speed=150, support_material_interface_speed=80, bridge_speed=50, small_perimeter_speed=200, enable_dynamic_overhang_speeds=1, overhang_speed_0=10, overhang_speed_1=30,
             overhang_speed_2=50, overhang_speed_3=200, default_acceleration=10000, external_perimeter_acceleration=5000, perimeter_acceleration=10000,
             infill_acceleration=10000, solid_infill_acceleration=10000, top_solid_infill_acceleration=2000, first_layer_acceleration=500, travel_acceleration=9000, machine_max_acceleration_extruding=20000,
             machine_max_acceleration_x=20000, machine_max_acceleration_y=20000, machine_max_acceleration_travel=9000, machine_max_feedrate_x=500, machine_max_feedrate_y=500, machine_max_jerk_x=9, machine_max_jerk_y=9) if fast else \
        dict(external_perimeter_speed=50, perimeter_speed=80, infill_speed=100, solid_infill_speed=90, top_solid_infill_speed=50, gap_fill_speed=50, travel_speed=180, first_layer_speed=20, support_material_speed=60,
             bridge_speed=30, default_acceleration=1500, machine_max_acceleration_extruding=2000, machine_max_acceleration_x=2000, machine_max_acceleration_y=2000, machine_max_feedrate_x=200, machine_max_feedrate_y=200)
    cfg = dict(printer_technology="FFF", gcode_flavor="marlin2", machine_limits_usage="time_estimate_only", bed_shape=f"0x0,{w:g}x0,{w:g}x{d:g},0x{d:g}", max_print_height=f"{h:g}",
               nozzle_diameter=f"{printer.get('nozzle_mm', 0.4):g}", filament_diameter="1.75", filament_density=f"{density:g}", filament_type=re.sub(r"[^A-Za-z]", "", material)[:6] or "PETG",
               temperature=q["nozzle_c"] or 240, first_layer_temperature=q["nozzle_c"] or 240, bed_temperature=q["bed_c"] or 70, first_layer_bed_temperature=q["bed_c"] or 70, filament_max_volumetric_speed=f"{q['flow']:g}",
               slowdown_below_layer_time=q["layer_s"], fan_below_layer_time=30, min_print_speed=q["min_speed"], layer_height=f"{layer_mm:g}", first_layer_height="0.2", perimeters=3, fill_density="15%",
               fill_pattern="rectilinear", top_solid_layers=5, bottom_solid_layers=3, top_solid_min_thickness="1", extrusion_width="0.42", external_perimeter_extrusion_width="0.42", perimeter_extrusion_width="0.45",
               infill_extrusion_width="0.45", solid_infill_extrusion_width="0.42", top_infill_extrusion_width="0.42", first_layer_extrusion_width="0.5", skirts=0, retract_length="0.8", retract_speed=30, retract_lift="0.4",
               machine_max_feedrate_e=30, machine_max_feedrate_z=20, machine_max_acceleration_e=5000, machine_max_acceleration_z=500, machine_max_acceleration_retracting=5000, elefant_foot_compensation="0.15", **v)
    (work / "plate.ini").write_text("".join(f"{k} = {x}\n" for k, x in cfg.items()))
    out = work / "plate.gcode"
    said = _run([s.path, "--load", "plate.ini", "--dont-arrange", "--threads", "2", "--export-gcode", "-o", out.name, Path(project).resolve()], work, timeout)
    if not out.is_file():
        raise PrintError(f"PrusaSlicer wrote nothing: {said.strip()[-400:]}")
    text = out.read_text(errors="replace")
    out.unlink()
    t = re.search(r"; estimated printing time \(normal mode\) = (.+)", text)
    g = re.search(r"; total filament used \[g\] = ([\d.]+)", text) or re.search(r"; filament used \[g\] = ([\d.]+)", text)
    if not t or not g:
        raise PrintError("PrusaSlicer's file does not say how long the print takes")
    layers = len(re.findall(r"^;LAYER_CHANGE", text, re.M))
    warn = [x.split("warning:", 1)[-1].strip() for x in said.splitlines() if "warning" in x.lower()]
    return dict(seconds=_seconds(t[1]), grams=float(g[1]), layers=layers, warning=" ".join(dict.fromkeys(warn))[:600], names=re.findall(r"^; printing object (.+?) id:", text, re.M),
                how=f"{s.title} with {'the size and speeds of the ' + printer['name'] if fast else 'ordinary speeds'}")


def _bambu(s, project, material, printer, work, layer_mm, timeout, objects) -> dict:
    """Bambu Studio or OrcaSlicer from the command line, with their own presets for the X1C. The project file is written again with the full settings, so that it opens ready to slice."""
    q = filament(material)
    if not s.profiles:
        raise PrintError(f"{s.name} is there, but not the folder with its presets. Set KNUCKLE_SLICER_PROFILES to resources/profiles of its installation")
    if not q["preset"]:
        raise PrintError(f"{s.name} has no preset here for {material}")
    if not re.search(r"X1C|X1 Carbon", printer.get("name", "")):
        raise PrintError(f"slicing with {s.name} is set up for the X1C only, and the workshop has a {printer.get('name', 'printer without a name')}")
    bed = "Textured PEI Plate"
    m = flat_preset(s.profiles, "machine", BAMBU_PRINTER)
    p = flat_preset(s.profiles, "process", BAMBU_PROCESS) | {"sparse_infill_pattern": "zig-zag", "layer_height": f"{layer_mm:g}"}
    f = flat_preset(s.profiles, "filament", q["preset"])
    for n, x in (("machine", m), ("process", p), ("filament", f)):
        (work / f"{n}.json").write_text(json.dumps(x | {"curr_bed_type": bed} if n == "machine" else x))
    out = work / "out"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    said = _run([s.path, "--load-settings", "machine.json;process.json", "--load-filaments", "filament.json", "--curr-bed-type", bed, "--slice", "0", "--export-3mf", "plate.gcode.3mf", "--outputdir", "out", Path(project).resolve()], work, timeout)
    made = out / "plate.gcode.3mf"
    if not made.is_file():
        raise PrintError(f"{s.name} wrote nothing: {said.strip()[-400:]}")
    with zipfile.ZipFile(made) as z:
        text = z.read("Metadata/plate_1.gcode").decode("utf-8", "replace")
        full = json.loads(z.read("Metadata/project_settings.config")) if "Metadata/project_settings.config" in z.namelist() else None
    made.unlink()
    res = json.loads((out / "result.json").read_text()) if (out / "result.json").is_file() else {}
    plate = (res.get("sliced_plates") or [{}])[0]
    t = re.search(r"total estimated time: (.+)", text)
    g = re.search(r"; total filament weight \[g\] : ([\d.,]+)", text) or re.search(r"; total filament used \[g\] = ([\d.]+)", text)
    seconds = float(plate.get("total_predication") or 0) or (_seconds(t[1]) if t else 0)
    grams = sum(float(x.get("total_used_g") or 0) for x in plate.get("filaments") or []) or (sum(float(x) for x in g[1].split(",") if x) if g else 0)
    if not seconds or not grams:
        raise PrintError(f"{s.name}'s file does not say how long the print takes")
    return dict(seconds=seconds, grams=grams, layers=text.count("; CHANGE_LAYER"), warning=plate.get("warning_message") or "", names=[], project=full, how=f"{s.title}, {BAMBU_PROCESS}")
