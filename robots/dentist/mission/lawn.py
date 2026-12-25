"""The lawn used for all runs, and the plants, lookalikes and objects scattered on it for one seed."""
import math

import numpy as np
from shapely.geometry import LineString, Point, Polygon

OUTLINE = [(0, 0), (13.5, -0.8), (19, 3.2), (18.4, 11.2), (12.9, 16.0), (6.0, 15.0), (5.0, 10.8), (0.4, 10.0)]
BED = [(7.6, 4.2), (10.2, 3.9), (11.4, 5.4), (10.3, 7.0), (8.2, 6.6)]
TRUNK = (14.6, 9.6, 0.18)               # x, y, radius
CANOPY = 2.0                            # m around the trunk with a poor position fix
DOCK = (1.2, 0.40, -math.pi / 2)        # x, y, heading of the parked robot
ALONG = math.atan2(OUTLINE[1][1], OUTLINE[1][0])        # direction of the edge with the dock and the mat
DROP = (4.8 * math.cos(ALONG), 4.8 * math.sin(ALONG), ALONG + math.pi / 2)      # middle of the mat's side on that edge, looking into the lawn
MAT = (5.6, 1.0)                        # m along the edge and inward, see [drop] in ../params.toml


class Lawn:
    def __init__(self, a, seed, mat=MAT):
        rng = np.random.default_rng([seed, 1])
        self.outline, self.bed = Polygon(OUTLINE), Polygon(BED)
        self.trunk = Point(TRUNK[:2]).buffer(TRUNK[2], 64)
        self.ground = self.outline - self.bed - self.trunk
        self.area = self.ground.area
        # The owner lays the mat where the map says, more or less.
        x, y = np.array(DROP[:2]) + np.random.default_rng([seed, 8]).normal(0, a["drop"]["laid_mm"] / 1000, 2)
        c, s = math.cos(DROP[2]), math.sin(DROP[2])
        half = mat[0] / 2
        self.mat = Polygon([(x + f * c - w * s, y + f * s + w * c) for f, w in ((0, half), (mat[1], half), (mat[1], -half), (0, -half))])
        n = int(rng.integers(a["lawn"]["weeds"][0], a["lawn"]["weeds"][1] + 1))
        self.xy = self._scatter(rng, n, a["lawn"])
        lo, hi = a["crown"]["radius_mm"]
        self.crown = rng.uniform(lo, hi, n) / 1000
        self.recall = np.where(rng.random(n) < a["camera"]["easy_plants"], a["camera"]["recall_easy"], a["camera"]["recall_hard"])
        k = rng.poisson(a["lawn"]["lookalikes_per_m2"] * self.area)
        self.lookalikes = self._scatter(rng, k, a["lawn"] | {"clustered": 0.0})
        self.objects = self._scatter(rng, a["lawn"]["unmapped_objects"], a["lawn"] | {"clustered": 0.0}, 1.2)
        survey, sd = np.random.default_rng([seed, 3]), a["lawn"]["map_error_mm"] / 1000
        self.told = {k: [tuple(q) for q in np.array(v) + survey.normal(0, sd, np.shape(v))]     # what the robot is told
                     for k, v in (("outline", OUTLINE), ("bed", BED), ("trunk", [TRUNK[:2]]))}
        k = a["position"]["hedge_edge"]
        self.hedge, self.hedge_m = LineString(OUTLINE[k:k + 2]), a["position"]["hedge_m"]

    def _scatter(self, rng, n, a, inset=0.0):
        x0, y0, x1, y1 = self.outline.bounds
        home = [DOCK[:2]]
        clumps = [rng.uniform((x0, y0), (x1, y1)) for _ in range(max(2, n // 12))]
        out = []
        while len(out) < n:
            if rng.random() < a["clustered"]:
                p = clumps[rng.integers(len(clumps))] + rng.normal(0, a["clump_spread_m"], 2)
            else:
                p = rng.uniform((x0, y0), (x1, y1))
            q = Point(p)
            ok = self.ground.contains(q) and self.ground.boundary.distance(q) > inset and (not inset or self.mat.distance(q) > 0.1)
            if ok and all(math.dist(p, o) > a["least_spacing_m"] for o in out) and all(math.dist(p, h) > 0.3 + inset for h in home):
                out.append(tuple(p))
        return np.array(out).reshape(-1, 2)
