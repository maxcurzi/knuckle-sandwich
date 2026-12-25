"""Budget of the dandelion robot: weight, tipping, drives, lift, currents, energy and price, by hand calculation.

Design numbers come from ../params.toml, the weight of every part from the 3D model (../cad/bodies.json), the loads of
one pull from ../pull/results.json and prices from prices.toml. Everything else is a guess or a textbook value and sits
in ASSUME, with its reason. Nothing here has been measured on a real robot.
Run: uv run python robots/dentist/budget/budget.py      Units: mm, g, N, N.m unless a name says otherwise.
"""
import json
import tomllib
from math import atan, atan2, cos, degrees, hypot, pi, radians, sin, sqrt, tan
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
G = 9.81

ASSUME = {  # name: (value, why)
    "wiring_g": (90.0, "wires, fuses, diode, screws, inserts and small sensors that the 3D model leaves out"),
    "margin": (0.10, "a check that passes with less than this much room is marked warn"),
    "steepest": (15.0, "degrees, the steepest lawn it may drive on; it pulls only up to pull.max_slope_deg"),
    "bump": (20.0, "mm, one wheel on a stone or in a hole"),
    "stop_g": (0.10, "hard stop, in units of gravity"),
    "wheel_grip": (0.35, "grip of a soft lugged wheel on damp grass; 0.3 to 0.6 is usual"),
    "tyre_sag": (3.0, "mm the soft tyre flattens under its share of the weight"),
    "soil_safety": (3.0, "safety factor against the turf giving way under a wheel"),
    "screw_mu": (0.20, "brass nut on a steel lead screw, little grease; used where friction hurts"),
    "screw_mu_low": (0.10, "the same, well greased and shaking; used where friction helps"),
    "screw_mean_d": (7.0, "mm, T8 thread with 2 mm pitch"),
    "screw_root_d": (5.5, "mm, T8 thread with 2 mm pitch"),
    "screw_free_len": (150.0, "mm between foot and mast bridge"),
    "low_cell_v": (3.4, "volts per cell under load with a fifth of the charge left"),
    "rail_a": (5.0, "A, the 6 V regulator"),
    "board_a": (20.0, "A, battery protection board, highest continuous current on the shop page"),
    "cold": (0.88, "share of the charge left to use at 5 C; 1.0 at 20 C"),
    "grass_drag": (0.20, "average rolling resistance on short grass, wheels on level ground"),
    "plug_g": (200.0, "a big plug of wet soil on the screw"),
    "pulls": (63, "times the screw goes in within two hours, second tries included, as in ../mission"),
    "per_load": (3.8, "weeds per trip to the drop-off, average of ../handover"),
    "trip_m": (20.0, "m there and back to the drop-off spot"),
    "look_s": (17.0, "s to close in on a weed, look at it, and look again after the pull"),
    "full_bin_g": (650.0, "four large weeds with a lot of wet soil on them"),
    "face_fit": (0.75, "share of a gear tooth's width that really carries, printed gears"),
    "finger_n": (130.0, "N, longest-lasting force on a trapped limb that the safety standard for robot mowers allows, EN 50636-2-107"),
    "disc_mu": (0.5, "wet, dirty steel wire sliding through nylon; high is the bad case"),
    "turf_mu": (0.5, "ribbed disc on turf"),
    "nylon_mpa": (36.0, "allowed squeeze or pull along the layers of PA6-CF: Polymaker's 54.7 MPa for nylon soaked with water, divided by 1.5"),
    "side_n": (20.0, "sideways push of a stone or root on the corkscrew's tip; a guess"),
    "nylon_layers_mpa": (17.0, "the same across the layers: 25.5 MPa soaked, divided by 1.5"),
    "nylon_shear_mpa": (20.0, "cutting through the layers: 0.55 of the soaked strength, divided by 1.5; the makers print no figure"),
    "epoxy_shear_mpa": (3.1, "steel-filled epoxy on metal: 900 psi on J-B Weld's page for its putty, halved"),
    "bolt_shear_mpa": (180.0, "stainless A2-70 screw: 0.6 of its 450 MPa yield, divided by 1.5"),
    "bearing_n": (1225.0, "N along the shaft that a 6804 bearing takes: half its static load rating of 2451 N"),
    "peak": (0.8, "share of the small servo's stall torque that it may give for a second or two; as delivered, these servos drop to a fifth of it after 2 s above this (Waveshare's register list)"),
    "soil_doubt": (1.5, "room wanted in the two checks that the whole idea rests on, since the soil figures are only good to about a factor of two"),
    "tooth_bite": (0.1, "mm that a servo's teeth cut into a printed hole made 0.2 mm too small"),
    "tooth_mpa": (43.0, "allowed bending stress at the root of a PA6-CF tooth: the maker's 64.9 MPa for nylon soaked with water, divided by 1.5"),
}
A = {k: v[0] for k, v in ASSUME.items()}


def load():
    return tomllib.loads((HERE.parent / "params.toml").read_text())


# ---------------------------------------------------------------- weight and tipping
def items(p):
    """(part, number, grams, x, y, z) with the screw tipped back and the foot up, as it drives."""
    rows = [(b["part"], 1, b["grams"], *b["at"]) for b in json.loads((HERE.parent / "cad" / "bodies.json").read_text())]
    return rows + [("wiring, screws and inserts", 1, A["wiring_g"], 0, -10, 110)]    # wires run to every corner


def centre(rows):
    """(mass, x, y, z)"""
    m = sum(r[2] for r in rows)
    return m, *(sum(r[2] * r[i] for r in rows) / m for i in (3, 4, 5))


def tip_needed(p):
    return A["steepest"] + degrees(atan(A["bump"] / (2 * p["wheel"]["y"]))) + degrees(atan(A["stop_g"]))


def tip_angle(c, p, heading):
    """Slope (degrees) at which the robot rolls over towards `heading` (0 = right, 90 = rear). c = (mass, x, y, z)."""
    _, x, y, z = c
    dx, dy = cos(radians(heading)), sin(radians(heading))
    rooms = ((p["wheel"]["x"] - x, dx), (p["wheel"]["x"] + x, -dx), (p["wheel"]["y"] - y, dy), (p["wheel"]["y"] + y, -dy))
    return min(degrees(atan(room / (z * d))) for room, d in rooms if d > 1e-9)


# ---------------------------------------------------------------- servos, screws, gears
def amps(s, torque):
    """Straight line from no-load to stall current."""
    return s["no_load_a"] + (s["stall_a"] - s["no_load_a"]) * torque / s["stall"]


def rpm(s, torque, volts=None):
    """Straight line from no-load speed to stall; both ends shrink with the supply voltage."""
    k = 1.0 if volts is None else volts / s["volts"]
    return max(0.0, s["no_load_rpm"] * (k - torque / s["stall"]))


def screw_torque(p, force):
    """Torque to raise `force` on one lead screw (square-thread formula with the 15 degree flank correction)."""
    d, lead, mu = A["screw_mean_d"], p["lift"]["lead"], A["screw_mu"] / cos(radians(15))
    return force * d / 2000 * (lead + pi * mu * d) / (pi * d - mu * lead)


def back_torque(p, force):
    """Torque with which `force` turns one lead screw backwards. Little friction is the bad case here."""
    slope, grip = atan(p["lift"]["lead"] / (pi * A["screw_mean_d"])), atan(A["screw_mu_low"] / cos(radians(15)))
    return force * A["screw_mean_d"] / 2000 * tan(slope - grip)


def push_force(p, torque, low=True):
    """What one lead screw pushes with at this torque. Little friction is the bad case for a finger."""
    d, lead, mu = A["screw_mean_d"], p["lift"]["lead"], A["screw_mu_low" if low else "screw_mu"] / cos(radians(15))
    return torque * 2000 / d * (pi * d - mu * lead) / (lead + pi * mu * d)


def tip_force(p):
    """Lift force that tips the screw back over the bin with a big wet plug on it, at the end of the tip, where the lever is
    shortest; the weight of everything that rides on the lift included."""
    parts = ("cradle", "cradle_cap", "sts3250", "spindle", "coil", "bearing6804", "bearing6701", "spur", "spline_sleeve", "release_disc")
    rows = [r for r in items(p) if r[0] in parts]
    coil = next(r for r in rows if r[0] == "coil")
    rows.append(("plug", 1, A["plug_g"], *coil[3:]))
    moment = sum(r[2] * r[4] for r in rows)             # the pivot is at y = 0
    riding = sum(r[2] for r in items(p) if r[0] in ("shoe", "nut", "pivot_pin")) + sum(r[2] for r in rows)
    return G / 1000 * (riding + moment / (p["tip"]["lever"] * cos(radians(p["tip"]["deg"]))))


def plug_torque(p, kpa):
    """Torque at the screw that shears a plug of soil loose all along the inside of the coil and across its lower end."""
    r, long = p["screw"]["inside_d"] / 2, p["pull"]["to"]
    return kpa * 1e-3 * (2 * pi * r * r * long + 2 / 3 * pi * r ** 3) / 1000


def drive_torque(p, mass, drag, slope):
    return mass / 1000 * G * (drag * cos(radians(slope)) + sin(radians(slope))) * p["wheel"]["d"] / 2000 / 4


def patch_len(p):
    r = p["wheel"]["d"] / 2
    return 2 * sqrt(r * r - (r - A["tyre_sag"]) ** 2)


def scrub_torque(p, mass):
    """Turning one standing wheel about the middle of its patch, with a grip of 0.6."""
    a, b = p["wheel"]["width"], patch_len(p)
    x, y = np.meshgrid(np.linspace(-a / 2, a / 2, 61), np.linspace(-b / 2, b / 2, 61))
    return 0.6 * mass / 4000 * G * np.hypot(x, y).mean() / 1000


def crank_torque(p, push, left):
    """Foot crank: half a turn is the whole stroke, so its lever arm shrinks to nothing at the bottom. left: mm still to go."""
    r = p["foot"]["raise"] / 2
    turn = 1 - left / r         # cosine of the angle from the bottom
    return push * r * sqrt(1 - turn * turn) / 1000


def fin_push(p, kpa, deep):
    """Newtons to press the foot's fins `deep` mm into the turf: 9 x shear strength under the edge, half of it along the sides."""
    f = p["foot"]
    return f["fins"] * kpa * 1e-3 * (9 * f["fin_wide"] * f["fin_thick"] + 0.5 * 2 * f["fin_length"] * deep)


def tooth_stress(torque, module, teeth, width, shape):
    """Bending at the root of a spur gear's tooth in MPa (Lewis). shape: the form factor for this number of teeth."""
    return torque * 1000 / (module * teeth / 2) / (width * A["face_fit"] * module * shape)


# ---------------------------------------------------------------- printed parts that carry the pull
def shaft_section(p):
    """(area, polar moment) of the printed shaft at the bolt that locks the corkscrew, where most material is missing."""
    s = p["shaft"]
    ro, ri = s["outside_d"] / 2, s["bore"] / 2
    area, polar = pi * (ro ** 2 - ri ** 2), pi / 2 * (ro ** 4 - ri ** 4)
    for wide, deep in (s["head_seat"], s["nut_seat"]):      # a seat on the outside, then the bolt's hole down to the bore
        for w, a, b in ((wide, ro - deep, ro), (s["bolt_hole"], ri, ro - deep)):
            area -= w * (b - a)
            polar -= w * (b ** 3 - a ** 3) / 3
    return area, polar


def shaft_stress(p, pull, torque):
    """Largest pull between the layers of the shaft, from pull and twist together (principal stress)."""
    area, polar = shaft_section(p)
    pulled, twisted = pull / area, torque * 1000 * p["shaft"]["outside_d"] / 2 / polar
    return pulled / 2 + sqrt((pulled / 2) ** 2 + twisted ** 2)


def bolt_squeeze(p, pull, torque):
    """Pressure of the stiff cross bolt and its nut on the nylon: the pull spreads evenly, the twist grows towards the outside."""
    s = p["shaft"]
    ro, ri = s["outside_d"] / 2, s["bore"] / 2
    seat = ro - s["nut_seat"][1]
    strips = ((s["bolt_d"], ri, ro - s["head_seat"][1]), (s["bolt_d"], ri, seat), (s["nut"][0], seat, seat + s["nut"][1]))
    area = sum(w * (b - a) for w, a, b in strips)
    second = sum(w * (b ** 3 - a ** 3) / 3 for w, a, b in strips)
    return hypot(pull / area, torque * 1000 * max(b for _, _, b in strips) / second)


def bolt_shear(p, pull, torque):
    """Shear in the M3 cross bolt where it leaves the shank on each side; 5.03 mm2 is its area at the thread."""
    return hypot(pull / 2, torque * 1000 / p["shaft"]["shank"]) / (5.03 * (p["shaft"]["bolt_d"] / 3) ** 2)


def ring_shear(torque, d, long):
    """Shear on the outside of a round part that is glued into a hole, in MPa."""
    return torque * 1000 / (pi * d * long * d / 2)


def pin_holds(d, deep, lever, squeeze):
    """Load at which a stiff pin starts to tilt in its printed hole: the squeeze is spread evenly and changes side once along the pin."""
    r = 2 * lever / deep + 1
    return squeeze * d * deep * (sqrt(r * r + 1) - r)


# ---------------------------------------------------------------- energy of two hours
def energy(p, mass, joules, pull_s, drag=A["grass_drag"]):
    """Watt-hours from the pack by consumer, and the hours spent. Servo power = full supply voltage x linear-model current,
    which is on the high side for wheels turning at a third of their top speed."""
    s, e, conv, m = p["servos"]["small"], p["electronics_w"], p["battery"]["converter"], p["mission"]
    trips = A["pulls"] / A["per_load"]
    pull_h, trip_h = A["pulls"] * pull_s / 3600, trips * (A["trip_m"] / 0.30 + 14) / 3600
    look_h = A["pulls"] * A["look_s"] / 3600
    search_h = m["hours"] - pull_h - trip_h - look_h
    six = lambda t: s["volts"] * amps(s, t) / conv
    rolling = search_h + trip_h + look_h / 2
    return {
        "driving": 4 * six(drive_torque(p, mass, drag, 0)) * rolling,
        "steering, a sixth of driving time": 4 * six(scrub_torque(p, mass)) * rolling / 6,
        "pulling, with the way into the bin": A["pulls"] * joules / 3600,
        "camera and computer": e["camera_and_computer"] * m["hours"] / conv,
        "other electronics, servos standing by": sum(v for k, v in e.items() if k != "camera_and_computer") * m["hours"] / conv,
    }, {"searching": search_h, "looking": look_h, "pulling": pull_h, "to the drop-off and back": trip_h}


# ---------------------------------------------------------------- prices
def prices():
    t = tomllib.loads((HERE / "prices.toml").read_text())
    r, rows = t["rates"], []

    def gbp(q):
        return q["price"] * r[q["currency"]] * (1.0 if q["vat"] == "in" else 1 + r["vat"])
    for q in t["part"]:
        c = q.get("cheaper", q)
        rows.append({"part": q["name"], "qty": q["qty"], "each_gbp": round(gbp(q), 2), "gbp": round(q["qty"] * gbp(q), 2),
                     "stock": q["stock"], "read": q["read"], "url": q["url"], "vat": q["vat"],
                     "cheaper": c["name"], "cheaper_gbp": round(q["qty"] * gbp(c), 2), "cheaper_url": c["url"],
                     "cheaper_loses": c.get("loses", "")})
    return rows, t["unknown"]["parts"]


# ---------------------------------------------------------------- the table
def run():
    p = load()
    sim = json.loads((HERE.parent / "pull" / "results.json").read_text())
    b, w, s, sc = p["body"], p["wheel"], p["servos"], p["screw"]
    small, spin, lift = s["small"], s["spindle"], s["lift"]
    low = 3 * A["low_cell_v"]
    checks, out = [], {}
    # The studio shows every method text by itself, under the name of its check. So each one has to stand alone: no file names, no "as above", no bare formula.
    lasting = "The limit is the torque that the maker allows for lasting work"
    wet_nylon = "The limit is the maker's figure for nylon with carbon fibre that is soaked with water, divided by 1.5"
    layers = "The limit is what nylon with carbon fibre, soaked with water, takes across its printed layers, where it is weakest: the maker's figure, divided by 1.5"
    both = "with the servos of the lift and of the corkscrew both at their torque limits"

    def check(name, value, unit, limit, side, method, digits=2, best="pass"):
        """side 'max': value must not exceed the limit. 'min': must reach it. 'info': no limit.
        best="warn": the limit does not cover everything that can happen, so the row never says pass."""
        ok = side == "info" or (value <= limit if side == "max" else value >= limit)
        near = side != "info" and abs(limit - value) / abs(limit) < A["margin"]
        checks.append({"name": name, "value": round(value, digits), "unit": unit, "limit": None if limit is None else round(limit, digits),
                       "side": side, "status": "info" if side == "info" else "fail" if not ok else "warn" if near or best == "warn" else "pass", "method": method})

    # weight and tipping
    rows = items(p)
    empty = centre(rows)
    full = centre(rows + [("load", 1, A["full_bin_g"], 0, 88, 75)])
    parts = {}
    for name, n, g, *_ in rows:
        q = parts.setdefault(name, [0, 0.0])
        q[0], q[1] = q[0] + n, q[1] + g
    out["mass"] = {"parts": {k: {"number": n, "g": round(g, 1)} for k, (n, g) in sorted(parts.items(), key=lambda q: -q[1][1])},
                   "centre_mm": {k: [round(v, 1) for v in c] for k, c in (("empty", empty), ("full", full))}}
    check("Weight, bin empty", empty[0], "g", b["max_mass"], "max", f"The weight of every part in the 3D model, plus an estimated {A['wiring_g']:.0f} g for wires, screws and small sensors. The simulations were run with {b['target_mass']:,.0f} g.", 0)
    check("Weight, bin full of large wet weeds", full[0], "g", None, "info", f"The empty robot plus {A['full_bin_g']:.0f} g: four large weeds with a lot of wet soil on them.", 0)
    need = tip_needed(p)
    out["tipping"] = {"heading_deg": list(range(0, 360, 5)), "limit_deg": round(need, 1)}
    for k, c in (("empty", empty), ("full", full)):
        out["tipping"][k] = [round(tip_angle(c, p, h), 2) for h in out["tipping"]["heading_deg"]]
        for way, h in (("sideways", 0), ("forwards", 270), ("backwards", 90)):
            check(f"Tipping angle, {way}, bin {k}", tip_angle(c, p, h), "deg", need, "min",
                  "The robot tips over when its centre of weight is no longer above the rectangle between the four points where its wheels touch the ground. "
                  f"It has to stand a slope of {A['steepest']:.0f}°, one wheel on a {A['bump']:.0f} mm bump and a hard stop, all three at once. The limit adds up the angles of these three.", 1)

    # driving and steering
    for sl in (0, 10):
        check(f"Drive torque per wheel, {sl} deg, bin full", drive_torque(p, full[0], A["grass_drag"], sl), "N.m", small["rated"], "max",
              f"The force that rolls the robot through short grass, about {A['grass_drag']:.0%} of its weight,{' plus the force that pushes it up the slope,' if sl else ''} shared by four wheels, times the radius of a wheel. {lasting}.", 3)
    check("Drive torque per wheel, 15 deg, long grass, bin full", drive_torque(p, full[0], 0.3, 15), "N.m", small["stall"] / 2, "max",
          "The force that rolls the robot through long grass, about 30% of its weight, plus the force that pushes it up the slope, shared by four wheels, times the radius of a wheel. "
          "This is more than the maker allows for lasting work, so it is for short climbs only. The limit is half the torque at which the servo stalls, because a climb lasts longer than a second or two.", 3)
    check("Drive speed on the worst slope", rpm(small, drive_torque(p, full[0], 0.3, 15)) * pi * w["d"] / 60000, "m/s", p["mission"]["search_speed_mps"], "min", "A servo turns slower the harder it has to work. This is what is left of its top speed on a 15° climb through long grass with a full bin, on a straight line between the maker's speed without load and standstill. "
          "The limit is the speed at which the robot searches.")
    check("Grip needed to climb 15 deg", tan(radians(15)), "-", A["wheel_grip"], "max", f"A slope of 15° rises {tan(radians(15)):.2f} m for every metre forward. With all four wheels driven, the tyres need at least that much grip, measured as a share of the weight on them. The limit is an assumed grip on damp grass.")
    check("Steering torque, wheel standing still", scrub_torque(p, full[0]), "N.m", small["rated"], "max", f"A wheel that turns on the spot rubs over the grass. This is its share of the weight, times a high grip of 0.6, times the average distance of the rubbing tyre from the middle it turns about. {lasting}.", 3)
    check("Steering angle to point a wheel at the screw", degrees(atan2(w["x"], w["y"])), "deg", w["steer_limit_deg"], "max", f"Each wheel turns about an upright axis {w['x']:.0f} mm to the side of the corkscrew and {w['y']:.0f} mm in front of it or behind it. The angle follows from these two lengths. Turned further than the limit, a tyre would touch the bumper.", 1)
    share = 0.25 * (1 + abs(full[2]) / w["y"]) * (1 + abs(full[1]) / w["x"])
    check("Wheel pressure on young lawn", share * full[0] / 1000 * G / (w["width"] * patch_len(p)) * 1000, "kPa", 5.14 * p["soil"]["shear_kpa"][0] / A["soil_safety"], "max",
          "The weight on the wheel that carries most, with a full bin, divided by the area where its tyre touches the ground. "
          f"The limit is a textbook rule: soft ground gives way at 5.14 times its shear strength, which is {p['soil']['shear_kpa'][0]:.0f} kPa for a young lawn. That is divided by {A['soil_safety']:.0f} to leave room.", 1)

    # foot
    weight = empty[0] / 1000 * G
    tall = p["foot"]["fin_height"]
    for name, kpa in (("young", p["soil"]["shear_kpa"][0]), ("moist", p["soil"]["shear_kpa"][1])):
        worst = max(crank_torque(p, fin_push(p, kpa, tall - left), left) for left in np.linspace(0.1, tall, 60))
        check(f"Foot crank, pressing the fins in, {name}", worst, "N.m", small["rated"], "max", f"Soil with a shear strength of {kpa:.0f} kPa resists the thin edge of a fin with 9 times that and rubs along its sides with half of it, a textbook rule. "
              f"The crank turns this push into torque, and its lever arm gets shorter towards the bottom. The value is the highest on the way down. {lasting}.", 3)
    check("Foot crank, robot standing on its fins", crank_torque(p, weight, tall), "N.m", A["peak"] * small["stall"], "max", f"If the ground does not let the fins in, the crank has to lift the whole weight of the robot, with {tall:.0f} mm still to go. The limit is {A['peak']:.0%} of the torque at which the servo stalls, which it may give for a second or two.", 3)
    check("Push that sinks the fins, moist", fin_push(p, p["soil"]["shear_kpa"][1], tall), "N", weight, "max", f"The push that drives all {p['foot']['fins']} fins {tall:.0f} mm deep into the turf: 9 times the soil's shear strength under their edges and half of it along their sides. The limit is the robot's own weight. Above it, the foot would lift the wheels instead of sinking in.", 1)

    # one pull; loads from the simulation
    moist = next(r for r in sim["grid"] if r["k_soil"] == "moist" and r["k_slope"] == 0)
    for sl, way in ((0, "level"), (10, "10 deg downhill")):
        q = next(r for r in sim["start_by_hand"] if r["mass_g"] == min((x["mass_g"] for x in sim["start_by_hand"]), key=lambda m: abs(m - empty[0]))
                 and r["slope"] == sl and r["heading"] == "down" and r["soil"] == "moist")
        check(f"Weight against the first turn's push, moist, {way}", q["before_wheels_lift_n"] / q["need_n"], "x", A["soil_doubt"], "min",
              f"Worked out from the robot's weight and where it sits: the push on the corkscrew that would take the load off its front or rear wheels, divided by the push that the first turn needs. Below 1 the wheels would lift. "
              f"{A['soil_doubt']} is wanted, because the soil figures are only good to about a factor of two.")
    turn = min((r for r in sim["grid"] if r["k_soil"] == "moist" and r["k_slope"] <= 10), key=lambda r: r["hold_over_twist"])
    check("Hold against being turned by its own screw, moist", turn["hold_over_twist"], "x", A["soil_doubt"], "min",
          "From the pull simulation: the twist that fins, foot and wheels can hold, divided by the twist that the soil puts on the screw. It is taken at the worst moment of a pull, in the worst direction on slopes up to 10°. "
          f"Below 1 the robot turns instead of the screw. {A['soil_doubt']} is wanted, because the soil figures are only good to about a factor of two.")
    bumps = [r for r in sim["uneven"] if r["foot"] == "fixed stroke" and r["bump_mm"] == 3]
    check("The same turn in degrees, ground 3 mm higher under the foot", bumps[0]["yaw_deg"], "deg", p["pull"]["yaw_limit"], "max",
          "From the pull simulation, in moist soil on level ground, with the ground under the foot 3 mm higher than under the wheels. The foot then carries weight that the wheels need for their grip. "
          "The limit is the turn at which the program stops a pull.")
    check("Screw servo torque, moist, at full depth", moist["servo_nm"], "N.m", sc["spindle_limit"], "max", "The highest torque during one simulated pull in moist soil on level ground, down to full depth. The limit is the one that the robot's own program sets for this servo, to spare the printed gear teeth.")
    check("Screw servo speed left at that torque, low battery", rpm(spin, moist["servo_nm"], low) / sc["gear"], "rpm", None, "info", f"A servo turns slower the harder it has to work and the emptier the battery is; this is for {low:.1f} V. The program asks for {p['pull']['rpm']} turns a minute. The lift follows the turns really made, so a slower screw only takes longer.", 1)
    ph = sim["drives"]["phases"]
    rms = sqrt(sum(q["servo_nm"] ** 2 * q["seconds"] for q in ph) / sum(q["seconds"] for q in ph))
    check("Screw servo torque averaged over a pull", rms, "N.m", spin["rated"], "max", f"The servo's torque in every phase of one simulated pull, averaged over time. The heavy phases count more (it is a root mean square), because they heat the motor most. {lasting}.")
    pull_n = max(r["pull_n"] for r in sim["root"])
    each = screw_torque(p, pull_n / 2)
    lift_rated = (spin["rated"] / spin["stall"] + small["rated"] / small["stall"]) / 2 * lift["stall"]
    check("Lift torque per screw, moist, thick root", each, "N.m", lift_rated, "max", f"The pull of the thickest root in the simulations, shared by two lead screws, turned into torque through the slope of their thread and a friction of {A['screw_mu']}. "
          "The maker gives no figure for lasting work with this servo, so the limit is a guess. It is the same share of the stall torque as the maker of the other two kinds of servo allows.", 3)
    check("Torque turning a lead screw back if power is lost", back_torque(p, pull_n / 2), "N.m", lift["no_load_a"] / lift["stall_a"] * lift["stall"], "max",
          "The thread is too steep to hold a load by itself. If the power goes while a thick root hangs on the screw, the pull tries to turn each lead screw backwards with this torque; a well greased thread is the bad case. "
          "The limit is the friction inside the servo, guessed from the current it draws without load.", 3)
    check("Lift pushing on a trapped finger, blunt parts only", 2 * push_force(p, p["lift"]["push_limit"]), "N", A["finger_n"], "max",
          "What both lead screws push with together, if their threads are well greased, at the low torque limit that holds wherever the corkscrew's tip is above the ground. "
          "The limit is the lasting force on a trapped limb that the safety standard for robot mowers, EN 50636-2-107, allows for a blunt part. It does not cover the tip of the corkscrew, which is a sharp 6 mm wire. "
          "The program also lets go when the lift stands still for 0.4 s or somebody touches the robot. The servo's own friction comes on top of its setting and still has to be measured.", best="warn")
    check("Lift tipping a big wet plug over the bin at the same limit", tip_force(p), "N", 2 * push_force(p, p["lift"]["push_limit"], low=False), "max",
          f"The weight of everything that hangs on the lift, plus the force that tips the screw back with {A['plug_g']:.0f} g of wet soil on it, at the end of the tipping, where the lever is shortest. "
          "The limit is what both lead screws push with at the low torque limit that is there for fingers, if the threads have little grease.")
    check("Lift still pushes the first turn in, firm soil", 2 * push_force(p, p["lift"]["push_limit"], low=False), "N", max(p["soil"]["start_push"]), "min", "What both lead screws push with at the low torque limit that is there for fingers, if the threads have little grease. The limit is the push that the first turn of the corkscrew needs in firm soil.")
    euler = pi ** 2 * 200e3 * pi * A["screw_root_d"] ** 4 / 64 / A["screw_free_len"] ** 2
    check("Lead screw buckling load over load", euler / (pull_n / 2), "x", 4.0, "min", f"The load at which a thin rod bends out sideways, by the textbook formula for a rod {A['screw_free_len']:.0f} mm long and {A['screw_root_d']} mm thick that is free to turn at both ends, divided by half the pull of a thick root. At least 4 times is wanted.", 1)
    g = p["gears"]
    check("Tooth stress, screw gears at the torque limit", tooth_stress(sc["spindle_limit"], g["screw_module"], g["screw_small"], g["screw_width"], g["screw_shape"]), "MPa", A["tooth_mpa"], "max", f"A tooth of the smaller gear, treated as a short beam that is held at its root (a textbook formula), with the servo at the torque limit that the program sets. Only {A['face_fit']:.0%} of its width is taken to carry, because printed teeth do not touch along their whole width. {wet_nylon}.", 1)
    check("Tooth stress, paddle gears, servo stalled", tooth_stress(small["stall"], g["paddle_module"], g["paddle_small"], g["paddle_width"], g["paddle_shape"]), "MPa", A["tooth_mpa"], "max", f"A tooth of the smaller gear, treated as a short beam that is held at its root (a textbook formula), with the servo pushing until it stalls. Only {A['face_fit']:.0%} of its width is taken to carry, because printed teeth do not touch along their whole width. {wet_nylon}.", 1)
    # the printed parts that replaced turned metal ones, at the most the firmware lets the servos do, both at once
    most_pull, most_twist = 2 * push_force(p, p["lift"]["pull_limit"]), sc["spindle_limit"] * sc["gear"]
    sh = p["shaft"]
    check("Most the lift can pull with, both servos at their limit", most_pull, "N", None, "info", "What both lead screws pull with at the torque limit of their servos, with well greased threads. A pull in moist soil needs about a quarter of it.", 0)
    check("Printed screw shaft, pull between its layers", shaft_stress(p, most_pull, most_twist), "MPa", A["nylon_layers_mpa"], "max", f"Pull and twist together at the bolt hole, where the shaft is weakest, {both}. {layers}.", 1)
    check("Cross bolt pressing on the printed shaft", bolt_squeeze(p, most_pull, most_twist), "MPa", A["nylon_mpa"], "max", f"The steel bolt that locks the corkscrew, and its nut, press on the softer nylon around them, {both}. {wet_nylon}.", 1)
    check("Cross bolt, shear", bolt_shear(p, most_pull, most_twist), "MPa", A["bolt_shear_mpa"], "max", f"The stainless steel bolt, {p['shaft']['bolt_d']:.0f} mm thick, that locks the corkscrew. Pull and twist try to cut it through on both sides of the corkscrew's shank, {both}. The limit is 60% of the pull at which this steel begins to stretch for good, divided by 1.5.", 0)
    check("Bearing under the screw's gear", most_pull, "N", A["bearing_n"], "max", "The most that both lift servos can pull with goes along the shaft into this ball bearing, type 6804. The limit is half the load that the bearing is rated for at rest.", 0)
    cr = p["cradle"]
    check("Pivot pin in the printed cradle, load it can carry", pin_holds(cr["pin_d"], cr["pin_in_cradle"], cr["pin_to_shoe"], A["nylon_mpa"]), "N", most_pull / 2, "min", "The load at which a stiff pin starts to tilt in its printed hole, because the wet nylon at the edge of the hole gives way. Each of the two pins carries half of the most that the lift can pull, and that half is the limit.", 0)
    check("How far the corkscrew's tip can swing in its guides", 2 * cr["guide_play"] / cr["guides_apart"] * cr["tip_below"], "mm", None, "info", "If both guide pins lie at the far side of their grooves. The weight of the screw always leans it to the same side.", 1)
    wall, high = cr["guide_wall"]
    side = A["side_n"] * cr["tip_below"] / cr["guides_apart"]
    check("Wall of a guide's groove, side push at the tip", side * high / 2 / ((cr["guide_pin_d"] + high) * wall ** 2 / 6), "MPa", A["nylon_layers_mpa"], "max", f"A push of {A['side_n']:.0f} N on the corkscrew's tip is assumed, from a stone or a root. The long lever makes {side:.0f} N of it at the guide pin, which bends the thin wall of the groove between its printed layers. {layers}.", 1)
    rod_d, floor = sh["rod_foot"]
    check("Printed foot of a lead screw, punched through", most_pull / 2 / (pi * rod_d * floor), "MPa", A["nylon_shear_mpa"], "max", f"Half of the most that the lift can pull presses one lead screw on a printed floor {floor} mm thick. The glue along the rod helps, but it is left out. The limit is worked out from the strength of wet nylon, because its maker gives no figure for this.", 1)
    check("Toothed sleeve glued into the motor's gear", ring_shear(sc["spindle_limit"], *sh["motor_sleeve"]), "MPa", A["epoxy_shear_mpa"], "max", "The glue alone, with the servo at its torque limit. The notches in the gear and the grooves in the sleeve help as well, but they are left out. The limit is half of what the maker of the glue states.", 1)
    d, deep = sh["crank_teeth"]
    check("Servo teeth pressed into the foot crank, servo stalled", small["stall"] * 1000 / (25 * A["tooth_bite"] * deep * d / 2), "MPa", A["nylon_mpa"], "max", f"The hole in the crank is printed a little too small on purpose, so that the 25 fine teeth of the servo's shaft cut {A['tooth_bite']} mm into it. Together these teeth pass on the torque at which the servo stalls. {wet_nylon}.", 1)
    at_screw = sc["release_limit"] * sc["gear"] * 0.9
    leaf = sc["leaf"]
    hold = at_screw * 1000 / leaf["reach"]
    check("Leaf of the release disc, bending", hold * leaf["offset"] / (leaf["tall"] * leaf["wide"] ** 2 / 6) + hold / (leaf["tall"] * leaf["wide"]), "MPa", A["tooth_mpa"], "max", f"The disc pushes the weed off with a thin leaf. This is the force on the end of the leaf at the torque limit for that job, times its distance from the leaf's root, plus the squeeze along the leaf. {wet_nylon}.", 1)
    for how, share in (("half its strength", 0.5), ("nearly all its strength", 0.8)):
        check(f"Winding off a whole plug of moist soil that sticks with {how}", plug_torque(p, share * p["soil"]["shear_kpa"][1]), "N.m", at_screw, "max",
              f"The soil is taken to stick along the inside of the coil and across its lower end with {share:.0%} of its strength, with nothing shaken off before. "
              "The limit is the torque at the corkscrew that the program allows for this job. How strongly soil really sticks to the coil is not known.")
    slope = degrees(atan(sc["pitch"] / (pi * (sc["outside_d"] - sc["wire_d"]))))
    need = (sc["outside_d"] - sc["wire_d"]) / 2 * tan(radians(degrees(atan(A["disc_mu"])) - slope))
    check("Turf holding the release disc while the screw winds in", A["turf_mu"] * p["foot"]["inside_d"] / 4 / need, "x", 1.0, "min", f"The disc must stand still on the turf while the corkscrew's wire slides through it. This is how strongly the turf holds the disc, divided by how strongly the wire tries to take it along. Below 1 the disc turns too. The friction is assumed: {A['turf_mu']} on turf and {A['disc_mu']} on the wire.", 1)
    sweep = p["bin"]["sweep_nm"] / (g["paddle_large"] / g["paddle_small"] * 0.95)
    check("Paddle servo while sweeping the bin out", sweep, "N.m", A["peak"] * small["stall"], "max", f"The paddle sweeps with {p['bin']['sweep_nm']} Nm. The gears divide that by {g['paddle_large'] / g['paddle_small']:g}, and 5% is lost in them. The limit is {A['peak']:.0%} of the torque at which the servo stalls, which it may give for the second or two of a stroke.", 3)
    check("Paddle torque with the servo at its rated torque", small["rated"] * g["paddle_large"] / g["paddle_small"] * 0.95, "N.m", p["bin"]["pack_nm"], "min", f"The torque that the maker allows the servo for lasting work, times {g['paddle_large'] / g['paddle_small']:g} through the gears, less 5% that is lost in them. The limit is the torque with which the paddle presses the weeds together.")

    # currents
    climb, turn = amps(small, drive_torque(p, full[0], 0.3, 15)), amps(small, scrub_torque(p, full[0]))
    rated = amps(small, small["rated"])
    out["rail_6v_a"] = {"driving on level grass": round(4 * amps(small, drive_torque(p, full[0], A["grass_drag"], 0)), 2), "steering all four, standing": round(4 * turn, 2),
                        "climbing 15 deg while steering": round(4 * (climb + turn), 2), "four servos starting at once": round(4 * small["stall_a"], 2),
                        "all ten at rated torque": round(10 * rated, 2), "all ten stalled": round(10 * small["stall_a"], 2)}
    check("6 V rail, climbing 15 deg while steering", 4 * (climb + turn), "A", A["rail_a"], "max", "Four servos drive the robot up through long grass with a full bin while four more turn the wheels. The current of each follows from its torque, in a straight line between the maker's figures without load and at a stall. The limit is what the 6 V supply can give.")
    check("6 V rail, four servos starting at once", 4 * small["stall_a"], "A", A["rail_a"], "max", "For a moment, a servo that starts draws as much current as one that is stalled. This is four times that. The limit is what the 6 V supply can give, so the program starts the small servos in groups of four at most.")
    base = sum(p["electronics_w"].values()) / p["battery"]["converter"] / low
    fault = spin["stall_a"] + 2 * lift["stall_a"] + A["rail_a"] * small["volts"] / p["battery"]["converter"] / low + base
    check("Battery current, everything stalled", fault, "A", A["board_a"], "max", f"The servos of the corkscrew and of the lift stalled, the 6 V supply giving all it can, and the electronics, with the battery nearly empty at {low:.1f} V. The limit is the lasting current of the battery's protection board, from its shop page.", 1)
    out["never_together"] = [
        "Screw and drive wheels: the screw may turn only with the wheels stopped.",
        f"More than {int(A['rail_a'] // small['stall_a'])} small servos starting at the same moment: start drive, then steering, then foot or paddle.",
        "Lift power off while the screw is loaded: the lead screws do not hold by themselves."]

    # energy
    joules, pull_s = top_joules(sim)
    wh, hours = energy(p, empty[0] + A["full_bin_g"] / 3, joules, pull_s)
    use, bat, span = sum(wh.values()), p["battery"], p["mission"]["hours"]
    have = {f"{age}, {t} C": bat["wh"] * bat["usable"] * (bat["aged"] if age == "aged" else 1) * (A["cold"] if t == 5 else 1) for age in ("new", "aged") for t in (20, 5)}
    out["energy"] = {"use_wh": {k: round(v, 2) for k, v in wh.items()}, "total_wh": round(use, 1), "average_w": round(use / span, 1),
                     "hours": {k: round(v, 2) for k, v in hours.items()}, "joules_per_pull": round(joules), "seconds_per_pull": round(pull_s, 1),
                     "available_wh": {k: round(v, 1) for k, v in have.items()}, "run_hours": {k: round(span * v / use, 2) for k, v in have.items()}}
    def left(age, t):
        lost = [f"{bat['aged']:.0%} because it is worn"] * (age == "aged") + [f"{A['cold']:.0%} because of the cold"] * (t == "5 C")
        return f"The energy in the battery{', reduced to ' if lost else ''}{' and again to '.join(lost)}, without the {1 - bat['usable']:.0%} that stays in reserve"
    for k, v in have.items():
        check(f"Run time, {k.split(',')[0]} battery,{k.split(',')[1]}", span * v / use, "h", span, "min", f"{left(*k.split(', '))}, divided by the average power of two hours with {A['pulls']} pulls in moist soil.")
    hard, _ = energy(p, full[0], joules, pull_s, drag=0.3)
    check("Run time, aged battery, 5 C, long grass", span * have["aged, 5 C"] / sum(hard.values()), "h", span, "min", f"{left('aged', '5 C')}, divided by the average power if the grass is long and the bin is full all the time. Rolling then takes 30% of the robot's weight instead of {A['grass_drag']:.0%}.")

    doubled = dict(wh)
    for k in ("camera and computer", "other electronics, servos standing by"):
        doubled[k] *= 2
    check("Run time, new battery, 20 C, electronics drawing twice as much", span * have["new, 20 C"] / sum(doubled.values()), "h", span, "min", f"{left('new', '20 C')}, divided by the average power if camera, computer and the other electronics draw twice as much as we think. What they draw is an estimate, and it makes {sum(wh[k] for k in ('camera and computer', 'other electronics, servos standing by')) / use:.0%} of all the energy.")

    # price
    part_rows, unknown = prices()
    out["prices"] = {"rows": part_rows, "total_gbp": round(sum(r["gbp"] for r in part_rows)), "cheaper_total_gbp": round(sum(r["cheaper_gbp"] for r in part_rows)), "not_priced": unknown}
    check("Price of the listed parts", out["prices"]["total_gbp"], "GBP", None, "info", "Shop prices read on 22 to 24 December 2026, with VAT. Postage is left out, and so are the parts that no price was found for.", 0)
    check("Price of the cheaper variant", out["prices"]["cheaper_total_gbp"], "GBP", None, "info", "With a satellite receiver for two bands that has its own antenna, and a smaller controller board.", 0)
    out["assumed"] = {k: {"value": v, "why": why} for k, (v, why) in ASSUME.items()}
    return {"checks": checks, **out}


def top_joules(sim):
    """Energy and seconds of one whole pull, without the electronics, which are counted for the whole mission."""
    ph = sim["drives"]["phases"]
    return sum(q["joules_without_electronics"] for q in ph), sum(q["seconds"] for q in ph)


def show(r):
    print(f"{'check':<60}{'value':>10} {'limit':>13}  result")
    for c in r["checks"]:
        lim = "" if c["limit"] is None else {"max": "<= ", "min": ">= "}[c["side"]] + f"{c['limit']:g}"
        print(f"{c['name']:<60}{c['value']:>10g} {lim:>13}  {c['status']:<5}{c['unit']}")
    print("\nParts read from shops, pounds")
    for q in r["prices"]["rows"]:
        print(f"  {q['qty']:>2} x {q['part']:<55}{q['gbp']:>8.2f}   cheaper {q['cheaper_gbp']:>8.2f}")
    print(json.dumps(r["energy"], indent=1))


if __name__ == "__main__":
    result = run()
    (HERE / "budget.json").write_text(json.dumps(result, indent=1) + "\n")
    show(result)
