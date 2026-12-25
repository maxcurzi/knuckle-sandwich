"""Stage `electronics`: netlist, automatic placement, KiCad routing (Freerouting and an own grid router), DRC, wires, checks."""
from __future__ import annotations
from pathlib import Path

from .. import graph
from ..elec.stage_impl import build_electronics

FILES = ("library/*.json", "library/templates/*.json", "docs/research/checks.json",
         *(f"knuckle/recipes/joint/elec/{m}.py" for m in ("__init__", "parts", "netlist", "place", "design", "kicad_worker", "grid_router", "wires", "build", "electrical",
                                            "checks", "render", "schematic", "kicad_sch", "stage_impl", "template", "surge")))


@graph.stage("electronics", deps=("size", "layout"), uses=("requirements", "params:electronics."), files=FILES)
def electronics(ctx):
    sizing = ctx.load("size/sizing.json")
    layout = ctx.load("layout/layout.json")
    req = ctx.intent.requirements.model_dump()
    req["_title"] = ctx.intent.title or ctx.intent.name
    overrides = {}
    for key in ("enc_size_mm", "enc_thickness_mm"):
        v = ctx.param(f"electronics.{key}")
        if v is not None:
            overrides[key] = v
    build_electronics(sizing, layout, req, overrides, Path(ctx.out), log=ctx.log)
