"""Hands the robot to the KnuckleSandwich studio: one folder, laid out like the output of the joint pipeline.

    uv run python robots/dentist/studio.py            writes build/the-dentist/v1/ and adds the robot to build/index.json
    uv run knuckle open                               the studio, with the robot next to the joints

Every number comes from params.toml or from a result file of budget/, pull/, mission/, handover/ or cad/. This file only says what each one is called,
which parts it is about and what leans on it. Nothing here has been measured on a real robot, and the studio says so on every page.
"""
import argparse
import json
import re
import shutil
import statistics as st
import sys
import tomllib
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "budget"))
import budget as B  # noqa: E402

sys.path.insert(0, str(HERE))
from autopilot.config import Config  # noqa: E402

from knuckle.schema import Ask, Check, DesignIntent, Entity, Manifest, Part  # noqa: E402
from knuckle.store import Store, read_json, write_json  # noqa: E402

DESIGN, VARIANT, TITLE = "the-dentist", "v1", "The Dentist"
BRIEF = ("A robot for the garden, as small as possible, that takes dandelions out of a lawn with a corkscrew. Full autonomy, don't leave weeds on the floor, "
         "be gentle on the soil, two hours of battery life. Every part it needs made comes out of a Bambu Lab X1C.")
LAYER = {  # weight of every slab: which parts lie in it; the same rules as studio/src/data/kinds/robot.ts, first match wins
    "load": r"(coil|shaft|disc|cap$|cradle|screw_motor|motor_gear$|sleeve|lower_race$|upper_race$|nuts|pivot_pins|guide_pins|shoe_)",
    "output": r"(foot|side_|mast_top|guide_|crank|shim|screws|thrust|top_bearings|lift_motors|screw_gears|rod_feet|cover_|motor_gears|fins|flaps)",
    "reducer": r"(bin|rear_door|door_|paddle)", "board": r"(battery|bands|plungers|tongue|plug_holder|power)",
    "bay": r"(eye|board_wall|pi$|motor_board|rtk|face|pupils|lamps|range_|tool_plug|antenna|stalk)", "cap": r"(shell|soft_mounts|bumper|start|stop)", "motor": r""}
APART = {  # mm: how the parts move away from each other when the robot is pulled apart
    "cap": (0, 0, 500), "load": (110, 0, 270), "output": (0, 0, 130), "reducer": (0, 190, 60), "bay": (0, -170, 90), "motor": (0, 0, -90), "board": (0, -200, -60)}
WORDS = {  # part names that the file names do not give away
    "tub": "Chassis", "deck": "Deck", "bin": "Weed bin", "rear_door": "Back door of the bin", "door_key": "Hinge and latch of the back door", "door_lever": "Lever that opens the back door",
    "battery": "Battery, three cells", "battery_case": "Battery case", "battery_lid": "Lid of the battery case", "plug_holder": "Holder of the battery plug", "bands": "Charging contact", "battery_socket": "Battery socket", "battery_plug": "Battery plug", "plungers": "Spring catch of the battery", "tongue": "Red tongue to pull the battery out",
    "knuckle_r": "Steering arm, right", "knuckle_l": "Steering arm, left", "rims": "Wheel", "tyres": "Tyre", "drive": "Drive servo", "steer": "Steering servo", "lower_races": "Steering bearing, lower",
    "upper_races": "Steering bearing, upper", "foot": "Foot ring", "side_r": "Side plate of the tower, right", "side_l": "Side plate of the tower, left", "mast_top": "Top of the tower",
    "guide_r": "Upright guide", "guide_l": "Tipping guide", "crank": "Crank that lowers the foot", "crank_servo": "Servo for the foot", "shim": "Servo shim", "screws": "Lead screw", "thrust": "Thrust bearing",
    "top_bearings": "Top bearing of a lead screw", "lift_motors": "Lift servo", "screw_gears": "Gear on a lead screw", "rod_feet": "Foot of a lead screw", "cover_r": "Gear cover, right", "cover_l": "Gear cover, left",
    "motor_gears": "Gear on a lift servo", "fins": "Steel fin", "flaps": "Feeler flap", "shoe_r": "Lift shoe, right", "shoe_l": "Lift shoe, left", "cradle": "Screw cradle", "cap": "Cap of the cradle", "nuts": "Brass lift nut",
    "pivot_pins": "Pivot pin", "guide_pins": "Guide pin", "screw_motor": "Corkscrew servo", "shaft": "Corkscrew shaft with its gear", "coil": "Corkscrew, bought", "lower_race": "Bearing that takes the pull",
    "upper_race": "Bearing at the top of the shaft", "motor_gear": "Gear on the corkscrew servo", "sleeve": "Toothed sleeve, bought", "disc": "Release disc", "paddle": "Paddle", "paddle_sector": "Paddle gear", "paddle_pinion": "Paddle pinion",
    "paddle_servo": "Paddle servo", "shell": "Shell", "bumper": "Front bumper", "eye": "Camera", "eye_mount": "Camera housing", "board_wall": "Wall for the boards", "pi": "Computer (Pi Zero 2 W)", "motor_board": "Safety and motor board",
    "rtk": "Satellite receiver", "stalk": "Antenna stalk", "stop": "Red stop button", "face": "Face plate", "pupils": "Pupil", "antenna": "Satellite antenna", "antenna_root": "Root of the antenna stalk", "antenna_leaves": "Leaves on the stalk",
    "antenna_cap": "Antenna adapter", "lamps": "Lamp", "range_r": "Range sensor, right", "range_l": "Range sensor, left", "soft_mounts": "Soft mount of the shell", "start": "Green start button", "power": "Power board", "tool_plug": "Plug of the tool tower"}

# the numbers people ask about: path in params.toml -> title, unit, where it comes from (e estimate, d datasheet, c calculated or simulated), note
PARAMS = {
    "screw.outside_d": ("Width of the corkscrew", "mm", "d", "The only size the shop states. Measure the rest on the part before printing anything."),
    "screw.inside_d": ("Room inside the coil", "mm", "e", "The shop doesn't say. Measure it on the part."), "screw.pitch": ("Pitch of the corkscrew", "mm", "e", "The shop doesn't say. Measure it on the part."),
    "screw.wire_d": ("Wire of the corkscrew", "mm", "e", "The shop doesn't say. Measure it on the part."), "screw.spindle_limit": ("Torque limit of the corkscrew servo", "Nm", "c", "More would overload the printed gear teeth when they are damp."),
    "screw.release_limit": ("Torque limit while a weed is pushed off", "Nm", "c", "More would bend the leaf of the release disc too far."), "screw.gear": ("Gear ratio to the corkscrew", ": 1", "c", ""),
    "pull.to": ("Depth of a pull", "mm", "c", "Any deeper, and the soil rising inside the coil would hit the release disc."), "pull.max_shear_kpa": ("Firmest soil it works in", "kPa", "c", "In firmer soil it tries, notices that it turns, and gives up. Shear strength, as a hand vane tester reads it."),
    "pull.max_slope_deg": ("Steepest slope it pulls on", "deg", "c", "It may drive on steeper ground, up to 15°, but doesn't pull there."), "pull.lag": ("How much slower the feed is than the pitch", "", "c", "This is what makes the corkscrew pull the robot down."),
    "body.length": ("Length", "mm", "c", "With the hood of the camera."), "body.width": ("Width", "mm", "c", ""), "body.height": ("Height without the antenna", "mm", "c", ""), "body.antenna_height": ("Height of the antenna", "mm", "e", "Field reports put the practical minimum for a reliable position near 50 cm."),
    "body.belly": ("Ground clearance", "mm", "c", ""), "wheel.d": ("Wheel diameter", "mm", "c", ""), "wheel.width": ("Tyre width", "mm", "c", ""), "foot.fin_height": ("How deep the fins stand in the turf", "mm", "c", "They stop the robot from turning round its own screw."),
    "lift.push_limit": ("Torque limit of the lift going down", "Nm", "c", "Per servo. Must not crush a finger."), "lift.pull_limit": ("Torque limit of the lift going up", "Nm", "c", "Per servo."), "tip.deg": ("How far the screw tips over the bin", "deg", "c", ""),
    "bin.litres": ("Room in the bin", "l", "c", ""), "bin.max_weeds": ("Weeds per load", "", "c", "Then it drives to the mat and empties itself."),
    "battery.wh": ("Energy in the battery", "Wh", "d", "The maker's guaranteed minimum for three cells."), "battery.usable": ("Share of the battery that is used", "", "e", "A fifth stays in reserve."), "battery.mass": ("Weight of the cells", "g", "d", ""),
    "electronics_w.camera_and_computer": ("Camera and computer draw", "W", "e", "Read from other people's measurements; ours may draw more."), "camera.crown_error_mm": ("Aiming error of the closest student robot", "mm", "v", "Reported by its builders. Ours has to do better: 5 mm is assumed."),
    "mission.search_speed_mps": ("Speed while searching", "m/s", "e", ""), "mission.lane": ("Width of a pass", "m", "e", ""), "mission.keep_out": ("Distance kept from beds and paths", "m", "e", ""),
    "gears.screw_width": ("Width of the corkscrew gears", "mm", "c", ""), "shaft.outside_d": ("Diameter of the printed shaft", "mm", "c", ""), "shaft.shank": ("Shank of the corkscrew", "mm", "e", "A guess until it is measured on the part."),
}
CONF = dict(e="estimate", d="datasheet", c="calculated", v="vendor")

# every check of the budget: start of its name -> id, domain, what it is about, and what it means for you
CHECKS = [
    ("Weight, bin empty", "balance.weight", "mechanical", "part:tub part:deck part:shell", "A lighter robot would not help, because the weight holds it down while the screw starts."),
    ("Tipping angle, sideways, bin empty", "balance.tip_side", "mechanical", "param:wheel.d param:body.width part:tub", ""),
    ("Tipping angle, forwards, bin empty", "balance.tip", "mechanical", "param:body.height part:battery part:tub", "The robot tips forwards first, because the battery sits in the nose."),
    ("Tipping angle, backwards, bin empty", "balance.tip_back", "mechanical", "param:body.height part:tub", ""),
    ("Tipping angle, sideways, bin full", "balance.tip_side_full", "mechanical", "param:body.width part:bin", ""),
    ("Tipping angle, forwards, bin full", "balance.tip_front_full", "mechanical", "part:battery part:bin", ""),
    ("Tipping angle, backwards, bin full", "balance.tip_back_full", "mechanical", "part:bin param:bin.litres", "A full bin of wet weeds pulls it backwards."),
    ("Drive torque per wheel, 0 deg", "drive.level", "mechanical", "part:drive_1 param:wheel.d", ""),
    ("Drive torque per wheel, 10 deg", "drive.slope", "mechanical", "part:drive_1 param:wheel.d", "Fine for hours, with little to spare."),
    ("Drive torque per wheel, 15 deg", "drive.worst", "mechanical", "part:drive_1 param:wheel.d", "Fine for a short climb through long grass, but the servo can't keep it up for hours."),
    ("Drive speed on the worst slope", "drive.speed", "mechanical", "part:drive_1 param:mission.search_speed_mps", ""),
    ("Grip needed to climb", "drive.grip", "mechanical", "part:tyres_1", ""),
    ("Steering torque", "drive.steer", "mechanical", "part:steer_1 part:tyres_1", ""),
    ("Steering angle", "wheel.steer_angle", "mechanical", "part:knuckle_r_1 part:tyres_1", "The wheels turn just far enough to point at the screw."),
    ("Wheel pressure on young lawn", "wheel.pressure", "mechanical", "part:tyres_1 param:wheel.width param:body.width", "The limit is what young turf can carry without giving way."),
    ("Foot crank, pressing the fins in, young", "foot.crank_young", "mechanical", "part:crank part:fins_1", ""),
    ("Foot crank, pressing the fins in, moist", "foot.crank", "mechanical", "part:crank part:fins_1 param:foot.fin_height", "The little servo is just strong enough to press the four fins into moist turf."),
    ("Foot crank, robot standing on its fins", "foot.crank_stands", "mechanical", "part:crank part:crank_servo part:fins_1", "On ground so firm that the fins do not go in, the servo cannot lift the robot. It gives up on that weed and drives on."),
    ("Push that sinks the fins", "foot.push", "mechanical", "part:fins_1 param:foot.fin_height", ""),
    ("Weight against the first turn's push, moist, level", "pull.first_turn", "mechanical", "part:coil param:pull.max_shear_kpa part:tub", "The first turn has to be pushed into the ground, and the robot's weight is all there is to push against. It works in simulation, with less room than wanted."),
    ("Weight against the first turn's push, moist, 10 deg", "pull.first_turn_slope", "mechanical", "part:coil param:pull.max_slope_deg part:tub", "Pointing downhill on a 10° slope there is almost no margin left. Softer soil or a flatter lawn leaves more."),
    ("Hold against being turned", "pull.hold", "mechanical", "part:fins_1 part:foot part:tyres_1 param:foot.fin_height", "The screw tries to turn the robot instead of itself. Fins, foot and wheels hold it, with less room than wanted."),
    ("The same turn in degrees", "pull.uneven", "mechanical", "part:foot part:fins_1", "With a 3 mm bump under the foot, the screw turns the robot further than allowed. The robot notices, stops that pull and moves on."),
    ("Screw servo torque, moist", "screw.torque", "mechanical", "part:screw_motor param:screw.spindle_limit param:pull.to", "In the firmest soil it is made for the servo runs close to the limit that protects the gears."),
    ("Screw servo torque averaged", "screw.torque_mean", "thermal", "part:screw_motor", ""),
    ("Lift torque per screw", "lift.torque", "mechanical", "part:lift_motors_1 part:screws_1", ""),
    ("Torque turning a lead screw back", "lift.back", "mechanical", "part:screws_1 part:lift_motors_1", ""),
    ("Lift pushing on a trapped finger", "lift.finger", "mechanical", "part:coil part:lift_motors_1 param:lift.push_limit", "The limit is for something blunt. The corkscrew's tip is a sharp wire and can go through a hand at this force: keep hands away, always."),
    ("Lift tipping a big wet plug", "lift.tip", "mechanical", "part:cradle part:guide_l param:tip.deg", ""),
    ("Lift still pushes the first turn in", "lift.start", "mechanical", "part:lift_motors_1 param:lift.push_limit", ""),
    ("Lead screw buckling", "strength.buckling", "mechanical", "part:screws_1", ""),
    ("Tooth stress, screw gears", "strength.tooth", "mechanical", "part:shaft part:motor_gear param:screw.spindle_limit param:gears.screw_width", "The printed teeth carry almost as much as damp nylon may. The torque limit in the firmware is there for them."),
    ("Tooth stress, paddle gears", "strength.paddle_tooth", "mechanical", "part:paddle_pinion part:paddle_sector", ""),
    ("Printed screw shaft", "shaft.layers", "mechanical", "part:shaft param:shaft.outside_d", ""),
    ("Cross bolt pressing", "shaft.squeeze", "mechanical", "part:shaft param:shaft.shank", ""),
    ("Cross bolt, shear", "shaft.bolt", "mechanical", "part:shaft part:coil", ""),
    ("Bearing under the screw's gear", "shaft.bearing", "mechanical", "part:lower_race", ""),
    ("Pivot pin", "cradle.pin", "mechanical", "part:cradle part:pivot_pins_1", ""),
    ("Wall of a guide's groove", "strength.groove", "mechanical", "part:guide_l part:guide_pins_1", "A knock on the tip of the corkscrew bends the thin wall of its guide. 20 N is a guess for that knock."),
    ("Printed foot of a lead screw", "strength.rod_foot", "mechanical", "part:rod_feet_1", ""),
    ("Toothed sleeve glued", "strength.sleeve", "mechanical", "part:sleeve part:motor_gear", ""),
    ("Servo teeth pressed", "strength.crank_teeth", "mechanical", "part:crank part:crank_servo", ""),
    ("Leaf of the release disc", "strength.leaf", "mechanical", "part:disc param:screw.release_limit", "The leaf that pushes the weed off bends as far as it may at the torque limit."),
    ("Winding off a whole plug of moist soil that sticks with half", "screw.release", "mechanical", "part:disc part:screw_motor", ""),
    ("Winding off a whole plug of moist soil that sticks with nearly", "screw.release_worst", "mechanical", "part:disc part:screw_motor param:screw.release_limit", "If moist soil clings to the coil with nearly all its strength, the plug does not come off. The robot rocks the screw, then calls for help. This is the biggest open question, so try it by hand with the bought corkscrew first."),
    ("Turf holding the release disc", "screw.disc_held", "mechanical", "part:disc", ""),
    ("Paddle servo while sweeping", "bin.sweep", "mechanical", "part:paddle_servo part:paddle", ""),
    ("Paddle torque with the servo", "bin.pack", "mechanical", "part:paddle_servo part:paddle_sector", ""),
    ("6 V rail, climbing", "rail.climb", "electrical", "part:power part:drive_1 part:steer_1", ""),
    ("6 V rail, four servos", "rail.start", "electrical", "part:power part:drive_1", "Four small servos at once is the most the 6 V supply can start. The program never starts more."),
    ("Battery current", "rail.battery", "electrical", "part:battery", ""),
    ("Run time, new battery, 20 C", "battery.run_new_20", "electrical", "part:battery param:battery.wh param:energy.average", ""),
    ("Run time, new battery, 5 C", "battery.run_new_5", "electrical", "part:battery param:battery.wh param:energy.average", ""),
    ("Run time, aged battery, 20 C", "battery.run_aged_20", "electrical", "part:battery param:battery.wh param:energy.average", ""),
    ("Run time, aged battery, 5 C, long grass", "battery.run_worst", "electrical", "part:battery param:battery.wh param:energy.average", "A worn battery, a cold day and long grass together are too much for two hours."),
    ("Run time, aged battery, 5 C", "battery.run_aged_5", "electrical", "part:battery param:battery.wh param:energy.average", "A worn battery on a cold day just makes the two hours."),
    ("Run time, new battery, 20 C, electronics", "battery.run_double", "electrical", "part:battery part:pi param:electronics_w.camera_and_computer", "Even if the camera, the computer and the other electronics draw twice what we think, a new battery lasts two hours."),
]
SCENARIOS = [  # file, name in it, words on the page
    ("results", "error 5 mm, new battery", "As designed"), ("results", "error 8 mm, new battery", "Aim off by 8 mm instead of 5"), ("results", "error 5 mm, aged battery", "Worn battery"),
    ("what_if", "young lawn, 6 kPa", "Young, soft lawn"), ("what_if", "at the limit, 20 kPa", "Soil at the limit, 20 kPa"), ("what_if", "firm soil, 45 kPa", "Dry, firm soil, 45 kPa"),
    ("hard_cases", "wet, slippery grass", "Wet, slippery grass"), ("hard_cases", "poor fix along the dock side", "House wall blocks satellites"), ("hard_cases", "heavy going, aged battery", "Long grass, worn battery"), ("hard_cases", "until the reserve, new battery", "No two-hour limit")]
OTHER = ("fix limit 3 m", "two weeds per load", "without its printed mark", "no slow lift")    # cases of mission/run.py that change the design
HOLDS = {"wet, slippery grass": 11.0}      # kPa up to which the robot holds its place, where mission/run.py changes it
SOIL = {"young lawn, 6 kPa": 6.0, "at the limit, 20 kPa": 20.0, "firm soil, 45 kPa": 45.0, "heavy going, aged battery": 18.0}  # average kPa where mission/run.py changes it
RUN = ("pulled", "tried", "pulls", "first_try", "after_retry", "seen_m2", "battery_wh", "metres", "fell_on_lawn", "left_lying", "too_firm")


def read(path):
    return json.loads((HERE / path).read_text())


def margin(value, limit, sense):
    return None if value is None or not limit or sense == "info" else round((limit - value) / abs(limit) if sense == "max" else (value - limit) / abs(limit), 4)


def check(cid, domain, title, value, limit, unit, sense, status, plain, how, about, confidence="calculated", evidence="robots/dentist/budget/budget.py"):
    method = " How it was worked out: ".join(x for x in (plain, how) if x) if plain and how else plain or how
    return Check(id=f"check:{cid}", domain=domain, title=title, value=value, limit=limit, unit=unit, sense=sense, status=status, margin=margin(value, limit, sense), method=method, confidence=confidence, entities=about, evidence=evidence)


def missions():
    """All simulated outings of the design as it is, without the ones that change the design."""
    out = {}
    for file in ("results", "what_if", "hard_cases"):
        for name, d in read(f"mission/{file}.json").items():
            if isinstance(d, dict) and "runs" in d and not any(k in name for k in OTHER):
                out[name] = d["runs"]
    return out


def robot_data():
    """robot.json: what the studio's sliders need to redo the hand calculations (studio/src/data/robot/model.ts)."""
    p, result, sim = B.load(), read("budget/budget.json"), read("pull/results.json")
    joules, seconds = B.top_joules(sim)
    return dict(params=p, assume=B.A, centre=[round(v, 4) for v in B.centre(B.items(p))], parts={k: v["g"] for k, v in result["mass"]["parts"].items()}, tipping=result["tipping"], energy=result["energy"],
                crown=tomllib.loads((HERE / "mission" / "assumptions.toml").read_text())["crown"], need=read("analysis/torque_need.json"), near_look_m=Config.near_look,
                pull=dict(joules=joules, seconds=seconds, masses={k: sim["assumed"][k] for k in ("m_wheel", "m_mast", "m_carriage", "com_z", "com_y")}))


def budget_checks(result, p):
    unit = {"N.m": "Nm", "-": "", "GBP": "GBP"}
    out, extra = [], []
    for c in result["checks"]:
        hit = max((row for row in CHECKS if c["name"].startswith(row[0])), key=lambda row: len(row[0]), default=None)
        if c["side"] == "info":
            extra.append(c)
            continue
        assert hit, f"studio.py does not know the check {c['name']!r}"
        _, cid, domain, about, plain = hit
        title = re.sub(r" (\d+) deg\b", r" \1°", c["name"]).replace(" 20 C", " 20 °C").replace(" 5 C", " 5 °C").replace("The same turn in degrees", "How far the screw turns the robot")
        title = title + ", worst direction up to 10°" if cid == "pull.hold" else title
        out.append(check(cid, domain, title, c["value"], c["limit"], unit.get(c["unit"], c["unit"]), c["side"], c["status"], plain, c["method"], about.split()))
    assert len({c.id for c in out}) == len(out), "two checks share an id"
    return out, {c["name"]: c for c in extra}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=HERE.parents[1] / "build", help="the folder the studio reads")
    out = ap.parse_args().out
    here = out / DESIGN / VARIANT
    here.mkdir(parents=True, exist_ok=True)
    p, result, sim = B.load(), read("budget/budget.json"), read("pull/results.json")
    runs, plates = missions(), read("cad/plates.json")["plates"]
    design = runs["error 5 mm, new battery"]
    every = [r for rs in runs.values() for r in rs]
    handed = read("handover/results.json")["as designed"]
    checks, info = budget_checks(result, p)
    _, seconds = B.top_joules(sim)
    med = lambda k: st.median(r[k] for r in design)  # noqa: E731

    # ---- checks that the budget does not make
    fell, pulled = sum(r["fell_on_lawn"] for r in every), sum(r["pulls"] for r in every)
    lying, listed, weeds = (sum(r[k] for r in every) for k in ("left_lying", "left_lying_listed", "pulled"))
    one_in = float(format(weeds / max(1, lying), ".1g"))
    often = f"About {round(100 * lying / weeds)} in 100" if 200 * lying >= weeds else f"About 1 in {one_in:.0f}"
    slips = tomllib.loads((HERE / "mission" / "assumptions.toml").read_text())["pull"]["falls"]
    home = sum(bool(r["docked"]) for r in every)
    biggest = max(max(max(r[i::2]) - min(r[i::2]) for r in q["rings"]) for pl in plates for q in pl["parts"] for i in (0, 1))
    checks += [
        check("mission.dropped", "learning", "Pulled weeds that stay on the lawn", round(100 * lying / weeds, 2), 0, "%", "max", "fail" if lying else "pass", f"{often} pulled weeds {'stays' if ' 1 in' in often else 'stay'} on the lawn. In {fell} of {pulled:,} simulated pulls the weed slipped off the screw on the way to the bin. The robot then looks around the hole and tries once more. {lying} still lay there at the end, {listed} of them on the list it hands to its owner.",
              f"Counted in {len(every)} simulated outings, some of them in deliberately bad conditions. They assume that {slips:.1%} of the pulled weeds slip off early. A finer simulation of single weeds on their way from the screw into the bin lost {handed['lost']} of {handed['weeds']}.", ["part:disc", "part:bin", "param:mission.weeds"], evidence="robots/dentist/mission"),
        check("mission.alone", "learning", "Outings that end on the dock without help", round(100 * home / len(every), 1), 100, "%", "min", "fail" if home < len(every) else "pass", f"The other {len(every) - home} stopped and called for help, or were still on the lawn when the time was up." if home < len(every) else "None stopped and called for help.",
              f"{home} of {len(every)} simulated outings, some of them in deliberately bad conditions.", ["part:rtk", "part:antenna", "param:mission.weeds"], evidence="robots/dentist/mission"),
        check("print.fits", "print", "Largest printed part on the 256 mm bed", round(biggest, 1), 256, "mm", "max", "pass", "", "Longest side of any part on the ten plates, each one sliced for a Bambu Lab X1C.", ["part:shell"], evidence="robots/dentist/cad/plates.py"),
        check("software.detector", "learning", "Finding dandelions with the camera", None, None, "", "info", "unknown", "Nobody has written this program yet. The simulations assume that it finds most plants and that its aim scatters by about 5 mm along and across. The closest student robot reported 8.3 mm.", "", ["part:eye", "part:pi", "param:crown.error"], "unknown", "robots/dentist/README.md"),
        check("software.drivers", "learning", "Drivers for the motors and sensors", None, None, "", "info", "unknown", "Nobody has written them yet. The driving program and its safety rules have only run against simulated motors.", "", ["part:motor_board", "part:pi"], "unknown", "robots/dentist/README.md"),
        check("screw.measure", "model", "Real sizes of the corkscrew and the servos", None, None, "", "info", "unknown", "The shop only states the corkscrew's width. Measure its shank, wire and pitch, and the screw holes of the servos, before printing the parts that hold them.", "", ["part:coil", "param:shaft.shank", "param:screw.pitch", "part:screw_motor"], "unknown", "robots/dentist/README.md"),
        check("balance.review", "mechanical", "A look by somebody qualified", None, None, "", "info", "unknown", "The robot has a sharp screw, a lift that can pinch and a lithium battery, and it drives off by itself. Have someone qualified check the design before it is built or switched on.", "", ["part:coil", "part:battery", "part:stop"], "unknown", "robots/dentist/README.md"),
        check("soil.buried", "mechanical", "Cables and pipes under the lawn", None, None, "", "info", "warn", f"The corkscrew goes {p['pull']['to']:.0f} mm deep and the robot cannot feel a cable, a hose or a pipe. Keep it away from anywhere something may lie buried.", "", ["part:coil", "param:pull.to"], "unknown", "robots/dentist/README.md"),
    ]

    # ---- entities: parts from the CAD, numbers from params.toml, results
    bodies = read("cad/bodies.json")
    parts, weigh, entities = [], dict.fromkeys(LAYER, 0.0), []
    seen = set()
    for b in bodies:
        name = re.sub(r"\[(\d+)\]", lambda m: f"_{int(m[1]) + 1}", b["name"])
        if name in seen:
            continue
        seen.add(name)
        base = b["name"].split("[")[0]
        layer = next(k for k, r in LAYER.items() if re.match(r, name))
        weigh[layer] += b["grams"] or 0
        words = WORDS[base] + (f" {int(b['name'].split('[')[1][:-1]) + 1}" if "[" in b["name"] else "")
        made = b["material"] in ("PETG", "PA6-CF", "TPU", "TPU 95A")
        parts.append(Part(id=f"part:{name}", name=words, kind="printed" if made else "bought", material="" if b["material"] == "bought" else b["material"], mass_g=round(b["grams"] or 0, 1), explode=APART[layer], files=dict(glb=f"part:{name}")))
        entities.append(Entity(id=f"part:{name}", title=words, domain="mechanical", value=round(b["grams"] or 0, 1), unit="g", confidence="calculated", source="robots/dentist/cad",
                               note=f"Printed in {b['material']}." if made else "Bought." if b["material"] == "bought" else f"Cut by hand from {b['material'].lower()}."))
    for path, (title, unit, conf, note) in PARAMS.items():
        a, k = path.split(".")
        entities.append(Entity(id=f"param:{path}", title=title, domain="model", value=p[a][k], unit=unit, note=note, confidence=CONF[conf], source="robots/dentist/params.toml"))
    en = result["energy"]
    lift = max(x["pull_n"] for x in sim["grid"] if x["soil"] in ("moist", p["pull"]["max_shear_kpa"]) and x["slope"] == 0)
    results = [
        ("pull.lift", "Pull that lifts a plug of moist soil", lift, "N", "model", ["param:pull.to", "param:screw.outside_d"]),
        ("pull.lift_root", "Pull that lifts the same plug with a thick root in it", max(x["pull_n"] for x in sim["root"]), "N", "model", ["param:pull.lift"]), ("pull.seconds", "Time for one pull", round(seconds), "s", "model", ["param:pull.to", "param:screw.gear"]),
        ("lift.most", "Most the lift can pull", info["Most the lift can pull with, both servos at their limit"]["value"], "N", "mechanical", ["param:lift.pull_limit", "part:lift_motors_1"]),
        ("balance.full", "Weight with a full bin of wet weeds", info["Weight, bin full of large wet weeds"]["value"], "g", "mechanical", ["param:bin.litres"]),
        ("mission.weeds", "Weeds pulled in two hours", med("pulled"), "", "learning", ["param:pull.seconds", "param:mission.lane", "param:mission.search_speed_mps"]),
        ("mission.first_try", "Tried weeds that are out at the first try", round(100 * med("first_try"), 1), "%", "learning", ["param:crown.error", "param:screw.inside_d"]),
        ("mission.after_retry", "Tried weeds that are out after a second try", round(100 * med("after_retry"), 1), "%", "learning", ["param:mission.first_try"]),
        ("mission.area", "Lawn looked at in two hours", round(med("seen_m2")), "m²", "learning", ["param:mission.lane", "param:mission.search_speed_mps"]),
        ("energy.average", "Average power", en["average_w"], "W", "electrical", ["param:electronics_w.camera_and_computer", "param:mission.search_speed_mps", "param:pull.seconds"]),
        ("print.hours", "Printing time", round(sum(q["hours"] for q in plates)), "h", "print", ["part:shell"]), ("print.grams", "Filament", sum(q["grams"] for q in plates), "g", "print", ["param:print.hours"]),
        ("cost.parts", "Parts to buy", info["Price of the listed parts"]["value"], "GBP", "cost", ["part:screw_motor", "part:rtk"]), ("cost.cheaper", "The same with a simpler receiver and controller", info["Price of the cheaper variant"]["value"], "GBP", "cost", ["param:cost.parts"])]
    for pid, title, value, unit, domain, on in results:
        entities.append(Entity(id=f"param:{pid}", title=title, domain=domain, value=value, unit=unit, confidence="calculated", source="robots/dentist", depends_on=on))
    entities += [
        Entity(id="param:crown.error", title="Aiming error at the crown", domain="learning", value=5.0, unit="mm", confidence="estimate", source="robots/dentist/mission", note="Assumed, one axis. The program that aims is not written yet. The closest student robot reached 8.3 mm.", depends_on=["param:camera.crown_error_mm", "part:eye"]),
        Entity(id="param:material.nylon", title="What damp nylon may carry in bending", domain="mechanical", value=B.A["tooth_mpa"], unit="MPa", confidence="datasheet", source="robots/dentist/budget/budget.py", note="The maker's 64.9 MPa for PA6-CF soaked with water, divided by 1.5."),
        Entity(id="req:brief", title="What was asked for", domain="requirement", value=BRIEF)]

    asks = [Ask(key="hours", label="Hours on one battery", unit="h", sense="min", wanted=2, check="check:battery.run_new_20"), Ask(key="tidy", label="Weeds left lying on the lawn", unit="%", sense="max", wanted=0, check="check:mission.dropped"),
            Ask(key="alone", label="Outings that need no help", unit="%", sense="min", wanted=100, check="check:mission.alone"), Ask(key="gentle", label="Wheel pressure on young turf", unit="kPa", sense="max", wanted=round(next(c.limit for c in checks if c.id == "check:wheel.pressure"), 1), check="check:wheel.pressure"),
            Ask(key="printer", label="Largest part on the X1C", unit="mm", sense="max", wanted=256, check="check:print.fits")]
    for a in asks:
        entities.append(Entity(id=f"req:{a.key}", title=a.label, domain="requirement", value=a.wanted, unit=a.unit))
        next(c for c in checks if c.id == a.check).entities.append(f"req:{a.key}")
    known = {e.id for e in entities}
    for c in checks:
        assert not [i for i in c.entities if i not in known], (c.id, c.entities)
    for e in entities:
        assert not [i for i in e.depends_on if i not in known], (e.id, e.depends_on)

    tooth = next(c for c in checks if c.id == "check:strength.tooth")
    metrics = dict(pull_n=lift, pull_depth_mm=p["pull"]["to"], pull_s=round(seconds), tooth_mpa=tooth.value, tooth_limit_mpa=tooth.limit, lift_most_n=info["Most the lift can pull with, both servos at their limit"]["value"], weeds_2h=med("pulled"),
                   after_retry_pct=round(100 * med("after_retry")), first_try_pct=round(100 * med("first_try")), area_m2=round(med("seen_m2")), mass_g=next(c.value for c in checks if c.id == "check:balance.weight"), tip_deg=next(c.value for c in checks if c.id == "check:balance.tip"),
                   pull_slope_deg=p["pull"]["max_slope_deg"], run_h=en["run_hours"]["new, 20 C"], average_w=en["average_w"], battery_wh=p["battery"]["wh"], aim_error_mm=5, bore_mm=p["screw"]["inside_d"], print_h=round(sum(q["hours"] for q in plates)), print_g=sum(q["grams"] for q in plates), plates=len(plates),
                   bom_gbp=info["Price of the listed parts"]["value"], length_mm=p["body"]["length"], width_mm=p["body"]["width"], height_mm=p["body"]["height"], checks_failed=sum(c.status == "fail" for c in checks), checks_unknown=sum(c.status == "unknown" for c in checks), release_ok=0)

    # ---- files
    lawn = tomllib.loads((HERE / "mission" / "assumptions.toml").read_text())["pull"]
    scenes = []
    for file, name, words in SCENARIOS:
        rows = [{k: r.get(k) for k in RUN} | {"docked": r["docked"], "minutes": {k: round(v, 1) for k, v in r["minutes"].items()}} for r in read(f"mission/{file}.json")[name]["runs"]]
        scenes.append(dict(name=words, runs=rows, soil_kpa=SOIL.get(name, lawn["soil_kpa"]), soil_spread=lawn["soil_spread"], holds_up_to_kpa=HOLDS.get(name, lawn["holds_up_to_kpa"])))
    write = {
        "assembly.json": dict(parts=[q.model_dump() for q in parts]), "layout.json": dict(z={}, mass_g={k: round(v) for k, v in weigh.items()}),
        "robot.json": robot_data(),
        "lawn.json": dict(scenarios=scenes, handover={k: {q: v[q] for q in ("loads", "weeds", "lost", "emptied", "loads_with_one_left_inside", "most_left_inside")} for k, v in read("handover/results.json").items()}),
        "plates.json": read("cad/plates.json"), "shopping.json": result["prices"]}
    for name, data in write.items():
        (here / name).write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False) + "\n")
    copied = [HERE / "cad" / "robot.glb", HERE / "cad" / "motion.json", HERE / "mission" / "replay.json", *sorted((HERE / "analysis").glob("pulls-*.json"))]
    for f in copied:
        shutil.copy(f, here / ("assembly.glb" if f.suffix == ".glb" else f.name))
    names = [*write, "assembly.glb", *(f.name for f in copied if f.suffix != ".glb")]
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    m = Manifest(design=DESIGN, variant=VARIANT, title=TITLE, created=now, kind="robot", intent=DesignIntent(name=DESIGN, title=TITLE, brief=BRIEF), asks=asks, metrics=metrics, checks=checks, entities=entities, files={n: n for n in [*names, "manifest.json"]})
    (here / "manifest.json").write_text(m.model_dump_json() + "\n")
    index = out / "index.json"
    with Store()._flock(out / ".index.lock"):  # a running server rewrites the same list
        rows = [d for d in read_json(index, []) if d["design"] != DESIGN]
        rows.append(dict(design=DESIGN, title=TITLE, head=VARIANT, kind="robot", brief=BRIEF, variants=[dict(id=VARIANT, title=TITLE, parent="", created=now, status="accepted")]))
        write_json(index, rows)
    by = {s: sum(c.status == s for c in checks) for s in ("pass", "warn", "fail", "unknown")}
    print(f"{here}: {len(parts)} parts, {len(checks)} checks {by}, {sum(f.stat().st_size for f in here.iterdir()) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
