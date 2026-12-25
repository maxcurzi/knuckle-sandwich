"""The dandelion robot's budget: a few numbers worked out again by another route, and the rules of the table."""
import json
import sys
import tomllib
from math import atan, cos, pi, radians, sin, tan
from pathlib import Path

import numpy as np
import pytest

HERE = Path(__file__).resolve().parents[1] / "robots/dentist/budget"
sys.path.insert(0, str(HERE))
import budget  # noqa: E402

P = tomllib.loads((HERE.parent / "params.toml").read_text())


@pytest.fixture(scope="module")
def result():
    return budget.run()


def row(result, name):
    return next(c for c in result["checks"] if c["name"] == name)


def test_saved_file_is_up_to_date(result):
    assert json.loads((HERE / "budget.json").read_text()) == json.loads(json.dumps(result))


def test_status_follows_from_value_and_limit(result):
    for c in result["checks"]:
        if c["side"] == "info":
            assert c["status"] == "info" and c["limit"] is None
        elif abs(c["value"] - c["limit"]) > 0.02 * abs(c["limit"]):  # skip rows that rounding could flip
            ok = c["value"] < c["limit"] if c["side"] == "max" else c["value"] > c["limit"]
            assert (c["status"] == "fail") == (not ok), c["name"]


def test_weight_adds_up_and_the_simulations_use_it(result):
    parts = result["mass"]["parts"]
    total = row(result, "Weight, bin empty")["value"]
    assert sum(q["g"] for q in parts.values()) == pytest.approx(total, abs=1.5)
    assert total == pytest.approx(P["body"]["target_mass"], rel=0.01)
    assert parts["sts3032"]["number"] == P["servos"]["small"]["count"]
    assert parts["st3215"]["number"] == P["servos"]["lift"]["count"] and parts["sts3250"]["number"] == P["servos"]["spindle"]["count"]


def test_tipping_by_tilting_the_ground():
    """Tilt a plane step by step and watch when the weight line leaves the wheel rectangle."""
    c = (2000.0, 3.0, -5.0, 110.0)
    for heading in (0, 37, 90, 200, 270):
        slope = 0.0
        while True:
            x = c[1] + c[3] * tan(radians(slope)) * cos(radians(heading))
            y = c[2] + c[3] * tan(radians(slope)) * sin(radians(heading))
            if abs(x) > P["wheel"]["x"] or abs(y) > P["wheel"]["y"]:
                break
            slope += 0.02
        assert budget.tip_angle(c, P, heading) == pytest.approx(slope, abs=0.05)


def test_drive_torque_by_energy():
    """Work per metre climbed and rolled equals torque times wheel turn."""
    m, slope, drag, r = 2.4, 10, 0.2, P["wheel"]["d"] / 2000
    work = m * 9.81 * sin(radians(slope)) + drag * m * 9.81 * cos(radians(slope))
    assert 4 * budget.drive_torque(P, 1000 * m, drag, slope) * (1 / r) == pytest.approx(work)


def test_lead_screw_by_friction_angle():
    lead_angle = atan(P["lift"]["lead"] / (pi * 7.0))
    friction_angle = atan(0.20 / cos(radians(15)))
    assert budget.screw_torque(P, 192.5) == pytest.approx(192.5 * 0.0035 * tan(lead_angle + friction_angle))


def test_servo_line_meets_the_makers_figures():
    for s in P["servos"].values():
        assert budget.rpm(s, 0) == s["no_load_rpm"] and budget.rpm(s, s["stall"]) == 0
        assert budget.amps(s, 0) == s["no_load_a"] and budget.amps(s, s["stall"]) == pytest.approx(s["stall_a"])


def test_back_driving_takes_the_low_friction():
    """Power out over power in, turning the other way: a screw that slips more easily turns back harder."""
    lead_angle, friction_angle = atan(P["lift"]["lead"] / (pi * 7.0)), atan(0.10 / cos(radians(15)))
    assert budget.back_torque(P, 192.5) == pytest.approx(192.5 * 0.0035 * tan(lead_angle - friction_angle))


def test_push_is_the_way_back_from_torque():
    """The force that a torque gives must need that same torque again."""
    for force in (30.0, 90.0):
        assert budget.push_force(P, budget.screw_torque(P, force), low=False) == pytest.approx(force)
    assert budget.push_force(P, 0.1) > budget.push_force(P, 0.1, low=False)


def test_plug_torque_by_adding_up_small_patches():
    r, long, kpa = P["screw"]["inside_d"] / 2000, P["pull"]["to"] / 1000, 16.0
    rings = (np.arange(2000) + 0.5) * r / 2000
    end = (2 * pi * rings * r / 2000 * rings).sum()
    side = sum(2 * pi * r / 360 * long * r for _ in range(360))
    assert budget.plug_torque(P, kpa) == pytest.approx(kpa * 1000 * (end + side), rel=1e-3)


def test_foot_crank_by_virtual_work():
    """Turning the crank a little must do the same work as the foot pushing down a little."""
    r = P["foot"]["raise"] / 2
    for turned in np.radians([20, 60, 90, 130, 170]):
        height = lambda a: r * (1 + np.cos(a))      # mm still to go
        moved = (height(turned - 1e-5) - height(turned + 1e-5)) / 2e-5
        assert budget.crank_torque(P, 12.0, height(turned)) == pytest.approx(12.0 * moved / 1000, rel=1e-4)


def test_tooth_stress_by_plain_beam():
    """The Lewis form factor stands for a beam: 6 F h / (b t^2). Put in a tooth 1.5 modules thick and 1 module of lever arm."""
    m, teeth, width, torque = 1.6, 16, 9.6, 2.5
    force = torque * 1000 / (m * teeth / 2)
    beam = 6 * force * m / (width * budget.A["face_fit"] * (1.5 * m) ** 2)
    assert budget.tooth_stress(torque, m, teeth, width, 1.5**2 / 6) == pytest.approx(beam)
    assert 0.25 < P["gears"]["screw_shape"] < 0.42      # textbook range for 12 to 30 teeth


def test_shaft_section_by_counting_squares():
    """Lay a fine grid over the weakest section and count what the bolt hole and its two seats leave standing."""
    s, step = P["shaft"], 0.02
    x, y = np.meshgrid(np.arange(-10 + step / 2, 10, step), np.arange(-10 + step / 2, 10, step))
    r = np.hypot(x, y)
    left = (r < s["outside_d"] / 2) & (r > s["bore"] / 2) & (abs(x) > s["bolt_hole"] / 2)
    for (wide, deep), side in ((s["head_seat"], 1), (s["nut_seat"], -1)):
        left &= ~((abs(x) < wide / 2) & (side * y > s["outside_d"] / 2 - deep))
    area, polar = budget.shaft_section(P)
    assert area == pytest.approx(left.sum() * step**2, rel=0.03)
    assert polar == pytest.approx((r[left] ** 2).sum() * step**2, rel=0.03)


def test_bolt_pressure_balances_the_load():
    """Pressure that grows evenly with the radius on both sides of the shank must add up to the whole twist, and an even one to the pull."""
    s, dr = P["shaft"], 0.001
    ro, ri, seat = s["outside_d"] / 2, s["bore"] / 2, s["outside_d"] / 2 - s["nut_seat"][1]
    twist, area, top = 0.0, 0.0, seat + s["nut"][1]
    worst = budget.bolt_squeeze(P, 0.0, 2.0)
    for wide, a, b in ((s["bolt_d"], ri, ro - s["head_seat"][1]), (s["bolt_d"], ri, seat), (s["nut"][0], seat, top)):
        r = np.arange(a, b, dr) + dr / 2
        twist += (worst * r / max(top, ro - s["head_seat"][1]) * r * wide * dr).sum()
        area += wide * (b - a)
    assert twist == pytest.approx(2000.0, rel=1e-3)
    assert budget.bolt_squeeze(P, 500.0, 0.0) == pytest.approx(500 / area)


def test_glued_sleeve_by_adding_up_patches():
    torque, d, long = 2.5, *P["shaft"]["motor_sleeve"]
    stress = budget.ring_shear(torque, d, long)
    patches = [stress * (d / 2 * pi / 180) * long * d / 2 for _ in range(360)]
    assert sum(patches) == pytest.approx(torque * 1000)


def test_numbers_match_the_model():
    """The drawings say the same as params.toml where the strength checks depend on it."""
    s, text = P["shaft"], {n: (HERE.parent / "cad" / "project" / f"{n}.part.txt").read_text() for n in ("spur", "spindle", "rod_foot", "crank", "coil", "fin", "foot")}
    assert f"extrude(plan, {P['gears']['screw_width']})" in text["spur"]
    assert f"depth: {s['motor_sleeve'][1] + 0.1:g})" in text["spur"]
    assert f"[{s['outside_d'] / 2:g}, 19], [{s['outside_d'] / 2:g}, 41]" in text["spindle"]
    assert f"circle(d: {s['bolt_hole']}, " in text["spindle"] and f"d: {s['head_seat'][0]}, depth: {s['head_seat'][1]:g})" in text["spindle"]
    assert f"length = {s['bore'] - s['shank']:.1f} in" in text["spindle"]
    assert f"param shank: length = {s['shank']:g} in" in text["coil"]
    assert f"depth: {4.4 - s['rod_foot'][1]:.1f})" in text["rod_foot"]
    assert f"d: {s['crank_teeth'][0] - 2 * budget.A['tooth_bite']:.1f}, depth: {s['crank_teeth'][1]})" in text["crank"]
    assert f"extrude(plan, {P['foot']['fin_thick']})" in text["fin"] and f"param proud: length = {P['foot']['fin_height']:g} in" in text["fin"]
    assert f"param fin_r: length = {P['foot']['fin_radius']:g} in" in text["foot"]


def test_energy_and_time_balance(result):
    e = result["energy"]
    assert sum(e["hours"].values()) == pytest.approx(P["mission"]["hours"], abs=0.02)
    assert all(h > 0 for h in e["hours"].values())
    assert sum(e["use_wh"].values()) == pytest.approx(e["total_wh"], abs=0.1)
    assert e["available_wh"]["new, 20 C"] == pytest.approx(P["battery"]["wh"] * P["battery"]["usable"], abs=0.1)


def test_prices_have_a_source_and_add_up(result):
    t = tomllib.loads((HERE / "prices.toml").read_text())
    total = 0
    for q in t["part"]:
        assert q["url"].startswith("https://") and q["read"].startswith("2026-")
        total += q["qty"] * q["price"] * t["rates"][q["currency"]] * (1 if q["vat"] == "in" else 1.2)
    assert result["prices"]["total_gbp"] == pytest.approx(total, abs=1)
    counts = {q["name"]: q["qty"] for q in t["part"]}
    assert counts["Feetech STS3032 small servo"] == P["servos"]["small"]["count"]
    assert counts["Waveshare ST3215-HS lift servo"] == P["servos"]["lift"]["count"]
