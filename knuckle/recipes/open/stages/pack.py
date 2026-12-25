"""Stage `pack`: the manifest of an open design, and the checks that KnuckleSandwich makes on every design whatever its program says.

Writes manifest.json, checks.json (every check, for the attempts ledger), and links every file of the other stages next to it.
"""
import os
import shutil

from knuckle.schema import Block, Check, Driver, Entity, Group, GroupFact, Link, Manifest, Motion, Part, StageRecord
from .. import CODE, graph
from ..record import answered_with_itself, checks_of, entities_of
from ..workshop import load as workshop

SKIP = {"_stage.json", "checks.json", "entities.json", "manifest.json", "result.json"}


def house_checks(rec: dict, geo: dict, intent, bom: dict, guide: dict, moves: dict | None = None) -> list[Check]:
    """True of any design: every ask is answered, nothing overlaps by accident, the parts fit the printer, everything has a price and a place in the guide."""
    out = []
    add = lambda **k: out.append(Check(**k))
    answered = {c["answers"] for c in rec["checks"].values() if c["answers"]}
    for a in intent.asks:
        if a.sense != "is" and a.key not in answered:
            add(id=f"check:asked.{a.key}", domain="model", title=f"Nothing answers “{a.label or a.key}”", status="fail", sense="info", method="The program has no check with this ask in `answers`.", entities=[f"req:{a.key}"])
    for k in answered_with_itself(rec, moves or {}):
        add(id=f"check:asked.{k}", domain="model", title=f"“{next(a.label or a.key for a in intent.asks if a.key == k)}” is answered with the ask itself", status="fail", sense="info",
            method=f"The check repeats what was asked. Work out what the design reaches, or let d.holds('{k}', ...) find it.", entities=[f"req:{k}"])
    if geo:
        bad = [o for o in geo.get("overlaps", []) if not o["meant"]]
        add(id="check:fit.overlap", domain="mechanical", title="Parts that share space by accident", value=float(len(bad)), limit=0.0, sense="max", unit="pairs", status="fail" if bad else "pass", margin=-1.0 if bad else 1.0,
            method="Every pair of parts intersected as solids. " + ("; ".join(f"{o['a']} and {o['b']}: {o['mm3']:g} mm³" for o in bad[:5]) if bad else f"{geo.get('checked', 0)} pairs came close enough to look at."),
            entities=[f"part:{x}" for o in bad[:5] for x in (o["a"], o["b"])])
        if geo.get("open_meshes"):
            add(id="check:fit.closed", domain="mechanical", title="Parts whose surface is not closed", value=float(len(geo["open_meshes"])), limit=0.0, sense="max", unit="parts", status="fail", margin=-1.0,
                method="They cannot be printed or checked for overlap: " + ", ".join(geo["open_meshes"][:6]), entities=[f"part:{k}" for k in geo["open_meshes"][:6]])
    bed = sorted(workshop()["printer"]["bed_mm"])
    printed = {k: sorted(b - a for a, b in zip(*p["box"])) for k, p in rec["parts"].items() if p["kind"] == "printed" and p.get("box")}
    if printed:
        k, room = min(((k, min(b - s for b, s in zip(bed, size))) for k, size in printed.items()), key=lambda x: x[1])
        add(id="check:print.fits", domain="print", title="The biggest printed part fits the printer", value=round(max(printed[k]), 1), limit=float(bed[-1]), sense="max", unit="mm", status="pass" if room >= 0 else "fail",
            margin=room / bed[-1], method=f"{rec['parts'][k]['title']} on the {workshop()['printer']['name']}, turned along its axes.", entities=[f"part:{k}"])
    if bom["lines"]:
        n = bom["totals"]["lines_without_price"]
        add(id="check:cost.priced", domain="cost", title="Bought parts without a price", value=float(n), limit=0.0, sense="max", unit="parts", status="warn" if n else "pass", margin=-1.0 if n else 1.0,
            method="No price found for " + ", ".join(bom["totals"]["unpriced"][:5]) if n else "Every bought part has a price.", entities=[x["id"] for x in bom["lines"] if x["price_missing"]][:5])
    if (rec["parts"] or rec["bought"]) and len(rec["parts"]) + len(rec["bought"]) > 1:
        n = len(guide["issues"]) if guide["steps"] else len(rec["parts"]) + len(rec["bought"])
        add(id="check:making.steps", domain="making", title="Parts that no assembly step mentions", value=float(n), limit=0.0, sense="max", unit="parts", status="warn" if n else "pass", margin=-1.0 if n else 1.0,
            method="; ".join(guide["issues"][:5]) if guide["steps"] else "The program writes no steps.")
    return out


def _link(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


@graph.stage("pack", deps=("numbers", "model", "papers"), uses=("name", "title", "brief", "asks", "requirements", "params", "locks", "recipe"), files=(*CODE, "library/workshop.json"))
def pack(ctx):
    intent = ctx.intent.model_copy(update={"program": {}})
    doc, moves = ctx.load("model/result.json"), ctx.load("numbers/knock_on.json")["moves"]
    rec, geo, bom, guide = doc["record"], doc.get("geometry") or {}, ctx.load("papers/bom.json"), ctx.load("papers/guide.json")
    quick = ctx.load("numbers/numbers.json")["checks"]
    checks = checks_of(rec, moves)
    for k, c in quick.items():                                                                # the quick part and the whole program must tell the same story
        full = rec["checks"].get(k)
        if full is None or full["status"] != c["status"] and "fail" in (full["status"], c["status"]):
            checks.append(Check(id=f"check:same.{k}", domain="model", title=f"“{c['title']}” comes out differently in the quick part", status="fail", sense="info", entities=[f"check:{k}"],
                                method="The search trusts the quick part, so both runs of the program have to agree. Do not make a check depend on d.quick."))
    checks += house_checks(rec, geo, intent, bom, guide, moves)
    ents = entities_of(rec, intent, moves)
    have = {e.id for e in ents}
    ents += [Entity(id=c.id, title=c.title, domain=c.domain, value=c.value, unit=c.unit, note=c.method, confidence=c.confidence, depends_on=[x for x in c.entities if x in have]) for c in checks if c.id not in have]
    ents += [Entity(id=r["id"], title=r["title"], domain="model", note=f"{r['engine']}, {r['seconds']:g} s", depends_on=r["entities"]) for r in doc["runs"]]
    have = {e.id for e in ents} | {f"design:{intent.name}"}
    for e in ents:
        e.depends_on = [x for x in e.depends_on if x in have and x != e.id]
    for c in checks:
        c.entities = [x for x in c.entities if x in have]
    files = {}
    for stage, folder in ctx.inputs.items():
        for p in sorted(folder.rglob("*")):
            rel = p.relative_to(folder).as_posix()
            if p.is_file() and rel not in SKIP and not rel.startswith(".") and not (ctx.out / rel).exists():
                _link(p, ctx.out / rel)
                files[rel] = rel
    for name, text in ctx.intent.program.items():
        p = ctx.out / "program" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        files[f"program/{name}"] = f"program/{name}"
    parts = []
    for k, p in {**rec["parts"], **rec["bought"]}.items():
        made = k in rec["parts"]
        parts.append(Part(id=f"part:{k}", name=p["title"], kind=p["kind"], qty=len(p["places"]) if made else max(1, round(p["qty"])), material=p.get("material", ""), mass_g=round(p.get("mass_g") or 0, 2), files=p.get("files") or {},
                          transform=p["places"][0], places=p["places"] if len(p["places"]) > 1 else [], explode=p["explode"], print=p.get("print") or {}, group=p["group"], colour=p["colour"],
                          motion=Motion(**p["motion"]) if p["motion"] else None))
    grams = sum(p.mass_g * p.qty for p in parts)
    n = lambda s: float(sum(c.status == s for c in checks))
    metrics = {k: float(v["value"]) for k, v in rec["nums"].items()}
    metrics |= {f"check:{k}": float(c["value"]) for k, c in rec["checks"].items() if c["answers"] and c["value"] is not None}
    metrics |= dict(bom_gbp=float(bom["totals"]["total_gbp"] or 0), parts=float(sum(p.qty for p in parts)), checks_pass=n("pass"), checks_warn=n("warn"), checks_fail=n("fail"), checks_unknown=n("unknown"),
                    release_ok=0.0 if n("fail") or n("unknown") else 1.0)
    if grams:
        metrics.setdefault("mass_g", round(grams, 1))
    ref = lambda x: f"group:{x}" if x in rec["groups"] else f"block:{x}"
    m = Manifest(design=intent.name, variant="head", title=intent.title or intent.name, intent=intent, metrics=metrics, checks=checks, entities=ents, kind="open", asks=intent.asks, files=files,
                 groups=[Group(key=k, title=g["title"], word=g["word"], does=g["does"], facts=[GroupFact(**f) for f in g["facts"]]) for k, g in rec["groups"].items()],
                 blocks=[Block(id=f"block:{k}", title=b["title"], group=b["group"], does=b["does"], entities=b["entities"]) for k, b in rec["blocks"].items()],
                 links=[Link(id=f"link:{k}", a=ref(l["a"]), b=ref(l["b"]), carries=l["carries"], label=l["label"], entity=l["entity"]) for k, l in rec["links"].items()],
                 drivers=[Driver(key=k, **v) for k, v in rec["drivers"].items()], parts=parts, box_mm=geo.get("box") or [],
                 stages=[StageRecord(name=s, key=f.name, seconds=0, cached=False, ok=True) for s, f in ctx.inputs.items()])
    ctx.dump("manifest.json", m)
    ctx.dump("checks.json", [c.model_dump(mode="json") for c in checks])
    ctx.log(f"pack: {len(checks)} checks, {int(n('fail'))} fail, {len(ents)} entities")
