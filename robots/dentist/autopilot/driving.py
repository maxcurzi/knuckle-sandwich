"""Driving helpers shared by all states. The wheels steer +-50 degrees, so the robot cannot move straight sideways."""
import math

from .locate import wrap
from .messages import Command


AT_DOCK = ("park", "charge", "ready", "undock")     # where the dock is no obstacle
ON_MAT = ("back in", "empty", "pull away")          # where the mat is none, as long as it does not turn. The heaps on it always are


class Driving:
    def _room(self, x, y, turns=False):
        """Metres to the nearest hard limit for the axis at (x, y)."""
        return self.lawn.room(x, y, soft=False, on=("dock",) if self.state in AT_DOCK else ("mat",) if self.state in ON_MAT and not turns else ())

    def _steer(self, heading, fwd, left=0.0):
        """Drive with a wanted heading; turn on the spot first when it is far off. Too close to an edge the interlocks allow no
        turning, not even a little on the way, so it has to make room first."""
        if self._room(*self.where.pos, True) < -0.5 * self.cfg.fence_slack:
            return self._make_room()
        e = wrap(heading - self.where.heading)
        if abs(e) > 0.35 or (abs(e) > 0.05 and not fwd):
            return self._spin(e)
        most = 0.8 * abs(fwd) * math.tan(self.cfg.steer_limit)
        return Command(fwd=fwd, left=max(-most, min(most, left)), turn=2.0 * e if fwd else 0.0)

    def _spin(self, angle):
        if self._room(*self.where.pos, True) < -0.5 * self.cfg.fence_slack:
            return self._make_room()
        return Command(turn=math.copysign(min(self.cfg.turn_rate, 0.15 + 3 * abs(angle)), angle))

    def _make_room(self):
        """Too close to an edge to turn: a corner would swing over it. Slide away from it first, without turning, and a little further
        than the interlock wants: else that holds it again as soon as it sets off."""
        ways = [(f, w) for f in (0.05, -0.05) for w in (0.05, 0.0, -0.05)]
        return Command(*max(ways, key=lambda q: self._room(*self.where.to_lawn(*q))))

    def _face(self, heading):
        """Turn to a heading; None when there."""
        e = wrap(heading - self.where.heading)
        return None if abs(e) < 0.05 else self._spin(e)

    def _ease(self, fwd, left, most=0.0):
        """Creep a short way ahead or back, without turning, taking out the sideways error on the way; None when there."""
        if abs(fwd) < 0.001:
            return None
        v = math.copysign(min(most or self.cfg.creep_speed, max(0.008, 1.5 * abs(fwd))), fwd)
        most = 0.8 * abs(v) * math.tan(self.cfg.steer_limit)
        return Command(fwd=v, left=max(-most, min(most, 1.2 * left * abs(v / fwd))))

    def _go(self, s, place, then):
        """Set off for a place; False when the map has no way there. The caller must deal with False."""
        here = self.where.pos
        path = self.lawn.route(here, place[:2])
        if path is None and (then != "search" or self.lawn.route(here, self.dock[:2]) is None):
            path = self.lawn.route(here, place[:2], soft=False)     # on the way home, or shut in: through its own "no fix" marks
        if path is None:
            return False
        length = sum(math.dist(p, q) for p, q in zip([here, *path], path))
        self.path, self.then, self.final = path, then, place
        self.due = s.t + 3 * length / self.cfg.travel_speed + 30
        self._to("travel", s)
        return True

    def _must_go(self, s, place, then):
        """For the dock: forget the objects noted earlier if need be, three times, else call for help."""
        if not self._go(s, place, then):
            self.late += 1
            self.lawn.forget("object")
            if self.late > 3 or not self._go(s, place, then):
                self.locks.latch("no way home")

    def _travel(self, s, _):
        if not self.path:               # "late" goes on counting: the porch is not the dock yet
            self.back_outs = 0
            self._to(self.then, s)
            return Command()
        if s.t > self.due:              # something keeps it from getting there
            self._no_progress(s)
            return Command()
        fwd, left = self.where.to_body(*self.path[0])
        d = math.hypot(fwd, left)
        # Out of a margin it has to go the whole way: else the next stretch leads through it, and the interlock holds it there.
        if d < (0.02 if self._room(*self.where.pos) < 0 else 0.04 if len(self.path) == 1 else 0.08):
            self.path.pop(0)
            return Command()
        return self._steer(self.where.heading + math.atan2(left, fwd), min(self.cfg.travel_speed, max(0.05, d)))
