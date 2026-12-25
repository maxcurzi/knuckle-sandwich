"""The two pictures: views.png (what the camera sees) and errors.png (how well the robot arrives)."""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image
from matplotlib.patches import Circle, Rectangle

import run
import track
from turf import PARAMS, Camera, Drive, World, render, rotation

HERE = Path(__file__).parent
INK, SOFT, GRID, BLUE, ORANGE, AQUA, GREY = "#191919", "#666666", "#e4e4e4", "#257de0", "#f47230", "#00b894", "#9a9a9a"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 13, "text.color": INK, "axes.edgecolor": GRID,
                     "axes.labelcolor": SOFT, "xtick.color": SOFT, "ytick.color": SOFT, "axes.spines.top": False,
                     "axes.spines.right": False, "axes.titlesize": 14, "axes.titlelocation": "left"})


def draw(out, err):
    views()
    errors(out, err)


# ---------------------------------------------------------------- camera views
def side_view(ax, cam):
    """Robot from the side with the camera's rays. Forward is to the right."""
    b, look = PARAMS["body"], run.last_look(cam)
    ax.add_patch(Rectangle((-b["length"] / 2, b["belly"]), b["length"], b["height"] - b["belly"], fc="#eeeeee", ec=GREY, lw=1.5))
    for y in (-1, 1):
        ax.add_patch(Circle((y * PARAMS["wheel"]["y"], PARAMS["wheel"]["d"] / 2), PARAMS["wheel"]["d"] / 2, fc="#d5d5d5", ec=GREY, lw=1.5))
    ax.plot([-150, 420], [0, 0], color="#8a6f4d", lw=2)
    ax.fill([cam.ahead, cam.ahead + cam.near, cam.ahead + cam.far], [cam.height, 0, 0], color=BLUE, alpha=.13, lw=0)
    ax.plot([0, 0], [0, 150], color=ORANGE, lw=5, solid_capstyle="butt")
    ax.text(8, 158, "corkscrew", ha="center", va="bottom")
    ax.plot(cam.ahead, cam.height, "o", ms=9, color=BLUE)
    ax.text(cam.ahead + 14, cam.height + 4, f"camera, {cam.height:.0f} mm up, tilted {cam.tilt_deg:.0f}°", va="center")
    ax.text(252, 42, "visible ground", ha="center")
    ax.annotate("", (0, -26), (look, -26), arrowprops=dict(arrowstyle="<->", color=INK, lw=1.5))
    ax.text(look / 2, -36, f"driven without seeing the crown: {look:.0f} mm", ha="center", va="top", fontweight="bold")
    ax.plot([look], [4], "o", ms=9, color=ORANGE)
    ax.plot([look, look], [-32, 0], color=SOFT, lw=1)
    ax.set(xlim=(-150, 420), ylim=(-62, 232), aspect="equal")
    ax.axis("off")


def views():
    cam, sight = Camera(), run.last_look(Camera())
    fig = plt.figure(figsize=(9, 14.8))
    side_view(fig.add_axes([.02, .79, .96, .2]), cam)

    def photo(kind, seed, crown_at, overcast, drive_seed=3):
        """A picture taken with the crown this far in front of the corkscrew."""
        start = (0.0, 15 - cam.ahead)
        world = World(kind, seed, width=560, length=460, crown=(0.0, start[1] + crown_at), overcast=overcast)
        drive = Drive(drive_seed, start)
        return render(world, cam, drive.pose, 0.0, np.random.default_rng(0), colour=True, samples=8), drive

    shots = [("Closed lawn, sun", "lawn", 3, 240, False), ("Patchy lawn, overcast", "patchy", 3, 240, True),
             ("Young lawn, robot's own shadow", "young", 3, 240, False),
             (f"Last look: crown {sight - cam.ahead:.0f} mm from bumper", "young", 3, sight, False)]
    for i, (title, kind, seed, crown_at, overcast) in enumerate(shots):
        ax = fig.add_axes([.03 + .485 * (i % 2), .55 - .242 * (i // 2), .455, .208])
        img, drive = photo(kind, seed, crown_at, overcast)
        ax.imshow(img, interpolation="bilinear")
        ax.set_title(title, pad=6)
        ax.axis("off")
        x, y, up, *angles = (v[0] for v in drive.pose(0.0))
        p = np.array([-x, crown_at, 3 - up]) @ rotation(*angles) - [0, cam.ahead, cam.height]
        ax.add_patch(Circle(cam.pixels(p), 17, fill=False, ec="white", lw=2.5))
    fig.text(.03, .29, "Simulated pictures, 320 x 240. White circle: the crown, where the corkscrew must go.", color=SOFT, va="center")
    # two frames as the tracker sees them
    world, drive = World("patchy", 3, length=460, crown=(0.0, 900.0), overcast=True), Drive(3, (0.0, 15 - cam.ahead))
    first, cols, rows = track.window(cam)
    tops = []
    for t in (0.0, 0.25):
        img = render(world, cam, drive.pose, t, np.random.default_rng(0), cols, rows)
        angles = np.array([v[0] for v in drive.pose(t)[3:]])
        tops.append(track.rectify((img, angles), cam, first, (0, 0), (cols[0], rows[0])))
    move = drive.speed * 0.25
    for i, (top, title) in enumerate(zip(tops, ("Tracker's top view, 160 mm square", "The same, 0.25 s later"))):
        ax = fig.add_axes([.03 + .485 * i, .015, .455, .232])
        ax.imshow(top, cmap="gray", origin="lower", extent=(-80, 80, 0, 160), vmin=20, vmax=220)
        ax.set_title(title, pad=6)
        ax.axis("off")
        spot = np.array([6.0, 81.0]) - (np.array([0, move * 1.12]) if i else 0)
        ax.add_patch(Circle(spot, 9, fill=False, ec=ORANGE, lw=3))
        if i:
            ax.annotate("", spot + [0, 9], (6, 81), arrowprops=dict(arrowstyle="->", color=ORANGE, lw=3))
    fig.savefig(HERE / "views.png", dpi=110, facecolor="white", pil_kwargs=dict(optimize=True))
    Image.open(HERE / "views.png").convert("RGB").quantize(200).save(HERE / "views.png", optimize=True)    # a third of the size
    plt.close(fig)


# ---------------------------------------------------------------- errors
def errors(out, err):
    fig, (a, b) = plt.subplots(2, 1, figsize=(9, 13.5), height_ratios=[1.25, 1])
    fig.subplots_adjust(left=.05, right=.965, top=.925, bottom=.065, hspace=.33)
    names = {"wheels, raw": "Wheels, as read", "wheels, usual slip removed": "Wheels, less the usual 5 % slip",
             "wheels, scaled": "Wheels, scaled on the approach", "texture, flat ground assumed": "Texture, flat ground assumed",
             "texture, grass height measured": "Texture, grass height measured", "texture, scaled": "Texture, scaled on the approach",
             "fused": "Both, scaled on the approach"}
    rng = np.random.default_rng(0)
    for i, m in enumerate(names):
        d, y = np.hypot(*err[m].T), len(names) - 1 - i
        c = AQUA if m == "fused" else BLUE if m.startswith("wheels") else ORANGE
        dots = np.unique(d.round(6))        # methods that do not use the satellite give the same error every time
        few = len(dots) <= out["assumptions"]["drives_main"]
        a.plot(dots, y - .12 + rng.uniform(-.13, .13, len(dots)), "o", ms=5 if few else 4, color=c, alpha=.45 if few else .18, mew=0)
        p = np.quantile(d, .9)
        a.plot([p, p], [y - .33, y + .09], color=INK, lw=2.5)
        a.text(0, y + .21, names[m], va="center", fontweight="bold" if m == "fused" else "normal")
        a.text(1, y + .21, f"90 % within {p:.1f} mm", va="center", ha="right", color=SOFT,
               transform=a.get_yaxis_transform(), bbox=dict(fc="white", ec="none", pad=2))
    a.set(xlim=(0, None), ylim=(-.5, len(names) - .45), yticks=[], xlabel="distance from corkscrew to crown on arrival, mm (camera's crown position perfect)")
    a.spines["left"].set_visible(False)
    a.grid(axis="x", color=GRID, lw=1)
    a.set_axisbelow(True)
    a.set_title(f"Error from the blind {out['geometry']['blind_in_practice']:.0f} mm alone ({out['assumptions']['drives_main']} simulated drives)", pad=12)

    x = np.arange(0, 10.01, .5)
    lines = {"perfect travel": (GREY, "no travel error"), "fused": (AQUA, "both, scaled"),
             "wheels, usual slip removed": (BLUE, "wheels, less usual slip"), "wheels, raw": (INK, "wheels, as read")}
    for m, (c, label) in lines.items():
        e = err.get(m, np.zeros((len(err["fused"]), 2)))
        b.plot(x, [100 * run.capture(e, v)["whole_crown_inside"] for v in x], color=c, lw=2.5, label=label, solid_capstyle="round")
    for v in run.CROWN_ERRORS:
        b.axvline(v, color=SOFT, lw=1.5, ls=(0, (6, 4)), zorder=0)
        p = 100 * out["with_crown_error"][f"{v:g} mm"]["fused"]["whole_crown_inside"]
        b.plot(v, p, "o", ms=10, color=AQUA, mec="white", mew=2, zorder=5)
        b.annotate(f"{p:.0f} %", (v, p), (10, 12), textcoords="offset points", fontweight="bold")
        b.text(v + .1, 103, f"{v:g} mm", color=SOFT, va="center")
    b.set(xlim=(0, 10), ylim=(0, 106), yticks=range(0, 101, 20), xlabel="average error of the camera's crown position, mm",
          ylabel="chance, %")
    b.grid(axis="y", color=GRID, lw=1)
    b.legend(framealpha=1, edgecolor="white", loc="lower left", bbox_to_anchor=(.02, .02), ncols=2, title="Travel measured by", alignment="left")
    d = PARAMS["screw"]["inside_d"]
    b.set_title(f"Chance that a crown of 8 to 12 mm ends up wholly inside the {d:.0f} mm coil", pad=16)
    fig.subplots_adjust(left=.09)
    fig.savefig(HERE / "errors.png", dpi=110, facecolor="white")
    plt.close(fig)
