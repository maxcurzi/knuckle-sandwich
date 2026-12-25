"""The studio redoes some of the robot's hand calculations in the browser. Same inputs, same results as the Python originals."""
import copy
import importlib.util
import json
import random
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
ROOT, MODEL = REPO / "robots" / "dentist", REPO / "studio" / "src" / "data" / "robot" / "model.ts"
NODE = shutil.which("node")


def reads_types():
    """Node 22.18 and later load a TypeScript file as it is."""
    return NODE and tuple(map(int, subprocess.run([NODE, "--version"], capture_output=True, text=True).stdout.strip("v\n").split(".")[:2])) >= (22, 18)


pytestmark = pytest.mark.skipif(not reads_types(), reason="needs node 22.18 or later")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope="module")
def world():
    """The Python originals, and a function that asks model.ts many questions at once."""
    keep = {k: sys.modules.pop(k, None) for k in ("model", "budget", "run")}
    export = load("dentist_studio", ROOT / "studio.py")
    load("model", ROOT / "pull" / "model.py")
    run = load("dentist_pull_run", ROOT / "pull" / "run.py")
    crown = load("dentist_crown", ROOT / "mission" / "crown.py")
    for k, m in keep.items():
        sys.modules.pop(k, None)
        if m:
            sys.modules[k] = m
    data = export.robot_data()

    def ask(questions):
        code = """import {readFileSync} from "node:fs"; const {data, questions} = JSON.parse(readFileSync(0)), {robotModel} = await import(process.argv[1]);
                  const R = robotModel(data); let s = 1; const rnd = () => (s = s * 16807 % 2147483647) / 2147483647;
                  console.log(JSON.stringify(questions.map(([f, a]) => R[f](...a.map(x => x && x.rnd ? {...x, rnd} : x)))));"""
        done = subprocess.run([NODE, "--input-type=module", "-e", code, MODEL.as_uri()], input=json.dumps(dict(data=data, questions=questions)), capture_output=True, text=True, check=True)
        return json.loads(done.stdout)
    return export.B, run, crown, data, ask


def test_energy(world):
    B, _, _, data, ask = world
    p, rng, asked, wanted = B.load(), random.Random(1), [], []
    for _ in range(40):
        q = dict(mass=rng.uniform(2000, 3500), drag=rng.uniform(.1, .35), pulls=rng.randint(0, 90), electronics=rng.uniform(.5, 2.5))
        asked.append(["energy", [q]])
        changed = copy.deepcopy(p)
        changed["electronics_w"] = {k: v * q["electronics"] for k, v in p["electronics_w"].items()}
        before, B.A["pulls"] = B.A["pulls"], q["pulls"]
        wh, hours = B.energy(changed, q["mass"], data["pull"]["joules"], data["pull"]["seconds"], drag=q["drag"])
        B.A["pulls"] = before
        wanted.append((list(wh.values()), list(hours.values())))
    for got, (wh, hours) in zip(ask(asked), wanted):
        assert list(got["wh"].values()) == pytest.approx(wh, rel=1e-6)
        assert list(got["hours"].values()) == pytest.approx(hours, rel=1e-6, abs=1e-9)


def test_design_point_matches_the_budget(world):
    _, _, _, data, ask = world
    checks = {c["name"]: c for c in json.loads((ROOT / "budget" / "budget.json").read_text())["checks"]}
    mass = data["centre"][0] + data["assume"]["full_bin_g"] / 3
    base = dict(mass=mass, drag=.2, pulls=data["assume"]["pulls"], electronics=1)
    cases = [("Run time, new battery, 20 C", 1, 20, {}), ("Run time, new battery, 5 C", 1, 5, {}), ("Run time, aged battery, 20 C", .8, 20, {}),
             ("Run time, aged battery, 5 C", .8, 5, {}), ("Run time, new battery, 20 C, electronics drawing twice as much", 1, 20, dict(electronics=2)),
             ("Run time, aged battery, 5 C, long grass", .8, 5, dict(drag=.3, mass=data["centre"][0] + data["assume"]["full_bin_g"]))]
    for got, (name, *_) in zip(ask([["runHours", [{**base, "health": h, "temp": t, **kw}]] for _, h, t, kw in cases]), cases):
        assert got == pytest.approx(checks[name]["value"], abs=.006), name
    names = dict(gear="Tooth stress, screw gears at the torque limit", leaf="Leaf of the release disc, bending", shaft="Printed screw shaft, pull between its layers",
                 hole="Cross bolt pressing on the printed shaft", bolt="Cross bolt, shear", sleeve="Toothed sleeve glued into the motor's gear",
                 rod="Printed foot of a lead screw, punched through", bearing="Bearing under the screw's gear")
    s, p = data["params"]["screw"], data["params"]
    [got] = ask([["strength", [dict(spindle=s["spindle_limit"], lift=p["lift"]["pull_limit"], release=s["release_limit"], width=p["gears"]["screw_width"], safety=1.5)]]])
    for row in got["rows"]:
        if row["id"] in names:
            c = checks[names[row["id"]]]
            assert row["value"] == pytest.approx(c["value"], abs=.51 if c["value"] > 50 else .06), row["id"]
            assert row["limit"] == pytest.approx(c["limit"], rel=1e-6), row["id"]
    pin = next(r for r in got["rows"] if r["id"] == "pin")
    held = checks["Pivot pin in the printed cradle, load it can carry"]
    assert (pin["limit"], pin["value"]) == (pytest.approx(held["value"], abs=.6), pytest.approx(held["limit"], abs=.6))


def test_strength_away_from_the_design(world):
    B, _, _, _, ask = world
    p, rng, asked, wanted = B.load(), random.Random(2), [], []
    for _ in range(30):
        q = dict(spindle=rng.uniform(1, 3.6), lift=rng.uniform(.2, 1.2), release=1.0, width=rng.uniform(6, 14), safety=1.5)
        pull, twist, g = 2 * B.push_force(p, q["lift"]), q["spindle"] * p["screw"]["gear"], p["gears"]
        asked.append(["strength", [q]])
        wanted.append(dict(gear=B.tooth_stress(q["spindle"], g["screw_module"], g["screw_small"], q["width"], g["screw_shape"]), shaft=B.shaft_stress(p, pull, twist),
                           hole=B.bolt_squeeze(p, pull, twist), bolt=B.bolt_shear(p, pull, twist), sleeve=B.ring_shear(q["spindle"], *p["shaft"]["motor_sleeve"])))
    for got, want in zip(ask(asked), wanted):
        rows = {r["id"]: r["value"] for r in got["rows"]}
        assert {k: rows[k] for k in want} == pytest.approx(want, rel=1e-6)


def test_balance(world):
    B, run, _, _, ask = world
    p, rng, asked, wanted = B.load(), random.Random(3), [], []
    for _ in range(40):
        load, heading = rng.uniform(0, 800), rng.uniform(0, 359)
        asked.append(["tipAngle", [load, heading]])
        wanted.append(B.tip_angle(B.centre(B.items(p) + [("load", 1, load, 0, 88, 75)]), p, heading))
    for r in run.start_by_hand()[2]:
        asked.append(["pushRoom", [r["mass_g"], r["slope"], r["heading"]]])
        wanted.append(r["before_wheels_lift_n"])
    assert ask(asked) == pytest.approx(wanted, rel=1e-4)


def test_aim(world):
    _, _, crown, data, ask = world
    rules = dict(clipped=crown.RULES[0], line=crown.RULES[1], centre=crown.RULES[2])
    cases = [(e, b, r) for e in (2., 5., 8.) for b in (24, 28, 36) for r in rules]
    for got, (e, b, r) in zip(ask([["hits", [dict(error=e, bore=b, rule=r, n=60000, rnd=1)]] for e, b, r in cases]), cases):
        assert got == pytest.approx(crown.chance(e, b, data["crown"], rules[r]), abs=.012), (e, b, r)


def test_words_about_the_pulls(world, tmp_path):
    """Every sentence of the pull page, against the simulated pull that it is about."""
    (tmp_path / "robot.json").write_text(json.dumps(world[3]))
    for f in (ROOT / "cad" / "motion.json", *(ROOT / "analysis").glob("pulls-*.json")):
        shutil.copy(f, tmp_path)
    done = subprocess.run([NODE, REPO / "studio" / "src" / "views" / "pull" / "words.test.mjs", tmp_path], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
