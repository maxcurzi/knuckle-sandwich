"""Stage `carrier`: the routed board turned into a printable carrier (STEP, STL), wire models, module models and the cut list."""
from __future__ import annotations
from pathlib import Path

from .. import graph
from ..elec.carrier_impl import build_carrier
from ..elec.carrier_checks import carrier_checks_and_entities

FILES = ("library/*.json",
         *(f"knuckle/recipes/joint/elec/{m}.py" for m in ("parts", "checks", "place", "carrier_geom", "carrier_impl", "carrier_checks", "sheet", "glb", "render3d", "render", "wiring_drawing")))


@graph.stage("carrier", deps=("electronics", "layout"), uses=(), files=FILES)
def carrier(ctx):
    layout = ctx.load("layout/layout.json")
    pl = ctx.load("electronics/placement.json")
    out = Path(ctx.out)
    res = build_carrier(pl, layout, out, log=ctx.log)
    carrier_checks_and_entities(pl, layout, res, out, ctx)
