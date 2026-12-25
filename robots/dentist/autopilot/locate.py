"""Where am I? Position fixes when they are believable, wheels and motion sensor in between."""
import math


def wrap(a):
    return (a + math.pi) % (2 * math.pi) - math.pi


def off_way(x, y, wx, wy):
    """What is left of a move (x, y) when as much of the way (wx, wy) that the wheels say is taken off as it can hold: nothing of that way,
    some of it or all of it."""
    d = wx * wx + wy * wy
    u = max(0.0, min(1.0, (x * wx + y * wy) / d)) if d else 0.0
    return x - u * wx, y - u * wy


class Locator:
    GATE = 0.08                         # m, a fix may differ this much from the own estimate...
    GATE_PER_M = 0.10                   # ...plus this share of the distance driven since the last good one
    BASE = 0.5                          # m between two fixes used to trim the heading
    TRIM = 0.25
    PAUSE = 0.6                         # s without a fix, after which the receiver may have come back with a false one
    STEP = 0.06                         # m between two fixes that neither wheels nor a push explain: five times the noise of a good one
    PUSH = 1.0                          # m/s that somebody shoves the robot at most while the bumper feels it, guess
    OFF_WAY = 0.12                      # m: when its wheels have slipped, the fixes lack a piece of the way that they claim to have gone, give or take this
    TRACK = 0.02                        # m between two points of that way
    LEG = 0.15                          # m by wheels after which the move of the fixes is compared with that of the wheels
    WITNESSES = 4                       # so many spells of fixes with gaps between them, all for the same other place...
    NEAR = 0.20                         # ...outvote the wheels when it is no further off than this: less than its distance to any edge

    def __init__(self, x, y, heading):
        self.x, self.y, self.heading = x, y, heading
        self.unfixed = 0.0              # m driven since the last accepted fix
        self.last_fix = (x, y)          # own position at that moment
        self.trail = [(x, y)]           # the last few places with a good fix, 0.15 m apart
        self.rejected = 0
        self.nudged = False             # touched since the last accepted fix: it may stand somewhere else now
        self.unbroken = False           # since then the fixes have come without a jump
        self.against = []               # spells of rejected fixes while it stands still: [first t, last t, mean x, mean y, number]
        self.stuck = False              # the wheels have gone BASE and the fixes less than half of that, so slowly that no fix was rejected
        self._offset = None             # lawn heading minus motion sensor heading
        self._wheels = (0.0, 0.0)       # path by wheels alone
        self._anchor = None
        self._fresh = None              # fixes gathered after a restart
        self._seen = None               # the last fix, good or bad: t, place, and the path by wheels at that moment
        self._pushed = False            # touched since that one
        self._set_off()

    def restart(self):
        """Somebody has carried the robot: forget the place, keep the heading, and gather new fixes."""
        self._fresh, self._anchor, self.against, self.unbroken = [], None, [], False

    def _set_off(self):
        """The place is good here and now. From here on the wheels tell how it goes on, until the next good fix."""
        self._from, self._way = self.pos, [self._wheels]        # own place, and the way by wheels since then
        self._leg, self._ran, self._odd = self._seen, 0.0, (0.0, 0.0)   # the fix at the last comparison, m by wheels since, and the sum so far

    def _unexplained(self):
        """How far the fixes have moved by themselves: leg by leg, what is left of their move when the wheels' move is taken off."""
        if not self._leg:
            return self._odd
        (_, a, u), (_, b, v) = self._leg, self._seen
        x, y = off_way(b[0] - a[0], b[1] - a[1], v[0] - u[0], v[1] - u[1])
        return self._odd[0] + x, self._odd[1] + y

    def _slipped(self, x, y):
        """Would slipping wheels explain that it is at (x, y)? They have turned for nothing on one piece of the way, and the rest of the way is
        shifted by that. Where they slipped does not matter, nor what it has done since: it once drove 30 cm back before it stood still to
        compare, was no longer on the way that its wheels claimed, and called for help. But the fixes must have fallen behind while the wheels
        turned: when somebody carries the base antenna aside, they slide away on their own, and may well end on that way."""
        if math.hypot(*self._unexplained()) > self.OFF_WAY:
            return False
        dx, dy = (w - v - (q - f) for w, v, q, f in zip(self._wheels, self._way[0], (x, y), self._from))    # so much the fixes lack
        way = [*self._way, self._wheels]
        return any(math.hypot(b[0] - a[0] - dx, b[1] - a[1] - dy) < self.OFF_WAY for i, a in enumerate(way) for b in way[i:])

    def outvoted(self, seconds):
        """The robot has been standing still, and all fixes for so long agree with each other but not with its own estimate. That alone
        proves nothing: a receiver can stay with a false fix for minutes, and a base antenna that somebody has moved makes all of them
        wrong for good. It once believed them, and drove out of the lawn. So there must be a reason to doubt the wheels. The fixes have
        followed the robot all the time, without a jump, and they place it where slipping wheels would have left it; or
        somebody has touched it meanwhile. Or, under a tree, where the fix comes and goes, several spells name the same place close
        by: false ones are all different. Returns the place, or None."""
        if not self.against:
            return None
        t0, t1, x, y, _ = self.against[-1]
        if t1 - t0 >= seconds and self.unbroken and (self.nudged or self._slipped(x, y)):
            return x, y
        same = [q[2:4] for q in self.against if q[4] >= 3 and math.dist(q[2:4], (x, y)) < self.GATE]
        place = tuple(sum(v) / len(same) for v in zip(*same)) if len(same) >= self.WITNESSES else None
        return place if place and math.dist(place, self.pos) < self.NEAR else None

    def put(self, x, y):
        """Believe the fixes: the robot is there. The heading stays, the motion sensor has seen every turn."""
        self.x, self.y = x, y
        self.unfixed, self.last_fix, self.trail, self._anchor, self.against = 0.0, (x, y), [(x, y)], None, []
        self.nudged = False
        self._set_off()

    @property
    def knows(self):
        return self._fresh is None

    @property
    def pos(self):
        return self.x, self.y

    def to_lawn(self, fwd, left):
        c, s = math.cos(self.heading), math.sin(self.heading)
        return self.x + fwd * c - left * s, self.y + fwd * s + left * c

    def to_body(self, x, y):
        c, s = math.cos(self.heading), math.sin(self.heading)
        dx, dy = x - self.x, y - self.y
        return dx * c + dy * s, -dx * s + dy * c

    def set(self, x, y, heading, yaw):
        """The dock's mark tells the place to a few millimetres. No fix outvotes it but one that has agreed with it before."""
        self.x, self.y, self.heading, self._offset = x, y, heading, heading - yaw
        self.unfixed, self.last_fix, self._fresh, self._anchor, self.against = 0.0, (x, y), None, None, []
        self.nudged, self.unbroken = False, bool(self._seen) and math.dist(self._seen[1], (x, y)) < self.GATE
        self._set_off()

    def _follows(self, s):
        """Has this fix moved since the last one as the robot can have moved? After a gap it has to go on right where the wheels say. A
        false one would begin somewhere else, and could be taken for the true place of a robot whose wheels have slipped."""
        t, (x, y), (wx, wy) = self._seen or (s.t, s.fix, self._wheels)
        fx, fy, wx, wy = s.fix[0] - x, s.fix[1] - y, self._wheels[0] - wx, self._wheels[1] - wy
        self._seen = s.t, s.fix, self._wheels
        if s.t - t > self.PAUSE:
            return math.hypot(fx - wx, fy - wy) < self.STEP
        return math.hypot(*off_way(fx, fy, wx, wy)) < self.STEP + self.PUSH * (s.t - t) * self._pushed

    def update(self, s, handled=False):
        """handled: somebody may have hold of the robot, also where the bumper does not feel it."""
        if self._offset is None:
            self._offset = self.heading - s.yaw
        self.heading = wrap(s.yaw + self._offset)
        if s.speed > 0.001:
            self.against = []
        if s.bumper or handled:
            self.nudged = self._pushed = True
        if s.odom[0] or s.odom[1]:
            x, y = self.to_lawn(*s.odom)
            self._wheels = (self._wheels[0] + x - self.x, self._wheels[1] + y - self.y)
            if math.dist(self._wheels, self._way[-1]) > self.TRACK:
                self._way.append(self._wheels)
            self.x, self.y = x, y
            self.unfixed += math.hypot(*s.odom)
            self._ran += math.hypot(*s.odom)
        if s.fix is None:
            return
        self.unbroken = self._follows(s) and self.unbroken
        if self._ran > self.LEG or not self._leg:
            self._odd, self._leg, self._ran = self._unexplained(), self._seen, 0.0
        self._pushed = False
        if self._fresh is not None:
            self._fresh.append(s.fix)
            if len(self._fresh) == 11:  # the middle one of eleven, standing still
                self.x, self.y = (sorted(v)[5] for v in zip(*self._fresh))
                self._fresh, self.unfixed, self.last_fix, self.trail = None, 0.0, self.pos, [self.pos]
                self._set_off()
            return
        ex, ey = s.fix[0] - self.x, s.fix[1] - self.y
        if math.hypot(ex, ey) > self.GATE + self.GATE_PER_M * self.unfixed:
            self.rejected += 1          # a jump: more likely a false fix than a real move
            if s.speed > 0.001:
                return
            if not self.against or s.t - self.against[-1][1] > 0.5 or math.dist(self.against[-1][2:4], s.fix) > self.GATE:
                self.against.append([s.t, s.t, *s.fix, 1])
            else:
                _, _, x, y, n = q = self.against[-1]
                q[1:] = s.t, x + (s.fix[0] - x) / (n + 1), y + (s.fix[1] - y) / (n + 1), n + 1
            return
        self.against = []
        k = 0.6 if self.unfixed > 0.3 else 0.15
        self.x, self.y = self.x + k * ex, self.y + k * ey
        self.unfixed, self.last_fix = 0.0, self.pos
        self._set_off()
        self.unbroken, self.nudged = True, bool(s.bumper or handled)
        if math.dist(self.pos, self.trail[-1]) > 0.15:
            self.trail = [*self.trail[-3:], self.pos]
        self._trim(s.fix)

    def _trim(self, fix):
        """Compare the direction between two fixes with the direction by wheels, and take out the drift."""
        if self._anchor is None:
            self._anchor = fix, self._wheels
            return
        (fx, fy), (wx, wy) = self._anchor
        dx, dy = self._wheels[0] - wx, self._wheels[1] - wy
        if math.hypot(dx, dy) < self.BASE:
            return
        if math.dist(fix, (fx, fy)) < 0.5 * self.BASE:      # it stands there with its wheels turning. That tells nothing about the heading
            self.stuck, self._anchor = not self.nudged, (fix, self._wheels)
            return
        error = wrap(math.atan2(fix[1] - fy, fix[0] - fx) - math.atan2(dy, dx))
        self._offset += self.TRIM * max(-0.2, min(0.2, error))
        self._anchor = fix, self._wheels
