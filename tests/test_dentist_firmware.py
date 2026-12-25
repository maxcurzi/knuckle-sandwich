"""The interlocks exist twice: in Python for the simulations, in C++ for the motor controller. They must agree."""
import math
import random
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROBOT = Path(__file__).resolve().parents[1] / "robots" / "dentist"
sys.path.insert(0, str(ROBOT))
from autopilot import Command, Config, Senses  # noqa: E402
from autopilot.safety import Button, Interlocks, Turns  # noqa: E402

PARAMS = tomllib.loads((ROBOT / "params.toml").read_text())
CFG = Config.load(PARAMS)
LIMITS = ("tilt_off tilt_level volts_floor max_age lost air_gap tip_travel depth pitch locked_deg full_deg fence_slack turn_room no_fix_limit "
          "still spindle_limit top_torque air_torque push_torque raise_torque volts_top wake rest flash press_open press_short press_long calm").split()
FEET, PADDLES, BUMPS = ("up", "down", "hold"), ("front", "pack", "half", "out", "hold"), ("", "front", "rear", "left", "right")
STOPS = ("", "power-on", "stop button", "lifted", "tilted", "battery flat", "unknown tool", "lost its place", "sensors lost", "servos silent", "computer silent")
MAIN = """
#include <cstdio>
#include <cstdlib>
#include "interlocks.h"
using namespace dentist;
static float f() { char w[64]; if (std::scanf("%63s", w) != 1) std::exit(0); return std::strtof(w, nullptr); }
static int i() { return static_cast<int>(f()); }
int main() {
  Limits l{};
  float* at = &l.tilt_off;
  for (int k = 0; k < 28; ++k) at[k] = f();
  static_assert(sizeof(Limits) == 28 * sizeof(float), "twenty-eight limits");
  Interlocks locks(l);
  Button button(l);
  for (;;) {
    if (i()) locks = Interlocks(l), button = Button(l);     // power off and on
    Senses s{};
    const float dt = f();
    s.age = f(); s.servo_age = f(); s.speed = f(); s.tilt = f(); s.volts = f(); s.carriage = f(); s.paddle = f(); s.turns = f();
    s.lifted = i(); s.stop_button = i(); s.start_button = i(); s.foot_closed = i(); s.foot_up = i(); s.tool_known = i();
    s.homed = i(); s.on_dock = i(); s.bumper = static_cast<Bump>(i());
    s.presses = button.read(s.start_button, dt);
    Command w;
    w.fwd = f(); w.left = f(); w.turn = f(); w.foot = static_cast<Foot>(i()); w.paddle = static_cast<Paddle>(i());
    w.feed = f(); w.rpm = f(); w.torque = f(); w.power = i(); w.flash = i();
    const float room = f(), ahead = f(), unfixed = f(), age = f();
    const bool free = locks.reset(s);
    const Command c = locks.guard(s, w, room, ahead, unfixed, age, dt);
    std::printf("%g %g %g %d %d %g %g %g %g %d %d %d %d %d %d\\n", c.fwd, c.left, c.turn, static_cast<int>(c.foot), static_cast<int>(c.paddle),
                c.feed, c.rpm, c.torque, c.lift_torque, c.power, c.limp, c.flash, s.presses, static_cast<int>(free), static_cast<int>(locks.latched));
  }
}
"""


PARTS = """
#include <cassert>
#include <initializer_list>
#include "interlocks.h"
using namespace dentist;
int main() {
  Feelers feet(0.4f, 1.4f, 1.9f, 2.9f);
  const float open[3] = {1, 1, 1}, down[3] = {2.5f, 2.5f, 2.5f}, two[3] = {2.5f, 1, 2.5f}, dead[3] = {3.3f, 3.3f, 3.3f};
  assert(!feet.closed(true, false, down));                // never seen open
  assert(!feet.closed(false, true, open) && !feet.closed(true, false, two) && feet.closed(true, false, down));
  assert(!feet.closed(true, false, dead) && !feet.closed(true, false, down));     // came back after a fault: lift the foot first
  assert(!feet.closed(false, true, two) && !feet.closed(true, false, down));      // two of them stuck
  // The flaps go down slowly, one after the other, through the gap between the two windows. Then one eases back into the gap
  // in the middle of a pull: not closed, but only for that moment.
  assert(!feet.closed(false, true, open));
  bool closed = false;
  for (int k = 0; k <= 100; ++k) {
    float v[3];
    for (int j = 0; j < 3; ++j) v[j] = std::fmin(2.5f, 1 + std::fmax(0.0f, 0.02f * k - 0.1f * j));
    closed = feet.closed(true, false, v);
    assert(closed == (v[2] > 1.9f));
  }
  const float eased[3] = {2.5f, 1.7f, 2.5f}, wireless[3] = {2.5f, 0, 2.5f};
  assert(closed && !feet.closed(true, false, eased) && feet.closed(true, false, down));
  assert(!feet.closed(true, false, wireless) && !feet.closed(true, false, down));

  Turns turns(1.8f, 0.1f);
  turns.add(0.3f, 0.02f, false);
  assert(!turns.known);
  turns.set(0.9f, 0);
  assert(std::fabs(turns.add(0.1f, 0.02f, true) - 0.2f) < 1e-5f && std::fabs(turns.add(0.8f, 0.02f, true) + 0.1f) < 1e-5f);
  assert(std::fabs(turns.add(NAN, 0.02f, true) + 0.1f) < 1e-5f && std::fabs(turns.add(0.9f, 0.02f, true)) < 1e-5f && turns.known);
  // Gaps while the lift goes down at 11 mm/s on an 8 mm lead. Up to a quarter of a second the count is right; from 0.38 s on it
  // would be a whole turn off. A gap while the lift rests, for example behind the red button, does no harm however long it is.
  for (float gap : {0.1f, 0.2f, 0.3f, 0.38f, 0.5f, 1.0f, 60.0f}) {
    for (bool moves : {true, false}) {
      Turns lift(1.8f, 0.1f, true);
      lift.set(0.2f, 0);
      double real = 0;
      float count = 0;
      const float dt = 0.02f;
      for (float t = 0; t < gap + 1; t += dt) {
        const bool moving = moves || t < 0.4f;
        if (moving) real += 11.0 / 8 * dt;
        const bool silent = 0.5f < t && t < 0.5f + gap;
        count = lift.add(silent ? NAN : static_cast<float>(std::fmod(0.2 + real, 1.0)), dt, moving);
        assert(!silent || !moves || t < 0.5f + 0.28f || !lift.known);   // it says so at once, not only with the next answer
      }
      assert(lift.known == (!moves || gap < 0.25f) && (!lift.known || std::fabs(count - real) < 1e-3));
    }
  }
  // The sensor at the top finds a count that is a whole turn off, either way, and accepts any place to switch from 1 to 3 mm.
  for (float off : {-1.0f, 0.0f, 1.0f}) {
    for (float sees_at : {0.13f, 0.35f}) {
      Turns lift(1.8f, 0.1f, true);
      lift.set(0, 5 + off);         // really five turns below the top
      for (float real = 5; real >= -0.01f; real -= 0.05f) {
        lift.add(real - std::floor(real), 0.02f, true);
        lift.check_top(real < sees_at);
        if (off < 0 && real < 0.95f) break;         // the lift stops where it believes the top to be
      }
      assert(lift.known == (off == 0));
    }
  }
  // Somebody turns the shaft while the supply is off: the first answer afterwards is too far off, and the count is lost. A little
  // is allowed, because a servo runs out and the soil springs back. At the top there is one way only, so a longer way counts as down.
  for (float by : {-0.45f, -0.3f, -0.12f, -0.08f, 0.0f, 0.08f, 0.12f, 0.3f, 0.45f}) {
    for (float from : {0.0f, 6.3f}) {
      Turns lift(1.8f, 0.1f, true);
      lift.set(0.25f, from);
      lift.add(0.25f, 0.02f, false);
      for (int k = 0; k < 500; ++k) lift.add(NAN, 0.02f, false);            // ten seconds behind the red button
      lift.add(0.25f + by - std::floor(0.25f + by), 0.02f, false);
      assert(lift.known == (from == 0 || std::fabs(by) < 0.1f));
      if (lift.known) assert(std::fabs(lift.turns() - from - by - (from == 0 && by < -0.1f)) < 1e-5f);
    }
  }
  // The screw's servo is slower, so its count bears a longer gap. The old limit of 0.25 s for both cost it its place for nothing.
  for (float gap : {0.2f, 0.4f, 0.5f, 0.6f}) {
    Turns screw(1.0f, 0.25f);
    screw.set(0.0f, 0);
    float real = 0;
    for (float t = 0; t < 1; t += 0.02f) {
      real += 0.02f;
      screw.add(t < gap ? NAN : real - std::floor(real), 0.02f, true);
    }
    assert(screw.known == (gap < 0.45f) && (!screw.known || std::fabs(screw.turns() - real) < 1e-4f));
  }
  // Counting the screw anew at its place of rest: the servo turns 1.5 times per turn, so it shows one of two angles there.
  for (int times = 0; times < 4; ++times) {
    for (float off : {-0.1f, 0.0f, 0.1f}) {
      const float angle = 1.5f * (times + off) - std::floor(1.5f * (times + off));
      assert(std::fabs(std::remainder(std::remainder(angle, 0.5f) / 1.5f - off, 1.0f)) < 1e-5f);
    }
  }
  Turns nudged(1.8f, 0.1f);         // in the dark the old count must not be judged by a new look at the sensor
  nudged.set(0, 0);
  nudged.add(NAN, 60, false);
  nudged.check_top(false);
  assert(nudged.known);

  Watchdog dog;
  int ups = 0;
  for (int k = 0; k < 50; ++k) ups += dog.pin(true);
  assert(ups == 25 && !dog.pin(false) && !dog.pin(false) && dog.pin(true));
}
"""
COUNTER = """
#include <cstdio>
#include <cstdlib>
#include "interlocks.h"
using namespace dentist;
static float f() { char w[64]; if (std::scanf("%63s", w) != 1) std::exit(0); return std::strtof(w, nullptr); }
int main() {
  Turns lift(1.8f, 0.1f, true), screw(1.0f, 0.25f);
  for (;;) {
    for (Turns* t : {&lift, &screw}) {
      const float set = f(), angle = f(), dt = f(), moves = f(), top = f();
      if (set >= 0) t->set(angle, set);
      t->add(angle, dt, moves != 0);
      if (t == &lift) t->check_top(top != 0);
      std::printf("%d %g ", t->known, t->turns());
    }
    std::printf("\\n");
  }
}
"""
needs_compiler = pytest.mark.skipif(not shutil.which("g++"), reason="needs a C++ compiler")


def build(folder, source):
    (folder / "main.cpp").write_text(source)
    subprocess.run(["g++", "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror", "-I", str(ROBOT / "firmware"), "main.cpp", "-o", "main"],
                   cwd=folder, check=True)
    return str(folder / "main")


@needs_compiler
def test_feelers_and_turn_counter(tmp_path):
    subprocess.run([build(tmp_path, PARTS)], check=True)


@needs_compiler
def test_both_count_the_turns_alike(tmp_path):
    """Turns exists twice as well: the simulated robots count with the Python one. One random life of a lift and a screw, with gaps in
    the servos' answers and with somebody who turns the shafts by hand in the dark."""
    program, rng, dt = build(tmp_path, COUNTER.replace("<cstdio>", "<cstdio>\n#include <initializer_list>", 1)), random.Random(5), 0.02
    rows, wants, lost = [], [], [0, 0]
    counters, real, speed, silent = (Turns(*CFG.count_lift), Turns(*CFG.count_screw)), [0.0, 0.0], [0.0, 0.0], 0.0
    for k in range(40000):
        silent -= dt
        if silent < -1 and rng.random() < 0.01:
            silent, hand = rng.choice((0.1, 0.2, 0.3, 0.5, 2.0)), rng.random() < 0.3
            real = [max(0.0, r + rng.uniform(-0.6, 0.6)) if hand else r for r in real]
        row, want = [], []
        for j, t in enumerate(counters):
            if rng.random() < 0.02:
                speed[j] = rng.choice((-1, 0, 0, 1)) * (1.4, 1.0)[j]
            moves = speed[j] != 0
            real[j] = max(0.0, real[j] + speed[j] * dt)
            angle = math.nan if silent > 0 else round(real[j] % 1.0, 4) % 1.0
            set_to = real[j] if silent <= 0 and not t.known and rng.random() < 0.02 else -1.0
            top = real[j] < 0.2
            if set_to >= 0:
                t.set(angle, set_to)
            before = t.known
            t.add(angle, dt, moves)
            if not j:
                t.check_top(top)
            lost[j] += before and not t.known
            row += [set_to, angle, dt, int(moves), int(top)]
            want += [float(t.known), t.total]
        rows.append(row), wants.append(want)
    out = subprocess.run([program], input="\n".join(" ".join(map(str, r)) for r in rows), capture_output=True, text=True, check=True).stdout.splitlines()
    assert len(out) == len(wants) and min(lost) > 20
    for k, (line, want) in enumerate(zip(out, wants)):
        assert [float(v) for v in line.split()] == pytest.approx(want, abs=2e-3), k


def pump(w, diode, pulses=200, stays=None):
    """The watchdog's charge pump, computed from edge to edge: lowest and highest gate voltage in the steady state. stays: the pin
    stops high or low at the end; then the seconds until the gate is below each of the voltages given."""
    c, store, r, gate, node = w["coupling_uf"], w["storage_uf"], w["drain_kohm"] / 1000, 0.0, 0.0      # uF and MOhm: seconds
    half, seen = 1 / w["loop_hz"], []
    for _ in range(pulses):
        node = min(node, 0.0) + w["pin_volts"] - diode                      # up: the capacitor's far side starts a diode below ground
        if node > gate + diode:
            gate += c / (c + store) * (node - diode - gate)
        high = gate
        gate *= math.exp(-half / (r * (c + store)))                         # both feed the resistor
        low = gate * math.exp(-half / (r * store))                          # down: the storage alone
        seen, gate, node, high_end = [low, high], low, 0.0, gate
    if stays is None:
        return seen
    pin, volts = stays
    return [r * ((c + store) if pin else store) * math.log((high if pin else high_end) / v) for v in volts]


def test_the_watchdog_pump_holds_the_gate_and_lets_go():
    """While the loop runs, the small transistor has to conduct all the time; the supply has to be off soon after the program
    hangs, and really off before it may come on again. 0.2 and 0.3 V: a Schottky diode, warm and cold."""
    w = PARAMS["watchdog"]
    low, high = pump(w, 0.2)
    assert low == pytest.approx(1.89, abs=0.02) and high == pytest.approx(2.21, abs=0.02) and low > w["gate_volts"]
    assert pump(w, 0.3)[0] > w["gate_volts"] - 0.05
    assert pump(w, 0.2, stays=(True, (0.8, 0.4))) == pytest.approx([0.33, 0.55], abs=0.01)
    assert pump(w, 0.2, stays=(False, (0.8, 0.4))) == pytest.approx([0.21, 0.36], abs=0.01) and CFG.rest > 0.4
    assert pump(w | dict(coupling_uf=0.1, storage_uf=1.0), 0.2)[1] < 0.8    # the parts first listed: the motors would never run


@needs_compiler
def test_both_give_the_same_answer(tmp_path):
    """One long random life, with stops, starts and power cuts. The servos answer only while they have a supply."""
    program, rng = build(tmp_path, MAIN), random.Random(3)

    def pick(*v):
        return rng.choice(v)

    def bad(*v):
        return pick(*v) if rng.random() > 0.0005 else pick(math.nan, math.nan, math.inf, -math.inf)

    def rare(p=0.002):                      # troubles, but none while it waits
        return idle <= 0 and rng.random() < p
    rows, wants, locks, button = [], [], Interlocks(CFG), Button(CFG)
    t, lit, dark, answer, contact, left, power, idle, announced = 0.0, 0.0, 9.0, 0.1, False, 1.0, False, 0.0, 0
    limp = flash = False
    for k in range(90000):
        cut = rare(0.0005)
        dt = 0.0 if cut or not k else rng.uniform(0.01, 0.2)
        t, left = t + dt, left - dt
        lit, answer = (lit + dt, answer) if power else (0.0, 9.0 if rng.random() < 0.05 else 0.1)
        dark = 0.05 if lit >= answer else dark + dt
        if left < 0:
            contact, left = not contact, pick(0.1, 0.7, 1.1) if contact else pick(0.1, 0.4, 0.4, 0.8, 4.0)
        s = Senses(t=t, age=bad(0.1, 0.25, 0.5, 3.0, -1.0) if rare() else 0.05, servo_age=bad(0.25, 0.4, 3.0, -1.0) if rare() else dark, speed=bad(0.0, 0.0, 0.004, 0.1, -0.1),
                   tilt=bad(15.0, 15.0, 15.0, 15.0, 25.0, -5.0) if rare(0.1 if locks.latched else 0.01) else pick(2.0, 11.5), volts=bad(9.0, 11.0, 14.0) if rare() else 12.0,
                   carriage=bad(*(0.0, 0.0, 0.5, 5.0, 30.0, 45.0, 51.5, 60.0, 90.0, 125.0, 130.0) * 3, 2.9, 3.1, 10.9, 11.3, 11.45, 12.4, 12.6), paddle=bad(0.0, 9.0, 12.0, 15.9, 16.1, 17.0, 22.0, 25.0, 27.0, 44.0),
                   turns=bad(0.0, 3.5), lifted=rare(), stop_button=rare(), start_button=contact, foot_closed=rng.random() < 0.6, foot_up=rng.random() < 0.6,
                   tool="" if rare() else CFG.tool, homed=not rare(), on_dock=rng.random() < 0.3, bumper=pick("", "", "", *BUMPS))
        if dark > 0.1:
            s.speed = s.carriage = s.paddle = s.turns = math.nan
        still = rng.random() < 0.6
        w = Command(0.0 if still else bad(0.0, 0.2, -0.05, 0.05), 0.0 if still else pick(0.0, 0.0, 0.1), 0.0 if still else pick(0.0, 1.0),
                    pick(*FEET), pick(*PADDLES), bad(-10.0, 0.0, 10.0), bad(-60.0, 0.0, 20.0), bad(0.05, 0.5, 9.0), power=not rare(), flash=rare())
        idle = idle - dt if idle > 0 else 14.0 if rare() else 0.0
        if idle > 0:                                                        # it waits for a while, and then has to flash first
            w = Command(flash=idle < k % 3 * 1.6)                           # sometimes the computer announces the end itself
            s.foot_up, s.bumper = True, ""
        rest = bad(1.0, 0.1, -0.03, -0.2), bad(1.0, 0.1, -0.03, -0.1, -0.3), bad(0.0, 0.5, 2.0), bad(0.5, 0.1, 3.0, -1.0) if rare() else 0.1
        rows.append([int(cut), dt, s.age, s.servo_age, s.speed, s.tilt, s.volts, s.carriage, s.paddle, s.turns, *map(int, (s.lifted, s.stop_button, s.start_button,
                    s.foot_closed, s.foot_up, s.tool == CFG.tool, s.homed, s.on_dock)), BUMPS.index(s.bumper), w.fwd, w.left, w.turn, FEET.index(w.foot),
                    PADDLES.index(w.paddle), w.feed, w.rpm, w.torque, int(w.power), int(w.flash), *rest])
        if cut:
            locks, button = Interlocks(CFG), Button(CFG)
        s.presses = button.read(contact, dt)
        free = locks.reset(s)
        c = locks.guard(s, w, *rest)
        announced += c.flash and not w.flash and power and not limp and not flash       # it was ready, and had not moved for long
        power, limp, flash = c.power, c.limp, c.flash
        wants.append((c.fwd, c.left, c.turn, FEET.index(c.foot), PADDLES.index(c.paddle), c.feed, c.rpm, c.torque, c.lift_torque,
                      int(c.power), int(c.limp), int(c.flash), s.presses, int(free), STOPS.index(locks.latched)))
    text = "\n".join(" ".join(map(str, r)) for r in [[getattr(CFG, n) for n in LIMITS], *rows])
    out = subprocess.run([program], input=text, capture_output=True, text=True, check=True).stdout.splitlines()
    assert len(out) == len(wants)
    for row, line, want in zip(rows, out, wants):
        assert [float(v) for v in line.split()] == pytest.approx(want, rel=1e-5, abs=1e-6), row
    assert sum(w[6] != 0 for w in wants) > 1000 and sum(w[0] != 0 for w in wants) > 100 and sum(w[5] > 0 for w in wants) > 200
    assert announced > 20
    assert {w[-1] for w in wants} == set(range(len(STOPS)))                 # every kind of stop
    assert min(sum(w[k] for w in wants) for k in (9, 10, 11)) > 500 and sum(w[9] and not w[10] and not w[11] for w in wants) > 10000      # and plenty of work
