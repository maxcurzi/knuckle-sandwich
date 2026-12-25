"""Any design at all, written as a program: designs/<name>/program/design.py, see docs/DESIGNS.md.

    numbers   the quick part of the program: requirements, params, calculations, and which number moves which
    model     the whole program: shapes, slow tools, charts, evidence
    papers    parts list, cutting list, printing list and the steps to put it together
    pack      the manifest: every check and number in one file, for the studio
"""
from knuckle.engine import Graph
from knuckle.recipes import Recipe

graph = Graph()

RECIPE = Recipe(id="open", title="Anything", graph=graph, stages="knuckle.recipes.open.stages", kind="open", quick=("numbers",),
                when="Everything that no other recipe fits. You write the design as a program and pick the tools it needs.")
CODE = ("knuckle/kit/*.py", "knuckle/tools/*.py", "knuckle/recipes/open/*.py", "knuckle/sandbox.py", "knuckle/schema.py", "library/engineering.json", "library/materials.json")
