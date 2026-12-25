"""Closed-form sizing of the joint: library, gear and cycloid models, vectorised search over the discrete design space.

    from knuckle.recipes.joint.sizing import Lib, search
    res = search(requirements)           # SearchResult: best, top, pareto, deaths, infeasible analysis
"""
from .lib import Lib, K
from .search import search, SearchResult, REQ_KEYS
from .evaluate import evaluate_design, design_point, checks_for, entities_for, describe_one
