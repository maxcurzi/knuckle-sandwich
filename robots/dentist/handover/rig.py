"""Moves the handover model through its work: take a weed off the screw, pack it, and sweep the pile out at the back.

The steps and limits here are the ones the robot's own program uses (../autopilot/pull.py).
"""
import tomllib
from math import degrees, pi, radians, sin
from pathlib import Path

import model as M
import mujoco
import numpy as np

P = tomllib.loads((Path(__file__).parent.parent / "params.toml").read_text())
BIN = P["bin"]
PACK, PACK_NM, LOCKED = BIN["pack"], BIN["pack_nm"], BIN["locked"]
FULL = BIN["full"]  # if the paddle never gets this far, the bin counts as full: leaves may then hang over its edge, and the
                    # screw would drag a weed out when it tips forward (it did, in one of eight random sets)
RELEASE_MM = P["screw"]["release_turns"] * P["screw"]["pitch"]
LOCK_NM_PER_RAD = 60.0   # the lever is the short leg of a steel hex key in a printed sleeve; mostly the sleeve's own give


class Rig:
    """The robot with all weeds of one load. Adding a weed means building a new model that takes over the old positions."""

    def __init__(self, weeds, layout, before=None):
        self.weeds, self.L = weeds, layout
        self.m = mujoco.MjModel.from_xml_string(M.xml(weeds, layout))
        self.d = mujoco.MjData(self.m)
        self.tilt = self.sunk = self.disc = self.y = 0.0
        self.pad = before.pad if before else PACK
        self.film = before.film if before else None        # (every so many steps, function to call)
        self.on_lock = before.on_lock if before else 0.0
        if before:
            for name in (before.m.joint(j).name for j in range(before.m.njnt)):
                if name not in ("spin", "disc", "lift", "tilt"):
                    self.d.joint(name).qpos[:] = before.d.joint(name).qpos
        else:
            self.d.joint("paddle").qpos[0] = radians(self.pad)
        mujoco.mj_forward(self.m, self.d)

    def go(self, seconds, *, tilt=None, disc=None, pad=None, sunk=None, drive=0.0, press=None):
        """Move from where things are to the given places. Lengths in mm, angles in degrees, press in N.m at the paddle."""
        layout, d = self.L, self.d
        tilt0, disc0, pad0, sunk0, y0 = self.tilt, self.disc, self.pad, self.sunk, self.y
        most = press or layout.paddle_torque
        self.m.actuator_forcerange[self.m.actuator("paddle").id] = [-most, most]
        n = int(seconds / self.m.opt.timestep)
        for k in range(n):
            x = (k + 1) / n
            ease = x * x * (3 - 2 * x)
            lean = tilt0 + ease * (0 if tilt is None else tilt - tilt0)
            low = sunk0 + ease * (0 if sunk is None else sunk - sunk0)
            d.actuator("tilt").ctrl[0] = radians(lean)
            d.actuator("lift").ctrl[0] = (layout.lever * sin(radians(lean)) - low) * M.MM
            if disc is not None:
                d.actuator("disc").ctrl[0] = (disc0 + x * (disc - disc0)) * M.MM
            d.actuator("spin").ctrl[0] = 0 if disc is None else (disc0 - disc) / layout.pitch * 2 * pi / seconds
            d.actuator("paddle").ctrl[0] = radians(pad0 + ease * (0 if pad is None else pad - pad0))
            d.actuator("drive").ctrl[0] = (y0 + x * drive) * M.MM
            self._latch()
            mujoco.mj_step(self.m, d)
            if self.film and k % self.film[0] == 0:
                self.film[1](self)
        self.tilt = tilt0 if tilt is None else tilt
        self.disc = disc0 if disc is None else disc
        self.pad = pad0 if pad is None else pad
        self.sunk = sunk0 if sunk is None else sunk
        self.y = y0 + drive

    def _latch(self):
        """The lock holds the shut door while the paddle is inside the bin. Notes the hardest push it had to take, in N.m."""
        gate, paddle = float(self.d.joint("tailgate").qpos[0]), float(self.d.joint("paddle").qpos[0])
        shut = paddle < radians(LOCKED) and gate < radians(5)
        self.m.jnt_stiffness[self.m.joint("tailgate").id] = LOCK_NM_PER_RAD if shut else 0.0
        if shut:
            self.on_lock = max(self.on_lock, LOCK_NM_PER_RAD * gate)

    # ---- the robot's work ------------------------------------------------------------------------------------
    def drop(self, last=False):
        """One weed from the screw into the bin. Returns False when the bin is full or this was the last weed of the
        load: the screw then stays tipped back, and its disc covers the bin on the way to the drop-off spot."""
        self.go(0.3, press=PACK_NM)
        self.go(1.0, tilt=self.L.tilt, press=PACK_NM)
        self.go(0.6, pad=0)
        self.go(4.3, disc=-RELEASE_MM)
        self.go(0.3)
        for k in range(BIN["pack_strokes"] + 2):
            if k:
                self.go(0.4, pad=2)
            self.go(0.7, pad=PACK, press=PACK_NM)
            self.packed = degrees(float(self.d.joint("paddle").qpos[0]))
            if k >= BIN["pack_strokes"] - 1 and self.packed >= FULL:
                break
        if last or self.packed < FULL:
            return False
        self.go(1.2, tilt=0, press=PACK_NM)
        self.go(1.0, sunk=68, press=PACK_NM)                # the disc still covers the screw's tip, like a lid
        self.go(1.5, sunk=150, disc=0, press=PACK_NM)       # the turf holds the disc while the screw winds in
        self.go(1.2, sunk=0, press=PACK_NM)
        return True

    def empty(self):
        """Sweep the pile out of the back door, moving on a little after each stroke."""
        out = BIN["out"]
        self.go(0.6, pad=0)
        for _ in range(BIN["sweeps"]):
            self.go(1.0, pad=out)
            for _ in range(2):
                self.go(0.25, pad=BIN["half"])
                self.go(0.25, pad=out)
            self.go(0.8, pad=0)
            self.go(0.8, drive=-60)
        self.go(0.3)

    # ---- where the weeds are ---------------------------------------------------------------------------------
    def hearts(self):
        """Centre of mass of each weed in robot axes, mm."""
        off = float(self.d.joint("drive").qpos[0]) * 1000
        return [self.d.subtree_com[self.m.body(f"w{i}").id] * 1000 - [0, off, 0] for i in range(len(self.weeds))]

    def fronts(self):
        """How far forward each weed reaches in robot axes, mm."""
        off, out = float(self.d.joint("drive").qpos[0]) * 1000, []
        names = [self.m.body(b).name for b in self.m.geom_bodyid]
        for i in range(len(self.weeds)):
            mine = [g for g, n in enumerate(names) if n == f"w{i}" or n.startswith(f"w{i}_")]
            half = [abs(self.d.geom_xmat[g].reshape(3, 3)[1, 2]) * self.m.geom_size[g][1] for g in mine]
            out.append(min((self.d.geom_xpos[g][1] - h) * 1000 for g, h in zip(mine, half)) - off)
        return out

    def lost(self):
        """Weeds that are neither in the bin nor above it."""
        layout = self.L
        return [i for i, (_, y, z) in enumerate(self.hearts()) if y < layout.front or y > layout.back or z < layout.floor - 3]

    def still_inside(self):
        """After emptying: weeds that hang on inside."""
        return [i for i, (y, c) in enumerate(zip(self.fronts(), self.hearts())) if y < self.L.back + 3 and c[2] > 30]

    def keep(self, which):
        """The same robot back at its starting place, with only these weeds on board."""
        new = Rig([self.weeds[i] for i in which], self.L)
        off = float(self.d.joint("drive").qpos[0])
        for j, i in enumerate(which):
            for name in (new.m.joint(k).name for k in range(new.m.njnt)):
                if name == f"w{j}" or name.startswith(f"w{j}_"):
                    new.d.joint(name).qpos[:] = self.d.joint(name.replace(f"w{j}", f"w{i}", 1)).qpos
            new.d.joint(f"w{j}").qpos[1] -= off
        new.d.joint("paddle").qpos[0], new.pad = self.d.joint("paddle").qpos[0], self.pad
        mujoco.mj_forward(new.m, new.d)
        return new


def random_weed(rng):
    """A pulled weed of any shape we expect: 45 to 95 mm of root, stiff or limp, four to eight leaves, some soil on it."""
    big = rng.uniform(0, 1)
    return M.Weed(root=rng.uniform(45, 95), crown_d=8 + 8 * big + rng.uniform(-1, 1), tip_d=rng.uniform(3, 6),
                  stiffness=float(rng.choice([3, 8, 20])), leaves=int(rng.integers(4, 9)), leaf_long=rng.uniform(25, 65),
                  leaf_g=rng.uniform(0.4, 1.2), density=rng.uniform(1.0, 1.8), turn=rng.uniform(0, 360))


def loads(seed, number, per_load, layout=None):
    """Fill and empty the bin several times with random weeds. Returns one row per load."""
    rng, layout, rig, rows = np.random.default_rng(seed), layout or M.Layout(), None, []
    for _ in range(number):
        had, packed = len(rig.weeds) if rig else 0, []
        for k in range(per_load):
            rig = Rig([*(rig.weeds if rig else []), random_weed(rng)], layout, rig)
            more = rig.drop(last=k == per_load - 1)
            packed.append(round(rig.packed, 1))
            if rig.lost() or not more:
                break
        row = dict(seed=seed, on_board_before=had, pulled=k + 1, lost=len(rig.lost()), paddle_deg=packed, lock_nm=round(rig.on_lock, 2))
        rows.append(row)
        if row["lost"]:
            break
        rig.empty()
        stay = rig.still_inside()
        row["left_inside"] = len(stay)
        rig = rig.keep(stay) if stay else None
    return rows
