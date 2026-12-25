"""Stage `papers`: what somebody needs who wants to build the thing.

Writes bom.json and bom.csv (what to buy, with prices), guide.json (the steps in order, dangers first), making.json (what to print, cut or make by hand).
"""
import csv
import io
import json
import math
from pathlib import Path

from knuckle.kit import materials
from .. import CODE, graph
from ..workshop import load as workshop

SPARE_FILAMENT = 0.10
WORDS = {"printed": "Print", "cut": "Cut", "made": "Make by hand"}


def money(x):
    return None if x is None else round(x, 2)


def shop(url: str) -> str:
    return url.split("//", 1)[1].split("/", 1)[0].removeprefix("www.") if url.startswith("http") else url


def bom_of(rec: dict) -> dict:
    lines, caveats = [], []
    for k, b in rec["bought"].items():
        n = math.ceil(b["qty"]) if b["kind"] != "wire" else b["qty"]
        cost = None if b["price_gbp"] is None else b["price_gbp"] * n
        lines.append(dict(id=f"part:{k}", category=b["kind"], item=b["title"], library_id=k, qty=b["qty"], spare_qty=0, buy_qty=n, unit="", unit_price_gbp=b["price_gbp"], line_gbp=money(cost), needed_gbp=money(cost),
                          price_missing=b["price_gbp"] is None, supplier=shop(b["source"]), url=b["source"] if b["source"].startswith("http") else "", stock_note="", confidence=b["confidence"], used_in=[f"part:{k}"],
                          note=b["note"]))
    for k, p in rec["parts"].items():
        if p.get("price_gbp") is not None:
            n = len(p["places"])
            lines.append(dict(id=f"part:{k}", category="made for you", item=p["title"], library_id=k, qty=n, spare_qty=0, buy_qty=n, unit="", unit_price_gbp=p["price_gbp"], line_gbp=money(p["price_gbp"] * n),
                              needed_gbp=money(p["price_gbp"] * n), price_missing=False, supplier=shop(p["source"]), url=p["source"] if p["source"].startswith("http") else "", stock_note="",
                              confidence="vendor" if p["source"].startswith("http") else "estimate", used_in=[f"part:{k}"], note=p["note"]))
    stuff = {}
    for k, p in rec["parts"].items():
        if p.get("price_gbp") is None:
            stuff[p["material"]] = stuff.get(p["material"], 0) + (p["mass_g"] or 0) * len(p["places"])
    filament = []
    for m, g in sorted(stuff.items()):
        mat = materials.get(m)
        buy = g * (1 + SPARE_FILAMENT)
        filament.append(dict(material=m, name=mat["name"], grams=round(g, 1), spare_g=round(buy - g, 1), buy_g=round(buy, 1), price_gbp_kg=mat["price_gbp_kg"], line_gbp=money(buy / 1000 * mat["price_gbp_kg"]),
                             source="library/materials.json" if mat["printed"] else "library/engineering.json", note="only what the design uses, not a whole spool" if mat["printed"] else "by weight; a shop may only sell a whole sheet or bar"))
    parts = sum(x["line_gbp"] or 0 for x in lines)
    fil = sum(x["line_gbp"] for x in filament)
    missing = [x["item"] for x in lines if x["price_missing"]]
    return dict(lines=lines, filament=filament, totals=dict(parts_needed_gbp=money(parts), parts_with_spares_gbp=money(parts), filament_gbp=money(fil), total_gbp=money(parts + fil), filament_g=round(sum(stuff.values()), 1),
                                                            lines=len(lines), lines_without_price=len(missing), unpriced=missing, note="", shipping_note="Postage is not included."),
                measure_on_arrival=[], stock_caveats=caveats, issues=[f"no price for {x}" for x in missing], assumptions={k: a["text"] for k, a in rec["assumptions"].items()})


def guide_of(rec: dict, title: str, box) -> dict:
    lo, hi = box or ([0, 0, 0], [100, 100, 100])
    mid, far = [round((a + b) / 2, 1) for a, b in zip(lo, hi)], round(math.dist(lo, hi), 1)
    seen, steps = [], []
    dangers = [f"{h['danger']}. {h['do']}" for h in rec["hazards"].values()]
    for i, s in enumerate(rec["steps"], 1):
        ids = [f"part:{p}" for p in s["parts"]]
        new = [p for p in ids if p not in seen]
        seen += new
        fast = [dict(id=p, name=rec["bought"][k]["title"], qty=rec["bought"][k]["qty"], library_id=k) for p in new if (k := p[5:]) in rec["bought"] and rec["bought"][k]["kind"] == "fastener"]
        steps.append(dict(id=f"step:{i}", n=i, phase="assembly", workspace="bench", title=s["title"], instructions=[x.strip() for x in s["text"].split("\n") if x.strip()], installs=new, parts_shown=list(seen), wires_shown=[],
                          parts_highlighted=ids, wires_highlighted=[], explode=dict(azimuth_deg=35, elevation_deg=25, target_mm=mid, distance_mm=max(far * 1.6, 60), explode_amount=0.0), tools=s["tools"], fasteners=fast,
                          minutes=s["minutes"], check=s["check"], warnings=dangers if i == 1 else [], measure=[], needs=[]))
    left = [k for k in (*rec["parts"], *rec["bought"]) if f"part:{k}" not in seen]
    return dict(title=title, notice="Nobody has built this yet. Every number comes from calculation or simulation. Stop if something behaves differently from what a step says.", steps=steps, bench_tests=[],
                tools=sorted({t for s in rec["steps"] for t in s["tools"]}), minutes_total=sum(s["minutes"] for s in rec["steps"]), phases=["assembly"] if steps else [],
                issues=[f"{(rec['parts'].get(k) or rec['bought'][k])['title']} is in no step" for k in left] if steps else [], solder_rule="", dangers=dangers, remarks=rec["notes"])


def making_of(rec: dict) -> dict:
    rows = []
    for k, p in rec["parts"].items():
        lo, hi = p["box"] if p.get("box") else ([0] * 3, [0] * 3)
        rows.append(dict(part=f"part:{k}", title=p["title"], how=WORDS[p["kind"]], kind=p["kind"], material=p["material"], qty=len(p["places"]), size_mm=[round(b - a, 1) for a, b in zip(lo, hi)], grams=round(p["mass_g"] or 0, 1),
                         files={x: f for x, f in (p.get("files") or {}).items() if x != "glb"}, settings=p["print"], sheet_mm=p.get("sheet_mm"), note=p["note"]))
    return dict(parts=rows, printer=workshop()["printer"])


@graph.stage("papers", deps=("model",), uses=("title", "name"), files=(*CODE, "library/workshop.json"))
def papers(ctx):
    doc = ctx.load("model/result.json")
    rec = doc["record"]
    bom = bom_of(rec)
    ctx.dump("bom.json", bom)
    ctx.dump("guide.json", guide_of(rec, ctx.intent.title or ctx.intent.name, (doc.get("geometry") or {}).get("box")))
    ctx.dump("making.json", making_of(rec))
    s = io.StringIO()
    w = csv.writer(s)
    w.writerow(["item", "buy", "price each (GBP)", "line (GBP)", "where", "note"])
    for x in bom["lines"]:
        w.writerow([x["item"], x["buy_qty"], "" if x["unit_price_gbp"] is None else x["unit_price_gbp"], "" if x["line_gbp"] is None else x["line_gbp"], x["url"] or x["supplier"], x["note"]])
    for x in bom["filament"]:
        w.writerow([x["name"], f"{x['buy_g']} g", "", x["line_gbp"], "", x["note"]])
    Path(ctx.out / "bom.csv").write_text(s.getvalue())
