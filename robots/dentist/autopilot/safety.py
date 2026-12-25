"""Interlocks: the last gate between what the autopilot asks for and what the motors get.

They hold for every state of the autopilot, right or wrong. On the robot this part belongs on the motor
controller, which keeps working when the computer does not; ../firmware/interlocks.h says the same in C++. The computer
runs them as well, so that it knows why it is being held back. The red button cuts the motors' supply in hardware, too.

The controller sends the computer its reason for a stop and the number of presses of start. It gets back a Command. Its field
"power" is a wish: the controller opens the supply when the computer calls for help, but does not latch because of it.
Otherwise each of the two would wait for the other, and no press of start could ever clear them.
"""
from math import isfinite, remainder

from .messages import Command


class Button:
    """The green start button. A damp wire, a flicker or a short must not start the robot, so a press counts only when the
    contact was open for a while, then closed without a break for 0.2 to 3 s, and has been let go. The controller reads it."""

    def __init__(self, cfg):
        self.cfg, self.presses, self.open, self.shut = cfg, 0, 0.0, 0.0     # the last two: s in this state

    def read(self, contact, dt):
        """Call this in every turn; dt: seconds since the last one. Returns the number of presses since power-on."""
        if contact:
            self.shut += dt
            return self.presses
        if self.shut:                   # just let go
            c = self.cfg
            self.presses += self.open >= c.press_open and c.press_short <= self.shut <= c.press_long
            self.open = self.shut = 0.0
        self.open += dt
        return self.presses


class Turns:
    """Turns of a servo's shaft, counted by the controller from the servo's own angle (0 to 1 turn), one counter for the lift and one
    for the screw. Nothing here uses it; the tests' robot does, so that it knows no more than the real one can."""

    def __init__(self, rate, play, ends=False):
        """rate: turns a second it makes at most. play: turns it may move by itself without a supply. ends: at 0 it stands against an
        end and can only have gone down from there, like the lift at its top."""
        self.rate, self.play, self.ends = rate, play, ends
        self.known, self.total, self.last, self.blind, self.heard = False, 0.0, 0.0, 0.0, False

    def set(self, angle, turns):
        self.last, self.total, self.blind, self.known, self.heard = angle, turns, 0.0, True, True

    def add(self, angle, dt, moves):
        """Call this in every turn of the loop. angle: not a number when the servo did not answer. moves: the servo had a supply and a
        speed since the last turn. Between two answers the way round is taken as the shorter one, so after more than 0.45 turns
        without an answer the count is not known any more. Nor is it when somebody has turned the shaft in the dark."""
        if moves:
            self.blind += dt
        if not self.rate * self.blind <= 0.45:
            self.known = False
        back, self.heard = not self.heard, isfinite(angle)
        if not self.heard:
            return self.total
        if self.known:
            way = remainder(angle - self.last, 1.0)
            if back and self.ends and self.total < 0.1:
                way += way < -self.play
            elif back and abs(way) > self.play + self.rate * self.blind:
                self.known = False
            self.total += way
        self.last, self.blind = angle, 0.0
        return self.total

    def check_top(self, sensed):
        """For the lift, after add(): a count that is whole turns off shows when the sensor at the top switches, 1 to 3 mm below the
        top. So guard() never takes the lift for up, which means less than 1 mm to go, when the sensor does not see it there."""
        if self.heard and (abs(self.total) > 0.375 if sensed else abs(self.total) < 0.125):
            self.known = False


class Interlocks:
    def __init__(self, cfg):
        self.cfg = cfg
        self.latched = "power-on"       # reason for a stop that only a person may clear; nothing moves by itself after power-on
        self.armed = False              # the start button has been seen released since the stop
        self.presses = -1               # of start, at the last look; -1: not looked yet
        self.blocked = []               # reasons why parts of the last command were cut
        self.closed = False             # the motors' supply is on
        self.awake = False              # and all servos have answered since then
        self.timer = 0.0                # s since the supply was last switched, either way
        self.warn = 0.0                 # s the lamps still have to flash before anything may move
        self.quiet = self.shown = 0.0   # s since something last moved, or was announced; s the lamps have been flashing without a break
        self.way = 1                    # 1: it last drove forwards, -1: backwards. Kept while somebody touches it
        self.proven = False             # the lift has been at its top since the supply last came on
        self.free = False               # nothing of the above held up the last command as a whole
        self.t = None

    def latch(self, reason):
        """The first reason stays, but for one: a controller that has lost its power knows nothing any more, and wants the dock."""
        self.latched, self.armed, self.warn = reason if reason == "power-on" else self.latched or reason, False, 0.0

    def reset(self, s):
        """Call this in every step while stopped. A person presses start: the whole press must come after the stop. Allowed only
        flat on the ground, with the red button out, and after power-on only on the dock, because nothing else tells the robot
        which way it faces. Then the servos wake up, and the lamps flash before anything moves."""
        new, self.presses = 0 <= self.presses < s.presses, s.presses
        if (self.latched and new and self.armed and not s.controller and not s.stop_button and not s.lifted
                and 0 <= s.tilt < self.cfg.tilt_level and s.tool == self.cfg.tool and (s.on_dock or self.latched != "power-on")):
            self.latched, self.warn = "", self.cfg.flash
        self.armed = self.armed or not s.start_button
        return not self.latched

    def guard(self, s, wish, room=1.0, room_ahead=1.0, unfixed=0.0, wish_age=0.0):
        """Return a safe version of the wish. room: metres to the nearest limit now; room_ahead: a moment later.
        wish_age: seconds since the computer sent this wish. The caller on the motor controller must fill it in and
        keep calling when nothing new arrives; otherwise a crashed computer leaves the last command running.
        The comparisons are written so that a reading that is not a number, or impossible, counts as bad."""
        cfg, no = self.cfg, []
        c = Command(wish.fwd, wish.left, wish.turn, wish.foot, wish.paddle, wish.feed, wish.rpm, wish.torque, cfg.push_torque, flash=wish.flash)
        self.blocked = no
        dt, self.t = 0.0 if self.t is None else max(0.0, s.t - self.t), s.t

        if s.stop_button:
            self.latch("stop button")
        if s.lifted:
            self.latch("lifted")
        if not 0 <= s.tilt <= cfg.tilt_off:
            self.latch("tilted")
        if not s.volts >= cfg.volts_floor:
            self.latch("battery flat")
        if s.tool != cfg.tool:
            self.latch("unknown tool")
        if not (0 <= s.age <= cfg.lost and s.volts <= cfg.volts_top):
            self.latch("sensors lost")
        if not 0 <= wish_age <= cfg.lost:   # it may come back any time later, perhaps with a hand under the robot
            self.latch("computer silent")
        power = self._supply(s, wish.power, dt)
        at_top = s.carriage < 1.0
        self.proven = self.awake and (self.proven or at_top)
        clear = wish_age <= cfg.max_age and all(map(isfinite, (wish.fwd, wish.left, wish.turn, wish.feed, wish.rpm, wish.torque,
                                                               room, room_ahead, unfixed)))
        # When nothing has moved for a while, nobody expects it to: the lamps flash first, whatever the reason was. The flashing
        # that the computer has asked for counts, so that the two do not flash one after the other.
        self.quiet += dt
        if self.awake and clear and self.warn <= 0 and self.quiet > cfg.calm and self._moves(s, wish):
            self.warn = cfg.flash - self.shown
        self.free = self.awake and self.warn <= 0
        if not self.free or not clear:
            no.append(self.latched or ("no commands" if self.free else "lamps flash" if self.awake else "servos waking" if power else "supply off"))
            flash = self.warn > 0
            if flash and self.awake:
                self.warn -= dt
                self.quiet = self.quiet if self.warn > 0 else 0.0
            self.shown = self.shown + dt if flash and self.awake else 0.0
            return Command(foot="hold", paddle="hold", power=power, limp=not self.awake, flash=flash)

        tip_depth = s.carriage - cfg.air_gap
        door_locked = s.paddle < cfg.locked_deg - 2
        level = s.tilt < cfg.tilt_level and not s.bumper

        # Driving: only with the screw at the top, the foot up and the back door locked.
        if c.drives:
            why = ("screw not at the top" if not at_top else "foot not up" if not s.foot_up else
                   "back door open" if not door_locked else
                   "bumper" if s.bumper and not self._backs_away(s.bumper, c) else
                   "edge of the map" if room_ahead < -cfg.fence_slack and room_ahead < room else
                   "no room to turn" if c.turn and room < cfg.turn_room else
                   "no position fix" if unfixed >= cfg.no_fix_limit and (c.fwd or c.left) else "")
            if why:
                no.append(why)
                c.fwd = c.left = c.turn = 0.0
        still = not c.drives and abs(s.speed) < cfg.still

        # Foot: never down while driving, and with its sharp fins no further down once somebody touches the robot. Nor while the screw
        # leans over the bin: it goes down with the foot, and would run into the paddle.
        # Paddle: it may leave its place against the weeds only while the screw is tipped back, and open the back door only
        # while the robot stands still with its foot up and nobody touches it.
        if not still and c.foot == "down":
            c.foot = "up"
        upright = s.carriage >= cfg.tip_travel - 0.1
        if c.foot == "down" and not (level and upright):
            c.foot = "hold"
        if c.paddle in ("half", "out") and not (still and at_top and s.foot_up and not s.bumper) or c.paddle == "front" and not at_top:
            c.paddle = "hold"
        if 1 < s.carriage < 7 and s.paddle < 12:
            c.paddle = "hold"           # on its way back it would run into the leaning screw
        if c.foot == "up" and not at_top and tip_depth > -1.0:
            c.foot = "hold"             # do not drag the coil sideways or lift the robot by it

        # Carriage: down only onto a closed foot, level, untouched, with the paddle back against the weeds, and not too deep. The one
        # exception is the first bit, in which the screw tips upright. That needs the foot up, and the tip stays some 40 mm above the
        # foot's ring. The same on the way back: the screw may lean over the bin only while the foot is up and the paddle at the back. The
        # millimetres are counted in cad/: with the foot down and the lift 0.2 mm too high, the disc already meets the bin.
        tips = s.foot_up and s.carriage < cfg.tip_travel + 1
        if c.feed > 0 and not (still and level and cfg.full_deg - 2 < s.paddle and door_locked
                               and (tips or s.foot_closed and upright and tip_depth < cfg.depth + 3)):
            no.append("no way down")
            c.feed = 0.0
        if c.feed < 0 and s.carriage <= cfg.tip_travel + 1 and not (s.foot_up and (s.carriage <= 3 or s.paddle > cfg.full_deg - 2)):
            no.append("paddle in the way" if s.foot_up else "foot not up")
            c.feed = 0.0

        # The lift is strong enough to crush a finger. It gets its full strength only where no finger can be: with the foot
        # pressed on the ground and the tip in the soil, a whole turn deep before it may push. Everywhere else it is gentle. The same
        # after the supply was off, until the lift has been at its top: a person may have wound it by hand, and the count of its
        # turns does not notice every time.
        if self.proven and s.foot_closed and not s.bumper and tip_depth > (0.0 if c.feed < 0 else cfg.pitch - 1):
            c.lift_torque = cfg.raise_torque

        # Screw: with the tip on its way to or from the ground, or at the top over the bin: backwards to push the weed
        # off, forwards only gently, to rock sticky soil loose.
        if c.rpm:
            # Starting needs a level body; a coil that is already in the ground may still back out up to the tilt limit.
            in_ground = still and s.foot_closed and tip_depth > -15 and (s.tilt < cfg.tilt_level or tip_depth > 0)
            over_bin = at_top and still and s.paddle < 10
            why = ("bumper" if s.bumper else "" if in_ground or over_bin else
                   "wheels moving" if not still else "neither at the ground nor over the bin")
            if why:
                no.append("screw: " + why)
                c.rpm = c.torque = 0.0
            else:
                limit = cfg.spindle_limit if tip_depth > -2 and in_ground else cfg.top_torque if over_bin and c.rpm < 0 else cfg.air_torque
                c.torque = min(c.torque, limit)
        if c.fwd and not s.bumper:
            self.way = 1 if c.fwd > 0 else -1
        self.quiet = 0.0 if self._moves(s, c) else self.quiet
        self.shown = self.shown + dt if c.flash else 0.0
        return c

    @staticmethod
    def _moves(s, c):
        """Does this command set something in motion? The paddle that presses gently against the weeds does not count."""
        return bool(c.drives or c.feed or c.rpm or (s.foot_up if c.foot == "down" else c.foot == "up" and not s.foot_up)
                    or c.paddle in ("front", "half", "out"))

    def _supply(self, s, wanted, dt):
        """Is the motors' supply on? The servos hang behind it, so they are silent while it is off, and their age and the lift's
        place are judged only while it is on. Whenever it comes on, every servo stays limp until all of them have answered;
        no answer in time, and a person has to look. A servo keeps its last speed when its data line goes quiet. So the supply
        goes off then, long enough to be really off, and comes on again for a new try."""
        cfg = self.cfg
        answers = s.servo_age >= 0 and all(map(isfinite, (s.speed, s.carriage, s.paddle, s.turns)))
        self.timer += dt
        if self.latched or not wanted or not s.age <= cfg.max_age:
            on = False
        elif not self.closed:
            on = self.timer >= cfg.rest
        elif self.awake:
            on = answers and s.servo_age <= cfg.max_age
        elif answers and s.servo_age < self.timer:      # younger than the supply, so these are new answers
            on = self.awake = True
        else:
            on = self.timer <= cfg.wake
            if not on:
                self.latch("servos silent")
        if on and self.awake and not s.homed:
            self.latch("lost its place")
            on = False
        if on != self.closed:
            self.closed, self.awake, self.timer = on, False, 0.0
        return on

    def _backs_away(self, side, c):
        """Touched at the front: only slowly backwards. At the rear: slowly ahead. At a side: slowly back the way it came, so ahead
        after it went backwards. Nothing looks to the rear, and it once went on into what it had met there."""
        slow = abs(c.fwd) <= 0.06 and not c.left and not c.turn
        return slow and (c.fwd > 0 if side == "rear" else c.fwd < 0 if side == "front" else c.fwd * self.way < 0)
