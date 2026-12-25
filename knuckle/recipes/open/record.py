"""From what a design program recorded to the checks and entities of the manifest."""
from __future__ import annotations

from knuckle.schema import Check, DesignIntent, Entity

SHOWN = 6                                             # links kept per number: the strongest


def _strongest(moves: dict[str, float]) -> list[str]:
    return [k for k, _ in sorted(moves.items(), key=lambda kv: (-abs(kv[1]), kv[0]))]


def _ids(uses, rec: dict) -> list[str]:
    out = []
    for u in uses:
        if ":" in u:
            out.append(u)
            continue
        for kind, box in (("num", "nums"), ("param", "params"), ("check", "checks"), ("part", "parts"), ("part", "bought"), ("plot", "charts")):
            if u in rec[box]:
                out.append(f"{kind}:{u}")
                break
    return out


def checks_of(rec: dict, moves: dict | None = None) -> list[Check]:
    out = []
    for k, c in rec["checks"].items():
        ent = _ids(c["uses"], rec) + ([f"req:{c['answers']}"] if c["answers"] else []) + _strongest((moves or {}).get(f"check:{k}", {}))
        out.append(Check(id=f"check:{k}", domain=c["domain"], title=c["title"], value=c["value"], limit=c["limit"], unit=c["unit"], sense=c["sense"], status=c["status"], margin=c["margin"],
                         method=c["how"], confidence=c["confidence"], entities=list(dict.fromkeys(ent)), evidence=c["evidence"], group=c["group"]))
    return out


def answered_with_itself(rec: dict, moves: dict) -> list[str]:
    """Asks whose check hands back the ask instead of a result: the value is the limit, and stays it when the ask moves."""
    return [c["answers"] for k, c in rec["checks"].items() if c["answers"] and not c.get("stretch") and c["value"] is not None and c["value"] == c["limit"]
            and abs(moves.get(f"check:{k}", {}).get(f"req:{c['answers']}", 0) - 1) < 1e-3]


def entities_of(rec: dict, intent: DesignIntent, moves: dict | None = None) -> list[Entity]:
    moves, out = moves or {}, []
    add = lambda **k: out.append(Entity(**k))
    for a in intent.asks:
        words = {"max": "at most", "min": "at least", "is": "given"}[a.sense]
        add(id=f"req:{a.key}", title=a.label or a.key.replace("_", " "), domain="requirement", value=a.wanted, unit=a.unit, note=f"{words}. {a.note}".strip(), confidence="estimate" if a.assumed else None)
    for k, p in rec["params"].items():
        span = f" Between {p['lo']:g} and {p['hi']:g} {p['unit']}." if p.get("lo") is not None and p.get("hi") is not None else f" One of {', '.join(map(str, p['options']))}." if p.get("options") else ""
        add(id=f"param:{k}", title=p["title"], domain="model", value=p["value"], unit=p["unit"], note=(p["note"] + span).strip(), confidence=p.get("confidence") or None, source=p.get("source", ""), group=p["group"])
    for k, n in rec["nums"].items():
        add(id=f"num:{k}", title=n["title"], domain="model", value=n["value"], unit=n["unit"], note=n["how"], confidence=n["confidence"], source=n["source"], group=n["group"],
            depends_on=list(dict.fromkeys(_ids(n["uses"], rec) + _strongest(moves.get(f"num:{k}", {})))))
    for c in checks_of(rec, moves):
        add(id=c.id, title=c.title, domain=c.domain, value=c.value, unit=c.unit, note=c.method, confidence=c.confidence, depends_on=c.entities, group=c.group)
    for k, p in {**rec["parts"], **rec["bought"]}.items():
        add(id=f"part:{k}", title=p["title"], domain="mechanical", value=p.get("mass_g"), unit="g" if p.get("mass_g") is not None else "", note=p["note"], source=p["source"], group=p["group"])
    for k, g in rec["groups"].items():
        add(id=f"group:{k}", title=g["title"], domain="model", note=g["does"], group=k)
    for k, b in rec["blocks"].items():
        add(id=f"block:{k}", title=b["title"], domain="model", note=b["does"], group=b["group"], depends_on=b["entities"])
    for k, l in rec["links"].items():
        add(id=f"link:{k}", title=l["label"] or l["carries"], domain="model", note=f"{l['carries']} from {l['a']} to {l['b']}", depends_on=[l["entity"]] if l["entity"] else [])
    for k, c in rec["charts"].items():
        add(id=f"plot:{k}", title=c["title"], domain="model", note=c["how"], group=c["group"], depends_on=c["entities"])
    for k, h in rec["hazards"].items():
        add(id=f"hazard:{k}", title=h["danger"], domain="safety", note=h["do"], group=h["group"])
    for k, a in rec["assumptions"].items():
        add(id=f"assume:{k}", title=a["text"], domain="model", confidence="estimate")
    for i, s in enumerate(rec["steps"], 1):
        add(id=f"step:{i}", title=s["title"], domain="making", note=s["text"], depends_on=[f"part:{p}" for p in s["parts"]])
    for n, f in rec["files"].items():
        add(id=f"file:{n}", title=f["title"], domain="model", group=f["group"])
    return out
