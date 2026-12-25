"""Stage `size`: pick motor, driver, reducer and materials by exhaustive closed-form search over the library.

Reads   requirements and params (locks win). No upstream stages.
Writes  sizing.json (DesignPoint), pareto.json (candidates, Pareto set, why families died, infeasible analysis, for the UI),
        sensitivity.json (one-at-a-time, all metrics, for the knock-on view), checks.json, entities.json.

Params understood (design.toml [params] or locks, key "param:<name>"): motor, driver, mcu, reducer.type, reducer.ratio, reducer.module,
reducer.n_planets, reducer.face_mm, reducer.zs, reducer.zp, reducer.zr, reducer.pa_deg, reducer.helix_deg, reducer.R_mm, reducer.N,
reducer.Rr_mm, reducer.E_mm, reducer.disc_mm, reducer.n_pins, material.gears, material.housing, bearing.roller, bearing.eccentric,
thermal.r_wh_scale (1.0 = plain plastic motor mount; vents or an aluminium ring lower it), weights (score weights).

If the requirements cannot all be met, sizing.json holds the nearest design and `search.infeasible` names the requirement that blocks it
and by how much; the matching checks fail. That is a result, not an error.
"""
from __future__ import annotations
import json
import numpy as np

from .. import graph
from knuckle.schema import Check, DesignIntent
from ..sizing import Lib, search, design_point, checks_for, entities_for
from ..sizing.lib import K
from ..sizing.model import REQS, REQ_SHORT

FIXABLE = ["motor", "driver", "mcu", "reducer.type", "reducer.ratio", "reducer.module", "reducer.n_planets", "reducer.face_mm", "reducer.zs",
           "reducer.zp", "reducer.zr", "reducer.pa_deg", "reducer.helix_deg", "reducer.R_mm", "reducer.N", "reducer.Rr_mm", "reducer.E_mm",
           "reducer.disc_mm", "reducer.n_pins", "material.gears", "material.housing", "bearing.roller", "bearing.eccentric",
           "thermal.r_wh_scale", "weights", "bearing.planet", "bearing.output", "material.carrier"]
_ALIAS = {"reducer_type": "reducer.type", "ratio": "reducer.ratio", "material_gears": "material.gears", "material_housing": "material.housing"}


def fixed_from_intent(intent: DesignIntent) -> dict:
    """Params and locks (locks win) as {short name: value}. Short names are those listed in FIXABLE."""
    out = {}
    for k, v in intent.params.items():
        if k.startswith("param:"):
            out[_ALIAS.get(k[6:], k[6:])] = v
    for l in intent.locks:
        if l.target.startswith("param:") and l.value is not None:
            out[_ALIAS.get(l.target[6:], l.target[6:])] = l.value
    return out


def jsonable(o):
    if isinstance(o, dict):
        return {str(k): jsonable(v) for k, v in o.items() if not str(k).startswith("_")}
    if isinstance(o, (list, tuple)):
        return [jsonable(v) for v in o]
    if isinstance(o, (np.floating, float)):
        f = float(o)
        return f if np.isfinite(f) else None
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def public(c: dict) -> dict:
    return jsonable({k: v for k, v in c.items() if k != "_detail"})


def run_sizing(intent: DesignIntent, log=lambda m: None):
    lib = Lib.load()
    fixed = fixed_from_intent(intent)
    known = set(FIXABLE)
    ignored = sorted(k for k in fixed if k not in known)
    if ignored:
        log(f"params not used by sizing: {', '.join(ignored)}")
    fixed = {k: v for k, v in fixed.items() if k in known}
    res = search(intent.requirements, lib, fixed, log=log)
    return lib, fixed, res


@graph.stage("size", uses=("requirements", "params:"), files=("library/*.json", "knuckle/recipes/joint/sizing/*.py", "knuckle/recipes/joint/studies.py", "knuckle/schema.py"), version="1")
def size_stage(ctx):
    intent = ctx.intent
    req = intent.requirements
    lib, fixed, res = run_sizing(intent, ctx.log)
    best = res.best
    if best is None:
        raise RuntimeError("no design passes the geometry rules for these locks: " + "; ".join(f"{d['reason']} ({d['count']:,})" for d in res.deaths[:3]))
    env = res.env
    checks = checks_for(env, best, exact=best.get("exact"))
    inf = res.infeasible
    st = res.stats
    checks.insert(0, Check(
        id="check:size.feasible", domain="model", title="A design exists that meets every requirement",
        value=float(res.n_feasible), limit=1.0, unit="designs", sense="min", status="pass" if res.feasible else "fail",
        margin=None, confidence="calculated", entities=["req:torque_peak_nm", "req:od_max_mm", "req:bom_max_gbp"],
        method=(f"{res.n_feasible:,} of {st['space']:,} candidates meet every requirement; the best scores {best['score']:.3f}."
                if res.feasible else ((inf or {}).get("note") or "no design meets every requirement")),
        evidence="pareto.json"))
    ents = entities_for(env, best, checks)
    sinfo = jsonable(dict(
        feasible=res.feasible, candidates_in_space=st["space"], rows_bounded=st["rows_bound"], rows_exact=st["rows_exact"],
        feasible_count=res.n_feasible, seconds=st.get("seconds"), pareto_total=st.get("pareto_total", 0), score=best["score"],
        score_terms=best["terms"], score_weights=res.weights, limited_by=best["limits"], violations=best["violations"],
        margin=best["margin"], infeasible=inf and {k: v for k, v in inf.items() if k != "nearest"},
        deaths=res.deaths[:25], alternatives=res.alternatives, rejected_by_layout=res.rejected_by_layout,
        margin_rule=dict(design_margin=K.design_margin, chosen_keeps_margin=bool(best.get("margin_ok", False)), tier=best.get("tier")),
        excluded_motors=env.lib.excluded_motors, locks_applied=fixed,
        best_by={k: _brief(v) for k, v in getattr(res, "best_by", {}).items()},
        assumptions=dict(eta=best["_detail"]["T"]["eta"], coulomb_nm=best["_detail"]["T"]["tc"], gravity_torque_nm=env.t_grav,
                         continuous_torque_used_nm=env.t_cont, r_winding_housing_k_w=float(best["_detail"]["M"]["R_wh"]),
                         r_housing_ambient_k_w=float(best["_detail"]["M"]["R_ha"]),
                         note="friction, efficiency and thermal paths are estimates; see checks with confidence 'estimate'")))
    dp = design_point(env, best, sinfo)
    ctx.dump("sizing.json", dp)
    seen, cands = set(), []
    for c in [best] + res.top + res.pareto + list(getattr(res, "best_by", {}).values()):
        key = json.dumps(c["spec"], sort_keys=True, default=str)
        if key in seen:
            continue
        seen.add(key)
        cands.append(public(c))
    for i, c in enumerate(cands):
        c["id"] = f"cand{i:03d}"
    key_of = lambda c: json.dumps(c["spec"], sort_keys=True, default=str)
    idx = {key_of(c): c["id"] for c in cands}
    ctx.dump("pareto.json", jsonable(dict(
        feasible=res.feasible, requirements=req.model_dump(), best=cands[0]["id"], candidates=cands,
        pareto=[idx[key_of(public(c))] for c in res.pareto if key_of(public(c)) in idx], top=[idx[key_of(public(c))] for c in res.top if key_of(public(c)) in idx],
        deaths=res.deaths, stats=st, alternatives=res.alternatives, weights=res.weights, infeasible=inf and {k: v for k, v in inf.items() if k != "nearest"},
        space=dict(motors=env.motor_ids, drivers=env.driver_ids, materials=env.mat_ids, reducer_types=res.kinds,
                   excluded_motors=env.lib.excluded_motors, note="Pareto axes: parts cost, mass, volume, backlash, margin, availability risk. Lower score is better."))))
    ctx.dump("checks.json", [c.model_dump(mode="json") for c in checks])
    ctx.dump("entities.json", [e.model_dump(mode="json") for e in ents])
    from ..studies import sensitivity
    ctx.dump("sensitivity.json", sensitivity(best["spec"], req, lib=lib, fixed=fixed, best=best))
    ctx.log(f"size: {'feasible' if res.feasible else 'NOT feasible, nearest design'} {best['family']} {best['motor']} ratio {best['ratio']:.2f}, "
            f"{res.n_feasible:,} feasible of {st['space']:,}, {st.get('seconds')} s")


def _brief(c):
    m = c["metrics"]
    return dict(family=c["family"], motor=c["motor"], ratio=c["ratio"], material_gears=c["material_gears"], material_housing=c["material_housing"],
                score=c["score"], metrics={k: m[k] for k in ("torque_peak_nm", "torque_cont_nm", "od_mm", "length_mm", "mass_g", "backlash_deg", "bom_gbp")})
