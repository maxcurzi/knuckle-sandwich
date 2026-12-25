"""Checks of the weed-pull model against hand calculations and against the saved results.

    uv run pytest tests/test_dentist_pull.py
"""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

HERE = Path(__file__).resolve().parents[1] / "robots/dentist/pull"
sys.path.insert(0, str(HERE))
for name in ("model", "run", "figures"):      # other folders have files of the same name
    sys.modules.pop(name, None)
import model as M  # noqa: E402
import run as R  # noqa: E402

P, SOILS = M.P, M.P["soil"]["names"]
RES = json.loads((HERE / "results.json").read_text())
TRACE = json.loads((HERE / "trace.json").read_text())
PITCH, DEPTH = P["screw"]["pitch"] / 1000, P["screw"]["depth"] / 1000


def drive(case, soil, to, lag=0.0, step=0.0001):
    """Screw a bare coil into the soil; returns (depth, pull, twist) at every step and the coil."""
    coil, out, z = M.Coil(case, M.soil(soil)), [], 0.0
    while z < to:
        z += step
        out.append((z, *coil.step(z, step, 2 * np.pi * step / PITCH / (1 - lag), np.zeros(2))[:2]))
    return np.array(out), coil


@pytest.mark.parametrize("soil", SOILS)
def test_most_it_can_pull_is_the_shear_of_the_soil_cylinder(soil):
    s = M.soil(soil)
    assert s["self_pull_max"] == pytest.approx(s["cu"] * np.pi * P["screw"]["outside_d"] / 1000 * DEPTH, rel=0.02)


@pytest.mark.parametrize("soil", SOILS)
def test_matched_feed_needs_the_start_push_then_nothing(soil):
    out, _ = drive(M.Case(), soil, DEPTH)
    s, z = M.soil(soil), out[:, 0]
    assert -out[(z > 0.0065) & (z < 0.95 * PITCH), 1] == pytest.approx(s["start_push"], rel=0.01)
    assert out[z > 1.3 * PITCH, 1] == pytest.approx(0, abs=0.5)
    assert out[-1, 2] == pytest.approx(s["twist_in"], rel=0.02)


def test_a_slower_feed_does_not_make_the_first_turn_easier():
    """start_push is the net push of the first turn: the coil may not be credited with pulling itself down as well."""
    out, _ = drive(M.Case(), "moist", 0.9 * PITCH, lag=0.2)
    assert -out[-1, 1] == pytest.approx(M.soil("moist")["start_push"], rel=0.01)


def test_straight_lift_reaches_the_dead_lift_and_then_weakens():
    out, coil = drive(M.Case(), "moist", DEPTH)
    s, z, pulls = M.soil("moist"), DEPTH, []
    for _ in range(200):
        z -= 0.0001
        pulls.append(coil.step(z, -0.0001, 0.0, np.zeros(2))[0])
    assert max(pulls) == pytest.approx(s["self_pull_max"], rel=0.05)
    assert max(pulls) + coil.base == pytest.approx(s["dead_lift"], rel=0.05)
    assert pulls[-1] < 0.7 * max(pulls)


def test_fins_sink_and_hold_as_calculated_by_hand():
    cu, f = 20000.0, P["foot"]
    n, high, long, thick, r = f["fins"], f["fin_height"] / 1000, f["fin_length"] / 1000, f["fin_thick"] / 1000, f["fin_radius"] / 1000
    foot = M.Foot(M.Case(), M.soil("moist"))
    pos, weight = foot.at.copy(), 0
    for z in np.linspace(high, 0.0, 400):
        pos[:, 2] = z
        weight = foot.step(pos, np.zeros((n, 3)))[:, 2].sum()
    by_hand = n * (9 * cu * long * thick + 0.5 * cu * 2 * (long + thick) * high)
    assert weight == pytest.approx(by_hand, rel=0.03)
    assert weight < 0.8 * M.WEIGHT      # so the robot's own weight pushes them in before the screw needs it
    # lifted a little, so that they carry nothing, the fins still stand in their slots and hold twist
    pos[:, 2] = 0.001
    pos[:, :2] += 0.002 * np.c_[-pos[:, 1], pos[:, 0]] / r
    force = foot.step(pos, np.zeros((n, 3)))
    twist = (pos[:, 0] * force[:, 1] - pos[:, 1] * force[:, 0]).sum()
    assert force[:, 2].sum() == 0
    assert -twist == pytest.approx(n * 2 * cu * long * (high - 0.001 - 0.002) * r, rel=0.05)


def test_robot_turns_against_the_screw_and_spins_without_its_fins():
    o = M.simulate(M.variant(M.Case(), stop_early=True, fin_height=0.01))
    assert o["spun"] is not None and o["yaw"][-1] > 0      # the screw turns clockwise from above, the robot the other way


def test_the_simulation_tips_where_the_hand_calculation_says_so():
    """Two separate routes: moments about the downhill wheels, and MuJoCo."""
    hand = {(r["slope"], r["heading"], r["soil"]): r["margin_n"] for r in RES["start_by_hand"] if r["mass_g"] == P["body"]["target_mass"]}
    checked = 0
    for r in RES["grid"]:
        margin = hand.get((r["k_slope"], r["k_way"], r["k_soil"]), 0)
        if abs(margin) > 1.0:
            assert (r["outcome"] == "tips") <= (margin < 0), r      # it never tips where the push is enough
            assert (r["outcome"] == "holds") <= (margin > 0), r     # and never holds where it is not
            checked += 1
    assert checked >= 15


def test_the_rules_for_the_autopilot_follow_from_the_runs():
    """Moist soil up to the slope limit in every direction, soft soil to 15 degrees, firm soil never."""
    grid = {(r["k_soil"], r["k_slope"], r["k_way"]): r for r in RES["grid"]}
    for (soil, slope, way), r in grid.items():
        if soil in ("young", 16.0) or soil == "moist" and slope <= P["pull"]["max_slope_deg"]:
            assert r["outcome"] == "holds", (soil, slope, way)
            assert r["edge_kpa"] <= RES["limits"]["kpa_young" if soil == "young" else "kpa_established"]
            assert r["servo_nm"] < P["screw"]["spindle_limit"]
            assert r["plug_room_left_mm"] > 0, (soil, slope, way)
        if soil == "firm":
            assert r["outcome"] != "holds"
    assert all(r["passes"] for r in RES["refuse"] if r["kpa"] <= P["pull"]["max_shear_kpa"])


def test_no_run_is_called_good_when_it_breaks_a_limit():
    lim = RES["limits"]
    for r in RES["grid"] + RES["fins"] + RES["uneven"] + RES["sensitivity"]:
        if r["outcome"] == "holds":
            assert r["yaw_deg"] <= lim["yaw_deg"] and r["slide_mm"] <= lim["slide_mm"]
    for r in RES["refuse"]:
        assert not r["passes"] or r["edge_kpa"] <= lim["kpa_established"]


def test_a_smaller_time_step_gives_the_same_answer():
    rows = {(r["change"], r["k_slope"]): r for r in RES["sensitivity"]}
    for slope in (0.0, 10.0):
        for finer in ("half_time_step", "quarter_time_step"):
            a, b = rows["as_drawn", slope], rows[finer, slope]
            assert a["outcome"] == b["outcome"] == "holds"
            assert a["edge_kpa"] == pytest.approx(b["edge_kpa"], rel=0.03)


def test_saved_results_come_from_this_code():
    now = R.clean(R.summary(M.simulate(M.variant(R.DESIGN, stop_early=True, slope=10.0, heading="up"))))
    saved = next(r for r in RES["grid"] if (r["k_soil"], r["k_slope"], r["k_way"]) == ("moist", 10, "up"))
    for k, v in now.items():
        assert saved[k] == (pytest.approx(v, rel=1e-3, abs=2e-3) if isinstance(v, float) else v), k


def test_trace_is_a_whole_pull_at_50_hz():
    n = len(TRACE["t"])
    for k in ("depth_mm", "screw_deg", "carriage_mm", "foot_mm", "vertical_n", "twist_nm", "yaw_deg"):
        assert len(TRACE[k]) == n
    assert np.median(np.diff(TRACE["t"])) == pytest.approx(0.02)
    assert max(TRACE["depth_mm"]) == pytest.approx(P["pull"]["to"], abs=5)
    assert TRACE["depth_mm"][-1] < 0
