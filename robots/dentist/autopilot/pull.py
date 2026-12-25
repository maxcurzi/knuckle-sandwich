"""One pull, from the parked robot to the weed packed in the bin. A list of small steps, each with its own way out.

Between pulls the screw stays at the top, tipped back over the bin, with the release disc at its tip as a lid. It tips upright
before the foot goes down, and tips back only once the foot is up again: with the foot down, the leaning screw would stand in
the paddle. On the ground the turf holds the disc while the screw winds in. Turning the screw backwards at the top winds
the disc down again, and that pushes the weed out into the bin.
"""
from .messages import Command


class Pull:
    """Call step() until result is set.

    "ok"; "too firm" (the robot turned or leaned, the screw jammed or did not bite); "too steep"; "leaning" (something keeps the screw from
    standing up, high above the grass); "uneven" (the foot does not close on the ground); "bumped" (somebody touched the robot, or something was in the way of the screw); "full" (nothing was
    pulled, the paddle does not get far enough) or "stuck" (a person is needed). After a stop, resume() goes on with what is
    left to do: whatever is on the screw comes up and into the bin."""

    BUSY = ("bite", "snug", "screw", "lift", "clear", "shake", "park", "unscrew")   # a touch on the shell stops these
    OVER_BIN = ("open", "eject", "rock", "press", "ease")

    def __init__(self, cfg):
        self.cfg, self.result, self.why = cfg, "", ""
        self.deep = False               # has been at full depth, so it brings up a plug
        self.loosened = False           # the same, but it had to back out again: part of the plug may come up all the same
        self.packed = None              # degrees the paddle reached after this weed; None: nothing went into the bin
        self.phase, self.since = "upright", None
        self.then = ""                  # the phase to go on with after a touch
        self.turns0 = self.depth0 = self.yaw0 = self.tilt0 = self.tilt = 0.0
        self.strokes, self._deepest, self._gained = 0, 0.0, 0.0
        self.touched = None             # since when somebody has been touching the shell
        self.ground = None              # screw turns at which the tip reached the grass
        self.up = 0.0                   # turns the disc stands above the tip: the turf holds it while the screw turns in the ground
        self.start = 0.0                # screw turns at which it stood tipped back, with the disc at its tip
        self.home = cfg.park            # share of a turn at which it may tip back again
        self.pushed = self.rocked = 0   # turns the disc has come down; times the screw was rocked to loosen sticky soil
        self.resumed = False            # after a stop

    def _to(self, phase, s):
        self.phase, self.since, self.turns0, self.depth0 = phase, s.t, s.turns, self._depth(s)
        self._deepest, self._gained = self.depth0, s.t

    def step(self, s):
        if self.since is None:
            self.yaw0, self.tilt0, self.tilt = s.yaw, s.tilt, s.tilt
            self._to("upright", s)
            if s.tilt > self.cfg.slope_limit:
                self.result = "too steep"
                return Command()
        self.tilt += 0.3 * (s.tilt - self.tilt)     # a single shaky reading must not stop the work
        self._count(s)
        if s.bumper and self.phase in ("upright", "foot", "down"):
            self._give_up(s, "bumped")              # perhaps with a finger underneath: up again at once
        elif s.bumper and self.phase in self.BUSY:
            self.then = self.phase if self.deep else "unscrew"      # a weed that is already loose comes up all the same
            self.why = "" if self.deep else self.why or "bumped"
            self.touched = s.t
            self._to("wait", s)
        return getattr(self, "_" + self.phase)(s, s.t - self.since)

    def _count(self, s):
        """How far the disc has come up the screw. Only the turf holds it, so above the grass it turns along and stays where it is."""
        if self.ground is not None and self._depth(s) > -1 and self.phase in ("bite", "snug", "screw", "unscrew", "wait"):
            self.up = max(0.0, s.turns - self.ground)

    def resume(self, s):
        """A person has pressed start after a stop in the middle of the work. The disc's place on the screw tells whether
        something may be on it. The camera has to look again later, so the weed is not counted as pulled here. A person may
        have wound the lift to the top by hand, after the controller had lost count of its turns. The last little bit up there does
        not matter. The screw never comes down again after a stop: there may be a hand under it."""
        by_hand = s.carriage < self.cfg.tip_travel
        self._count(s)                  # the last bit before the stop: a reading that is no number does not come this far
        self.resumed = True
        if self.why == "stuck":         # whoever pressed start has seen to that
            self.why = "bumped"
        self.result, self.rocked, self.strokes, self.yaw0, self.tilt0 = "", 0, 0, s.yaw, s.tilt
        if self.phase in self.OVER_BIN:
            if self.phase == "eject":
                self.pushed += max(0.0, self.turns0 - s.turns)
            self._to("press" if self.phase in ("press", "ease") else "open", s)
        elif self.phase == "rise":
            self._to("rise", s)
        elif self.up > 1:
            self.why, self.deep = "", True
            self._to("rise" if by_hand else "lift" if self._depth(s) > 0 else "clear", s)
        elif self.ground is not None and not by_hand:
            self._fail(s, self.why or "bumped")
        else:
            self._give_up(s, self.why or "bumped")

    def wound(self, s):
        """After a stop: does the lift stand where only a person can have put it? Up there the screw may not turn, and the disc's leaf has
        to be turned to its place before the screw tips back. So the person has to wind it on, all the way to the top."""
        return self.phase not in ("upright", "foot", "down", "rise", *self.OVER_BIN) and s.carriage >= self.cfg.tip_travel and self._depth(s) <= -13

    @property
    def holds(self):
        """Something may be on the screw, or the disc is not back at its tip."""
        return self.ground is not None and self.result in ("", "stuck")

    def _depth(self, s):
        return s.carriage - self.cfg.air_gap

    def _hangs(self, s, limit):
        """True when the lift has not got any higher for so long."""
        if self._depth(s) < self._deepest - 1:
            self._deepest, self._gained = self._depth(s), s.t
        return s.t - self._gained > limit

    def _shifted(self, s):
        """The soil turns or levers the robot instead of letting the screw in."""
        return abs(s.yaw - self.yaw0) > self.cfg.yaw_limit or abs(self.tilt - self.tilt0) > self.cfg.lean_limit

    # ---- down -----------------------------------------------------------------------------------------------
    def _upright(self, s, age):
        """Tips upright, high above the grass, as soon as the paddle is out of the way."""
        c, ready = self.cfg, s.foot_up and s.paddle >= self.cfg.full_deg and s.tilt < self.cfg.tilt_level
        if s.carriage >= c.tip_travel + 0.3:
            self._to("foot", s)
        elif not ready:
            self._gained = s.t
            if age > 5:
                self._give_up(s, "full" if s.paddle < c.full_deg else "uneven" if not s.foot_up else "too steep")
        elif self._held(s):
            self._give_up(s, "leaning")
        return Command(feed=c.travel if ready and self.phase == "upright" else 0.0)

    def _foot(self, s, age):
        c = self.cfg
        if s.foot_closed and s.paddle >= c.full_deg and s.tilt < c.tilt_level:
            self.yaw0, self.tilt0, self.start = s.yaw, self.tilt, s.turns
            self._to("down", s)
        elif age > 5:
            self._give_up(s, "uneven" if not s.foot_closed else "full" if s.paddle < c.full_deg else "too steep")
        return Command(foot="down")

    def _held(self, s):
        """Something keeps the lift from getting any lower."""
        if self._depth(s) > self._deepest + 1:
            self._deepest, self._gained = self._depth(s), s.t
        return s.t - self._gained > self.cfg.jam_s

    def _down(self, s, _):
        """Down to the grass. If anything holds it up on the way, it goes back up at once."""
        held = self._held(s)
        if self._depth(s) >= -1:
            self.ground = s.turns
            self._to("bite", s)
        elif held:
            self._give_up(s, "bumped")
            return Command(foot="down", feed=-self.cfg.fast_lift)
        return Command(foot="down", feed=self.cfg.travel)

    def _bite(self, s, age):
        """The first turn, pushed in at the pace of the thread."""
        return self._screwing(s, self.cfg.first_rpm, 1.0, self.cfg.pitch - 0.5, "snug")

    def _snug(self, s, age):
        """A little further round without going deeper: the coil pulls the robot's foot onto the ground."""
        c = self.cfg
        if s.turns - self.turns0 >= c.snug:
            self._to("screw", s)
        elif self._shifted(s) or age > 3:
            self._fail(s, "too firm")
        return Command(foot="down", rpm=c.first_rpm, torque=c.spindle_limit)

    def _screw(self, s, age):
        """The rest, fed a little slower than the thread, so that the screw keeps pulling the robot down."""
        return self._screwing(s, self.cfg.screw_rpm, 1 - self.cfg.lag, self.cfg.depth - 0.5, "lift")

    def _screwing(self, s, rpm, share, end, then):
        c, depth = self.cfg, self._depth(s)
        if depth > self._deepest + 1:
            self._deepest, self._gained = depth, s.t
        if depth >= end:
            self.deep = then == "lift"
            self._to(then, s)
            return Command(foot="down")
        if s.t - self._gained > c.stall_s or self._shifted(s) or c.spindle_torque(s.spindle_a) > 1.1 * c.spindle_limit:
            self._fail(s, "too firm")
            return Command(foot="down")
        # The carriage follows the turns the screw has really made, so a slow or stalled screw is not pushed.
        due = self.depth0 + (s.turns - self.turns0) * c.pitch * share
        feed = max(0.0, min(c.travel, rpm / 60 * c.pitch * share + 2.0 * (due - depth)))
        return Command(foot="down", feed=feed, rpm=rpm, torque=c.spindle_limit)

    # ---- up, with the weed ----------------------------------------------------------------------------------
    def _lift(self, s, age):
        """The first 20 mm slowly, so that the soil can let go. After a stop near the top not above the grass, because up there the
        screw may not turn any more, and the disc's leaf would stay where it is."""
        if self._depth(s) <= max(self.depth0 - 20, 0.0):
            self._to("clear", s)
        elif self._hangs(s, self.cfg.hang_s) or age > 30:
            self._holds_on(s)
        return Command(foot="down", feed=-self.cfg.slow_lift)

    def _clear(self, s, age):
        if self._depth(s) <= -3:
            self._to("shake", s)
        elif self._hangs(s, self.cfg.hang_s) or age > 30:
            self._holds_on(s)
        return Command(foot="down", feed=-self.cfg.fast_lift)

    def _holds_on(self, s):
        """Something holds the lift: back out and let the weed stand. After a stop it is most likely the soil, because until the lift has
        been at its top again the interlocks do not give it its full strength. Otherwise a person has to look."""
        self.loosened = True
        self._fail(s, "bumped" if self.resumed else "stuck")

    def _shake(self, s, age):
        """Loose soil goes back into the hole."""
        c = self.cfg
        if age > 0.4 * c.shakes:
            self._to("park", s)
        way = 1 if int(age / 0.2) % 2 == 0 else -1
        return Command(foot="down", rpm=way * 40, torque=c.air_torque)

    def _park(self, s, age):
        """Turns on until the disc's leaf stands just below its rib, or tipping back would bend it. The disc sits on the
        screw like a nut, so the screw's angle tells where the leaf is: at the top end of the coil always the same, on its way
        there further round by as much as the disc has come up."""
        c = self.cfg
        self.home = c.park if self.up > c.coil_turns - 0.1 else self.start + self.up + c.catch
        left = (self.home - s.turns) % 1.0
        if left < 0.03 or left > 0.97:
            self._to("rise", s)
            return Command(foot="down")
        if age > 5:
            self.result = "stuck"
        return Command(foot="down", rpm=40 if left > 0.2 else 12, torque=c.air_torque)

    def _rise(self, s, age):
        """Foot up, carriage to the top; there the screw tips back over the bin, but never before the foot is up. After a stop the foot comes
        first altogether, because the lift may really stand some turns higher than the count says. When the data line was broken for a
        moment, the screw may have turned on past the leaf's place: then park it once more, as long as it stands upright. The end waits for
        a new reading: a command to go down may still be on its way, and nobody would take the lift up again."""
        top = s.carriage < 0.5
        if self.ground is not None and self._depth(s) > -13 and 0.045 < (self.home - s.turns) % 1.0 < 0.955:
            self._to("park", s)
        elif top and s.foot_up and age > 0.5:
            if self.why and self.up < 0.03:
                self.result = self.why
            else:
                self._to("open", s)     # also after giving up half way: the disc has to go back to the tip
        elif self._hangs(s, self.cfg.hang_s) or age > 30:       # at the top it means: the foot does not come up
            self.result = "stuck"
        waits = top or not s.foot_up and (s.carriage <= self.cfg.tip_travel + 1.5 or self.resumed and self._depth(s) < -3)
        return Command(foot="up" if self._depth(s) < -2 else "down", feed=0.0 if waits else -self.cfg.fast_lift)

    # ---- into the bin ---------------------------------------------------------------------------------------
    def _open(self, s, age):
        if s.paddle < (3 if age < 1.5 else 8):
            self._to("eject", s)
        elif age > 4:
            self.result = "stuck"
        return Command(paddle="front")

    def _eject(self, s, age):
        """The last bit slowly: when the controller has lost its count, it takes it for granted that the screw rests within a sixth of a
        turn of the same place every time."""
        c = self.cfg
        gone = self.turns0 - s.turns
        left = min(self.up, c.coil_turns) + c.catch - self.pushed - gone
        if left <= 0:
            self.up = self.pushed = 0.0
            self._to("press", s)
        elif age > 1.5 + 2.0 * gone * 60 / 40:      # sticky soil holds the disc
            self.pushed += gone
            self.rocked += 1
            if self.rocked > c.rocks:
                self.result = "stuck"
            else:
                self._to("rock", s)
        return Command(paddle="front", rpm=-40 if left > 0.15 else -12, torque=c.top_torque)

    def _rock(self, s, age):
        """A short twist forward. The disc's leaf slips past its rib, so the disc keeps its place on the screw."""
        if age > 0.4:
            self._to("eject", s)
        return Command(paddle="front", rpm=40, torque=self.cfg.air_torque)

    def _press(self, s, age):
        """The paddle packs the weed against the back door."""
        c = self.cfg
        if age < 0.9:
            return Command(paddle="pack")
        self.strokes += 1
        if self.deep or self.loosened:
            self.packed = s.paddle
        if self.strokes >= c.pack_strokes and s.paddle >= c.full_deg or self.strokes >= c.pack_strokes + 2:
            self.result = self.why or "ok"
        else:
            self._to("ease", s)
        return Command(paddle="pack")

    def _ease(self, s, age):
        if age > 0.5:
            self._to("press", s)
        return Command(paddle="front")

    # ---- ways out -------------------------------------------------------------------------------------------
    def _give_up(self, s, why):
        """The screw has not touched the ground yet: straight up, without turning."""
        self.why, self.deep = why, False
        self._to("rise", s)

    def _fail(self, s, why):
        self.why, self.deep = why, False
        self._to("unscrew", s)

    def _unscrew(self, s, age):
        """Back out the way it came, and let the weed stand."""
        c = self.cfg
        if self._depth(s) <= -3:
            self._to("park", s)
        elif age > 40:
            self.result = "stuck"
        if not s.foot_closed:
            return Command(foot="down", feed=-0.5 * c.travel)
        due = self.depth0 + (s.turns - self.turns0) * c.pitch
        feed = -c.screw_rpm / 60 * c.pitch + 2.0 * (due - self._depth(s))
        return Command(foot="down", feed=max(-c.travel, min(0.0, feed)), rpm=-c.screw_rpm, torque=c.spindle_limit)

    def _wait(self, s, age):
        """Somebody touched the robot: everything off until it has been left alone for three seconds."""
        if s.bumper:
            self.since = s.t
            if s.t - self.touched > self.cfg.touch_max:
                self.result = "stuck"
            return Command(foot="down")
        self.touched = s.t
        if age > 3:
            self._to(self.then, s)
        return Command(foot="down")
