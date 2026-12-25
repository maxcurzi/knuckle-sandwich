"""Stage `bom`: every bought part with quantity, price, where to buy it, stock caveats, filament, spares, and what to measure on arrival.

Reads  size/sizing.json, electronics/electronics.json (modules, nets, wires), mechanics/assembly.json (+ mechanics.json "hardware" for items
       the library lacks), print/print.json (filament grams per material; optional, falls back to the sizing estimate).
Writes bom.json {lines, totals, filament, measure_on_arrival, stock_caveats, assumptions}, bom.csv, checks.json, entities.json.

Part conventions accepted from mechanics (Part.library_id): a bearing, motor or module id from library/*.json; "M3x8" or "M3-csk" (screw);
"M3-insert" (heat-set insert); "magnet"; "pin5", "5x20", "4x20" (dowel / steel pin); anything listed in mechanics.json "hardware".
A part whose price is not in any library is listed with `price_missing` and counted in a check: it is never given an invented price.
Spares: one extra magnet, 20% more wire, screws and inserts (rounded up), 10% more filament.
"""
from __future__ import annotations
import csv, io, json, math, re
from .. import graph
from knuckle.schema import Check, Entity
from ..sizing.lib import Lib, K, pick_supplier, _risk_from_note

WIRE_SPARE, SCREW_SPARE, FILAMENT_SPARE = 0.20, 0.20, 0.10
MEASURE_WORDS = ("measure", "unknown", "verify", "check ", "version 2.3 only", "buy the")


def _maybe(ctx, name):
    try:
        return ctx.load(name)
    except (KeyError, FileNotFoundError, ValueError):
        return None


NOT_BOUGHT = re.compile(r"(^|-)(pads?|harness)(-|$)|^motor-pads$", re.I)       # solder pads and harness points of the electronics layout: nothing to buy


def _screw_price(hw, lib_id):
    return hw["screws"]["price_gbp_each"]


def resolve(lib: Lib, mech_hw: dict, library_id: str, name: str = "", kind: str = ""):
    """-> dict(category, item, unit_price, unit, confidence, source_list, note, stock_note, measure) or None when no library has it."""
    lid = (library_id or "").strip()
    hw = lib.raw_hardware
    if lid in lib.raw_motors:
        m = lib.raw_motors[lid]
        return dict(category="motor", item=m["name"], unit_price=m.get("price_gbp"), confidence=m["confidence"].get("price_gbp", "vendor"),
                    sources=m.get("sources", []), stock_note=m.get("price_note", ""), notes=[], price_note=m.get("price_note", ""))
    if lid in lib.raw_modules:
        m = lib.raw_modules[lid]
        return dict(category=m.get("role", "module"), item=m["name"], unit_price=m.get("price_gbp"), confidence=m.get("confidence", "vendor"),
                    sources=m.get("sources", []), stock_note=m.get("price_note", ""), notes=m.get("notes", []), price_note=m.get("price_note", ""),
                    size_unknown=m.get("size_confidence") == "unknown")
    if lid in lib.raw_bearings:
        b = lib.raw_bearings[lid]
        return dict(category="bearing", item=f"Bearing {b['name']} ({b['id']} x {b['od']} x {b['w']} mm)", unit_price=b["price_gbp"], confidence=b.get("confidence", "vendor"),
                    sources=[], stock_note="", notes=[], price_note="")
    if lid in mech_hw:
        h = mech_hw[lid]
        return dict(category=h.get("kind", "hardware"), item=h.get("name", lid), unit_price=h.get("price_gbp"), confidence=h.get("confidence", "estimate"),
                    sources=[], stock_note="", notes=[], price_note="", source_note="mechanics.json hardware")
    low = lid.lower()
    if low.startswith("standoff"):
        key = lid.split("standoff-", 1)[-1]
        so = hw.get("standoffs", {}).get(key)
        if so:
            return dict(category="standoff", item=so["name"], unit_price=so["price_gbp"], confidence=so.get("confidence", "estimate"), sources=[], stock_note="", notes=[],
                        price_note="", source_note="library/hardware.json")
    m = re.match(r"^(M\d(?:\.\d)?)(?:x(\d+))?(-csk)?$", lid, re.I)
    if m or "screw" in low:
        size = (m.group(1) if m else "M3").upper()
        label = f"Screw {size}" + (f" x {m.group(2)} mm" if m and m.group(2) else "") + (" countersunk" if m and m.group(3) else " socket head") + " (ISO 4762)"
        return dict(category="screw", item=label, unit_price=hw["screws"]["price_gbp_each"], confidence="estimate", sources=[],
                    stock_note="", notes=[], price_note="library/hardware.json: one price for every screw length", source_note="library/hardware.json")
    if "insert" in low:
        return dict(category="insert", item="Heat-set insert " + (re.match(r"^(M\d)", lid, re.I).group(1).upper() if re.match(r"^(M\d)", lid, re.I) else "M3"),
                    unit_price=hw["inserts"]["price_gbp_each"], confidence="vendor", sources=[], stock_note="", notes=[],
                    price_note=f"source: {hw['inserts'].get('source', '')}", source_note="library/hardware.json")
    if "magnet" in low:
        mg = hw["magnet"]
        return dict(category="magnet", item=f"Diametric magnet {mg['d']:g} x {mg['h']:g} mm ({mg['type']})", unit_price=mg["price_gbp"], confidence="estimate", sources=[],
                    stock_note="", notes=["Check which pole faces the sensor: spin the joint and read the angle."], price_note="", source_note="library/hardware.json")
    d = re.match(r"^(?:pin|dowel)?\s*(\d+(?:\.\d+)?)(?:x(\d+))?$", lid, re.I)
    if d and not d.group(2):                               # "pin5": any stock length of that diameter, the dearest one is priced
        opts = [v for v in hw["dowels"].values() if isinstance(v, dict) and abs(v.get("d", 0) - float(d.group(1))) < 1e-6]
        if opts:
            v = max(opts, key=lambda o: o["price_gbp"])
            return dict(category="dowel", item=f"Steel dowel {v['d']:g} mm (length as the build needs)", unit_price=v["price_gbp"], confidence="estimate", sources=[], stock_note="",
                        notes=[], price_note="priced at the dearest stock length", source_note="library/hardware.json")
    if d:
        key = f"{d.group(1)}x{d.group(2)}" if d.group(2) else None
        if key and key in hw["dowels"]:
            dw = hw["dowels"][key]
            return dict(category="dowel", item=f"Steel dowel {dw['d']:g} x {dw['len']} mm ({hw['dowels'].get('standard', '')})", unit_price=dw["price_gbp"],
                        confidence="estimate", sources=[], stock_note="", notes=[], price_note="", source_note="library/hardware.json")
    return None


def _load_hw(ctx):
    m = _maybe(ctx, "mechanics/mechanics.json") or {}
    hw = m.get("hardware") if isinstance(m, dict) else None
    return hw if isinstance(hw, dict) else {}


@graph.stage("bom", deps=("size", "electronics", "mechanics", "print"), uses=("requirements",), files=("library/*.json", "knuckle/recipes/joint/sizing/lib.py", "knuckle/schema.py"), version="1")
def bom_stage(ctx):
    lib = Lib.load()
    req = ctx.intent.requirements
    dp = ctx.load("size/sizing.json")
    el = _maybe(ctx, "electronics/electronics.json") or {}
    asm = _maybe(ctx, "mechanics/assembly.json") or {}
    prt = _maybe(ctx, "print/print.json")
    mech_hw = _load_hw(ctx)
    parts = asm.get("parts", []) if isinstance(asm, dict) else (asm or [])
    lines: dict[tuple, dict] = {}
    issues, measure, caveats = [], [], []

    not_bought = []

    def add(lid, qty, used_in, name="", note="", kind=""):
        if NOT_BOUGHT.search(lid or "") or (kind == "module" and lid not in lib.raw_modules and re.search(r"pad|harness", lid or "", re.I)):
            not_bought.append(dict(library_id=lid, used_in=list(used_in), why="solder pads or a harness point on the electronics layout: nothing to buy"))
            return
        r = resolve(lib, mech_hw, lid, name, kind)
        key = (lid or name,)
        if key in lines:
            lines[key]["qty"] += qty
            lines[key]["used_in"] += [u for u in used_in if u not in lines[key]["used_in"]]
            return
        if r is None:
            lines[key] = dict(category=kind or "other", item=name or lid, library_id=lid, qty=qty, unit="each", unit_price_gbp=None, price_missing=True,
                              price_missing_reason="no library (motors, modules, bearings, hardware, mechanics.json hardware) lists this id, so no price is known; add it to library/hardware.json",
                              supplier="", url="", stock_note="no price in any library", confidence="unknown", used_in=list(used_in), note=note, source="")
            issues.append(f"no price for '{lid or name}' ({name}); add it to library/hardware.json or mechanics.json hardware")
            return
        sup, url = pick_supplier(r.get("sources", []), r.get("price_note", ""))
        lines[key] = dict(category=r["category"], item=r["item"], library_id=lid, qty=qty, unit="each", unit_price_gbp=r["unit_price"],
                          price_missing=r["unit_price"] is None, supplier=sup, url=url, stock_note=r.get("stock_note", ""), confidence=r["confidence"],
                          used_in=list(used_in), note=note or r.get("price_note", ""), source=r.get("source_note", "library"),
                          risk=_risk_from_note(r.get("stock_note", ""), r["unit_price"]))
        if r["unit_price"] is None:
            lines[key]["price_missing_reason"] = r.get("price_note") or "the library entry has no price"
            issues.append(f"no price for {lid}: {r.get('price_note', '')}")
        for n in r.get("notes", []):
            if any(w in n.lower() for w in MEASURE_WORDS):
                measure.append(dict(item=r["item"], library_id=lid, what=n, source="library/modules.json"))
        if r.get("size_unknown"):
            measure.append(dict(item=r["item"], library_id=lid, what="Outline and pin positions are not known: measure with calipers and edit the library entry before printing the carrier.",
                                source="library/modules.json"))
        if r.get("stock_note"):
            caveats.append(dict(item=r["item"], library_id=lid, note=r["stock_note"], risk=lines[key]["risk"]))

    # ---- from the assembly: everything bought, every fastener and module
    for p in parts:
        if p.get("kind") in ("bought", "module", "fastener") or (p.get("library_id") and p.get("kind") != "printed" and p.get("kind") != "wire"):
            lid = p.get("library_id") or ""
            add(lid, int(p.get("qty", 1) or 1), [p.get("id", "")], p.get("name", ""), kind=p.get("kind", ""))
    # ---- from the sizing and the electronics when the assembly lacks them
    have = {k[0] for k in lines}
    for lid, why in [(dp["motor"], "motor"), (dp["driver"], "driver"), (dp["mcu"], "controller")] + [(b, "bearing") for b in dp["bearings"].values()]:
        if lid not in have:
            qty = 1
            if why == "bearing":
                role = [r for r, b in dp["bearings"].items() if b == lid][0]
                red = dp["reducer"]
                qty = {"planet": int(red.get("n_planets", 3)), "roller": int(red.get("n_pins", 6)) * int(red.get("n_discs", 2)),
                       "eccentric": int(red.get("n_discs", 2)), "output": 1}.get(role, 1)
            add(lid, qty, ["param:" + why], note="from sizing.json: not found in assembly.json")
    for m in el.get("modules", []):
        lid = m.get("library_id")
        if lid and lid not in {k[0] for k in lines}:
            add(lid, 1, [m.get("id", "")], note="from electronics.json: not found in assembly.json")
    if req.output_encoder and not any(l["category"] == "output_encoder" for l in lines.values()):
        enc = [k for k, v in lib.raw_modules.items() if v.get("role") == "output_encoder"]
        if enc:
            add(enc[0], 1, ["req:output_encoder"], note="the output angle sensor goes on the housing lobe, not on the carrier")
    if not any(l["category"] == "magnet" for l in lines.values()):
        add("magnet", 2 if req.output_encoder else 1, ["param:magnet"], note="one on the motor's rear shaft end, one on the output encoder pinion")
    # ---- wire
    wire_m = {0.5: 0.0, 0.8: 0.0}
    nets = {n["id"]: n for n in el.get("nets", [])}
    for w in el.get("wires", []):
        d = nets.get(w.get("net"), {}).get("wire_mm", 0.5)
        key = 0.8 if d >= 0.65 else 0.5
        wire_m[key] += float(w.get("cut_mm", 0.0)) / 1000.0
    if not el.get("wires"):
        wire_m = {0.5: K.wire_05_m, 0.8: K.wire_08_m}
        issues.append("electronics.json has no routed wires: wire length is the library estimate")
    wire_lines = []
    for d, m in wire_m.items():
        hwr = lib.raw_hardware["wire"][f"{d:g}"]
        if m > 0:
            wire_lines.append(dict(category="wire", item=f"Bare tinned copper wire {d:g} mm ({hwr['ohm_per_m']} ohm/m)", library_id=f"wire:{d:g}", qty=round(m, 3),
                                   unit="m", unit_price_gbp=hwr["price_gbp_per_m"], price_missing=False, supplier="", url="", stock_note="", confidence="estimate",
                                   used_in=["wire:*"], note=f"{sum(1 for w in el.get('wires', []) if (nets.get(w.get('net'), {}).get('wire_mm', 0.5) >= 0.65) == (d >= 0.65))} cut pieces plus 3 mm solder tails" if el.get("wires") else "estimate",
                                   source="library/hardware.json"))
    # ---- spares and prices
    out = []
    for l in list(lines.values()) + wire_lines:
        cat = l["category"]
        if cat == "wire":
            sp = round(l["qty"] * WIRE_SPARE, 3)
        elif cat == "magnet":
            sp = 1
        elif cat in ("screw", "insert"):
            sp = max(1, math.ceil(l["qty"] * SCREW_SPARE))
        else:
            sp = 0
        l["spare_qty"] = sp
        l["buy_qty"] = round(l["qty"] + sp, 3)
        up = l["unit_price_gbp"]
        l["line_gbp"] = None if up is None else round(l["buy_qty"] * up, 2)
        l["needed_gbp"] = None if up is None else round(l["qty"] * up, 2)
        out.append(l)
    order = ["motor", "driver", "mcu", "motor_encoder", "output_encoder", "can", "buck", "bearing", "magnet", "screw", "insert", "dowel", "standoff", "wire"]
    out.sort(key=lambda l: (order.index(l["category"]) if l["category"] in order else 50, l["item"]))
    for i, l in enumerate(out, 1):
        l["id"] = f"line{i:02d}"
    # ---- filament
    mats = {}
    if prt and isinstance(prt, dict):
        mats = dict((prt.get("totals") or {}).get("grams_by_material") or {})
    fil_src = "print/print.json (Bambu Studio's estimate)"
    if not mats:
        met = dp.get("predicted", {})
        pg = met.get("print_g", 0.0)
        mats = {}
        if pg:
            mats[dp["material_gears"]] = mats.get(dp["material_gears"], 0.0) + pg * 0.4
            mats[dp["material_housing"]] = mats.get(dp["material_housing"], 0.0) + pg * 0.6
        fil_src = "sizing.json estimate (the print stage did not provide grams): gears 40%, housing and carrier 60% of the printed mass"
        issues.append("filament grams are a sizing estimate: the print stage did not provide them")
    filament = []
    for mat, g in mats.items():
        pm = lib.raw_materials.get(mat)
        if not pm:
            issues.append(f"no price for filament {mat}")
            continue
        buy = g * (1 + FILAMENT_SPARE)
        filament.append(dict(material=mat, name=pm["name"], grams=round(g, 1), spare_g=round(g * FILAMENT_SPARE, 1), buy_g=round(buy, 1),
                             price_gbp_kg=pm["price_gbp_kg"], line_gbp=round(buy / 1000 * pm["price_gbp_kg"], 2), source=fil_src,
                             note=pm.get("notes", "")))
    # ---- totals
    priced = [l for l in out if l["line_gbp"] is not None]
    needed = round(sum(l["needed_gbp"] for l in priced), 2)
    with_spares = round(sum(l["line_gbp"] for l in priced), 2)
    fil_gbp = round(sum(f["line_gbp"] for f in filament), 2)
    missing = [l["library_id"] or l["item"] for l in out if l["line_gbp"] is None]
    totals = dict(parts_needed_gbp=needed, parts_with_spares_gbp=with_spares, filament_gbp=fil_gbp, total_gbp=round(with_spares + fil_gbp, 2),
                  filament_g=round(sum(f["grams"] for f in filament), 1), lines=len(out), lines_without_price=len(missing), unpriced=missing,
                  note="Prices are library prices in GBP including VAT where the library says so; shipping and import VAT are not included.")
    for mid in (dp["motor"],):
        if lib.raw_motors[mid].get("price_note"):
            totals["shipping_note"] = lib.raw_motors[mid]["price_note"]
    measure += [dict(item="Motor stator and rotor hole pattern", library_id=dp["motor"], what="Check the bolt circles against the drawing before the mount and the sun flange are printed.",
                     source="library/motors.json")] if lib.raw_motors[dp["motor"]]["mech"].get("confidence") != "measured" else []
    seen = set(); mo = []
    for m in measure:
        k = (m["library_id"], m["what"])
        if k not in seen:
            seen.add(k); mo.append(m)
    doc = dict(design=ctx.intent.name, lines=out, not_bought=not_bought, filament=filament, totals=totals, measure_on_arrival=mo, stock_caveats=caveats, issues=issues,
               assumptions=dict(spares=f"+1 magnet, +{WIRE_SPARE:.0%} wire, +{SCREW_SPARE:.0%} screws and inserts (rounded up), +{FILAMENT_SPARE:.0%} filament",
                                prices="library/*.json; a part with no known price is left unpriced", filament_source=fil_src))
    ctx.dump("bom.json", doc)
    buf = io.StringIO()
    wr = csv.writer(buf)
    wr.writerow(["id", "category", "item", "library_id", "qty", "spare", "buy_qty", "unit", "unit_price_gbp", "line_gbp", "supplier", "url", "stock_note", "confidence"])
    for l in out:
        wr.writerow([l["id"], l["category"], l["item"], l["library_id"], l["qty"], l["spare_qty"], l["buy_qty"], l["unit"], "" if l["unit_price_gbp"] is None else l["unit_price_gbp"],
                     "" if l["line_gbp"] is None else l["line_gbp"], l["supplier"], l["url"], l["stock_note"], l["confidence"]])
    for f in filament:
        wr.writerow(["fil_" + f["material"], "filament", f["name"], f["material"], f["grams"], f["spare_g"], f["buy_g"], "g", round(f["price_gbp_kg"] / 1000, 5), f["line_gbp"], "", "", "", "estimate"])
    wr.writerow(["total", "", "", "", "", "", "", "", "", totals["total_gbp"], "", "", "", ""])
    (ctx.out / "bom.csv").write_text(buf.getvalue())
    # ---- checks and entities
    total = totals["total_gbp"]
    est = dp.get("predicted", {}).get("bom_gbp")
    checks = [
        Check(id="check:bom.total", domain="cost", title="Total to buy, parts with spares plus filament", value=total, limit=req.bom_max_gbp, unit="GBP", sense="max",
              status="fail" if total > req.bom_max_gbp else ("warn" if total > 0.9 * req.bom_max_gbp else "pass"), margin=(req.bom_max_gbp - total) / req.bom_max_gbp,
              method="Sum of library prices x (needed + spares) for every line, plus filament grams x price per kg; shipping and import VAT not included.",
              confidence="vendor" if not missing else "estimate", entities=["req:bom_max_gbp"], evidence="bom.json"),
        Check(id="check:bom.prices_known", domain="cost", title="Lines without a price", value=float(len(missing)), limit=0.0, unit="lines", sense="max",
              status="pass" if not missing else "warn", margin=1.0 if not missing else -1.0,
              method="Counted the lines whose library entry has no price. Their cost is not in the total.", confidence="calculated", evidence="bom.json"),
        Check(id="check:bom.stock", domain="cost", title="Parts with a stock or delivery caveat", value=float(len(caveats)), unit="parts", sense="info", status="unknown",
              method="Read from the price and stock notes in the library: " + ("; ".join(sorted({c['item'] for c in caveats}))[:300] or "none"), confidence="vendor", evidence="bom.json"),
    ]
    if est:
        diff = (total - est) / est
        checks.append(Check(id="check:bom.vs_sizing", domain="cost", title="Final parts list against the sizing estimate", value=round(100 * diff, 1), unit="%", sense="info",
                            status="unknown", method=f"Sizing predicted {est:.0f} GBP; the parts list has {total:.0f} GBP.", confidence="calculated", evidence="bom.json"))
    ents = [Entity(id="file:bom.json", title="Parts list", domain="cost", value=total, unit="GBP", note=f"{len(out)} lines, {totals['filament_g']} g filament", confidence="vendor",
                   source="bom.json", depends_on=["param:motor", "req:bom_max_gbp"] + [p["id"] for p in parts if p.get("kind") in ("bought", "module", "fastener") and p.get("id")]),
            Entity(id="file:bom.csv", title="Parts list as a spreadsheet", domain="cost", source="bom.csv", depends_on=["file:bom.json"]),
            Entity(id="param:bom.filament_g", title="Filament for all printed parts", domain="cost", value=totals["filament_g"], unit="g", confidence="vendor" if prt else "estimate",
                   source="print/print.json" if prt else "size/sizing.json", depends_on=["param:material.gears", "param:material.housing"])]
    for c in checks:
        ents.append(Entity(id=c.id, title=c.title, domain="cost", value=c.value, unit=c.unit, note=c.method, confidence=c.confidence, source="bom.json",
                           depends_on=["file:bom.json"] + c.entities))
    ctx.dump("checks.json", [c.model_dump(mode="json") for c in checks])
    ctx.dump("entities.json", [e.model_dump(mode="json") for e in ents])
    ctx.log(f"bom: {len(out)} lines, total {total:.2f} GBP ({len(missing)} without price)")
