"""Turn the placed and routed board into the model objects and files the other stages read."""
from __future__ import annotations
import math

from .parts import (part, to_board, to_board_3d, body_polygon, STANDOFF_MM, TAIL_MM, PCB_T_MM, HOLE_COMP_MM, WALL_MM, EDGE_MM)
from .design import REFS, CHAN, CLASS_OF
from .wires import build_wires
from . import electrical as EL


def module_records(mods, nets, poses, parts_by_key, layout, enc_standoff):
    """placement.json modules: everything the carrier, the renders and the checks need per module (board frame, mm)."""
    net_of = {s: n for n in nets for s in n.pins}
    recs = []
    for m in mods:
        p = parts_by_key[m.key]; ps = poses[m.key]
        c = (ps[0], ps[1])
        pads, unfitted = [], []
        for pin, q in p.pins.items():
            s = f"{m.key}.{pin}"
            x, y = to_board(q, c, ps[2], m.side)
            if s not in net_of:
                unfitted.append({"pin": pin, "x": x, "y": y})
                continue
            n = net_of[s]
            pads.append({"pin": pin, "label": p.label(pin), "x": x, "y": y, "pocket": p.pocket_d(pin), "drill": p.drill(pin),
                         "net": n.key, "wire_mm": n.wire_mm, "layers": "both" if p.bodyless else ("front" if m.side == "rear" else "rear"),
                         "back_pad": pin in p.back_pads})
        standoff = enc_standoff if m.key == "enc" else p.standoff
        body = [] if p.bodyless else [list(q) for q in body_polygon(p, c, ps[2], m.side).exterior.coords[:-1]]
        holes = []
        for hx, hy in p.mount_holes:
            x, y = to_board((hx, hy), c, ps[2], m.side)
            holes.append({"x": x, "y": y, "d": p.mount_d})
        rec = {"key": m.key, "id": f"module:{m.key}", "lib": m.lib, "title": m.title, "role": p.role, "ref": REFS[m.key], "side": m.side,
               "x": ps[0], "y": ps[1], "theta": ps[2], "bodyless": p.bodyless, "body": body,
               "size": list(p.size), "height": p.height, "standoff": standoff, "pcb_t": PCB_T_MM,
               "pads": pads, "unfitted": unfitted, "mount_holes": holes, "name": p.name, "confidence": p.confidence,
               "size_confidence": p.size_confidence, "builtin": p.builtin, "notes": p.notes}
        if p.usb_edge:
            tip = to_board((p.body_off[0], p.body_off[1] + p.size[1] / 2 + p.usb_edge["overhang_mm"]), c, ps[2], m.side)
            ctr = to_board((p.body_off[0], p.body_off[1] + p.size[1] / 2 - 1.0), c, ps[2], m.side)
            rec["usb"] = {"tip": list(tip), "centre": list(ctr), "opening_mm": p.usb_edge["opening_mm"]}
        recs.append(rec)
    return recs


def mirror_error(recs, parts_by_key):
    """largest disagreement (mm) between the 2D mirror-aware pin transform and an independent 3D rotation, over every pin of every module"""
    worst = 0.0
    for r in recs:
        p = parts_by_key[r["key"]]
        for pin, q in p.pins.items():
            a = to_board(q, (r["x"], r["y"]), r["theta"], r["side"])
            b = to_board_3d(q, (r["x"], r["y"]), r["theta"], r["side"])
            worst = max(worst, abs(a[0] - b[0]), abs(a[1] - b[1]))
        for pd in r["pads"]:
            a = to_board(p.pins[pd["pin"]], (r["x"], r["y"]), r["theta"], r["side"])
            worst = max(worst, abs(a[0] - pd["x"]), abs(a[1] - pd["y"]))
    return worst


def make_wires(ex, recs, nets, hw):
    """tracks -> numbered wires with electrical numbers. Returns (wires, holes)."""
    ref_to_key = {r["ref"]: r["key"] for r in recs}
    raw, holes, issues = build_wires(ex["tracks"], ex["vias"], ex["pads"], ref_to_key)
    order = {n.key: i for i, n in enumerate(nets)}
    wm = {n.key: n.wire_mm for n in nets}
    for w in raw:
        w["chan"] = w["w"]; w["w"] = wm[w["net"]]            # tracks carry the channel width, the wire is the conductor
    raw.sort(key=lambda w: (order[w["net"]], w["side"] != "rear", w["path"][0][0], w["path"][0][1]))
    out = []
    for i, w in enumerate(raw, 1):
        w = dict(w)
        w["id"] = f"wire:W{i:02d}"
        w.update(EL.wire_numbers(w, hw))
        out.append(w)
    return out, holes


def clean_holes(holes):
    for h in holes:
        h["id"] = h["id"]
    return holes
