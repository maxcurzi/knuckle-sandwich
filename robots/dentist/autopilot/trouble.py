"""What to do about a lost position fix, an object in the way, a touch on the bumper, or no progress at all."""
import math

from . import lanes
from .driving import AT_DOCK, ON_MAT
from .lawnmap import Zone
from .messages import Command

IN_DOUBT = "position in doubt"          # call for help: the fixes say one place, the wheels another. Only the dock can tell which is right
WAITS = ("ready", "charge", "done", "stopped", "wait fix", "retrace")   # states that stand still on purpose


class Trouble:
    def _can_afford(self, extra):
        """Driving without a fix: always keep enough of the limit to get back to the last good place and 0.2 m beyond."""
        w = self.where
        return w.unfixed < 0.05 or w.unfixed + extra + math.dist(w.pos, w.last_fix) + 0.2 <= self.cfg.no_fix_limit

    def _outvoted(self, s):
        """The wheels have slipped or somebody has pushed the robot, so that every good fix looks like a false one."""
        place, nudged = self.where.outvoted(self.cfg.outvoted), self.where.nudged
        if not place:
            return False
        self.where.put(*place)
        self._to("wait fix", s)
        if not nudged:
            self._slipped(s, place)
        return True

    def _slipped(self, s, place):
        """Its wheels have turned, and it has not moved. The second time in the same place it is no wet patch: a wheel hangs in a hole, or the
        belly on a root. Then one short way back, the way it came, and around that place. The third time it calls for help. It once
        went on digging there until the two hours were over."""
        self.slips = [q for q in self.slips if s.t - q[0] < 600] + [(s.t, place)]
        times, way = sum(math.dist(q[1], place) < 0.3 for q in self.slips), self.locks.way
        if times >= self.cfg.slip_tries:
            self.locks.latch("wheels turn, but it stays")
        elif times > 1:
            self.hole, self.way_back = self.where.to_lawn(0.2 * way, 0.0), [self.where.to_lawn(-0.3 * way, 0.0)]
            self._to("retrace", s)

    def _no_position(self):
        self.locks.latch(IN_DOUBT if self.where.against else "no position")

    def _wait_fix(self, s, age):
        """Also after a touch, until a fix tells whether it still stands where it was."""
        still = Command(paddle="hold") if self.came_from == "empty" else Command()      # the back door may be open, with a hand at it
        if self._outvoted(s) or not self.where.knows and age < self.cfg.fix_wait_last:
            return still
        if (self.where.unfixed < 0.05 if self.came_from in ON_MAT else self._can_afford(0.3)) and not self.where.nudged:
            self._to(self.came_from, s)
        elif self.came_from in ON_MAT or self.where.nudged:     # no backing out between the heaps, nor from a place it is not sure of
            if age > self.cfg.fix_wait_last:
                self._no_position()
        elif age > (5.0 if self._bad_fix_near() and not self._due() and not self.where.against else self.cfg.fix_wait):  # there is only one way home
            self.retraces += 1
            self.way_back = [self.where.last_fix, *reversed(self.where.trail)]
            self._to("retrace", s)
        return still

    def _due(self):
        """On its way to the mat or to the dock, or about to be."""
        return bool(self.why_home or self.full)

    def _bad_fix_near(self):
        x, y = self.where.pos
        return any(z.kind == "no fix" and z.distance(x, y) < 1.0 for z in self.lawn.zones)

    def _retrace(self, s, age):
        """Back out to the last place with a good fix, or a little further, and stay out of this spot from now on."""
        w = self.where
        if self.hole:
            return self._out_of_the_hole(s, age)
        if self._outvoted(s):
            return Command()
        if w.unfixed == 0:
            self._shut_out(s, "no fix", *self.deepest)
            return Command()
        if age > self.cfg.fix_wait_last:
            self._no_position()
        while self.way_back and math.dist(w.pos, self.way_back[0]) < 0.03:
            self.way_back.pop(0)
        if not self.way_back or w.unfixed + 0.02 > self.cfg.no_fix_limit:
            return Command()            # stand and wait
        fwd, left = w.to_body(*self.way_back[0])
        d = math.hypot(fwd, left)
        if abs(left) > 0.9 * abs(fwd):
            return self._spin(math.atan2(left, fwd) if fwd > 0 else math.atan2(-left, -fwd))
        return Command(fwd=0.1 * fwd / d, left=0.1 * left / d)

    def _out_of_the_hole(self, s, age):
        fwd, left = self.where.to_body(*self.way_back[0])
        if abs(fwd) > 0.02 and age < 8:
            return self._ease(fwd, left, 0.1)
        hole, self.hole = self.hole, None
        if self.came_from in AT_DOCK or self.came_from in ON_MAT:       # there it has only one way
            self._carry_on(s)
        else:
            self._object(s, hole)
        return Command()

    def _shut_out(self, s, kind, x, y, radius=0.45, margin=0.0):
        """Mark a circle as out of bounds and plan around it. A new one in nearly the same place as an old one tells nothing new, and
        a long list of them makes every step slow."""
        if not any(z.kind == kind and z.centre and math.dist(z.centre, (x, y)) < 0.15 for z in self.lawn.zones):
            self.lawn.add(Zone(kind, margin, centre=(x, y), radius=radius))
        if self.lane:
            self.left_off = self.lane[0]        # go on from here, not from the end of the lane before
        old = self.lanes + ([self.lane] if self.lane else [])
        self.lanes, self.lane = [], None
        for a, b in old:
            hit = lanes.passes(a, b, (x, y), radius + margin)
            self.lanes += lanes.split(self.lawn, a, b) if hit else [(a, b)]
        for w in self.log.weeds:
            if w.status == "seen" and self.lawn.room(*w.pos) < 0:
                self.log.close(w, "no way", s.t)
        if self.path and self.then != "search":     # it was on its way to the dock or the mat
            self.back_outs += kind == "no fix"
            if self.back_outs > self.cfg.back_outs:     # a strip right across the way has lost its fix since it came
                self.locks.latch("no way home")
            elif self.then == "back in":
                self._to_mat(s)
            else:
                self._must_go(s, self.final, self.then)
        else:
            self.path = []
            self._carry_on(s)

    def _no_progress(self, s):
        """Much too long under way. On the way to a lane: take another one. On the way home: the objects noted earlier
        may have moved, so forget them and try again, three times."""
        if self.then == "search":
            self.left_off = self.where.pos
            if self.lane:
                self._give_up_lane()
            self._to("search", s)
            return
        self.late += 1
        self.lawn.forget("object")
        if self.late > 3 or not self._go(s, self.final, self.then):
            self.locks.latch("cannot get there")

    def _fenced(self, s):
        """The interlock holds the robot at the edge of the map: give up what it was after."""
        if self.state == "search" and self.lane:
            self.left_off = self.where.pos
            self._give_up_lane()
        elif self.state in ("close in", "cover"):
            self.log.close(self.target, "edge", s.t)
            self._to("search", s)
        elif self.state in ("park", "undock"):      # an object noted on the way into the dock. It must have been a person
            self.lawn.forget("object")
            self._dock_again(s, "cannot dock")
        elif self.state == "back in":
            self._back_out(s)

    def _mind_the_progress(self, s):
        """The general watchdog: whatever the reason, it must not stand there for ever while it wants to work. Not in the states that
        wait on purpose; those have their own ends."""
        now = *self.where.pos, self.where.heading, s.carriage, s.turns, s.paddle
        steps = 0.03, 0.03, 0.1, 1.0, 0.2, 3.0      # m, m, rad, mm, turns, degrees: so much counts as something
        if self.state in WAITS or not self.moved or not all(abs(a - b) <= d for a, b, d in zip(now, self.moved[1], steps)):
            self.moved = s.t, now
        elif s.t - self.moved[0] > self.cfg.idle:
            self.moved = s.t, now
            self.idles = [t for t in self.idles if s.t - t < 600] + [s.t]
            if len(self.idles) > self.cfg.idle_tries:
                self.locks.latch("does not get on")
            else:
                self._something_else(s)

    def _something_else(self, s):
        if self.state == "travel":
            self._no_progress(s)
        elif self.state in ("search", "park", "undock", "back in"):
            self._fenced(s)
        elif self.state in ("close in", "look", "cover", "back off", "check"):
            if self.target:
                self.log.close(self.target, "no way", s.t)
            self._to("search", s)

    def _object_ahead(self, s):
        """True while something that is not on the map stands in front of the robot."""
        near = False
        if s.echo and s.echo[0] < self.cfg.echo_stop and self.state not in ("back off", "undock", "back in"):
            x, y = self.where.to_lawn(s.echo[0] * math.cos(s.echo[1]), s.echo[0] * math.sin(s.echo[1]))
            near = self.lawn.room(x, y, soft=False, on=("mat",) if self.state in ON_MAT else ()) > -self.lawn.margin + 0.1
        self.echoes = min(6, self.echoes + 1) if near else max(0, self.echoes - 1)
        if self.echoes < 3:
            self.blocked_since = None
            return False
        if self.blocked_since is None:
            self.blocked_since = s.t
        elif near and s.t - self.blocked_since > self.cfg.echo_wait and self.state not in ON_MAT:     # there it has only one way out
            self.blocked_since, self.echoes = None, 0
            d = s.echo[0] + 0.05
            self._object(s, self.where.to_lawn(d * math.cos(s.echo[1]), d * math.sin(s.echo[1])))
        return True

    def _object(self, s, place):
        self._shut_out(s, "object", *place, radius=0.10, margin=self.cfg.keep_out)

    def _bumped(self, s):
        """Stop, ease away for a moment, wait two seconds. Bumped twice at the same place: it is an object, go around it.
        A touch that never ends is a broken sensor, or the robot is wedged in: call for help. With the dock on the side that it would
        ease away to, it only stands still; a heap of weeds there is on the map, so the interlock sees to that. From a touch at its side
        it goes back the way it came: ahead, if it was going backwards."""
        if s.bumper:
            if self.touched is None:
                self.touched, self.felt = s.t, None
            if not self.felt or self.felt[1] != s.bumper:       # pushed from behind, for example, until its nose meets something
                self.felt = s.t, s.bumper, self.where.pos
            if s.t - self.touched > self.cfg.touch_max:
                self.locks.latch("touched all the time")
            t, place = self.bump
            again = 1 < s.t - t < 60 and math.dist(place, self.where.pos) < 0.5     # a new touch, not one that lasts
            self.bump = s.t, self.where.pos
            if again and self.state == "back in" and s.bumper != "front":       # something lies there: another place, then
                self._use(self.place)
                self._back_out(s)
                return Command()
            if again and s.bumper != "rear" and self.state not in ON_MAT:
                self._object(s, self.where.to_lawn(*{"front": (0.2, 0.0), "left": (0.0, 0.2), "right": (0.0, -0.2)}[s.bumper]))
                return Command()
            way = 1 if s.bumper == "rear" or s.bumper != "front" and self.locks.way < 0 else -1
            blocked = way > 0 and (self.state in AT_DOCK and self.where.to_body(*self.dock[:2])[0] < 0.01      # the posts are 6 mm further on
                                   or s.echo and s.echo[0] < self.cfg.echo_stop)
            if s.t - self.felt[0] < self.cfg.ease_s and -way * self.where.to_body(*self.felt[2])[0] < self.cfg.ease_away and not blocked:
                return Command(fwd=0.05 * way)
        return Command()
