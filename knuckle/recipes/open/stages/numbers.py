"""Stage `numbers`: the quick part of the design program. Milliseconds, so this is what studies and the search run.

Writes numbers.json (everything the quick part recorded), knock_on.json (which number moves which), checks.json, entities.json.
"""
from .. import CODE, graph
from ..program import run
from ..record import checks_of, entities_of


@graph.stage("numbers", uses=("asks", "requirements", "params:", "program"), files=CODE)
def numbers(ctx):
    doc, said = run(ctx.intent, "quick", ctx.out, log=ctx.log)
    (ctx.out / "result.json").unlink()
    ctx.dump("numbers.json", doc["record"] | {"asked": doc["asked"], "missing": doc["missing"], "quick_ms": doc["quick_ms"], "said": said[-4000:]})
    ctx.dump("knock_on.json", doc["knock_on"])
    ctx.dump("checks.json", [c.model_dump(mode="json") for c in checks_of(doc["record"], doc["knock_on"]["moves"])])
    ctx.dump("entities.json", [e.model_dump(mode="json") for e in entities_of(doc["record"], ctx.intent, doc["knock_on"]["moves"])])
    ctx.log(f"numbers: {len(doc['record']['checks'])} checks, {doc['quick_ms']:.2g} ms a run")
