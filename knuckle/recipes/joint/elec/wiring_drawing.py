"""The wiring sheet drawing: one large, fully labelled picture per face (wiring_sheet_front.svg/png, wiring_sheet_rear.svg/png).
Every pin a person solders on that face carries a caption `U2 VM` (part, the name printed on the part, and its function when that differs),
every hand-bent hole its number, and the part list and net colours stand beside it."""
from __future__ import annotations
from pathlib import Path

from . import render
from .carrier_geom import pin_caption


def captions(pl: dict) -> dict:
    return {f"{r['key']}.{p['pin']}": pin_caption(r, p) for r in pl["modules"] for p in r["pads"]}


def draw_all(pl: dict, plan: dict, sheet_doc: dict, lab: dict, out: Path, log=lambda m: None) -> dict:
    out = Path(out)
    pl_render = {k: pl[k] for k in ("radius", "edge_mm", "screws", "modules")}
    engraved = {f"{p['mod']}.{p['pin']}" for f in ("front", "rear") for p in plan["labels"][f] if p["pin"]}
    caps = captions(pl)
    drawn = {}
    for face in ("front", "rear"):
        title = f"Wiring sheet, {face} face: every pin soldered on this face"
        r = render.render(pl_render, pl["wires"], pl["through_holes"], face, str(out / f"wiring_sheet_{face}.svg"), str(out / f"wiring_sheet_{face}.png"),
                          title=title, sheet=True, engraved=engraved, captions=caps)
        drawn[face] = r
    lab["drawing"] = {"files": [f"wiring_sheet_{f}.{e}" for f in ("front", "rear") for e in ("svg", "png")],
                      "pins_drawn": sorted({k for r in drawn.values() for k in r["pins_drawn"]})}
    return drawn
