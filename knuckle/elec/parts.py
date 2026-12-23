"""Part geometry for the circuit carrier: library modules, built-in parts, and the (mirror-critical) pin transform.

Frames
------
Library frame ("module frame"): x right, y up as seen from the module's COMPONENT side, origin at the board centre.
Board frame: x right, y up as seen from the FRONT of the carrier (the motor side, +z). Joint z axis points to the output.

A module on the FRONT face has its component side towards +z (towards the viewer): board = c + R(theta) p.
A module on the REAR face has its component side towards -z. Its pins are mirrored in x when seen from the front:
    board = c + Mx(R(theta) p),   Mx(x, y) = (-x, y)
where theta is the rotation seen from the component side. Independent proof (3D proper rotation): flip about the module's
y axis (Ry 180 deg: (x, y, z) -> (-x, y, -z)) then spin by -theta about z. Both are checked in tests/test_elec.py, together
with pcbnew's own Flip().

Pads exist on the FAR face only: a module on the rear has its pins coming out of the front face, so its wires lie on the
front face (and vice versa). Body-less pads (motor leads, harness leads) are open on both faces.
"""
from __future__ import annotations
import json, math
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# ------------------------------------------------------------------ manufacturing rules (mm)
WALL_MM = 0.45            # plastic between two channels or a channel and a hole (printed with a 0.4 mm nozzle)
EDGE_MM = 1.2             # channel edge to the carrier rim
PCB_T_MM = 1.6            # module PCB thickness (assumed for every module, flagged)
STANDOFF_MM = 1.2         # module PCB underside to carrier face, lets the iron reach the pins
TAIL_MM = 0.5             # how far a pin sticks out of the far face: cut nearly flush, the joint is made in the pocket
HOLE_COMP_MM = 0.2        # printed holes come out this much too small (library/hardware.json print.hole_undersize_mm)
MIN_DRILL_MM = 1.0


def rot(p, deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return (c * p[0] - s * p[1], s * p[0] + c * p[1])


def to_board(p, c, theta_deg, side):
    """Module-frame point p -> board frame for a module at centre c, rotated theta (seen from its component side)."""
    q = rot(p, theta_deg)
    if side == "rear":
        q = (-q[0], q[1])
    return (c[0] + q[0], c[1] + q[1])


def to_module(b, c, theta_deg, side):
    """Inverse of to_board."""
    q = (b[0] - c[0], b[1] - c[1])
    if side == "rear":
        q = (-q[0], q[1])
    return rot(q, -theta_deg)


def to_board_3d(p, c, theta_deg, side):
    """Same transform done as 3D proper rotations (used as an independent reference in the tests)."""
    import numpy as np
    x, y, z = p[0], p[1], 0.0
    v = np.array([x, y, z])
    if side == "rear":
        ry = np.array([[-1, 0, 0], [0, 1, 0], [0, 0, -1.0]])      # 180 deg about y
        phi = -math.radians(theta_deg)
    else:
        ry = np.eye(3)
        phi = math.radians(theta_deg)
    rz = np.array([[math.cos(phi), -math.sin(phi), 0], [math.sin(phi), math.cos(phi), 0], [0, 0, 1.0]])
    w = rz @ ry @ v
    return (c[0] + float(w[0]), c[1] + float(w[1]))


@dataclass
class PartDef:
    key: str
    name: str
    role: str
    size: tuple[float, float, float]                # body w, l, height above the module PCB underside (mm)
    pins: dict[str, tuple[float, float]]
    hole_d: dict[str, float]                        # per pin: drill in the module PCB
    body_off: tuple[float, float] = (0.0, 0.0)      # body centre relative to the module origin
    body_h_override: float | None = None
    mount_holes: list[tuple[float, float]] = field(default_factory=list)
    mount_d: float = 0.0
    standoff: float = STANDOFF_MM
    bodyless: bool = False                          # open pads on both faces (wire leads only)
    usb_edge: dict | None = None                    # xiao
    back_pads: tuple[str, ...] = ()
    aliases: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    confidence: str = "datasheet"
    size_confidence: str = ""
    builtin: bool = False
    lib: dict = field(default_factory=dict)

    @property
    def height(self):
        return self.body_h_override if self.body_h_override is not None else self.size[2]

    def drill(self, pin):                            # KiCad drill; the carrier adds HOLE_COMP_MM
        return max(self.hole_d.get(pin, 1.0), MIN_DRILL_MM)

    def pocket_d(self, pin):
        return round(max(self.drill(pin) + 0.9, 2.0), 3)

    def label(self, pin):
        return self.aliases.get(pin, pin)


@lru_cache(maxsize=1)
def library() -> dict:
    return json.loads((ROOT / "library" / "modules.json").read_text())


def part(key: str, overrides: dict | None = None) -> PartDef:
    lib = library()
    ov = overrides or {}
    if key == "motor-pads":
        pitch = 3.5
        pins = {"U": (-pitch, 0.0), "V": (0.0, 0.0), "W": (pitch, 0.0)}
        return PartDef(key, "Motor lead pads", "motor_pads", (3 * pitch + 3.0, 3.0, 0.0), pins,
                       {k: 1.8 for k in pins}, bodyless=True, standoff=0.0, builtin=True, confidence="estimate",
                       notes=["Three holes where the motor phase leads are soldered; the lead diameter is a guess (1.8 mm hole): check your motor."])
    if key == "harness-i2c":
        pitch = 2.54
        pins = {"3V3": (-1.5 * pitch, 0.0), "GND": (-0.5 * pitch, 0.0), "SDA": (0.5 * pitch, 0.0), "SCL": (1.5 * pitch, 0.0)}
        return PartDef(key, "Output encoder lead pads", "harness", (4 * pitch, 2.5, 0.0), pins, {k: 1.0 for k in pins},
                       bodyless=True, standoff=0.0, builtin=True, confidence="estimate",
                       notes=["Four holes for the lead that runs out to the output encoder board in its housing lobe."])
    m = lib[key]
    size = tuple(m["size_mm"])
    pins = {k: tuple(v) for k, v in m["pins"].items()}
    base_d = m.get("hole_d_mm", 1.0)
    hole = {k: base_d for k in pins}
    if "power_hole_d_mm" in m:
        for k in ("VM", "PGND"):
            if k in hole:
                hole[k] = m["power_hole_d_mm"]
    pd = PartDef(key, m["name"], m["role"], (size[0], size[1], size[2]), pins, hole,
                 mount_holes=[tuple(h) for h in m.get("mount_holes", [])], mount_d=m.get("mount_hole_d_mm", 0.0),
                 back_pads=tuple(m.get("smd_back_pads", [])), aliases=dict(m.get("aliases", {})),
                 notes=list(m.get("notes", [])), confidence=m.get("confidence", "estimate"),
                 size_confidence=m.get("size_confidence", ""), lib=m, standoff=float(m.get("standoff_mm", STANDOFF_MM)))
    if m["role"] == "mcu":
        pd.usb_edge = dict(m["usb"])
    if m["role"] == "bulk_cap":                      # library: "lay it on its side": 10 dia x 20 long, leads at the end face
        d, ln = size[0], size[2]
        pd.size = (d, ln, d)
        pd.body_off = (0.0, ln / 2 + 0.5)
        pd.notes.append("Footprint derived from the library note 'lay it on its side': 10 mm round x 20 mm long, leads at one end.")
    if m["role"] in ("tvs", "schottky"):             # axial parts: the bent legs take room too, not only the body
        span = max(p[0] for p in pins.values()) - min(p[0] for p in pins.values()) + 1.6
        pd.size = (max(size[0], span), size[1], size[2])
    if m["role"] == "motor_encoder":
        if "enc_size_mm" in ov:                      # parametric: measure me
            w, l = ov["enc_size_mm"]
            pd.size = (float(w), float(l), pd.size[2])
        if "enc_thickness_mm" in ov:
            pd.size = (pd.size[0], pd.size[1], float(ov["enc_thickness_mm"]))
    return pd


def module_outline(p: PartDef, c, theta, side, pocket_wall=0.0):
    """Shapely polygon of the body (board frame) unioned with the pad pockets."""
    from shapely.geometry import box, Point
    from shapely.ops import unary_union
    from shapely import affinity
    w, l, _ = p.size
    ox, oy = p.body_off
    pts = [(ox - w / 2, oy - l / 2), (ox + w / 2, oy - l / 2), (ox + w / 2, oy + l / 2), (ox - w / 2, oy + l / 2)]
    if p.usb_edge:
        ov = p.usb_edge["overhang_mm"]
        pts = [(x, y) for x, y in pts]
        pts = [(ox - w / 2, oy - l / 2), (ox + w / 2, oy - l / 2), (ox + w / 2, oy + l / 2 + ov), (ox - w / 2, oy + l / 2 + ov)]
    body = __import__("shapely.geometry", fromlist=["Polygon"]).Polygon([to_board(q, c, theta, side) for q in pts])
    pads = [Point(to_board(q, c, theta, side)).buffer(p.pocket_d(k) / 2 + pocket_wall) for k, q in p.pins.items()]
    return unary_union([body] + pads), body


def body_polygon(p: PartDef, c, theta, side):
    from shapely.geometry import Polygon
    w, l, _ = p.size
    ox, oy = p.body_off
    ov = p.usb_edge["overhang_mm"] if p.usb_edge else 0.0
    pts = [(ox - w / 2, oy - l / 2), (ox + w / 2, oy - l / 2), (ox + w / 2, oy + l / 2 + ov), (ox - w / 2, oy + l / 2 + ov)]
    return Polygon([to_board(q, c, theta, side) for q in pts])
