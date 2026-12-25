"""Pictures of the budget, drawn from budget.py. Run: uv run python robots/dentist/budget/figures.py"""
from math import radians

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

import budget as B

INK, SOFT, GRID = "#191919", "#666666", "#e4e4e4"
BLUE, ORANGE, AQUA, PALE, RED = "#257de0", "#f47230", "#00b894", "#c9ced6", "#c62f30"
plt.rcParams.update({"font.family": ["Inter", "DejaVu Sans"], "font.size": 14, "text.color": INK, "axes.labelcolor": SOFT,
                     "xtick.color": SOFT, "ytick.color": INK, "axes.edgecolor": GRID, "axes.spines.top": False,
                     "axes.spines.right": False, "figure.dpi": 140, "savefig.facecolor": "white"})


def save(fig, name, title, sub=""):
    h = fig.get_figheight()
    fig.text(0.03, 1 - 0.18 / h, title, fontsize=17, fontweight="bold", va="top")
    fig.text(0.03, 1 - 0.55 / h, sub, fontsize=12.5, color=SOFT, va="top", linespacing=1.35)
    fig.savefig(B.HERE / name)
    plt.close(fig)


def bars(ax, names, values, colors, fmt, pad):
    y = np.arange(len(names))[::-1]
    ax.barh(y, values, height=0.56, color=colors)
    ax.set_yticks(y, names)
    ax.tick_params(length=0)
    ax.spines[["left", "bottom"]].set_visible(False)
    ax.set_xticks([])
    for a, v in zip(y, values):
        ax.text(v + pad, a, fmt.format(v), va="center", fontsize=13, bbox=dict(facecolor="white", edgecolor="none", pad=0.8))


GROUPS = {  # 3D model part names, by what they are for
    "wheels, steering, their servos": ("tyre", "rim", "knuckle", "sts3032", "bearing6800"),
    "body, shell and foot": ("tub", "deck", "shell", "bumper", "face_plate", "board_wall", "foot", "fin", "shoe", "crank", "mast_side", "stop_button", "soft_mount", "plug_holder", "foot_flap"),
    "screw, lift and their servos": ("st3215", "coil", "sts3250", "spindle", "spur", "spline_sleeve", "rod_foot", "gear_cover", "cradle", "cradle_cap", "lead_screw", "lift_gear", "lift_motor_gear", "nut", "mast_top",
                                     "tip_guide", "upright_guide", "pivot_pin", "release_disc", "bearing6804", "bearing6701", "bearing688", "thrust_bearing"),
    "battery and its case": ("battery", "battery_case", "battery_lid", "battery_tongue", "contact_band"),
    "bin": ("bin", "paddle", "paddle_pinion", "paddle_sector", "rear_door", "door_key", "door_lever"),
}


def mass(r):
    parts = {k: v["g"] for k, v in r["mass"]["parts"].items()}
    g = {name: sum(parts.pop(k, 0.0) for k in members) for name, members in GROUPS.items()}
    g["electronics, wires, screws"] = sum(parts.values())
    g = dict(sorted(g.items(), key=lambda q: -q[1]))
    fig, ax = plt.subplots(figsize=(7.2, 4.4))
    fig.subplots_adjust(0.42, 0.04, 0.90, 0.76)
    bars(ax, list(g), list(g.values()), BLUE, "{:.0f} g", 12)
    save(fig, "mass.png", f"About {sum(g.values()) / 1000:.2f} kg with an empty bin",
         "From the 3D model, printed parts weighed as they will be printed.")


def tipping(r):
    t = r["tipping"]
    a = np.radians(t["heading_deg"] + [360])
    fig = plt.figure(figsize=(7.2, 7.4))
    ax = fig.add_axes([0.10, 0.05, 0.80, 0.74], projection="polar")
    ax.set_theta_zero_location("E")
    ax.set_theta_direction(-1)          # rear at the bottom, front at the top
    ax.plot(a, t["empty"] + t["empty"][:1], color=BLUE, lw=2.4)
    ax.plot(a, t["full"] + t["full"][:1], color=ORANGE, lw=2.4)
    ax.plot(a, [t["limit_deg"]] * len(a), color=SOFT, lw=1.5, ls=(0, (6, 4)))
    ax.set_ylim(0, 60)
    ax.set_yticks([10, 20, 30, 40, 50], ["10°", "", "30°", "", "50°"], fontsize=11, color=SOFT)
    ax.set_rlabel_position(22)
    ax.set_xticks(np.radians([0, 90, 180, 270]), ["right", "rear", "left", "front"])
    ax.grid(color=GRID)
    ax.spines["polar"].set_visible(False)
    halo = dict(facecolor="white", edgecolor="none", pad=1.5)
    ax.text(radians(118), 47, "blue: bin empty", ha="center", va="center", bbox=halo, fontsize=13)
    ax.text(radians(270), 47, "orange: bin full of wet weeds", ha="center", va="center", bbox=halo, fontsize=13)
    ax.text(radians(200), 15, f"needed: {t['limit_deg']:.0f}°", color=SOFT, ha="center", bbox=halo, fontsize=13)
    least = min(t["empty"] + t["full"])
    save(fig, "tipping.png", f"It rolls over at {least:.1f}° or more, {'just ' if least - t['limit_deg'] < 2 else ''}above what it needs" if least >= t["limit_deg"] else "It rolls over too early",
         "Slope at which it rolls over, by direction. Needed = 15° slope\n+ one wheel on a 20 mm bump + a hard stop.")


def energy(r):
    e = r["energy"]
    fig, (a, b) = plt.subplots(2, 1, figsize=(7.2, 7.6), height_ratios=[8, 4])
    fig.subplots_adjust(0.43, 0.03, 0.88, 0.82, hspace=0.32)
    use = dict(sorted(e["use_wh"].items(), key=lambda q: -q[1]))
    bars(a, [k.replace(", a sixth of driving time", "").replace("other electronics, servos standing by", "electronics, idle servos") for k in use], list(use.values()), BLUE, "{:.1f}", 0.15)
    a.set_title(f"Used in 2 h: {e['total_wh']:.0f} Wh", loc="left", fontsize=14, fontweight="bold")
    have = e["available_wh"]
    bars(b, [k.replace(" C", " °C") + " " for k in have], list(have.values()), PALE, "{:.1f}", 0.9)
    b.axvline(e["total_wh"], color=SOFT, lw=1.5, ls=(0, (6, 4)))
    b.text(e["total_wh"] - 0.7, 3.42, f"needed {e['total_wh']:.1f}", ha="right", fontsize=12, color=SOFT)
    b.set_ylim(-0.5, 3.75)
    b.set_title("In the battery, a fifth kept in reserve, Wh", loc="left", fontsize=14, fontweight="bold")
    old, h = e["run_hours"]["aged, 5 C"], e["hours"]
    save(fig, "energy.png", f"Even an old, cold battery lasts {old:.1f} h" if old >= 2 else f"An old, cold battery lasts only {old:.2f} h",
         f"{B.A['pulls']} pulls in moist soil: {h['searching'] * 60:.0f} min searching, {h['pulling'] * 60:.0f} min pulling, {h['looking'] * 60:.0f} min looking\nclosely and {h['to the drop-off and back'] * 60:.0f} min emptying the bin.")


def rail(r):
    v = r["rail_6v_a"]
    lim = B.A["rail_a"]
    fig, ax = plt.subplots(figsize=(7.2, 5.4))
    fig.subplots_adjust(0.47, 0.04, 0.89, 0.80)
    bars(ax, [k.replace("deg", "°").replace("5 °", "5°") for k in v], list(v.values()), [ORANGE if x > lim else BLUE for x in v.values()], "{:.2f} A", 0.2)
    ax.axvline(lim, color=SOFT, lw=1.5, ls=(0, (6, 4)))
    ax.set_ylim(-0.6, len(v) - 0.1)
    ax.text(lim + 0.12, len(v) - 0.45, f"regulator {lim:.0f} A", color=SOFT, fontsize=12.5)
    save(fig, "rail_6v.png", "At most four small servos may start at once",
         "Current on the 6 V supply. Orange is over the regulator's limit.")


if __name__ == "__main__":
    result = B.run()
    for f in (mass, tipping, energy, rail):
        f(result)
