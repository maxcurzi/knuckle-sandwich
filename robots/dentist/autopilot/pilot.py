"""The state machine: search lane by lane, close in on a weed, pull it, look again, empty the bin, go home.

    ready -> undock -> search -> close in -> look -> cover -> pull -> back off -> check -> search ...
    check, bin full -> travel -> back in -> empty -> pull away -> search
    time, charge or daylight running out -> travel -> back in -> empty -> pull away -> travel -> park -> charge -> ready, or done
    charge, but the voltage does not rise -> undock -> park ...
    any driving state without a position fix, or after a touch -> wait fix -> retrace -> search
    any driving state, the wheels turn and it stays -> wait fix, or a short way back -> search
    interlock latched, also after power-on -> stopped, until a person presses start
    ready, but it cannot leave within ten minutes of that -> stopped: whoever pressed start does not expect it any more
    ready in the middle of a lawn, but dark, or the soil was too firm -> ready until the morning
    motors without supply for a moment -> stopped, and on again by itself
    stopped in the middle of a pull -> recover (what is on the screw goes into the bin) -> search ...

Call step(senses) about ten times a second. It returns a Command that has already passed the interlocks.
"""
import math
from dataclasses import asdict, replace

from . import lanes
from .driving import Driving
from .lawnmap import Zone
from .locate import Locator, wrap
from .messages import Command
from .safety import Interlocks
from .trouble import IN_DOUBT, Trouble
from .weeding import Weeding
from .weedlog import Weed, WeedLog

DRIVING = ("travel", "search", "close in", "cover", "back off", "park", "undock", "back in", "pull away")
SHORT = ("close in", "look", "cover", "pull", "recover", "back off", "check", "back in", "empty", "pull away", "wait fix", "retrace", "park",
         "undock")                      # end by themselves
MAY_LEAVE = ("travel", "search", "close in", "look")        # states that a call home may interrupt
# Resting voltage of three lithium cells in series against the share of charge left. Typical curve, not measured.
VOLTS = ((0.0, 8.7), (0.05, 9.6), (0.1, 9.99), (0.2, 10.41), (0.3, 10.71), (0.4, 10.92), (0.5, 11.19), (0.6, 11.52),
         (0.7, 11.79), (0.8, 12.06), (0.9, 12.27), (1.0, 12.54))
MAT_FULL, LOOK_FIRST = "the mat is full", "look at the screw"     # two calls for help after which start means: I have seen to it


def charge_left(volts):
    for (s0, v0), (s1, v1) in zip(VOLTS, VOLTS[1:]):
        if volts < v1:
            return max(0.0, s0 + (s1 - s0) * (volts - v0) / (v1 - v0))
    return 1.0


def _box(pose, back, ahead, half):
    """Corners of a rectangle that reaches so far back, ahead and to either side of a place (x, y, heading)."""
    x, y, h = pose
    return tuple((x + f * math.cos(h) - w * math.sin(h), y + f * math.sin(h) + w * math.cos(h))
                 for f, w in ((-back, half), (ahead, half), (ahead, -half), (-back, -half)))


class Pilot(Driving, Weeding, Trouble):
    def __init__(self, cfg, lawn, dock, drop, runs=1, memory=None):
        """dock: (x, y, heading) of the parked robot. drop: the middle of the mat's side on the lawn's edge, and the heading from there into
        the lawn. runs: how many battery charges to spend before staying home.
        memory: what remember() gave before the battery was swapped, to go on with the same lawn."""
        self.cfg, self.lawn, self.dock, self.drop, self.runs = cfg, lawn, dock, drop, runs
        self.porch = dock[0] - 0.4 * math.cos(dock[2]), dock[1] - 0.4 * math.sin(dock[2])
        lawn.add(Zone("dock", cfg.keep_out, points=_box(dock, -cfg.dock_reach[0], cfg.dock_reach[1], cfg.dock_half)))
        lawn.add(Zone("mat", cfg.mat_margin, points=_box(drop, 0.0, cfg.mat[1], cfg.mat[0] / 2)))
        # Its lamps flash a second sooner than the controller would ask for it. Else both could want it one after the other.
        self.where, self.locks, self.log = Locator(*dock), Interlocks(replace(cfg, calm=cfg.calm - 1)), WeedLog(cfg)
        self.lanes, self.lane = lanes.plan(lawn, cfg.lane), None    # lane: (from here, to there)
        self.lanes_long, self.fresh_starts = sum(math.dist(*q) for q in self.lanes), 0     # m; times it was shut in by its own marks
        self.state, self.since, self.start = "ready", 0.0, 0.0
        self.why_home = self.why_stopped = self.came_from = self.then = ""
        self.path, self.final, self.deepest, self.way_back = [], None, None, []
        self.target = self.pull = self.volts = self._yaw = None
        self.spot, self.frames = (0.0, 0.0), []     # spot: the plant in the body frame, carried along by the wheels
        self.echoes, self.blocked_since, self.bump = 0, None, (-1e9, (0.0, 0.0))
        self.pulls = self.empties = self.retraces = self.streak = self.park_tries = 0
        self.load, self.full, self.stroke = 0, False, 0         # weeds on board; bin full; step of the emptying
        self.next_check, self.left_off = 0.0, dock[:2]
        self.spare = 1e9                # s left after allowing for the way home
        self.due, self.late, self.held = 0.0, 0, 0      # late: failed ways to the dock or the mat since the last one that was used
        self.back_outs = 0              # times it had to back out of a place without a fix on the way there
        self.used, self.place = [], None        # places on the mat, as (column, row): with a heap, and the next one
        self.astray = 0                 # times it was not in line while backing in
        self.moved, self.idles = None, []       # when and where something moved last; when it had to do something else
        self.given_up = []              # lanes it could not get to or not finish
        self.finished = False           # nothing left on the list
        self.away = False               # has set off, and is not back yet
        self.job = False                # has set off at least once since it began with this lawn, and is not done
        self.asked = None               # when a person last pressed start; None once it has left the dock after that
        self.nose_free = 0.0            # when nothing has pressed its nose for the last time
        self.touched = self.felt = None         # since when the bumper has been pressed while it wants to drive; when, on which side and where the last touch began
        self.hands = -1e9               # when somebody last touched it
        self.carried = False            # lifted or tilted during this stop
        self.parked = False             # the dock's contacts have touched, and it has not left since
        self.breaks, self.slips = [], []        # when the motors' supply went and came back by itself; when and where the wheels turned for nothing
        self.hole = None                # the place it is just getting out of
        self.before, self.held_up = 0.0, 0.0    # time of the last step; s that the interlocks held everything while the lamps flashed
        self.firm = None                # when it went home because the soil was too firm
        self.uneven = 0                 # places in a row where the foot did not close
        self.leaning = 0                # times in a row that the screw did not stand up
        self.volts_before = 0.0         # when it came to the dock
        self.charging, self.dockings = False, 0
        self.rises = 0                  # readings in a row, while it parks, with the voltage up by a jump: the contacts touch
        self.best = self.level = self.rising = 0.0      # highest voltage on the charger; the last level it has risen to, and when
        self.waits = "", 0.0            # what keeps it on the dock, and since when
        self.recount = False            # the screw's turns have to be counted anew
        self.look_first = False         # a weed may be on the screw, or the disc half way: a person has to take the one off and turn back the other
        if memory:
            self.lanes = [tuple(map(tuple, q)) for q in memory["lanes"]]
            self.log.weeds = [Weed(**w) for w in memory["weeds"]]
            self.load, self.full, self.look_first = memory["load"], memory["full"], memory["screw"]
            for place in memory["used"]:
                self._use(tuple(place))

    def remember(self):
        """The work still to do and where the weeds are, as plain lists for a file. Written after every change of state, it lets a new battery
        go on with the lawn. The lanes it has given up are among them, for another try. A pull that is not finished counts as a weed on
        the screw from its first moment, because nothing is written in the middle of it. At worst somebody looks at an empty screw."""
        return dict(lanes=[*self.lanes, *([self.lane] if self.lane else []), *self.given_up], weeds=[asdict(w) for w in self.log.weeds],
                    load=self.load, full=self.full, used=self.used, screw=self.look_first or bool(self._unfinished()))

    def _unfinished(self):
        return self.pull if self.pull and self.pull.result in ("", "stuck") else None

    def left_over(self):
        """For the owner at the end of the job: (x, y, why) of every weed that was left lying or standing. Best shown as a map."""
        return self.log.left_over()

    def step(self, s):
        # One reading that is not a number would spoil the position for good, and no fix would ever repair it.
        sound = all(map(math.isfinite, (s.t, s.yaw, *s.odom, *(s.fix or ()), *(s.mark or ()))))
        if sound:
            self._follow(s)
        else:
            self.locks.latch("sensors lost")
        if math.isfinite(s.volts):
            self.volts = s.volts if self.volts is None else self.volts + 0.01 * (s.volts - self.volts)
        if s.controller and not self.locks.latched or s.controller == "power-on" != self.locks.latched:
            self.locks.latch(s.controller)      # it is quicker, and may have seen something that was over before the next message
        lost = not s.counted or s.controller == "power-on" or self.state == "recover" and not s.homed   # it went on with the lift wound by hand
        if lost and self._unfinished() and self.pull.holds and not self.look_first:
            self.look_first = True      # nothing tells any more how far the disc has come
            self.locks.latch(LOOK_FIRST)
        wish = self._decide(s)
        room = ahead = 1.0
        if wish.drives:
            turns = bool(wish.turn)
            ahead = self._room(*self.where.to_lawn(0.3 * wish.fwd, 0.3 * wish.left), turns)
            if ahead < 0.1:
                room = self._room(*self.where.pos, turns)
        safe = self.locks.guard(s, wish, room, ahead, self.where.unfixed)
        self.held = self.held + 1 if "edge of the map" in self.locks.blocked else 0
        if self.held > 20:
            self.held = 0
            self._fenced(s)
        self._mind_the_progress(s)
        if self.state != "stopped" and (self.locks.latched or self.away and not self.locks.awake):
            if not self.locks.latched:
                self._supply_broke(s)
            self._to("stopped", s)
        self.why_stopped = self.locks.latched or self.why_stopped
        self.carried = bool(self.locks.latched) and (self.carried or s.lifted or not 0 <= s.tilt <= self.cfg.tilt_off or self.locks.latched in ("lifted", "tilted"))
        self.recount = (self.recount or not s.counted) and not self.locks.free
        safe.recount, self.before = (self.recount or not s.counted) and not self.look_first and not self._unfinished(), s.t
        return safe

    def _supply_broke(self, s):
        """It comes back by itself and the work goes on. But not for ever: a plug may be loose."""
        self.breaks = [t for t in self.breaks if s.t - t < 600] + [s.t]
        if len(self.breaks) > self.cfg.drops:
            self.locks.latch("loose contact")

    def _follow(self, s):
        """Keep track of the own place, of the plant it is after, and of every plant in view, whatever the robot is doing."""
        self.where.update(s, self.state == "stopped" and bool(self.locks.latched))
        if s.mark and self.state != "stopped":      # printed on the dock's plate, so it tells the robot's own place
            (x, y, h), (fwd, left, turn) = self.dock, s.mark
            h = wrap(h - turn)
            x, y = x + self.cfg.mark_ahead * math.cos(self.dock[2]), y + self.cfg.mark_ahead * math.sin(self.dock[2])
            x, y = x - fwd * math.cos(h) + left * math.sin(h), y - fwd * math.sin(h) - left * math.cos(h)
            if math.dist((x, y), self.where.pos) < 0.3:     # else it is not the dock's
                self.where.set(x, y, h, s.yaw)
        self._carry_spot(s)
        if self.state not in ("ready", "charge", "done", "stopped"):
            for d in s.detections:
                if all(map(math.isfinite, d)):
                    self.log.sight(*self.where.to_lawn(*d), self.lawn, s.t)

    def _to(self, state, s):
        self.state, self.since, self.frames = state, s.t, []

    def _carry_spot(self, s):
        """The plant stays put while the body moves and turns under the camera."""
        a = 0.0 if self._yaw is None else wrap(s.yaw - self._yaw)
        self._yaw = s.yaw
        x, y = self.spot[0] - s.odom[0], self.spot[1] - s.odom[1]
        self.spot = x * math.cos(a) + y * math.sin(a), -x * math.sin(a) + y * math.cos(a)

    def _decide(self, s):
        if s.bumper:
            self.hands = s.t
        if s.bumper != "front":
            self.nose_free = s.t
        if not s.bumper or self.state not in DRIVING:
            self.touched = None
        if self.locks.latched:
            if self.locks.reset(s):
                self._pressed(s)
            return Command(foot="hold", paddle="hold")
        if not self.locks.free:         # the servos wake up, or the lamps flash: nothing can move yet, so no time runs either
            if self.state in ("stopped", "ready"):
                self.since = s.t
            else:
                late = s.t - self.before
                self.since, self.held_up = self.since + late, self.held_up + late
                if self.touched is not None:
                    self.touched, self.felt, self.bump = self.touched + late, (self.felt[0] + late, *self.felt[1:]), (self.bump[0] + late, self.bump[1])
            return Command(foot="hold", paddle="hold", flash=self.locks.awake)      # until the very moment when it moves
        pressed, self.locks.presses = 0 <= self.locks.presses < s.presses, s.presses
        if pressed and self.state == "ready":       # nothing has stopped it, it only waits: for softer soil, for example
            self._pressed(s)
        self._mind_the_time(s)
        if self.state in SHORT and s.t - self.since > self.cfg.state_max:
            self.locks.latch("stuck: " + self.state)
        if self.state in DRIVING:
            if s.bumper or s.t - self.hands < self.cfg.hands_off:
                return self._bumped(s)
            if self._object_ahead(s):
                return Command()
            if self.where.stuck:
                self.where.stuck, self.came_from = False, self.state
                self._slipped(s, self.where.pos)
                return Command()
            if self.where.nudged or not self._can_afford(0.03):
                self.came_from, self.deepest = self.state, self.where.to_lawn(0.35, 0.0)
                self._to("wait fix", s)
        return getattr(self, "_" + self.state.replace(" ", "_"))(s, s.t - self.since)

    def _pressed(self, s):
        """A person has pressed start and has seen to the cause, so all counts begin anew. Only then: they must not begin anew after a
        short break of the supply, or it could try for ever."""
        if self.why_stopped == IN_DOUBT and not s.on_dock:
            self.locks.latch(IN_DOUBT)  # here it would have to believe the same fixes
            return
        if self.why_stopped == MAT_FULL:        # the heaps have been carried away. What it still has on board gets there on one more trip
            self.used, self.why_home = [], ""
            self.lawn.forget("heap")
            if self.load:
                self.finished, self.runs = False, max(1, self.runs)
        elif self.why_stopped == LOOK_FIRST:    # the weed has been taken off by hand
            self.look_first, self.pull, self.recount = False, None, True        # and the screw turned back, by hand
        self.uneven = self.leaning = self.streak = self.late = self.park_tries = self.back_outs = self.astray = 0
        self.idles, self.breaks, self.slips, self.hole, self.firm = [], [], [], None, None
        self.since = self.asked = s.t
        self.why_stopped = ""
        self.parked = self.parked and s.on_dock
        if s.on_dock:
            self.where = Locator(*self.dock)
        elif self.carried:
            self.where.restart()        # else it still stands there, and the next fix has to agree with that

    # ---- searching ------------------------------------------------------------------------------------------
    def _ready(self, s, age):
        """Checks before leaving the dock. One press of start is good for a whole lawn, with the charging in between. But if it
        cannot set off soon after the press, the person has gone away: then it wants a new one, and does not start hours later.
        In the middle of a lawn it waits for daylight as long as it takes, but for nothing else; only when the soil was too firm, until the
        next morning or a press of start. On the charger the voltage reads up to 0.3 V too high, with an aged battery 0.45. So right after
        a press it may set off with only 75 to 80 %; after its own charging it has waited until that is over."""
        c, docked = self.cfg, self._stand(s)
        dark = s.since_sunrise < c.sun_margin or s.to_sunset < c.sun_margin + 60 * c.hours
        if dark:
            self.why_home = "daylight"
        firm = self.firm is not None and 60 * s.since_sunrise >= s.t - self.firm        # the sun has not risen since
        lost = not s.fix or docked and math.dist(s.fix, self.dock[:2]) > c.dock_fix
        touched = s.bumper and s.t - self.nose_free < c.touch_max       # longer than that: somebody has shoved it against the dock's posts
        wait = ("too dark" if dark else "soil too firm" if firm else "battery not full" if not charge_left(self.volts) > 0.9 else
                "no position" if lost else "touched" if touched else "")
        if wait != self.waits[0]:
            self.waits = wait, s.t
        goes_on = self.job and c.go_on_after_charge
        if not goes_on and (self.asked is None or s.t - self.asked > c.press_lasts):
            self.locks.latch(wait or "waiting for start")
        elif goes_on and self.charging and not charge_left(self.volts) > 0.9:
            self.level = 0.0            # it has lost some while it waited for the day: no current, or somebody has shoved it off the
            self._to("charge", s)       # contacts. That cannot wait for the morning, or the battery would be flat by then
        elif wait not in ("", "too dark", "soil too firm") and s.t - self.waits[1] > c.press_lasts:
            self.locks.latch(wait)
        elif not wait and age > 2:
            self.start, self.why_home, self.away, self.job, self.asked = s.t, "", True, True, None
            self.streak, self.firm, self.parked = 0, None, False
            self.locks.warn = c.flash   # nobody may expect it to move, above all when it goes on by itself after charging
            self._to("undock" if docked or math.dist(self.where.pos, self.dock[:2]) < 0.1 else "search", s)
        return Command()

    def _stand(self, s):
        """While it stands in the dock it faces the way the dock does, whatever the motion sensor drifts to in the hours of charging. It once
        left 36 degrees askew because a leaf lay on the mark, and drove out of the lawn. But somebody may have shoved it out of the dock.
        Returns whether it is still there."""
        if not s.on_dock and s.t - self.hands < self.cfg.hands_off:
            self.parked = False         # with a dead magnet sensor, too, a touch leaves it in doubt
        place = self.where.outvoted(self.cfg.outvoted) if self.where.nudged and not s.on_dock else None
        if place:
            self.where.put(*place)
        elif not s.mark and (s.on_dock or self.parked and not self.where.nudged):
            self.where.set(*self.dock, s.yaw)
        return s.on_dock or self.parked

    def _undock(self, s, _):
        """Backwards, the way it came in. The dock reaches under the nose, so no turning before it is clear of it. Nor to the side: when somebody
        has shoved it past the dock's posts, it once backed into one of them from the side, and stayed there."""
        fwd, left = self.where.to_body(*self.porch)
        if self.where.to_body(*self.dock[:2])[0] < 0.01:
            left = 0.0
        go = self._ease(min(0.0, fwd), left)
        if not go:
            self._to("park" if self.why_home else "search", s)
        return go or Command()

    def _search(self, s, _):
        if self.why_home or self.full:  # something got in the way
            self._carry_on(s)
            return Command()
        weed = self.log.next(self.where.pos, 0.6)
        if weed and self._can_afford(0.45) and self.spare > self.cfg.weed_time:
            self.target, self.spot = weed, self.where.to_body(*weed.pos)
            self._to("close in", s)
            return Command()
        if self.lane is None and not self._next_lane(s):
            return Command()
        (ax, ay), (bx, by) = self.lane
        heading, (x, y) = math.atan2(by - ay, bx - ax), self.where.pos
        ux, uy = math.cos(heading), math.sin(heading)
        along, off = (x - ax) * ux + (y - ay) * uy, -(x - ax) * uy + (y - ay) * ux
        if along >= math.dist(*self.lane) - 0.02:
            self.left_off, self.lane = self.lane[1], None
            return Command()
        if abs(off) > 0.35 or along < -0.35:        # back from a trip: rejoin where the search stopped
            if not self._go(s, (ax, ay), "search"):
                self._give_up_lane()
            return Command()
        if along > 0:
            self.lane = ((ax + along * ux, ay + along * uy), (bx, by))
        return self._steer(heading, self.cfg.search_speed, -1.5 * off)

    def _give_up_lane(self):
        self.given_up.append(self.lane)
        self.lane = None

    def _next_lane(self, s):
        """Take the lane nearest to where the search left off; then the plants still open; then go home."""
        while self.lanes:
            self.lane = lanes.take_nearest(self.lanes, self.left_off)
            if math.dist(self.lane[0], self.where.pos) < 0.35:
                return True
            if self._go(s, self.lane[0], "search"):
                return False
            self._give_up_lane()        # cannot be reached
        weed = self.log.next(self.where.pos, 1e9)
        if weed is None and self._shut_in():
            return self._next_lane(s)
        if weed is None:
            self.finished = True
            self._home(s, "parts out of reach" if self.given_up else "weeds left lying" if self.log.count("lying") else "lawn done")
        elif not self._go(s, self._beside(weed.pos), "search"):
            self.log.close(weed, "no way", s.t)
        return False

    def _shut_in(self):
        """A good part of the lawn is out of reach. Near the dock its own marks can close the way out, those for a poor fix and those for
        something it bumped into, and it once went home after three minutes. The fix comes and goes, and so do people: it forgets the
        marks and begins anew, a few times."""
        if self.fresh_starts >= self.cfg.fresh_starts or sum(math.dist(*q) for q in self.given_up) < 0.25 * self.lanes_long:
            return False
        self.fresh_starts += 1
        self.lawn.forget("no fix")
        self.lawn.forget("object")
        self.lanes, self.given_up = self.given_up, []
        return True

    def _beside(self, p):
        """A place 0.3 m from p on the near side."""
        x, y = self.where.pos
        k = min(1.0, 0.3 / (math.dist(p, (x, y)) or 1.0))
        q = p[0] + k * (x - p[0]), p[1] + k * (y - p[1])
        return q if self.lawn.room(*q) >= 0 else p

    # ---- the mat: every load gets its own place, and the robot never comes back to one ----------------------
    def _on_mat(self, column, inward):
        """Lawn position on the line of a column, so far from the lawn's edge."""
        (x, y, h), side = self.drop, (column - (self.cfg.drop_columns - 1) / 2) * self.cfg.drop_across
        return x + inward * math.cos(h) - side * math.sin(h), y + inward * math.sin(h) + side * math.cos(h)

    def _spot(self, place):
        """Where the screw stands when the robot begins to empty its bin there."""
        return self._on_mat(place[0], self.cfg.drop_first + place[1] * self.cfg.drop_inward)

    def _inward(self):
        """How far from the lawn's edge the robot stands, at the mat."""
        (x, y, h), (px, py) = self.drop, self.where.pos
        return (px - x) * math.cos(h) + (py - y) * math.sin(h)

    @property
    def _line(self):
        """So far from the lawn's edge, beside the mat, it turns."""
        return self.cfg.drop_first + (self.cfg.drop_rows - 1) * self.cfg.drop_inward + self.cfg.drop_turn

    def _free_places(self):
        """Row by row from the lawn's edge inward, in a row the nearest first. None behind a heap: the way there is a straight line."""
        free = [(i, j) for j in range(self.cfg.drop_rows) for i in range(self.cfg.drop_columns) if not any(k == i and r >= j for k, r in self.used)]
        return sorted(free, key=lambda q: (q[1], math.dist(self._on_mat(q[0], self._line), self.where.pos)))

    def _use(self, place):
        """From now on a heap lies there."""
        if place not in self.used:
            self.used.append(place)
            self.lawn.add(Zone("heap", self.cfg.beside, points=_box((*self._spot(place), self.drop[2]), *self.cfg.heap)))

    def _open(self, place):
        """No object on the way in, as far as the map knows."""
        end = self.cfg.drop_first + place[1] * self.cfg.drop_inward
        return all(self.lawn.room(*self._on_mat(place[0], end + (self._line - end) * k / 9), soft=False, on=("mat",)) > -0.03 for k in range(10))

    def _to_mat(self, s):
        """Off to the next free place. The objects noted earlier may have moved, so if none is open it forgets them, three times."""
        if not self._free_places():
            self._home(s, MAT_FULL)     # at the dock it can charge while it waits for somebody
            return
        while self.late <= 3:
            for place in [q for q in self._free_places() if self._open(q)][:3]:
                if self._go(s, self._on_mat(place[0], self._line), "back in"):
                    self.place = place
                    return
            self.late += 1
            self.lawn.forget("object")
        self.locks.latch("no way home")

    def _back_in(self, s, _):
        """Tail first to its place, in a straight line. It turns only beside the mat: never on the cloth, and never next to a heap."""
        c, h = self.cfg, self.drop[2]
        fwd, left = self.where.to_body(*self._spot(self.place))
        if self._inward() > c.mat[1] + c.mat_margin:
            turn = self._face(h)
            if turn:
                return turn
        elif abs(wrap(h - self.where.heading)) > 0.1 or abs(left) > 0.06:
            self._back_out(s)
            return Command()
        go = self._ease(fwd, left, c.back_speed) if fwd < -0.01 else None       # to the nearest centimetre is good enough
        if go is None and self.where.unfixed > 0.15:    # by the wheels alone, and they may have slipped on the cloth: a heap in the wrong
            self.came_from = self.state                 # place may lie on the lawn, or in the way of the next one
            self._to("wait fix", s)
        elif go is None:
            self._use(self.place)
            self.stroke = 0
            self._to("empty", s)
        return go or Command()

    def _back_out(self, s):
        """Not in line, or something is in the way: out again, and once more from the start."""
        self.astray += 1
        if self.astray > self.cfg.dock_tries:
            self.locks.latch("cannot back up to the mat")
        self._to("pull away", s)

    def _pull_away(self, s, _):
        """Straight ahead until it is beside the mat, where it may turn again."""
        way, h, (x, y) = self._line - self._inward(), self.drop[2], self.where.pos
        if way < 0.03:
            self._carry_on(s)
            return Command()
        return self._ease(*self.where.to_body(x + way * math.cos(h), y + way * math.sin(h)), self.cfg.travel_speed)

    def _carry_on(self, s):
        """With what is due after something came in between."""
        if self.why_home:
            self._home(s, self.why_home)
        elif self.full:
            self._to_mat(s)
        else:
            self._to("search", s)

    # ---- emptying, parking, charging ------------------------------------------------------------------------
    def _empty(self, s, _):
        """Sweep the pile out through the back door in several strokes."""
        if s.t - self.hands < self.cfg.hands_off:       # there may be a hand at the back door. Everything stands still, and this step begins anew
            self.frames = []
            return Command(paddle="hold")
        if self.where.nudged:
            self.came_from = self.state
            self._to("wait fix", s)
            return Command(paddle="hold")
        back, aside = self.where.to_body(*self._spot(self.place))
        if abs(aside) > 0.1 or not -0.1 < -back < 0.1 + self.cfg.sweeps * self.cfg.empty_step:      # shoved to another place: out, and once more
            self._back_out(s)
            return Command(paddle="hold")
        places = {"front": 0.0, "half": self.cfg.half_deg, "out": self.cfg.out_deg}
        plan = ("out", "half", "out", "half", "out", "front", "drive") * self.cfg.sweeps
        if self.stroke == 0:
            self.widest = 0.0
        self.widest = max(self.widest, s.paddle)
        if self.stroke < len(plan):
            want = plan[self.stroke]
            if not self.frames:                     # frames: when this step began, and where
                self.frames = [s.t, 0.0]
            self.frames[1] += s.odom[0]
            age = s.t - self.frames[0]
            if want == "drive":
                if self.frames[1] < self.cfg.empty_step and age < 5:
                    return Command(fwd=self.cfg.creep_speed, paddle="front")
            elif abs(s.paddle - places[want]) > 3 and age < 2.5:
                return Command(paddle=want)
            elif want == "front" and s.paddle > 8:  # the door must be shut before it drives on
                if age > 10:
                    self.locks.latch("paddle stuck")
                return Command(paddle="out" if 4 < age < 5 else want)
            self.stroke, self.frames = self.stroke + 1, []
            return Command(paddle="front" if want == "drive" else want)
        if self.widest < self.cfg.out_deg - 4:      # the paddle never got out of the door, so the weeds are still inside
            self.locks.latch("the bin does not get empty")
            return Command()
        self.empties, self.load, self.full, self.stroke, self.late, self.astray = self.empties + 1, 0, False, 0, 0, 0
        self._to("pull away", s)
        return Command()

    def _home(self, s, why):
        self.why_home, self.target = why, None
        if self.load and self._free_places():
            self._to_mat(s)
        else:
            self._must_go(s, self.porch, "park")

    def _park(self, s, _):
        """Nose first into the dock. For the last 10 cm the camera sees the mark on the dock's plate. It stops as soon as the voltage
        jumps up, because then the contacts touch, wherever that is. Without a jump it goes on to the place on the map."""
        fwd, left = self.where.to_body(*self.dock[:2])
        self.rises = self.rises + 1 if abs(fwd) < 0.03 and s.volts > self.volts + self.cfg.charge_rise else 0
        touches = self.rises >= 3       # not a single shaky reading
        go = None if touches else self._face(self.dock[2]) or self._ease(fwd, left)
        if go is None:
            self.dockings += 1
            if touches or s.on_dock and abs(left) < self.cfg.dock_off:
                self.volts_before, self.charging = self.volts, False
                self._to("charge", s)
            else:
                self._dock_again(s, "cannot dock")
        return go or Command()

    def _dock_again(self, s, why):
        self.park_tries += 1
        if self.park_tries > self.cfg.dock_tries:
            self.locks.latch(why)
        self._to("undock", s)

    def _charge(self, s, age):
        """The voltage jumps up as soon as the contacts touch, not so far when the battery is still full. If it does not, they are dirty or
        it stands askew: once more. The same when it falls again later: the power is off, or somebody has nudged the robot. It stays for a
        good while after the voltage has stopped rising, because only then the battery fills up. No fixed voltage tells when that is: a
        reading may be a percent or two off, and it once stayed for a day."""
        c = self.cfg
        if not self.charging:
            if s.volts > self.volts_before + c.charge_rise or charge_left(self.volts_before) > 0.9 and self.volts > self.volts_before + 0.05:
                self.charging, self.away, self.runs, self.park_tries, self.late, self.asked = True, False, self.runs - 1, 0, 0, None
                self.best, self.level, self.parked = 0.0, 0.0, True
                if self.why_home == MAT_FULL or self.load and not self._free_places():
                    self.locks.latch(MAT_FULL)
            elif age > 20:
                self._dock_again(s, "does not charge")
            return Command()
        self._stand(s)
        self.best = max(self.best, self.volts)      # both are averages over some seconds
        if self.volts > self.level + c.charge_flat:
            self.level, self.rising = self.volts, s.t
        if self.volts < self.best - 0.5 * c.charge_rise:
            self.charging, self.away, self.runs, self.parked = False, True, self.runs + 1, False
            self._dock_again(s, "does not charge")
        elif self.runs <= 0 or self.finished:
            self.job = False
            self._to("done", s)
        elif charge_left(self.volts) > 0.9 and (s.t - self.rising > c.top_up or age > c.charge_max):
            self._to("ready", s)
        elif age > c.charge_max:
            self.locks.latch("does not charge")
        return Command()

    def _done(self, *_):
        return Command()

    def _stopped(self, s, age):
        """A person has pressed start, or the motors have their supply back: finish a pull that was cut short, find out where
        this is, then go on."""
        pull, low = self._unfinished(), s.carriage >= 0.5
        if self.look_first:             # after a loss of power in mid-pull nothing tells how far the disc has come
            self.locks.latch(LOOK_FIRST)
        elif pull and pull.wound(s):
            return self._wind_it_up(s, age, "lost its place")
        elif pull and not (low and pull.phase in pull.OVER_BIN):
            pull.resume(replace(s, t=s.t - self.held_up))
            self._to("recover", s)
        elif low and s.carriage < self.cfg.tip_travel and age < self.cfg.raise_max:
            return Command(paddle="hold", feed=-self.cfg.slow_lift)     # nudged while it was off. Gently: the interlocks see to that. The foot first
        elif low:
            return self._wind_it_up(s, age, "screw not at the top")
        elif not self.where.knows:
            if age > self.cfg.fix_wait_last:
                self.locks.latch("no position")
        elif self.lawn.room(*self.where.pos, soft=False, on=("dock", "mat", "heap")) < -self.lawn.margin:
            self.locks.latch("off the map")
        elif self.lawn.on("mat", *self.where.pos) and abs(wrap(self.drop[2] - self.where.heading)) > 0.3:
            self.locks.latch("askew on the mat")        # put down there, and it may not turn between the heaps
        else:
            self._go_on(s)
        return Command()

    def _wind_it_up(self, s, age, call):
        """A person has to wind the lift to the top. The foot goes up before that: with the foot down the leaning screw would meet bin and
        paddle, 5 mm below the top. The interlocks hold it while the tip is still in the ground."""
        if s.foot_up or age > self.cfg.raise_max:
            self.locks.latch(call)
        return Command(paddle="hold")

    def _recover(self, s, _):
        c = self._pull(s, _)
        if self.state == "back off":    # finished. It may stand somewhere else now, so no looking for the hole
            self._to("stopped", s)
        return c

    def _go_on(self, s):
        """After a stop: with what it was doing before."""
        self.stroke, self.path, self.pull, self.target, self.blocked_since, self.hole, self.why_stopped = 0, [], None, None, None, None, ""
        if not self.away:
            self._to("charge" if self.volts_before and self.runs > 0 else "ready", s)
        elif s.on_dock:
            self._to("undock", s)
        elif self.lawn.on("mat", *self.where.pos):
            self._to("pull away", s)
        else:
            self._carry_on(s)

    def _mind_the_time(self, s):
        """Every five seconds: is there still time, charge and daylight to go on?"""
        if s.t < self.next_check or self.why_home or self.state not in MAY_LEAVE:
            return
        self.next_check = s.t + 5
        way = 1.4 * (math.dist(self.where.pos, self.drop[:2]) + math.dist(self.drop[:2], self.dock[:2]))
        need = way / self.cfg.travel_speed + 75
        self.spare = min(3600 * self.cfg.hours - (s.t - self.start), 60 * (s.to_sunset - self.cfg.sun_margin)) - need
        if charge_left(self.volts) < self.cfg.reserve + 0.03:
            self._home(s, "battery")
        elif self.spare < 0:
            self._home(s, "time" if 3600 * self.cfg.hours - (s.t - self.start) < need else "daylight")
