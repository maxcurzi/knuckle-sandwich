"""A motorised robot joint: motor, printed gearbox, printed circuit carrier, firmware, simulation and control, from 15 requirements.

Everything in this folder is about that one kind of machine. What other designs can use lives in `knuckle/kit` and `knuckle/tools`.
"""
from knuckle.engine import Graph
from knuckle.recipes import Recipe

graph = Graph()

RECIPE = Recipe(
    id="joint", title="Motorised robot joint", graph=graph, stages="knuckle.recipes.joint.stages", kind="joint", quick=("size",),
    when="The brief is for ONE motorised rotary joint (motor, gearbox, output flange, electronics) whose requirements fit get_design's list.")
