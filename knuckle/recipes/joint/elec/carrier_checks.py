"""Checks and entities of the carrier stage."""
from __future__ import annotations
import json
from pathlib import Path

from knuckle.schema import Check, Entity
from .checks import chk


def carrier_checks_and_entities(pl, layout, res, out: Path, ctx=None):
    info, probes, sh, cj, mesh = res["info"], res["probes"], res["sheet"], res["carrier"], res["mesh"]
    cks = []
    ok_solid = info["valid"] and info["solids"] == 1 and bool(mesh.is_watertight)
    cks.append(chk("check:carrier.solid", "Carrier is one valid, watertight solid", 0 if ok_solid else 1, 0, "problems", "max",
                   f"union of {info['layers']} extruded layers (manifold3d): status ok={info['valid']}, solids={info['solids']}, STL watertight={mesh.is_watertight}; "
                   f"STEP (the same layers fused in OpenCascade): valid={info.get('step_valid')}, solids={info.get('step_solids')}", "calculated", ["part:carrier"], "carrier.step", domain="print"))
    w = probes["wire"]
    cks.append(chk("check:carrier.wires_in_channels", "Every wire lies in empty space in the carrier model", w["inside"], 0, "points", "max",
                   f"{w['n']} sample points along every wire at its resting height, tested against the STL (inside the solid = the channel is missing or too shallow)",
                   "calculated", [x["id"] for x in pl["wires"]][:0] + ["part:carrier"], "carrier.stl", domain="print"))
    h = probes["hole"]
    cks.append(chk("check:carrier.holes_open", "Pin holes, through-holes and screw holes are open all the way", h["inside"], 0, "points", "max",
                   f"{h['n']} points down the axis of every hole, tested against the STL", "calculated", ["part:carrier"], "carrier.stl", domain="print"))
    wl = probes["wall"]
    cks.append(chk("check:carrier.walls_3d", "Thinnest plastic wall between two channels, measured on the 3D model", wl["min_mm"], 0.4, "mm", "min",
                   f"{wl['n']} rays across the closest approach of two channels of different nets at half depth, measured on the STL (limit 0.4 mm, one nozzle line; designed 0.45 mm)",
                   "calculated", ["part:carrier"], "carrier.stl", domain="print", warn_at=0.0))
    cks.append(chk("check:carrier.screw_holes", "Screw holes match the layout's keepouts", len(pl["screws"]), len(layout["board_keepouts"]), "holes", "min",
                   "one 3.5 mm M3 clearance hole (3.7 mm in CAD for printer shrink) at the centre of every keepout circle in layout.json", "calculated", ["part:carrier"], "carrier.step", domain="mechanical", warn_at=0.0))
    short = []
    for r in pl["modules"]:
        if r["bodyless"]:
            continue
        rep = next((x for x in info["ledges"] if x["module"] == r["key"]), None)
        n = (rep["ledges"] + rep["pegs"] + rep["posts"]) if rep else 0
        need = 3 if r["role"] in ("mcu", "driver", "motor_encoder", "can") else (2 if r["role"] == "buck" else 1)
        if n < need:
            short.append(f"{r['key']} has {n} of {need}")
    cks.append(chk("check:carrier.module_supports", "Every module has enough ledges or pegs to sit on", len(short), 0, "modules", "max",
                   "ledge blocks on the module's own face at its corners (or its mount-hole pegs), placed where no channel or pocket is; 3 supports for a board (2 for the small regulator), 1 for a part that also stands on its own leads (the leads' 1.2 mm shoulder is the standoff). " + "; ".join(short),
                   "calculated", [r["id"] for r in pl["modules"] if not r["bodyless"]], "carrier.step", domain="mechanical"))
    mind = min(x["drill"] - x["w"] for x in [{"drill": hh["drill"], "w": next((ww["w"] for ww in pl["wires"] if hh["id"] in (ww["a"], ww["b"])), 0.5)} for hh in pl["through_holes"]] or [{"drill": 1.0, "w": 0.5}])
    cks.append(chk("check:carrier.hole_fit", "Through-hole against wire thickness", mind, 0.2, "mm", "min",
                   "hole diameter after printing (the CAD adds 0.2 mm for shrink) minus the wire it carries", "calculated", ["part:carrier"], "carrier.step", domain="print"))
    ids = {x for p in sh["pieces"] for x in p["wire_ids"]}
    missing = [x["id"] for x in pl["wires"] if x["id"] not in ids]
    tot = sum(p["cut_mm"] for p in sh["pieces"])
    cks.append(chk("check:carrier.wire_sheet", "Every wire is in the cut list exactly once", len(missing), 0, "wires", "max",
                   f"{len(sh['pieces'])} pieces cover {len(ids)} of {len(pl['wires'])} wire records; total {tot / 1000:.2f} m of copper", "calculated", ["part:carrier"], "wire_sheet.json", domain="print"))
    cks.append(chk("check:carrier.mass", "Carrier mass", cj["mass_g"], None, "g", "info", f"volume {cj['volume_mm3']:.0f} mm3 times 1.27 g/cm3 (PETG)", "calculated", ["part:carrier"], "carrier.json", domain="mechanical"))
    lab = res["labels"]["totals"]
    cks.append(chk("check:carrier.labels", "Engraved labels", info["labels"], None, "labels", "info",
                   f"{info['labels']} pin and face labels engraved 0.4 mm deep ({lab['engraved_on_carrier']} of {lab['soldered_pins']} soldered pins), "
                   f"{info['labels_skipped']} pin captions left out where no free space was found: those pins are named in the wiring sheet drawing", "calculated", ["part:carrier"], "carrier.step", domain="print"))
    cks.append(chk("check:carrier.pin_labels", "Every soldered pin is named in the wiring sheet drawing or on the carrier", lab["soldered_pins"] - lab["in_drawing"], 0, "pins", "max",
                   f"{lab['soldered_pins']} soldered pins: all {lab['in_drawing']} are captioned in wiring_sheet_front/rear.svg (part, name printed on the part, function), {lab['engraved_on_carrier']} also engraved on the carrier face where they are soldered. "
                   "Names come from the part libraries and are assumed to match each part's silkscreen (MT6701 board: unknown until measured).", "calculated", ["part:carrier", "file:wire_sheet"], "labels.json", domain="electrical"))
    cl = res["clearance"]
    pairs = cl["module_pairs"]
    worst = max(pairs, key=lambda x: x["mm3"]) if pairs else None
    cks.append(chk("check:carrier.module_clearance", "Posts, ledges and pegs stay clear of every other module's body", sum(x["mm3"] for x in pairs), 0.05, "mm3", "max",
                   "solid boolean (manifold3d) of each module's body block (its standoff up to its top, plan outline) against the posts, ledges and pegs of every OTHER module on the same face. "
                   + (f"Worst: the {worst['item_of']} features inside the {worst['body_of']} body, {worst['mm3']} mm3." if worst else "No overlap anywhere."), "calculated",
                   [r["id"] for r in pl["modules"] if not r["bodyless"]], "carrier.step", domain="mechanical", warn_at=0.0))
    for pg in cl["plug"]:
        hit = max(pg["hits"], key=lambda x: x["mm3"]) if pg["hits"] else None
        cks.append(chk("check:carrier.usb_corridor", "USB-C plug corridor is free (11 x 6.5 mm grip, straight out through the wall)", pg["mm3"], 0.5, "mm3", "max",
                       f"the plug as the mechanics check models it (6.65 mm of 8.3 x 2.5 mm metal, then an 11 x 6.5 mm grip) pushed onto the socket along {pg['dir']}, against every module body and "
                       f"every carrier feature on the rear face; nearest housing post {pg['gap_to_posts_mm']} mm from the grip. " + (f"Hits {hit['against']}: {hit['mm3']} mm3." if hit else "Nothing in the way."),
                       "calculated", [f"module:{pg['module']}", "part:carrier"], "carrier.step", domain="mechanical", warn_at=0.0))
        cks.append(chk("check:carrier.usb_direction", "USB-C socket does not point towards -y (the table, in the bench cradle)", pg["dir"][1], -0.5, "", "min",
                       f"y component of the unit vector the socket points along: {pg['dir']}; mechanics warns below -0.6", "calculated", [f"module:{pg['module']}"], "", domain="mechanical", warn_at=0.0))
    hd = cl["heads"]
    if hd["n"]:
        cks.append(chk("check:carrier.motor_heads", "Height of whatever stands over a motor screw head on the front face", hd["tallest_mm"], hd["free_mm"], "mm", "max",
                       f"{hd['n']} M3 heads, plan radius 3.0 mm; tallest thing within reach: {hd['what'] or 'nothing'}; room under the heads {hd['free_mm']:.1f} mm (5.0 mm elsewhere)", "calculated",
                       ["part:carrier", "module:enc"], "carrier.step", domain="mechanical", warn_at=0.0))
    ents = [{"id": "part:carrier", "title": "Circuit carrier (printed, with wire channels)", "domain": "electrical", "value": cj["mass_g"], "unit": "g",
             "note": f"3 mm PETG disc, R {pl['radius']:.0f} mm, {len(pl['wires'])} wires in channels, {len(pl['through_holes'])} through-holes, {info['labels']} labels",
             "confidence": "calculated", "source": "carrier/carrier.step", "depends_on": [r["id"] for r in pl["modules"]] + [x["id"] for x in pl["wires"]]},
            {"id": "file:wire_sheet", "title": "Wire cut list in fitting order", "domain": "electrical", "value": sh["totals"]["cut_mm_total"], "unit": "mm",
             "note": f"{sh['totals']['pieces']} pieces", "confidence": "calculated", "source": "carrier/wire_sheet.json", "depends_on": [x["id"] for x in pl["wires"]]}]
    for p in sh["pieces"]:
        ents.append({"id": f"step:wire.{p['piece']}", "title": f"Fit wire {p['piece']}: {p['from']['text']} to {p['to']['text']}", "domain": "electrical", "value": p["cut_mm"], "unit": "mm",
                     "note": f"{p['diameter_mm']} mm wire, {p['face']} face; then check {p['check_after']['beep'][:1]}", "confidence": "calculated", "source": "wire_sheet.json",
                     "depends_on": list(p["wire_ids"])})
    for c in cks:
        ents.append({"id": c["id"], "title": c["title"], "domain": "electrical", "value": c["value"], "unit": c["unit"], "note": c["method"], "confidence": c["confidence"],
                     "source": c["evidence"], "depends_on": list(c["entities"])})
    (out / "checks.json").write_text(json.dumps([Check(**c).model_dump(mode="json") for c in cks], indent=1))
    (out / "entities.json").write_text(json.dumps([Entity(**e).model_dump(mode="json") for e in ents], indent=1))
    return cks, ents
