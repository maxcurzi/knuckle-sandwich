"""Do the parts fit, and do screws, press fits, springs, bearings and gears hold: closed formulas from standards and textbooks."""
from __future__ import annotations

import functools
import inspect
import json
import math
import re
from pathlib import Path

from . import Case, Tool, ToolProblem

# ------------------------------------------------------------------ ISO 286-1: micrometres, for sizes "over a, up to and including b"
STEPS = (3, 6, 10, 18, 30, 50, 80, 120, 180, 250, 315, 400, 500)
IT = {3: (2, 2.5, 2.5, 3, 4, 4, 5, 6, 8, 10, 12, 13, 15), 4: (3, 4, 4, 5, 6, 7, 8, 10, 12, 14, 16, 18, 20), 5: (4, 5, 6, 8, 9, 11, 13, 15, 18, 20, 23, 25, 27),
      6: (6, 8, 9, 11, 13, 16, 19, 22, 25, 29, 32, 36, 40), 7: (10, 12, 15, 18, 21, 25, 30, 35, 40, 46, 52, 57, 63), 8: (14, 18, 22, 27, 33, 39, 46, 54, 63, 72, 81, 89, 97),
      9: (25, 30, 36, 43, 52, 62, 74, 87, 100, 115, 130, 140, 155), 10: (40, 48, 58, 70, 84, 100, 120, 140, 160, 185, 210, 230, 250), 11: (60, 75, 90, 110, 130, 160, 190, 220, 250, 290, 320, 360, 400),
      12: (100, 120, 150, 180, 210, 250, 300, 350, 400, 460, 520, 570, 630), 13: (140, 180, 220, 270, 330, 390, 460, 540, 630, 720, 810, 890, 970), 14: (250, 300, 360, 430, 520, 620, 740, 870, 1000, 1150, 1300, 1400, 1550)}
WIDE = {"d": (20, 30, 40, 50, 65, 80, 100, 120, 145, 170, 190, 210, 230), "e": (14, 20, 25, 32, 40, 50, 60, 72, 85, 100, 110, 125, 135), "f": (6, 10, 13, 16, 20, 25, 30, 36, 43, 50, 56, 62, 68),
        "g": (2, 4, 5, 6, 7, 9, 10, 12, 14, 15, 17, 18, 20), "h": (0,) * 13}                                                              # shafts below nominal size
TIGHT = {"k": (0, 1, 1, 1, 2, 2, 2, 3, 3, 4, 4, 4, 5), "m": (2, 4, 6, 7, 8, 9, 11, 13, 15, 17, 20, 21, 23), "n": (4, 8, 10, 12, 15, 17, 20, 23, 27, 31, 34, 37, 40), "p": (6, 12, 15, 18, 22, 26, 32, 37, 43, 50, 56, 62, 68)}
FINE = (3, 6, 10, 18, 30, 40, 50, 65, 80, 100, 120, 140, 160, 180, 200, 225, 250, 280, 315, 355, 400, 450, 500)
FINE_WIDE = {"c": (60, 70, 80, 95, 110, 120, 130, 140, 150, 170, 180, 200, 210, 230, 240, 260, 280, 300, 330, 360, 400, 440, 480)}
FINE_TIGHT = {"r": (10, 15, 19, 23, 28, 34, 34, 41, 43, 51, 54, 63, 65, 68, 77, 80, 84, 94, 98, 108, 114, 126, 132), "s": (14, 19, 23, 28, 35, 43, 43, 53, 59, 71, 79, 92, 100, 108, 122, 130, 140, 158, 170, 190, 208, 232, 252)}

# ------------------------------------------------------------------ metric coarse screws, ISO 724 / ISO 898-1 / ISO 4762 / ISO 273 medium
SCREWS = {2: (0.4, 3.8, 2.4), 2.5: (0.45, 4.5, 2.9), 3: (0.5, 5.5, 3.4), 4: (0.7, 7, 4.5), 5: (0.8, 8.5, 5.5), 6: (1.0, 10, 6.6), 8: (1.25, 13, 9), 10: (1.5, 16, 11), 12: (1.75, 18, 13.5), 14: (2.0, 21, 15.5),
          16: (2.0, 24, 17.5), 18: (2.5, 27, 20), 20: (2.5, 30, 22), 22: (2.5, 33, 24), 24: (3.0, 36, 26)}            # nominal: pitch, head diameter, clearance hole
GRADES = {"4.6": (240, 240), "4.8": (340, 340), "5.6": (300, 300), "5.8": (420, 420), "8.8": (640, 660), "10.9": (940, 940), "12.9": (1100, 1100), "A2-70": (450, 450), "A4-70": (450, 450), "A2-80": (600, 600), "A4-80": (600, 600), "A2-50": (210, 210)}    # yield up to M16, over M16

# ------------------------------------------------------------------ spring wire: tensile strength A / d^m in MPa and mm (Shigley, table 10-4), E and G in MPa, share of it allowed in shear
WIRES = {"music": (((0.10, 6.5, 2211, 0.145),), 203400, 81700, 0.45), "hard-drawn": (((0.7, 12.7, 1783, 0.190),), 198600, 80700, 0.45), "oil-tempered": (((0.5, 12.7, 1855, 0.187),), 196500, 77200, 0.50),
         "chrome-vanadium": (((0.8, 11.1, 2005, 0.168),), 203400, 77200, 0.50), "chrome-silicon": (((1.6, 9.5, 1974, 0.108),), 203400, 77200, 0.50),
         "stainless": (((0.3, 2.5, 1867, 0.146), (2.5, 5, 2065, 0.263), (5, 10, 2911, 0.478)), 193000, 69000, 0.35)}


def _positive(**k):
    for n, v in k.items():
        if v is None or not math.isfinite(v) or v <= 0:
            raise ToolProblem(f"{n} must be more than 0, got {v}")


def _row(d: float, steps, what: str = "ISO 286 is tabled here") -> int:
    if not 0 < d <= steps[-1]:
        raise ToolProblem(f"{what} for sizes over 0 up to {steps[-1]} mm, got {d:g} mm")
    return next(i for i, s in enumerate(steps) if d <= s)


def _limits(d: float, code: str) -> tuple[float, float]:
    """Lower and upper deviation in micrometres of one letter and grade, e.g. H7 or g6."""
    letter, grade = code.rstrip("0123456789"), code[len(code.rstrip("0123456789")):]
    low = letter.lower()
    if not grade or int(grade) not in IT or low not in ("js", *WIDE, *TIGHT, *FINE_WIDE, *FINE_TIGHT) or (letter != low and letter != low.upper() and letter != "Js"):
        raise ToolProblem(f"no tolerance '{code}' here: a letter of c d e f g h js k m n p r s (capitals for holes) and a grade of 3 to 14, such as H7 or g6")
    g, i = int(grade), _row(d, STEPS)
    t = IT[g][i]
    if low == "js":
        return -t / 2, t / 2
    j = _row(d, FINE)
    hole = letter[0].isupper()
    if low in WIDE or low in FINE_WIDE:
        a = WIDE[low][i] if low in WIDE else FINE_WIDE[low][j]
        return (a, a + t) if hole else (-a - t, -a)
    a = TIGHT[low][i] if low in TIGHT else FINE_TIGHT[low][j]
    if low == "k" and not 4 <= g <= 7 and not hole:
        a = 0
    if not hole:
        return a, a + t
    small = d <= 3
    if low == "k" and g > 8:
        raise ToolProblem("ISO 286 has no hole K above grade 8 for these sizes: use JS or H")
    delta = 0 if small or g > (8 if low in "kmn" else 7) or g < 4 else t - IT[g - 1][i]
    up = -a + delta
    if low == "n" and g > 8 and not small:
        up = 0
    if low == "m" and g == 6 and 250 < d <= 315:
        up = -9                                                                               # the one exception in the standard
    return up - t, up


# ------------------------------------------------------------------ the questions
def stack(parts, lo_mm: float | None = None, hi_mm: float | None = None, sigmas: float = 3.0) -> dict:
    rows = []
    for i, p in enumerate(parts):
        p = list(p)
        name = p.pop(0) if isinstance(p[0], str) else f"part {i + 1}"
        if len(p) == 2:
            nom, a, b = float(p[0]), abs(float(p[1])), -abs(float(p[1]))
        elif len(p) == 3:
            nom, a, b = float(p[0]), max(float(p[1]), float(p[2])), min(float(p[1]), float(p[2]))
        else:
            raise ToolProblem(f"'{name}' in parts must be (name, size, plus-minus) or (name, size, plus, minus), got {p}")
        if nom < 0 and len(p) == 3:
            a, b = -b, -a                                                                     # the size is counted against the gap, so its plus makes the gap smaller
        rows.append((name, nom, a, b))
    if not rows:
        raise ToolProblem("parts is empty: give [(name, size, plus-minus), ...], sizes that open the gap positive and sizes that fill it negative")
    mid = sum(n + (a + b) / 2 for _, n, a, b in rows)
    half = [(a - b) / 2 for _, _, a, b in rows]
    rss = math.sqrt(sum(h * h for h in half))
    s = rss / sigmas
    phi = lambda x: 0.5 * math.erfc(-x / math.sqrt(2))
    bad = None
    if lo_mm is not None or hi_mm is not None:
        below = (1.0 if mid < lo_mm else 0.0) if s == 0 and lo_mm is not None else phi((lo_mm - mid) / s) if lo_mm is not None else 0.0
        above = (1.0 if mid > hi_mm else 0.0) if s == 0 and hi_mm is not None else phi((mid - hi_mm) / s) if hi_mm is not None else 0.0
        bad = min(1.0, below + above)
    lo, hi = mid - sum(half), mid + sum(half)
    room = [x for x in ((lo - lo_mm) if lo_mm is not None else None, (hi_mm - hi) if hi_mm is not None else None) if x is not None]
    room2 = [x for x in ((mid - rss - lo_mm) if lo_mm is not None else None, (hi_mm - mid - rss) if hi_mm is not None else None) if x is not None]
    warn = ["The statistical answer takes every size as normally distributed about the middle of its tolerance, with the tolerance at " + f"{sigmas:g} standard deviations. A handful of parts from one printer all err the same way: use the worst case for them."] if len(rows) > 1 else []
    return dict(gap_mm=sum(n for _, n, _, _ in rows), min_mm=lo, max_mm=hi, likely_min_mm=mid - rss, likely_max_mm=mid + rss, middle_mm=mid, room_mm=min(room) if room else None, likely_room_mm=min(room2) if room2 else None,
                bad_share=bad, share={n: (h / rss) ** 2 if rss else 0.0 for (n, *_), h in zip(rows, half)}, warnings=warn)


def fit(d_mm: float, fit: str) -> dict:
    d = float(d_mm)
    both = [x.strip() for x in str(fit).replace(" ", "/").split("/") if x.strip()]
    hole, shaft = next((x for x in both if x[0].isupper()), None), next((x for x in both if x[0].islower()), None)
    if len(both) > 2 or not both or len(both) == 2 and not (hole and shaft):
        raise ToolProblem(f"'{fit}' is not a fit: write a hole and a shaft such as H7/g6, or one of them, H7 or g6")
    out: dict = {}
    if hole:
        a, b = _limits(d, hole)
        out |= dict(hole_um=[a, b], hole_mm=[d + a / 1000, d + b / 1000])
    if shaft:
        a, b = _limits(d, shaft)
        out |= dict(shaft_um=[a, b], shaft_mm=[d + a / 1000, d + b / 1000])
    if hole and shaft:
        lo, hi = out["hole_um"][0] - out["shaft_um"][1], out["hole_um"][1] - out["shaft_um"][0]
        out = dict(min_clearance_um=lo, max_clearance_um=hi, kind="clearance" if lo >= 0 else "interference" if hi <= 0 else "transition") | out
    return out


PRINT_GAP = {"free": (0.40, "goes together without a thought, rattles a little"), "slide": (0.25, "slides and turns by hand"), "snug": (0.15, "goes in by hand and stays"), "press": (0.0, "needs a push or a light hammer"),
             "hinge": (0.60, "printed in one piece and still moves")}
HOLE_LOSS = 0.20                                      # how much smaller an upright hole comes out with a 0.4 mm nozzle: library/hardware.json print.hole_undersize_mm


def printed(d_mm: float | None = None, how: str = "slide", screw: str = "", lies_flat: bool = False) -> dict:
    warn = ["Typical values for a tuned printer with a 0.4 mm nozzle, not a measurement of yours: print a test piece with three sizes first."]
    if screw:
        n = _nominal(screw)
        p, head, clear = SCREWS[n]
        insert = {2: (3.2, 4), 2.5: (3.6, 5), 3: (4.0, 6.7), 4: (5.6, 9.1), 5: (6.4, 10.5), 6: (8.0, 13.7)}.get(n)
        out = dict(hole_mm=clear + HOLE_LOSS, head_hole_mm=head + 0.5 + HOLE_LOSS, thread_into_plastic_mm=round(n - 0.65 * p + HOLE_LOSS / 2, 2), thread_depth_mm=2.5 * n)
        if insert:
            out |= dict(insert_hole_mm=insert[0], insert_depth_mm=insert[1], insert_wall_mm=1.6 if n < 4 else 2.4)
            warn.append("insert_hole_mm is for common heat-set inserts; makes differ by some tenths of a millimetre, so read the data sheet of yours.")
        return out | dict(warnings=warn)
    _positive(d_mm=d_mm)
    if how not in PRINT_GAP:
        raise ToolProblem(f"how='{how}' is not known: use {', '.join(PRINT_GAP)}")
    gap, words = PRINT_GAP[how]
    loss = 0.0 if lies_flat else HOLE_LOSS
    if lies_flat:
        warn.append("A hole that lies flat sags at the top by about 0.2 to 0.4 mm: draw it with a pointed or flattened top, or drill it out.")
    if d_mm < 3:
        warn.append("Under 3 mm the result depends on the printer more than on the numbers: print it smaller and drill it.")
    return dict(hole_mm=round(d_mm + gap + loss, 3), gap_mm=gap, per_side_mm=gap / 2, hole_loss_mm=loss, feels=words, smallest_wall_mm=0.8, smallest_gap_mm=0.2, warnings=warn)


def _nominal(size) -> float:
    try:
        n = float(str(size).upper().lstrip("M").split("X")[0])
        SCREWS[n]
    except (ValueError, KeyError):
        raise ToolProblem(f"no screw '{size}': coarse metric sizes are {', '.join(f'M{k:g}' for k in SCREWS)}") from None
    return n


def bolt(size: str, grade: str = "8.8", clamp_mm: float = 10.0, load_n: float = 0.0, side_n: float = 0.0, torque_nm: float | None = None, preload_n: float | None = None, friction: float = 0.12,
         plates_friction: float = 0.15, plates_e_mpa: float = 210000.0, plates_yield_mpa: float | None = None, scatter: float = 1.6, washer_mm: float | None = None) -> dict:
    n = _nominal(size)
    p, head, hole = SCREWS[n]
    if str(grade) not in GRADES:
        raise ToolProblem(f"no strength class '{grade}': there is {', '.join(GRADES)}")
    _positive(clamp_mm=clamp_mm, friction=friction, scatter=scatter, plates_e_mpa=plates_e_mpa)
    if torque_nm is not None and preload_n is not None:
        raise ToolProblem("give torque_nm or preload_n, and the other one comes back")
    ry = GRADES[str(grade)][0 if n <= 16 else 1]
    d2, d3 = n - 0.649519 * p, n - 1.226869 * p
    As, d0 = math.pi / 4 * ((d2 + d3) / 2) ** 2, (d2 + d3) / 2
    face = washer_mm or (head - 0.05 * head)                                                  # outer diameter of the face that presses
    if face <= hole:
        raise ToolProblem(f"a washer of {face:g} mm does not cover the hole of {hole:g} mm")
    per_newton = (p / (2 * math.pi) + 1.1547 * d2 / 2 * friction + (face + hole) / 4 * friction) / 1000        # Nm of torque per N of preload, VDI 2230
    k = math.sqrt(1 + 3 * (1.5 * d2 / d0 * (p / math.pi / d2 + 1.1547 * friction)) ** 2)      # at yield the twist is spread evenly over the section (VDI 2230, 5.5)
    best = 0.9 * ry * As / k
    f = preload_n if preload_n is not None else torque_nm / per_newton if torque_nm is not None else best
    if f <= 0:
        raise ToolProblem("the preload has to be more than 0")
    flat = math.pi / 4 * (face ** 2 - hole ** 2)
    crush = f / flat
    steel_e = 205000.0 if not str(grade).startswith("A") else 193000.0
    kb = 1 / ((0.5 * n + 0.5 * n) / (steel_e * math.pi / 4 * n ** 2) + clamp_mm / (steel_e * As))                 # shank as thread all along, half a diameter of give in head and nut
    t = math.tan(math.radians(30))
    km = t * math.pi * plates_e_mpa * n / (2 * math.log(5 * (t * clamp_mm + 0.5 * n) / (t * clamp_mm + 2.5 * n)))     # cones of 30 degrees from both faces (Shigley 8-22)
    share = kb / (kb + km)
    settle = 0.008 * kb * km / (kb + km)                                                      # surfaces flatten by about 8 um in all (VDI 2230, table 5)
    low = max(f / scatter - settle, 0.0)
    opens = low / (1 - share)
    grip_n = max(low - (1 - share) * load_n, 0.0) * plates_friction
    use = (f / As * k + share * load_n / As) / ry
    warn = []
    if use > 1:
        warn.append(f"The screw is past its yield strength: {use * 100:.0f} % of it.")
    elif use > 0.95:
        warn.append("The screw is within 5 % of its yield strength.")
    if plates_yield_mpa and crush > plates_yield_mpa:
        warn.append(f"The head presses {crush:.0f} MPa into parts that yield at {plates_yield_mpa:g} MPa: use a washer or tighten to {plates_yield_mpa * flat * per_newton:.2g} Nm.")
    if plates_e_mpa < 20000:
        warn.append("Plastic and wood creep, so most of the preload is gone after weeks. Put a metal sleeve around the screw that takes the force, or count on the friction of the plates for nothing.")
    if load_n and opens < load_n:
        warn.append("The joint opens under the load: the screw then takes all of it and will tire.")
    return dict(torque_nm=f * per_newton, preload_n=f, preload_min_n=low, separates_at_n=opens, separation_safety=opens / load_n if load_n else None, slips_at_n=grip_n, slip_safety=grip_n / side_n if side_n else None,
                use=use, screw_mpa=use * ry, yield_mpa=ry, best_torque_nm=best * per_newton, best_preload_n=best, head_mpa=crush, load_share=share, settle_n=min(settle, f), stress_area_mm2=As, pitch_mm=p, clearance_hole_mm=hole, warnings=warn)


def press(d_mm: float, length_mm: float, hub_od_mm: float, interference_um: float | None = None, fit: str = "", bore_mm: float = 0.0, hub_e_mpa: float = 210000.0, shaft_e_mpa: float = 210000.0, hub_nu: float = 0.3,
          shaft_nu: float = 0.3, friction: float = 0.12, hub_yield_mpa: float | None = None, hub_alpha_1e6: float = 12.0, smoothing_um: float = 0.0) -> dict:
    _positive(d_mm=d_mm, length_mm=length_mm, hub_od_mm=hub_od_mm, hub_e_mpa=hub_e_mpa, shaft_e_mpa=shaft_e_mpa)
    if hub_od_mm <= d_mm or bore_mm >= d_mm:
        raise ToolProblem(f"the shaft of {d_mm:g} mm has to be larger than its bore ({bore_mm:g} mm) and smaller than the hub ({hub_od_mm:g} mm)")
    if (interference_um is None) == (not fit):
        raise ToolProblem("give interference_um (shaft minus hole, on the diameter) or fit such as 'H7/s6', one of the two")
    if fit:
        f = globals()["fit"](d_mm, fit)
        if "min_clearance_um" not in f:
            raise ToolProblem("a press fit needs hole and shaft, such as H7/s6")
        lo, hi = -f["max_clearance_um"], -f["min_clearance_um"]
        if hi <= 0:
            raise ToolProblem(f"{fit} is a {f['kind']} fit: nothing presses")
    else:
        lo = hi = float(interference_um)
        if hi <= 0:
            raise ToolProblem("interference_um has to be more than 0: shaft diameter minus hole diameter")
    lo = max(lo - smoothing_um, 0.0)
    Q, q = (d_mm / hub_od_mm) ** 2, (bore_mm / d_mm) ** 2
    give = d_mm * ((1 + Q) / (1 - Q) / hub_e_mpa + hub_nu / hub_e_mpa + (1 + q) / (1 - q) / shaft_e_mpa - shaft_nu / shaft_e_mpa)      # mm of interference per MPa (Lame)
    p_lo, p_hi = lo / 1000 / give, hi / 1000 / give
    hoop = p_hi * (1 + Q) / (1 - Q)
    mises = math.sqrt(hoop ** 2 + hoop * p_hi + p_hi ** 2)
    area = math.pi * d_mm * length_mm
    warn = []
    if hub_yield_mpa and mises > hub_yield_mpa:
        warn.append(f"The hub yields at its bore: {mises:.0f} MPa against {hub_yield_mpa:g} MPa. It opens up and holds less than worked out here.")
    if lo <= 0:
        warn.append("With the largest hole and the smallest shaft nothing presses: count on no grip.")
    if hub_e_mpa < 20000:
        warn.append("A plastic hub creeps: a week later half of the pressure or less is left. Secure it with a key, a pin or glue as well.")
    return dict(torque_nm=friction * p_lo * area * d_mm / 2 / 1000, push_out_n=friction * p_lo * area, press_in_n=friction * p_hi * area, pressure_mpa=p_hi, pressure_min_mpa=p_lo, hub_mpa=mises, hub_hoop_mpa=hoop, use=mises / hub_yield_mpa if hub_yield_mpa else None,
                shaft_mpa=2 * p_hi / (1 - q) if bore_mm else p_hi, interference_um=[lo, hi], heat_hub_by_c=(hi + 0.001 * d_mm * 1000) / 1000 / d_mm / (hub_alpha_1e6 * 1e-6), warnings=warn)


def spring(wire_mm: float, coil_mm: float, turns: float, load: float, load_min: float = 0.0, kind: str = "compression", material: str = "music", free_mm: float | None = None, ends: str = "ground", peened: bool = False,
           initial_n: float = 0.0) -> dict:
    _positive(wire_mm=wire_mm, coil_mm=coil_mm, turns=turns, load=load)
    d, D, C = wire_mm, coil_mm, coil_mm / wire_mm
    if kind not in ("compression", "extension", "torsion"):
        raise ToolProblem(f"no spring '{kind}': compression, extension or torsion")
    if material not in WIRES:
        raise ToolProblem(f"no wire '{material}': there is {', '.join(WIRES)}")
    if C < 2:
        raise ToolProblem(f"coil_mm is the mean diameter of the coil, middle of the wire to middle of the wire, and must be well over the wire: {D:g} on {d:g} mm cannot be wound")
    if not 0 <= load_min <= load:
        raise ToolProblem("load_min has to lie between 0 and load")
    rows, E, G, static = WIRES[material]
    warn = []
    row = next((r for r in rows if r[0] <= d <= r[1]), None)
    if row is None:
        row = min(rows, key=lambda r: min(abs(d - r[0]), abs(d - r[1])))
        warn.append(f"The strength of {material} wire is tabled for {rows[0][0]:g} to {rows[-1][1]:g} mm; {d:g} mm is outside.")
    sut = row[2] / d ** row[3]
    ssu = 0.67 * sut
    if C < 4 or C > 12:
        warn.append(f"The coil is {C:.1f} times the wire: under 4 it is hard to wind, over 12 it tangles and buckles.")
    mass = math.pi ** 2 * d ** 2 * D * turns / 4 * 7.85e-3 / 1000                              # g to kg: active coils only
    if kind == "torsion":                                                                     # the load is a moment in Nmm, the wire is in bending
        Ki = (4 * C * C - C - 1) / (4 * C * (C - 1))
        rate = d ** 4 * E / (10.8 * D * turns) / 360                                          # Nmm per degree
        s = lambda m: Ki * 32 * m / (math.pi * d ** 3)
        sy = {"music": 0.78, "hard-drawn": 0.78, "stainless": 0.61}.get(material, 0.87) * sut
        sr = (0.53 if peened else 0.50) * sut                                                 # repeated 0 to max, 1e6 cycles (Associated Spring)
        se = 0.5 * sr / (1 - (0.5 * sr / sut) ** 2)
        sa, sm = s((load - load_min) / 2), s((load + load_min) / 2)
        r = sm / sa if sa else math.inf
        nf = _gerber(sa, sm, se, sut) if sa else math.inf
        ang = load / rate
        return dict(rate_nmm_deg=rate, angle_deg=ang, stress_mpa=s(load), yield_safety=sy / s(load), fatigue_safety=nf if math.isfinite(nf) else None, coil_shrinks_to_mm=D * turns / (turns + ang / 360), tensile_mpa=sut, index=C,
                    cycles=_cycles(sa, sm, se, sut, 0.9 * sut), warnings=warn + ["Load it so that the coil winds up. The other way round the stress left from winding adds to the load."])
    KB = (4 * C + 2) / (4 * C - 3)
    tau = lambda f, K=KB: K * 8 * f * D / (math.pi * d ** 3)
    rate = G * d ** 4 / (8 * D ** 3 * turns)
    ssy = static * sut
    ssa, ssm = (398, 534) if peened else (241, 379)                                           # Zimmerli: endless life in shear of small spring wire, MPa
    se = ssa / (1 - (ssm / ssu) ** 2) if ssm < ssu else ssa
    sa, sm = tau((load - load_min) / 2), tau((load + load_min) / 2)
    nf = _gerber(sa, sm, se, ssu) if sa else math.inf
    out = dict(rate_n_mm=rate, stress_mpa=tau(load), yield_safety=ssy / tau(load), fatigue_safety=nf if math.isfinite(nf) else None, cycles=_cycles(sa, sm, se, ssu, 0.9 * ssu))
    if kind == "compression":
        extra = {"plain": (0, 1), "plain ground": (1, 0), "closed": (2, 1), "ground": (2, 0)}
        if ends not in extra:
            raise ToolProblem(f"ends='{ends}': use {', '.join(extra)} (ground means closed and ground flat)")
        more, one = extra[ends]
        total = turns + more
        solid = (total + one) * d
        out |= dict(travel_mm=load / rate, solid_mm=solid, total_turns=total)
        if free_mm:
            left = free_mm - load / rate - solid
            out |= dict(length_mm=free_mm - load / rate, room_before_solid_mm=left, solid_n=(free_mm - solid) * rate, solid_yield_safety=ssy / tau((free_mm - solid) * rate) if free_mm > solid else None, buckles=free_mm > 5.26 * D, pitch_mm=(free_mm - (2 * d if ends == "ground" else 3 * d if ends == "closed" else d if ends == "plain" else 0)) / (turns if ends != "plain ground" else turns + 1))
            if left < 0:
                warn.append("The coils touch before the load is reached.")
            elif left < 0.15 * load / rate:
                warn.append("Less than 15 % of the travel is left before the coils touch.")
            if free_mm > 5.26 * D:
                warn.append("It is longer than 5.26 coil diameters and bows out sideways between flat plates: put it on a pin or in a tube.")
    else:
        if load <= initial_n:
            warn.append("The load does not open the coils.")
        hook = (4 * C * C - C - 1) / (4 * C * (C - 1))
        bend = load * (hook * 16 * D / (math.pi * d ** 3) + 4 / (math.pi * d ** 2))
        out |= dict(travel_mm=max(load - initial_n, 0) / rate, hook_mpa=bend, hook_yield_safety=0.75 * sut / bend if material in ("music", "hard-drawn") else (0.55 if material == "stainless" else 0.75) * sut / bend)
        warn.append("Extension springs break at the hook first: hook_yield_safety is for a full round hook, and fatigue_safety for the coil only.")
    if not peened and (load - load_min) and nf < 1:
        warn.append("It will tire: cycles is an estimate from a straight line in a log-log diagram, good to a factor of about three.")
    return out | dict(hz=0.5 * math.sqrt(rate * 1000 / mass), tensile_mpa=sut, index=C, wire_g=mass * 1000, warnings=warn)


def _gerber(sa, sm, se, su) -> float:
    if sm <= 0:
        return se / sa
    r = sa / sm
    ss = r * r * su * su / (2 * se) * (-1 + math.sqrt(1 + (2 * se / (r * su)) ** 2))
    return ss / sa


def _cycles(sa, sm, se, su, s3) -> float | None:
    """Cycles until it breaks, or None for more than ten million. Gerber turns the mean stress into a fully reversed one; a line runs from 0.9 of the strength at 1e3 to the endurance at 1e6 cycles."""
    if sa <= 0:
        return None
    if sm >= su:
        return 0.0
    eq = sa / (1 - (sm / su) ** 2)
    if eq <= se:
        return None
    if eq >= s3 or s3 <= se:
        return 1000.0 * min(1.0, (s3 / eq) ** 10)
    b = math.log10(s3 / se) / 3
    return 10 ** (3 + math.log10(s3 / eq) / b)


@functools.lru_cache(1)
def _bearings() -> dict:
    f = Path(__file__).resolve().parents[2] / "library" / "bearings.json"
    return {k: v for k, v in json.loads(f.read_text()).items() if isinstance(v, dict) and v.get("c_n")} if f.is_file() else {}


# ISO 281 table 3 for deep groove ball bearings with normal clearance: f0 Fa / C0, e, Y (X = 0.56)
THRUST = ((0.172, 0.19, 2.30), (0.345, 0.22, 1.99), (0.689, 0.26, 1.71), (1.03, 0.28, 1.55), (1.38, 0.30, 1.45), (2.07, 0.34, 1.31), (3.45, 0.38, 1.15), (5.17, 0.42, 1.04), (6.89, 0.44, 1.00))
SURE = {90: 1.0, 95: 0.64, 96: 0.55, 97: 0.47, 98: 0.37, 99: 0.25}                             # ISO 281:2007


def bearing(radial_n: float, rpm: float, bearing: str = "", axial_n: float = 0.0, c_n: float | None = None, c0_n: float | None = None, f0: float = 14.0, reliability: int = 90, hours: float | None = None) -> dict:
    warn = []
    if bearing:
        lib = _bearings()
        want = re.sub(r"(ZZ|2Z|Z|2RS\w*|RS\w*)$", "", bearing.upper().replace(" ", "").replace("-", ""))      # 608ZZ, 608-2RS and 608 are the same bearing with other covers
        hit = [k for k in lib if k.upper() == bearing.upper()] or [k for k in lib if re.sub(r"(-.*|ZZ|Z)$", "", k.upper()) == want]
        if hit:
            b = lib[hit[0]]
            c_n, c0_n = c_n or b["c_n"], c0_n or b["c0_n"]
            if b.get("rating_confidence") == "estimate":
                warn.append(f"The load ratings of {hit[0]} in library/bearings.json are typical values for the size: use the data sheet of the one you buy.")
        elif not c_n:
            raise ToolProblem(f"no bearing '{bearing}' in library/bearings.json: give c_n and c0_n from its data sheet. There is {', '.join(lib)}")
    if not c_n or not c0_n:
        raise ToolProblem("give c_n and c0_n (dynamic and static load rating in N, from the data sheet), or bearing= one of library/bearings.json")
    if reliability not in SURE:
        raise ToolProblem(f"reliability is one of {', '.join(map(str, SURE))} percent")
    if radial_n < 0 or axial_n < 0 or radial_n + axial_n <= 0 or rpm < 0:
        raise ToolProblem("radial_n and axial_n are amounts, 0 or more, and one of them has to be more than 0")
    x = f0 * axial_n / c0_n
    t = THRUST
    if x <= t[0][0]:
        e, Y = t[0][1:]
    elif x >= t[-1][0]:
        e, Y = t[-1][1:]
    else:
        i = next(i for i in range(1, len(t)) if x <= t[i][0])
        w = (x - t[i - 1][0]) / (t[i][0] - t[i - 1][0])
        e, Y = (t[i - 1][j] + w * (t[i][j] - t[i - 1][j]) for j in (1, 2))
    P = radial_n if axial_n <= e * radial_n else 0.56 * radial_n + Y * axial_n
    P = max(P, radial_n) if axial_n <= e * radial_n else P
    P0 = max(0.6 * radial_n + 0.5 * axial_n, radial_n)
    mrev = SURE[reliability] * (c_n / P) ** 3
    h = mrev * 1e6 / 60 / rpm if rpm else None
    if P > 0.5 * c_n:
        warn.append("The load is more than half of the dynamic rating: the life formula does not hold there.")
    if P < 0.01 * c_n and rpm:
        warn.append("Hardly any load: the balls slide instead of rolling when it is under 1 % of the rating. A light spring washer helps.")
    if axial_n > 0.5 * c0_n:
        warn.append("The axial load is more than half of the static rating, which deep groove ball bearings do not take.")
    if c0_n / P0 < 1:
        warn.append("The static rating is exceeded: the balls leave dents.")
    return dict(life_h=h, life_mrev=mrev, load_n=P, static_safety=c0_n / P0, load_for_hours_n=c_n * (SURE[reliability] * 1e6 / 60 / rpm / hours) ** (1 / 3) if hours and rpm else None, c_n=c_n, c0_n=c0_n, e=e, warnings=warn)


# ------------------------------------------------------------------ gears
inv = lambda a: math.tan(a) - a

# Lewis form factor Y for 20 degree full depth teeth, load at the tip (Shigley, table 14-2)
LEWIS = ((12, .245), (13, .261), (14, .277), (15, .290), (16, .296), (17, .303), (18, .309), (19, .314), (20, .322), (21, .328), (22, .331), (24, .337), (26, .346), (28, .353), (30, .359), (34, .371), (38, .384), (43, .397), (50, .409), (60, .422),
         (75, .435), (100, .447), (150, .460), (300, .472), (1e9, .485))


def _inv_to_angle(y: float) -> float:
    a = min((3 * y) ** (1 / 3), 1.4)
    for _ in range(30):
        a -= (inv(a) - y) / math.tan(a) ** 2
    return a


def lewis_y(z: float) -> float:
    if z < 12:
        raise ToolProblem("the table of Lewis factors starts at 12 teeth: fewer teeth of 20 degrees are undercut")
    i = next(i for i, (n, _) in enumerate(LEWIS) if z <= n)
    if z == LEWIS[i][0]:
        return LEWIS[i][1]
    (n0, y0), (n1, y1) = LEWIS[i - 1], LEWIS[i]
    w = (1 / n0 - 1 / z) / (1 / n0 - 1 / n1)
    return y0 + w * (y1 - y0)


def gears(z1: int, z2: int, module_mm: float, width_mm: float = 0.0, torque_nm: float = 0.0, rpm: float = 0.0, x1: float = 0.0, x2: float = 0.0, centre_mm: float | None = None, pressure_deg: float = 20.0, helix_deg: float = 0.0,
          e_mpa: float = 210000.0, e2_mpa: float | None = None, nu: float = 0.3, allow_mpa: float | None = None, made: str = "cut") -> dict:
    _positive(module_mm=module_mm, z1=z1, z2=z2)
    if z1 != int(z1) or z2 != int(z2) or min(z1, z2) < 5:
        raise ToolProblem("z1 and z2 are whole numbers of teeth, 5 or more")
    an, b = math.radians(pressure_deg), math.radians(helix_deg)
    at = math.atan(math.tan(an) / math.cos(b))
    m, mt = module_mm, module_mm / math.cos(b)
    d1, d2 = z1 * mt, z2 * mt
    db1, db2 = d1 * math.cos(at), d2 * math.cos(at)
    a0 = (d1 + d2) / 2
    aw = _inv_to_angle(inv(at) + 2 * (x1 + x2) * math.tan(an) / (z1 + z2)) if abs(x1 + x2) > 1e-12 else at
    tight = a0 * math.cos(at) / math.cos(aw)                                                  # centre distance without backlash
    y = (tight - a0) / m
    ha1, ha2 = (1 + y - x2) * m, (1 + y - x1) * m
    da1, da2 = d1 + 2 * ha1, d2 + 2 * ha2
    df1, df2 = d1 + 2 * (x1 - 1.25) * m, d2 + 2 * (x2 - 1.25) * m
    a = float(centre_mm) if centre_mm else tight
    if a < (db1 + db2) / 2:
        raise ToolProblem(f"a centre distance of {a:g} mm is too short: {tight:.3f} mm is without backlash")
    al = math.acos((db1 + db2) / 2 / a)
    s = lambda z, x: mt * (math.pi / 2 + 2 * x * math.tan(an))                                # tooth thickness on the reference circle
    on = lambda d, z, x, db: d * (s(z, x) / (z * mt) + inv(at) - inv(math.acos(min(1.0, db / d))))      # and on any other circle
    dw1, dw2 = 2 * a * z1 / (z1 + z2), 2 * a * z2 / (z1 + z2)
    play = math.pi * dw1 / z1 - on(dw1, z1, x1, db1) - on(dw2, z2, x2, db2)
    warn = []
    path = 0.0
    for da, db in ((da1, db1), (da2, db2)):
        path += math.sqrt(max((da / 2) ** 2 - (db / 2) ** 2, 0))
    ea = (path - a * math.sin(al)) / (math.pi * mt * math.cos(at))
    eb = width_mm * math.sin(b) / (math.pi * m) if width_mm else 0.0
    if play < -1e-6:
        warn.append(f"The teeth jam: they need {tight:.3f} mm between the centres, and there are {a:.3f} mm.")
    if ea + eb < 1.0:
        warn.append(f"The contact ratio is {ea + eb:.2f}: under 1 one tooth lets go before the next takes over.")
    elif ea + eb < 1.2:
        warn.append(f"The contact ratio of {ea + eb:.2f} is under 1.2, the usual lower limit.")
    under = []
    for n, z, x in (("1", z1, x1), ("2", z2, x2)):
        need = 1 - z / math.cos(b) ** 3 * math.sin(an) ** 2 / 2
        if x < need - 1e-9:
            under.append(dict(gear=int(n), x_needed=need))
            warn.append(f"Gear {n} with {z} teeth is undercut at the root: shift it by x{n} = {need:.2f} or more.")
    for n, da, db, od, odb in (("2", da2, db2, d1, db1), ("1", da1, db1, d2, db2)):           # a tip that reaches below the other gear's base circle digs in
        if math.sqrt(max((da / 2) ** 2 - (db / 2) ** 2, 0)) > a * math.sin(al) + 1e-9:
            warn.append(f"The tips of gear {n} reach below the base circle of the other gear and rub: fewer of its teeth, more shift on the other gear, or shorter tips.")
    tips = [on(da1, z1, x1, db1) / mt, on(da2, z2, x2, db2) / mt]
    for n, t in enumerate(tips, 1):
        if t < 0.2:
            warn.append(f"The teeth of gear {n} are only {max(t, 0) * mt:.2f} mm wide at the tip.")
    out = dict(centre_mm=a, no_backlash_centre_mm=tight, ratio=z2 / z1, d1_mm=d1, d2_mm=d2, tip1_mm=da1, tip2_mm=da2, root1_mm=df1, root2_mm=df2, base1_mm=db1, base2_mm=db2, working1_mm=dw1, working2_mm=dw2, contact_ratio=ea, overlap_ratio=eb,
               backlash_mm=play, backlash_deg_at_2=math.degrees(2 * play / dw2), working_pressure_deg=math.degrees(al), tip_width1_mm=tips[0] * mt, tip_width2_mm=tips[1] * mt, undercut=under)
    if torque_nm:
        _positive(width_mm=width_mm, torque_nm=torque_nm)
        ft = 2000 * torque_nm / dw1
        v = math.pi * dw1 * rpm / 60000
        table = {"cut": (6.1, 1.0), "cast": (3.05, 1.0), "printed": (3.05, 1.0), "hobbed": (3.56, 0.5), "ground": (5.56, 0.5)}
        if made not in table:
            raise ToolProblem(f"made='{made}': use {', '.join(table)}")
        k, power = table[made]
        kv = (k + v) / k if power == 1.0 else (k + math.sqrt(v)) / k if made == "hobbed" else math.sqrt((k + math.sqrt(v)) / k)
        out |= dict(tooth_n=ft, separating_n=ft * math.tan(al), axial_n=ft * math.tan(b), speed_m_s=v, speed_factor=kv)
        zv1, zv2 = z1 / math.cos(b) ** 3, z2 / math.cos(b) ** 3
        if abs(pressure_deg - 20) > 0.01:
            warn.append("No root stress: the Lewis factors here are for 20 degree teeth.")
        elif min(zv1, zv2) < 12:
            warn.append("No root stress: the table of Lewis factors starts at 12 teeth.")
        else:
            s1, s2 = (kv * ft / (width_mm * m * lewis_y(z)) for z in (zv1, zv2))
            out |= dict(root1_mpa=s1, root2_mpa=s2)
            if allow_mpa:
                out |= dict(root_safety=allow_mpa / max(s1, s2))
            if x1 or x2:
                warn.append("The root stress takes teeth without shift. A positive shift makes the root thicker, so it is on the safe side for x above 0 and too low for x below 0.")
        r1, r2 = dw1 / 2 * math.sin(al), dw2 / 2 * math.sin(al)
        soft = (1 - nu ** 2) / e_mpa + (1 - nu ** 2) / (e2_mpa or e_mpa)
        out |= dict(contact_mpa=math.sqrt(kv * ft / math.cos(al) / width_mm * (1 / r1 + 1 / r2) / math.pi / soft))
        if width_mm > 16 * m:
            warn.append("The teeth are wider than 16 modules: the load will not spread over all of it.")
    return out | dict(warnings=warn)


ASK = {"stack": stack, "fit": fit, "printed": printed, "bolt": bolt, "press": press, "spring": spring, "bearing": bearing, "gears": gears}


def tolerance(work: Path, what: str, **given) -> dict:
    """Closed formulas for how parts fit and what machine elements hold. `what` picks the question, the rest are its numbers. Millimetres, newtons, Nm, MPa, micrometres where a name ends in _um.

    what="stack"    Adds up sizes along a line. parts=[(name, size, plus_minus) or (name, size, plus, minus), ...]: sizes that open the gap positive, sizes that fill it negative; lo_mm, hi_mm = what the gap has to stay between.
                    -> min_mm, max_mm (worst case), likely_min_mm, likely_max_mm (statistical, 3 sigma), room_mm (worst case to the limit, negative = can fail), likely_room_mm, bad_share (0.01 = 1 in 100 out of limits), share {name: part of the spread}
    what="fit"      ISO 286 limits. d_mm, fit="H7/g6" (hole/shaft; or one of them). Letters c d e f g h js k m n p r s, grades 3 to 14, up to 500 mm.
                    -> min_clearance_um, max_clearance_um (negative = interference), kind, hole_mm [lo, hi], shaft_mm [lo, hi]
    what="printed"  What to draw for a 0.4 mm nozzle. d_mm of the thing that goes in, how="free" | "slide" | "snug" | "press" | "hinge", lies_flat=True for a hole along the bed; or screw="M3" instead.
                    -> hole_mm to draw, gap_mm on the diameter; for a screw hole_mm, head_hole_mm, thread_into_plastic_mm, insert_hole_mm, insert_depth_mm. Estimates.
    what="bolt"     size="M6", grade="8.8" | "10.9" | "12.9" | "A2-70" ..., clamp_mm (thickness held together), load_n (pull along the screw, each), side_n (push across it, each), torque_nm or preload_n (neither: 90 % of yield, VDI 2230),
                    friction=0.12, plates_friction=0.15, plates_e_mpa, plates_yield_mpa, scatter=1.6 (1.6 torque wrench, 2.5 by feel), washer_mm (outer diameter).
                    -> torque_nm, preload_n, preload_min_n (after scatter and settling), separates_at_n, separation_safety, slips_at_n, slip_safety, use (stress over yield), head_mpa (pressure under the head), best_torque_nm, load_share
    what="press"    d_mm, length_mm, hub_od_mm, interference_um (on the diameter) or fit="H7/s6", bore_mm of a hollow shaft, hub_e_mpa, shaft_e_mpa, hub_nu, shaft_nu, friction=0.12, hub_yield_mpa, smoothing_um (what rough surfaces lose), hub_alpha_1e6=12.
                    -> torque_nm and push_out_n it surely holds, press_in_n at most, pressure_mpa, hub_mpa (von Mises at the bore), use, heat_hub_by_c to slip it on
    what="spring"   wire_mm, coil_mm (mean diameter), turns (active), load (N; Nmm for torsion), load_min, kind="compression" | "extension" | "torsion", material="music" | "hard-drawn" | "oil-tempered" | "chrome-vanadium" | "chrome-silicon" | "stainless",
                    free_mm, ends="ground" | "closed" | "plain" | "plain ground", peened, initial_n (extension).
                    -> rate_n_mm (or rate_nmm_deg), stress_mpa, yield_safety, fatigue_safety (over 1: endless life), cycles (None = endless), travel_mm (or angle_deg), solid_mm, room_before_solid_mm, buckles, hz
    what="bearing"  Deep groove ball bearing, ISO 281. radial_n, axial_n, rpm, bearing="608" (library/bearings.json) or c_n and c0_n, reliability=90, hours (wanted).
                    -> life_h, life_mrev, load_n (equivalent), static_safety (over 1), load_for_hours_n
    what="gears"    Pair of external gears. z1, z2, module_mm, width_mm, torque_nm on gear 1, rpm of gear 1, x1, x2 (profile shift), centre_mm (leave out: no backlash), helix_deg, pressure_deg=20, e_mpa, e2_mpa, allow_mpa, made="cut" | "hobbed" | "ground" | "printed" | "cast".
                    -> centre_mm, d1_mm, tip1_mm, root1_mm (and 2), contact_ratio, backlash_mm, backlash_deg_at_2, undercut, root1_mpa, root2_mpa (Lewis, load at the tip), root_safety, contact_mpa (Hertz), tooth_n
    """
    if what not in ASK:
        raise ToolProblem(f"what='{what}' is not known: use {', '.join(ASK)}")
    f = ASK[what]
    names = inspect.signature(f).parameters
    wrong = [k for k in given if k not in names]
    missing = [k for k, p in names.items() if p.default is p.empty and k not in given]
    if wrong or missing:
        raise ToolProblem(f"tolerance('{what}') " + " and ".join(([f"does not take {', '.join(wrong)}"] if wrong else []) + ([f"needs {', '.join(missing)}"] if missing else [])) + f". It takes {', '.join(names)}")
    try:
        out = f(**given)
    except (TypeError, ValueError, OverflowError, ZeroDivisionError) as e:
        if isinstance(e, ToolProblem):
            raise
        raise ToolProblem(f"tolerance('{what}') could not work with these numbers: {e}") from None
    bad = [k for k, v in out.items() if isinstance(v, float) and not math.isfinite(v)]
    if bad:
        raise ToolProblem(f"tolerance('{what}') gave no finite {', '.join(bad)} for these numbers")
    return out | {"warnings": out.get("warnings", [])}


def cases(call) -> list[Case]:
    IN, LBF = 25.4, 4.4482216
    gap = call("stack", parts=[("pin", 1.750 * IN, 0.003 * IN), ("washer", -0.120 * IN, 0.005 * IN), ("hub", -0.750 * IN, 0.001 * IN), ("nut", -0.875 * IN, 0.001 * IN)], lo_mm=0)
    slide, tight = call("fit", d_mm=25, fit="H7/g6"), call("fit", d_mm=25, fit="P7/h6")
    m8, m16 = call("bolt", size="M8", grade="8.8", friction=0.10), call("bolt", size="M16", grade="10.9", friction=0.10)
    hub = call("press", d_mm=50, length_mm=50, hub_od_mm=100, interference_um=50)
    a = call("spring", wire_mm=0.037 * IN, coil_mm=0.400 * IN, turns=10.5, load=6.46 * LBF, ends="closed")
    b = call("spring", wire_mm=0.092 * IN, coil_mm=0.4705 * IN, turns=21, load=35 * LBF, load_min=5 * LBF, material="music")
    r, s = call("bearing", c_n=50900, c0_n=24000, f0=13.2, radial_n=3500, rpm=800), call("bearing", c_n=50900, c0_n=24000, f0=13.2, radial_n=3500, axial_n=1000, rpm=800)
    g = call("gears", z1=12, z2=24, module_mm=3, x1=0.6, x2=0.36)
    w = call("gears", z1=16, z2=48, module_mm=IN / 8, width_mm=1.5 * IN, rpm=1200, torque_nm=365 * LBF * IN / 1000)
    ea = (math.sqrt(84 ** 2 - (80 * math.cos(math.radians(20))) ** 2) * 2 - 160 * math.sin(math.radians(20))) / (math.pi * 4 * math.cos(math.radians(20)))
    big = call("gears", z1=40, z2=40, module_mm=4)
    shigley, khk, jtekt, vdi = "Shigley's Mechanical Engineering Design", "KHK gear guide, table 4.3", "JTEKT bearing catalogue, example 1", "VDI 2230 torque table, friction 0.10"
    return [Case("Stack of four sizes: smallest gap", gap["min_mm"], -0.005 * IN, 0.001, f"{shigley}, tolerance stack of a pin, washer, hub and nut: 0.005 +- 0.010 in", "mm"), Case("the same: largest gap", gap["max_mm"], 0.015 * IN, 0.001, "the same", "mm"),
            Case("H7/g6 at 25 mm: smallest clearance", slide["min_clearance_um"], 7, 0.001, "ISO 286-2 tables: H7 0/+21, g6 -20/-7", "um"), Case("the same: largest clearance", slide["max_clearance_um"], 41, 0.001, "the same", "um"),
            Case("P7/h6 at 25 mm: largest interference", tight["min_clearance_um"], -35, 0.001, "ISO 286-2 tables: P7 -35/-14, h6 -13/0", "um"),
            Case("M8 8.8: torque to 90 % of yield", m8["torque_nm"], 21.5, 0.03, vdi, "Nm"), Case("M16 10.9: torque to 90 % of yield", m16["torque_nm"], 264, 0.02, vdi, "Nm"),
            Case("Steel ring on a solid steel shaft: pressure", hub["pressure_mpa"], 210000 * 0.05 / 50 / 2 * (1 - 0.25), 0.001, "Lame, one material: p = E i / 2 d (1 - (d/D)²)", "MPa"),
            Case("Compression spring: rate", a["rate_n_mm"], 4.13 * LBF / IN, 0.005, f"{shigley}, example 10-1: 4.13 lbf/in", "N/mm"), Case("the same: strength used at 6.46 lbf", 1 / a["yield_safety"], 1.0, 0.01, "the same: 6.46 lbf is the load at the torsional yield strength", ""),
            Case("Spring from 5 to 35 lbf: fatigue safety", b["fatigue_safety"], 1.21, 0.02, f"{shigley}, example 10-4, Gerber with Zimmerli's data", ""),
            Case("Ball bearing 6308 at 3500 N and 800 rpm: life", r["life_h"], 1e6 / 60 / 800 * (50900 / 3500) ** 3, 0.001, f"{jtekt}, ISO 281: (C/P)³", "h"), Case("the same with 1000 N along the shaft: equivalent load", s["load_n"], 3780, 0.005, "JTEKT bearing catalogue, example 2", "N"),
            Case("Gears 12 and 24 teeth, module 3, shifted: distance of the shafts", g["centre_mm"], 56.4999, 1e-5, khk, "mm"), Case("the same: tip diameter of the small gear", g["tip1_mm"], 44.840, 1e-4, khk, "mm"), Case("the same: working pressure angle", g["working_pressure_deg"], 26.0886, 1e-5, khk, "deg"),
            Case("Two gears of 40 teeth: contact ratio", big["contact_ratio"], ea, 1e-6, "length of the line of action over the base pitch, worked out from the tip circles", ""),
            Case("Pinion of 16 teeth, 365 lbf at 1200 rpm: root stress", w["root1_mpa"], 10 * 6.894757, 0.01, f"{shigley}, example 14-1: 10 kpsi by Lewis with the speed factor", "MPa")]


TOOL = Tool(id="tolerance", title="Fits, screws, springs, bearings and gears", field="mechanical", call=tolerance, engine="closed formulas from ISO 286, VDI 2230, ISO 281, Lame and Shigley", licence="WTFPL",
            url="https://www.iso.org/standard/45975.html", version=lambda: "1", install="nothing to install: it comes with KnuckleSandwich", fast=True, cases=cases,
            example='''r = d.tools.tolerance("fit", d_mm=8, fit="H7/g6")                                          # r.min_clearance_um = 5
b = d.tools.tolerance("bolt", size="M5", grade="8.8", clamp_mm=12, load_n=800)              # b.torque_nm, b.separation_safety
g = d.tools.tolerance("gears", z1=16, z2=48, module_mm=1, width_mm=8, torque_nm=0.5, rpm=600, x1=0.2, allow_mpa=30)
d.check("bolt.opens", "The joint stays closed", b.separation_safety, at_least=1.5, how="VDI 2230, after scatter and settling")''',
            limits="Static loads for screws and press fits, room temperature, no fatigue of threads. Gears: Lewis bending and Hertz pressure for a first size, no AGMA or ISO 6336 factors. Printed clearances are typical values, not measurements.")
