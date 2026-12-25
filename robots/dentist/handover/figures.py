"""Draws the way of one weed into the bin, and the emptying of a full load. Needs a display, or xvfb-run.

    MUJOCO_GL=glfw xvfb-run -a uv run python robots/dentist/handover/figures.py
"""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import mujoco
import numpy as np
import rig as R
from model import Layout

HERE = Path(__file__).parent
SIDE, TALL = 640, 600


class Camera:
    """Looks at the works from the side, with the robot's walls made see-through."""

    def __init__(self, rig):
        self.m, self.shots = rig.m, []
        self.draw = mujoco.Renderer(rig.m, TALL, SIDE)
        self.m.vis.headlight.ambient[:] = 0.55
        for g in range(self.m.ngeom):
            shown = self.m.geom_rgba[g, 3] > 0
            name = self.m.body(self.m.geom_bodyid[g]).name
            if shown and name in ("robot", "paddle", "tailgate"):
                self.m.geom_rgba[g, 3] = 0.16 if name == "robot" else 0.6
        self.eye = mujoco.MjvCamera()
        self.eye.distance, self.eye.azimuth, self.eye.elevation = 0.34, 180, -6

    def shoot(self, rig):
        self.eye.lookat[:] = [0, 0.06 + float(rig.d.joint("drive").qpos[0]), 0.115]
        self.draw.update_scene(rig.d, self.eye)
        self.draw.scene.flags[mujoco.mjtRndFlag.mjRND_SHADOW] = 0
        self.shots.append(self.draw.render().copy())


def strip(shots, words, name, title):
    fig, axes = plt.subplots(1, len(shots), figsize=(3.1 * len(shots), 3.6), layout="constrained")
    for ax, picture, word in zip(axes, shots, words):
        ax.imshow(picture)
        ax.set_title(word, fontsize=12.5, loc="left")
        ax.axis("off")
    fig.suptitle(title, x=0.01, ha="left", fontsize=16, fontweight="bold")
    fig.savefig(HERE / name, dpi=150)
    plt.close(fig)


def main(seed=0):
    rng, layout, rig = np.random.default_rng(seed), Layout(), None
    for k in range(4):
        rig = R.Rig([*(rig.weeds if rig else []), R.random_weed(rng)], layout, rig)
        if k == 1:
            cam = Camera(rig)
            cam.shoot(rig)
            rig.go(0.3, press=R.PACK_NM)
            rig.go(1.0, tilt=layout.tilt, press=R.PACK_NM)
            rig.go(0.6, pad=0)
            cam.shoot(rig)
            rig.go(1.7, disc=-48)
            cam.shoot(rig)
            rig.go(1.3, disc=-84.5)
            cam.shoot(rig)
            rig.go(0.9, pad=R.PACK, press=R.PACK_NM)
            cam.shoot(rig)
            strip(cam.shots, ("Weed on the screw", "Tips back over the bin", "Screw turns in reverse,\nthe disc pushes", "The weed falls in",
                              "The paddle packs it"), "into_the_bin.png", "How a weed gets into the bin")
            rig.go(1.2, tilt=0, press=R.PACK_NM)
            rig.go(1.0, sunk=68, press=R.PACK_NM)
            rig.go(1.5, sunk=150, disc=0, press=R.PACK_NM)
            rig.go(1.2, sunk=0, press=R.PACK_NM)
        else:
            rig.drop(last=k == 3)
    cam = Camera(rig)
    cam.shoot(rig)
    rig.go(0.6, pad=0)
    cam.shoot(rig)
    rig.go(1.0, pad=R.BIN["out"])
    cam.shoot(rig)
    rig.go(0.8, pad=0)
    rig.go(0.8, drive=-60)
    cam.shoot(rig)
    strip(cam.shots, ("Four weeds, screw tipped back", "Paddle to the front", "It sweeps them out of the back door", "Drives on, and sweeps twice more"),
          "emptying.png", "How the bin is emptied")


if __name__ == "__main__":
    main()
