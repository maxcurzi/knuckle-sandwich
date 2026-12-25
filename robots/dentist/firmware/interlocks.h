// The interlocks for the motor controller. They say the same as autopilot/safety.py, line by line, and
// tests/test_dentist_firmware.py checks that both give the same answer. Change them together.
//
// In every turn of the main loop, fifty times a second:
//   1. Read the sensors and the button, and ask every servo for its angle. Feed Button, Feelers and Turns. A servo that does not
//      answer keeps its last values, and servo_age grows: it is the age of the oldest answer among all servos.
//   2. Call reset() if latched, then guard(), also when the computer sends nothing: then wish_age grows and everything stops.
//      What guard() returns is all the motors may ever get.
//   3. While Command.limp is set, switch every servo's torque off and send no goals: the supply has only just come on, and the
//      angles are being read. When limp ends, first send each servo its torque limit and its present angle as the goal. It
//      has forgotten both with its supply.
//   4. While Command.flash is set, flash the lamps: the robot is about to move.
//   5. Set the watchdog's pin to what Watchdog::pin(Command.power) says.
//   6. Send the computer the sensor values, Button's number of presses and `latched`. One press then clears both sides. The
//      computer's Command.power is only a wish. The supply follows it, but it latches nothing here: otherwise each side would
//      hold on to the other's stop, and no press of start could ever clear them.
//
// Where the lift and the screw are. Two counters: Turns lift(1.8f, 0.1f, true), screw(1.0f, 0.25f). The numbers are count_lift and
// count_screw in autopilot/config.py, and lift.known is Senses.homed. Senses.carriage is lift.total times 8 mm. Senses.turns is
// screw.total / 1.5, because the servo turns 1.5 times per turn of the screw.
//   Lift: when it is not known and its sensor sees it at the top, set(angle, remainder(angle - TOP, 1)), but only while Command.limp
//   is set. An error that shows in the middle of the work has to reach the computer, which has reckoned with a wrong place. TOP is
//   the servo's angle with the lift at the very top, measured once and stored. So after a loss a person winds the lift all the way
//   up, and nothing less. Before its last 12 mm the foot has to come up, by its crank: else the leaning screw meets bin and paddle.
//   Screw: at power-on it is not known either. Tell the computer whenever it is not (Senses.counted in autopilot/messages.py). If there
//   was a pull under way, it asks a person to look at the screw, to take the weed off and to turn the disc back to the tip. Then it
//   sends Command.recount, which goes past guard() straight to the counter: set(angle, REST + remainder(angle - REST, 0.5)). REST is
//   what the counter shows with the disc at the tip and its leaf in place, counted from the angle at which the leaf stands just
//   below its rib, measured once and stored. The half: after an odd number of the screw's turns the servo stands half a turn
//   further round at the same place. So this is right when the disc stands within a sixth of a turn of its place.
//
// The watchdog. Command.power works the MOSFET in the motors' supply, but no pin switches it directly. The pin toggles once per
// turn of the loop, which makes 25 pulses a second, and a small pump turns the pulses into a voltage. A program that hangs
// lets the voltage go, whether the pin stays high or low. Never toggle it from a timer: that would go on without the program.
//   pin -- 1 kOhm -- 1 uF -- middle of a BAT54S double diode (both diodes in series); its free anode goes to ground, its
//   free cathode is the output. From the output to ground: 2.2 uF, and beside it 100 kOhm. The output also goes to the gate
//   of a small N-channel transistor, source to ground, whose drain switches the MOSFET on.
// With a pin of 3.3 V the gate then stands at 1.9 to 2.2 V while the loop runs. It falls below 0.8 V 0.2 to 0.35 s after the
// last pulse, and below 0.4 V after 0.35 to 0.55 s. So take a transistor that is specified at 1.8 V at its gate; a BSS138 is
// not. The 1 kOhm only spares the pin the charging current. The values are in params.toml, [watchdog], and the test
// computes the voltages. With 100 nF in place of the 1 uF the gate gets no more than 0.7 V, and the motors never run.
//
// Still to be written around it: reading the sensors, driving the servo bus and the regulator, the radio link, and the
// loop itself. The red button cuts the motors' supply in hardware and does not depend on any of this.
#pragma once
#include <cmath>

namespace dentist {

enum class Foot { up, down, hold };
enum class Paddle { front, pack, half, out, hold };
enum class Bump { none, front, rear, left, right };
enum class Stop { none, power_on, button, lifted, tilted, flat, tool, place, sensors, servos, computer };

struct Limits {     // the values come from params.toml and autopilot/config.py; the test fills them in from there
  float tilt_off, tilt_level, volts_floor, max_age, lost, air_gap, tip_travel, depth, pitch, locked_deg, full_deg, fence_slack, turn_room, no_fix_limit;
  float still, spindle_limit, top_torque, air_torque, push_torque, raise_torque;
  float volts_top, wake, rest, flash, press_open, press_short, press_long, calm;
};

struct Senses {
  float age, servo_age;             // s; age is that of the sensors that are always on. The servos have no supply while the motors are off
  float speed, tilt;                // m/s and degrees, never negative: the speed also counts backwards and on the spot
  float volts, carriage, paddle, turns;
  bool lifted, stop_button, start_button, foot_closed, foot_up, tool_known, homed, on_dock;
  int presses;                      // from Button
  Bump bumper;
};

struct Command {
  float fwd = 0, left = 0, turn = 0;
  Foot foot = Foot::up;
  Paddle paddle = Paddle::pack;
  float feed = 0, rpm = 0, torque = 0, lift_torque = 0;
  bool power = true, limp = false, flash = false;
  bool recount = false;             // from the computer to the screw's counter, see above
  bool drives() const { return fwd != 0 || left != 0 || turn != 0; }
};

// The green start button. A damp wire, a flicker or a short must not start the robot, so a press counts only when the contact
// was open for a while, then closed without a break for 0.2 to 3 s, and has been let go.
class Button {
 public:
  explicit Button(const Limits& limits) : lim(limits) {}
  int presses = 0;                  // since power-on
  int read(bool contact, float dt) {
    if (contact) {
      shut += dt;
      return presses;
    }
    if (shut != 0) {                // just let go
      if (open >= lim.press_open && lim.press_short <= shut && shut <= lim.press_long) ++presses;
      open = shut = 0;
    }
    open += dt;
    return presses;
  }

 private:
  Limits lim;
  float open = 0, shut = 0;         // s in this state
};

class Interlocks {
 public:
  explicit Interlocks(const Limits& limits) : lim(limits) {}
  Stop latched = Stop::power_on;    // only a person may clear it

  // The first reason stays, but for one: a controller that has lost its power knows nothing any more, and wants the dock.
  void latch(Stop why) {
    if (latched == Stop::none || why == Stop::power_on) latched = why;
    armed = false;
    warn = 0;
  }

  // Call this in every turn while latched. A person presses start: the whole press must come after the stop.
  bool reset(const Senses& s) {
    const bool pressed = 0 <= presses && presses < s.presses;
    presses = s.presses;
    if (latched != Stop::none && pressed && armed && !s.stop_button && !s.lifted && 0 <= s.tilt && s.tilt < lim.tilt_level &&
        s.tool_known && (s.on_dock || latched != Stop::power_on)) {
      latched = Stop::none;
      warn = lim.flash;
    }
    armed = armed || !s.start_button;
    return latched == Stop::none;
  }

  // dt: seconds since the last call. wish_age: seconds since the computer sent the wish.
  // Comparisons are written so that a reading that is not a number, or impossible, counts as bad. Build without -ffast-math.
  Command guard(const Senses& s, const Command& wish, float room, float room_ahead, float unfixed, float wish_age, float dt) {
    Command c = wish;
    c.lift_torque = lim.push_torque;
    c.power = true;
    c.limp = false;
    if (!(dt > 0)) dt = 0;
    if (s.stop_button) latch(Stop::button);
    if (s.lifted) latch(Stop::lifted);
    if (!(0 <= s.tilt && s.tilt <= lim.tilt_off)) latch(Stop::tilted);
    if (!(s.volts >= lim.volts_floor)) latch(Stop::flat);
    if (!s.tool_known) latch(Stop::tool);
    if (!(0 <= s.age && s.age <= lim.lost && s.volts <= lim.volts_top)) latch(Stop::sensors);
    if (!(0 <= wish_age && wish_age <= lim.lost)) latch(Stop::computer);    // it may come back any time later
    const bool power = supply(s, wish.power, dt);
    const bool at_top = s.carriage < 1.0f;
    proven = awake && (proven || at_top);
    const bool clear = wish_age <= lim.max_age && good(wish.fwd) && good(wish.left) && good(wish.turn) && good(wish.feed) &&
                       good(wish.rpm) && good(wish.torque) && good(room) && good(room_ahead) && good(unfixed);
    // When nothing has moved for a while, nobody expects it to: the lamps flash first, whatever the reason was. The flashing that
    // the computer has asked for counts, so that the two do not flash one after the other.
    quiet += dt;
    if (awake && clear && warn <= 0 && quiet > lim.calm && moves(s, wish)) warn = lim.flash - shown;
    const bool free = awake && warn <= 0;
    if (!free || !clear) {
      Command off;
      off.foot = Foot::hold;
      off.paddle = Paddle::hold;
      off.power = power;
      off.limp = !awake;
      off.flash = warn > 0;
      if (off.flash && awake) {
        warn -= dt;
        if (!(warn > 0)) quiet = 0;
      }
      shown = off.flash && awake ? shown + dt : 0;
      return off;
    }
    const bool untouched = s.bumper == Bump::none;
    const float tip_depth = s.carriage - lim.air_gap;
    const bool door_locked = s.paddle < lim.locked_deg - 2;
    const bool level = s.tilt < lim.tilt_level && untouched;

    // Driving
    if (c.drives()) {
      const bool cut = !at_top || !s.foot_up || !door_locked || (!untouched && !backs_away(s.bumper, c)) ||
                       (room_ahead < -lim.fence_slack && room_ahead < room) || (c.turn != 0 && room < lim.turn_room) ||
                       (unfixed >= lim.no_fix_limit && (c.fwd != 0 || c.left != 0));
      if (cut) c.fwd = c.left = c.turn = 0;
    }
    const bool still = !c.drives() && std::fabs(s.speed) < lim.still;

    // Foot and paddle. While the screw leans over the bin, the foot must stay up, or the screw would run into the paddle. Nor may the paddle
    // swing back into the leaning screw.
    const bool upright = s.carriage >= lim.tip_travel - 0.1f;
    if (!still && c.foot == Foot::down) c.foot = Foot::up;
    if (c.foot == Foot::down && !(level && upright)) c.foot = Foot::hold;
    if (((c.paddle == Paddle::half || c.paddle == Paddle::out) && !(still && at_top && s.foot_up && untouched)) ||
        (c.paddle == Paddle::front && !at_top) || (1 < s.carriage && s.carriage < 7 && s.paddle < 12))
      c.paddle = Paddle::hold;
    if (c.foot == Foot::up && !at_top && tip_depth > -1) c.foot = Foot::hold;

    // Carriage. The screw tips upright, and back, only while the foot is up and the paddle at the back; further down only onto the closed foot.
    const bool tips = s.foot_up && s.carriage < lim.tip_travel + 1;
    if (c.feed > 0 && !(still && level && lim.full_deg - 2 < s.paddle && door_locked &&
                        (tips || (s.foot_closed && upright && tip_depth < lim.depth + 3))))
      c.feed = 0;
    if (c.feed < 0 && s.carriage <= lim.tip_travel + 1 && !(s.foot_up && (s.carriage <= 3 || s.paddle > lim.full_deg - 2))) c.feed = 0;
    if (proven && s.foot_closed && untouched && tip_depth > (c.feed < 0 ? 0.0f : lim.pitch - 1)) c.lift_torque = lim.raise_torque;

    // Screw
    if (c.rpm != 0) {
      const bool in_ground = still && s.foot_closed && tip_depth > -15 && (s.tilt < lim.tilt_level || tip_depth > 0);
      const bool over_bin = at_top && still && s.paddle < 10;
      if (!untouched || !(in_ground || over_bin)) {
        c.rpm = c.torque = 0;
      } else {
        const float most = tip_depth > -2 && in_ground ? lim.spindle_limit
                           : over_bin && c.rpm < 0     ? lim.top_torque
                                                       : lim.air_torque;
        if (c.torque > most) c.torque = most;
      }
    }
    if (c.fwd != 0 && untouched) way = c.fwd > 0 ? 1 : -1;
    if (moves(s, c)) quiet = 0;
    shown = c.flash ? shown + dt : 0;
    return c;
  }

 private:
  Limits lim;
  bool armed = false;               // the start button has been seen released since the stop
  int presses = -1;                 // of start, at the last look; -1: not looked yet
  bool closed = false;              // the motors' supply is on
  bool awake = false;               // and all servos have answered since then
  float timer = 0;                  // s since the supply was last switched, either way
  float warn = 0;                   // s the lamps still have to flash before anything may move
  float quiet = 0, shown = 0;       // s since something last moved, or was announced; s the lamps have been flashing without a break
  int way = 1;                      // 1: it last drove forwards, -1: backwards. Kept while somebody touches it
  bool proven = false;              // the lift has been at its top since the supply last came on. Until then it gets no full
                                    // strength: a person may have wound it by hand, and Turns does not notice every time
  static bool good(float v) { return std::isfinite(v); }

  // Is the motors' supply on? The servos hang behind it, so they are silent while it is off, and their age and the lift's place
  // are judged only while it is on. Whenever it comes on, every servo stays limp until all of them have answered; no answer in
  // time, and a person has to look. A servo keeps its last speed when its data line goes quiet. So the supply goes off then,
  // long enough to be really off, and comes on again for a new try.
  bool supply(const Senses& s, bool wanted, float dt) {
    const bool answers = s.servo_age >= 0 && good(s.speed) && good(s.carriage) && good(s.paddle) && good(s.turns);
    bool on = true;
    timer += dt;
    if (latched != Stop::none || !wanted || !(s.age <= lim.max_age)) {
      on = false;
    } else if (!closed) {
      on = timer >= lim.rest;
    } else if (awake) {
      on = answers && s.servo_age <= lim.max_age;
    } else if (answers && s.servo_age < timer) {      // younger than the supply, so these are new answers
      awake = true;
    } else {
      on = timer <= lim.wake;
      if (!on) latch(Stop::servos);
    }
    if (on && awake && !s.homed) {
      latch(Stop::place);
      on = false;
    }
    if (on != closed) {
      closed = on;
      awake = false;
      timer = 0;
    }
    return on;
  }

  // Does this command set something in motion? The paddle that presses gently against the weeds does not count.
  static bool moves(const Senses& s, const Command& c) {
    return c.drives() || c.feed != 0 || c.rpm != 0 || (c.foot == Foot::down && s.foot_up) || (c.foot == Foot::up && !s.foot_up) ||
           c.paddle == Paddle::front || c.paddle == Paddle::half || c.paddle == Paddle::out;
  }

  // Touched at the front: only slowly backwards. At the rear: slowly ahead. At a side: slowly back the way it came, so ahead after
  // it went backwards. Nothing looks to the rear, and it once went on into what it had met there.
  bool backs_away(Bump side, const Command& c) const {
    const bool slow = std::fabs(c.fwd) <= 0.06f && c.left == 0 && c.turn == 0;
    return slow && (side == Bump::rear ? c.fwd > 0 : side == Bump::front ? c.fwd < 0 : c.fwd * way < 0);
  }
};

// The level of the watchdog's pin, once per turn: it toggles while the motors may have their supply, and stays low otherwise.
class Watchdog {
 public:
  bool pin(bool power) { return level = power && !level; }

 private:
  bool level = false;
};

// The three feelers in the foot ring, each a Hall sensor and a magnet. A pressed flap must read the higher voltage; turn the
// magnets round if it does not. A pressed one must read inside a window: a sensor that lost its supply or its wire reads the
// lowest or the highest value and counts as not pressed. And each one must have been seen open since the foot last came up, so
// one that sticks, or a tuft of grass that holds it, never counts as ground. A flap on its way, between the two windows, is
// only not pressed yet: it does not have to come up again first.
class Feelers {
 public:
  Feelers(float open_from, float open_to, float pressed_from, float pressed_to)
      : o0(open_from), o1(open_to), p0(pressed_from), p1(pressed_to) {}
  bool closed(bool crank_down, bool crank_up, const float (&volts)[3]) {
    bool all = crank_down;
    for (int k = 0; k < 3; ++k) {
      const bool pressed = p0 < volts[k] && volts[k] < p1, open = o0 < volts[k] && volts[k] < o1;
      if (!(o0 < volts[k] && volts[k] < p1)) fresh[k] = false;
      if (crank_up) fresh[k] = open;
      all = all && pressed && fresh[k];
    }
    return all;
  }

 private:
  float o0, o1, p0, p1;
  bool fresh[3] = {false, false, false};
};

// Turns of a servo's shaft, counted by the controller from the servo's own angle (0 to 1 turn). The controller stays on when
// the red button cuts the motors, so the count is still right afterwards, as long as nobody turned the shaft. When the
// controller itself has lost power, `known` is false until set() is called. How to use the two counters is written at the top.
class Turns {
 public:
  // rate: turns a second it makes at most; the lift 1.8, the screw's servo 1.0 (it is never told to turn faster).
  // play: turns it may move by itself without a supply, because a servo runs out and the soil springs back. Guess.
  // ends: at 0 it stands against an end and can only have gone down from there, like the lift at its top.
  Turns(float turns_per_s, float may_move, bool has_end = false) : rate(turns_per_s), play(may_move), ends(has_end) {}
  bool known = false;
  void set(float angle, float turns) { last = angle; total = turns; blind = 0; known = heard = true; }

  // Call this in every turn of the loop; angle: not a number when the servo did not answer. dt: seconds since the last turn.
  // moves: in the last turn guard() left the supply on and gave this servo a speed. The way round between two answers is taken as
  // the shorter one. So after more than 0.45 turns without an answer, a quarter of a second for the lift, the count may be a
  // whole turn off, 8 mm, and is not known any more. Nor is it when the first answer after a silence is further off than the servo
  // can have gone by itself: then somebody has turned the shaft in the dark. Windings of nearly whole turns pass unnoticed. They
  // show when the lift comes up to its sensor, and until then guard() does not give it its full strength.
  float add(float angle, float dt, bool moves) {
    if (moves) blind += dt;
    if (!(rate * blind <= 0.45f)) known = false;
    const bool back = !heard;
    heard = std::isfinite(angle);
    if (!heard) return total;
    if (known) {
      float way = std::remainder(angle - last, 1.0f);
      if (back && ends && total < 0.1f) {
        if (way < -play) way += 1;
      } else if (back && std::fabs(way) > play + rate * blind) {
        known = false;
      }
      total += way;
    }
    last = angle;
    blind = 0;
    return total;
  }

  // For the lift, after add(): compare with the sensor at the top. It must switch somewhere between 1 and 3 mm below the top.
  // The count can only be wrong by whole turns, so this finds every error the next time the lift comes up. And guard() never takes
  // the lift for up, which means less than 1 mm to go, when the sensor does not see it there.
  void check_top(bool sensed) {
    if (heard && (sensed ? std::fabs(total) > 0.375f : std::fabs(total) < 0.125f)) known = false;
  }
  float turns() const { return total; }

 private:
  float rate, play;
  bool ends, heard = false;
  float last = 0, total = 0, blind = 0;
};

}  // namespace dentist
