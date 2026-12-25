"""The robot's list of plants: where they were seen and what became of them."""
import math
from dataclasses import dataclass

OPEN = "seen"                           # still to be pulled

@dataclass(slots=True)
class Weed:
    x: float
    y: float
    hits: int = 1
    status: str = "new"                 # new, seen, edge, pulled, lying, left, too firm, too steep, uneven, doubtful, no way
                                        # lying: the screw brought something up, but something green is still there. It fell off, or was missed
    tries: int = 0
    looks: int = 0
    got: bool = False                   # something came up from here and went into the bin
    there: bool = False                 # the check after a pull still saw it. When the next look does not, it lies beside the picture
    since: float = 0.0

    @property
    def pos(self):
        return self.x, self.y

class WeedLog:
    def __init__(self, cfg):
        self.cfg, self.weeds = cfg, []

    def near(self, x, y, radius):
        best = min(self.weeds, key=lambda w: (w.x - x) ** 2 + (w.y - y) ** 2, default=None)
        return best if best and math.hypot(best.x - x, best.y - y) < radius else None

    def sight(self, x, y, lawn, t):
        """Note one sighting at lawn position (x, y). What lies on the mat has been pulled already."""
        if lawn.on("mat", x, y):
            return
        w = self.near(x, y, self.cfg.match)
        if w is None:
            self.weeds.append(Weed(x, y, since=t))
            return
        w.hits += 1
        if w.status in ("new", OPEN, "edge"):
            k = max(0.1, 1 / w.hits)
            w.x, w.y = w.x + k * (x - w.x), w.y + k * (y - w.y)
        if w.status == "new" and w.hits >= self.cfg.hits_needed:
            w.status = OPEN if lawn.room(w.x, w.y, soft=False) >= 0 else "edge"
        elif w.status in ("pulled", "lying") and w.hits >= 2 * self.cfg.hits_needed:        # thought to be gone, but there it is
            w.status = OPEN if w.tries < self.cfg.tries and w.looks < 4 else "lying"        # 4: not for ever after something that only looks green
        elif w.status == "doubtful" and w.looks < 2 and w.hits >= 2 * self.cfg.hits_needed:
            w.status = OPEN             # looked empty last time; give it one more look

    def close(self, w, status, t):
        """Whatever the reason to give it up: when something came up from there and something is still there, it lies on the lawn."""
        w.status, w.hits, w.since = "lying" if w.got and status != "pulled" else status, 0, t

    def next(self, pos, reach):
        """The nearest plant still to be pulled within reach."""
        best, far = None, reach
        for w in self.weeds:
            if w.status == OPEN:
                d = math.hypot(w.x - pos[0], w.y - pos[1])
                if d < far:
                    best, far = w, d
        return best

    def left_over(self):
        """What a person has to do by hand: (x, y, status), the ones that may lie on the lawn first. Not those that only looked like a weed."""
        rest = [w for w in self.weeds if w.status not in ("new", "pulled") and (w.status != "doubtful" or w.tries)]
        return [(w.x, w.y, w.status) for w in sorted(rest, key=lambda w: w.status != "lying")]

    def count(self, *status):
        return sum(w.status in status for w in self.weeds)
