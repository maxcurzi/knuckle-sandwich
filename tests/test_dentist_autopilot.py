"""The dandelion robot's autopilot: interlocks first, then map, position, pull sequence and whole runs in a toy world."""
import json
import math
import random
import sys
import tomllib
from dataclasses import replace
from pathlib import Path

import pytest

ROBOT = Path(__file__).resolve().parents[1] / "robots" / "dentist"
sys.path.insert(0, str(ROBOT))
from autopilot import Command, Config, LawnMap, Pilot, Senses, Zone  # noqa: E402
from autopilot import lanes  # noqa: E402
from autopilot.locate import Locator  # noqa: E402
from autopilot.pilot import charge_left  # noqa: E402
from autopilot.pull import Pull  # noqa: E402
from autopilot.safety import Button, Interlocks, Turns  # noqa: E402
from autopilot.tools import TOOLS, name_of, treatment  # noqa: E402
from autopilot.weedlog import WeedLog  # noqa: E402

PARAMS = tomllib.loads((ROBOT / "params.toml").read_text())
CFG = Config.load(PARAMS, drop_columns=4)                                   # a mat of 1.4 x 1 m, else it would fill the small test lawn
LEAD, GEAR = PARAMS["lift"]["lead"], PARAMS["screw"]["gear"]
BOX = [(0, 0), (6, 0), (6, 5), (0, 5)]
DOCK, DROP = (0.5, 0.5, -math.pi / 2), (2.0, 0.0, math.pi / 2)              # the mat covers x from 1.3 to 2.7 and y up to 1

PARKED = Senses(foot_closed=True, foot_up=False, carriage=100.0)            # tip well into the ground
SCREW = Command(foot="down", feed=10.0, rpm=20.0, torque=9.0)
EJECT = Command(paddle="front", rpm=-60, torque=9.0)
ROLL = Command(fwd=0.2)


def under_way(locks):
    """As if a person had pressed start, all servos had answered, and the lamps had flashed."""
    locks.latched, locks.presses, locks.closed, locks.awake, locks.free, locks.warn, locks.timer = "", 0, True, True, True, 0.0, 9.0
    locks.quiet, locks.proven = 0.0, True
    return locks


def started():
    return under_way(Interlocks(CFG))


def press_start(locks, s):
    """One proper press, as the controller counts it: the button is seen open, then the count goes up."""
    n = max(0, locks.presses)
    locks.reset(replace(s, presses=n))
    return locks.reset(replace(s, presses=n + 1))


def turns(locks, s, wish, seconds, dt=0.1, **kw):
    """Let time go by. Returns the commands."""
    t = s.t if locks.t is None else locks.t
    return [locks.guard(replace(s, t=t + dt * (k + 1)), wish, **kw) for k in range(round(seconds / dt))]


# ---- interlocks ---------------------------------------------------------------------------------------------
def test_normal_work_passes():
    locks = started()
    c = locks.guard(PARKED, SCREW)
    assert (c.rpm, c.feed, c.torque) == (20.0, 10.0, CFG.spindle_limit)     # the torque is capped, not cut
    assert locks.guard(Senses(), ROLL).fwd == 0.2 and not locks.blocked


@pytest.mark.parametrize("change", [dict(stop_button=True), dict(lifted=True), dict(tilt=21.0), dict(volts=9.0)])
def test_latched_stop_needs_a_person(change):
    locks = started()
    for s, wish in ((PARKED, SCREW), (Senses(), ROLL)):
        under_way(locks)
        c = locks.guard(replace(s, **change), wish)
        assert not (c.drives or c.rpm or c.feed) and c.foot == c.paddle == "hold"
        c = locks.guard(s, wish)                                            # the cause is gone, the stop stays
        assert locks.latched and not (c.drives or c.rpm or c.feed)
        assert not c.power and not locks.reset(s)                           # nobody pressed start
        assert not press_start(locks, replace(s, lifted=True)) and not press_start(locks, replace(s, stop_button=True))
        assert press_start(locks, s)
        assert not any(c.drives or c.rpm or c.feed for c in turns(locks, s, wish, 3.5))
        assert turns(locks, s, wish, 1)[-1] == replace(started().guard(s, wish), lift_torque=CFG.push_torque)       # the lift stays gentle


def test_after_power_on_it_starts_only_from_the_dock_when_somebody_presses_start():
    locks, s = Interlocks(CFG), Senses(on_dock=True)
    for _ in range(100):
        c = locks.guard(s, ROLL)
        assert not (c.drives or c.power or locks.reset(s))
    assert not press_start(locks, Senses())                                 # on the lawn it does not know which way it faces
    assert press_start(locks, s) and turns(locks, s, ROLL, 4)[-1].drives


@pytest.mark.parametrize("contact, counts", [
    ([(1.0, 0), (0.02, 1), (1.0, 0)], 0),                                   # a damp wire flickers
    ([(1.0, 0), (0.15, 1), (1.0, 0)], 0),
    ([(1.0, 0), (0.5, 1)], 0),                                              # it counts when the button is let go
    ([(1.0, 0), (0.5, 1), (0.02, 0)], 1),
    ([(1.0, 0), (2.9, 1), (0.1, 0)], 1),
    ([(1.0, 0), (3.2, 1), (1.0, 0)], 0),                                    # a finger or a short, not a press
    ([(1.0, 0), (60.0, 1)], 0),
    ([(0.5, 1), (1.0, 0)], 0),                                              # closed since the power came on
    ([(1.0, 0), (0.02, 1), (0.3, 0), (0.5, 1), (1.0, 0)], 0),               # a loose contact: not open for long enough before
    ([(1.0, 0), (0.5, 1), (0.02, 0), (0.5, 1), (1.0, 0)], 1),
    ([(1.0, 0), (0.5, 1), (1.0, 0), (0.5, 1), (1.0, 0)], 2)])
def test_what_counts_as_a_press_of_start(contact, counts):
    button = Button(CFG)
    for seconds, closed in contact:
        for _ in range(round(seconds / 0.02)):
            button.read(closed, 0.02)
    assert button.presses == counts


def test_a_start_button_that_sticks_starts_nothing():
    locks, button, s = started(), Button(CFG), Senses(start_button=True)
    for k in range(200):                                                    # open for a second, then it sticks; the red button at two seconds
        s = replace(s, t=0.1 * k, start_button=k > 10, presses=button.read(k > 10, 0.1), stop_button=k == 20)
        assert k < 20 or not locks.guard(s, ROLL).drives and not locks.reset(s)
    assert press_start(locks, replace(s, start_button=False))


def test_a_press_that_began_before_the_stop_does_not_clear_it():
    locks, s = started(), Senses(start_button=True)
    locks.guard(replace(s, stop_button=True), ROLL)
    assert not locks.reset(s) and not locks.reset(replace(s, start_button=False, presses=1))        # let go only now
    assert not locks.reset(replace(s, presses=1)) and locks.reset(replace(s, start_button=False, presses=2))
    locks = started()
    locks.latch("lifted")                                                   # the controller itself has not taken this press
    assert not press_start(locks, Senses(controller="lifted")) and press_start(locks, Senses())


@pytest.mark.parametrize("change", [dict(bumper="left"), dict(foot_closed=False), dict(speed=0.05), dict(age=1.0)])
def test_screw_off(change):
    assert started().guard(replace(PARKED, **change), SCREW).rpm == 0


def test_screw_off_while_asking_to_drive():
    c = started().guard(PARKED, replace(SCREW, fwd=0.1))
    assert not c.drives                                                     # the coil is in the ground


def test_starts_only_on_level_ground_but_may_back_out_on_a_slope():
    locks, steep = started(), replace(PARKED, tilt=15.0)
    assert locks.guard(replace(steep, carriage=20.0), SCREW).rpm == 0       # still in the air
    assert locks.guard(steep, Command(foot="down", feed=-5, rpm=-30, torque=2.0)).rpm == -30


def test_a_crashed_computer_leaves_nothing_running():
    locks = started()
    for s, wish in ((PARKED, SCREW), (Senses(), ROLL), (Senses(), Command(turn=1.0))):
        for age in (CFG.max_age + 0.1, CFG.lost - 0.1):
            c = locks.guard(s, wish, wish_age=age)
            assert not (c.drives or c.rpm or c.feed) and c.foot == c.paddle == "hold" and c.power
        c = locks.guard(s, wish, wish_age=CFG.max_age - 0.1)
        assert c.drives or c.rpm                                            # it goes on when the computer is back at once


@pytest.mark.parametrize("age", [CFG.lost + 0.1, 600.0, -5.0, math.nan])
def test_a_computer_that_was_silent_for_long_does_not_go_on_by_itself(age):
    """It may come back minutes later, when somebody has a hand under the robot."""
    for s, wish in ((PARKED, SCREW), (Senses(), ROLL)):
        locks = started()
        assert not locks.guard(s, wish, wish_age=age).power and locks.latched == "computer silent"
        assert not any(c.power or c.drives or c.rpm or c.feed for c in turns(locks, s, wish, 30))
        assert press_start(locks, s) and turns(locks, s, wish, 5)[-1].power


@pytest.mark.parametrize("what", ["tilt", "volts", "age", "servo_age", "carriage", "paddle", "speed", "turns"])
def test_a_reading_that_is_not_a_number_counts_as_bad(what):
    c = started().guard(replace(PARKED, **{what: math.nan}), replace(SCREW, foot="up"))
    assert not (c.rpm or c.feed or c.power) and c.foot == c.paddle == "hold"


@pytest.mark.parametrize("change, why", [
    (dict(tilt=-30.0), "tilted"), (dict(tilt=-math.inf), "tilted"), (dict(volts=math.inf), "sensors lost"), (dict(volts=16.8), "sensors lost"),
    (dict(volts=-math.inf), "battery flat"), (dict(age=-5.0), "sensors lost"), (dict(servo_age=-5.0), "servos silent")])
def test_an_impossible_reading_counts_as_bad(change, why):
    """A signed tilt, or a clock that was set back, must not pass as level, or as fresh."""
    for s, wish in ((PARKED, SCREW), (Senses(), ROLL)):
        locks, bad = started(), replace(s, **change)
        assert not any(c.drives or c.rpm or c.feed or c.foot == "down" for c in turns(locks, bad, wish, 3)) and locks.latched == why
        assert not press_start(locks, bad) or why != "tilted"


def test_rolling_backwards_is_not_standing_still():
    """The speed should come without a sign. If it does not, nothing may turn or come down while the robot rolls back."""
    c = started().guard(replace(PARKED, speed=-0.3), SCREW)
    assert not (c.rpm or c.feed) and c.foot != "down" and started().guard(Senses(speed=-0.3), Command(paddle="out")).paddle == "hold"


@pytest.mark.parametrize("what", ["fwd", "turn", "feed", "rpm", "torque"])
def test_a_wish_that_is_not_a_number_does_nothing(what):
    for s, wish in ((PARKED, SCREW), (Senses(), ROLL)):
        c = started().guard(s, replace(wish, **{what: math.nan}))
        assert not (c.rpm or c.feed or c.drives) and c.foot == c.paddle == "hold"
    assert not started().guard(Senses(), ROLL, room_ahead=math.nan).drives and not started().guard(Senses(), ROLL, unfixed=math.nan).drives


def test_silent_sensors_cut_the_supply_and_then_call_a_person():
    locks = started()
    assert not locks.guard(replace(PARKED, age=CFG.max_age + 0.1), SCREW).power and not locks.latched
    assert turns(locks, PARKED, SCREW, 1)[-1].rpm                           # a short gap: it goes on, without a press
    assert not locks.guard(replace(PARKED, age=CFG.lost + 0.1), SCREW).power and locks.latched == "sensors lost"


def test_silent_servos_lose_their_supply_and_get_one_new_try():
    """They would keep turning at their last speed when their data line breaks. The supply has to be off for long enough for the
    watchdog's pump to let go, and then nothing moves before all of them have answered."""
    nothing = dict.fromkeys(("speed", "carriage", "paddle", "turns"), math.nan)
    for back, end, old in ((0.1, "", nothing), (9.0, "servos silent", nothing), (0.1, "", {}), (9.0, "servos silent", {})):    # {}: the last values, only older
        locks, lit, off, dark = started(), 9.0, 0.0, CFG.max_age + 0.01     # lit, off: s since the supply came on, went off; dark: age of the last answer
        for k in range(1, 100):
            s = replace(PARKED, t=0.02 * k, servo_age=dark, **({} if dark < 0.1 else old))
            c = locks.guard(s, SCREW)
            assert not (dark > 0.1 and (c.rpm or c.feed or c.foot != "hold" or c.paddle != "hold")) and (c.limp or dark < 0.1 or not c.power)
            assert not c.power or lit or off >= CFG.rest - 1e-6
            lit, off = (lit + 0.02, 0.0) if c.power else (0.0, off + 0.02)
            dark = 0.02 if back < lit < 9 else dark + 0.02
        assert locks.latched == end and bool(c.rpm) == c.power == (not end)


def test_after_a_press_the_servos_wake_up_before_anything_else():
    """The motors' switch waits for the servos' answers no longer: they cannot answer without it. Nor for the lift's place."""
    dark = Senses(on_dock=True, servo_age=600.0, homed=False, speed=math.nan, carriage=math.nan, paddle=math.nan, turns=math.nan, foot_up=False)
    for answer, homed, end in ((0.12, True, ""), (0.12, False, "lost its place"), (99.0, True, "servos silent")):
        locks = Interlocks(CFG)
        assert not any(c.power for c in turns(locks, dark, ROLL, 600, 1.0)) and locks.latched == "power-on"      # an hour on the dock
        assert press_start(locks, dark)
        lit, on = 0.0, []
        for k in range(200):
            s = replace(Senses(on_dock=True, homed=homed) if lit > answer else dark, t=1000 + 0.02 * k)
            c = locks.guard(s, ROLL)
            lit = lit + 0.02 if c.power else 0.0
            on.append(c.power)
            assert not c.drives or lit > answer + CFG.flash - 0.1
            assert c.limp or lit > answer or not c.power
        assert locks.latched == end and c.drives == (not end)
        assert sum(on) * 0.02 < (0.2 if homed is False else CFG.wake + 0.1) or not end


def test_the_lamps_flash_for_three_seconds_before_the_first_motion():
    for s, wish in ((PARKED, SCREW), (Senses(), ROLL), (Senses(), Command(turn=1.0))):
        locks = started()
        locks.latch("lifted")
        assert press_start(locks, s)
        out = turns(locks, s, wish, 6, 0.02)
        first = next(k for k, c in enumerate(out) if c.drives or c.rpm or c.feed)
        assert all(c.flash and c.foot == c.paddle == "hold" for c in out[:first]) and sum(c.power and not c.limp for c in out[:first]) * 0.02 > CFG.flash - 0.03
        assert not out[-1].flash and started().guard(Senses(), Command(flash=True)).flash


@pytest.mark.parametrize("wish", [ROLL, Command(turn=1.0), Command(feed=3.0), Command(paddle="out"), EJECT, Command(feed=-3.0)])
def test_the_lamps_flash_whenever_nothing_has_moved_for_a_while(wish):
    """Whatever it has waited for: the charger, a fix, a visitor. Once it set off without a warning after minutes of standing still."""
    for rest, flashes in ((CFG.calm - 1, False), (CFG.calm + 1, True), (600.0, True)):
        locks, s = started(), Senses(paddle=22.0 if wish.feed > 0 else 0.0)
        turns(locks, s, ROLL, 1)
        assert not any(c.flash for c in turns(locks, s, Command(), rest))
        out = turns(locks, s, wish, 5)
        first = next(k for k, c in enumerate(out) if Interlocks._moves(s, c))
        assert all(c.flash and c.foot == c.paddle == "hold" for c in out[:first]) and abs(first - 10 * CFG.flash * flashes) <= 1
        assert not any(c.flash for c in out[first:])


@pytest.mark.parametrize("told, more", [(1.0, 2.0), (3.0, 0.0), (8.0, 0.0)])
def test_the_flashing_that_the_computer_asks_for_counts(told, more):
    """Else the controller would begin anew when the computer has finished."""
    locks, s = started(), Senses()
    turns(locks, s, Command(), 60)
    turns(locks, s, Command(flash=True), told)
    out = turns(locks, s, ROLL, 5)
    assert abs(next(k for k, c in enumerate(out) if c.drives) - 10 * more) <= 1


def test_after_a_break_of_the_supply_the_lift_stays_gentle_until_it_has_been_at_its_top():
    """Somebody may have wound it by hand meanwhile, and the count of its turns does not notice every time. Once it pressed with all its
    strength while the tip was in the air."""
    locks, up = started(), Command(foot="down", feed=-5.0)
    assert turns(locks, PARKED, up, 1)[-1].lift_torque == CFG.raise_torque
    turns(locks, PARKED, replace(up, power=False), 1)
    out = turns(locks, PARKED, up, 10)
    assert out[-1].feed == -5.0 and {c.lift_torque for c in out if c.feed} == {CFG.push_torque}
    turns(locks, Senses(), Command(), 1)
    assert turns(locks, PARKED, up, 1)[-1].lift_torque == CFG.raise_torque


def test_a_controller_that_has_lost_its_power_says_so_whatever_else_has_stopped_it():
    """The red button was in, the controller began anew, the button came out: the computer still said "stop button", and presses on the
    lawn did nothing."""
    locks, s = started(), Senses()
    locks.latch("stop button")
    locks.latch("lifted")
    assert locks.latched == "stop button"
    locks.latch("power-on")
    assert locks.latched == "power-on" and not press_start(locks, s) and press_start(locks, replace(s, on_dock=True))


def test_a_press_while_it_works_does_not_make_it_pause():
    locks = started()
    assert press_start(locks, Senses()) and locks.guard(Senses(), ROLL).drives


def test_the_controller_follows_the_wish_for_power_and_does_not_latch():
    """The computer has called for help. If the controller latched as well, the two would hold each other for good."""
    locks = started()
    assert not any(c.power for c in turns(locks, Senses(), Command(power=False), 5)) and not locks.latched
    assert turns(locks, Senses(), ROLL, 1)[-1].drives


def test_no_way_down_past_the_working_depth():
    deep = replace(PARKED, carriage=CFG.air_gap + CFG.depth + 4)
    assert started().guard(deep, SCREW).feed == 0 and started().guard(deep, replace(SCREW, feed=-5.0)).feed == -5


@pytest.mark.parametrize("change", [dict(bumper="left"), dict(tilt=15.0)])
def test_the_fins_stop_where_they_are_when_somebody_touches_the_robot(change):
    s = replace(Senses(), foot_up=False, **change)
    assert started().guard(s, Command(foot="down")).foot == "hold" and started().guard(s, Command(foot="up")).foot == "up"
    assert started().guard(replace(s, speed=0.05), Command(foot="hold")).foot == "hold"        # also while it is being pushed


def test_the_screw_leans_over_the_bin_only_while_the_foot_is_up():
    """In the 3D model the leaning screw stands in the paddle as soon as the foot goes down, and 0.2 mm above "upright" the disc meets the edge
    of the bin. The program once lowered the foot first."""
    locks, down, up = started(), Command(foot="down", feed=10.0), Command(feed=-10.0)
    for carriage in (0.0, 5.0, 10.9, 11.3):
        s = Senses(carriage=carriage)
        assert locks.guard(s, down).foot == "hold" and locks.guard(s, down).feed == 10 and locks.guard(s, up).feed == -10
        for closed in (False, True):
            c = locks.guard(replace(s, foot_up=False, foot_closed=closed), down)
            assert c.foot == "hold" and c.feed == 0
            c = locks.guard(replace(s, foot_up=False, foot_closed=closed), up)
            assert c.foot == "up" and c.feed == 0
    s = Senses(carriage=CFG.tip_travel)
    assert locks.guard(s, down).foot == "down" and locks.guard(replace(s, carriage=13.0), down).feed == 0      # further only onto a closed foot
    assert locks.guard(replace(s, foot_up=False, foot_closed=True), down).feed == 10
    assert locks.guard(replace(s, foot_up=False), up).feed == 0 == locks.guard(replace(s, foot_up=False, carriage=12.4), up).feed
    assert locks.guard(replace(s, foot_up=False, carriage=12.6), up).feed == -10
    for carriage, paddle, feed in ((11.5, 15.0, 0), (3.5, 15.0, 0), (11.5, 16.5, -10), (3.5, 16.5, -10), (3.0, 5.0, -10), (13.0, 5.0, -10)):
        assert locks.guard(replace(s, carriage=carriage, paddle=paddle), up).feed == feed      # nor does it tip back onto the paddle
    for change in (dict(paddle=12.0), dict(paddle=30.0), dict(bumper="left"), dict(tilt=15.0), dict(speed=0.05)):
        assert locks.guard(replace(Senses(), **change), down).feed == 0


@pytest.mark.parametrize("wish", ["pack", "half", "out"])
def test_the_paddle_does_not_swing_back_into_the_leaning_screw(wish):
    for carriage, paddle, goes in ((2.4, 0.0, False), (4.5, 5.0, False), (3.0, 11.0, False), (0.0, 0.0, True), (3.0, 13.0, True), (12.0, 5.0, True)):
        if goes and carriage and wish != "pack":
            continue                                # the back door opens only at the top
        assert (started().guard(Senses(carriage=carriage, paddle=paddle), Command(paddle=wish)).paddle == wish) == goes


def test_low_torque_in_air_and_at_the_top():
    locks = started()
    assert locks.guard(replace(PARKED, carriage=45.0), SCREW).torque == CFG.air_torque
    assert locks.guard(replace(PARKED, carriage=20.0), SCREW).rpm == 0      # still high above the grass
    assert locks.guard(Senses(paddle=0.0), EJECT).torque == CFG.top_torque
    assert locks.guard(Senses(paddle=0.0), replace(EJECT, rpm=60)).torque == CFG.air_torque     # forwards only to rock it loose
    assert locks.guard(Senses(paddle=22.0), EJECT).rpm == 0                 # the paddle stands in the way


@pytest.mark.parametrize("change", [dict(carriage=5.0), dict(foot_up=False), dict(paddle=30.0), dict(paddle=math.nan), dict(bumper="front")])
def test_no_driving_with_anything_down_or_open(change):
    assert not started().guard(replace(Senses(), **change), ROLL).drives


def test_bumper_lets_the_robot_ease_away_only():
    locks = started()
    touched = Senses(bumper="front")
    assert locks.guard(touched, Command(fwd=-0.05)).fwd == -0.05
    assert not locks.guard(touched, Command(fwd=-0.3)).drives
    assert not locks.guard(touched, Command(fwd=0.05)).drives


@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("way", [1, -1])
def test_touched_at_its_side_it_may_only_go_back_the_way_it_came(side, way):
    """It always eased backwards then, also when it had met the thing while going backwards, and nothing looks to the rear."""
    locks, s = started(), Senses(bumper=side)
    turns(locks, Senses(), Command(fwd=0.15 * way), 1)
    for _ in range(3):                                                      # and easing away does not turn the rule round
        assert locks.guard(s, Command(fwd=-0.05 * way)).fwd == -0.05 * way and not locks.guard(s, Command(fwd=0.05 * way)).drives


def test_fence_and_fix_limit():
    locks = started()
    assert not locks.guard(Senses(), ROLL, room=-0.05, room_ahead=-0.10).drives
    assert locks.guard(Senses(), ROLL, room=-0.10, room_ahead=-0.07).drives         # the way back in is open
    assert not locks.guard(Senses(), ROLL, unfixed=CFG.no_fix_limit).drives


def test_no_turning_where_a_corner_would_swing_over_the_edge():
    locks, corner = started(), math.hypot(PARAMS["body"]["length"], PARAMS["body"]["width"]) / 2000
    for from_edge, may in ((corner, False), (corner + 0.02, False), (corner + 0.04, True)):
        room = from_edge - CFG.keep_out
        assert bool(locks.guard(Senses(), Command(turn=1.0), room=room, room_ahead=room).turn) == may
    assert locks.guard(Senses(), Command(fwd=0.05), room=-0.2, room_ahead=-0.19).drives     # sliding away stays open


def test_carriage_goes_down_only_onto_a_closed_foot():
    locks = started()
    assert locks.guard(replace(PARKED, foot_closed=False), SCREW).feed == 0
    assert locks.guard(replace(PARKED, paddle=5.0), SCREW).feed == 0        # the tipping screw would hit the paddle
    assert locks.guard(PARKED, Command(foot="up", feed=-5)).feed == -5
    assert locks.guard(replace(PARKED, bumper="left"), SCREW).feed == 0
    assert locks.guard(replace(PARKED, tilt=15.0), SCREW).feed == 0
    c = locks.guard(PARKED, Command(foot="up", paddle="front"))
    assert c.foot == "hold" and c.paddle == "hold"                          # not with the coil in the ground


def test_the_lift_is_strong_only_where_no_finger_can_be():
    """Full strength only with the foot pressed on the ground and the tip in the soil. Well greased, two T8x8 screws turn three
    quarters of the work into push. The safety standard for robot mowers allows 130 N on a trapped limb for longer than half
    a second; the first turn into firm soil needs 27 N."""
    locks, up = started(), Command(foot="down", feed=-5.0)
    at = {depth: replace(PARKED, carriage=CFG.air_gap + depth) for depth in (-40.0, -5.0, 5.0, 20.0, 60.0)}
    for depth, s in at.items():
        assert locks.guard(s, replace(SCREW, lift_torque=9.0)).lift_torque == (CFG.raise_torque if depth > CFG.pitch else CFG.push_torque)
        assert locks.guard(s, up).lift_torque == (CFG.raise_torque if depth > 0 else CFG.push_torque)
        for change in (dict(bumper="left"), dict(foot_closed=False)):
            assert locks.guard(replace(s, **change), up).lift_torque == CFG.push_torque
    force = 2 * CFG.push_torque * math.tau / (PARAMS["lift"]["lead"] / 1000)
    assert 0.75 * force < 130 and 0.4 * force > 1.3 * max(PARAMS["soil"]["start_push"])


def test_an_unknown_tool_gets_no_power():
    locks = started()
    assert name_of(10.4) == "corkscrew" and name_of(47.0) == "" and name_of(math.inf) == ""
    for s, wish in ((PARKED, SCREW), (Senses(), ROLL)):
        c = locks.guard(replace(s, tool=name_of(47.0)), wish)
        assert locks.latched == "unknown tool" and not (c.drives or c.rpm or c.feed)
        assert not press_start(locks, replace(s, tool="")) and press_start(locks, s)
        under_way(locks)


def test_back_door_opens_only_at_rest_with_everything_up():
    locks, sweep = started(), Command(paddle="out")
    assert locks.guard(Senses(), sweep).paddle == "out"
    for change in (dict(foot_up=False), dict(speed=0.05), dict(carriage=30.0), dict(bumper="rear")):
        assert locks.guard(replace(Senses(), **change), sweep).paddle == "hold"
    assert locks.guard(Senses(), replace(sweep, fwd=0.1)).paddle == "hold"


def test_any_wish_in_any_situation_is_made_safe():
    rng = random.Random(1)
    pick = rng.choice
    ran = drove = 0
    for _ in range(30000):
        s = Senses(age=pick((0, 0, 1)), speed=pick((0, 0, 0.1)), tilt=pick((2, 2, 15, 25)), lifted=rng.random() < 0.1,
                   bumper=pick(("", "", "", "front", "rear", "left")), stop_button=rng.random() < 0.1, foot_closed=pick((True, False)),
                   foot_up=pick((True, False)), carriage=pick((0.0, 0.0, 5.0, 11.0, 12.0, 20.0, 50.0, 60.0, 125.0)), paddle=pick((0.0, 12.0, 22.0, 35.0, 44.0)))
        w = Command(pick((0, 0, 0.2, -0.05)), pick((0, 0, 0.1)), pick((0, 0, 1)), pick(("up", "down")), pick(("front", "pack", "half", "out")),
                    pick((-10, 0, 10)), pick((-60, 0, 20)), 9.0)
        c = started().guard(s, w)
        bad = s.stop_button or s.lifted or s.tilt > CFG.tilt_off or s.age > CFG.max_age
        assert not (bad and (c.rpm or c.feed or c.drives))
        if c.rpm:
            ran += 1
            assert not s.bumper
            assert (s.foot_closed and s.speed < CFG.still and not c.drives) or (s.carriage < 1 and s.paddle < 10)
            assert c.torque <= (CFG.spindle_limit if s.carriage > CFG.air_gap - 2 else CFG.top_torque if c.rpm < 0 else CFG.air_torque)
        if c.drives:
            drove += 1
            assert s.carriage < 1 and s.foot_up and s.paddle < 28 and c.foot == "up" and c.paddle in ("front", "pack", "hold")
        assert c.lift_torque <= (CFG.raise_torque if s.foot_closed and not s.bumper and s.carriage > CFG.air_gap else CFG.push_torque)
        assert not (c.foot == "down" and (s.bumper or s.tilt >= CFG.tilt_level or c.drives))
        if c.feed > 0:
            assert 16 < s.paddle < 28 and s.speed < CFG.still and not c.drives and not s.bumper
            assert s.foot_up if s.carriage < 11.4 else s.foot_closed or s.foot_up and s.carriage < 13
        if s.carriage < 11.4:
            assert c.foot != "down"
        if s.carriage < 11.4 and c.feed or s.carriage < 12.5 and c.feed < 0:
            assert s.foot_up and (s.carriage < 4 or s.paddle > 16)
    assert ran > 300 and drove > 100


# ---- map, lanes, position -----------------------------------------------------------------------------------
def test_margins():
    pond = Zone("drop", CFG.keep_out_drop, points=((2, 2), (3, 2), (3, 3), (2, 3)))
    m = LawnMap(BOX, [pond], CFG.keep_out)
    assert m.room(1.0, 4.0) == pytest.approx(1.0 - CFG.keep_out)
    assert m.room(1.9, 2.5) == pytest.approx(0.1 - CFG.keep_out_drop)
    assert m.room(2.5, 2.5) < 0 and m.room(-1, 1) < 0


def test_route_goes_round():
    m = LawnMap(BOX, [Zone("bed", 0.25, points=((2, 0.5), (3, 0.5), (3, 4), (2, 4)))], 0.25)
    path = [(1.0, 1.0), *m.route((1.0, 1.0), (4.0, 1.0))]
    assert path[-1] == (4.0, 1.0) and len(path) > 2
    for a, b in zip(path, path[1:]):
        assert min(m.room(a[0] + (b[0] - a[0]) * k / 50, a[1] + (b[1] - a[1]) * k / 50) for k in range(51)) > -0.03
    walled = LawnMap(BOX, [Zone("bed", 0.25, points=((2, -1), (3, -1), (3, 6), (2, 6)))], 0.25)
    assert walled.route((1.0, 1.0), (4.0, 1.0)) is None


def test_lanes_stay_in_and_cover():
    m = LawnMap(BOX, [Zone("trunk", 0.25, centre=(3, 2), radius=0.2)], 0.25)
    ls = lanes.plan(m, CFG.lane)
    assert all(m.room(a[0] + (b[0] - a[0]) * k / 40, a[1] + (b[1] - a[1]) * k / 40) > -0.01 for a, b in ls for k in range(41))
    for x in range(5, 56):
        for y in range(5, 46):
            p = x / 10, y / 10
            assert m.room(*p) < 0.02 or any(lanes.passes(a, b, p, CFG.lane / 2 + 0.05) for a, b in ls)


def test_position_ignores_a_jump_and_trims_the_heading():
    w = Locator(0.0, 0.0, 0.05)                                             # starts three degrees wrong
    for k in range(200):
        w.update(Senses(fix=(0.02 * (k + 1), 0.0), odom=(0.02, 0.0)))
    assert w.pos == pytest.approx((4.0, 0.0), abs=0.02) and abs(w.heading) < 0.01
    w.update(Senses(fix=(4.6, 0.3)))
    assert w.rejected == 1 and w.pos == pytest.approx((4.0, 0.0), abs=0.02)
    for _ in range(10):
        w.update(Senses(odom=(0.05, 0.0)))
    assert w.unfixed == pytest.approx(0.5) and w.x == pytest.approx(4.5, abs=0.03)


def test_same_plant_is_logged_once():
    log, m = WeedLog(CFG), LawnMap(BOX, [], 0.25)
    for k in range(5):
        log.sight(3.0 + 0.004 * k, 3.0, m, 0)
        log.sight(0.1, 3.0, m, 0)
    assert [w.status for w in log.weeds] == ["seen", "edge"]                # the second is too close to the border


# ---- a toy robot without noise ------------------------------------------------------------------------------
def seen_from(me, place):
    """Ahead, to the left, and the angle to turn left: a place on the lawn as the robot sees it."""
    dx, dy, c, s = place[0] - me[0], place[1] - me[1], math.cos(me[2]), math.sin(me[2])
    return dx * c + dy * s, -dx * s + dy * c, math.remainder(place[2] - me[2], math.tau)


class Toy:
    """Obeys every command at once. No slip, no noise; faults are switched on by the tests. Its servos hang behind the motors'
    switch, like the real ones: without a supply they neither move nor answer. How high its lift is and how far its screw has turned
    it knows only as the controller does: from the servos' angles, counted with the firmware's rules, and a sensor near the lift's top."""

    PLACES = dict(front=0.0, pack=22.0, half=30.0, out=44.0)

    def __init__(self, weeds=(), pose=DOCK, firm=False, stubborn=0, sticky=0, block=None, uneven=0, blocked_paddle=99.0):
        self.x, self.y, self.h = pose
        self.weeds, self.firm, self.stubborn = [list(w) for w in weeds], firm, stubborn
        self.foot, self.paddle, self.carriage, self.turns, self.plug, self.bin = 0.0, 22.0, 0.0, 0.0, 0, 0
        self.uneven, self.blocked_paddle, self.footed = uneven, blocked_paddle, 0        # so many times the foot does not close
        self.disc, self.tilt, self.twist, self.dumped, self.reach = 0.0, 2.0, 0.0, 0, 22.0      # disc: turns above the tip of the screw
        self.t, self.fix, self.extra, self.amps, self.fixless, self.volts = 0.0, True, {}, 0.0, 0.0, 12.4
        self.pulled, self.missed, self.sticky, self.eased = 0, False, sticky, True
        self.block, self.squeezed = block, 0.0      # something the carriage lands on, mm below its top; how long it is pressed
        self.falls, self.loose, self.grips = [], [], True       # where, seen from the screw, the next weeds land that fall off; those on the ground; can the coil take them up?
        self.grip, self.window = 1.0, (-0.005, 0.005)           # share of the wheels' way that the robot really moves; where the dock's contacts touch, m short of the docked place
        self.dirty, self.mark, self.dock = 0, True, DOCK        # so many dockings bring no charge; the camera sees the dock's mark; where the dock really is
        self.docked, self.dockings = True, 0
        self.lit, self.silent, self.quiet, self.last = 0.0, 0.0, False, None    # s since the supply came on; s since the last answer; data line broken
        self.heaps = []                             # where the tail stood when weeds came out
        self.button, self.lift, self.screw = Button(CFG), Turns(*CFG.count_lift), Turns(*CFG.count_screw)
        for counter in (self.lift, self.screw):
            counter.set(0.0, 0.0)
            counter.heard = False
        self.rooted = False                         # the weed comes only at the lift's full strength
        self.wound = False                          # somebody has wound the lift by whole turns, against the instructions, and nobody can notice

    def step(self, c, dt=0.1):
        self.t += dt
        self.lit = self.lit + dt if c.power else 0.0
        answers = self.lit > 0.1 - 1e-9 and not self.quiet
        self.silent = 0.0 if answers else self.silent + dt
        moves = bool(c.power and c.feed), bool(c.power and c.rpm)
        assert answers or self.quiet or not (c.drives or c.feed or c.rpm) and c.foot == c.paddle == "hold"
        if self.quiet and c.power and self.last:
            c = replace(self.last, power=True)                              # nothing reaches the servos, so they go on as before
        self.last = c if c.power else None
        go = c.fwd * dt, c.left * dt
        cs, sn = math.cos(self.h), math.sin(self.h)
        self.x += self.grip * (go[0] * cs - go[1] * sn)
        self.y += self.grip * (go[0] * sn + go[1] * cs)
        self.h += c.turn * dt
        self.fixless = 0.0 if self.fix else self.fixless + math.hypot(*go)
        assert c.power or not (c.drives or c.feed or c.rpm)
        if c.feed and self.carriage < 11.3 and not self.wound:
            assert self.foot < 0.1 and (self.carriage <= 3 or self.paddle > 14), "the leaning screw meets the bin or the paddle"
        if c.foot != "hold":
            self.footed += self.foot == 0 and c.foot == "down"
            self.foot = max(0.0, min(1.0, self.foot + (0.2 if c.foot == "down" else -0.2)))
        if c.paddle != "hold":
            goal = min(self.PLACES[c.paddle], self.reach) if c.paddle == "pack" else self.PLACES[c.paddle]
            self.paddle += max(-5.0, min(5.0, min(goal, self.blocked_paddle) - self.paddle))
            if self.paddle > 40:
                if self.bin:
                    self.heaps.append((self.x - 0.15 * cs, self.y - 0.15 * sn, 0.0))
                    assert abs(self.heaps[-1][0] - DROP[0]) < CFG.mat[0] / 2 and 0 < self.heaps[-1][1] < CFG.mat[1]        # on the mat
                self.bin, self.dumped = 0, self.dumped + self.bin
        for heap in self.heaps:                                             # never drives over what it has emptied out, and never turns on it
            ahead, side, _ = seen_from((self.x, self.y, self.h), heap)
            assert abs(ahead) > 0.125 or abs(side) > 0.106, "on a heap"
        depth = self.carriage - CFG.air_gap
        self.missed = self.missed and depth > 0
        jam = self.firm == "stone" and depth > 30 and c.rpm > 0
        if self.firm == "clay" and depth > 5 and c.rpm > 0:
            self.twist += 0.02                                              # the soil turns the robot instead
        stuck = self.plug and self.carriage < 1 and c.rpm < 0 and self.disc < 1.9 and self.sticky   # soil holds the disc half way
        self.eased = self.eased and not stuck
        if self.plug and self.carriage < 1 and c.rpm > 0 and not self.eased:                          # each rocking frees it a little
            self.sticky, self.eased = max(0, self.sticky - 1), True
        jam = jam or bool(stuck)
        self.amps = 2.3 if jam else 0.6 if c.rpm else 0.0
        turned = 0 if jam else c.rpm / 60 * dt
        self.turns += turned
        if depth > -1 and self.foot == 1:                                   # the turf holds the disc, the screw winds through it
            self.disc = max(0.0, min(CFG.coil_turns, self.disc + turned))
        elif self.carriage < 1 and turned < 0:                              # the disc walks down and pushes the weed out
            assert self.paddle < 10
            self.disc = max(0.0, self.disc + turned)
            if self.plug and self.disc == 0 and self.falls:
                f, w = self.falls.pop(0)
                self.plug, self.loose = 0, [*self.loose, [self.x + f * cs - w * sn, self.y + f * sn + w * cs]]
                self.weeds.append(self.loose[-1])
            elif self.plug and self.disc == 0:
                self.bin, self.plug = self.bin + 1, 0
        if c.feed < 0 and 0 < self.carriage < 1 and self.disc > CFG.coil_turns - 0.01:
            assert abs(math.remainder(self.turns - CFG.park, 1.0)) < 0.05   # the disc's leaf must clear its rib when the screw tips
        jam = jam or self.block is not None and c.feed > 0 and self.carriage + c.feed * dt > self.block
        self.squeezed += dt * (self.block is not None and c.feed > 0 and self.carriage > self.block - 1.2)
        jam = jam or self.rooted and depth > 0.7 * CFG.depth and c.feed < 0 == c.rpm and c.lift_torque < CFG.raise_torque
        self.carriage = max(0.0, min(126.0, self.carriage + (0 if jam and (c.feed > 0 or self.rooted) else c.feed * dt)))
        if self.plug and depth > 0 and c.rpm < 0 and self.disc == 0:         # unscrewed again: it stays in the ground
            self.weeds.append([self.x, self.y])
            self.plug, self.pulled = 0, self.pulled - 1
        if depth > 0.7 * CFG.depth and c.feed < 0 and not c.rpm and not (jam and self.rooted):
            here = [w for w in self.weeds if math.dist(w, (self.x, self.y)) < 0.01]
            if self.stubborn:
                self.stubborn, self.missed = self.stubborn - (not self.missed), True
            elif here and here[0] in self.loose and not self.grips:
                pass
            elif here and not self.missed:
                self.weeds.remove(here[0])
                self.plug, self.pulled = 1, self.pulled + 1
        spots = [((wx - self.x) * math.cos(self.h) + (wy - self.y) * math.sin(self.h),
                  -(wx - self.x) * math.sin(self.h) + (wy - self.y) * math.cos(self.h)) for wx, wy in self.weeds]
        ahead, side, off = seen_from((self.x, self.y, self.h), self.dock)
        was, self.docked = self.docked, math.hypot(ahead, side) < 0.012
        self.dockings += self.docked and not was
        touching = self.docked and self.window[0] < ahead < self.window[1] and abs(side) < 0.008 and abs(off) < 0.1 and self.dockings > self.dirty
        mark = ahead + CFG.mark_ahead * math.cos(off), side + CFG.mark_ahead * math.sin(off), off
        assert math.hypot(ahead, side) > 0.09 or abs(off) < 0.1             # no turning with the nose in the dock
        self.count(c, dt, answers, *moves)
        told = dict(speed=math.hypot(*go) / dt, carriage=max(0.0, LEAD * self.lift.total), turns=self.screw.total / GEAR, spindle_a=self.amps, paddle=self.paddle, foot_up=self.foot == 0,
                    foot_closed=self.foot == 1 and self.footed > self.uneven)
        if answers:
            self.told = told
        elif not (self.quiet and c.power):                                  # no supply: nothing to read. A quiet line: the last values, only older
            self.told = dict.fromkeys(told, math.nan) | dict(foot_up=False, foot_closed=False)
        contact = self.extra.get("start_button", False)
        return Senses(**dict(
            t=self.t, presses=self.button.read(contact, dt), homed=self.lift.known, counted=self.screw.known,
            fix=(self.x, self.y) if self.fix else None, odom=go, yaw=self.h + self.twist, tilt=self.tilt, servo_age=self.silent,
            detections=tuple(d for d in spots if 0.13 < d[0] < 0.36 and abs(d[1]) < 0.13), on_dock=self.docked, volts=self.volts + 0.3 * touching,
            mark=mark if self.mark and 0.16 < mark[0] < 0.355 and abs(mark[1]) < 0.1 else None) | self.told | self.extra)

    def count(self, c, dt, answers, lifts, screws):
        """What the controller does with the servos' angles, as interlocks.h says it."""
        lift, screw = (self.carriage / LEAD % 1.0, GEAR * self.turns % 1.0) if answers else (math.nan, math.nan)
        self.lift.add(lift, dt, lifts)
        self.screw.add(screw, dt, screws)
        top = self.carriage < 2.0                                           # somewhere between 1 and 3 mm
        self.lift.check_top(top)
        if answers and top and not self.lift.known and c.limp:
            self.lift.set(lift, math.remainder(lift, 1.0))
        if answers and c.recount:
            self.screw.set(screw, math.remainder(screw, 0.5))


def drive(pilot, toy, seconds, until=None, watch=None):
    s = toy.step(Command(foot="hold", paddle="hold", power=toy.lit > 0 or toy.t == 0))
    for _ in range(int(seconds * 10)):
        c = pilot.step(s)
        if watch:
            watch(pilot, toy, s, c)
        if until and until(pilot):
            break
        s = toy.step(c)
    return pilot


def by_hand(pilot, toy):
    """Somebody presses start."""
    for contact, seconds in ((False, 1), (True, 0.5), (False, 0.1)):
        toy.extra = dict(start_button=True) if contact else {}
        drive(pilot, toy, seconds)


def pilot_for(toy=None, cfg=CFG, zones=(), **kw):
    p = Pilot(cfg, LawnMap(BOX, list(zones), CFG.keep_out), DOCK, DROP, **kw)
    under_way(p.locks)
    p.away = p.job = True
    if toy and (toy.x, toy.y, toy.h) != DOCK:
        p.where, p.left_off = Locator(toy.x, toy.y, toy.h), (toy.x, toy.y)
    return p


def pull_once(toy, touch=lambda pull: {}):
    """One pull behind the interlocks. Returns the pull, its phases in order and the deepest place."""
    pull, order, locks, s, deepest = Pull(CFG), [], started(), toy.step(Command()), 0.0
    while not pull.result and toy.t < 150:
        toy.extra = touch(pull)
        c = locks.guard(s, pull.step(s))
        assert not (s.bumper and c.rpm)
        order += [] if order and order[-1] == pull.phase else [pull.phase]
        s = toy.step(c)
        deepest = max(deepest, toy.carriage - CFG.air_gap)
    assert toy.carriage < 1 and toy.foot == 0                               # whatever happened, it leaves nothing in the ground
    return pull, order, deepest


def test_pull_runs_in_order():
    toy = Toy([DOCK[:2]])
    pull, order, deepest = pull_once(toy)
    way = [q for q in order if q not in ("press", "ease")]
    assert way == ["upright", "foot", "down", "bite", "snug", "screw", "lift", "clear", "shake", "park", "rise", "open", "eject"]
    assert pull.result == "ok" and CFG.depth - 1 < deepest < CFG.depth + 1.5 and order.count("press") == CFG.pack_strokes
    assert toy.bin == 1 and toy.plug == 0 and pull.packed > CFG.full_deg and toy.t < 45


@pytest.mark.parametrize("late", [0, 1, 3])
def test_the_screw_rests_in_the_same_place_after_every_pull(late):
    """A controller that has lost its count reckons with that, a sixth of a turn either way. The sensor values come up to 0.3 s late."""
    toy, pull, locks, line = Toy([DOCK[:2]]), Pull(CFG), started(), []
    s = toy.step(Command())
    while not pull.result:
        line = [*line, s][-1 - late * (pull.phase == "eject"):]
        s = toy.step(locks.guard(s, pull.step(line[0])))
    assert pull.result == "ok" and toy.disc == 0 and abs(math.remainder(toy.turns - CFG.park, 1.0)) < 0.12


@pytest.mark.parametrize("sticky, result", [(2, "ok"), (99, "stuck")])
def test_sticky_soil_is_rocked_loose_or_calls_for_help(sticky, result):
    toy = Toy([DOCK[:2]], sticky=sticky)
    pull, order, _ = pull_once(toy)
    assert pull.result == result and toy.bin == (result == "ok") and toy.t < 65
    assert order.count("rock") == (sticky if result == "ok" else CFG.rocks)


@pytest.mark.parametrize("block", [15.0, 45.0])
def test_a_finger_in_the_way_is_let_go_at_once(block):
    toy = Toy([DOCK[:2]], block=block)
    pull, order, _ = pull_once(toy)
    assert pull.result == "bumped" and "bite" not in order and toy.squeezed < 0.8 and toy.weeds


@pytest.mark.parametrize("block", [15.0, 45.0])
def test_a_trapped_finger_is_let_go_also_when_the_person_grabs_the_robot(block):
    toy, turns = Toy([DOCK[:2]], block=block), []

    def touch(pull):
        turns.append(toy.turns)
        return dict(bumper="left") if toy.squeezed else {}
    pull, order, _ = pull_once(toy, touch)
    assert pull.result == "bumped" and toy.squeezed < 0.4 and toy.t < 12 and turns[-1] == 0     # and the screw never turns


def test_a_touch_while_the_foot_comes_down_sends_it_up_again():
    toy = Toy([DOCK[:2]])
    pull, order, _ = pull_once(toy, lambda pull: dict(bumper="front") if toy.foot > 0.3 else {})
    assert pull.result == "bumped" and order == ["upright", "foot", "rise"] and toy.t < 6


@pytest.mark.parametrize("late", [0, 1, 3])
@pytest.mark.parametrize("when", [0.0, 0.1, 0.2, 0.3, 0.5, 0.8])
def test_touched_while_the_screw_stands_up_it_goes_back_to_the_top(late, when):
    """The commands come up to 0.3 s late. It once took "at the top" from a reading taken before the lift had started, went on with the search,
    and stood still with the screw half way up."""
    toy, pull, locks, seen, wishes, touched = Toy([DOCK[:2]]), Pull(CFG), started(), [], [Command()] * late, 0
    s = toy.step(Command())
    while not pull.result and toy.t < 60:
        seen += [toy.t] if pull.phase == "upright" and toy.paddle > CFG.full_deg and s.foot_up else []
        toy.extra = dict(bumper="left") if seen and toy.t >= seen[0] + when - 1e-9 and toy.t < seen[0] + when + 0.3 else {}
        touched += bool(toy.extra)
        wishes.append(pull.step(s))
        s = toy.step(locks.guard(s, wishes.pop(0)))
    for wish in wishes + [Command()] * 3:
        s = toy.step(locks.guard(s, wish))
    assert touched and pull.result == "bumped" and toy.carriage < 0.5 and toy.foot == 0


@pytest.mark.parametrize("at", [4.5, 6.0, 11.0])
def test_a_paddle_held_forward_on_the_way_up_is_not_run_into(at):
    """The screw tips back past the paddle. It looked at the paddle only on the way down."""
    toy, pull, locks = Toy([DOCK[:2]]), Pull(CFG), started()
    s = toy.step(Command())
    while not pull.result and toy.t < 90:
        s = toy.step(locks.guard(s, pull.step(s)))      # the toy itself makes sure that they do not meet
        if pull.phase == "rise" and toy.carriage < at:
            toy.paddle = 5.0
            s = replace(s, paddle=5.0)
    assert pull.result == "stuck" and toy.carriage > at - 1.1


@pytest.mark.parametrize("at", [120.0, 60.0, 20.0])
def test_something_that_holds_the_lift_calls_for_help(at):
    toy, locks, since = Toy([DOCK[:2]]), started(), None
    pull, s = Pull(CFG), toy.step(Command())
    while not pull.result:
        s = toy.step(locks.guard(s, pull.step(s)))
        if pull.phase in ("lift", "clear", "rise", "unscrew") and toy.carriage < at:
            toy.carriage, since = at, since or toy.t
            s = replace(s, carriage=at)
        assert toy.t < 120
    assert pull.result == "stuck" and since and toy.t - since < 60


PHASES = ("upright", "foot", "down", "bite", "snug", "screw", "lift", "clear", "shake", "park", "rise", "open", "eject", "press", "ease")


@pytest.mark.parametrize("phase", PHASES)
@pytest.mark.parametrize("late", [0.0, 0.7])
def test_stop_in_the_middle_of_a_pull_and_start_again(phase, late):
    """What is on the screw still goes into the bin, the disc is back at the tip, and the robot goes on with the lawn."""
    toy, seen = Toy([(3.0, 3.0)], pose=(2.6, 3.0, 0.0)), []
    p = pilot_for(toy)
    p.state, p.lanes = "search", [((2.6, 3.0), (3.6, 3.0))]

    def watch(q, b, s, c):
        if q.pull and q.pull.phase == phase:
            seen.append(b.t)
        since = b.t - seen[0] - late if seen else -1
        b.extra = dict(stop_button=True) if 0 <= since < 2 else dict(start_button=True) if 5 < since < 5.5 else {}
        if 0.2 < since < 5:
            assert q.state == "stopped" and not (c.power or c.drives or c.feed or c.rpm)
    drive(p, toy, 400, watch=watch, until=lambda q: q.state == "done")
    assert p.state == "done" and toy.pulled == 1 and p.log.weeds[0].status == "pulled"
    assert toy.plug == 0 and toy.disc < 0.05 and toy.bin == 0 and toy.dumped == 1


@pytest.mark.parametrize("how", [dict(stop_button=True), dict(lifted=True), dict(tilt=30.0)])
def test_a_stop_just_as_the_screw_leaves_the_ground(how):
    """Stopped at every tenth of a second there. Once it went on lifting to where the screw may not turn any more, and no press of
    start could ever finish the pull: the weed stayed on the screw."""
    for tenth in range(0, 60):
        toy, since = Toy([DOCK[:2]]), []
        p = pilot_for(toy)
        p.state, p.pull, p.target = "pull", Pull(CFG), WeedLog(CFG).weeds
        p.log.sight(3.0, 3.0, p.lawn, 0.0)
        p.target = p.log.weeds[0]

        def watch(q, b, s, c):
            if q.pull and q.pull.phase in ("lift", "clear") and q.pull._depth(s) < 25:
                since.append(b.t)
            t = b.t - since[0] - tenth / 10 if since else -1
            b.extra = dict(how) if 0 <= t < 2 else dict(start_button=True) if 5 < t < 5.5 else {}
        drive(p, toy, 100, watch=watch, until=lambda q: q.load or toy.t > 90)
        assert toy.plug == 0 and toy.bin == 1 and not p.locks.latched, (tenth, p.why_stopped)


@pytest.mark.parametrize("wound_up", [10, 25, 45, 200])
def test_a_person_has_wound_the_lift_up_a_little(wound_up):
    """After a stop in mid-pull. Up there the screw may not turn, and it does not come down again: there may be a hand under it. So the
    person has to wind the lift on, all the way to the top."""
    toy = Toy([DOCK[:2]])
    p, seen = pilot_for(toy), []
    p.log.sight(3.0, 3.0, p.lawn, 0.0)
    p.state, p.pull, p.target = "pull", Pull(CFG), p.log.weeds[0]

    def watch(q, b, s, c):
        seen.append(b.t) if q.pull and q.pull.phase == "clear" and not seen else None
        t = b.t - seen[0] if seen else -1
        if 1 < t < 1.05 or 1 < t - 0.1 < 1.05 and b.carriage > CFG.air_gap:
            b.carriage = max(0.0, CFG.air_gap - wound_up)
        b.extra = dict(stop_button=True) if 0 <= t < 2 else dict(start_button=True) if 5 < t < 5.5 else {}
        assert not c.feed > 0 or not seen
    drive(p, toy, 120, watch=watch, until=lambda q: q.load or q.locks.latched and seen and toy.t > seen[0] + 6)
    if wound_up < 200:
        assert p.why_stopped == "lost its place" and toy.bin == 0
        toy.carriage = 0.0
        by_hand(p, toy)
        drive(p, toy, 60, until=lambda q: q.load)
    assert toy.bin == 1 and toy.plug == 0 and not p.locks.latched


def at_a_weed(*weeds, **kw):
    """Close to a weed, with one short lane to do."""
    toy = Toy(weeds or [(3.0, 3.0)], pose=(2.6, 3.0, 0.0), **kw)
    p = pilot_for(toy)
    p.state, p.lanes = "search", [((2.6, 3.0), (3.6, 3.0))]
    return toy, p


def stop_in(toy, p, phase, late=0.2):
    """The red button for a second, so long after that phase of the pull has begun."""
    drive(p, toy, 300, until=lambda q: q.pull and q.pull.since is not None and q.pull.phase == phase and toy.t - q.pull.since >= late)
    assert p.pull.phase == phase
    toy.extra = dict(stop_button=True)
    drive(p, toy, 1)
    toy.extra = {}


def see_to_it(toy, p):
    """What a person does when it calls because of the lift or the screw. False when it has not called for that."""
    if p.why_stopped == "look at the screw":
        toy.plug, toy.disc, toy.turns = 0, 0.0, float(round(toy.turns))
    elif p.why_stopped in ("lost its place", "screw not at the top"):
        toy.carriage, toy.foot = 0.0, 0.0       # out of the ground, then the foot up by its crank, then on to the top
    return p.why_stopped in ("look at the screw", "lost its place", "screw not at the top")


@pytest.mark.parametrize("phase", ["bite", "screw", "lift", "clear", "shake", "park"])
@pytest.mark.parametrize("wound", [3, 8, 16, 24, 40, 48, -16])
@pytest.mark.parametrize("rooted", [False, True])
def test_no_full_strength_on_a_lift_that_somebody_has_wound(phase, wound, rooted):
    """Behind the red button, and then start. The servo's angle does not tell whole turns, 8 mm each. So the program took the tip for deep in the
    soil while it was in the air, perhaps above a finger. In the end nothing is on the screw, and no weed is lost without a word."""
    toy, p = at_a_weed()
    stop_in(toy, p, phase)
    toy.rooted, toy.wound = rooted, True
    toy.carriage = min(126.0, max(0.0, toy.carriage - wound))

    def watch(q, b, s, c):
        assert c.lift_torque <= CFG.push_torque or b.carriage > CFG.air_gap - 0.5 or not c.feed
    for _ in range(4):
        by_hand(p, toy)
        drive(p, toy, 300, watch=watch, until=lambda q: q.state == "done" or q.locks.latched)
        if not see_to_it(toy, p):
            break
    assert p.state == "done" and toy.plug == toy.bin == 0 and toy.disc < 0.05


@pytest.mark.parametrize("phase", ["upright", "foot", "down", "bite", "snug", "screw", "lift", "clear", "shake", "park", "rise"])
@pytest.mark.parametrize("above", [4.0, 14.0, 36.0])
@pytest.mark.parametrize("counted", [True, False])
def test_after_a_stop_the_tip_never_comes_down_on_a_hand(phase, above, counted):
    """Somebody has stopped it to take something out from under it, has wound the lift up for that, and a hand is still there when somebody
    presses start. Once the tip came down on it for up to eleven seconds. counted: the lift's count has followed the hand, in small steps.
    Else it has been whole turns, which nothing notices."""
    toy, p = at_a_weed()
    stop_in(toy, p, phase, 0.6 if phase == "down" else 0.0)
    if counted:
        toy.carriage = min(toy.carriage, CFG.air_gap - above)
        toy.lift.set(toy.carriage / LEAD % 1.0, toy.carriage / LEAD)
    else:
        toy.carriage, toy.wound = toy.carriage - LEAD * max(0, math.ceil((toy.carriage - CFG.air_gap + above) / LEAD)), True
    toy.block, seen = toy.carriage, []                                      # the finger touches the tip

    def watch(q, b, s, c):
        seen.append(c.feed)
    for _ in range(4):
        by_hand(p, toy)
        drive(p, toy, 60, watch=watch, until=lambda q: q.pull is None and not q.locks.latched)
        if not see_to_it(toy, p):
            break
    assert p.pull is None and max(seen) <= 0 == toy.squeezed


def test_a_plug_that_does_not_come_gently_after_a_stop_is_left_and_tried_again():
    """The lift has not been at its top since the supply came back, so it may not pull with all its strength."""
    toy, p = at_a_weed()
    toy.rooted = True
    stop_in(toy, p, "screw", 3.0)
    by_hand(p, toy)
    drive(p, toy, 400, until=lambda q: q.state == "done" or q.locks.latched)
    assert p.state == "done" and p.pulls == 2 and toy.pulled == toy.dumped == 1 and p.log.weeds[0].status == "pulled"


@pytest.mark.parametrize("phase, cause", [
    ("eject", dict(sticky=99)), ("lift", dict(held=True)), ("clear", dict(held=True)), ("rise", dict(held=True)), ("open", dict(paddle=14.0)),
    ("shake", dict(jam=True)), ("screw", dict(touch=70.0)), ("rise", dict(foot=0.4))])
def test_one_press_ends_every_stuck_pull_when_its_cause_is_gone(phase, cause):
    """The word "stuck" once stayed with the pull. So it finished its work after the press, and called again: "pull stuck: press", for ever."""
    toy, p = at_a_weed()
    at = []

    def watch(q, b, s, c):
        if not at and q.pull and q.pull.phase == phase:
            at.append((b.t, b.carriage))
            b.sticky = cause.get("sticky", 0)
        if at and cause:
            if "held" in cause:
                b.carriage = max(b.carriage, at[0][1] - 0.5)
            if "paddle" in cause:
                b.paddle = max(b.paddle, cause["paddle"])
            if "foot" in cause:
                b.foot = max(b.foot, cause["foot"])
            if "jam" in cause:
                b.turns = round(b.turns) + 0.5
            b.extra = dict(bumper="left") if b.t < at[0][0] + cause.get("touch", 0) else {}
    drive(p, toy, 400, watch=watch, until=lambda q: q.locks.latched)
    assert p.why_stopped.startswith("pull stuck")
    cause.clear()
    toy.sticky, toy.extra = 0, {}
    by_hand(p, toy)
    drive(p, toy, 400, watch=watch, until=lambda q: q.state == "done" or q.locks.latched)
    assert p.state == "done" and toy.plug == toy.bin == 0 and toy.disc < 0.05


@pytest.mark.parametrize("phase", ["open", "eject", "press", "ease"])
@pytest.mark.parametrize("low", [0.4, 0.5, 0.9, 1.5, 3.0])
def test_a_lift_nudged_while_the_weed_goes_into_the_bin(phase, low):
    """A few millimetres below its top the paddle may not move. Once it called "pull stuck: open" after every press."""
    toy, p = at_a_weed()
    stop_in(toy, p, phase, 0.2)
    toy.carriage = low
    by_hand(p, toy)
    drive(p, toy, 400, until=lambda q: q.state == "done" or q.locks.latched)
    assert p.state == "done" and toy.pulled == toy.dumped == 1 and toy.plug == 0


def test_another_tool_fits_the_same_slot(monkeypatch):
    """A made-up tool that only pretends to work: it shows that nothing else in the autopilot knows about the corkscrew."""
    class Wand:
        def __init__(self, cfg):
            self.result, self.packed, self.phase, self.steps = "", None, "wave", 0

        def step(self, s):
            self.steps += 1
            self.result = "ok" if self.steps > 20 else ""
            return Command()
    monkeypatch.setitem(TOOLS, "wand", (22.0, Wand))
    assert name_of(21.0) == "wand" and isinstance(treatment("corkscrew", CFG), Pull)
    toy = Toy([(3.0, 3.0)], pose=(2.6, 3.0, 0.0))
    toy.extra = dict(tool="wand")
    p = pilot_for(toy, replace(CFG, tool="wand"))
    p.state = "search"
    drive(p, toy, 200, until=lambda q: q.pulls == 1 and q.state == "check")
    assert p.pulls == 1 and p.state == "check" and toy.carriage == 0


@pytest.mark.parametrize("firm, most", [("stone", 34), ("clay", 28)])
def test_firm_ground_is_left_alone(firm, most):
    """A stone stops the screw; hard clay turns the robot instead. Both ways it backs out and leaves the plant standing."""
    toy = Toy([DOCK[:2]], firm=firm)
    pull, order, deepest = pull_once(toy)
    assert pull.result == "too firm" and deepest < most and "unscrew" in order and "lift" not in order
    assert len(toy.weeds) == 1 and pull.packed is None


def test_does_not_even_start_on_a_steep_slope():
    toy = Toy()
    toy.tilt = CFG.slope_limit + 1
    pull, order, _ = pull_once(toy)
    assert pull.result == "too steep" and "down" not in order


def test_full_bin_keeps_the_screw_up():
    toy = Toy()
    toy.reach = CFG.full_deg - 4                                            # leaves hang over the paddle's edge
    pull, order, _ = pull_once(toy)
    assert pull.result == "full" and "down" not in order


@pytest.mark.parametrize("phase, result", [("bite", "bumped"), ("screw", "bumped"), ("clear", "ok")])
def test_touch_during_a_pull(phase, result):
    """A touch stops the screw at once. Later it backs out; but a weed that is already loose still goes into the bin."""
    toy, count = Toy([DOCK[:2]]), []

    def touch(pull):
        if pull.phase == phase and not count or 0 < len(count) < 10:
            count.append(1)
            return dict(bumper="left")
        return {}
    pull, _, _ = pull_once(toy, touch)
    assert pull.result == result and len(count) == 10 and toy.bin == (result == "ok") and toy.plug == 0


def test_whole_small_lawn():
    weeds = [(2.0, 2.0), (4.0, 3.0), (4.2, 3.1), (5.0, 1.0), (1.0, 4.0), (3.0, 3.5), (3.5, 1.2), (2.5, 4.2), (5.5, 4.4), (4.5, 2.2), (1.5, 2.8), (0.1, 3.0)]
    bed = Zone("bed", 0.25, points=((2.4, 2.3), (3.2, 2.3), (3.2, 3.0), (2.4, 3.0)))
    toy, hard = Toy(weeds), LawnMap(BOX, [bed], CFG.keep_out)
    least = []
    p = drive(pilot_for(zones=[bed]), toy, 5000, until=lambda q: q.state == "done", watch=lambda q, b, s, c: least.append(hard.room(b.x, b.y)))
    assert p.state == "done" and p.why_home == "lawn done"
    assert toy.pulled == 11 and toy.weeds == [[0.1, 3.0]] and p.log.count("edge") == 1  # the last one stands too close to the border
    assert p.empties >= 3 and toy.dumped == 11 and toy.bin == 0 and min(least) > -0.05      # every weed ends up at the drop-off


def test_does_not_go_back_for_ever_to_something_hard_above_the_grass():
    """A stone, a root or a tough crown that stops the screw in the air: two tries, then on to the next."""
    toy = Toy([(3.0, 3.0)], pose=(2.6, 3.0, 0.0), block=45.0)
    p = pilot_for(toy)
    p.state, p.lanes = "search", [((2.6, 3.0), (3.6, 3.0))]
    drive(p, toy, 600, until=lambda q: q.state == "done")
    assert p.state == "done" and p.pulls == 2 and p.log.weeds[0].status == "left"


@pytest.mark.parametrize("fault", [dict(reach=CFG.full_deg - 2), dict(blocked_paddle=30.0)])
def test_a_bin_that_does_not_get_empty_calls_for_help(fault):
    toy = Toy([(2.0 + 0.4 * k, 3.0) for k in range(8)], pose=(1.6, 3.0, 0.0))
    p = pilot_for(toy)
    p.state = "search"

    def watch(q, b, s, c):
        if q.pulls:
            b.reach, b.blocked_paddle = fault.get("reach", 22.0), fault.get("blocked_paddle", 99.0)
    drive(p, toy, 1500, watch=watch, until=lambda q: q.state == "stopped")
    assert p.why_stopped == "the bin does not get empty" and p.empties <= 1 and toy.t < 700


@pytest.mark.parametrize("at", [2.0, 6.0, 10.5])
def test_a_screw_that_does_not_stand_up_calls_for_help(at):
    """A stone or dried soil in the slot that tips it. It once drove from weed to weed, tried it at each of them, and pulled none."""
    toy = Toy([(2.0 + 0.4 * k, 3.0) for k in range(8)], pose=(1.6, 3.0, 0.0), block=at)
    p = pilot_for(toy)
    p.state = "search"
    drive(p, toy, 900, until=lambda q: q.state == "stopped")
    assert p.why_stopped == "the screw does not stand up" and p.pulls == CFG.leaning_max and toy.carriage < 0.5 and toy.foot == 0
    toy.block = None                                                        # somebody has cleaned it
    by_hand(p, toy)
    drive(p, toy, 1500, until=lambda q: q.state == "done" or q.locks.latched)
    assert p.state == "done" and toy.pulled == toy.dumped == 8              # none has been given up because of it


def test_a_screw_that_does_not_stand_up_calls_for_help_also_at_the_only_weed():
    toy, p = at_a_weed()
    toy.block = 6.0
    drive(p, toy, 900, until=lambda q: q.state in ("done", "stopped"))
    assert p.why_stopped == "the screw does not stand up" and p.log.weeds[0].status == "seen"


def test_an_uneven_place_is_left_and_a_foot_that_never_closes_calls_for_help():
    toy = Toy([(3.0, 3.0), (4.0, 3.0)], pose=(2.6, 3.0, 0.0), uneven=2)
    p = pilot_for(toy)
    p.state, p.lanes = "search", [((2.6, 3.0), (4.4, 3.0))]
    drive(p, toy, 600, until=lambda q: q.state in ("done", "stopped"))
    assert p.state == "done" and sorted(w.status for w in p.log.weeds) == ["pulled", "uneven"]
    toy = Toy([(2.0 + 0.4 * k, 3.0) for k in range(8)], pose=(1.6, 3.0, 0.0), uneven=99)
    p = pilot_for(toy)
    p.state = "search"
    drive(p, toy, 900, until=lambda q: q.state == "stopped")
    assert p.why_stopped == "the foot does not close" and toy.footed == CFG.uneven_max and not toy.dumped
    toy.uneven = 0                                                          # the foot was dirty, and somebody has cleaned it
    by_hand(p, toy)
    drive(p, toy, 1500, until=lambda q: q.state == "done" or q.locks.latched)
    assert p.state == "done" and toy.pulled == 5 and p.log.count("uneven") == 3


def test_start_does_not_send_it_back_to_the_same_uneven_place():
    toy = Toy([(3.0, 3.0), (4.0, 3.0)], pose=(2.6, 3.0, 0.0), uneven=2)     # after four other uneven places
    p = pilot_for(toy)
    p.state, p.uneven, p.lanes = "search", CFG.uneven_max - 1, [((2.6, 3.0), (4.4, 3.0))]
    drive(p, toy, 200, until=lambda q: q.state == "stopped")
    by_hand(p, toy)
    drive(p, toy, 400, until=lambda q: q.log.count("pulled") == 1 or q.locks.latched)
    assert not p.locks.latched and [w.tries for w in p.log.weeds] == [1, 2]         # and the count begins anew: the next one gets its two tries


def test_nothing_came_up_so_it_is_not_called_pulled():
    """Somebody touched the robot during the pull and the camera no longer knows the trampled plant."""
    toy = Toy([(3.0, 3.0)], pose=(2.6, 3.0, 0.0))
    p, hidden = pilot_for(toy), []
    p.state = "search"

    def watch(q, b, s, c):
        b.extra = dict(bumper="left") if q.pull and q.pull.phase == "screw" else {}
        if q.state == "check":
            hidden.extend(b.weeds)
            b.weeds = []
    drive(p, toy, 200, watch=watch, until=lambda q: q.log.count("pulled", "doubtful"))
    assert hidden and p.log.weeds[0].status == "doubtful"


@pytest.mark.parametrize("side", ["front", "rear", "left"])
def test_a_touch_that_never_ends_calls_for_help(side):
    toy = Toy(pose=(3.0, 3.0, 0.0))
    p = pilot_for(toy)
    p.state = "search"
    drive(p, toy, 2)
    x, y, toy.extra = toy.x, toy.y, dict(bumper=side)
    drive(p, toy, 30, until=lambda q: q.state == "stopped")
    assert p.why_stopped == "touched all the time" and toy.t < 15 and math.dist((x, y), (toy.x, toy.y)) < 0.08      # "a few centimetres"


def test_second_try_then_leave():
    """The screw brings up turf both times, and something green is still there: for the camera that is the same as a weed that fell off."""
    for stubborn, pulled, status in ((1, 1, "pulled"), (5, 0, "lying")):
        toy = Toy([(3.0, 3.0)], pose=(2.6, 3.0, 0.0), stubborn=stubborn)
        p = pilot_for(toy)
        p.state = "search"
        drive(p, toy, 400, until=lambda q: q.log.count("pulled", "left", "lying"))
        assert toy.pulled == pulled and p.pulls == 2 and p.log.weeds[0].status == status


def test_hard_soil_sends_it_home():
    toy = Toy([(3.0, 2.0), (3.4, 2.0), (3.8, 2.0), (4.2, 2.0), (4.6, 2.0)], pose=(2.5, 2.0, 0.0), firm="clay")
    p = pilot_for(toy)
    p.state = "search"
    drive(p, toy, 900, until=lambda q: q.state == "done")
    assert p.why_home == "soil too firm" and p.pulls == 3 and p.state == "done"


@pytest.mark.parametrize("press", [False, True])
def test_after_hard_soil_it_waits_on_the_dock_until_the_next_morning(press):
    """Rain or dew may soften it. It once went out again after every charge, for three more holes each time, since it had not even forgotten the
    old ones: one more was enough to send it home. A person who presses start knows better."""
    toy = Toy([(2.6 + 0.4 * k, 2.0) for k in range(8)], pose=(2.5, 2.0, 0.0), firm="clay")
    p, trips = pilot_for(toy, runs=9), []
    p.state, p.lanes = "search", [((2.5, 2.0), (5.5, 2.0))]

    def watch(q, b, s, c):
        since = (b.t / 60 + 240) % 1440                                     # minutes since sunrise; it began four hours after that
        b.extra = dict(since_sunrise=since, to_sunset=900 - since)
        if q.state == "undock" and (not trips or b.t - trips[-1][0] > 600):
            trips.append((b.t, q.pulls, q.streak))
    drive(p, toy, 900, watch=watch, until=lambda q: q.state == "charge" and q.charging)
    assert p.why_home == "soil too firm" and p.pulls == 3 and not trips
    left_alone(p, toy, 5, lambda q: q.state == "undock" or toy.t > 3 * 3600 and press, watch)
    if press:
        by_hand(p, toy)
        drive(p, toy, 10, watch=watch)
        assert p.state == "undock" and toy.t < 3.1 * 3600
    else:
        left_alone(p, toy, 19, lambda q: q.state == "undock", watch)
        assert p.state == "undock" and 0 < toy.t / 60 - 1200 - CFG.sun_margin < 5
    drive(p, toy, 900, watch=watch, until=lambda q: q.state == "charge" and q.charging)
    assert p.pulls == 6 and trips[0][1:] == (3, 0)


def body_room(toy):
    """Metres between the body and the border of the box, negative when a corner is outside."""
    cs, sn = math.cos(toy.h), math.sin(toy.h)
    at = [(toy.x + f * cs - w * sn, toy.y + f * sn + w * cs) for f in (0.119, -0.119) for w in (0.104, -0.104)]
    return min(min(x, 6 - x, y, 5 - y) for x, y in at)


@pytest.mark.parametrize("wish", [Command(fwd=0.2), Command(fwd=-0.2), Command(fwd=0.2, turn=0.05), Command(turn=1.0)])
def test_interlocks_hold_against_a_mad_autopilot(wish):
    """The state machine asks for one and the same thing for ever. The gate must have the true position and fix distance."""
    toy = Toy(pose=(4.0, 3.0, 0.3))
    p, least = pilot_for(toy), []
    p.state, p._search, p._fenced = "search", lambda *_: replace(wish), lambda *_: None
    drive(p, toy, 60, watch=lambda q, b, s, c: least.append(body_room(b)))
    assert min(least) > 0.03
    toy = Toy(pose=(2.0, 2.5, 0.0))
    p, toy.fix = pilot_for(toy), False
    p.state, p._search, p._can_afford = "search", lambda *_: replace(wish), lambda *_: True
    drive(p, toy, 60)
    assert toy.fixless <= CFG.no_fix_limit + 0.001


def test_makes_room_before_turning_next_to_an_edge():
    for h in (0.0, math.pi / 2, 2.5):
        toy = Toy(pose=(3.0, 0.14, h))                                      # pushed there by somebody, facing any way
        p, least = pilot_for(toy), []
        p.state, p.lanes = "search", [((3.0, 1.0), (5.0, 1.0))]
        start = body_room(toy)
        drive(p, toy, 60, watch=lambda q, b, s, c: least.append(body_room(b)), until=lambda q: q.where.x > 4.5)
        assert toy.x > 4.4 and min(least) > min(start, 0.05) - 0.005


def test_backs_up_less_far_with_an_edge_behind():
    toy = Toy([(0.42, 3.0)], pose=(0.27, 3.0, 0.0))
    p, least = pilot_for(toy), []
    p.state = "search"
    drive(p, toy, 200, until=lambda q: q.log.count("pulled"), watch=lambda q, b, s, c: least.append(b.x))
    assert toy.pulled == 1 and min(least) > CFG.keep_out - 0.02


def test_does_not_call_the_lawn_done_when_it_is_shut_in():
    toy = Toy(pose=(1.0, 1.0, 0.0))
    p = pilot_for(toy, zones=[Zone("bed", 0.25, points=((3, -1), (3.4, -1), (3.4, 6), (3, 6)))])
    p.state = "search"
    p.lanes = [((4.5, 1.0), (4.5, 4.0))]                                    # on the far side of a bed that spans the lawn
    drive(p, toy, 200, until=lambda q: q.state == "done")
    assert p.state == "done" and p.why_home == "parts out of reach"


@pytest.mark.parametrize("kind", ["no fix", "object"])
def test_its_own_marks_do_not_shut_it_in_for_good(kind):
    """With a hedge along the dock's side it once went home after three minutes, with the whole lawn out of reach. Another time three
    marks for a person at the dock did the same."""
    toy = Toy(pose=(1.5, 2.5, 0.0))                                         # on the dock's side of them
    p = pilot_for(toy, zones=[Zone(kind, 0.0, centre=(3.2, 0.5 * k), radius=0.45) for k in range(11)])
    p.state, p.lanes, p.lanes_long = "search", [((4.0, 1.5), (4.0, 4.5)), ((4.5, 4.5), (4.5, 1.5))], 6.0
    drive(p, toy, 400, until=lambda q: q.state == "done")
    assert p.why_home == "lawn done" and p.state == "done" and p.fresh_starts == 1


@pytest.mark.parametrize("load, reach", [(CFG.max_weeds - 1, 22.0), (0, CFG.full_deg - 2)])
def test_empties_by_count_and_by_feel(load, reach):
    """Either one alone sends it to the drop-off: the number of weeds, or a paddle that cannot press them back far enough."""
    toy = Toy([(3.0, 3.0), (4.0, 3.0)], pose=(2.6, 3.0, 0.0))
    p = pilot_for(toy)
    p.state, p.load = "search", load

    def watch(q, b, s, c):
        b.reach = reach if q.pulls or q.pull and q.pull.phase in ("press", "ease") else 22.0
    drive(p, toy, 120, until=lambda q: q.pulls == 1 and q.state in ("search", "travel") or q.pulls > 1, watch=watch)
    assert p.pulls == 1 and p.state == "travel" and p.then == "back in"


def test_never_drives_past_the_fix_limit():
    toy = Toy(pose=(2.0, 2.0, 0.0))
    p, worst = pilot_for(toy), []

    def watch(q, b, s, c):
        b.fix = b.x < 3.0                                                   # no fix in the right half of the lawn
        worst.append(b.fixless)
    p.state = "search"
    drive(p, toy, 900, watch=watch)
    assert p.retraces > 0 and 0.4 < max(worst) <= CFG.no_fix_limit and p.state != "stopped"


def test_fix_gone_for_good_calls_for_help():
    toy = Toy(pose=(2.0, 2.0, 0.0))
    p = pilot_for(toy)
    p.state, toy.fix = "search", False
    drive(p, toy, 600)
    assert p.why_stopped == "no position" and toy.fixless <= CFG.no_fix_limit
    x = toy.x
    drive(p, toy, 20)
    assert toy.x == x


@pytest.mark.parametrize("how, why", [(dict(hours=0.05), "time"), (dict(volts=10.4), "battery"), (dict(to_sunset=61.0), "daylight")])
def test_goes_home_in_time(how, why):
    toy = Toy(pose=(5.0, 4.0, 0.0))
    p = pilot_for(toy, replace(CFG, hours=how["hours"]) if "hours" in how else CFG)
    p.state, toy.volts = "search", how.get("volts", 12.4)
    toy.extra = {k: v for k, v in how.items() if k == "to_sunset"}
    drive(p, toy, 400, until=lambda q: q.state == "done")
    assert p.state == "done" and p.why_home == why and (why != "time" or toy.t < 180)


def test_does_not_start_in_the_dark():
    for extra in (dict(since_sunrise=20.0), dict(to_sunset=100.0)):
        toy = Toy()
        toy.extra = extra
        assert drive(pilot_for(), toy, 30).state == "ready"
        assert (toy.x, toy.y) == DOCK[:2]


def new_pilot(cfg=CFG, **kw):
    """Just switched on."""
    return Pilot(cfg, LawnMap(BOX, [], CFG.keep_out), DOCK, DROP, **kw)


@pytest.mark.parametrize("extra, volts, fix, why", [
    (dict(since_sunrise=-600.0), 12.4, True, "too dark"), ({}, 10.8, True, "battery not full"), ({}, 12.4, False, "no position")])
def test_a_press_of_start_does_not_last_until_the_next_morning(extra, volts, fix, why):
    """Pressed in the evening: the person has gone, and children may be on the lawn when it could leave hours later."""
    toy, p, moved = Toy(), new_pilot(), []
    toy.volts, toy.fix = volts, fix
    left = {}

    def watch(q, b, s, c):
        hour = 4 < b.t / 3600
        b.volts, b.fix = 12.4 if hour else volts, hour or fix               # hours later nothing would keep it there any more
        light = {} if hour else extra
        b.extra = light | (dict(start_button=True) if 1 < b.t < 1.5 or 18000 < b.t < 18000.5 else {})
        moved.append(b.t) if (b.x, b.y) != DOCK[:2] else None
        left.setdefault(q.state, b.t)
        if 700 < b.t < 18000:
            assert q.state == "stopped" and q.why_stopped == why and not c.power
    drive(p, toy, 18030, watch=watch)
    assert 595 < left["ready"] + CFG.press_lasts < 620 and 18000 < moved[0] < 18015      # a new press is good at once


def test_the_lamps_flash_before_it_leaves_the_dock():
    toy, p, out = Toy(), new_pilot(), []

    def watch(q, b, s, c):
        b.extra = dict(start_button=1 < b.t < 1.5)
        out.append((c.flash, c.drives, b.t))
    drive(p, toy, 30, watch=watch)
    first = next(k for k, (_, drives, _) in enumerate(out) if drives)
    assert p.state in ("search", "travel") and all(flash for flash, _, _ in out[first - 29:first]) and not out[-1][0]


@pytest.mark.parametrize("own, end", [({}, "search"), (dict(go_on_after_charge=False), "stopped")])
def test_one_press_is_good_for_the_whole_lawn_with_the_charging(own, end):
    """After an hour on the charger, and the time that the battery still fills up at the voltage limit, it goes on by itself, and
    flashes before that. A setting keeps it there instead."""
    toy, p, out = Toy(pose=(2.0, 2.0, 0.0)), new_pilot(replace(CFG, **own), runs=3), []
    under_way(p.locks)
    p.away = p.job = True
    p.where = Locator(2.0, 2.0, 0.0)
    p._home(toy.step(Command()), "battery")
    toy.volts = 10.5
    since = []

    def watch(q, b, s, c):
        since.extend([b.t] if q.state == "charge" and not since else [])
        b.volts = 12.5 if since and b.t > since[0] + 3600 else 10.5
        out.append((c.flash, c.drives))
    drive(p, toy, 7000, watch=watch, until=lambda q: since and q.state in ("search", "stopped"))
    assert p.state == end and toy.t > since[0] + 3600 + CFG.top_up
    if end == "search":
        first = max(k for k in range(1, len(out)) if out[k][1] and out[k - 1][0])
        assert all(flash for flash, _ in out[first - 29:first])
    else:
        assert toy.docked and p.why_stopped == "waiting for start"
        by_hand(p, toy)
        assert drive(p, toy, 20, until=lambda q: q.state == "search").state == "search" and not p.locks.latched


def test_stop_button_works_in_every_state():
    seen = {}

    def watch(q, b, s, c):
        if q.state not in seen:
            twin = started()
            cut = twin.guard(replace(s, stop_button=True), c)
            seen[q.state] = not (cut.drives or cut.rpm or cut.feed)
    drive(pilot_for(), Toy([(2.0, 1.0), (4.0, 3.0)]), 900, watch=watch)
    assert all(seen.values()) and {"search", "travel", "close in", "look", "cover", "pull", "back off", "check"} <= set(seen)


def test_switched_on_away_from_the_dock_it_does_not_move():
    """After a battery swap in the middle of the lawn: it cannot know which way it faces, so it waits for the dock."""
    toy = Toy(pose=(4.0, 3.0, 1.0))
    p = Pilot(CFG, LawnMap(BOX, [], CFG.keep_out), DOCK, DROP)

    def press(q, b, s, c):
        b.extra = dict(start_button=int(b.t) % 3 == 0)
    drive(p, toy, 60, watch=press)
    assert p.state == "stopped" and p.why_stopped == "power-on" and (toy.x, toy.y, toy.foot, toy.carriage) == (4.0, 3.0, 0, 0)
    toy.x, toy.y, toy.h = DOCK
    drive(p, toy, 30, watch=press)
    assert p.state in ("search", "travel") and math.dist(p.where.pos, (toy.x, toy.y)) < 0.03 and abs(math.remainder(p.where.heading - toy.h, math.tau)) < 0.05


@pytest.mark.parametrize("low, held, end", [(0.4, None, ""), (0.6, None, ""), (0.95, None, ""), (3.0, None, ""), (11.0, None, "lost its place"),
                                            (20.0, None, "lost its place"), (100.0, None, "lost its place"), (3.0, 2.0, "screw not at the top")])
def test_a_lift_a_little_below_its_top_comes_up_gently(low, held, end):
    """Nudged while the robot was carried. No pull is known, so nothing else brings it up. More than a turn down, the servo's angle does
    not tell how far, so the count comes to its end before the sensor sees the lift. Then a person has to wind it up, or to look
    what holds it."""
    for pose in (DOCK, (2.0, 2.0, 0.0)):
        toy, on_dock, force = Toy(pose=pose), pose == DOCK, []
        toy.carriage = low
        p = new_pilot() if on_dock else pilot_for(toy)
        if not on_dock:
            p.locks.latch("stop button")

        def watch(q, b, s, c):
            if held:
                b.carriage = max(held, b.carriage)
            force.append(c.lift_torque if c.feed else 0.0)
        drive(p, toy, 1, watch=watch)
        by_hand(p, toy)
        drive(p, toy, 20, watch=watch)
        assert max(force) <= CFG.push_torque
        assert p.why_stopped == end
        if end == "lost its place":
            toy.carriage = 0.0
            by_hand(p, toy)
            drive(p, toy, 20)
        assert (p.state in ("search", "travel") and toy.carriage <= 0.5) != bool(held)


@pytest.mark.parametrize("gap", [0.05, 0.6, 1.0, 5.0])                      # one step longer than that without an answer
@pytest.mark.parametrize("phase", ["", "bite", "screw", "clear", "eject"])
def test_a_gap_on_the_servos_data_line(phase, gap):
    """They go on at their last speed meanwhile, until their supply goes. After a short gap it all goes on by itself. After a long
    one it calls; also when the lift was moving, because then its place is not known any more, and a person has to wind it up."""
    toy, seen = Toy([(3.0, 3.0)], pose=(2.6, 3.0, 0.0)), []
    p = pilot_for(toy)
    p.state, p.lanes = "search", [((2.6, 3.0), (3.6, 3.0))]

    def watch(q, b, s, c):
        if not seen and (q.pull and q.pull.phase == phase and (b.last.feed or phase == "eject") or not phase and b.t > 0.3):
            seen.append(b.t)
        b.quiet = bool(seen) and b.t < seen[0] + gap
        if b.quiet and b.t > seen[0] + 0.5:
            assert q.state == "stopped" and not (c.drives or c.feed or c.rpm)
    drive(p, toy, 400, watch=watch, until=lambda q: q.state == "done" or q.locks.latched)
    lost = gap > 0.2 and phase in ("bite", "screw", "clear")
    if gap > 2 or lost:
        assert p.why_stopped == ("servos silent" if gap > 2 else "lost its place") and toy.t < seen[0] + 2.5
        toy.quiet = False
        if lost:
            by_hand(p, toy)
            drive(p, toy, 5)
            assert p.why_stopped == "lost its place" and toy.lit == 0       # no press helps before that
            toy.carriage = 0.0
        by_hand(p, toy)
        drive(p, toy, 400, until=lambda q: q.state == "done")
    assert p.state == "done" and toy.pulled == 1 and toy.plug == 0 and toy.dumped == 1


class Both:
    """The motor controller at fifty turns a second and the computer at ten, each with its own interlocks, as on the robot."""

    def __init__(self, pilot, toy, controller):
        self.pilot, self.toy, self.locks = pilot, toy, controller
        self.wish = self.out = Command(foot="hold", paddle="hold", power=False)
        self.age, self.rolled, self.k, self.talks = 0.0, (0.0, 0.0), 0, True

    def run(self, seconds, watch=lambda c: None, until=lambda: False):
        for _ in range(round(50 * seconds)):
            s = self.toy.step(self.out, 0.02)
            self.rolled = self.rolled[0] + s.odom[0], self.rolled[1] + s.odom[1]
            self.age, self.k = self.age + 0.02, self.k + 1
            if self.locks.latched:
                self.locks.reset(s)
            self.out = replace(self.locks.guard(s, self.wish, wish_age=self.age), recount=self.wish.recount)
            watch(self.out)
            if self.talks and self.k % 5 == 0:
                self.wish = self.pilot.step(replace(s, controller=self.locks.latched, odom=self.rolled))
                self.age, self.rolled = 0.0, (0.0, 0.0)
            if until():
                break

    def press(self, seconds=0.5):
        for contact, t in ((False, 1), (True, seconds), (False, 0.2)):
            self.toy.extra = self.toy.extra | dict(start_button=contact)
            self.run(t)


def both_at_work():
    toy = Toy(pose=(2.0, 2.0, 0.0))
    p = pilot_for(toy)
    p.state = "search"
    both = Both(p, toy, started())
    both.run(5)
    assert p.state == "search" and both.out.drives
    return both


def test_controller_and_computer_start_from_the_dock_with_one_press():
    """After an hour without motor power. Once the switch waited for the servos, and the servos for the switch."""
    both = Both(new_pilot(), Toy(), Interlocks(CFG))
    both.toy.lift.known = both.toy.screw.known = False                      # nothing has asked the servos yet
    out = []
    both.run(600, watch=out.append)
    assert not any(c.power for c in out)
    both.press(0.02)                                                        # a flicker
    both.run(5)
    assert both.locks.latched == both.pilot.locks.latched == "power-on"
    both.press()
    both.run(15, watch=out.append)
    assert not both.locks.latched and both.pilot.state in ("search", "travel") and any(c.drives for c in out[-50:])


@pytest.mark.parametrize("cause, why", [(dict(stop_button=True), "stop button"), (dict(lifted=True), "lifted"), (dict(controller=""), "the bin does not get empty")])
def test_one_press_clears_controller_and_computer(cause, why):
    """The red button for five seconds, the robot lifted, or a call for help that only the computer knows about: the supply is
    really off, and one press is enough."""
    both, out = both_at_work(), []
    both.toy.extra = cause
    if "controller" in cause:
        both.pilot.locks.latch(why)
    both.run(5, watch=out.append)
    both.toy.extra = {}
    both.run(5, watch=out.append)
    assert not any(c.power for c in out[15:]) and both.pilot.why_stopped == why
    both.press(0.02)
    both.run(5, watch=out.append)
    assert not out[-1].power and both.pilot.state == "stopped"
    both.press()
    assert not (both.locks.latched or both.pilot.locks.latched)
    both.run(8)
    assert both.pilot.state == "search" and both.out.drives


@pytest.mark.parametrize("gap, why", [(0.2, ""), (0.35, ""), (1.0, ""), (4.0, "servos silent")])
def test_controller_and_computer_after_a_gap_on_the_data_line(gap, why):
    both = both_at_work()
    both.toy.quiet = True
    both.run(gap)
    both.toy.quiet = False
    both.run(4)
    assert both.locks.latched == both.pilot.locks.latched == why and both.out.drives == (not why)
    if why:
        both.press()
        both.run(8)
        assert both.pilot.state == "search" and both.out.drives


@pytest.mark.parametrize("gap, why", [(1.0, ""), (5.0, "computer silent"), (590.0, "computer silent")])
def test_controller_and_computer_after_the_computer_hung(gap, why):
    both, out = both_at_work(), []
    both.talks = False
    both.run(gap, watch=out.append)
    assert not any(c.drives for c in out[20:]) and out[-1].power == (not why)
    both.talks = True
    both.run(30, watch=out.append)
    assert both.locks.latched == both.pilot.locks.latched == why and both.out.drives == (not why)
    if why:
        assert not any(c.drives or c.power for c in out[-1500:])            # it does not move when the computer comes back
        both.press()
        both.run(8)
        assert both.pilot.state == "search" and both.out.drives


def both_at_a_weed():
    toy = Toy([(3.0, 3.0)], pose=(2.6, 3.0, 0.0))
    p = pilot_for(toy)
    p.state, p.lanes = "search", [((2.6, 3.0), (3.6, 3.0))]
    return Both(p, toy, started())


def test_a_gap_on_the_data_line_while_the_screw_is_parked():
    """The screw turns on meanwhile, up to a fifth of a turn. Once it tipped back like that, and the disc's leaf was not at its place:
    the toy looks after that."""
    for k in range(10):
        both = both_at_a_weed()
        p, toy = both.pilot, both.toy
        both.run(60, until=lambda: p.state == "pull" and p.pull.phase == "shake" and toy.t - p.pull.since > 1.3 + 0.03 * k)
        toy.quiet = True
        both.run(0.3)
        toy.quiet = False
        both.run(120, until=lambda: p.state in ("done", "stopped"))
        assert p.state == "done" and toy.pulled == toy.dumped == 1


@pytest.mark.parametrize("phase, age", [("bite", 0.6), ("snug", 0.4), ("screw", 0.0), ("screw", 1.8)])
def test_after_giving_up_half_way_the_disc_is_back_at_the_tip(phase, age):
    """On the way out it once counted the turns above the grass too, where nothing holds the disc. So the disc stayed a little way up,
    and after the next pull its leaf stood a sixth of a turn off when the screw tipped back."""
    both = both_at_a_weed()
    p, toy = both.pilot, both.toy
    both.run(60, until=lambda: p.state == "pull" and p.pull.phase == phase and toy.t - p.pull.since > age)
    assert p.state == "pull" and toy.disc > 0.1
    toy.extra = dict(bumper="front")
    both.run(0.3)
    toy.extra = {}
    both.run(60, until=lambda: p.state != "pull")
    assert p.state == "back off" and toy.disc < 0.03


def test_it_counts_the_turns_that_the_screw_made_just_before_a_stop():
    """The screw turned on for a third of a second while the compass gave no number."""
    both = both_at_a_weed()
    p, toy = both.pilot, both.toy
    both.run(60, until=lambda: p.state == "pull" and p.pull.phase == "screw" and toy.disc > 2.0)
    toy.extra = dict(yaw=math.nan)
    both.run(1)
    toy.extra = {}
    both.run(3)
    both.press()
    both.run(10, until=lambda: p.state == "recover")
    assert p.state == "recover" and abs(p.pull.up - toy.disc) < 0.03


@pytest.mark.parametrize("phase", ["down", "screw", "lift", "eject"])
@pytest.mark.parametrize("fault", ["red button", "lifted", "computer hangs"])
def test_controller_and_computer_finish_a_pull_after_a_stop(phase, fault):
    toy = Toy([(3.0, 3.0)], pose=(2.6, 3.0, 0.0))
    p = pilot_for(toy)
    p.state, p.lanes = "search", [((2.6, 3.0), (3.6, 3.0))]
    both = Both(p, toy, started())
    both.run(200, until=lambda: p.pull and p.pull.phase == phase)
    toy.extra, both.talks = {"red button": dict(stop_button=True), "lifted": dict(lifted=True)}.get(fault, {}), fault != "computer hangs"
    both.run(5)
    toy.extra, both.talks = {}, True
    both.run(2)
    assert p.state == "stopped" and not both.out.power
    both.press()
    both.run(400, until=lambda: p.state == "done" or p.locks.latched)
    assert p.state == "done" and toy.pulled == 1 and toy.plug == 0 and toy.dumped == 1


def warned(out):
    """Nothing in this record of commands moves after more than ten seconds of rest without three seconds of flashing right before it.
    out: (t, the command moves something, the lamps flash)."""
    rest = lamps = since = out[0][0]                                        # since when nothing has moved; since when the lamps flash, now and one step ago
    for (t, moves, flash), before in zip(out[1:], out):
        lamps = lamps if flash and before[2] else t
        if moves:
            assert t - rest <= CFG.calm + 0.2 or before[2] and t - since >= CFG.flash - 0.2, t
            rest = t
        since = lamps
    return sum(moves for _, moves, _ in out)


def test_neither_flashes_after_the_other_has_finished():
    """Both begin to flash when it has stood still for a while, or has just been started: three seconds, not six, and then it moves."""
    both, out, ran = both_at_work(), [], [0.0]

    def note(c):
        out.append((both.toy.t, c.drives, c.flash))
        if c.flash and not (len(out) > 1 and out[-2][2]):
            ran.append(0.0)
        ran[-1] += 0.02 * c.flash
    both.toy.fix = None
    both.run(60, watch=note)                                                # it stands and waits for a fix
    both.toy.fix = True
    both.run(10, watch=note)
    assert warned(out) and out[-1][1] and len(ran) > 2 and all(abs(seconds - CFG.flash) < 0.3 for seconds in ran[1:])


@pytest.mark.parametrize("sensor", [True, False])
@pytest.mark.parametrize("touch", [None, 0.5, 2.9, 3.1])
def test_no_motion_without_a_warning_after_charging(sensor, touch):
    """The sensor under its nose has failed, or somebody touches it while the lamps flash. Once it left the dock without any warning then,
    and it even turned with its nose in it."""
    toy, out, since = Toy([(3.0, 3.0)]), [], []
    p = pilot_for(toy, runs=3)
    p.state, p.lanes, p.volts_before, p.volts = "charge", [((2.6, 3.0), (3.6, 3.0))], 11.0, 11.0
    toy.volts, toy.extra = 12.4, dict(on_dock=sensor)
    p.locks.t = None

    def watch(q, b, s, c):
        out.append((b.t, c.drives, c.flash))
        if c.flash and not since:
            since.append(b.t)
        t = b.t - since[0] - touch if since and touch else -1
        b.extra = dict(on_dock=sensor and b.docked) | (dict(bumper="left") if 0 <= t < 5 else {})
        assert not 0.15 < t < 5 + CFG.hands_off - 0.2 or abs(c.fwd) < 0.06 and not c.turn     # at most it eases away
    drive(p, toy, 8000, watch=watch, until=lambda q: q.state == "search")
    assert p.state == "search" and warned(out) and toy.t > CFG.top_up


def test_the_controller_begins_anew_behind_another_stop():
    """The red button is in, and the controller loses its power for a moment. Once the computer went on saying "stop button". Presses on
    the lawn did nothing, and nobody was told that it has to go to the dock."""
    both = both_at_work()
    both.toy.extra = dict(stop_button=True)
    both.run(2)
    both.locks, both.toy.button = Interlocks(CFG), Button(CFG)
    both.toy.lift.known = both.toy.screw.known = False
    both.run(2)
    both.toy.extra = {}
    both.run(1)
    assert both.pilot.why_stopped == "power-on"
    both.press()
    both.run(5)
    assert both.pilot.why_stopped == "power-on" and not both.out.power      # it does not know which way it faces
    both.toy.x, both.toy.y, both.toy.h = DOCK
    both.press()
    both.run(15)
    assert both.pilot.state in ("search", "travel") and not both.locks.latched


@pytest.mark.parametrize("phase", ["screw", "clear", "eject"])
def test_the_controller_alone_begins_anew_in_the_middle_of_a_pull(phase):
    """The computer goes on, but nobody knows any more how far the disc has come. Once it drove off with the weed on the screw."""
    both = both_at_a_weed()
    p, toy = both.pilot, both.toy
    both.run(60, until=lambda: p.pull and p.pull.phase == phase and toy.t - p.pull.since > 0.5)
    both.locks, toy.button = Interlocks(CFG), Button(CFG)
    toy.lift.known = toy.screw.known = False
    both.run(2)
    toy.x, toy.y, toy.h = DOCK
    asked = []
    for _ in range(4):                                                      # one press for each thing that a person has to do
        toy.foot = 0.0
        both.press()
        both.run(20)
        asked.append(p.why_stopped)
        if not see_to_it(toy, p):
            break
    assert "look at the screw" in asked and p.state != "stopped" and not saved(p)["screw"]
    both.run(400, until=lambda: p.state == "done" or p.locks.latched)
    assert p.state == "done" and toy.plug == toy.bin == 0 and toy.disc < 0.05
    assert abs(math.remainder(toy.screw.total / GEAR - toy.turns, 1.0)) < 0.05      # and it counts from the right place again


@pytest.mark.parametrize("gap", [0.35, 1.0])
def test_the_count_of_the_screw_outlives_a_gap_that_ends_by_itself(gap):
    """Its servo makes one turn a second, the lift's nearly two. The same limit for both, a quarter of a second, once cost it the place of
    the disc, with the weed half pushed off."""
    both = both_at_a_weed()
    p, toy = both.pilot, both.toy
    both.run(60, until=lambda: p.pull and p.pull.phase == "eject" and toy.t - p.pull.since > 1)
    toy.quiet = True
    both.run(gap)
    toy.quiet = False
    both.run(400, until=lambda: p.state == "done" or p.locks.latched)
    assert p.state == "done" and toy.pulled == toy.dumped == 1 and not p.why_stopped


def test_a_stop_that_only_the_controller_noticed():
    """Lifted for a tenth of a second and put down a metre away. The computer's own reading missed it."""
    toy = Toy(pose=(2.0, 2.0, 0.0))
    p, off = pilot_for(toy), []
    p.state = "search"
    drive(p, toy, 5)
    toy.extra, toy.x = dict(controller="lifted"), toy.x + 1.0
    drive(p, toy, 0.1)
    assert p.state == "stopped" and p.why_stopped == "lifted"
    toy.extra = {}
    drive(p, toy, 5)
    by_hand(p, toy)
    drive(p, toy, 10, watch=lambda q, b, s, c: off.append(math.dist(q.where.pos, (b.x, b.y)) if c.drives else 0))
    assert p.state == "search" and max(off) < 0.05


def test_a_stop_on_the_way_home_does_not_send_it_back_to_work():
    toy = Toy([(4.0, 3.0)], pose=(3.0, 3.0, 0.0))
    p = pilot_for(toy)
    p.state = "search"
    p._home(toy.step(Command()), "time")
    drive(p, toy, 2)
    toy.extra = dict(stop_button=True)
    drive(p, toy, 2)
    toy.extra = {}
    drive(p, toy, 2)
    by_hand(p, toy)
    drive(p, toy, 200, until=lambda q: q.state == "done")
    assert p.state == "done" and p.pulls == 0


def test_a_new_battery_goes_on_with_the_same_lawn():
    weeds = [(2.0, 2.0), (4.0, 3.0), (1.0, 4.0), (3.0, 3.5), (5.0, 1.0)]
    toy = Toy(weeds)
    p = drive(pilot_for(), toy, 400)
    done, memory = p.log.count("pulled"), json.loads(json.dumps(p.remember()))
    fresh = Pilot(CFG, LawnMap(BOX, [], CFG.keep_out), DOCK, DROP, memory=memory)
    assert 0 < done < 5 and 0 < len(fresh.lanes) < len(pilot_for().lanes) and fresh.log.count("pulled") == done
    rest = Toy(toy.weeds)
    drive(fresh, rest, 2000, until=lambda q: q.state == "done", watch=lambda q, b, s, c: b.extra.update(start_button=1 < b.t < 2))
    assert fresh.state == "done" and rest.pulled == 5 - done and fresh.log.count("pulled") == 5


@pytest.mark.parametrize("off", [(0.0, 0.0, 0.0), (0.02, 0.03, 0.06), (-0.02, -0.03, -0.06)])
def test_docks_by_the_mark_although_the_satellites_are_off(off):
    """The dock stands three centimetres beside the place that the position fixes give."""
    toy = Toy(pose=(2.0, 2.0, 0.0))
    toy.dock = tuple(a + b for a, b in zip(DOCK, off))
    p = pilot_for(toy)
    p.runs = 1
    p._home(toy.step(Command()), "time")
    drive(p, toy, 100, until=lambda q: q.state == "done")
    ahead, side, _ = seen_from((toy.x, toy.y, toy.h), toy.dock)
    assert p.state == "done" and p.dockings <= 2 and abs(side) < 0.006 and abs(ahead) < 0.005      # where the contacts touch


def test_a_dock_that_brings_no_charge():
    """Twice: it backs out and comes in again. For ever: it calls for help."""
    for dirty, end in ((2, "search"), (99, "stopped")):
        toy = Toy(pose=(2.0, 2.0, 0.0))
        p = pilot_for(toy, runs=2)
        toy.dirty = dirty

        def watch(q, b, s, c):
            if q.state == "charge" and q.charging:
                b.volts = 12.5
        p._home(toy.step(Command()), "time")
        p.lanes = p.lanes[:1]
        drive(p, toy, 400 + CFG.top_up, watch=watch, until=lambda q: q.state in ("done", "search", "stopped"))
        assert p.state == end and p.dockings == (3 if dirty == 2 else CFG.dock_tries + 1)
    assert p.why_stopped == "does not charge"


@pytest.mark.parametrize("side", ["front", "rear", "left", "right"])
@pytest.mark.parametrize("at", [9.0, 0.25, 0.1, 0.03])
def test_somebody_in_the_way_at_the_dock_does_not_send_it_back_to_work(side, at):
    """Two short touches, and nothing in the way after that. Once the place it noted for that lay on its own way into the dock, and it
    never docked again, however often somebody pressed start."""
    toy, touches = Toy(pose=(2.0, 2.0, 0.0)), []
    p = pilot_for(toy)
    p.runs = 1
    p._home(toy.step(Command()), "time")

    def watch(q, b, s, c):
        near = q.state == "park" and seen_from((b.x, b.y, b.h), DOCK)[0] < at
        if len(touches) < 2 and (b.t > touches[-1] + 6 if touches else near):
            touches.append(b.t)
        b.extra = dict(bumper=side) if touches and b.t < touches[-1] + 1 else {}
        assert q.state != "search" or c.fwd <= 0
    drive(p, toy, 200, watch=watch, until=lambda q: q.state == "done" and len(touches) == 2 or q.locks.latched)
    assert p.state == "done" and len(touches) == 2


def test_it_never_drives_or_turns_over_the_dock():
    toy = Toy([(DOCK[0] + 0.05, DOCK[1] - 0.2), (DOCK[0] + 0.35, DOCK[1] + 0.35)])
    p, hits = pilot_for(), []

    def watch(q, b, s, c):
        near = [seen_from((b.x, b.y, b.h), (DOCK[0] + f * math.cos(DOCK[2]), DOCK[1] + f * math.sin(DOCK[2]), 0)) for f in (0.135, 0.17)]
        hits.extend(q.state for a, l, _ in near if abs(a) < 0.125 and abs(l) < 0.12)
    drive(p, toy, 3000, watch=watch, until=lambda q: q.state == "done")
    assert p.state == "done" and not hits and toy.pulled == 1


@pytest.mark.parametrize("bad", [dict(yaw=math.nan), dict(yaw=math.inf), dict(odom=(math.nan, 0.0)), dict(odom=(math.inf, 0.0)), dict(odom=(0.0, math.nan)),
                                 dict(fix=(math.nan, 2.0)), dict(fix=(2.0, math.inf)), dict(mark=(0.25, math.nan, 0.0)), dict(t=math.nan)])
def test_one_reading_that_is_not_a_number_does_not_spoil_the_position(bad):
    """A tenth of a second of it once sent the robot straight out of the lawn, with every rule satisfied."""
    toy, least = Toy(pose=(2.0, 2.0, 0.0)), []
    p = pilot_for(toy)
    p.state = "search"
    drive(p, toy, 10)
    toy.extra = bad
    s = toy.step(Command(fwd=0.18))
    assert not p.step(s).drives and p.state == "stopped" and p.why_stopped == "sensors lost"
    toy.extra = {}
    drive(p, toy, 5)
    assert p.state == "stopped"
    by_hand(p, toy)
    drive(p, toy, 120, watch=lambda q, b, s, c: least.append((body_room(b), math.dist(q.where.pos, (b.x, b.y)))))
    assert p.state != "stopped" and min(r for r, _ in least) > 0.03 and least[-1][1] < 0.05


def test_a_place_that_is_no_number_has_no_room():
    """Second barrier: the gate lets nothing drive on a room that is not a number."""
    pond = Zone("drop", CFG.keep_out_drop, centre=(3, 2), radius=0.5)
    m = LawnMap(BOX, [pond, Zone("bed", 0.25, points=((1, 1), (2, 1), (2, 2)))], CFG.keep_out)
    for place in ((math.nan, 1.0), (1.0, math.nan), (math.inf, 1.0), (-math.inf, math.inf)):
        assert math.isnan(m.room(*place)) and not started().guard(Senses(), ROLL, room=m.room(*place), room_ahead=m.room(*place)).drives


def test_a_plant_at_a_place_that_is_no_number_and_a_voltage_that_is_none():
    toy = Toy(pose=(2.0, 2.0, 0.0))
    p = pilot_for(toy)
    p.state = "search"
    toy.extra = dict(detections=((math.nan, 0.0),) * 3)
    drive(p, toy, 5)
    assert p.state != "stopped" and not p.log.weeds
    toy.extra = dict(volts=math.nan)
    drive(p, toy, 1)
    assert p.why_stopped == "battery flat" and math.isfinite(p.volts)       # it would never have gone home to charge


def test_carried_away_and_put_down_elsewhere():
    toy = Toy(pose=(2.0, 2.0, 0.0))
    p = pilot_for(toy)
    p.state = "search"
    drive(p, toy, 5)
    toy.extra = dict(lifted=True)
    drive(p, toy, 2)
    assert p.state == "stopped"
    toy.extra, toy.x, toy.y = {}, 4.0, 3.0
    drive(p, toy, 5)
    assert p.state == "stopped"                                             # still waiting for a person
    by_hand(p, toy)
    drive(p, toy, 5)
    assert p.state != "stopped" and math.dist(p.where.pos, (toy.x, toy.y)) < 0.04


@pytest.mark.parametrize("stays", [True, False])
def test_object_in_the_way(stays):
    """Waits for a visitor to leave; plans around something that stays."""
    toy = Toy(pose=(2.0, 2.0, 0.0))
    p, nearest, beyond = pilot_for(toy), [], []
    p.state, p.lanes = "search", [((2.0, 2.0), (5.0, 2.0))]

    def watch(q, b, s, c):
        d, w = math.dist((b.x, b.y), (3.5, 2.0)) - 0.1, math.remainder(math.atan2(2.0 - b.y, 3.5 - b.x) - b.h, math.tau)
        there = stays or b.t < 12
        b.extra = dict(echo=(d, w)) if there and d < 1 and abs(w) < 0.5 else {}
        nearest.append(d if there else 9)
        beyond.append(math.dist((b.x, b.y), (4.8, 2.0)))
    drive(p, toy, 100, watch=watch)
    assert min(nearest) > 0.2 and min(beyond) < 0.3
    assert any(z.kind == "object" for z in p.lawn.zones) == stays


def test_visitor_at_the_drop_off_does_not_lock_it_out():
    """Somebody stood there and left again: the note on the map must not keep the robot away for ever."""
    toy = Toy(pose=(3.0, 3.0, 0.0))
    p = pilot_for(toy)
    p.lawn.add(Zone("object", 0.25, centre=DROP[:2], radius=0.1))
    toy.bin = p.load = 2
    s = toy.step(Command())
    p.state = "search"
    p.step(s)
    p._home(s, "time")
    drive(p, toy, 400, until=lambda q: q.state == "done")
    assert p.state == "done" and p.empties == 1 and toy.bin == 0


@pytest.mark.parametrize("kind, end", [("no fix", "empty"), ("bed", "stopped")])
def test_full_bin_and_no_way_to_the_drop_off(kind, end):
    """Its own "no fix" marks must not keep it from emptying; behind a real edge it calls for help instead of standing there."""
    toy = Toy([(3.0, 3.0)], pose=(2.6, 3.0, 0.0))
    p = pilot_for(toy)
    p.state, p.load = "search", CFG.max_weeds
    p.lawn.add(Zone(kind, 0.25, centre=DROP[:2], radius=2.0))
    p.dock = p.porch = (3.8, 3.0, 0.0)                                      # so that only the drop-off is cut off
    drive(p, toy, 200, until=lambda q: q.state == end)
    assert p.pulls == 1 and p.state == end


def test_no_step_of_the_work_lasts_for_ever():
    """Here something moves all the time, so it does not look stuck."""
    toy = Toy(pose=(2.0, 2.0, 0.0))
    p = pilot_for(toy)
    p.state, p._look = "look", lambda *_: Command(turn=0.5)
    drive(p, toy, CFG.state_max + 5)
    assert p.why_stopped == "stuck: look"


@pytest.mark.parametrize("state", ["search", "look", "park", "travel", "back in", "pull away", "empty"])
def test_it_never_stands_there_for_ever_without_a_word(state):
    """The general watchdog. Whatever the reason: after a minute without any motion it does something else, and calls in the end."""
    toy = Toy(pose=(2.0, 2.0, 0.0))
    p = pilot_for(toy)
    p.state, p.lane, p.place, p.due = state, ((2.0, 2.0), (4.0, 2.0)), (0, 0), 1e9
    p.path, p.final, p.then = [(4.0, 2.0)], (4.0, 2.0), "search"
    for name in ("_search", "_look", "_park", "_travel", "_back_in", "_pull_away", "_empty", "_undock"):
        setattr(p, name, lambda *_: Command())
    drive(p, toy, 900, until=lambda q: q.state == "stopped")
    assert p.why_stopped == "does not get on" and 3.9 * CFG.idle < toy.t < 4.3 * CFG.idle


def test_object_in_mid_lane_does_not_leave_a_gap():
    toy = Toy(pose=(0.5, 2.0, 0.0))
    p, order = pilot_for(toy), []
    p.state = "search"
    p.lanes = [((0.5, 2.0 + 0.23 * k), (5.5, 2.0 + 0.23 * k)) for k in range(4)]

    def watch(q, b, s, c):
        d, w = math.dist((b.x, b.y), (3.0, 2.0)) - 0.1, math.remainder(math.atan2(2.0 - b.y, 3.0 - b.x) - b.h, math.tau)
        b.extra = dict(echo=(d, w)) if d < 1 and abs(w) < 0.5 else {}
        if q.state == "search" and q.lane and (not order or order[-1] != round(q.lane[1][1], 2)):
            order.append(round(q.lane[1][1], 2))
    drive(p, toy, 400, watch=watch, until=lambda q: q.state == "park")
    assert order == sorted(order) and len(set(order)) == 4                  # one lane after the other, none left for later


def test_eases_off_an_object_at_its_side():
    toy = Toy(pose=(2.0, 2.0, 0.0))
    p = pilot_for(toy)
    p.state, p.lanes = "search", [((2.0, 2.0), (5.0, 2.0))]

    def watch(q, b, s, c):                                                  # a post that the range sensors do not see
        b.extra = dict(bumper="left") if abs(b.x - 3.0) < 0.12 and 0 <= 2.12 - b.y < 0.12 else {}
    drive(p, toy, 200, watch=watch, until=lambda q: q.where.x > 4.0)
    assert toy.x > 3.9


def test_route_out_of_a_margin_goes_straight_out():
    m = LawnMap(BOX, [Zone("trunk", 0.25, centre=(3, 2.5), radius=0.2)], 0.25)
    a = (3.0, 2.93)                                                         # two centimetres too close to the trunk
    path = [a, *m.route(a, (3.0, 1.0))]
    lows = [m.room(p[0] + (q[0] - p[0]) * k / 40, p[1] + (q[1] - p[1]) * k / 40) for p, q in zip(path, path[1:]) for k in range(41)]
    assert min(lows) > -0.035


# ---- the mat for the weeds ----------------------------------------------------------------------------------
def test_the_mat_holds_a_whole_lawn_and_leaves_room_beside_every_heap():
    c, (length, width) = Config.load(PARAMS), (PARAMS["body"]["length"] / 1000, PARAMS["body"]["width"] / 1000)
    back, ahead, half = c.heap
    assert c.drop_columns * c.drop_rows >= 50 and c.mat == pytest.approx((5.6, 1.0))        # the size that params.toml and the build steps name
    assert back < c.drop_first and c.drop_first + (c.drop_rows - 1) * c.drop_inward + ahead < c.mat[1] - 0.1       # no heap over the mat's border
    assert c.drop_across - half - width / 2 > 0.08 and c.drop_inward - ahead - length / 2 > 0.05    # past a heap, and with the tail in front of one
    assert c.drop_first > c.keep_out + 0.04 and c.drop_turn > 0.4


def test_every_load_gets_its_own_place_until_the_mat_is_full():
    """The toy itself makes sure that all weeds land on the mat, and that the robot never comes over a heap again. When no place is left
    it goes home and calls. Whoever presses start then has carried the heaps away."""
    toy, turned, places = Toy(pose=(4.0, 2.0, 0.0)), [], CFG.drop_columns * CFG.drop_rows
    p = pilot_for(toy, runs=3)
    p.state, mat = "search", next(z for z in p.lawn.zones if z.kind == "mat")

    def watch(q, b, s, c):
        if q.state == "search" and not (q.full or q.why_home) and q.empties < places + 1:
            b.bin, q.load, q.full = 1, 1, True
        if c.turn:
            turned.append(mat.distance(b.x, b.y))
    drive(p, toy, 3000, watch=watch, until=lambda q: q.locks.latched)
    assert p.why_stopped == "the mat is full" and toy.docked and toy.dumped == p.empties == places and len(set(p.used)) == places
    assert [r for _, r in p.used] == sorted(r for _, r in p.used) and min(turned) > 0.05        # from the edge inward; and it never turns on the cloth
    toy.heaps = []
    by_hand(p, toy)
    drive(p, toy, 4000, watch=watch, until=lambda q: q.empties == places + 1 or q.locks.latched)
    assert toy.dumped == places + 1 and len(p.used) == 1


@pytest.mark.parametrize("why, lanes", [("lawn done", []), ("time", [((3.0, 3.0), (4.0, 3.0))])])
def test_full_mat_with_weeds_still_on_board(why, lanes):
    """The last load finds no place. Once that ended as "lawn done", with the weeds in the bin and nobody told."""
    toy, places = Toy(pose=(4.0, 2.0, 0.0)), CFG.drop_columns * CFG.drop_rows
    p = pilot_for(toy)
    for k in range(places):
        p._use((k % CFG.drop_columns, k // CFG.drop_columns))
    p.lanes, p.load, toy.bin = lanes, 2, 2
    p.finished = not lanes
    p._home(toy.step(Command()), why)
    drive(p, toy, 900, until=lambda q: q.state == "done" or q.locks.latched)
    assert p.why_stopped == "the mat is full" and toy.docked and toy.bin == 2
    by_hand(p, toy)                                                         # carried away
    toy.volts = 12.6
    drive(p, toy, 6000, until=lambda q: q.state == "done" or q.locks.latched)
    assert p.state == "done" and toy.bin == 0 and toy.dumped == 2 and len(p.used) == 1 and not p.lanes


def test_weeds_on_the_mat_are_not_pulled_again():
    toy = Toy([(2.0, 0.6), (3.2, 0.8)])
    p = drive(pilot_for(), toy, 2000, until=lambda q: q.state == "done")
    assert p.state == "done" and toy.weeds == [[2.0, 0.6]] and len(p.log.weeds) == 1
    for _ in range(20):
        p.log.sight(2.1, 0.8, p.lawn, toy.t)
    assert not p.left_over()                                                # nor does it send a person to them


@pytest.mark.parametrize("state", ["back in", "empty", "pull away"])
@pytest.mark.parametrize("late", [0.0, 0.8, 2.5, 6.0])
@pytest.mark.parametrize("what", [dict(stop_button=True), dict(bumper="front"), dict(bumper="rear"), dict(fix=None)])
def test_a_stop_a_touch_or_no_fix_at_the_mat(state, late, what):
    """It goes on in the end, does not creep over a heap, and brings every weed onto the mat."""
    toy, seen = Toy(pose=(3.0, 2.0, 0.0)), []
    p = pilot_for(toy)
    toy.bin = p.load = 2
    for place in ((1, 0), (2, 0), (3, 0)):                                  # heaps on both sides
        p._use(place)
        toy.heaps.append((*p._on_mat(place[0], CFG.drop_first - 0.15), 0.0))
    p.used.remove((2, 0))
    toy.heaps.pop(1)
    p.lawn.zones = [z for z in p.lawn.zones if z.kind != "heap" or abs(z.points[0][0] - 2.15) > 0.12]
    p._home(toy.step(Command()), "time")

    def watch(q, b, s, c):
        if q.state == state and not seen:
            seen.append(b.t)
        t = b.t - seen[0] - late if seen else -1
        b.extra = dict(what) if 0 <= t < (40 if "fix" in what else 2) else dict(start_button=True) if "stop_button" in what and 5 < t < 5.5 else {}
    drive(p, toy, 600, watch=watch, until=lambda q: q.state == "done")
    assert p.state == "done" and toy.bin == 0 and toy.dumped == 2 and seen


def emptying(*used):
    """On its way to the mat with two weeds in the bin."""
    toy = Toy(pose=(3.0, 2.0, 0.0))
    p = pilot_for(toy)
    toy.bin = p.load = 2
    for place in used:
        p._use(place)
        toy.heaps.append((*p._on_mat(place[0], CFG.drop_first - 0.15), 0.0))
    p._home(toy.step(Command()), "time")
    return toy, p


def in_its_place(p, heap):
    """The heap lies where the map says that one lies."""
    return min(math.dist(heap[:2], p._on_mat(i, CFG.drop_first + j * CFG.drop_inward - 0.15)) for i, j in p.used) < 0.06


@pytest.mark.parametrize("stroke", [0, 1, 2, 5, 6, 8])
@pytest.mark.parametrize("seconds", [0.2, 3.0])
def test_a_hand_at_the_back_door_has_two_seconds(stroke, seconds):
    """Somebody touches it while it empties its bin: the paddle and the door stand still, and for two seconds after that. Once they went on
    after a tenth of a second."""
    toy, p = emptying()
    at, still = [], []

    def watch(q, b, s, c):
        if q.state == "empty" and q.stroke == stroke and not at:
            at.append(b.t + 0.3)
        since = b.t - at[0] if at else -1
        b.extra = dict(bumper="rear") if 0 <= since < seconds else {}
        if 0.15 < since < seconds + CFG.hands_off - 0.15:
            still.append((c.paddle, bool(c.drives)))
    drive(p, toy, 300, watch=watch, until=lambda q: q.state == "done")
    assert still and set(still) == {("hold", False)} and p.state == "done" and toy.dumped == 2


@pytest.mark.parametrize("push", [(0.3, 0.1), (-0.2, 0.3), (0.0, 0.45), (0.02, 0.02)])
def test_shoved_while_it_empties_its_bin(push):
    """The rest goes to another place then, and every heap lies where the map says. It once emptied the rest where it had been shoved to."""
    toy, p = emptying()
    at = []

    def watch(q, b, s, c):
        if q.state == "empty" and not at:
            at.append(b.t)
        shoved = bool(at) and b.t < at[0] + 1
        b.x, b.y = b.x + 0.1 * push[0] * shoved, b.y + 0.1 * push[1] * shoved
        b.extra = dict(bumper="left") if shoved else {}
    drive(p, toy, 600, watch=watch, until=lambda q: q.state == "done" or q.locks.latched)
    assert at and p.state == "done" and toy.dumped == 2 and all(in_its_place(p, h) for h in toy.heaps)


@pytest.mark.parametrize("grip", [0.7, 0.75])
def test_slipping_on_the_cloth_it_does_not_empty_its_bin_too_soon(grip):
    """No fix on the last 35 cm, so only the wheels tell how far it has come. It waits for a fix before it opens the door."""
    toy, p = emptying((1, 0), (2, 0))
    waited = []

    def watch(q, b, s, c):
        inside = q.state in ("back in", "wait fix") and b.y < 0.65 and not waited
        b.grip = grip if inside else 1.0
        b.fix = not inside
        if q.state == "wait fix" and s.t - q.since > 10:
            waited.append(s.t)
    drive(p, toy, 600, watch=watch, until=lambda q: q.state == "done" or q.locks.latched)
    assert waited and p.state == "done" and toy.dumped == 2 and all(in_its_place(p, h) for h in toy.heaps)


def test_shoved_askew_while_backing_in_it_does_not_turn_on_the_mat():
    """A corner would swing over the heaps beside it. It pulls away straight, turns beside the mat, and comes back in."""
    toy, seen = Toy(pose=(3.0, 2.0, 0.0)), []
    p = pilot_for(toy)
    toy.bin = p.load = 2
    mat = next(z for z in p.lawn.zones if z.kind == "mat")
    p._home(toy.step(Command()), "time")

    def watch(q, b, s, c):
        if q.state == "back in" and b.y < 0.8 and not seen:
            seen.append(b.t)
            b.h += 0.2
        assert not c.turn or mat.distance(b.x, b.y) > 0.05
    drive(p, toy, 600, watch=watch, until=lambda q: q.state == "done")
    assert p.state == "done" and seen and toy.dumped == 2


@pytest.mark.parametrize("wish", [Command(fwd=-0.15), Command(fwd=-0.05), Command(fwd=0.15), Command(fwd=0.05, left=0.05), Command(fwd=-0.05, left=-0.05)])
def test_the_interlock_keeps_it_off_the_heaps(wish):
    """Whatever the program wants. The toy cries out when it comes over one."""
    for x, y in ((1.7, 1.2), (1.85, 1.0), (1.85, 0.6), (1.55, 0.1)):
        toy = Toy(pose=(x, y, math.pi / 2))
        p = pilot_for(toy)
        p._use((1, 0))
        toy.heaps.append((*p._on_mat(1, CFG.drop_first - 0.15), 0.0))
        p.state, p._back_in, p._mind_the_progress = "back in", lambda s, age: wish, lambda s: None
        drive(p, toy, 20)


def test_something_already_lies_at_the_next_place():
    """A shoe on the mat that only the bumper at the tail feels: it takes another place."""
    toy = Toy(pose=(3.0, 2.0, 0.0))
    p = pilot_for(toy)
    toy.bin = p.load = 2
    p._home(toy.step(Command()), "time")
    shoe = p._on_mat(p.place[0], 0.2)
    drive(p, toy, 600, until=lambda q: q.state == "done",
          watch=lambda q, b, s, c: b.extra.update(bumper="rear" if math.dist(shoe, (b.x, b.y)) < 0.25 else ""))
    assert p.state == "done" and toy.dumped == 2 and abs(toy.heaps[0][0] - shoe[0]) > 0.2


def test_put_down_askew_on_the_mat_it_waits_for_a_person():
    toy = Toy(pose=(2.0, 0.6, 0.0))
    p = pilot_for(toy)
    p.locks.latch("lifted")
    drive(p, toy, 1)
    by_hand(p, toy)
    drive(p, toy, 10)
    assert p.why_stopped == "askew on the mat" and (toy.x, toy.y) == (2.0, 0.6)


# ---- things that once stranded it -----------------------------------------------------------------------------
@pytest.mark.parametrize("side", ["left", "right", "front"])
@pytest.mark.parametrize("off", [0.0, 0.02, -0.02, 0.2, 0.3, -0.3])
def test_two_short_touches_do_not_stop_it_for_long(side, off):
    """The place beside the robot counts as an object then, so close that it may not turn. With a heading that is only a little off
    it once stood there for up to 40 minutes. It gets on, and does not leave out the rest of its lane."""
    toy, still = Toy(pose=(2.0, 2.0, 0.0)), [0.0]
    p = pilot_for(toy)
    p.state, p.lanes = "search", [((2.0, 2.0), (5.0, 2.0 + 3.0 * math.tan(off)))]

    def watch(q, b, s, c):
        b.extra = dict(bumper=side) if 5 < b.t < 6 or 9 < b.t < 10 else {}
        still.append(0.0 if s.speed else still[-1] + 0.1)
    drive(p, toy, 60, watch=watch, until=lambda q: q.where.x > 4.5)
    assert toy.x > 4.4 and max(still) < 3 and any(z.kind == "object" for z in p.lawn.zones) and not p.given_up


@pytest.mark.parametrize("load, why", [(0, "no way home"), (2, "no position")])    # with a load it waits at the mat, which has no fix either
def test_a_strip_without_a_fix_on_the_way_home_calls_for_help(load, why):
    """The trees have grown since it came. Once it drove in and backed out for hours, and its list of bad places grew all the time."""
    toy = Toy(pose=(3.0, 3.5, 0.0))
    p = pilot_for(toy)
    p.load = toy.bin = load
    p._home(toy.step(Command()), "time")
    drive(p, toy, 3600, watch=lambda q, b, s, c: setattr(b, "fix", b.y > 1.6), until=lambda q: q.locks.latched)
    assert p.why_stopped == why and toy.t < 900 and (load or p.retraces > 10) and sum(z.kind == "no fix" for z in p.lawn.zones) < 10


@pytest.mark.parametrize("why, waits", [("", 5), ("time", CFG.fix_wait)])
def test_on_the_way_home_it_waits_longer_for_a_fix(why, waits):
    """In search of weeds a poor place is soon left alone. But there is only one way home, and backing out costs more than waiting."""
    toy = Toy(pose=(3.0, 3.5, 0.0))
    p, toy.fix = pilot_for(toy, zones=[Zone("no fix", 0.0, centre=(3.8, 3.5), radius=0.45)]), False
    p.why_home, p.came_from, p.state = why, "travel" if why else "search", "wait fix"
    p.where.unfixed, p.deepest = 0.6, (3.35, 3.5)
    drive(p, toy, 60, until=lambda q: q.state == "retrace")
    assert waits < toy.t < waits + 1


@pytest.mark.parametrize("how", ["pushed 25 cm", "pushed 40 cm", "wheels spin"])
def test_a_push_or_a_slip_does_not_strand_it(how):
    """The receiver is right all the time. Once it threw away every fix after that, because they all looked wrong."""
    toy = Toy(pose=(2.0, 2.0, 0.0))
    p, off = pilot_for(toy), []
    p.state, p.lanes = "search", [((2.0, 2.0), (5.0, 2.0)), ((5.0, 2.2), (2.0, 2.2))]

    def watch(q, b, s, c):
        b.grip = 0.0 if how == "wheels spin" and 5 < b.t < 7 else 1.0
        b.extra = {}
        if 5 < b.t < 6 and "pushed" in how:                                 # sideways, in a second
            b.y, b.extra = b.y + (0.025 if "25" in how else 0.04), dict(bumper="right")
        off.append(math.dist(q.where.pos, (b.x, b.y)))
    drive(p, toy, 90, watch=watch)
    assert max(off) > 0.2 and max(off[600:]) < 0.05 and not p.locks.latched


def told(*spells, touch=(), rolls=(0.0, 0.0)):
    """What a robot at (0, 0) makes of its fixes while it stands there. Before that it had a good fix, and then its wheels said that they have
    gone from "rolls" to here. spells: (seconds, place), without a place for a gap. touch: from when to when the bumper feels something."""
    w, t = Locator(*rolls, 0.0), 0.0
    w.update(Senses(fix=rolls))
    for _ in range(20 * (rolls != (0.0, 0.0))):
        w.update(Senses(t=0.1, odom=(-rolls[0] / 20, -rolls[1] / 20), speed=0.25))
    for seconds, place in spells:
        for k in range(round(5 * seconds)):
            t += 0.2
            w.update(Senses(t=t, fix=place and (place[0], place[1] + 0.01 * math.sin(k)), bumper="left" if touch and touch[0] <= t < touch[1] else ""))
    return w.outvoted(CFG.outvoted)


def test_fixes_that_disagree_with_the_wheels():
    """It believes them only when it knows why the wheels are wrong. That fixes agree with each other proves nothing: a false one can stay for
    minutes, and all of them are wrong when somebody has moved the base antenna. It once followed such a fix out of the lawn."""
    here, there, slid = (0.0, 0.0), (0.0, 0.5), [(0.2, (0.0, 0.1 * k)) for k in range(1, 6)]
    assert told((300, there)) is None and told((60, here), (300, there)) is None                    # a jump, and then always the same
    for way, end in ((-0.5, True), (0.5, True)):                                                   # slipped: it still stands where it set off
        assert bool(told((21, (way, 0.0)), rolls=(way, 0.0))) == end and not told((15, (way, 0.0)), rolls=(way, 0.0))
    assert told((21, (0.3, 0.0)), rolls=(0.5, 0.0)) and not told((21, (0.8, 0.0)), rolls=(0.5, 0.0))        # it may have come a part of the way
    assert not told((300, (0.25, 0.3)), rolls=(0.5, 0.0))                                           # but not to one side
    assert told((2, None), (300, (0.3, 0.0)), rolls=(0.5, 0.0)) is None                             # after a gap it may be a false one
    push = [(3, here), *slid, (21, there)]
    assert math.dist(told(*push, touch=(3, 4.2)), there) < 0.01 and told(*push) is None             # the bumper has felt how it went there
    assert told((3, here), (2, None), (300, there), touch=(3, 4.2)) is None                         # nobody has seen how it went
    push = [*push[:-1], (5, there), (15, None)]
    assert math.dist(told(*push, (21, there), touch=(3, 4.2)), there) < 0.01                        # a gap later: they go on where they were
    assert told(*push, (300, (0.3, 0.5)), touch=(3, 4.2)) is None                                   # or somewhere else
    assert told((3, here), (300, there), touch=(3, 4.2)) is None                                    # half a metre in a fifth of a second?
    near, spell = (0.12, 0.1), lambda place: [(2, place), (8, None)]
    assert told((300, near)) is None and told(*3 * spell(near)) is None and math.dist(told(*4 * spell(near)), near) < 0.02        # under a tree, four times the same
    assert told(*9 * spell(there)) is None                                                          # not so far off
    assert told(*spell((0.1, 0.1)), *spell((-0.12, 0.1)), *spell((0.1, -0.1)), *spell((-0.1, -0.12))) is None


@pytest.mark.parametrize("legs, finds", [
    ([(0.4, 0.0, 0)], True), ([(0.4, 0.0, 0), (-0.3, 0.0, 1)], True), ([(0.4, 0.0, 1), (-0.3, 0.0, 0)], True),              # slips, and backs out, or the other way round
    ([(0.3, 0.0, 0), (0.0, 0.4, 1)], True), ([(0.1, 0.0, 1), (0.3, 0.0, 0), (0.0, 0.2, 1), (-0.4, 0.0, 1)], True),          # slips, and goes on round a corner
    ([(0.4, 0.0, 1)], True), ([(0.2, 0.0, 1), (0.0, 0.3, 2)], False), ([(0.4, 0.0, -1)], False)])                           # moves where no wheel has turned to
def test_it_finds_out_that_its_wheels_have_slipped_wherever_it_has_gone_since(legs, finds):
    """legs: (ahead, left) by the wheels, and which share of that it really moves; 2: it does not turn its wheels, somebody lifts it along. The
    fixes are right all the time. It once believed them only if it stood on the straight way that its wheels claimed. But after a slip it had
    turned, or gone back the way it came, so it stood still for five minutes and called for help."""
    w, x, y, t = Locator(0.0, 0.0, 0.0), 0.0, 0.0, 0.0
    w.update(Senses(fix=(0.0, 0.0)))
    for fwd, left, share in legs:
        for _ in range(n := round(math.hypot(fwd, left) / 0.025)):
            t, x, y = t + 0.1, x + share * fwd / n / max(1, share), y + share * left / n / max(1, share)
            w.update(Senses(t=t, odom=(0.0, 0.0) if share == 2 else (fwd / n, left / n), fix=(x, y), speed=0.25))
    for _ in range(210):
        t += 0.1
        w.update(Senses(t=t, fix=(x, y)))
    place = w.outvoted(CFG.outvoted) if w.against else w.pos
    assert (place is not None and math.dist(place, (x, y)) < 0.08) == finds


@pytest.mark.parametrize("aside", [(0.3, 0.0), (-0.3, 0.0), (0.4, 0.0), (-0.4, 0.0), (-0.25, 0.25), (0.0, 0.4)])
@pytest.mark.parametrize("seconds", [1.2, 2.0, 3.0])
def test_fixes_that_slide_away_on_their_own_are_not_taken_for_slip(aside, seconds):
    """Somebody carries the base antenna aside, slowly enough that no fix jumps. The robot has gone up a lane, round the corner and half of the next
    lane back, so some piece of that way nearly always fits. It once believed most of them, and drove over the edge."""
    w, x, y, t, legs = Locator(0.0, 0.0, 0.0), 0.0, 0.0, 0.0, ((1.2, 0.0), (0.0, 0.3), (-0.9, 0.0))
    w.update(Senses(fix=(0.0, 0.0)))
    for fwd, left in legs:
        for _ in range(n := round(math.hypot(fwd, left) / 0.02)):
            t, x, y = t + 0.1, x + fwd / n, y + left / n
            part = min(1.0, max(0.0, (t - 5.0) / seconds))
            fix = (x + part * aside[0], y + part * aside[1]) if round(10 * t) % 2 == 0 else None
            w.update(Senses(t=t, odom=(fwd / n, left / n), fix=fix, speed=0.2))
    for _ in range(300):
        t += 0.2
        w.update(Senses(t=t, fix=(x + aside[0], y + aside[1])))
    assert w.against and w.outvoted(CFG.outvoted) is None


def lost_in(toy, zones=(), seconds=1800, off=None):
    """How far the screw's axis gets out of the lawn, and how close it comes to a zone, while the fixes are wrong: off(t) in metres."""
    p, out, near = pilot_for(toy, zones=zones), [], []
    p.state = "search"

    def watch(q, b, s, c):
        dx, dy = off(b.t)
        b.extra = b.extra | dict(fix=(b.x + dx, b.y + dy)) if dx or dy else {k: v for k, v in b.extra.items() if k != "fix"}
        out.append(max(-b.x, b.x - 6, -b.y, b.y - 5))
        near.append(min((z.distance(b.x, b.y) for z in zones), default=9))
    drive(p, toy, seconds, watch=watch, until=lambda q: q.state == "done" or q.locks.latched)
    return p, max(out), min(near)


@pytest.mark.parametrize("off", [(-1.0, 0.0), (0.5, 0.0), (0.0, -1.0), (1.0, 1.0), (0.0, 0.7)])
def test_fixes_that_stay_wrong_do_not_lead_it_out_of_the_lawn(off):
    """Somebody has moved the base antenna, or the receiver has made up its mind for a wrong place. It stays where it is and calls. A press does
    not help on the lawn, because there it would have to believe the same fixes; on the dock it does."""
    toy = Toy([(1.0, 4.0), (5.0, 4.0), (5.0, 2.0)], pose=(3.0, 2.5, 0.0))
    p, out, _ = lost_in(toy, off=lambda t: off if t > 20 else (0.0, 0.0))
    assert out < 0 and p.why_stopped == "position in doubt" and toy.t < 20 + 400
    by_hand(p, toy)
    drive(p, toy, 5)
    assert p.why_stopped == "position in doubt" and toy.lit == 0
    (toy.x, toy.y, toy.h), toy.extra = DOCK, {}                             # carried to the dock, and the antenna is back in its place
    by_hand(p, toy)
    drive(p, toy, 40)
    assert p.state in ("search", "travel") and math.dist(p.where.pos, (toy.x, toy.y)) < 0.05


@pytest.mark.parametrize("off", [(-0.8, 0.0), (0.0, 0.6), (0.0, 0.9)])
@pytest.mark.parametrize("seconds", [45, 1e9])
def test_a_false_fix_does_not_lead_it_into_the_pond(off, seconds):
    pond = Zone("drop", CFG.keep_out_drop, points=((3.6, 1.6), (5.0, 1.6), (5.0, 2.8), (3.6, 2.8)))
    toy = Toy([(1.0, 4.0), (5.0, 4.0)], pose=(2.0, 3.6, 0.0))
    p, out, near = lost_in(toy, [pond], 900, lambda t: off if 20 < t < 20 + seconds else (0.0, 0.0))
    assert out < 0 and near > CFG.keep_out_drop - 0.1 and p.why_stopped == ("" if seconds < 60 else "position in doubt")


@pytest.mark.parametrize("push", [(0.0, -0.4), (0.0, -0.25), (0.3, -0.25), (-0.4, 0.0), (0.4, 0.0)])
@pytest.mark.parametrize("fix", [True, False])
def test_after_a_shove_near_the_edge_it_waits_until_it_knows_where_it_is(push, fix):
    """It thought that it was still on its lane, and drove on by its old plan, over the edge."""
    toy, seen, least = Toy(pose=(2.0, 0.6, 0.0)), [], []
    p = pilot_for(toy)
    p.lawn.zones = []
    p.state, p.lanes = "search", [((2.0, 0.6), (5.5, 0.6)), ((5.5, 0.9), (2.0, 0.9))]

    def watch(q, b, s, c):
        if b.x > 5.0 and not seen:
            seen.append(b.t)
        if seen and b.t < seen[0] + 1:
            b.x, b.y = b.x + 0.1 * push[0], b.y + 0.1 * push[1]
        b.extra = dict(bumper="left") if seen and b.t < seen[0] + 1 else {}
        b.fix = fix or not seen or b.t < seen[0] or b.t > seen[0] + 40
        least.append(body_room(b))
    drive(p, toy, 900, watch=watch, until=lambda q: q.state == "done" or q.locks.latched)
    assert seen and min(least) > 0.02
    assert p.state == "done" and p.why_home == "lawn done" if fix else p.why_stopped == "position in doubt"     # nobody has seen how it went


@pytest.mark.parametrize("state", ["search", "travel", "close in", "undock", "back in"])
@pytest.mark.parametrize("speed", [1.0, 0.4])
def test_wheels_that_turn_for_nothing_call_for_help(state, speed):
    """In a hole, or with its belly on a root. It once went on digging there for 109 minutes. speed: slowly turning wheels are harder to notice."""
    toy = Toy([(3.0, 3.0)], pose=DOCK if state == "undock" else (2.6, 3.0, 0.0))
    p, seen, holds = pilot_for(toy, replace(CFG, search_speed=CFG.search_speed * speed, travel_speed=CFG.travel_speed * speed)), [], [True]
    p.state, p.lanes = "undock" if state == "undock" else "search", [((2.6, 3.0), (5.5, 3.0))]
    if state == "travel":
        p.lanes = [((5.0, 1.0), (5.5, 1.0))]
        toy.weeds = []
    if state == "back in":
        p.load = toy.bin = 1
        p._home(toy.step(Command()), "time")

    def watch(q, b, s, c):
        if q.state == state and c.drives and not seen:
            seen.append((b.t, q.where.heading))
        b.grip = 0.0 if seen and holds[0] else 1.0
    drive(p, toy, 900, watch=watch, until=lambda q: q.locks.latched)
    assert p.why_stopped == ("does not get on" if state == "undock" else "wheels turn, but it stays")       # there it sees by the mark that it stands
    assert toy.t - seen[0][0] < 250 and toy.dumped == 0
    assert abs(math.remainder(p.where.heading - toy.h, math.tau)) < 0.05    # fixes that stay in one place tell nothing about the heading
    by_hand(p, toy)
    holds[0] = False
    drive(p, toy, 60, watch=watch, until=lambda q: q.locks.latched)
    assert not p.locks.latched and toy.t - seen[0][0] > 60


def test_out_of_a_hole_the_way_it_came():
    """Ahead its wheels only turn, but back they take it out. Once is enough, and it leaves out the place."""
    toy = Toy(pose=(2.0, 3.0, 0.0))
    p, grips = pilot_for(toy), []
    p.state, p.lanes = "search", [((2.0, 3.0), (5.0, 3.0))]

    def watch(q, b, s, c):
        b.grip = 0.0 if 3.0 < b.x < 3.05 and abs(b.y - 3.0) < 0.05 and c.fwd > 0 else 1.0
        grips.append(b.grip)
    drive(p, toy, 400, watch=watch, until=lambda q: q.state == "done" or q.locks.latched)
    assert p.state == "done" and 0.0 in grips and any(z.kind == "object" and z.distance(3.05, 3.0) < 0.2 for z in p.lawn.zones)


@pytest.mark.parametrize("state, side", [("back in", "left"), ("back in", "right"), ("back in", "rear"), ("undock", "left"), ("back off", "left")])
def test_it_does_not_go_on_backwards_into_what_it_meets_there(state, side):
    """The shell feels a post at its rear corner as a touch from the side. It once eased away backwards then, for as long as it was touched.
    A while later the post is gone."""
    toy = Toy([(3.0, 3.0)], pose=DOCK if state == "undock" else (2.6, 3.0, 0.0))
    p, post, deep, on = pilot_for(toy), [], [0.0], []
    p.state, p.lanes = "undock" if state == "undock" else "search", [((2.6, 3.0), (3.6, 3.0))]
    back, ahead_, half = 0.125, 0.124, 0.106                                # the body, behind, ahead of and beside the screw

    def watch(q, b, s, c):
        on.append(q.state == state and c.fwd < 0)
        if not post and sum(on) > 8:
            post.append(Locator(b.x, b.y, b.h).to_lawn(-back - 0.005, dict(left=0.09, right=-0.09, rear=0.0)[side]))
        fwd, left, _ = seen_from((b.x, b.y, b.h), (*post[0], 0.0)) if post and b.t < 90 else (1.0, 1.0, 0.0)
        inside = dict(rear=fwd + back, front=ahead_ - fwd, left=half - left, right=half + left)
        touch = min(inside, key=inside.get)
        deep.append(inside[touch] if post else 0.0)
        b.extra = dict(bumper=side if touch == "rear" and q.state == state else touch) if deep[-1] > 0 else {}
    drive(p, toy, 600, watch=watch, until=lambda q: q.state == "done" or q.locks.latched)
    assert 0 < max(deep) < 0.035 and p.state == "done" and toy.dumped == toy.pulled == 1


def test_pushed_against_something_it_eases_away_from_that():
    """Pushed from behind until its nose meets a visitor. It measured its way back from the place of the first touch, and so it stayed where it was
    until it called: "touched all the time"."""
    toy = Toy(pose=(2.0, 3.0, 0.0))
    p, seen = pilot_for(toy), [0.0]
    p.state, p.lanes = "search", [((2.0, 3.0), (2.8, 3.0)), ((2.8, 2.7), (2.0, 2.7))]

    def watch(q, b, s, c):
        pushed = 4 < b.t < 5
        b.x += 0.04 * pushed
        b.extra = dict(bumper="front") if 4.9 < b.t and b.x > seen[0] - 0.02 else dict(bumper="rear") if pushed else {}
        seen[0] = max(seen[0], b.x) if b.t < 5 else seen[0]
    drive(p, toy, 120, watch=watch, until=lambda q: q.state == "done" or q.locks.latched)
    assert not p.locks.latched and p.state == "done"


@pytest.mark.parametrize("far", [0.02, 0.08, 0.15, 0.22, 0.3])
def test_something_low_in_front_of_the_dock_calls_for_help(far):
    """Only the bumper feels it. Once it bumped into it again and again until the battery was flat. When it is gone, one press is enough."""
    toy, bumps = Toy(pose=(2.0, 2.0, 0.0)), []
    p = pilot_for(toy)
    p._home(toy.step(Command()), "time")
    thing = [True]

    def watch(q, b, s, c):
        ahead, side, _ = seen_from((b.x, b.y, b.h), (DOCK[0], DOCK[1] + far, 0.0))        # a stone of 10 cm
        hit = thing[0] and abs(ahead) < 0.175 and abs(side) < 0.156
        b.extra = dict(bumper=("front" if ahead > 0 else "rear") if abs(ahead) > abs(side) else "left" if side > 0 else "right") if hit else {}
        bumps.append(b.extra)
    drive(p, toy, 3600, watch=watch, until=lambda q: q.locks.latched)
    assert p.why_stopped in ("no way home", "cannot dock", "cannot get there") and toy.t < 900 and not toy.docked
    took = toy.t
    by_hand(p, toy)                                                         # it is still there: as many tries again
    again = toy.t
    drive(p, toy, 3600, watch=watch, until=lambda q: q.locks.latched)
    assert p.locks.latched and toy.t - again > 0.4 * took
    thing[0], toy.extra = False, {}
    by_hand(p, toy)
    drive(p, toy, 200, watch=watch, until=lambda q: q.state == "done" or q.locks.latched)
    assert p.state == "done" and toy.docked


@pytest.mark.parametrize("every, why", [(150.0, "cannot"), (30.0, "loose contact")])
def test_a_supply_that_breaks_off_again_and_again_does_not_make_it_try_for_ever(every, why):
    """Something low lies at the dock, and a plug is loose: every now and then the servos are silent for 0.4 s. It goes on by itself after
    each time. Once that also set back all its counts of failed tries, as if a person had pressed start, and it tried until the battery was flat."""
    toy = Toy(pose=(2.0, 2.0, 0.0))
    p, calls = pilot_for(toy), []
    p._home(toy.step(Command()), "time")

    def watch(q, b, s, c):
        ahead, side, _ = seen_from((b.x, b.y, b.h), (DOCK[0], DOCK[1] + 0.15, 0.0))
        b.extra = dict(bumper="front" if ahead > 0 else "rear") if abs(ahead) < 0.175 and abs(side) < 0.156 else {}
        b.quiet = b.t % every > every - 0.4
        calls.append(q.state == "stopped" and not q.locks.latched)
    drive(p, toy, 3600, watch=watch, until=lambda q: q.locks.latched)
    assert p.why_stopped.startswith(why) or why == "cannot" and p.why_stopped == "no way home"
    assert toy.t < (1500 if why == "cannot" else 300) and any(calls)
    if why == "loose contact":
        drive(p, toy, 60, watch=lambda q, b, s, c: b.extra.clear())         # it is over, but a person has to look at the plug
        toy.quiet = False
        assert p.locks.latched


@pytest.mark.parametrize("state, at", [("park", 0.04), ("park", 0.015), ("undock", 0.0), ("undock", 0.02), ("undock", 0.05)])
@pytest.mark.parametrize("seconds", [1.0, 3.5])
def test_touched_from_behind_at_the_dock_it_does_not_push_into_it(state, at, seconds):
    """There are 6.5 mm between its nose and the dock's posts. Everywhere else it eases ahead then."""
    toy, seen, least = Toy(pose=(2.0, 2.0, 0.0) if state == "park" else DOCK), [], []
    p = pilot_for(toy)
    if state == "park":
        p._home(toy.step(Command()), "time")

    def watch(q, b, s, c):
        ahead = seen_from((b.x, b.y, b.h), DOCK)[0]
        if q.state == state and not seen and (ahead < at if state == "park" else ahead >= at and c.drives):
            seen.append(b.t)
        b.extra = dict(bumper="rear") if seen and b.t < seen[0] + seconds else {}
        least.append(ahead if abs(b.x - DOCK[0]) < 0.1 else 9)
    drive(p, toy, 150, watch=watch, until=lambda q: q.state == ("done" if state == "park" else "search"))
    assert seen and min(least) > -0.004 and p.state in ("done", "search")


@pytest.mark.parametrize("fails, end", [(3600, "stopped"), (100, "search")])
def test_a_charge_that_breaks_off(fails, end):
    """The plug is pulled five minutes after it began to charge. Once it stood there until the battery was flat. If the power is back
    soon, it finds that out by itself."""
    toy = Toy(pose=(2.0, 2.0, 0.0))
    p, since = pilot_for(toy, runs=3), []
    p._home(toy.step(Command()), "battery")
    toy.volts, p.volts = 10.5, 10.5

    def watch(q, b, s, c):
        if q.state == "charge" and not since:
            since.append(b.t)
        t = b.t - since[0] if since else 0
        b.dirty = 99 if 300 < t < 300 + fails else 0
        b.volts = 10.5 + 0.0005 * min(t, 300) if t < 300 + fails else 12.45
    drive(p, toy, 9000, watch=watch, until=lambda q: q.locks.latched or since and q.state == "search")
    assert p.state == end and p.why_stopped == ("does not charge" if end == "stopped" else "")
    if end == "stopped":
        assert toy.t < since[0] + 300 + 900 and p.dockings > 3


def left_alone(p, toy, hours, until, watch=None, dt=1.0):
    """Hours on the dock, in steps of a second."""
    s = toy.step(Command())
    for _ in range(round(3600 * hours / dt)):
        c = p.step(s)
        if watch:
            watch(p, toy, s, c)
        if until(p):
            break
        s = toy.step(c, dt)


def on_the_charger(runs=3):
    toy, p = Toy(), pilot_for(runs=runs)
    toy.dockings = 1                                                        # the contacts touch
    p.state, p.volts_before, p.volts, p.lanes = "charge", 10.5, 10.5, [((2.0, 2.0), (3.0, 2.0))]
    return toy, p


@pytest.mark.parametrize("reads, hours, end", [(lambda t: 12.35, (0.6, 0.8), "ready"), (lambda t: 12.0 + 0.09 * t, (6.0, 6.1), "ready"), (lambda t: 12.2, (6.0, 6.1), "stopped")])
def test_charging_comes_to_an_end_whatever_the_voltage_reads(reads, hours, end):
    """A reading may be a percent or two off, and a voltage that it had to reach once kept it on the dock for ever. It leaves when the voltage
    has stopped rising for a while, after six hours at the latest. If the battery cannot be full by then, it calls for help."""
    toy, p = on_the_charger()
    left_alone(p, toy, 8, lambda q: q.state != "charge", lambda q, b, s, c: setattr(b, "volts", reads(b.t / 3600) - 0.3))
    assert p.state == end and hours[0] <= toy.t / 3600 <= hours[1] and p.why_stopped == ("does not charge" if end == "stopped" else "")


@pytest.mark.parametrize("sensor", [True, False])
def test_it_leaves_the_dock_facing_the_way_the_dock_does(sensor):
    """In the hours of charging the motion sensor drifts by many degrees, and a leaf lies on the mark. It once left askew and drove out of the
    lawn. sensor: the one under its nose works."""
    toy, p = on_the_charger()
    toy.mark, off = False, []

    def watch(q, b, s, c):
        b.twist += 0.0001 * (q.state in ("charge", "ready"))                # 20 degrees an hour
        b.extra = {} if sensor else dict(on_dock=False)
    left_alone(p, toy, 2, lambda q: q.state == "undock", watch)
    assert p.state == "undock" and toy.twist > 0.2
    drive(p, toy, 60, watch=lambda q, b, s, c: off.append(abs(math.remainder(q.where.heading - b.h, math.tau))), until=lambda q: q.state == "search" and q.lane)
    assert p.state in ("search", "travel") and max(off) < 0.02


@pytest.mark.parametrize("state", ["charge", "ready"])
@pytest.mark.parametrize("sensor", [True, False])
@pytest.mark.parametrize("push", [(0.1, 0.2), (-0.25, 0.15), (0.02, 0.05)])
def test_shoved_out_of_the_dock_while_it_waits_there_it_comes_back(state, sensor, push):
    """At night, too: else the battery would be flat by the morning. It once went on believing that it stood in the dock, because no mark told
    otherwise, and set off from there by a wrong position."""
    toy, p = on_the_charger()
    toy.mark = False
    p.charging = p.parked = True
    p.away, p.best, p.volts, p.state, off = False, 12.6, 12.6, state, []

    def watch(q, b, s, c):
        b.volts = 12.3 if b.docked else 12.3 - 0.0001 * b.t
        shoved = 5 <= b.t < 6
        b.x, b.y = b.x + 0.1 * push[0] * shoved, b.y + 0.1 * push[1] * shoved
        b.extra = dict(since_sunrise=-100.0) | (dict(bumper="left") if shoved else {}) | ({} if sensor else dict(on_dock=False))
        if b.t > 40 and q.state not in ("charge", "ready", "stopped"):
            off.append(math.dist(q.where.pos, (b.x, b.y)))
    drive(p, toy, 8000, watch=watch, until=lambda q: q.locks.latched or toy.t > 10 and toy.docked and q.state == "charge")
    assert toy.docked and not p.locks.latched and off and max(off) < 0.05


@pytest.mark.parametrize("by", [0.007, 0.012, 0.03])
def test_shoved_against_the_posts_of_its_dock_it_still_gets_away(by):
    """The posts press the bumper all the while it charges. It took that for somebody's hand, and called when it wanted to go."""
    toy, p = on_the_charger()

    def watch(q, b, s, c):
        b.volts = min(12.6, 12.0 + 0.001 * b.t)
        if 5 <= b.t < 5.95:
            b.x, b.y = b.x + by / 10 * math.cos(DOCK[2]), b.y + by / 10 * math.sin(DOCK[2])
        nose = seen_from(DOCK, (b.x, b.y, b.h))[0]
        b.extra = dict(on_dock=abs(nose) < 0.012) | (dict(bumper="rear") if 5 <= b.t < 5.95 else dict(bumper="front") if nose > 0.0065 else {})
    drive(p, toy, 6000, watch=watch, until=lambda q: q.state == "search" or q.locks.latched)
    assert p.state == "search" and 600 < toy.t < 5000


@pytest.mark.parametrize("ahead, side", [(0.015, 0.0), (0.04, 0.03), (0.09, -0.06), (0.09, 0.1)])
def test_shoved_past_the_posts_of_its_dock_it_first_goes_straight_back(ahead, side):
    """The posts stand beside the robot's nose. It once backed out at an angle, leaned on one of them, and called "touched all the time"."""
    toy = Toy(pose=(DOCK[0] + ahead * math.cos(DOCK[2]) - side * math.sin(DOCK[2]), DOCK[1] + ahead * math.sin(DOCK[2]) + side * math.cos(DOCK[2]), DOCK[2]))
    p, moved = pilot_for(toy), []
    p.state, p.lanes = "undock", [((2.0, 2.0), (3.0, 2.0))]

    def watch(q, b, s, c):
        if q.state == "undock":
            moved.append((seen_from(DOCK, (b.x, b.y, b.h))[0], c.fwd, c.left))
    drive(p, toy, 60, watch=watch, until=lambda q: q.state == "search")
    past = [left for x, fwd, left in moved if x > -0.005 and fwd]
    assert p.state == "search" and past and not any(past)


@pytest.mark.parametrize("night, fix, why", [(0, False, "no position"), (8 * 3600, False, "no position"), (8 * 3600, True, "")])
def test_in_the_middle_of_a_lawn_it_waits_for_the_day_but_not_for_ever_for_a_fix(night, fix, why):
    toy, p = Toy(), pilot_for(runs=3)
    toy.fix = fix
    p.locks.t = None

    def watch(q, b, s, c):
        b.extra = dict(since_sunrise=-1.0) if b.t < night else {}
        assert b.t > night or q.state == "ready"
    drive(p, toy, night + 1000, watch=watch, until=lambda q: q.state == "search" or q.locks.latched)
    assert p.why_stopped == why and (not why or night + CFG.press_lasts < toy.t < night + CFG.press_lasts + 60)


@pytest.mark.parametrize("window", [(-0.005, 0.005), (0.003, 0.007), (0.006, 0.010), (-0.003, 0.001)])
def test_parking_stops_where_the_contacts_touch(window):
    """The springs may touch a few millimetres before the docked place, and let go again there."""
    toy = Toy(pose=(2.0, 2.0, 0.0))
    p = pilot_for(toy)
    toy.window = window
    p._home(toy.step(Command()), "time")
    toy.volts = p.volts = 11.0
    drive(p, toy, 150, until=lambda q: q.state == "done")
    ahead = seen_from((toy.x, toy.y, toy.h), DOCK)[0]
    assert p.state == "done" and p.dockings == 1 and window[0] < ahead < window[1]


# ---- what it remembers, and what it leaves over ---------------------------------------------------------------
def saved(p):
    return json.loads(json.dumps(p.remember()))


def test_after_a_loss_of_power_it_knows_what_is_in_the_bin_and_on_the_mat():
    toy = Toy(pose=(3.0, 2.0, 0.0))
    p = pilot_for(toy)
    p.load, p.full = CFG.max_weeds, True
    p._use((1, 0))
    fresh, toy = new_pilot(memory=saved(p)), Toy()
    toy.bin = CFG.max_weeds
    by_hand(fresh, toy)
    drive(fresh, toy, 120, until=lambda q: q.empties)
    assert fresh.pulls == 0 and toy.dumped == CFG.max_weeds and fresh.used[0] == (1, 0) and len(fresh.used) == 2 and len(set(fresh.used)) == 2


def test_after_a_loss_of_power_with_an_unknown_bin_it_goes_and_empties_it_once():
    """Nothing was saved, and the paddle cannot get far enough. Once it called for help after every press, without ever trying to empty."""
    for helps in (True, False):
        toy = Toy([(3.0, 2.0)], pose=(2.5, 2.0, 0.0))
        p, toy.bin, toy.reach = pilot_for(toy), 1, CFG.full_deg - 2
        p.state, p.lanes = "search", [((2.5, 2.0), (3.5, 2.0))]
        drive(p, toy, 600, watch=lambda q, b, s, c: setattr(b, "reach", 22.0 if b.dumped and helps else b.reach), until=lambda q: q.state == "done" or q.locks.latched)
        assert p.empties == 1 if not helps else p.empties == 2 and toy.pulled == 1
        assert p.why_stopped == ("" if helps else "the bin does not get empty")


def test_after_a_loss_of_power_in_mid_pull_a_person_looks_at_the_screw():
    """Nobody knows how far the disc has come, so it does not guess. A second press says that the screw is empty."""
    toy = Toy([(3.0, 3.0)], pose=(2.6, 3.0, 0.0))
    p = pilot_for(toy)
    p.state = "search"
    assert not p.remember()["screw"]
    drive(p, toy, 200, until=lambda q: q.pull and q.pull.phase == "eject")
    memory = saved(p)
    assert memory["screw"]
    fresh, toy = new_pilot(memory=memory), Toy()
    by_hand(fresh, toy)
    drive(fresh, toy, 20)
    assert fresh.why_stopped == "look at the screw" and toy.lit == 0 and saved(fresh)["screw"]
    by_hand(fresh, toy)
    drive(fresh, toy, 20)
    assert fresh.state in ("search", "travel") and not saved(fresh)["screw"]


@pytest.mark.parametrize("phase", PHASES)
def test_what_is_written_down_at_a_change_of_state_knows_about_the_pull(phase):
    """Nothing is written in the middle of a pull. What had been written before it did not tell that a weed could be on the screw, so after
    a loss of power it drove off with the weed on it."""
    toy, p = at_a_weed()
    files, was = [saved(p)], [p.state]

    def watch(q, b, s, c):
        if q.state != was[0]:
            was[0], files[:] = q.state, [saved(q)]
        assert files[0]["screw"] or not b.plug and b.disc < 0.05
    drive(p, toy, 300, watch=watch, until=lambda q: q.pull and q.pull.phase == phase)
    fresh, toy = new_pilot(memory=json.loads(json.dumps(files[0]))), Toy()
    by_hand(fresh, toy)
    drive(fresh, toy, 20)
    assert fresh.why_stopped == "look at the screw"
    toy, p = at_a_weed()
    drive(p, toy, 300, until=lambda q: q.state == "back off")
    assert p.state == "back off" and not saved(p)["screw"]                  # and it is not said for ever


def test_lanes_that_it_has_given_up_get_another_try_after_a_change_of_battery():
    """They were lost: the next charge ended as "lawn done" with a part of the lawn never searched."""
    p, a, b, c = new_pilot(), ((1.0, 2.0), (5.0, 2.0)), ((1.0, 2.3), (5.0, 2.3)), ((1.0, 2.6), (5.0, 2.6))
    p.lanes, p.lane, p.given_up = [a], b, [c]
    assert sorted(new_pilot(memory=saved(p)).lanes) == [a, b, c]


@pytest.mark.parametrize("place", [(0.0, 0.0), (0.06, 0.0), (-0.055, -0.045), (0.0, 0.1), (-0.1, 0.0), (0.05, -0.09)])
@pytest.mark.parametrize("grips", [True, False])
def test_a_weed_that_falls_off_is_picked_up_or_goes_on_the_list(place, grips):
    toy = Toy([(3.0, 3.0)], pose=(2.6, 3.0, 0.0))
    p, toy.falls, toy.grips = pilot_for(toy), [place], grips
    p.state, p.lanes = "search", [((2.6, 3.0), (3.6, 3.0))]
    drive(p, toy, 600, until=lambda q: q.state == "done")
    if grips:
        assert toy.weeds == [] and p.why_home == "lawn done" and not p.left_over() and toy.dumped == 1
    else:
        (x, y, why), *rest = p.left_over()
        assert p.why_home == "weeds left lying" and why == "lying" and not rest and math.dist((x, y), toy.weeds[0]) < 0.02 and p.pulls <= 4


@pytest.mark.parametrize("trouble", ["clay", "steep", "foot"])
def test_a_fallen_weed_stays_on_the_list_whatever_ends_the_second_try(trouble):
    """It was once listed as "too firm", and the lawn as done."""
    toy = Toy([(3.0, 3.0)], pose=(2.6, 3.0, 0.0))
    p, toy.falls = pilot_for(toy), [(0.05, -0.03)]
    p.state, p.lanes = "search", [((2.6, 3.0), (3.6, 3.0))]

    def watch(q, b, s, c):
        if b.loose and q.state == "look":
            b.firm, b.tilt, b.uneven = trouble == "clay" and "clay", 14.0 if trouble == "steep" else 2.0, 9 if trouble == "foot" else 0
        elif q.state == "back off":
            b.tilt = 2.0
    drive(p, toy, 600, watch=watch, until=lambda q: q.state == "done")
    assert toy.weeds and p.why_home == "weeds left lying" and [q[2] for q in p.left_over()] == ["lying"]


@pytest.mark.parametrize("again", [True, False])
def test_a_fallen_weed_that_is_lost_from_view_is_not_taken_for_pulled(again):
    """Seen beside the hole, then the robot was shoved while it closed in and looked at empty grass. The weed was logged as pulled."""
    toy = Toy([(3.0, 3.0)], pose=(2.6, 3.0, 0.0))
    p, toy.falls = pilot_for(toy), [(0.05, -0.03)]
    p.state, p.lanes = "search", [((2.6, 3.0), (3.6, 3.0)), ((3.6, 3.0), (2.6, 3.0))]
    lost = []

    def watch(q, b, s, c):
        if b.loose and q.state == "look":
            lost.append(q.log.weeds[0].looks)
        b.extra = dict(detections=()) if lost and (lost[-1] == lost[0] and q.state in ("close in", "look") or not again) else {}
    drive(p, toy, 600, watch=watch, until=lambda q: q.state == "done")
    if again:                           # on the next lane it is in view once more, and the second try is still to be had
        assert toy.weeds == [] and p.why_home == "lawn done" and p.pulls == 2
    else:
        assert toy.weeds and p.why_home == "weeds left lying" and [w[2] for w in p.left_over()] == ["lying"]


def test_something_that_shows_only_from_the_moving_robot_does_not_keep_it_for_ever():
    toy = Toy([(3.0, 3.0)], pose=(2.6, 3.0, 0.0))
    p, toy.falls = pilot_for(toy), [(0.05, -0.03)]
    p.state, p.lanes = "search", [((2.6, 3.0), (3.6, 3.0)), ((3.6, 3.0), (2.6, 3.0))] * 4

    def watch(q, b, s, c):
        b.extra = dict(detections=()) if b.loose and q.state == "look" else {}
    drive(p, toy, 900, watch=watch, until=lambda q: q.state == "done")
    assert p.state == "done" and p.log.weeds[0].looks == 4 and [w[2] for w in p.left_over()] == ["lying"]


def test_the_owner_gets_a_list_of_what_is_still_there():
    p = new_pilot()
    for k, status in enumerate(("pulled", "left", "lying", "new", "doubtful", "too firm", "edge", "seen", "doubtful")):
        p.log.sight(k * 0.5, 4.0, p.lawn, 0.0)
        p.log.weeds[-1].status, p.log.weeds[-1].tries = status, k > 5
    assert [w[2] for w in p.left_over()] == ["lying", "left", "too firm", "edge", "seen", "doubtful"] and p.left_over()[0][:2] == (1.0, 4.0)


def test_charge_estimate():
    assert charge_left(12.6) == 1.0 and charge_left(8.0) == 0.0
    assert charge_left(10.41) == pytest.approx(0.2)


@pytest.fixture(scope="module")
def mission():
    """The programs of ../robots/dentist/mission."""
    names = ("robot", "lawn", "crown", "run")
    for name in names:
        sys.modules.pop(name, None)
    before = sys.path[:]
    sys.path.insert(0, str(ROBOT / "mission"))
    try:
        import lawn
        import run
        from robot import Robot
    finally:
        sys.path[:] = before
        for name in names:                                                  # other folders have files of the same name
            sys.modules.pop(name, None)
    return lawn, Robot, run


@pytest.fixture(scope="module")
def simulation(mission):
    """The simulated robot and its lawn."""
    lawn, Robot, _ = mission

    def make(pose=None, **assume):
        """A robot on lawn 1, and its pilot. assume: "table__name" for a value in assumptions.toml. Nothing goes wrong by itself."""
        world = tomllib.loads((ROBOT / "mission" / "assumptions.toml").read_text())
        quiet = dict(lawn__visits_per_hour=0.0, lawn__touches_per_hour=0.0, lawn__pushes_per_hour=0.0, drive__spins_per_hour=0.0, dock__touched=0.0,
                     dock__low_thing=0.0, dock__mains_fails_per_hour=0.0, position__gap_every_s=1e9)
        for name, value in (quiet | assume).items():
            table, key = name.split("__")
            world[table][key] = value
        full = Config.load(PARAMS)
        ground = lawn.Lawn(world, 1, full.mat)
        bot = Robot(PARAMS, world, ground, 1, 5.0)
        p = Pilot(full, LawnMap(lawn.OUTLINE, [], full.keep_out), lawn.DOCK, lawn.DROP, runs=2)
        under_way(p.locks)
        p.away = p.job = True
        if pose:
            bot.x, bot.y, bot.heading = pose
            p.where, p.left_off, p.state = Locator(*pose), pose[:2], "search"
        return bot, p
    return make, lawn


def let_run(bot, p, seconds, watch=lambda q, b, s, c: None, until=lambda q: False, dt=0.1):
    s = bot.step(Command(), dt)
    for _ in range(round(seconds / dt)):
        c = p.step(s)
        watch(p, bot, s, c)
        if until(p):
            break
        s = bot.step(c, dt)
    return s


def test_the_simulated_robot_has_silent_servos_without_a_supply(simulation):
    """Else the simulation hides that nothing but the supply can make them answer."""
    make, lawn = simulation
    bot, _ = make()
    for _ in range(30):
        s = bot.step(Command(fwd=-0.2, feed=5.0, power=False), 0.1)
        assert not any(map(math.isfinite, (s.speed, s.carriage, s.paddle, s.turns))) and not (s.foot_up or s.foot_closed)
    assert s.servo_age > 2.9 and s.age < CFG.max_age and (bot.x, bot.y, bot.carriage) == (*lawn.DOCK[:2], 0.0)
    ages = []
    for _ in range(10):
        s = bot.step(Command(foot="hold", paddle="hold", limp=True), 0.02)
        ages.append(s.servo_age)
    assert ages[2] > 3 and ages[-1] < CFG.max_age and s.foot_up and s.carriage == 0
    bot.hand = True
    for _ in range(25):
        bot.step(Command(), 0.02)
    bot.hand = False
    assert bot.step(Command(), 0.02).presses == 1


def test_the_simulated_wheels_spin_and_somebody_pushes_the_robot(simulation):
    """The receiver is right all the time, so it finds its place again within two minutes."""
    make, _ = simulation
    for how in ("spin", "push"):
        bot, p = make((4.0, 9.0, 0.0))
        off = []

        def watch(q, b, s, c):
            if abs(b.t - 5) < 0.05 and how == "spin":
                b.spin_until = b.t + 2.0
            if abs(b.t - 5) < 0.05 and how == "push":
                b.push(0.4, 1.0)
            off.append(math.dist(q.where.pos, (b.x, b.y)))
        let_run(bot, p, 150, watch)
        assert max(off) > 0.18 and max(off[-300:]) < 0.08 and not p.locks.latched, how
    bot, p = make((4.0, 9.0, 0.0), drive__spins_per_hour=600.0)
    let_run(bot, p, 20)
    assert bot.spin_until > 0                                               # and it happens by itself
    bot, p = make((4.0, 9.0, 0.0), lawn__pushes_per_hour=1200.0)
    before = []
    let_run(bot, p, 60, lambda q, b, s, c: before.append(b.shove))      # nobody pushes it while it stands on its foot
    assert any(before)


def test_it_gets_clear_of_something_that_it_ran_into_at_full_speed(simulation):
    """The echo misses what stands beside the nose. Braking takes 9 cm, and it once eased back by less than that: then the touch did
    not end, and it called for help."""
    make, _ = simulation
    bot, p = make((4.0, 9.0, 0.0))
    bot.lawn.objects = [(4.25, 9.16)]
    bot.v[0], touched = 0.3, []
    p._go(bot.step(Command(fwd=0.3), 0.1), (7.0, 9.0), "search")
    let_run(bot, p, 60, lambda q, b, s, c: touched.append(s.bumper))
    assert "front" in touched and sum(map(bool, touched)) < 40 and not p.locks.latched


def test_the_simulated_dock_has_posts_a_plug_and_people(simulation):
    make, lawn = simulation
    bot, p = make()
    for _ in range(30):
        s = bot.step(Command(fwd=0.08), 0.1)
    assert s.bumper == "front" and -0.015 < bot._at_dock()[0] < -0.006      # against the posts: it feels them, and gets no further
    bot, p = make()
    bot.used = 0.5 * bot.full
    let_run(bot, p, 1)
    p.state, p.why_home, p.volts_before, p.volts, rise = "charge", "battery", 11.0, 11.2, []
    let_run(bot, p, 600, lambda q, b, s, c: rise.append(s.volts), dt=1.0)
    assert p.charging and rise[-1] > rise[0] + 0.1
    bot.mains, bot.a["dock"]["mains_back_s"] = False, 1e9
    let_run(bot, p, 900, until=lambda q: q.locks.latched)
    assert p.why_stopped == "does not charge"
    bot, _ = make(dock__mains_fails_per_hour=60.0, dock__mains_back_s=60.0)
    power = [bot.mains for _ in range(3600) if bot.step(Command(), 0.1)]
    assert 0.2 < sum(power) / 3600 < 0.8 and power[0]                       # and it comes back
    bot, p = make((1.2, 2.2, -math.pi / 2), dock__low_thing=1.0, dock__touched=1.0, dock__low_thing_s=1e9)
    p._home(bot.step(Command(), 0.1), "time")
    seen = []
    let_run(bot, p, 900, lambda q, b, s, c: seen.append((b.low, s.bumper)), until=lambda q: q.locks.latched)
    assert any(low for low, _ in seen) and any(bump for _, bump in seen) and p.why_stopped and not bot.contact


@pytest.mark.parametrize("aged", [False, True])
@pytest.mark.parametrize("reads", [0.98, 0.99, 1.0, 1.02])
def test_it_leaves_its_own_dock_with_a_full_battery(simulation, aged, reads):
    """The charger's current lifts the voltage, most of all with an aged pack. Once it left with 80 to 87 %, and never when the voltage
    reads one percent low."""
    make, _ = simulation
    bot, p = make()
    volts = bot._volts
    senses, bot._senses = bot._senses, lambda *q: replace(senses(*q), volts=reads * volts())
    if aged:
        bot.full, bot.ohm = bot.full * PARAMS["battery"]["aged"], bot.a["battery"]["ohm_aged"]
    bot.used = 0.5 * bot.full
    let_run(bot, p, 1)
    p.state, p.volts_before, p.volts, left = "charge", 11.0, 11.2, []
    let_run(bot, p, 5 * 3600, lambda q, b, s, c: left.append((1 - b.used / b.full, s.volts, q.state)), until=lambda q: q.state == "undock", dt=1.0)
    first = next(share for share, volts, _ in left if volts > 12.49 * reads)
    assert p.state == "undock" and left[-1][0] > 0.97 and first < 0.9 and max(v for _, v, _ in left) < 12.7 * reads and p.locks.latched == ""


def test_a_mission_over_two_charges_and_its_score(mission):
    """The charging was once skipped, and the second trip began with a full battery whatever the program did. Here it does not wait
    long enough after the voltage has stopped rising, so it leaves too early."""
    r = mission[2].simulate(dict(seed=5, crown_error=5.0, aged=True, runs=2, params={"mission.hours": 0.15}, own=dict(top_up=20.0),
                                 assume={"pull.falls": 0.5, "pull.loose_grip": 0.0, "lawn.pushes_per_hour": 0.0}))
    assert r["charges"] == 2 and r["docked"] and r["why"] == "time" and not r["stop"]
    assert len(r["left_with"]) == 2 and 0.8 < r["left_with"][1] < 0.98 < r["left_with"][0] and r["minutes"]["charging"] > 1
    assert r["places_used"] == r["empties"] >= 1 and r["heap_touches"] == r["off_mat"] == 0
    assert r["left_lying_listed"] == r["left_lying"] >= 1 and r["left_lying_share"] == r["left_lying"] / r["pulled"]


def test_a_mission_that_ends_with_a_call_for_help_can_be_written_down(mission):
    """A shoe in front of the dock stays there. The result once held a value that no file could take, and the whole set was lost."""
    r = mission[2].simulate(dict(seed=1, crown_error=5.0, params={"mission.hours": 0.1}, assume={"dock.low_thing": 1.0, "dock.low_thing_s": 1e6}))
    assert r["end"] == "stopped" and r["stop"] in ("cannot dock", "cannot get there", "no way home")
    assert json.loads(json.dumps(mission[2].tidy(r)))["docked"] is False


def test_the_simulated_weeds_lie_where_they_fell(simulation):
    """The camera sees them, on the mat as well as on the lawn, and the judge counts every time that the robot comes over one on the mat."""
    make, lawn = simulation
    for falls, grip, left in ((0.0, 0.5, 0), (1.0, 0.0, 1), (1.0, 1.0, 0)):
        bot, p = make((6.0, 12.0, 0.0), pull__falls=falls, pull__falls_mm=35.0, pull__loose_grip=grip, pull__uneven=0.0, crown__root_holds=1.0, camera__lying_seen=1.0)
        for k in range(bot.n):                                              # one weed only, half a metre ahead
            bot.standing[k] = k == 0
        bot.plants[0] = bot.lawn.xy[0] = (6.5, 12.0)
        bot.own_error[:], bot.look_error[:], bot.look_sigma, bot.lawn.recall[:] = 0.0, 0.0, 0.0, 1.0
        p.lanes, seen = [((6.0, 12.0), (7.0, 12.0))], []

        def watch(q, b, s, c):
            if not b.standing[0]:
                seen.append(len(s.detections))
            if b.fallen:
                b.a["pull"]["falls"] = 0.0                                  # it falls off once
        let_run(bot, p, 900, watch, until=lambda q: q.state in ("park", "stopped"))
        assert not bot.standing[0] and bot.heap_touches == bot.off_mat == 0
        if not left:
            assert not bot.lying and [q[0] for q in bot.ground.values()] == [True] and p.why_home == "lawn done"      # it lies on the mat
            assert bot.regripped == bot.fallen == falls
        else:
            assert len(bot.lying) == 1 and sum(seen) > 20 and p.why_home == "weeds left lying"
            assert any(math.dist(q[:2], bot.lying[0]) < 0.1 and q[2] == "lying" for q in p.left_over())
    bot, _ = make((4.5, 1.0, math.pi / 2))
    bot._land(True, -0.4, 0.0, True)
    for _ in range(40):
        bot.step(Command(fwd=-0.15), 0.1)
    for _ in range(40):
        bot.step(Command(fwd=0.15), 0.1)
    assert bot.heap_touches == 1


def test_weeds_swept_out_beside_the_mat_lie_on_the_lawn(simulation):
    """The result once said that nothing was left lying, whatever had missed the mat."""
    make, lawn = simulation
    bot, _ = make((lawn.DROP[0], 0.5, math.pi / 2))
    beside = lawn.DROP[0] + bot.lawn.mat.bounds[2] - bot.lawn.mat.bounds[0]
    for x, lying in ((lawn.DROP[0], 0), (beside, 1)):
        bot.x = x
        bot._land(True, -0.2, 0.0, True)
        assert bot.off_mat == len(bot.lying) == lying


def test_the_simulated_robot_gets_stuck_in_a_hole(simulation):
    """Its wheels turn, and it stays. If it can get out at all, then the way it came."""
    make, _ = simulation
    for back in (1.0, 0.0):
        bot, p = make((4.0, 9.0, 0.0), drive__hole_back=back)
        p.lanes, places = [((4.0, 9.0), (6.5, 9.0))], []

        def watch(q, b, s, c):
            if b.x > 5 and not places:
                b.hole = -1 if back else 0
            if b.x > 5:
                places.append((b.x, b.y))
        let_run(bot, p, 900, watch, until=lambda q: q.locks.latched or q.state == "park")
        stood = sum(math.dist(a, places[0]) < 0.01 for a in places) / 10
        assert stood < 240 and (p.state == "park" if back else p.why_stopped == "wheels turn, but it stays" and max(math.dist(a, places[0]) for a in places) < 0.01)
    bot, p = make((4.0, 9.0, 0.0), drive__holes_per_hour=600.0)
    let_run(bot, p, 30)
    assert bot.hole is not None                                             # and it happens by itself


def test_a_shove_in_the_simulation_ends_at_what_stands_there(simulation):
    make, _ = simulation
    bot, _ = make((4.0, 9.0, 0.0))
    bot.lawn.objects = [(4.4, 9.0)]
    bot.push(0.4, 0.0)
    for _ in range(20):
        bot.step(Command(), 0.1)
    assert 4.1 < bot.x < 4.21


def test_false_fixes_that_last_a_minute_do_not_lead_it_off_the_lawn(mission):
    """A hedge along the side with the dock, and a receiver that holds on to each false fix for a minute on average. The program once believed
    whatever stayed the same for twenty seconds, and spent 16 s of this run outside."""
    run = mission[2]
    for seed in (0, 5):
        r = run.simulate(dict(seed=seed, crown_error=5.0, params={"mission.hours": 0.4}, assume=run.HARD["false fixes for a minute along the dock side"]["assume"]))
        assert r["outside_s"] == 0 and r["closest_mm"] > 40 and r["pulled"] > 3
    assert r["docked"]
