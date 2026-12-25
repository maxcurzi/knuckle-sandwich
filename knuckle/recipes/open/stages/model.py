"""Stage `model`: the whole design program. Shapes, slow tools, charts, evidence.

Writes result.json, parts/*.step, *.stl, *.dxf, assembly.glb, assembly.step, views/*.png, evidence/<run>/*, charts.json, runs.json and the design's own files.
"""
from .. import CODE, graph
from ..program import run


@graph.stage("model", deps=("numbers",), uses=("asks", "requirements", "params:", "program"), files=CODE)
def model(ctx):
    doc, said = run(ctx.intent, "full", ctx.out, log=ctx.log)
    rec = doc["record"]
    ctx.dump("result.json", doc | {"said": said[-8000:]})
    ctx.dump("charts.json", [dict(id=f"plot:{k}", **c) for k, c in rec["charts"].items()])
    ctx.dump("runs.json", doc["runs"])
