"""The states that deal with one weed: close in, look, cover, pull, back off, check."""
import math
from dataclasses import replace

from .messages import Command
from .tools import treatment


class Weeding:
    def _close_in(self, s, age):
        """Bring the plant to the near end of the picture."""
        c = self.cfg
        for d in s.detections:          # keep the spot fresh while the plant is in view
            if math.dist(d, self.spot) < 0.06:
                self.spot = tuple(a + 0.2 * (b - a) for a, b in zip(self.spot, d))
        fwd, left = self.spot
        if age > 25:
            self.log.close(self.target, "no way", s.t)
            self._to("search", s)
            return Command()
        if math.hypot(fwd, left) < 0.12:
            return self._ease(-0.1, 0.0)
        if abs(left) > 0.05 + 0.7 * max(0.0, fwd - c.near_look):
            return self._spin(math.atan2(left, fwd))    # too far to the side: turn towards it
        go = fwd - c.near_look
        if abs(go) < 0.004:
            self._to("look", s)
            return Command()
        return self._ease(go, left)

    def _stare(self, s, expected, reach=0.06):
        """Collect still frames. None while looking, then (share of frames with the plant, mean position). Further out than usual only
        what the list does not know as another plant."""
        if s.speed < self.cfg.still:
            hit = [d for d in s.detections if math.dist(d, expected) < 0.06 or math.dist(d, expected) < reach
                   and self.log.near(*self.where.to_lawn(*d), self.cfg.match) in (None, self.target)]
            self.frames.append(min(hit, key=lambda d: math.dist(d, expected)) if hit else None)
        if len(self.frames) < self.cfg.look_frames:
            return None
        seen = [f for f in self.frames if f]
        mean = tuple(sum(v) / len(seen) for v in zip(*seen)) if seen else expected
        return len(seen) / len(self.frames), mean

    def _look(self, s, _):
        """Stand still and measure the crown."""
        found = self._stare(s, self.spot)
        if found is None:
            return Command()
        share, self.spot = found
        self.target.looks += 1
        if share < self.cfg.look_share:
            self.log.close(self.target, "pulled" if self.target.got and not self.target.there else "doubtful", s.t)
            self._to("search", s)
        else:
            self._to("cover", s)
        return Command()

    def _cover(self, s, _):
        """The last stretch, blind, by wheels and grass texture."""
        go = self._ease(*self.spot)
        if go:
            return go
        self.pull = treatment(self.cfg.tool, self.cfg)
        self._to("pull", s)
        return Command()

    def _pull(self, s, _):
        """One treatment. After a stop in the middle of it, "recover" comes here too and finishes the work."""
        c = self.pull.step(replace(s, t=s.t - self.held_up))        # its clocks stand still while the lamps flash
        if not self.pull.result:
            return c
        result, packed = self.pull.result, self.pull.packed
        if result == "stuck":
            self.locks.latch("pull stuck: " + self.pull.phase)
            return Command(foot="hold", paddle="hold")
        if result == "full" and not self.load and self.empties:     # not after a loss of power: then it does not know what is in there
            self.locks.latch("the bin does not get empty")
            return Command(foot="hold", paddle="hold")
        if packed is not None:
            self.load += 1
            self.target.got = True
        self.full = result == "full" or self.load >= self.cfg.max_weeds or packed is not None and packed < self.cfg.full_deg
        self.pulls += result not in ("full", "too steep", "uneven")
        self.target.tries += result not in ("full", "leaning")      # then the screw has not been near it
        self.streak = self.streak + 1 if result == "too firm" else 0 if result == "ok" else self.streak
        self.uneven = self.uneven + 1 if result == "uneven" else 0
        if self.uneven >= self.cfg.uneven_max:
            self.locks.latch("the foot does not close")
            self.log.close(self.target, "uneven", s.t)      # else a press of start sends it back to the same place
        self.leaning = self.leaning + 1 if result == "leaning" else 0
        if self.leaning >= self.cfg.leaning_max:
            self.locks.latch("the screw does not stand up")
        self.spot = (0.0, 0.0)
        self._to("back off", s)
        return Command()

    def _back_off(self, s, age):
        """Back up until the hole is in view; less far when the edge of the lawn is behind."""
        go = self._ease(self.spot[0] - self.cfg.check_back, 0.0)
        if self.spot[0] > self.cfg.near_look and self.lawn.room(*self.where.to_lawn(-0.02, 0.0), soft=False) < 0:
            go = None
        if go and age < 8:
            return go
        self._to("check", s)
        return Command()

    def _check(self, s, _):
        """Is the plant gone, and does nothing lie there? If not, try once more with a fresh look. What is still there after that goes on
        the list for a person."""
        found = self._stare(s, self.spot, 0.13)     # a weed that fell off lies somewhere around the hole
        if found is None:
            return Command()
        w, gone, result = self.target, found[0] < self.cfg.look_share, self.pull.result
        w.there = not gone
        if gone and w.got:              # it counts as pulled only when something came up
            self.log.close(w, "pulled", s.t)
        elif result in ("too firm", "too steep"):
            self.log.close(w, result, s.t)
        elif gone:
            self.log.close(w, "doubtful", s.t)
        elif w.tries >= self.cfg.tries:
            self.log.close(w, "uneven" if result == "uneven" else "left", s.t)
        if self.streak >= self.cfg.firm_streak:
            self.firm = s.t
            self._home(s, "soil too firm")
        elif self.full:
            self._to_mat(s)
        elif w.status == "seen":
            self.spot = found[1]
            self._to("close in", s)
        else:
            self._to("search", s)
        return Command()
