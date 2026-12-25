"""Draws the figures from results.json and trace.json (written by run.py)."""
import json
import tomllib
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE = Path(__file__).parent
P = tomllib.loads((HERE.parent / "params.toml").read_text())
R = json.loads((HERE / "results.json").read_text())
T = json.loads((HERE / "trace.json").read_text())
INK, SOFT, GRID = "#191919", "#666666", "#e7e7e7"
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
GOOD, WARN, BAD = "#d8f2dc", "#fdecc6", "#f8d7d7"
plt.rcParams.update({
    "font.size": 13, "text.color": INK, "axes.labelcolor": SOFT, "xtick.color": SOFT, "ytick.color": SOFT,
    "axes.edgecolor": GRID, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True, "grid.color": GRID,
    "grid.linewidth": 0.8, "axes.axisbelow": True, "figure.facecolor": "white", "lines.linewidth": 2.2,
    "axes.titlelocation": "left", "axes.titlesize": 14, "savefig.dpi": 160, "font.family": "DejaVu Sans"})


def save(fig, name, title):
    fig.suptitle(title, x=0.02, ha="left", fontsize=16, fontweight="bold")
    fig.savefig(HERE / name, bbox_inches="tight", pad_inches=0.15)
    plt.close(fig)


def limit(ax, y, text, x=0.99, ha="right", va="bottom"):
    ax.axhline(y, color=SOFT, lw=1.4, ls=(0, (6, 4)))
    ax.text(x, y, text, color=SOFT, fontsize=11.5, ha=ha, va=va, transform=ax.get_yaxis_transform())


def cell(ax, j, row, r):
    """One coloured field of the outcome table."""
    if r["outcome"] == "holds":
        word, colour = f"holds\n{r['yaw_deg']:.1f}°", GOOD
    elif r["outcome"] == "shifts":
        word, colour = f"shifts\n{r['yaw_deg']:.0f}°, {r['slide_mm']:.0f} mm", WARN
    else:
        word, colour = f"{r['outcome']}\n{r['fails_at_mm']:.0f} mm", BAD
    ax.add_patch(plt.Rectangle((j + 0.02, row + 0.03), 0.96, 0.94, color=colour, lw=0))
    ax.text(j + 0.5, row + 0.5, word, ha="center", va="center", fontsize=11.5)


def outcome():
    order = [(0, "up")] + [(s, w) for s in (10, 15) for w in ("up", "down", "across")]
    labels = ["flat"] + [f"{s}°\n{w}" for s, w in order[1:]]
    rows = [("just sown\n6 kPa", "young"), ("soft\n16 kPa", 16.0), ("moist\n20 kPa", "moist"), ("dry, firm\n45 kPa", "firm")]
    fig, ax = plt.subplots(figsize=(8.6, 5.0), layout="constrained")
    for i, (_, soil) in enumerate(rows):
        for j, (s, w) in enumerate(order):
            cell(ax, j, 3 - i, next(r for r in R["grid"] if (r["k_soil"], r["k_slope"], r["k_way"]) == (soil, s, w)))
    ax.set(xlim=(0, 7), ylim=(0, 4))
    ax.set_xticks(np.arange(7) + 0.5, labels)
    ax.set_yticks([3.5, 2.5, 1.5, 0.5], [r[0] for r in rows])
    ax.tick_params(length=0, labelcolor=INK)
    ax.grid(False)
    for s in ax.spines.values():
        s.set_visible(False)
    fig.text(0.02, -0.02, "up, down, across: the way the robot faces. holds: largest turn of the robot. shifts: turn and sideways slide.\n"
             "spins, tips: screw depth when the robot let go or levered itself over. Wet grass (friction 0.35).", color=SOFT, fontsize=11.5, va="top")
    save(fig, "holds.png", "Does the robot stay put while it screws in?")


def twist():
    c = R["curves"]
    depth = np.array(c["depth"])
    n = int(np.argmax(depth)) + 1
    arm = R["twist_arms"]["wheel_pointed_mm"] / 1000
    wheels = np.sum([c[f"w{i}"] for i in range(4)], axis=0) * arm
    ok = depth[:n] > 1
    foot, demand = np.array(c["foot_hold"])[:n][ok], np.array(c["twist"])[:n][ok]
    x, wheels = depth[:n][ok], np.array(wheels)[:n][ok]
    fig, ax = plt.subplots(figsize=(7.2, 5.4), layout="constrained")
    ax.fill_between(x, 0, foot, color=BLUE, alpha=0.18, lw=0)
    ax.fill_between(x, foot, foot + wheels, color=AQUA, alpha=0.25, lw=0)
    ax.plot(x, foot + wheels, color=BLUE)
    ax.plot(x, demand, color=ORANGE, lw=2.6)
    k = len(x) * 3 // 4
    ax.text(x[k] - 3, (foot + wheels)[k] + 0.12, "robot can hold", ha="right")
    ax.text(x[k] + 1, demand[k] - 0.3, "screw twists")
    ax.text(x[k], foot[k] * 0.35, "foot ring and fins", ha="center", color=SOFT)
    ax.text(x[k // 3], (foot + wheels / 2)[k // 3], "wheels", ha="center", va="center", color=SOFT)
    ax.set(xlim=(0, x.max()), ylim=(0, None), xlabel="screw depth, mm", ylabel="twist, N·m")
    save(fig, "twist.png", "Moist soil: the screw's own pull presses the foot down,\nso the hold grows along with the twist")


def pressure():
    rows = [r for r in R["refuse"] if r["slope_down"] == 0 and r["outcome"] == "holds"]
    fig, ax = plt.subplots(figsize=(7.2, 4.8), layout="constrained")
    ax.plot([r["kpa"] for r in rows], [r["edge_kpa"] for r in rows], "o-", color=BLUE, ms=8, mec="white", mew=1.5)
    dead = sorted((R["soils"][s]["cu"] / 1000, v["foot_kpa"]) for s, v in R["dead_lift_by_hand"].items())
    ax.plot(*zip(*dead), "o--", color=ORANGE, ms=8, mec="white", mew=1.5)
    ax.text(21, 34, "yanked straight out\nwithout loosening", ha="right")
    ax.text(12.5, 7.4, "as the robot does it")
    limit(ax, R["limits"]["kpa_established"], "limit for an established lawn", x=0.02, ha="left")
    ax.set(xlim=(0, 30), ylim=(0, 45), xlabel="strength of the soil, kPa", ylabel="highest pressure under the foot, kPa")
    save(fig, "pressure.png", "How hard the foot presses on the lawn")


def one_pull():
    t = np.array(T["t"])
    panels = [("depth_mm", "Screw depth, mm", BLUE), ("vertical_n", "Pull of the soil on the screw, N", ORANGE),
              ("twist_nm", "Twist on the robot, N·m", AQUA), ("yaw_deg", "Turn of the robot, degrees", BLUE)]
    fig, axes = plt.subplots(4, 1, figsize=(7.6, 9.2), layout="constrained", sharex=True)
    for ax, (key, title, colour) in zip(axes, panels):
        ax.plot(t, T[key], color=colour)
        ax.set_title(title, fontsize=13)
        for i, p in enumerate(T["phases"]):
            if i % 2:
                ax.axvspan(p["start_s"], p["start_s"] + p["seconds"], color="#f4f4f4", lw=0, zorder=0)
    axes[2].axhline(0, color=GRID)
    at = {p["name"]: p["start_s"] + p["seconds"] / 2 for p in T["phases"]}
    axes[0].set(ylim=(-90, 140), yticks=[-60, 0, 75])
    for name, word in (("First turn, pushed", "first turn"), ("Screw in", "screw in"), ("Slow lift", "slow lift"), ("Lift clear", "lift clear")):
        axes[0].text(at[name], 135, word.replace(" ", "\n"), ha="center", va="top", fontsize=10.5, color=SOFT)
    axes[-1].set(xlabel="seconds", xlim=(0, t[-1]))
    save(fig, "one_pull.png", "One simulated pull in moist soil")


def current():
    fig, ax = plt.subplots(figsize=(7.2, 5.4), layout="constrained")
    looks = {6: (AQUA, "young, 6 kPa"), 20: (BLUE, "moist, 20 kPa"), 24: ("#b4b4b4", "too firm, 24 kPa"), 45: (ORANGE, "")}
    for key, (colour, word) in looks.items():
        c = R["amps_curves"][str(key)]
        d, a = np.array(c["depth"]), np.array(c["amps"])
        ok = (d > 0) & (d < 70)
        ax.plot(d[ok], a[ok], color=colour)
        if word:
            ax.text(d[ok][-1] + 0.8, a[ok][-1], word, va="center")
    ax.annotate("firm, 45 kPa: the robot itself\nturns within the first 4 mm", (3.4, 0.5), (6, 1.35), va="center",
                arrowprops=dict(arrowstyle="-", color=SOFT, lw=1, relpos=(0.02, 0)))
    ax.set(xlim=(0, 72), ylim=(0.2, None), xlabel="screw depth, mm", ylabel="current of the screw's servo, A")
    save(fig, "refuse.png", "The current tells good soil from firm soil only late,\nso the motion sensor has to stop the first turn")


if __name__ == "__main__":
    for draw in (outcome, twist, pressure, one_pull, current):
        draw()
