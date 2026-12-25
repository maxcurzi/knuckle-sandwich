"""Pictures from the saved results. Run run.py first (also with --whole and --hard)."""
import json
import tomllib
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

HERE = Path(__file__).resolve().parent
BLUE, ORANGE, AQUA, INK, SOFT, GRID = "#257de0", "#f47230", "#00b894", "#191919", "#666666", "#e4e4e4"
plt.rcParams.update({"font.size": 13, "font.family": "DejaVu Sans", "text.color": INK, "axes.labelcolor": SOFT, "xtick.color": SOFT,
                     "ytick.color": INK, "axes.edgecolor": GRID, "axes.spines.top": False, "axes.spines.right": False, "savefig.dpi": 130,
                     "axes.titlesize": 15, "axes.titleweight": "bold", "axes.titlelocation": "left"})
R = json.loads((HERE / "results.json").read_text())
BASE, WIDE, AGED = "error 5 mm, new battery", "error 8 mm, new battery", "error 5 mm, aged battery"


def save(fig, name):
    fig.savefig(HERE / name, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def bars(ax, items, unit, fmt="{:.0f}"):
    """Horizontal bars with the middle run as the bar, and a thin line from the 10th to the 90th percentile."""
    names = [n for n, _ in items]
    mid = [v["median"] for _, v in items]
    y = np.arange(len(items))[::-1]
    ax.barh(y, mid, 0.55, color=BLUE)
    for k, (_, v) in zip(y, items):
        ax.plot([v["low"], v["high"]], [k, k], color=INK, lw=1.2, solid_capstyle="butt")
        ax.text(max(v["high"], v["median"]) + 0.012 * ax.get_xlim()[1], k, " " + fmt.format(v["median"]) + unit, va="center")
    ax.set_yticks(y, names)
    ax.tick_params(length=0)
    ax.spines["left"].set_visible(False)
    ax.spines["bottom"].set_visible(False)
    ax.set_xticks([])


def time_and_energy():
    s = R[BASE]["summary"]
    fig, (a, b) = plt.subplots(2, 1, figsize=(8, 9.2), height_ratios=(7, 7.5), gridspec_kw=dict(hspace=0.32))
    order = sorted(s["minutes"], key=lambda k: -s["minutes"][k]["median"])
    label = {"driving": "driving to a place", "closing in and looking": "closing in, looking", "checking": "checking the hole", "emptying": "emptying the bin"}
    a.set_xlim(0, 75)
    bars(a, [(label.get(k, k), s["minutes"][k]) for k in order], " min")
    a.set_title("Searching and pulling take a third of the time each")
    use = sorted(s["wh"].items(), key=lambda q: -q[1]["median"])
    top = R[BASE]["summary"]["usable_wh"]["median"]
    low = R[AGED]["summary"]["usable_wh"]["median"]
    b.set_xlim(0, top * 1.12)
    bars(b, [("all, at the battery", s["battery_wh"]), *use], " Wh", "{:.1f}")
    for x, text in ((low, "aged"), (top, "new")):
        b.axvline(x, color=SOFT, lw=1.5, ls=(0, (6, 4)))
        b.text(x - 0.4, 0.5 if text == "new" else 2.5, f"{text}:\n{x:.0f} Wh\nusable", ha="right", va="center", color=SOFT, fontsize=11.5)
    b.set_title("Two hours use about half of a new battery")
    n = s["seeds"]
    fig.text(-0.08, 0.055, f"Simulated, {n} lawns, crown error 5 mm. Bar: middle run. Black line: 10th to 90th percentile.", color=SOFT, fontsize=11)
    save(fig, "time_and_energy.png")


def fate():
    whole = json.loads((HERE / "whole_lawn.json").read_text())["whole lawn"]["runs"]
    rows = [("2 hours,\nerror 5 mm", R[BASE]["runs"]), ("2 hours,\nerror 8 mm", R[WIDE]["runs"]), ("until done,\nerror 5 mm", whole)]
    groups = [("pulled", ("pulled, first try", "pulled, second try"), BLUE), ("tried, still standing", ("tried, left standing",), ORANGE),
              ("overlooked or skipped", ("overlooked by the camera", "seen, not pulled", "ground too uneven"), "#6a4ce2"),
              ("under the tree or the mat, too close to an edge", ("under the tree", "under the mat", "too close to an edge"), "#a8a8a8"), ("not reached in time", ("not reached in time",), "#dedede")]
    fig, ax = plt.subplots(figsize=(8.6, 4.6))
    for y, (_, runs) in zip((2, 1, 0), rows):
        total, x = sum(r["weeds"] for r in runs), 0.0
        for name, keys, colour in groups:
            w = 100 * sum(r["fates"][k] for r in runs for k in keys) / total
            ax.barh(y, w, 0.5, left=x, color=colour, edgecolor="white", lw=2, label=name if y == 2 else None)
            if w >= 4:
                ax.text(x + w / 2, y, f"{w:.0f}", ha="center", va="center", color="white" if colour in (BLUE, "#6a4ce2") else INK)
            x += w
    ax.set_yticks((2, 1, 0), [r[0] for r in rows])
    ax.tick_params(length=0)
    ax.set_xticks([])
    ax.set_xlim(0, 100)
    for k in ("left", "bottom"):
        ax.spines[k].set_visible(False)
    ax.set_title("What becomes of 100 dandelions on the lawn", pad=14)
    ax.legend(loc="upper left", bbox_to_anchor=(-0.02, 0.0), ncols=2, frameon=False, fontsize=11.5, handlelength=1, handleheight=1)
    n, c = [r["weeds"] for _, q in rows for r in q], [r["charges"] for r in whole]
    fig.text(0.02, -0.2, f"Simulated: {len(rows[0][1])}, {len(rows[1][1])} and {len(rows[2][1])} lawns of {whole[0]['lawn_m2']:.0f} square metres with {min(n)} to {max(n)} "
             f"dandelions. Until done: {min(c)} to {max(c)} charges.", color=SOFT, fontsize=10.5)
    save(fig, "fate.png")


def hard():
    """The same lawns under harder conditions: weeds pulled, one dot per lawn."""
    d = json.loads((HERE / "hard_cases.json").read_text())
    n = d["poor fix along the far edge"]["summary"]["seeds"]
    rows = [("main set", R[BASE]["runs"][:n])] + [(k, d[k]["runs"]) for k in d if not k.startswith("until")]
    label = {"poor fix along the far edge": "poor fix along the far edge", "half of the clipped crowns lose their leaves": "half of the clipped crowns\nlose their leaves",
             "poor fix along the far edge, fix limit 3 m": "same, fix limit 3 m", "poor fix along the dock side, fix limit 3 m": "same, fix limit 3 m",
             "holds only up to 16 kPa": "robot holds only\nin softer soil", "heavy going, aged battery": "heavy going,\naged battery"}
    fig, ax = plt.subplots(figsize=(8, 7.4))
    for y, (_, runs) in zip(range(len(rows))[::-1], rows):
        runs = sorted(runs, key=lambda r: r["pulled"])
        v = np.array([r["pulled"] for r in runs])
        lift = np.zeros(len(v))         # dots that would hide each other step up a little
        for k in range(1, len(v)):
            lift[k] = lift[k - 1] + 0.17 if v[k] - v[k - 1] < 1.5 and lift[k - 1] < 0.3 else 0.0
        ok = np.array([r["docked"] and r["away_h"] > 1.9 for r in runs])
        mid = np.median(v)
        ax.plot([mid, mid], [y - 0.27, y + 0.27], color=INK, lw=2.5, zorder=2)
        for share, colour in ((ok, BLUE), (~ok, ORANGE)):
            ax.scatter(v[share], y - 0.1 + lift[share], s=75, color=colour, ec="white", lw=1.2, zorder=3)
        ax.text(78, y, f"{mid:g}", va="center", ha="right", weight="bold")
    ax.set_yticks(range(len(rows))[::-1], [label.get(k, k) for k, _ in rows])
    ax.set_xlim(-2, 78)
    ax.set_xticks(range(0, 71, 10))
    ax.set_ylim(-0.6, len(rows) - 0.4)
    ax.grid(axis="x", color=GRID, lw=1)
    ax.set_axisbelow(True)
    ax.tick_params(length=0)
    ax.spines["left"].set_visible(False)
    ax.set_xlabel("dandelions pulled in one 2-hour run")
    ax.set_title("Hard soil or a poor fix by the dock end the run early", loc="right")
    fig.text(-0.1, -0.02, f"Simulated, the same {n} lawns in every row, crown error 5 mm. Bar and number: middle run.\n"
             "Blue: worked the full time and docked. Orange: gave up early or called for help.", color=SOFT, fontsize=11)
    save(fig, "hard_cases.png")


def crown():
    own = tomllib.loads((HERE / "assumptions.toml").read_text())["crown"]["own_share"]
    rows = [r for r in R["crown model"] if r["own_share"] == own]
    fig, ax = plt.subplots(figsize=(8, 6))
    for e, colour in ((3.0, AQUA), (5.0, BLUE), (8.0, ORANGE)):
        q = {rule: sorted((r["bore_mm"], 100 * r["after_retry"]) for r in rows if r["error_mm"] == e and r["rule"] == rule)
             for rule in ("clipped crowns are lost", "straight line", "crown centre inside is enough")}
        x = [v[0] for v in q["straight line"]]
        ax.fill_between(x, [v[1] for v in q["clipped crowns are lost"]], [v[1] for v in q["crown centre inside is enough"]], color=colour, alpha=0.13, lw=0)
        ax.plot(x, [v[1] for v in q["straight line"]], color=colour, lw=2, marker="o", ms=8, mec="white", mew=1.5)
        ax.text(x[0] - 0.5, q["straight line"][0][1] - (2 if e == 3 else 0), f"error {e:.0f} mm", ha="right", va="center")
    ax.set_xlim(20, 36.5)
    ax.set_xticks(x, [f"{v:.0f}" for v in x])
    ax.set_ylim(0, 100)
    ax.set_yticks(range(0, 101, 25), [f"{v}%" for v in range(0, 101, 25)])
    ax.grid(axis="y", color=GRID, lw=1)
    ax.set_axisbelow(True)
    ax.tick_params(length=0)
    bore = tomllib.loads((HERE.parent / "params.toml").read_text())["screw"]["inside_d"]
    ax.axvline(bore, color=SOFT, lw=1.5, ls=(0, (6, 4)), zorder=0)
    ax.text(bore + 0.3, 3, f"this coil: {bore:.0f} mm", color=SOFT, fontsize=11.5)
    ax.set_xlabel("inside diameter of the coil, mm")
    ax.set_title("Dandelions pulled after at most two tries", pad=12)
    fig.text(0.02, -0.06, "Error: standard deviation per axis between screw and crown. Bands: from \"a clipped crown is lost\"\nto \"crown centre inside is enough\". "
             "Which rule holds must be tested on the bench.\nGeometry only: hard soil, stones and extra aiming error take off about 5 more points.", color=SOFT, fontsize=11)
    save(fig, "crown_error.png")


def lawn_map():
    d = json.loads((HERE / "replay.json").read_text())
    w, x, y = d["lawn"], np.array(d["x"]) / 100, np.array(d["y"]) / 100
    fig, ax = plt.subplots(figsize=(8.6, 8.4))
    ax.fill(*np.array(w["outline"]).T / 100, color="#eef6ea", ec="#9dbb90", lw=1.5)
    ax.fill(*np.array(w["bed"]).T / 100, color="#e2d3c3", ec="#b89c7f", lw=1.5)
    ax.add_patch(plt.Circle(np.array(w["trunk"][:2]) / 100, w["canopy_radius"] / 100, fc="none", ec="#7a9a6c", lw=1.2, ls=(0, (4, 3))))
    ax.add_patch(plt.Circle(np.array(w["trunk"][:2]) / 100, w["trunk"][2] / 100, color="#8a6a4a"))
    ax.fill(*np.array(w["mat"]).T / 100, color="#d9dee6", ec="#9aa7b5", lw=1.2, zorder=1.5)
    ax.plot(x, y, color="#9aa7b5", lw=0.9)
    hit = [q for q in d["weeds"] if q["pulled"]]
    miss = [q for q in d["weeds"] if not q["pulled"] and q["tries"]]
    rest = [q for q in d["weeds"] if not q["pulled"] and not q["tries"]]
    for group, colour, mark, size, name in ((rest, "#b8860b", "+", 45, "not tried"), (miss, ORANGE, "X", 75, "tried, still standing"), (hit, BLUE, "o", 60, "pulled")):
        ax.scatter([q["x"] / 100 for q in group], [q["y"] / 100 for q in group], s=size, c=colour, marker=mark, lw=1.4 if mark == "+" else 1,
                   ec=None if mark == "+" else "white", label=f"{name} ({len(group)})", zorder=3)
    for spots, colour, mark, name in ((w["heaps"], INK, ".", "on the mat"), (w["lying"], "#c0392b", "v", "fell off, left on the lawn")):
        if spots:
            ax.scatter(*np.array(spots).T / 100, s=30, c=colour, marker=mark, label=f"{name} ({len(spots)})", zorder=3.2)
    for key, text, dx in (("dock", "dock", -0.1), ("drop", "drop-off", 0.1)):
        px, py = w[key][0] / 100, w[key][1] / 100
        ax.plot(px, py, "s", color=INK, ms=9, zorder=4)
        ax.annotate(text, (px, py), (px + dx, -1.0), ha="right" if dx < 0 else "left", arrowprops=dict(arrowstyle="-", color=SOFT, lw=1))
    ax.text(9.5, 5.4, "flower\nbed", ha="center", va="center")
    ax.text(w["trunk"][0] / 100, w["trunk"][1] / 100 + 1.05, "tree, poor\nposition fix", ha="center", va="center", fontsize=11.5, bbox=dict(fc="#eef6ea", ec="none", pad=1), zorder=3.5)
    ax.plot([16.5, 18.5], [-1.1, -1.1], color=INK, lw=2)
    ax.text(17.5, -0.75, "2 m", ha="center")
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_title("One simulated run of 2 hours: the path and the dandelions", pad=8)
    ax.legend(loc="upper left", bbox_to_anchor=(-0.02, 1.01), frameon=False, fontsize=11.5, handletextpad=0.3)
    save(fig, "map.png")


if __name__ == "__main__":
    time_and_energy()
    fate()
    hard()
    crown()
    lawn_map()
