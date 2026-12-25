"""The simulated robot: true motion, mechanism, soil, battery, and the sensor messages it sends to the autopilot."""
import math

import numpy as np
from shapely.geometry import Point, Polygon

from autopilot import Command, Config, Senses
from autopilot.pilot import VOLTS
from autopilot.safety import Button
from crown import grip
from lawn import CANOPY, DOCK, DROP, TRUNK

G = 9.81


def servo_watts(spec, torque, rpm):
    """Supply power of a servo from its stall and no-load figures: a plain brushed-motor line, with chopped voltage."""
    load = min(1.0, torque / spec["stall"])
    duty = min(1.0, abs(rpm) / spec["no_load_rpm"] + load)
    return spec["volts"] * duty * (spec["no_load_a"] + (spec["stall_a"] - spec["no_load_a"]) * load)


class Robot:
    def __init__(self, p, a, lawn, seed, crown_error, aged=False, soil=None):
        self.p, self.a, self.lawn = p, a, lawn
        self.rng, self.stock = np.random.default_rng([seed, 2]), []
        self.kpa = soil or a["pull"]["soil_kpa"]
        self.places = {k: p["bin"][k] for k in ("pack", "half", "out")} | {"front": 0.0}
        self.x, self.y, self.heading = DOCK
        self.v = [0.0, 0.0, 0.0]
        self.pattern, self.resteer = "roll", 0.0
        self.foot, self.paddle, self.carriage, self.turns = 0.0, p["bin"]["pack"], 0.0, 0.0
        self.amps, self.t = 0.0, 0.0
        self.lit, self.silent = 0.0, 0.0        # s since the motors' supply came on; s since the servos' last answer
        self.hand, self.button = False, Button(Config.load(p))      # a person holds the start button; the controller's count of presses
        self.bin, self.disc, self.aboard, self.dumped, self.fallen = 0.0, 0.0, 0, 0, 0     # soil and plants in ml; turns of the release disc; plants
        self.wh = dict.fromkeys(("electronics", "drive", "steering", "spindle", "lift", "foot and paddle"), 0.0)
        self.full = p["battery"]["wh"] * (p["battery"]["aged"] if aged else 1.0)
        self.ohm = a["battery"]["ohm_aged" if aged else "ohm"]
        self.used = 0.0
        self.watts = 0.0
        # Crown error: the part of the camera, after taking out what the blind stretch adds.
        blind = a["drive"]["texture_error"] * a["camera"]["blind_mm"]
        cam = math.sqrt(max(0.0, crown_error ** 2 - blind ** 2 / 2)) / 1000
        n, own = len(lawn.xy), a["crown"]["own_share"]
        self.own_error = self.rng.normal(0, cam * math.sqrt(own), (n, 2))
        self.look_sigma = cam * math.sqrt(1 - own)
        self.look_error = self.rng.normal(0, self.look_sigma, (n, 2))
        self.standing, self.bare = np.ones(n, bool), np.zeros(n, bool)      # bare: leaves gone, root still there
        # What goes wrong now and then has its own dice, so that a new kind of trouble does not change everything else.
        self.dice = np.random.default_rng([seed, 7])
        self.spin_until, self.shove = 0.0, None             # wheels spinning; pushed: (until, m/s along x, m/s along y)
        self.hole = None                # stuck: the direction in which it gets out, 1 ahead, -1 back, 0 not at all
        self.mains, self.low, self.away = True, None, 0.0   # power at the dock; (x, y, until) of a low thing in front of it; distance from the dock
        self.cargo, self.plug_is_weed = [], False           # for each plug in the bin, and for the one on the screw: a weed, or only turf?
        self.ground = {}                # weeds on the ground, by their row in self.plants: [really on the mat?, has the robot been clear of it?]
        self.heap_touches = self.off_mat = self.regripped = 0       # weeds on the mat it has driven over; weeds swept out beside the mat
        self.pull_log = []              # one entry per time the screw reached its depth or gave up
        self.plants = np.vstack([lawn.xy, lawn.lookalikes])
        self.n, self.m = n, len(self.plants)        # real ones first, then lookalikes, then pulled ones that lie on the ground
        self.covered = np.array([lawn.mat.contains(Point(q)) for q in self.plants])
        self.shown = np.zeros(len(self.plants), bool)       # visible during the present pass?
        self.last_view = np.full(len(self.plants), -1e9)
        self.ever_seen = np.zeros(n, bool)
        self.soil_now = None
        self.fix_ok, self.fix_until, self.fix_bias, self.shaded = False, 0.0, (0.0, 0.0), False
        self.pending = 0.0              # plug on the coil, ml
        self.wedged = False             # a stiff root stands between paddle and back door
        self.bin_peak = 0.0
        self.passed = np.zeros(n, bool)         # was in the camera's view at least once
        self.wander = [self.noise(a["position"]["wander_mm"] / 1000) for _ in range(2)]
        self.mark_bias = np.random.default_rng([seed, 6]).normal(0, a["dock"]["mark_bias_mm"] / 1000, 2)
        self.contact = True             # stands on the dock with both charging strips against its springs
        self.dock_s = 0.0               # how long the body has overlapped the dock's posts
        self.uneven = np.random.default_rng([seed, 5]).random(len(self.plants)) < a["pull"]["uneven"]
        self.closes = True              # the ground here lets the foot close
        self.unevens = set()            # plants where it did not
        self.yaw_error, self.yaw_rate = 0.0, math.radians(self.rng.normal(0, a["position"]["yaw_drift_deg_per_min"])) / 60
        self.slip, self.texture = a["drive"]["slip_mean"], 0.0
        self.visit = self.touch = None
        self.closest, self.outside_s = 9.0, 0.0             # body to the nearest hard edge
        self.edges = lawn.ground.boundary
        self.at_rest, self.lean = False, 2.0
        fov = [math.tan(math.radians(p["camera"][k]) / 2) for k in ("fov_across_deg", "fov_along_deg")]
        self.view = p["camera"]["height"] / 1000, math.radians(p["camera"]["tilt_deg"]), *fov

    def noise(self, sd):
        """One normal random number; drawn in blocks, which is much faster than one by one."""
        if not self.stock:
            self.stock = self.rng.normal(size=20000).tolist()
        return sd * self.stock.pop()

    # ---- mechanism and motion -------------------------------------------------------------------------------
    def step(self, c, dt):
        """Carry out one safe command for dt seconds. The servos hang behind the motors' switch: without it they neither move
        nor answer, and after it has closed they need a moment."""
        self.t += dt
        self.lit = self.lit + dt if c.power else 0.0
        answers = self.lit > self.a["servos"]["answer_s"] - 1e-9
        self.silent = 0.0 if answers else self.silent + dt
        if c.limp or not answers:
            c = Command(foot="hold", paddle="hold", power=c.power)
        p, a = self.p, self.a
        watts = dict.fromkeys(self.wh, 0.0)
        volts12 = self._volts() / p["servos"]["spindle"]["volts"]

        # Driving. A change of wheel pattern takes a moment with the robot standing still.
        pattern = "spin" if c.turn and not (c.fwd or c.left) else "radial" if c.foot == "down" else "roll"
        if pattern != self.pattern and (c.drives or pattern == "radial"):
            self.pattern, self.resteer = pattern, a["drive"]["resteer_s"]
            self.wh["steering"] += a["drive"]["resteer_j"] / 3600
            self.used += a["drive"]["resteer_j"] / 3600 / p["battery"]["converter"]
        want = [c.fwd, c.left, c.turn] if self.resteer <= 0 else [0.0, 0.0, 0.0]
        self.resteer -= dt
        side = abs(want[0]) * math.tan(math.radians(p["wheel"]["steer_limit_deg"]))
        want[1] = max(-side, min(side, want[1]))
        reach = math.hypot(p["wheel"]["x"], p["wheel"]["y"]) / 1000
        for i, most in enumerate((a["drive"]["accel"] * dt, a["drive"]["accel"] * dt, a["drive"]["accel"] / reach * dt)):
            self.v[i] += max(-most, min(most, want[i] - self.v[i]))
            if abs(self.v[i]) < 1e-9:
                self.v[i] = 0.0
        fwd, left, turn = (v * dt for v in self.v)
        rolled = math.hypot(fwd, left)
        odom = (0.0, 0.0)
        if rolled:
            slow = rolled / dt < 0.1
            self.slip += rolled / 0.5 * (a["drive"]["slip_mean"] - self.slip) + a["drive"]["slip_spread"] * self.noise(math.sqrt(2 * rolled / 0.5))
            keep = 1 - self.slip
            drift = a["drive"]["side_slip"] * rolled * (1 if self.yaw_rate > 0 else -1)
            if self.dice.random() < a["drive"]["spins_per_hour"] * dt / 3600:
                self.spin_until = self.t + self.dice.uniform(*a["drive"]["spin_s"])
            if self.t < self.spin_until:
                keep, drift = 0.1, 0.0
            if self.hole is None and self.dice.random() < a["drive"]["holes_per_hour"] * dt / 3600:
                self.hole = (-1 if fwd > 0 else 1) * (self.dice.random() < a["drive"]["hole_back"])
            if self.hole is not None:
                if self.hole * fwd > 0:
                    self.hole = None
                else:
                    keep, drift = 0.0, 0.0
            tf, tl = fwd * keep, left * keep + drift
            if tf > 0 and self._at_posts():
                tf = tl = 0.0
            odom = (tf * (1 + self.texture), tl * (1 + self.texture)) if slow else (fwd, left)
            cs, sn = math.cos(self.heading), math.sin(self.heading)
            self.x += tf * cs - tl * sn
            self.y += tf * sn + tl * cs
        self.heading += turn
        if self.shove:
            until, vx, vy = self.shove
            things = [*self.lawn.objects, *([self.visit[:2]] if self.visit else [])]        # it stops at them, and at the dock's posts
            held = self._at_posts()
            for _ in range(20):
                to = self.x + vx * dt / 20, self.y + vy * dt / 20
                free = math.dist(to, TRUNK[:2]) > TRUNK[2] + 0.1 and all(math.dist(to, q) > 0.2 for q in things)
                if free:
                    self.x, self.y = to
                if not free or self._at_posts() and not held:
                    self.shove = None
                    break
            if self.t >= until:
                self.shove = None
        speed = math.hypot(self.v[0], self.v[1]) + abs(self.v[2]) * reach
        if speed:
            mass = (p["body"]["target_mass"] + self.bin * 1.3) / 1000
            force = mass * G * (a["drive"]["rolling"] + a["drive"]["slope"])
            r = p["wheel"]["d"] / 2000
            watts["drive"] = 4 * servo_watts(p["servos"]["small"], force * r / 4, speed / r * 60 / math.tau)

        # Foot crank and paddle. The pile in front of the paddle stops it when it packs.
        moving = 0.0
        if c.foot != "hold":
            goal = 1.0 if c.foot == "down" else 0.0
            if goal and not self.foot:
                d = np.hypot(*(self.plants[:self.m] - (self.x, self.y)).T)
                i = int(np.argmin(d))
                self.closes = not (d[i] < 0.06 and self.uneven[i])
                if not self.closes:
                    self.unevens.add(i)
            if goal != self.foot:
                self.foot += max(-dt / a["pull"]["foot_s"], min(dt / a["pull"]["foot_s"], goal - self.foot))
                moving += a["pull"]["foot_w"]
        if c.paddle != "hold":
            goal = self.places[c.paddle]
            if c.paddle == "pack":
                goal = min(goal, self.places["out"] * (1 - self.bin / a["pull"]["packed_ml"]), 16.0 if self.wedged else goal)
            most = a["pull"]["paddle_deg_s"] * dt
            before, self.paddle = self.paddle, self.paddle + max(-most, min(most, goal - self.paddle))
            if self.paddle != before or c.paddle == "pack" and self.bin:
                moving += a["pull"]["paddle_w"]
            if self.paddle > self.places["out"] - 2 >= before and self.bin:      # one stroke out of the door
                stay = self.rng.binomial(self.aboard, a["pull"]["left_behind"]) if self.aboard else 0
                for weed in self.cargo[stay:]:
                    behind, side = self.dice.uniform(*a["drop"]["behind_mm"]), self.dice.normal(0, a["drop"]["side_mm"])
                    self._land(weed, -p["body"]["length"] / 2000 - behind / 1000, side / 1000, True)
                self.dumped, self.cargo = self.dumped + self.aboard - stay, self.cargo[:stay]
                self.bin, self.aboard, self.wedged = self.bin * stay / max(1, self.aboard), stay, False
        watts["foot and paddle"] = moving
        self.bin_peak = max(self.bin_peak, self.bin)

        self._pull(c, dt, volts12, watts)
        watts["electronics"] = sum(p["electronics_w"].values())
        direct = ("spindle", "lift")
        self.watts = sum(w / (1 if k in direct else p["battery"]["converter"]) for k, w in watts.items())
        d = p["dock"]
        ahead, side, off = self._at_dock()
        aside = side + d["contacts"] / 1000 * math.sin(off)         # there, where the contacts are, and not at the screw
        self.contact = abs(ahead) < d["along"] / 1000 and abs(aside) < d["side"] / 1000 and abs(off) < math.radians(d["yaw_deg"])
        if self.contact and self.mains:
            self.used = max(0.0, self.used - self._charging() * dt / 3600)
        else:
            for k, w in watts.items():
                self.wh[k] += w * dt / 3600
            self.used += self.watts * dt / 3600
        self._measure_edges(dt, speed)
        self._measure_heaps(speed)
        return self._senses(odom, speed, dt)

    def _pull(self, c, dt, volts12, watts):
        """Carriage, screw and what the soil says. Torques are those at the servo; the force laws come from ../pull."""
        p, a, s = self.p, self.a["pull"], self.p["servos"]
        gap, full, gear = p["lift"]["stroke_on_mast"] - p["screw"]["depth"], p["pull"]["to"], p["screw"]["gear"]
        depth = self.carriage - gap
        in_soil = depth > 0 and self.foot == 1
        torque, push = 0.0, 0.0
        if in_soil and self.soil_now is None and c.rpm > 0:
            self.soil_now = dict(kpa=self.kpa * math.exp(self.rng.normal(0, a["soil_spread"])), deepest=0.0,
                                 stone=self.rng.uniform(5, full) if self.rng.random() < a["stone"] else 1e9)
        soil = self.soil_now
        if soil and in_soil:
            if c.rpm > 0:
                torque = 9.0 if depth > soil["stone"] else a["servo_nm_per_kpa"] * soil["kpa"] * depth / full
                if soil["kpa"] > a["holds_up_to_kpa"] and depth > a["slips_from_mm"]:
                    self.heading += math.radians(a["slips_deg_s"]) * dt     # too firm: the soil turns the robot instead
            elif c.rpm < 0:
                torque = 0.5 * a["servo_nm_per_kpa"] * soil["kpa"] * depth / full
            if c.feed < 0 and not c.rpm:
                push = a["lift_n_per_kpa"] * soil["kpa"] * max(0.0, 1 - (soil["deepest"] - depth) / 20) + 10
        elif c.rpm:
            torque = 0.1
        # Speeds the servos can hold at this voltage and load.
        spindle, screw_top = s["spindle"], s["spindle"]["no_load_rpm"] / gear
        stalled = bool(c.rpm) and torque >= min(c.torque, spindle["stall"] * volts12)
        rpm = 0.0 if stalled or not c.rpm else math.copysign(min(abs(c.rpm), screw_top * (volts12 - torque / spindle["stall"])), c.rpm)
        held = min(torque, c.torque) if c.rpm else 0.0
        self.amps = spindle["no_load_a"] + (spindle["stall_a"] - spindle["no_load_a"]) * held / spindle["stall"] if c.rpm else 0.0
        if c.rpm:
            watts["spindle"] = servo_watts(spindle, held, rpm * gear)
        self.turns += rpm * dt / 60
        feed = 0.0 if c.feed > 0 and stalled and in_soil else c.feed
        if feed and not (feed < 0 and self.carriage <= 0):
            lead = p["lift"]["lead"]
            twist = push / 2 * lead / 1000 / (math.tau * a["screw_efficiency"]) + 0.02
            most = s["lift"]["no_load_rpm"] * (volts12 - twist / s["lift"]["stall"]) / 60 * lead if twist <= c.lift_torque else 0.0
            feed = max(-most, min(most, feed))
            watts["lift"] = 2 * servo_watts(s["lift"], twist, abs(feed) / lead * 60)
            self.carriage = max(0.0, min(p["lift"]["stroke_on_mast"], self.carriage + feed * dt))
        if soil:
            depth = self.carriage - gap
            soil["deepest"] = max(soil["deepest"], depth)
            if depth < -1:              # out again: did the plant come with it?
                self._settle(soil)
                self.soil_now = None
        if self.pending and self.carriage < 1 and c.rpm < 0:        # the disc walks down the screw and pushes the weed out
            self.disc -= rpm * dt / 60
            if self.disc > 0.95 * p["screw"]["release_turns"]:
                if self.rng.random() < a["falls"]:
                    self.fallen += 1
                    self._land(self.plug_is_weed, *self.dice.normal(0, a["falls_mm"] / 1000, 2), False)
                else:
                    self.bin, self.aboard, self.cargo = self.bin + self.pending, self.aboard + 1, [*self.cargo, self.plug_is_weed]
                    self.wedged = self.wedged or self.rng.random() < a["wedges"]
                self.pending = self.disc = 0.0

    def _settle(self, soil):
        a, p = self.a["crown"], self.p
        full = soil["deepest"] > 0.95 * p["pull"]["to"]
        d = self.lawn.xy - (self.x, self.y)
        d[~self.standing] = 9.0
        i = int(np.argmin(np.hypot(*d.T)))
        off = float(np.hypot(*d[i]))
        entry = dict(t=round(self.t, 1), full=full, plant=i if off < 0.05 else -1, off_mm=1000 * off, won=False)
        if off < 0.05:
            c, s = math.cos(self.heading), math.sin(self.heading)
            entry["dx_mm"], entry["dy_mm"] = 1000 * float(d[i] @ (c, s)), 1000 * float(d[i] @ (-s, c))
        if full:
            self.pending = self.rng.uniform(*self.a["pull"]["plug_ml"])
            entry["won"] = bool(off < 0.05 and self.rng.random() < a["root_holds"] * grip(off, self.lawn.crown[i], p["screw"]["inside_d"] / 2000))
            self.plug_is_weed = entry["won"]
            for k, (on_mat, _) in list(self.ground.items()):        # a loose one: the coil may take it up or not
                if not on_mat and math.dist(self.plants[k], (self.x, self.y)) < 0.05 and self.dice.random() < self.a["pull"]["loose_grip"]:
                    self.plants[k], self.plug_is_weed, self.regripped = 1e6, True, self.regripped + 1
                    del self.ground[k]
            if entry["won"]:
                self.standing[i] = False
            elif off < p["screw"]["outside_d"] / 2000 + self.lawn.crown[i] and self.rng.random() < a["cut_off"]:
                self.bare[i] = True
        self.pull_log.append(entry)
        # The next look is a new one: the plant has been pressed and may or may not show.
        self.shown[:] = False
        self.last_view[:] = -1e9

    def _land(self, weed, fwd, left, on_mat):
        """A pulled plant comes to lie on the ground, where the camera can see it again. A plug of nothing but turf does not count."""
        c, s = math.cos(self.heading), math.sin(self.heading)
        x, y = self.x + fwd * c - left * s, self.y + fwd * s + left * c
        there = self.lawn.mat.contains(Point(x, y))
        self.off_mat += on_mat and not there        # swept out beside it: such a weed lies on the lawn like one that fell off
        if weed:
            on_mat = on_mat and there
            self.ground[len(self.plants)] = [on_mat, False]
            self.plants, self.shown, self.last_view = np.vstack([self.plants, (x, y)]), np.append(self.shown, False), np.append(self.last_view, -1e9)

    @property
    def lying(self):
        """Places of the pulled weeds that lie on the lawn, not on the mat."""
        return [tuple(self.plants[k]) for k, (on_mat, _) in self.ground.items() if not on_mat]

    # ---- battery --------------------------------------------------------------------------------------------
    def _rest(self):
        """Voltage without any current."""
        left = max(0.0, 1 - self.used / self.full)
        (s0, v0), (s1, v1) = next(q for q in zip(VOLTS, VOLTS[1:]) if left <= q[1][0])
        return v0 + (v1 - v0) * (left - s0) / (s1 - s0)

    def _charging(self):
        """Watts into the pack: what the charger has left over for it, until the voltage reaches the limit. From then on the current falls."""
        rest, b = self._rest(), self.a["battery"]
        return max(0.0, min(b["charger_w"] - self.watts, (b["charger_v"] - rest) / self.ohm * rest))

    def _volts(self):
        rest = self._rest()
        return rest + (self._charging() if self.contact and self.mains else -self.watts) / rest * self.ohm

    def _at_dock(self):
        """How far it still has to go to the docked place: ahead, to the left, and to turn left."""
        dx, dy = DOCK[0] - self.x, DOCK[1] - self.y
        c, s = math.cos(self.heading), math.sin(self.heading)
        return dx * c + dy * s, -dx * s + dy * c, math.remainder(DOCK[2] - self.heading, math.tau)

    def _at_posts(self):
        """Does the nose meet the dock's posts?"""
        ahead, side, off = self._at_dock()
        return ahead < -0.0065 and abs(side) < 0.13 and abs(off) < 0.5 and math.hypot(ahead, side) < 0.3

    def _mark(self):
        """The printed mark on the dock's plate, as the camera sees it."""
        ahead, side, off = self._at_dock()
        if self.foot > 0 or math.hypot(ahead, side) > 0.4 or not self.a["dock"]["mark"]:
            return None
        a, far = self.a["dock"], self.p["dock"]["mark_ahead"] / 1000
        fwd, left = ahead + far * math.cos(off), side + far * math.sin(off)
        if abs(off) > 0.7 or not all(self.in_view(fwd + i, left + j) for i in (-0.03, 0.03) for j in (-0.03, 0.03)):
            return None
        sd = a["mark_noise_mm"] / 1000
        return fwd + self.mark_bias[0] + self.noise(sd), left + self.mark_bias[1] + self.noise(sd), off + math.radians(self.noise(a["mark_noise_deg"]))

    # ---- sensors --------------------------------------------------------------------------------------------
    def _senses(self, odom, speed, dt):
        a = self.a
        self.yaw_error += self.yaw_rate * dt + math.radians(a["position"]["yaw_wander_deg_per_sqrt_s"]) * self.noise(math.sqrt(dt))
        bump, echo = self._others(dt)
        if speed:
            self.lean = 2.0 + self.noise(1.0)       # bumps in the lawn
        docked = 1000 * math.dist((self.x, self.y), DOCK[:2]) < a["dock"]["sensor_mm"]
        late = a["servos"]["data_age_s"]
        day = (a["day"]["since_sunrise_min"] + self.t / 60) % 1440
        s = Senses(
            t=self.t, age=late, servo_age=late, fix=self._fix(dt), odom=odom, yaw=self.heading + self.yaw_error, speed=speed,
            tilt=abs(self.lean + self.noise(0.3)), bumper=bump, echo=echo, detections=self._camera(speed), mark=self._mark(),
            foot_closed=self.foot == 1 and self.closes, foot_up=self.foot == 0, carriage=self.carriage, turns=self.turns,
            spindle_a=max(0.0, self.amps + self.noise(0.05)), paddle=self.paddle + self.noise(0.2), volts=self._volts() + self.noise(0.02),
            since_sunrise=day, to_sunset=a["day"]["since_sunrise_min"] + a["day"]["to_sunset_min"] - day, on_dock=docked,
            start_button=self.hand, presses=self.button.read(self.hand, dt))
        if self.silent:                 # not even the foot's crank can say where it is
            s.servo_age, s.foot_closed, s.foot_up = late + self.silent, False, False
            s.speed = s.carriage = s.turns = s.spindle_a = s.paddle = math.nan
        return s

    def _fix(self, dt):
        a, rng = self.a["position"], self.rng
        wide = self.lawn.hedge_m
        poor = math.dist((self.x, self.y), TRUNK[:2]) < CANOPY or wide > 0 and self.lawn.hedge.distance(Point(self.x, self.y)) < wide
        if poor != self.shaded:         # the fix goes when the robot drives under the tree, and comes back outside
            self.shaded, self.fix_ok, self.fix_until = poor, poor, 0.0
        if self.t >= self.fix_until:
            self.fix_ok = not self.fix_ok
            good, bad = (a["canopy_good_s"], a["canopy_bad_s"]) if poor else (a["gap_every_s"], a["gap_s"])
            lasts = rng.exponential()
            self.fix_bias = (0.0, 0.0)
            false = poor and self.fix_ok and rng.random() < a["canopy_false"]
            self.fix_until = self.t + lasts * (a["canopy_false_s"] if false else good if self.fix_ok else bad)
            if false:
                r, w = rng.uniform(*a["false_error_m"]), rng.uniform(0, math.tau)
                self.fix_bias = r * math.cos(w), r * math.sin(w)
        k = dt / a["wander_s"]
        sd = a["wander_mm"] / 1000 * math.sqrt(2 * k)
        self.wander = [w - k * w + self.noise(sd) for w in self.wander]
        if not self.fix_ok or round(self.t / dt) % max(1, round(1 / a["rate_hz"] / dt)):
            return None
        ex, ey = (w + b + self.noise(a["noise_mm"] / 1000) for w, b in zip(self.wander, self.fix_bias))
        return self.x + ex, self.y + ey

    def _camera(self, speed):
        a, rng = self.a["camera"], self.rng
        if self.foot > 0:
            return ()
        rest = speed < 1e-6
        if rest and not self.at_rest:   # a new still picture brings a fresh error and a fresh scale error for the blind stretch
            self.look_error = rng.normal(0, self.look_sigma, self.look_error.shape)
            self.texture = rng.normal(0, self.a["drive"]["texture_error"])
            self.shown[self.n:self.m] &= rng.random(self.m - self.n) < a["lookalike_still"]
        self.at_rest = rest
        c, s = math.cos(self.heading), math.sin(self.heading)
        d = self.plants - (self.x, self.y)
        near = np.flatnonzero((np.abs(d[:, 0]) < 0.5) & (np.abs(d[:, 1]) < 0.5))
        out = []
        for i in near:
            fwd, left = d[i, 0] * c + d[i, 1] * s, -d[i, 0] * s + d[i, 1] * c
            if (i < self.n and (self.bare[i] or not self.standing[i])) or i < self.m and self.covered[i] or not self.in_view(fwd, left):
                continue
            if self.t - self.last_view[i] > 2.0:
                chance = self.lawn.recall[i] if i < self.n else a["lookalike_moving"] if i < self.m else a["lying_seen"]
                self.shown[i] = rng.random() < chance
            self.last_view[i] = self.t
            if i < self.n:
                self.passed[i] = True
            if not self.shown[i]:
                continue
            if rng.random() > a["frame_hit"]:
                continue
            ex, ey = rng.normal(0, (a["frame_noise_mm"] if rest else a["moving_noise_mm"]) / 1000, 2)
            if i < self.n:
                self.ever_seen[i] = True
                ex, ey = (ex, ey) + self.own_error[i] + self.look_error[i]
            out.append((float(fwd + ex), float(left + ey)))
        return tuple(out)

    def in_view(self, fwd, left):
        h, tilt, across, along = self.view
        g = fwd - self.p["camera"]["ahead"] / 1000
        axis = h * math.cos(tilt) + g * math.sin(tilt)
        up = g * math.cos(tilt) - h * math.sin(tilt)
        return abs(up) < axis * along and abs(left) < axis * across

    def _others(self, dt):
        """Objects that are not on the map, visitors in the way, and touches on the shell."""
        a, rng = self.a["lawn"], self.rng
        if self.visit and self.t > self.visit[2]:
            self.visit = None
        elif not self.visit and rng.random() < a["visits_per_hour"] * dt / 3600:
            w = self.heading + rng.uniform(-0.3, 0.3)
            self.visit = self.x + 0.8 * math.cos(w), self.y + 0.8 * math.sin(w), self.t + rng.uniform(5, 25)
        if rng.random() < a["touches_per_hour"] * dt / 3600:
            self.touch = self.t + rng.uniform(0.5, 3), str(rng.choice(["front", "rear", "left", "right"]))
        self._trouble(dt)
        bump = self.touch[1] if self.touch and self.t < self.touch[0] else "front" if self._at_posts() else ""
        if self.low:                    # only the bumper notices it
            dx, dy = self.low[0] - self.x, self.low[1] - self.y
            w = math.remainder(math.atan2(dy, dx) - self.heading, math.tau)
            if math.hypot(dx, dy) < 0.18:
                bump = bump or ("front" if abs(w) < 0.8 else "rear" if abs(w) > 2.3 else "left" if w > 0 else "right")
        echo = None
        for x, y in [*self.lawn.objects, *([self.visit[:2]] if self.visit else []), TRUNK[:2]]:
            r = TRUNK[2] if (x, y) == TRUNK[:2] else 0.10
            dx, dy = x - self.x, y - self.y
            d = math.hypot(dx, dy) - r
            if d < 1.0:
                w = math.remainder(math.atan2(dy, dx) - self.heading, math.tau)
                if d < 0.12:
                    bump = bump or ("front" if abs(w) < 1.1 else "rear" if abs(w) > 2.0 else "left" if w > 0 else "right")
                if abs(w) < 0.5 and (echo is None or d < echo[0]):
                    echo = max(0.02, d + rng.normal(0, 0.01)), w + rng.normal(0, 0.03)
        if echo is None and rng.random() < 0.002:
            echo = rng.uniform(0.2, 1.0), rng.uniform(-0.4, 0.4)       # a stalk of grass
        return bump, echo

    def _trouble(self, dt):
        """Things that happen rarely but strand a robot that is not ready for them: pushes, and trouble at the dock."""
        a, d, dice = self.a["lawn"], self.a["dock"], self.dice
        if dice.random() < a["pushes_per_hour"] * dt / 3600 and self.foot == 0:
            far, way = dice.uniform(*a["push_m"]), dice.uniform(0, math.tau)
            to = Point(self.x + far * math.cos(way), self.y + far * math.sin(way))
            if self.lawn.ground.contains(to) and self.edges.distance(to) > a["push_clear_m"]:
                self.push(far, way)
        before, self.away = self.away, math.dist((self.x, self.y), DOCK[:2])
        if (before - 0.35) * (self.away - 0.35) < 0 and dice.random() < d["touched"]:
            self.touch = self.t + dice.uniform(0.5, 3), str(dice.choice(["front", "rear", "left", "right"]))
        if before > 1.0 >= self.away and dice.random() < d["low_thing"]:
            w = DOCK[2] + math.pi + dice.uniform(-0.4, 0.4)
            far = dice.uniform(0.0, 0.3)
            self.low = DOCK[0] + far * math.cos(w), DOCK[1] + far * math.sin(w), self.t + dice.exponential(d["low_thing_s"])
        elif self.low and self.t > self.low[2]:
            self.low = None
        change = d["mains_fails_per_hour"] * self.contact / 3600 if self.mains else 1 / d["mains_back_s"]
        if dice.random() < change * dt:
            self.mains = not self.mains

    def push(self, metres, way, seconds=1.0):
        """Somebody shoves the robot over the grass, without lifting it. The wheels do not turn."""
        self.shove = self.t + seconds - 1e-6, metres / seconds * math.cos(way), metres / seconds * math.sin(way)
        self.touch = self.t + seconds, "rear" if math.cos(way - self.heading) > 0 else "front"

    # ---- judge ----------------------------------------------------------------------------------------------
    def _measure_heaps(self, speed):
        """How many times does the body come over a weed on the mat, after it has once driven away from it?"""
        if not speed or not self.ground or math.dist((self.x, self.y), DROP[:2]) > 4:
            return
        c, s, edge = math.cos(self.heading), math.sin(self.heading), self.a["drop"]["weed_mm"] / 1000
        for k, state in self.ground.items():
            if state[0]:
                dx, dy = self.plants[k] - (self.x, self.y)
                gap = max(abs(dx * c + dy * s) - self.p["body"]["length"] / 2000, abs(-dx * s + dy * c) - self.p["body"]["width"] / 2000) - edge
                if state[1] and gap < 0:
                    self.heap_touches += 1
                state[1] = state[1] and gap >= 0 or gap > 0.05

    def _measure_edges(self, dt, speed):
        """Independent of the autopilot's own map: how close does the body come to a hard edge, and does it hit the dock?"""
        if not speed:
            return
        ahead, side, off = self._at_dock()
        if math.hypot(ahead, side) < 0.6:
            hl, hw, turn = self.p["body"]["length"] / 2000, self.p["body"]["width"] / 2000, (math.cos(off), math.sin(off))
            post = Polygon([(ahead + f * turn[0] - w * turn[1], side + f * turn[1] + w * turn[0]) for f, w in ((0.131, 0.024), (0.131, -0.024), (0.17, -0.024), (0.17, 0.024))])
            self.dock_s += dt * post.intersects(Polygon([(hl, hw), (hl, -hw), (-hl, -hw), (-hl, hw)]))
        here = Point(self.x, self.y)
        d = self.edges.distance(here)
        if d < 0.40 or not self.lawn.ground.contains(here):
            c, s = math.cos(self.heading), math.sin(self.heading)
            hl, hw = self.p["body"]["length"] / 2000, self.p["body"]["width"] / 2000
            body = Polygon([(self.x + f * c - w * s, self.y + f * s + w * c) for f, w in ((hl, hw), (hl, -hw), (-hl, -hw), (-hl, hw))])
            inside = self.lawn.ground.contains(body)
            self.closest = min(self.closest, body.distance(self.edges) if inside else -0.001)
            if not inside:
                self.outside_s += dt
