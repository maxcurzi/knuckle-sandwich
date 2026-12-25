"""Bought parts used by the mechanics: library data plus the few items that are not in library/hardware.json yet."""
from __future__ import annotations
import json
from knuckle.engine import ROOT


def lib(name):
    return json.loads((ROOT / "library" / f"{name}.json").read_text())


# Items the joint needs that library/hardware.json does not list. Prices are estimates; the BOM stage can read them from mechanics.json "hardware".
EXTRA = {
    "comes-with-motor": dict(name="Motor bell (comes with the motor)", kind="motor", price_gbp=0.0, standard="", confidence="calculated"),
    "heat-ring": dict(name="Aluminium heat ring (cut from sheet, see parts/heat_ring.dxf)", kind="sheet metal", price_gbp=9.0, k_w_mk=130.0, density=2.68, alloy="5754 or 6082, bare or matt black anodised",
                      standard="2 mm sheet", confidence="estimate"),
    "5x20": dict(name="Steel dowel 5 x 20 mm", kind="dowel", d=5.0, len=20, price_gbp=0.45, standard="DIN 6325 or ISO 8734", confidence="estimate"),
    "4x24": dict(name="Steel dowel 4 x 24 mm", kind="dowel", d=4.0, len=24, price_gbp=0.45, standard="DIN 6325", confidence="estimate"),
    "standoff-M3x10-MF": dict(name="Brass hex standoff M3 x 10 mm, male-female, 6 mm stud", kind="standoff", af=5.5, len=10, stud=6, price_gbp=0.20,
                              standard="hex 5.5 mm", confidence="estimate"),
    "4x22": dict(name="Steel dowel 4 x 22 mm", kind="dowel", d=4.0, len=22, price_gbp=0.45, standard="ISO 8734", confidence="estimate"),
    "5x22": dict(name="Steel dowel 5 x 22 mm", kind="dowel", d=5.0, len=22, price_gbp=0.50, standard="ISO 8734", confidence="estimate"),
    "5x24": dict(name="Steel dowel 5 x 24 mm", kind="dowel", d=5.0, len=24, price_gbp=0.50, standard="DIN 6325", confidence="estimate"),
    "5x26": dict(name="Steel dowel 5 x 26 mm", kind="dowel", d=5.0, len=26, price_gbp=0.55, standard="ISO 8734", confidence="estimate"),
    "M3-csk": dict(name="Countersunk screw M3", kind="screw", head_d=5.5, head_h=1.7, key=2.0, price_gbp=0.06, standard="ISO 10642", confidence="estimate"),
}
PIN_LENGTHS = {3.0: (20, 24, 28), 4.0: (18, 20, 22, 24, 26, 28), 5.0: (18, 20, 22, 24, 26, 28)}     # DIN 6325 and ISO 8734 stock lengths
SCREW_LENGTHS = {"M3": (5, 6, 8, 10, 12, 14, 16, 18, 20, 22, 25, 30, 35, 40, 45, 50), "M2": (4, 5, 6, 8, 10, 12)}
KEY = {"M2": 1.5, "M3": 2.5, "M3-csk": 2.0}                       # hex key across flats, mm


def pick_length(size, need_min, need_max):
    """Longest standard screw whose length under the head lies in [need_min, need_max]."""
    ok = [l for l in SCREW_LENGTHS[size] if need_min - 1e-6 <= l <= need_max + 1e-6]
    if not ok:
        raise ValueError(f"no standard {size} screw between {need_min:.1f} and {need_max:.1f} mm")
    return max(ok)


# Shapes read off the maker's drawing that library/motors.json does not carry. (radius, depth below the front face) of the bell.
MOTOR_SHAPE = {
    "mad5010": dict(bell=[(12.0, 0.0), (25.4, 7.1), (28.0, 8.4)], bell_len=20.6, base_t=4.05, base_r=15.8, lug_r=18.5, hub_tap=3.0,
                    source="MAD-5010-EEE-02.jpg, scaled from the drawing (0.04 mm per pixel)", confidence="estimate"),
}


def motor_shape(mid, mech):
    for k, v in MOTOR_SHAPE.items():
        if mid.startswith(k):
            return v
    r, h = mech["od_mm"] / 2, mech["body_h_mm"]
    return dict(bell=[(r, 0.0)], bell_len=round(h * 0.74, 1), base_t=4.0, base_r=(mech["stator_base_od_mm"] or 37) / 2, lug_r=(mech["stator_base_od_mm"] or 37) / 2,
                hub_tap=3.0, source="no shape on file: the bell is taken as a plain cylinder", confidence="unknown")


def bell_drop(shape, r):
    """How far the bell surface lies behind the motor's front face at radius r."""
    p = shape["bell"]
    if r <= p[0][0]:
        return 0.0
    for (r0, d0), (r1, d1) in zip(p, p[1:]):
        if r <= r1:
            return d0 + (d1 - d0) * (r - r0) / (r1 - r0)
    return shape["bell_len"]
