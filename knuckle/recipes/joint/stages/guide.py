"""Stage `guide`: the ordered assembly guide, generated from mechanics.json `assembly_order`, the carrier's wire sheet and the electronics.

Reads  mechanics/assembly.json, mechanics/mechanics.json, carrier/wire_sheet.json, electronics/electronics.json (+ placement.json), size/sizing.json, bom/bom.json (optional).
Writes guide.json, checks.json, entities.json.

How it is put together
  * Mechanical steps come from `assembly_order` (title, note, tools, needs are mechanics' own words).  The module items of that list are not steps of their
    own: the boards are fitted in the bench block, which is built from the wire sheet and placed right before the step that installs the circuit carrier.
  * The bench block follows the wire sheet's own phases (A: rear-face boards pushed in from the rear, front-face wires laid thick first;  B: the angle
    sensor board;  C: the rear face and the ends that pass through the carrier).  One wire (one cut piece) is ONE LINE of a step; the step's `check`
    carries the beep and no-beep pairs of the sheet.  Pieces are grouped in the sheet's own order into a handful of steps, never one step per wire.
  * The motor leads and the output-sensor cable are soldered to their pads after the carrier is on its posts.
  * `assembly_order` shapes accepted: "part:id" | {"parts": [...], "title", "note", "needs", "tools", "minutes", "check"} | {"part": id}.
    A part missing from the order is added in a last step and reported in guide.json `issues` (and fails check:guide.coverage).
  * Wire sheet shapes accepted: {"pieces": [...], "phases": [...], "final_continuity": {...}, "totals": {...}} (the real one), or a plain list or
    {"wires": [...]} of wires (stand-in upstream).

Rules enforced and tested (tests/test_make.py): every part and every wire is installed in exactly one step; a step only needs things installed in an
earlier step (or the printed carrier that is on the bench); wires come after the boards they join; continuity is checked before the first power-up,
and the first power-up is current-limited.
"""
from __future__ import annotations
import json, math, re
from collections import Counter

from .. import graph
from ..make import mech
from knuckle.schema import Check, Entity, Part

PHASES = ["prepare", "mechanics", "electronics", "wiring", "closing", "first power-up", "calibration", "verify"]
MIN = dict(printed=3, bought=3, module=4, fastener=2, wire=2)
MAX_LINES_PER_STEP = 8
NOTICE = "Nothing in this guide has been tried on real hardware yet: no part has been printed, soldered or powered. Treat every number as an estimate and stop if the joint does something this guide does not say."


def _solder_note(carrier_material: dict, carrier_key: str) -> str:
    return ("Iron at 300 C, 0.5 to 0.8 mm solder with a flux core, a little extra flux on the pad. %s softens well below the iron's temperature: keep the iron on each joint "
            "for 3 seconds at most, then leave it alone for 5 seconds before touching the next pad on the same board." % carrier_key)


def _sheet(ctx, el, placement):
    """Normalised wire sheet: dict(pieces=[...], phases=[...], final={...}, totals={...}, real=bool).  Each piece: piece, wire_ids, net, diameter_mm, cut_mm, faces, kind,
    from_text, to_text, solder_at, notes, beep, no_beep, step."""
    try:
        d = ctx.load("carrier/wire_sheet.json")
    except Exception:
        d = None
    wires_el = el.get("wires", [])
    by_id = {w["id"]: w for w in wires_el}
    nets = {n["id"]: n for n in el.get("nets", [])}
    if isinstance(d, dict) and d.get("pieces"):
        pieces = []
        for p in sorted(d["pieces"], key=lambda p: p.get("step", 0)):
            ca = p.get("check_after") or {}
            pieces.append(dict(piece=p.get("piece", ""), wire_ids=list(p.get("wire_ids", [])), net=p.get("net", ""), diameter_mm=p.get("diameter_mm"), cut_mm=p.get("cut_mm"),
                               faces=list(p.get("faces") or [p.get("face", "front")]), face=p.get("face", ""), kind=p.get("kind", ""),
                               from_text=(p.get("from") or {}).get("text", ""), to_text=(p.get("to") or {}).get("text", ""), from_node=(p.get("from") or {}).get("node", ""), to_node=(p.get("to") or {}).get("node", ""),
                               solder_at=list(p.get("solder_at", [])),
                               notes=list(p.get("notes", [])), beep=[tuple(x) for x in ca.get("beep", [])], no_beep=[tuple(x) for x in ca.get("no_beep", [])], step=p.get("step", 0)))
        return dict(pieces=pieces, phases=d.get("phases", []), final=d.get("final_continuity", {}) or {}, totals=d.get("totals", {}), real=True)
    rows = d if isinstance(d, list) else (d or {}).get("wires") or (d or {}).get("cut_list") or (d or {}).get("items") or []
    out = []
    for i, r in enumerate(rows):
        w = dict(by_id.get(r.get("id"), {}))
        w.update(r)
        out.append(w)
    if not rows:                                      # no sheet: the electronics' own list in its own order
        out = [dict(w) for w in wires_el]
    pieces = []
    for i, w in enumerate(out):
        n = nets.get(w.get("net", ""), {})
        a, b = w.get("a", "?"), w.get("b", "?")
        pieces.append(dict(piece="P%02d" % (i + 1), wire_ids=[w["id"]], net=w.get("net", "").replace("net:", ""), diameter_mm=w.get("wire_mm") or n.get("wire_mm") or 0.5,
                           cut_mm=w.get("cut_mm") or w.get("cut"), faces=[w.get("side", "rear")], face=w.get("side", "rear"), kind=n.get("kind", ""),
                           from_text=a.replace(".", " pin "), to_text=b.replace(".", " pin "), solder_at=[x for x in (a, b) if "." in x], notes=[], beep=[(a, b)] if "." in a and "." in b else [],
                           no_beep=[], step=i + 1))
    return dict(pieces=pieces, phases=[], final={}, totals={}, real=False)


def _order_items(mj: dict):
    raw = mj.get("assembly_order") or []
    items = []
    for r in raw:
        if isinstance(r, str):
            items.append(dict(parts=[r]))
        elif isinstance(r, dict):
            ids = r.get("parts") or ([r["part"]] if "part" in r else None) or ([r["id"]] if "id" in r else []) or r.get("ids") or []
            items.append(dict(r, parts=[i for i in ids]))
    return items


def _cam(target, dist, az=35, el=25, amount=0.0):
    return dict(azimuth_deg=az, elevation_deg=el, target_mm=[round(x, 1) for x in target], distance_mm=round(dist, 0), explode_amount=amount)


def _module_of(pin: str) -> str:
    return "module:" + pin.split(".")[0] if "." in pin else ""


@graph.stage("guide", deps=("size", "mechanics", "electronics", "carrier", "bom"), uses=("requirements",),
             files=("knuckle/recipes/joint/make/*.py", "library/modules.json", "library/bearings.json", "library/hardware.json", "library/motors.json", "library/materials.json"))
def guide_stage(ctx):
    sz = ctx.load("size/sizing.json")
    req = ctx.intent.requirements
    parts = mech.load_parts(ctx)
    pm = {p.id: p for p in parts}
    try:
        mj = ctx.load("mechanics/mechanics.json")
    except FileNotFoundError:
        mj = {}
    el = ctx.load("electronics/electronics.json")
    try:
        placement = ctx.load("electronics/placement.json")
    except Exception:
        placement = {}
    place_mod = {m.get("id"): m for m in placement.get("modules", [])}
    sheet = _sheet(ctx, el, placement)
    wire_ids = {w["id"] for w in el.get("wires", [])} | {i for p in sheet["pieces"] for i in p["wire_ids"]}
    wire_el = {w["id"]: w for w in el.get("wires", [])}
    modlib, bearings, hw, motors, mats = mech.library("modules"), mech.library("bearings"), mech.library("hardware"), mech.library("motors"), mech.library("materials")
    elmods = {m["id"]: m for m in el.get("modules", [])}
    motor_lib = motors.get(sz["motor"], {})
    carrier_key = mech.material_key(sz.get("material_carrier", "PETG"))
    solder_note = _solder_note(mats.get(carrier_key, {}), carrier_key)
    bom_lines, bom_measure = [], []
    try:
        b = ctx.load("bom/bom.json")
        bom_lines = b.get("lines", b) if isinstance(b, (dict, list)) else []
        bom_measure = [m.get("what", "") for m in b.get("measure_on_arrival", [])] if isinstance(b, dict) else []
    except Exception:
        pass
    issues = []
    parts_non_wire = [p for p in parts if p.id not in wire_ids]
    ids_all = [p.id for p in parts_non_wire]
    circuit = next((p for p in parts_non_wire if p.kind == "printed" and mech.is_circuit_carrier(p)), None)
    carrier_id = circuit.id if circuit else None
    motor_part = next((p for p in parts_non_wire if p.role == "motor" and p.kind == "bought" and re.search("motor", p.id + p.name, re.I)), None)
    bus_v = float(req.bus_v)

    # ---------------------------------------------------------------- order of the part items
    items = _order_items(mj)
    if not items:
        issues.append("mechanics.json has no assembly_order: parts are listed in assembly.json order (printed, bought, fasteners)")
        k = {"printed": 0, "bought": 1, "module": 2, "fastener": 3}
        items = [dict(parts=[p.id]) for p in sorted(parts_non_wire, key=lambda p: k.get(p.kind, 4))]
    seen, clean = set(), []
    for it in items:
        ids = []
        for pid in it["parts"]:
            if pid not in pm:
                issues.append("assembly_order names %s which is not in assembly.json: ignored" % pid)
            elif pid in seen:
                issues.append("assembly_order installs %s twice: second mention ignored" % pid)
            else:
                ids.append(pid); seen.add(pid)
        if ids:
            clean.append(dict(it, parts=ids))
    missing = [i for i in ids_all if i not in seen]
    if missing:
        issues.append("not in assembly_order, added in a last step: %s" % ", ".join(missing))
        clean.append(dict(parts=missing, title="Remaining parts"))
    items = clean
    module_ids = [i for it in items for i in it["parts"] if pm[i].kind == "module"]
    for it in items:                                     # boards are not mechanical steps: the bench block fits them
        it["parts"] = [i for i in it["parts"] if pm[i].kind != "module"]
    items = [it for it in items if it["parts"]]
    cap_re = re.compile(r"rear.?cap|end.?cap|back.?cover|rear.?cover|lid", re.I)
    cap_items = [it for it in items if all(cap_re.search(i + " " + pm[i].name) for i in it["parts"])]   # closed only after the power-up
    mech_items = [it for it in items if it not in cap_items]
    ins_at = next((n for n, it in enumerate(mech_items) if carrier_id in it["parts"]), None)

    steps, installed, bench_installed = [], [], []

    def centroid(ids):
        pts = []
        for i in ids:
            p = pm.get(i)
            if p:
                t = p.transform
                pts.append([t[3], t[7], t[11]])
        return list(map(float, __import__("numpy").mean(pts, axis=0))) if pts else [0, 0, 48]

    wires_done = []

    def add(phase, title, instr, ins=(), shown=(), highlight=None, tools=(), fasteners=(), minutes=5, check="", warnings=(), measure=(), needs=(), workspace="stack",
            wires_h=(), camera=None, note_entities=()):
        n = len(steps) + 1
        part_ins = [i for i in ins if i not in wire_ids]
        wire_ins = [i for i in ins if i in wire_ids]
        hl = part_ins if highlight is None else list(highlight)
        st = dict(id="step:%d" % n, n=n, phase=phase, workspace=workspace, title=title, instructions=list(instr), installs=list(ins),
                  parts_shown=[x for x in dict.fromkeys(shown) if x not in wire_ids], wires_shown=list(dict.fromkeys(wires_done + wire_ins)),
                  parts_highlighted=list(dict.fromkeys(hl)), wires_highlighted=list(wires_h) or wire_ins,
                  explode=camera or _cam(centroid(hl or part_ins), 170, amount=0.0),
                  tools=list(dict.fromkeys(tools)), fasteners=list(fasteners), minutes=minutes, check=check, warnings=list(dict.fromkeys(warnings)), measure=list(measure),
                  needs=list(dict.fromkeys(needs)), entities=list(dict.fromkeys(list(ins) + list(note_entities))))
        steps.append(st)
        wires_done.extend(wire_ins)
        return st

    # ---------------------------------------------------------------- phase: prepare (no installs)
    add("prepare", "Print the fit-test coupon", [
        "Open print.json. Plate 00 is the fit-test coupon: a small plate with the wire channels, the pin and bearing holes, an insert hole and the gear pairs.",
        "Print plate 00 (plates/plate_00_coupon.gcode.3mf) on the textured PEI plate, exactly as it is: the settings are inside the file. Print nothing else yet.",
        "Do not re-slice or edit it: the checks in print.json were made on this exact file."], tools=["X1C printer", "PETG filament"], minutes=10,
        check="The coupon is flat on the bed, the text is readable and no wire channel has filled in.",
        warnings=["Dry PETG prints cleaner; a stringy coupon gives wrong fit numbers.", NOTICE], camera=_cam([0, 0, 0], 200))
    add("prepare", "Read the coupon and print the other plates", [
        "Press real parts into the coupon: the 0.5 and 0.8 mm wire, a dowel, a bearing, a heat-set insert, then turn the gear pairs on their posts.",
        "Write down the smallest size that works for each feature (print.json, coupon.tests has the rule for each one).",
        "If a number differs from the design, change it in the design and rebuild before printing the other plates.",
        "Then print every other plate in print.json, one material at a time. Remove brims and supports gently and never file the gear teeth."],
        tools=["calipers", "soldering iron (for the insert)", "dowel pins", "bearings", "heat-set inserts", "0.5 mm and 0.8 mm tinned copper wire", "side cutters", "X1C printer"],
        minutes=45, check="Every coupon test has a chosen size written down, and every printed part in the parts list exists and is not warped (lay a straightedge on each flat face).",
        measure=["wire channel width (0.5 and 0.8 mm wire)", "dowel hole diameter", "bearing seat diameter", "M3 insert hole diameter", "gear clearance"],
        warnings=["Printed holes come out about %.1f mm small." % hw["print"]["hole_undersize_mm"]], camera=_cam([0, 0, 0], 200))
    ver_notes = []
    for m in el.get("modules", []):
        lm = modlib.get(m.get("library_id", ""), {})
        ver_notes += [("%s: %s" % (lm.get("name", m["id"]), n)) for n in lm.get("notes", []) if re.search(r"version|v\d\.\d|measure|unknown|only", n, re.I)]
    bom_txt = []
    for ln in (bom_lines if isinstance(bom_lines, list) else []):
        if isinstance(ln, dict):
            q = ln.get("qty", 1)
            u = ln.get("unit") if ln.get("unit") not in (None, "", "each", "pcs", "piece") else ""
            bom_txt.append("%s%s x %s" % (("%g" % q) if isinstance(q, (int, float)) else q, (" " + u) if u else "", ln.get("item") or ln.get("name") or ln.get("id") or "item"))
    add("prepare", "Check the bought parts", [
        "Lay out everything on the parts list (bom.csv), one line at a time, and tick it off." if bom_txt else "Lay out every bought part and module listed in this guide.",
        "Read the silkscreen on the driver board: it must be the version this guide names.", "Measure the items listed under Measure with calipers, not from the datasheet."] + bom_txt,
        tools=["calipers", "multimeter", "magnifier"], minutes=15, check="The driver version matches, the motor rotor turns freely by hand with a slight magnetic cogging, nothing is bent.",
        warnings=ver_notes[:6], measure=[n for n in ver_notes if re.search(r"measure|unknown", n, re.I)][:6] + [m for m in bom_measure if m][:6] + ["height of the driver board and the encoder board above the carrier", "outline of the encoder board"])

    # ---------------------------------------------------------------- the words of a mechanical step
    seen_tech = set()

    def qty_name(p):
        q = "%d x " % p.qty if p.qty > 1 else ""
        return q + p.name

    def describe(ids, ordinal):
        """You-need line, technique lines (each only the first time they come up), tools, fasteners, warnings, check."""
        lines, tools, fast, warn, chk = [], [], [], [], []
        ps = [pm[i] for i in ids]
        lines.append("You need: " + "; ".join(qty_name(p) for p in ps) + ".")
        for p in ps:
            lib = p.library_id
            blob = (p.id + " " + p.name + " " + lib).lower()
            if p.kind == "fastener":
                fast.append(dict(id=p.id, name=p.name, qty=p.qty, library_id=lib))
            if p.kind == "bought" and bearings.get(lib):
                tools.append("bench vice or arbor press")
                warn.append("Never press through the balls: that dents the races.")
                chk.append("Each bearing sits flat and square in its seat and spins freely by finger.")
                if "bearing" not in seen_tech:
                    seen_tech.add("bearing")
                    lines.append("Bearings: press only on the ring that has the tight fit (the outer ring into a housing, the inner ring onto a shaft) with a flat plate that touches that ring and nothing else.")
            elif p.kind == "bought" and "magnet" in blob:
                warn.append("Epoxy needs the time on its pack to cure (a full day for the strong kinds). Do not turn the motor or move the part until it has.")
                tools += ["epoxy", "compass"]
            elif p.role == "motor" and p.kind == "bought" and "motor" in blob and "bell" not in blob:
                warn.append("Screws that reach past the stator plate cut the windings: use only the screw length in the parts list.")
                chk.append("The rotor turns freely by hand with a slight magnetic cogging, and the stator is firmly bolted.")
            if p.kind == "wire" and "sensor" in blob:
                lines.append("Cable: four thin insulated wires of different colours, about 150 mm long. Write down which colour goes to which pin (VIN, GND, SCL, SDA): you need the list when you solder the other ends to the carrier.")
            elif p.kind == "wire" and "lead" in blob:
                lines.append("The three motor leads stay long for now: they are soldered to the carrier later, when the electronics go in.")
            if p.kind == "fastener" and "insert" in blob:
                tools.append("soldering iron with insert tip")
                warn.append("An insert that went in crooked cannot be put right as it is. Pull it out hot with the iron and do it again.")
                chk.append("Every insert is flush with the surface and square, and an M3 screw turns in smoothly.")
                if "insert" not in seen_tech:
                    seen_tech.add("insert")
                    lines.append("Heat-set inserts: iron at about 220 C (PETG) to 240 C (ASA, PC). Rest each insert on its hole, press it in square with the tip until it is flush, take the iron away "
                                 "and do not touch it for 10 seconds.")
            elif p.kind == "fastener" and re.search(r"\bM\d", p.name + lib):
                tools.append("hex key (2.5 mm for M3)")
        if any(p.kind == "fastener" and "insert" not in (p.name + p.library_id).lower() and re.search(r"screw|M\d", p.name + p.library_id, re.I) for p in ps) and "screws" not in seen_tech:
            seen_tech.add("screws")
            lines.append("Screws: where a step says to tighten, do it evenly, a little at a time, until snug. Printed threads and inserts strip if you force them.")
        return lines, tools, fast, warn, chk

    def mech_step(it):
        ids = it["parts"]
        nm = [pm[i].name for i in ids if pm[i].kind != "fastener"] or [pm[i].name for i in ids]
        title = it.get("title") or ("Fit " + ", ".join(nm[:3]) + ("..." if len(nm) > 3 else ""))
        lines, tl, fasts, warn, chk = describe(ids, len(steps) + 1)
        instr = list(lines)
        if it.get("note"):
            instr += [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z])", it["note"]) if s.strip()]
        tools = list(it.get("tools", [])) + tl + [t for pat, t in (("thermal paste", "thermal paste"), ("grease", "grease"), ("epoxy", "epoxy"), ("tape", "tape")) if re.search(pat, it.get("note", ""), re.I)]
        minutes = it.get("minutes") or int(sum(MIN.get(pm[i].kind, 3) * (1 if pm[i].kind != "fastener" else 0.5 * pm[i].qty) for i in ids)) or 3
        shown = installed + ids
        chk_text = it.get("check") or " ".join(dict.fromkeys(chk)) or "Everything in this step sits flat with no gap and turns or moves freely where it should."
        if carrier_id in ids:
            instr.append("The carrier has its boards and wires on it already (steps above). Lower it onto its posts straight down and do not pull on any wire.")
        add("mechanics", title, instr, ids, shown, ids, tools, fasts, minutes, chk_text, warn, needs=list(it.get("needs", [])), camera=_cam(centroid(ids), 170, amount=0.6))
        installed.extend(ids)

    # ---------------------------------------------------------------- the bench block: boards, wires, checks
    net_of = {}                                           # "driver.VM" -> "VM"
    for n in el.get("nets", []):
        for pin in n.get("pins", []):
            net_of[pin] = n["id"].replace("net:", "")

    def label_of(pin):
        key, _, name = pin.partition(".")
        for pd in place_mod.get("module:" + key, {}).get("pads", []):
            if pd.get("pin") == name:
                return pd.get("label") or name
        return name or pin

    def ref_of(pin):
        return place_mod.get(_module_of(pin), {}).get("ref", "")

    def title_of(pin):
        m = _module_of(pin)
        t = place_mod.get(m, {}).get("title") or (pm[m].name if m in pm else pin.split(".")[0])
        return t[:1].lower() + t[1:]

    def pin_text(pin):
        """'D4 on the microcontroller board (U1)'"""
        if "." not in pin:
            return pin
        r = ref_of(pin)
        return "%s on the %s%s" % (label_of(pin), title_of(pin), (" (%s)" % r) if r else "")

    def short(pin):
        """'D4 (U1)'"""
        r = ref_of(pin)
        return "%s (%s)" % (label_of(pin), r) if r else (label_of(pin) if "." in pin else pin)

    def pairs_text(prs):
        out, seen_p = [], set()
        for a, b in prs:
            k = frozenset((a, b))
            if k in seen_p:
                continue
            seen_p.add(k)
            out.append("%s - %s" % (short(a), short(b)))
        return out

    def check_text(beep, nobeep):
        b, nb = pairs_text(beep), pairs_text(nobeep)
        return ("Must beep: " + "; ".join(b) + "." if b else "") + ((" Must NOT beep: " + "; ".join(nb) + ".") if nb else "")

    def mod_side(pin):
        m = elmods.get(_module_of(pin), {})
        return m.get("side", "rear")

    rear_mods = [m for m in module_ids if elmods.get(m, {}).get("side", "rear") == "rear"]
    front_mods = [m for m in module_ids if m not in rear_mods]
    pieces = sheet["pieces"]

    def chain(ids):
        """Wire ids of one piece in route order (a simple path), or None when the piece is a tree (a bus with junctions)."""
        ends = {}
        for w in ids:
            e = wire_el.get(w)
            if not e:
                return None
            for x in (e["a"], e["b"]):
                ends.setdefault(x, []).append(w)
        if any(len(v) > 2 for v in ends.values()):
            return None
        starts = [x for x, v in ends.items() if len(v) == 1]
        if len(starts) != 2:
            return None
        order, cur, seen_w = [], starts[0], set()
        while True:
            nxt = [w for w in ends[cur] if w not in seen_w]
            if not nxt:
                break
            w = nxt[0]
            seen_w.add(w); order.append(w)
            e = wire_el[w]
            cur = e["b"] if e["a"] == cur else e["a"]
        return order if len(order) == len(ids) else None

    for p in pieces:
        # A piece is a route over the two faces.  Its runs (consecutive wires on one face) are laid in PASSES: pass 0 = front face first, pass 1 = rear face,
        # pass 2 = front face again, pass 3 = rear again ...  Each turn of the carrier is one pass.
        side = lambda w: wire_el.get(w, {}).get("side", "front")
        runs = []
        if all(side(w) == "rear" for w in p["wire_ids"]):
            runs = [dict(side="rear", ids=list(p["wire_ids"]))]
        elif all(side(w) == "front" for w in p["wire_ids"]):
            runs = [dict(side="front", ids=list(p["wire_ids"]))]
        else:
            order = chain(p["wire_ids"])
            if order is None:                                 # a tree with junctions on both faces: front wires first, then the rear ones
                runs = [dict(side="front", ids=[w for w in p["wire_ids"] if side(w) == "front"]), dict(side="rear", ids=[w for w in p["wire_ids"] if side(w) != "front"])]
            else:
                if side(order[0]) == "rear" and side(order[-1]) == "front":
                    order = order[::-1]
                for w in order:
                    if runs and runs[-1]["side"] == side(w):
                        runs[-1]["ids"].append(w)
                    else:
                        runs.append(dict(side=side(w), ids=[w]))
        first = 0 if runs[0]["side"] == "front" else 1
        for j, r in enumerate(runs):
            r["pass_no"] = j + first
        p["runs"] = runs
        p["ids_A"] = runs[0]["ids"] if runs[0]["pass_no"] == 0 else []
        p["last_pass"] = runs[-1]["pass_no"]
        p["done_in"] = "A" if p["last_pass"] == 0 else "pass%d" % p["last_pass"]
    listed = {w for p in pieces for w in p["wire_ids"]}
    extra = [wire_el[w] for w in wire_el if w not in listed]
    if extra:
        issues.append("wires not on the wire sheet, added in a last wiring step: %s" % ", ".join(w["id"] for w in extra))

    ASSEMBLY_NOTE = re.compile(r"polarity|stripe|band|cathode|negative|positive|version|buy|measure|unknown|lay it|short|reverse|mounting holes|leave it unconnected|termination|mating|pin length|yellow|black|never|only", re.I)
    POLAR = re.compile(r"^(P|N|K|A)$")

    def module_line(pid):
        p = pm[pid]
        pl = place_mod.get(pid, {})
        lm = modlib.get(p.library_id or elmods.get(pid, {}).get("library_id", ""), {})
        notes = [n for n in lm.get("notes", []) if ASSEMBLY_NOTE.search(n)]
        ref = pl.get("ref", "")
        txt = "%s  %s" % (ref, p.name) if ref else p.name
        pads = [pd.get("pin", "") for pd in pl.get("pads", [])]
        pol = [(pd["pin"], net_of.get("%s.%s" % (pid.split(":")[1], pd["pin"]), "")) for pd in pl.get("pads", [])] if pads and all(POLAR.match(x) for x in pads) else []
        if pol:
            gloss = {"K": "K is the banded end", "N": "N is the striped, negative side"} if re.search(r"diode|suppress|tvs|electrolytic", p.name, re.I) else {}
            txt += "  |  polarity: " + ", ".join("pin %s on net %s" % x for x in pol)
            extra_g = [v for k, v in gloss.items() if any(pin == k for pin, _ in pol)]
            if extra_g:
                txt += "; " + "; ".join(extra_g)
            if any(n in ("VM", "PGND") for _, n in pol):
                txt += " (VM is the supply plus, PGND the supply ground)"
        return txt, notes

    def bench_ctx():
        return ([carrier_id] if carrier_id else [])

    cam_bench = _cam([0, 0, 19], 110, az=0, el=80)
    tools_bench = ["soldering iron", "solder 0.5 to 0.8 mm with flux core", "flux pen", "tweezers", "side cutters", "magnifier", "multimeter", "ruler or calipers"]

    def is_hole(x):
        return bool(re.fullmatch(r"H\d+", x or ""))

    def end_text(x):
        return ("hole %s" % x) if is_hole(x) else pin_text(x)

    def fitted_pin(x):
        """A pin that can be soldered while the carrier is front face up and before the angle sensor board is on: boards on the rear face, motor pads, sensor lead pads."""
        return "." in x and (mod_side(x) == "rear" or elmods.get(_module_of(x), {}).get("library_id", "") in ("motor-pads", "harness-i2c"))

    def ids_pins(ids, test=lambda x: True):
        out = []
        for w in ids:
            e = wire_el.get(w, {})
            for x in (e.get("a", ""), e.get("b", "")):
                if "." in x and test(x) and x not in out:
                    out.append(x)
        return out

    def wire_line(p):
        pins = ids_pins(p["ids_A"], fitted_pin) or [x for x in p["solder_at"] if fitted_pin(x)]
        holes = [e for w in p["ids_A"] for e in (wire_el.get(w, {}).get("a", ""), wire_el.get(w, {}).get("b", "")) if is_hole(e)]
        dia = ("%.1f mm" % p["diameter_mm"]) if p.get("diameter_mm") else "wire"
        cut = ("%.1f mm" % p["cut_mm"]) if p.get("cut_mm") else "the length on the wire sheet"
        jn = sorted({e for w in p["ids_A"] for e in (wire_el.get(w, {}).get("a", ""), wire_el.get(w, {}).get("b", "")) if re.fullmatch(r"J\d+", e or "")}, key=lambda x: int(x[1:]))
        ft = ("junction %s (a point on another wire of net %s)" % (p.get("from_node"), p["net"])) if re.fullmatch(r"J\d+", p.get("from_node") or "") else p["from_text"]
        tt = ("junction %s (a point on another wire of net %s)" % (p.get("to_node"), p["net"])) if re.fullmatch(r"J\d+", p.get("to_node") or "") else p["to_text"]
        sold = [short(x) for x in pins] + ["junction %s" % j for j in jn]
        s_ = "%s  %s  cut %s of %s wire:  %s  to  %s.  Solder at %s." % (p["piece"], p["net"], cut, dia, ft, tt, ", ".join(sold) or "the pins on the sheet")
        if jn:
            s_ += "  At a junction the wire touches the other wire of the same net: solder the two together there."
        if holes:
            nxt = [r for r in p["runs"] if r["pass_no"] >= 1]
            s_ += "  It goes through hole %s to the rear face: push the end through and leave 15 mm out of the back (it is finished in step {PASS_%d})." % (holes[-1], nxt[0]["pass_no"] if nxt else 1)
        return s_

    def segs_text(ids):
        segs = []
        for w in ids:
            e = wire_el.get(w, {})
            a_, b_ = e.get("a", "?"), e.get("b", "?")
            if is_hole(b_) and not is_hole(a_):               # holes first: the route reads from the hole onwards
                a_, b_ = b_, a_
            sol = [x for x in (a_, b_) if "." in x]
            segs.append("from %s to %s%s" % (end_text(a_), end_text(b_), (" (solder at %s)" % ", ".join(short(x) for x in sol)) if sol else ""))
        return segs

    def run_line(p, run):
        """The line of a piece in a rear or a later front pass."""
        side_txt = "rear" if run["side"] == "rear" else "front"
        later = [r for r in p["runs"] if r["pass_no"] > run["pass_no"]]
        tail = (", then push the end through the next hole to the %s face (step {PASS_%d} finishes it)" % ("front" if run["side"] == "rear" else "rear", later[0]["pass_no"])) if later else ""
        earlier = [r for r in p["runs"] if r["pass_no"] < run["pass_no"]]
        if earlier:
            return "%s  %s:  the end that came through the carrier goes in the %s channel %s%s." % (p["piece"], p["net"], side_txt, "; then ".join(segs_text(run["ids"])), tail)
        return "%s  %s  cut %s of %.1f mm wire:  %s%s." % (p["piece"], p["net"], ("%.1f mm" % p["cut_mm"]) if p.get("cut_mm") else "the length on the sheet", p.get("diameter_mm") or 0.5, "; ".join(segs_text(run["ids"])), tail)

    def group_key(p):
        if p["kind"] == "phase":
            return "the three motor phase wires (0.8 mm)"
        if (p.get("diameter_mm") or 0) >= 0.8:
            return "supply and ground, thick wire (0.8 mm)"
        if p["kind"] in ("power", "ground"):
            return "logic power and ground rails (0.5 mm)"
        return "signal wires (0.5 mm)"

    def electronics_block():
        ws = "bench"
        totals = sheet["totals"].get("by_diameter_mm", {})
        cutlist = ", ".join("%s mm wire: %.0f mm in total" % (k, v) for k, v in sorted(totals.items())) if totals else ""
        phase_text = {p.get("id"): p.get("text", "") for p in sheet["phases"]}
        warn_solder = [solder_note, "The wire is bare tinned copper: it shorts against anything it touches. Keep every wire inside its channel, below the surface, and let only wires that meet at a joint touch each other.",
                       "Wear safety glasses when you cut wire: the clippings fly. Work with the window open or a fume extractor on, and wash your hands after soldering."]
        add("electronics", "Set up the soldering bench", [
            "Put the printed circuit carrier on the bench with the rear face up. Check every channel with a bit of wire: it must drop in with a little play and the thin walls between channels must be whole.",
            "Board names (U1, U2, J1 ...) are the references of schematic.svg and the board pictures; the pocket in the carrier has the outline of its board. Wire lines name pins as 'D4 on the microcontroller board (U1)'.",
            "Get the cut list ready: " + (cutlist + ". " if cutlist else "") + "Each wire line says how long to cut it (the length already includes the 3 mm solder tails).",
            "Tin the tip of the iron and clean it on a damp sponge. Do a practice joint on a scrap of wire first if you have not soldered for a while.",
            "Work in the order of the lines: the wire sheet puts thick wires first, so thin ones are never in the way of the iron."],
            [], bench_ctx(), [], tools_bench, [], 10, "Every channel takes wire with a little play; nothing is filled with stray plastic.", warn_solder,
            needs=bench_ctx(), workspace=ws, camera=cam_bench)
        # A: the rear-face boards
        lines, warns, meas = [], [], []
        for pid in rear_mods:
            t, notes = module_line(pid)
            lines.append(t)
            warns += ["%s: %s" % (pm[pid].name, n) for n in notes]
            meas += [n for n in notes if re.search(r"measure|unknown", n, re.I)]
        add("electronics", "Fit the rear-face boards", [
            "Carrier with the rear face up. Take the boards one at a time and push the pins of each one down through its holes from the rear face, until the board sits on its ledges (header pins stick out about 6 mm on the front face, the board stands 1.2 mm above the carrier):"] + lines + [
            "Do not solder yet: the joints are made together with the wires, at each pin tail on the front face, in the next steps.",
            "Hold the boards in with a small piece of tape, turn the carrier over (front face up) and rest it on two blocks at least 20 mm high under its rim, so the boards hang free (the XT30 is 16 mm tall)."],
            rear_mods, bench_ctx() + bench_installed + rear_mods, rear_mods, tools_bench[:1] + ["tape", "two blocks 20 mm high"], [], 3 * max(len(rear_mods), 1) + 5,
            "Every board sits flat on its ledges and every pin tail sticks out of the front face; electrolytic stripe, TVS band and diode band are the way round the polarity lines say.",
            warn_solder[:1] + [w for w in warns], meas, needs=bench_ctx(), workspace=ws, camera=cam_bench)
        bench_installed.extend(rear_mods)
        # A: the front wires, in the sheet's own order, in a handful of steps
        front_pieces = [p for p in pieces if p["ids_A"]]
        groups, cur = [], None
        for p in front_pieces:
            k = group_key(p)
            if cur is None or cur[0] != k or len(cur[1]) >= MAX_LINES_PER_STEP:
                cur = [k, []]
                groups.append(cur)
            cur[1].append(p)
        per_key = Counter(g[0] for g in groups)
        done_key = Counter()
        for k, ps in groups:
            done_key[k] += 1
            part = (" (%d of %d)" % (done_key[k], per_key[k])) if per_key[k] > 1 else ""
            ins = [w for p in ps for w in p["ids_A"]]
            ln = [wire_line(p) for p in ps]
            need_mods = sorted({m for p in ps for pin in ids_pins(p["ids_A"]) for m in [_module_of(pin)] if m in rear_mods})
            beep = [pr for p in ps if p["done_in"] == "A" for pr in p["beep"]]
            nobeep = [pr for p in ps if p["done_in"] == "A" for pr in p["no_beep"]]
            thick = k.startswith(("the three", "supply"))
            instr = ["Front face up. For each line: cut the wire to the length given, bend it to the path of its channel, lay it in, press it down with a fingernail, then solder it at the pins named (iron on the pad and the wire together for 2 to 3 seconds)."]
            if thick:
                instr.append("0.8 mm wire is stiff: bend each wire to shape on the bench first, then press it into its channel. These wires carry the motor current: make a full, shiny joint, not a blob.")
            instr += ln
            instr.append("After the last line, check with the multimeter on continuity (the Check below)." if (beep or nobeep) else "These wires go on through the carrier: their continuity is checked in the rear-face step.")
            add("wiring", "Front wires: %s%s" % (k, part), instr, ins, bench_ctx() + bench_installed, [], tools_bench + ["wire cutters"], [],
                MIN["wire"] * len(ps) + 4, check_text(beep, nobeep), warn_solder[:2] + (["Phase wires may be swapped later in firmware, but never leave one unconnected while the motor runs."] if any(p["kind"] == "phase" for p in ps) else []) +
                (["Check polarity once more before each supply joint: reversed supply destroys the driver and the 5 V regulator."] if any(p["kind"] in ("power", "ground") for p in ps) else []),
                needs=need_mods + bench_ctx(), workspace=ws, wires_h=ins, camera=cam_bench)
        # B: the front-face boards
        if front_mods:
            lines, warns, meas = [], [], []
            for pid in front_mods:
                t, notes = module_line(pid)
                lines.append(t)
                warns += ["%s: %s" % (pm[pid].name, n) for n in notes]
                meas += [n for n in notes if re.search(r"measure|unknown", n, re.I)]
                if re.search("as5600|mt6701|encoder", (pm[pid].library_id or "") + pm[pid].name, re.I):
                    lines.append("When the carrier is on its posts, this board's face must be 1.0 mm from the magnet on the motor shaft. Check it then with a 1 mm drill shank.")
                    warns.append("The diametric magnet must be glued with its pole line known. Hold a compass over it: the needle must turn once when you turn the motor shaft once.")
            add("electronics", "Fit the angle sensor board", ["Carrier front face up. Put the board in its pocket on the front face, pins down through its holes, on its standoff ledges:"] + lines +
                ["Turn the carrier over so the rear face is up. Solder the pins on the rear (3 seconds a pin, wait 5 seconds between pins)."],
                front_mods, bench_ctx() + bench_installed + front_mods, front_mods, tools_bench[:2], [], 10, "The board is flat on its ledges and no pin is bridged to its neighbour.", warn_solder[:1] + warns, meas,
                needs=bench_ctx(), workspace=ws, camera=cam_bench)
            bench_installed.extend(front_mods)
        # the passes after the angle sensor board: rear, front again, rear again ...
        maxpass = max([r["pass_no"] for p in pieces for r in p["runs"]] + [0])
        titles = {1: "Rear face: finish the wires that pass through the carrier", 2: "Front face again: finish the ends that came back through the carrier",
                  3: "Rear face again: the second rear pass", 4: "Front face once more: the last ends"}
        groups_k = [[1], [2]] + ([list(range(3, maxpass + 1))] if maxpass >= 3 else [])            # a wire that crosses the carrier more than twice: its last crossings share one step
        for ks in groups_k:
            if ks[0] > maxpass:
                continue
            instr, ins, done, nl = [], [], [], 0
            for k in ks:
                side_k = "rear" if k % 2 else "front"
                here = [(p, r) for p in pieces for r in p["runs"] if r["pass_no"] == k]
                if not here and not (k == 1 and extra):
                    continue
                ins += [w for p, r in here for w in r["ids"]] + ([w["id"] for w in extra] if k == 1 else [])
                if side_k == "rear":
                    instr.append("Carrier rear face up. " + (re.sub(r"^Turn the carrier over\.\s*", "", phase_text.get("C", "")) if k == 1 else "Turn the carrier over, rear face up."))
                else:
                    instr.append("Turn the carrier over, front face up, on its two blocks.")
                instr += [run_line(p, r) for p, r in here]
                if k == 1:
                    instr += ["--  %s:  not on the wire sheet, cut %s as the electronics list says: %s to %s." % (w["net"].replace("net:", ""), ("%.1f mm" % w["cut_mm"]) if w.get("cut_mm") else "to length", pin_text(w["a"]), pin_text(w["b"])) for w in extra]
                done += [p for p, r in here if p["last_pass"] == k]
                nl += len(here)
            if not instr:
                continue
            ck = check_text([pr for p in done for pr in p["beep"]], [pr for p in done for pr in p["no_beep"]])
            title = titles.get(ks[0]) if len(ks) == 1 else "Last detours: the wires that cross the carrier once more"
            instr.append("After the last line, check with the multimeter on continuity (the Check below)." if ck else "These wires cross the carrier again: their continuity is checked in a later step.")
            add("wiring", title, instr, ins, bench_ctx() + bench_installed, [], tools_bench + ["wire cutters"], [], MIN["wire"] * max(nl, 1) + 5, ck, warn_solder[:2],
                needs=bench_ctx() + front_mods + rear_mods, workspace=ws, wires_h=ins, camera=cam_bench)
        # the final check, before the carrier ever sees power
        fin = sheet["final"]
        beeps = pairs_text([tuple(x) for x in fin.get("beep", [])])
        nbp = fin.get("no_beep_pairs_of_nets", [])
        fin_lines = (["Set the multimeter to continuity. Probe each pair below on the pads or pin tails: it must beep (%d pairs):" % len(beeps)] + beeps) if beeps else \
            ["Set the multimeter to continuity. Touch the probes to the two ends of every wire you fitted: it must beep."]
        fin_lines += ["Now check that nothing is shorted. The supply nets (VM, 5V_REG, 5V, 3V3) must not beep to ground (PGND, GND), to each other or to any signal. The complete list of %d net pairs is wire_sheet.json, final_continuity.no_beep_pairs_of_nets; "
                      "the quick way is to hold one probe on PGND (the driver board's ground pin) and touch every other pad with the other probe, then repeat from the 3V3 pin of the microcontroller board." % len(nbp) if nbp else
                      "Check no wire beeps to another one, and that supply (VM) and ground do not beep to each other.",
                      "Set the multimeter to resistance across VM and PGND: it reads above 1 kOhm (the capacitor charging makes the number climb at first, which is normal).",
                      "Look at every joint through the magnifier. Reflow any joint that looks dull, grey or ball-shaped."]
        add("electronics", "Check the carrier before power", fin_lines, [], bench_ctx() + bench_installed, [], ["multimeter", "magnifier"], [], 25,
            "Every pair beeps, nothing else beeps, VM to PGND reads open (above 1 kOhm).", ["Do not power the carrier before this check passes: one bridged joint on the supply destroys the driver."],
            needs=bench_ctx() + rear_mods + front_mods, workspace=ws, camera=cam_bench)

    # ---------------------------------------------------------------- walk the mechanical steps, bench block before the carrier goes in
    rig_ids = set(mj.get("test_rig") or [])
    rig_items = [it for it in mech_items if it["parts"] and all(i in rig_ids for i in it["parts"])]
    walk_items = [it for it in mech_items if it not in rig_items]
    ins_at = next((n for n, it in enumerate(walk_items) if carrier_id in it["parts"]), None)
    lead = [p.id for p in parts_non_wire if p.kind == "wire"]
    lead_after = None                                    # the leads are soldered when the carrier is held by its standoffs
    if ins_at is not None:
        lead_after = ins_at
        for k in range(ins_at + 1, len(walk_items)):
            if any(re.search("standoff", i + pm[i].name, re.I) for i in walk_items[k]["parts"]):
                lead_after = k
                break

    def leads_step():
        add("electronics", "Solder the motor leads and the output sensor cable to the carrier", [
            "Motor leads: feed each of the three leads from the motor up through the carrier's hole for the pads U, V and W (the pads are in a row at the rim, 'J2' on the wire sheet). Which lead goes to which pad does not matter now: if the motor turns the wrong way later, swap two leads in the firmware settings.",
            "Strip 2 mm, tin the strands, and solder each lead on the rear face pad (3 seconds). Cut the surplus lead flush.",
            "Output sensor cable: its four thin wires come down the duct. Feed them through the four holes in a row next to the motor pads (J5: 3V3, GND, SDA, SCL) and solder them from the rear. The colours must match the list you wrote down when you soldered the other end to the sensor board.",
            "Tug each wire gently: nothing moves. Make sure no strand touches a neighbouring pad."],
            [], installed + bench_installed, lead[:1], ["soldering iron", "wire strippers", "multimeter"], [], 15,
            "With the multimeter on continuity: the lead on pad U beeps to M1 on the driver board, V to M2, W to M3, and to nothing else; each cable wire beeps from its pad J5 to its pin on the output sensor board.",
            [solder_note, "The motor leads must be soldered and tucked flat before any power goes on: a loose lead can touch the supply."],
            needs=([carrier_id] if carrier_id else []) + lead, camera=_cam([20, 20, 19], 110, az=0, el=80))

    for n, it in enumerate(walk_items):
        if ins_at is not None and n == ins_at:
            electronics_block()
        mech_step(it)
        if lead_after is not None and n == lead_after:
            leads_step()
    if ins_at is None:
        electronics_block()

    # ---------------------------------------------------------------- first power-up, calibration, closing
    i_lim = 0.2
    v0 = min(12.0, bus_v)
    all_wires = [w for w in wires_done]
    ck_step = next((s["n"] for s in steps if s["title"].startswith("Check the carrier")), None)
    add("first power-up", "First power-up, motor free, current limited", [
        "Make sure nothing conductive is loose inside and the three motor leads cannot touch each other. Keep the rear cover off until the calibration is done, and stay at the bench while it is powered.",
        "You need a supply lead: a female XT30 plug on two wires (red plus, black minus) to the bench supply. Check with the multimeter that red really is + on the plug before you plug it in.",
        "USB first: plug the USB cable into the XIAO with no bus power. The computer must see a device and the XIAO's LED lights.",
        "Now the bench supply: set it to %.0f V with a current limit of %.1f A (a constant-current limit, not a fuse), switched off. Plug the supply lead into the XT30 on the carrier (the plug is keyed: it only fits one way)." % (v0, i_lim),
        "Switch on. The supply must read well under 100 mA with the motor free to turn. Switch off at once if it sits at the limit.",
        "Measure 5 V on the regulator output and 3.3 V on the XIAO's 3V3 pin, and %.0f V on the driver's VM pin." % v0,
        "Switch off and wait until the capacitor is discharged (the supply reads 0 V) before touching the carrier again."],
        [], installed + bench_installed, [], ["bench supply with current limit", "multimeter", "USB cable", "XT30 supply lead"], [], 15,
        "Idle current under 100 mA at %.0f V, 3.3 V and 5 V present, USB device found." % v0,
        ["Current-limited supply first. Never connect a battery or the %.0f V supply before this step passes." % bus_v, "If the current limit trips, switch off and go back to the continuity check: do not raise the limit.",
         "If you see smoke, smell something hot or find a hot board, switch off before you look for the cause.", NOTICE],
        needs=([motor_part.id] if motor_part else []) + ([carrier_id] if carrier_id else []), camera=_cam([0, 0, 48], 220))
    add("calibration", "Flash and calibrate", [
        "Flash the firmware from firmware.zip with PlatformIO (USB).",
        "Run the sensor alignment: keep the output free, supply %.0f V with the current limit at 1 A." % bus_v,
        "Read the motor angle and the output angle: both must count up in the same direction when you turn the output by hand; if not, change the sign in the firmware settings.",
        "Zero the output angle at the mechanical stop or a marked position.",
        "Check the output angle is absolute: turn it through a full turn and power-cycle it at three positions. It must report the same angle after each power-up."],
        [], installed, [], ["USB cable", "bench supply", "computer"], [], 30, "The motor spins in both directions at 1 rad/s without noise or heat; the output angle survives a power cycle.",
        ["The first spin must be unloaded and with the supply current limited.", "Current sensing is on the driver board: calibrate its zero with the motor off.", "Keep fingers, hair and cables away from the output while it spins."])
    cap_ids = [i for it in cap_items for i in it["parts"]]
    cap_note = " ".join(it.get("note", "") for it in cap_items).strip()
    add("closing", "Close the joint", ["Fit %s. Mind the wires: none may be trapped between the cover and the housing." % (", ".join(pm[i].name for i in cap_ids) if cap_ids else "the rear cover")] +
        ([cap_note] if cap_note else []) + ["Turn the output by hand once: it must turn smoothly with no clicks."], cap_ids, installed + cap_ids, cap_ids, ["hex key set"], [],
        10, "The output turns by hand over a full turn without catching and the joint powers up again with the cover on.", ["Do not clamp wires under the cover."], needs=[i for it in cap_items for i in it.get("needs", [])],
        camera=_cam([0, 0, 48], 220, amount=0.5))
    installed.extend(cap_ids)
    for it in rig_items:                                 # the bench cradle, test arm and payload: after the joint has run free
        mech_step(it)

    # ---------------------------------------------------------------- bench tests
    P = sz.get("predicted", {})
    th_lim = mats.get(mech.material_key(sz.get("material_housing", "PETG")), {}).get("t_max_c", 50)
    tests = [
        dict(id="test:phase_resistance", title="Phase resistance", verifies=["param:motor.R", "check:thermal.motor_case"], tools=["milliohm meter or 4-wire multimeter"],
             how=["Measure line to line resistance at the driver terminals with the motor cold.", "Divide by 2 for the star-equivalent phase resistance."],
             expected="%.3f ohm phase (%.3f ohm line to line) plus wire and joint resistance" % (motor_lib.get("R", 0), 2 * motor_lib.get("R", 0)), pass_if="within 15 % of expected", minutes=5),
        dict(id="test:back_emf", title="Torque constant from back-EMF", verifies=["param:motor.Kt"], tools=["oscilloscope or multimeter", "drill"],
             how=["With the reducer off, spin the motor with a drill at a known speed, measure the line-to-line peak voltage.", "Kt = line-to-line peak / (sqrt(3) x angular speed)."],
             expected="Kt %.4f Nm/A (%.1f rpm/V)" % (motor_lib.get("Kt", 0), motor_lib.get("kv", 0)), pass_if="within 10 %", minutes=15),
        dict(id="test:encoder_gap", title="Motor encoder health", verifies=["part:magnet_motor", "module:enc"], tools=["serial console"],
             how=["Read the encoder status and automatic gain value at several shaft angles.", "The magnet must be detected at every angle and the gain must stay inside its mid range."], expected="magnet detected at all angles", pass_if="no dropouts over a full turn", minutes=10),
        dict(id="test:backlash", title="Output backlash", verifies=["req:backlash_max_deg", "param:reducer.clearance_mm"], tools=["dial indicator", "arm of known length", "stand"],
             how=["Hold the motor shaft with the driver (zero torque command, then hold position).", "Push the arm tip both ways with about 5 N and read the dial indicator at the tip.", "backlash (deg) = free travel at the tip / arm length x 57.3."],
             expected="under %.1f deg (predicted %.2f deg); 1 deg at a %.0f mm arm = %.1f mm at the tip" % (req.backlash_max_deg, P.get("backlash_deg", 0), req.arm_length_m * 1000, math.radians(1) * req.arm_length_m * 1000), pass_if="below the requirement", minutes=15),
        dict(id="test:friction", title="Breakaway current and friction", verifies=["param:plant.tc_out", "param:plant.eta"], tools=["serial console"],
             how=["Slowly ramp the q-axis current until the output starts to move, in both directions.", "Breakaway torque = current x Kt x ratio. Repeat three times and average."],
             expected="a small breakaway torque (the plant model has an estimate of the output Coulomb friction)", pass_if="the measured value is written into the plant parameters", minutes=15),
        dict(id="test:stiffness", title="Output stiffness", verifies=["param:plant.k_out"], tools=["known weights", "dial indicator"],
             how=["Hold the motor.", "Hang a known weight on the arm and read the deflection at the tip.", "k = torque / angle."], expected="a value close to the plant model's estimate k_out", pass_if="the measured value is written down and replaces the estimate", minutes=15),
        dict(id="test:peak_torque", title="Peak torque for two seconds", verifies=["req:torque_peak_nm", "check:stress.carrier.static", "check:stress.gear.root_peak"], tools=["arm", "weights", "current-limited supply"],
             how=["Clamp the housing to the bench so it cannot move, and keep your hands, face and the weights' fall path clear of the arm.", "Hang weight on the arm to reach %.1f Nm at the arm length." % req.torque_peak_nm,
                  "Command the peak current for %.0f seconds." % req.torque_peak_s, "Stop immediately if you hear tooth skipping or smell hot plastic. Inspect gears and carrier afterwards for white stress marks."],
             expected="holds %.1f Nm for %.0f s with no slip" % (req.torque_peak_nm, req.torque_peak_s), pass_if="no slip, no cracking, no white lines", minutes=20),
        dict(id="test:thermal", title="Temperature at continuous torque", verifies=["check:thermal.motor_case", "check:thermal.mount", "check:thermal.housing_fe", "check:thermal.housing"], tools=["thermocouple or IR thermometer", "timer"],
             how=["Run the continuous torque for 60 minutes, or until the temperature stops rising by more than 1 K in 10 minutes. Stay in the room.", "Read the motor case, the mount plate and the housing."],
             expected="temperatures at or below the numbers in stress.json (thermal scenarios); the printed parts must stay under %.0f C" % th_lim, pass_if="below the material limit", minutes=70),
        dict(id="test:can", title="CAN bus loopback", verifies=["req:can_bus"], tools=["second CAN node or USB-CAN adapter"], how=["Send a position command over CAN and read the state back."], expected="state frames at the configured rate", pass_if="no lost frames over 5 minutes", minutes=10),
    ]
    add("verify", "Bench tests that check the estimates", ["Run these bench tests one by one (the full text with the steps is in guide.json, bench_tests). Each says what it checks and when it passes.",
                                                          "Write each measured value into the design and rebuild, so that it replaces the estimate."] +
        ["%s: expect %s; passes if %s (%d min)." % (t["title"], t["expected"], t["pass_if"], t["minutes"]) for t in tests], [], installed, [], [], [], sum(t["minutes"] for t in tests),
        "Every test has a measured value written down.", [], measure=[t["title"] for t in tests])

    # ---------------------------------------------------------------- validation
    installs = Counter(i for s in steps for i in s["installs"])
    problems = []
    for pid in ids_all:
        if installs.get(pid, 0) != 1:
            problems.append("%s installed %d times" % (pid, installs.get(pid, 0)))
    for w in sorted(wire_ids):
        if installs.get(w, 0) != 1:
            problems.append("%s installed %d times" % (w, installs.get(w, 0)))
    avail = {carrier_id} if carrier_id else set()
    done = set()
    for s in steps:
        for need in s["needs"]:
            if need not in done and need not in avail and need in pm:
                problems.append("%s needs %s before it is installed" % (s["id"], need))
        done.update(s["installs"])
        bad = [h for h in s["parts_highlighted"] if h not in s["parts_shown"]]
        if bad:
            problems.append("%s highlights %s which it does not show" % (s["id"], bad))
    for w in wire_el.values():                            # a wire comes after the boards it joins
        st_w = next((s["n"] for s in steps if w["id"] in s["installs"]), None)
        for pin in (w["a"], w["b"]):
            m = _module_of(pin)
            st_m = next((s["n"] for s in steps if m in s["installs"]), None)
            if m in pm and st_w is not None and (st_m is None or st_m > st_w):
                problems.append("%s is soldered before %s is fitted" % (w["id"], m))
    pu = next((s["n"] for s in steps if s["phase"] == "first power-up"), None)
    if ck_step is not None and pu is not None and not ck_step < pu:
        problems.append("the first power-up comes before the continuity check")
    if pu is not None and not any("current limit" in x.lower() for x in steps[pu - 1]["instructions"]):
        problems.append("the first power-up has no current limit")
    pass_step = {}
    for s_ in steps:
        if s_["phase"] == "wiring" and not s_["title"].startswith("Front wires"):
            if s_["title"].startswith("Last detours"):
                for kk in range(3, 12):
                    pass_step[kk] = s_["n"]
            else:
                pass_step[1 + len([k_ for k_ in pass_step if k_ < 3])] = s_["n"]
    for s_ in steps:
        s_["instructions"] = [re.sub(r"\{PASS_(\d+)\}", lambda m_: str(pass_step.get(int(m_.group(1)), "later")), t) for t in s_["instructions"]]
    issues += problems
    tools_total = sorted({t for s in steps for t in s["tools"]})
    total_min = sum(s["minutes"] for s in steps)
    doc = dict(title="%s assembly guide" % (ctx.intent.title or ctx.intent.name), design=ctx.intent.name, notice=NOTICE, steps=steps, bench_tests=tests, tools=tools_total,
               minutes_total=total_min, phases=PHASES, issues=issues, solder_rule=solder_note,
               wire_sheet=dict(source="pieces" if sheet["real"] else "wire list", pieces=len(pieces), cut_totals=sheet["totals"]),
               validation=dict(parts=len(ids_all), wires=len(wire_ids), steps=len(steps), every_part_once=not any("installed" in p for p in problems), every_wire_once=not any(w in " ".join(problems) for w in wire_ids),
                               ordering_ok=not any(("needs" in p or "before" in p) for p in problems), problems=problems))
    for st in steps:
        st["minutes"] = int(st["minutes"])
    ctx.dump("guide.json", doc)
    checks = [
        Check(id="check:guide.coverage", domain="mechanical", title="Every part and wire is installed in exactly one step, in a workable order", value=float(len(problems) + len(missing)), limit=0.0, unit="problems", sense="max",
              status="pass" if not problems and not missing else "fail", margin=1.0 if not problems and not missing else -1.0,
              method="Counted installs per part id and wire id across the steps, and checked every step's prerequisites, that wires follow the boards they join and that the continuity check and a current-limited first power-up come in that order.",
              confidence="calculated", evidence="guide.json"),
        Check(id="check:guide.time", domain="mechanical", title="Hands-on assembly and test time", value=float(total_min), unit="min", sense="info", status="pass",
              method="Sum of per-step estimates (3 min per printed part, 2 min per wire line, tests as listed).", confidence="estimate", evidence="guide.json"),
        Check(id="check:guide.steps", domain="mechanical", title="Number of steps in the guide", value=float(len(steps)), unit="steps", sense="info", status="pass",
              method="Boards and wires are grouped, with one wire per line and a handful of lines per step.", confidence="calculated", evidence="guide.json"),
        Check(id="check:guide.verification", domain="mechanical", title="Estimates that have a bench test", value=float(len(tests)), unit="tests", sense="info", status="pass",
              method="Each bench test names the entities whose estimate it replaces with a measurement.", confidence="calculated", evidence="guide.json"),
    ]
    ents = [Entity(id=s["id"], title=s["title"], domain="assembly", value=s["minutes"], unit="min", confidence="estimate", note=(s["instructions"][0] if s["instructions"] else ""),
                   depends_on=list(dict.fromkeys(s["installs"] + s["needs"]))) for s in steps]
    ents += [Entity(id=t["id"], title=t["title"], domain="assembly", value=t["minutes"], unit="min", note=t["expected"], depends_on=t["verifies"]) for t in tests]
    ents += [Entity(id=c.id, title=c.title, domain="mechanical", value=c.value, unit=c.unit, confidence=c.confidence) for c in checks]
    ctx.dump("checks.json", [c.model_dump(mode="json") for c in checks])
    ctx.dump("entities.json", [e.model_dump(mode="json") for e in ents])
