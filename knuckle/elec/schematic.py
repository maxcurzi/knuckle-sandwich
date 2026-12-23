"""Generated block schematic (SVG): every module a box, every connected pin labelled with its net, power and signal flow by colour.
This is a drawing of the netlist the board was built from, not a KiCad schematic (no ERC)."""
from __future__ import annotations
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Circle

from .render import NET_COLOR

COLS = [["xt30", "tvs", "cap", "buck", "d5v"], ["mcu"], ["driver", "enc"], ["can", "canout", "oenc", "motor"]]


def draw(recs: list[dict], nets: list, out_svg: str, title: str):
    by = {r["key"]: r for r in recs}
    net_of = {s: n for n in nets for s in n.pins}
    pos = {}
    fig = plt.figure(figsize=(21, 11.5), dpi=100)
    ax = fig.add_axes([0.01, 0.01, 0.98, 0.93]); ax.axis("off"); fig.patch.set_facecolor("#f4efe6")
    colx = [0.5, 5.8, 14.6, 21.2]
    ROW = 0.62
    for ci, col in enumerate(COLS):
        y = 0.0
        for key in col:
            if key not in by:
                continue
            r = by[key]
            pads = sorted(r["pads"], key=lambda p: p["pin"])
            h = 0.9 + ROW * len(pads)
            x0 = colx[ci]; w = 3.4
            ytop = -y
            ax.add_patch(FancyBboxPatch((x0, ytop - h), w, h, boxstyle="round,pad=0.02,rounding_size=0.12", fc="#fffaf0", ec="#2d2a26", lw=1.4))
            ax.text(x0 + w / 2, ytop - 0.34, f"{r['ref']}  {r['title']}", ha="center", va="center", fontsize=10.5, weight="bold", color="#2d2a26")
            ax.text(x0 + w / 2, ytop - 0.68, f"{r['name'][:34]}  ({'rear' if r['side'] == 'rear' else 'front'} face)", ha="center", va="center", fontsize=7, color="#6b5d44")
            for i, p in enumerate(pads):
                py = ytop - 1.05 - ROW * i
                n = net_of[f"{key}.{p['pin']}"]
                left = ci < 2 or key in ("enc",)
                col = NET_COLOR.get(n.key, "#444")
                if ci in (0,):
                    px = x0 + w; sx = px + 0.9; ha = "left"
                else:
                    px = x0; sx = px - 0.9; ha = "right"
                    if ci == 1 and p["net"] in ("PWM_A", "PWM_B", "PWM_C", "EN", "CS_A", "CS_B", "SSI_CSN", "SSI_CLK", "SSI_DO", "SDA", "SCL", "CAN_TX", "CAN_RX", "3V3", "GND", "5V"):
                        px = x0 + w; sx = px + 0.9; ha = "left"
                ax.plot([px, sx], [py, py], color=col, lw=2.2, solid_capstyle="round")
                ax.add_patch(Circle((px, py), 0.07, fc=col, ec="none"))
                inside = x0 + 0.15 if px == x0 else x0 + w - 0.15
                ax.text(inside, py, p["label"], ha="left" if px == x0 else "right", va="center", fontsize=8, color="#2d2a26")
                ax.text(sx + (0.08 if ha == "left" else -0.08), py + 0.0, n.key, ha=ha, va="center", fontsize=8, weight="bold", color=col)
            y += h + 0.55
    ax.set_xlim(0, 26.0); ax.set_ylim(-17.5, 0.5)
    fig.suptitle(title, fontsize=13, weight="bold", color="#2d2a26", y=0.985)
    fig.text(0.5, 0.008, "Pins carrying the same net name are the same piece of copper. Colours match the board renders. The same netlist as an ERC-checked KiCad schematic is in schematic.kicad_sch.",
             ha="center", fontsize=8, color="#6b5d44")
    fig.savefig(out_svg)
    plt.close(fig)
