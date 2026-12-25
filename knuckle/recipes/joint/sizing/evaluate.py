"""From search arrays to human-sized results: described candidates, DesignPoint, Checks, Entities, the infeasible analysis,
and `evaluate_design` (the fast path used by studies)."""
from __future__ import annotations
import numpy as np
from knuckle.schema import Check, Entity, DesignPoint, JointRequirements
from .lib import K
from . import stack
from .model import (driver_thermal, Env, planetary_table, cycloid_table, mi_eval, mat_eval, matsel_exact, REQS, REQ_SHORT, score_of, DEFAULT_WEIGHTS,
                    CAP_LABELS_PL, CAP_LABELS_CY, CONT_LABELS)

PL_KEYS = ["zs", "zp", "n", "mod", "pa", "hx", "face"]
CY_KEYS = ["R", "N", "Rr", "E", "t", "n_pins", "roller", "ecc"]
KINDS = ["planetary", "cycloidal"]
REQ_UNITS = dict(torque_peak_nm="Nm", torque_peak_s="s", torque_cont_nm="Nm", speed_min_rad_s="rad/s", bus_v="V", od_max_mm="mm",
                 length_max_mm="mm", mass_max_g="g", backlash_max_deg="deg", bom_max_gbp="GBP", ambient_c="degC", arm_length_m="m",
                 payload_kg="kg", can_bus="", output_encoder="")
REQ_TITLES = dict(torque_peak_nm="Peak torque wanted", torque_peak_s="How long the peak lasts", torque_cont_nm="Continuous torque wanted",
                  speed_min_rad_s="Speed wanted while pushing the continuous torque", bus_v="Supply voltage",
                  od_max_mm="Biggest outer diameter", length_max_mm="Longest length", mass_max_g="Heaviest allowed",
                  backlash_max_deg="Loosest allowed play at the output", bom_max_gbp="Parts budget", ambient_c="Room temperature",
                  arm_length_m="Arm length", payload_kg="Payload on the arm", can_bus="CAN bus wanted", output_encoder="Output angle sensor wanted")


# ====================================================================== batch evaluation
def make_table(env, kind, P):
    return planetary_table(env, P) if kind == "planetary" else cycloid_table(env, P)


def rows_eval(env: Env, kind: str, P: dict, cm, cd, gi, hi):
    T = make_table(env, kind, P)
    n = len(cm)
    M = mi_eval(env, T, np.arange(n), np.asarray(cm), np.asarray(cd))
    X = mat_eval(env, M, matsel_exact(env, np.asarray(gi), np.asarray(hi)), kind)
    X.update(req=env.req, t_cont=env.t_cont, tmax_h=env.mat["tmax"][np.asarray(hi)], gi=np.asarray(gi), hi=np.asarray(hi))
    return T, M, X


def carrier_material(env: Env, t_h: float, fixed: str | None = None) -> str:
    """Cheapest material that is not fibre-filled and stays 10 K below its limit at the housing temperature."""
    m = env.mat
    if fixed in env.mat_ids:
        return fixed
    ok = [i for i in range(env.G) if not m["cf"][i] and m["carrier_ok"][i] and m["tmax"][i] >= t_h + 10.0]
    if not ok:
        ok = [int(np.argmax(np.where(m["carrier_ok"] & ~m["cf"], m["tmax"], -1)))]
    return env.mat_ids[min(ok, key=lambda i: m["price"][i])]


def _metrics(env, kind, T, M, X, i):
    i_pk_cap = float(M["caps_i"][:, i].min())
    i_peak = min(i_pk_cap, max(float(M["i_p"][i]) * 1.15, float(M["i_p"][i]) + 0.3))
    i_cont = float(min(X["i_cap"][i], i_pk_cap))
    return dict(
        torque_peak_nm=float(X["T_pk"][i]), torque_cont_nm=float(X["T_c"][i]), speed_rad_s=float(M["speed_cont"][i]),
        ratio=float(T["ratio"][i]), od_mm=float(M["od"][i]), length_mm=float(M["length"][i]), mass_g=float(X["mass"][i]),
        backlash_deg=float(M["backlash"][i]), backlash_worn_deg=float(M["backlash"][i] * K.wear_backlash_factor),
        bom_gbp=float(X["bom"][i]), efficiency=float(M["eff_sys"][i]), gear_efficiency=float(M["eta"][i] if np.ndim(M["eta"]) else M["eta"]),
        tw_c=float(M["T_w"][i]), tw_peak_c=float(M["T_w_pk"][i]), th_c=float(M["T_h"][i]), td_c=float(M["T_d"][i]), td_peak_c=float(M["T_d_pk"][i]),
        tmount_c=float(M["T_h"][i] + K.mount_face_frac * (M["T_w"][i] - M["T_h"][i])), span_mm=float(M["span"][i]), front_plate_mm=float(M["tf"][i]),
        i_peak_a=round(i_peak, 2), i_cont_a=round(i_cont, 2), print_g=float(X["fil_g"][i]), availability_risk=float(M["risk"][i]),
        torque_peak_req_nm=float(env.t_peak), torque_cont_req_nm=float(env.t_cont))


def _reducer_dict(env, kind, T, i):
    bear = env.lib.raw_bearings
    if kind == "planetary":
        pb = env.planet_bearings[int(T["pb_idx"][i])]
        d = dict(zs=int(T["zs"][i]), zp=int(T["zp"][i]), zr=int(T["zr"][i]), module=float(T["mod"][i]), n_planets=int(T["nn"][i]),
                 face_mm=float(T["face"][i]), pa_deg=float(T["pa"][i]), helix_deg=float(T["hx"][i]), clearance_mm=float(T["c"][i]),
                 planet_bearing_od_mm=float(bear[pb]["od"]), planet_pin_d_mm=float(bear[pb]["id"]), planet_bearing_w_mm=float(bear[pb]["w"]),
                 sun_root_d_mm=round(float(T["sun_root_d"][i]), 3), herringbone=int(float(T["hx"][i]) > 0))
        return d, pb
    ro, ec = env.roller_bearings[int(T["roller"][i])], env.ecc_bearings[int(T["ecc"][i])]
    d = dict(R_mm=float(T["R"][i]), N=int(T["N"][i]), Rr_mm=float(T["Rr"][i]), E_mm=float(T["E"][i]), disc_mm=float(T["t"][i]), n_discs=2,
             n_pins=int(T["nn"][i]), pin_d_mm=float(T["pin_d"][i]), pin_R_mm=float(T["pin_R"][i]), clearance_mm=float(T["c"][i]),
             hole_d_mm=round(2 * float(T["hole_r"][i]), 3), roller_od_mm=float(bear[ro]["od"]), roller_w_mm=float(bear[ro]["w"]),
             ecc_bearing_od_mm=float(bear[ec]["od"]), ecc_bearing_id_mm=float(bear[ec]["id"]), ecc_bearing_w_mm=float(bear[ec]["w"]),
             disc_root_r_mm=round(float(T["R"][i] - T["Rr"][i] - T["E"][i]), 3), disc_tip_r_mm=round(float(T["R"][i] - T["Rr"][i] + T["E"][i]), 3),
             rho_min_mm=round(float(T["rho"][i]), 3))
    return d, (ro, ec)


def describe_rows(env: Env, kind: str, P: dict, cm, cd, gi, hi, detail: bool = False, weights: dict | None = None) -> list[dict]:
    T, M, X = rows_eval(env, kind, P, cm, cd, gi, hi)
    sc, margin, terms = score_of(M, X, weights or DEFAULT_WEIGHTS)
    out = []
    bear = env.lib.raw_bearings
    for i in range(len(cm)):
        red, b = _reducer_dict(env, kind, T, i)
        ob = env.out_bearings[int(M["ob_idx"][i])]
        bearings = {"output": ob, "planet": b} if kind == "planetary" else {"output": ob, "eccentric": b[1], "roller": b[0]}
        met = _metrics(env, kind, T, M, X, i)
        t_h = met["th_c"]
        c = dict(family=kind, motor=env.motor_ids[int(cm[i])], driver=env.driver_ids[int(cd[i])], mcu=env.mcu_id, reducer_type=kind,
                 ratio=float(T["ratio"][i]), reducer=red, bearings=bearings, material_gears=env.mat_ids[int(gi[i])],
                 material_housing=env.mat_ids[int(hi[i])], material_carrier=carrier_material(env, t_h, env.lib_fixed.get('material.carrier') if hasattr(env, 'lib_fixed') else None), metrics=met,
                 limits=dict(peak=(CAP_LABELS_PL if kind == "planetary" else CAP_LABELS_CY)[int(X["lim_pk"][i])],
                             cont=CONT_LABELS[int(X["lim_c"][i])], od_set_by=["reducer ring", "electronics board", "motor", "output bearing"][int(M["od_src"][i])]),
                 violations={r: float(X["viol"][i, k]) for k, r in enumerate(REQS)},
                 score=float(sc[i]), margin=float(margin[i]), terms={k: float(v[i]) for k, v in terms.items()},
                 spec=dict(kind=kind, params={k: float(P[k][i]) for k in P}, motor=env.motor_ids[int(cm[i])], driver=env.driver_ids[int(cd[i])],
                           g=int(gi[i]), h=int(hi[i])))
        if detail:
            c["_detail"] = dict(T={k: (v[i] if isinstance(v, np.ndarray) and v.shape[:1] == (len(cm),) else v) for k, v in T.items()},
                                M={k: (v[..., i] if isinstance(v, np.ndarray) and v.shape[-1:] == (len(cm),) else v) for k, v in M.items()},
                                X={k: (v[i] if isinstance(v, np.ndarray) and v.shape[:1] == (len(cm),) else v) for k, v in X.items()})
        out.append(c)
    return out


def describe_one(env: Env, spec: dict, detail=True, weights=None) -> dict:
    P = {k: np.array([v]) for k, v in spec["params"].items()}
    return describe_rows(env, spec["kind"], P, np.array([env.motor_ids.index(spec["motor"])]), np.array([env.driver_ids.index(spec["driver"])]),
                         np.array([spec["g"]]), np.array([spec["h"]]), detail=detail, weights=weights)[0]


# ====================================================================== pareto
def pareto_mask(O: np.ndarray, block: int = 400) -> np.ndarray:
    """Non-dominated rows of O (minimise every column)."""
    n = len(O)
    order = np.lexsort(O.T[::-1])
    O = O[order]
    front = np.zeros((0, O.shape[1]))
    fidx = []
    keep = np.zeros(n, bool)
    for s in range(0, n, block):
        B = O[s:s + block]
        idx = np.arange(s, s + len(B))
        if len(front):
            dom = ((front[None] <= B[:, None]).all(2) & (front[None] < B[:, None]).any(2)).any(1)
            B, idx = B[~dom], idx[~dom]
        if len(B):
            dd = ((B[None] <= B[:, None]).all(2) & (B[None] < B[:, None]).any(2)).any(1) if len(B) > 1 else np.zeros(len(B), bool)
            # drop equal duplicates beyond the first
            B, idx = B[~dd], idx[~dd]
        if len(B):
            if len(front):
                dom_old = ((B[None] <= front[:, None]).all(2) & (B[None] < front[:, None]).any(2)).any(1)
                front = front[~dom_old]; fidx = [f for f, d in zip(fidx, dom_old) if not d]
            front = np.concatenate([front, B]); fidx += list(idx)
    keep[order[np.array(fidx, int)]] = True
    return keep


def _group_describe(env, items, detail=False, weights=None):
    """items: list of (kind, params dict arrays by variant, cm, cd, g, h) as flat arrays per kind -> described, same order."""
    by = {0: [], 1: []}
    for j, it in enumerate(items):
        by[it["kind"]].append(j)
    out = [None] * len(items)
    for k, js in by.items():
        if not js:
            continue
        kind = KINDS[k]
        P = {key: np.array([items[j]["params"][key] for j in js]) for key in (PL_KEYS if kind == "planetary" else CY_KEYS)}
        d = describe_rows(env, kind, P, np.array([items[j]["cm"] for j in js]), np.array([items[j]["cd"] for j in js]),
                          np.array([items[j]["g"] for j in js]), np.array([items[j]["h"] for j in js]), detail=detail, weights=weights)
        for j, c in zip(js, d):
            out[j] = c
    return out


def _dp_dict(env, c):
    """The parts of a design point that spec.solve reads, from a described candidate."""
    return dict(motor=c["motor"], reducer_type=c["reducer_type"], reducer=dict(c["reducer"]), bearings=dict(c["bearings"]))


def _alternatives(res, F, order, margin_ok, item, verified, pick_unique, j0):
    """Best 'final' set (strongest material that passes with margin, any gear material) and the best of every gear material."""
    env = res.env
    out = dict(rule=f"Margin rule: a chosen design keeps {K.design_margin:.0%} on every capacity limit. First build prefers {K.first_build_gear} gears and widens the face before it changes material.")
    fam = KINDS.index(res.best["family"]) if res.best else 0
    asa = np.array([env.mat_ids[int(i)] == K.first_build_housing for i in range(len(env.mat_ids))])
    same = order[margin_ok[order] & (F["kind"][order] == fam) & asa[F["h"][order]]]
    if not len(same):
        same = order[margin_ok[order] & (F["kind"][order] == fam)]
    final_js = pick_unique(same if len(same) else order, 60)
    ds, good = verified(final_js) if final_js else ([], [])
    if good:
        j, c = good[0]
        out["final"] = dict(_alt_brief(c), why="Best score of all gear and housing materials that keep the margin; usually the stronger, hotter material. Same geometry rules, verified with the geometry solver.")
    by = {}
    for gi_, name in enumerate(env.mat_ids):
        m = np.nonzero((F["g"] == gi_) & margin_ok)[0]
        if not len(m):
            continue
        js = pick_unique(m[np.argsort(F["score"][m], kind="stable")], 12)
        _, gd = verified(js)
        if gd:
            by[name] = _alt_brief(gd[0][1])
    out["by_gear_material"] = by
    return out


def _alt_brief(c):
    m = c["metrics"]
    return dict(family=c["family"], motor=c["motor"], ratio=c["ratio"], material_gears=c["material_gears"], material_housing=c["material_housing"],
                material_carrier=c["material_carrier"], reducer={k: c["reducer"][k] for k in c["reducer"] if k in ("zs", "zp", "zr", "module", "face_mm", "helix_deg", "n_planets", "R_mm", "N", "disc_mm")},
                score=c["score"], margin=c["margin"], limits=c["limits"],
                metrics={k: m[k] for k in ("torque_peak_nm", "torque_cont_nm", "od_mm", "length_mm", "mass_g", "bom_gbp", "tw_c", "th_c", "tmount_c")})


def finish(res, n_top=40, n_pareto=150, describe=True):
    env = res.env
    st = res.stats
    total = max(st.get("space", 1), 1)
    res.deaths = res.tally.rows(total)
    for mid, why in env.lib.excluded_motors.items():
        res.deaths.append(dict(family="both", requirement="library", reason=f"motor {mid}: {why}", count=0, share=0.0, fails_alone=0,
                               closest_shortfall=None))
    if st.get("pairs_dead_voltage"):
        res.deaths.append(dict(family="both", requirement="bus_v", reason="supply voltage outside every driver's window",
                               count=int(st["pairs_dead_voltage"]), share=0.0, fails_alone=0, closest_shortfall=None))
    F = res.feasible_arrays
    if F is not None and res.n_feasible:
        res.feasible = True
        order = np.argsort(F["score"], kind="stable")
        pref = np.array([env.mat_ids[int(i)] == K.first_build_gear for i in range(len(env.mat_ids))])
        margin_ok = F["margin"] >= K.design_margin
        # tiers, best first: margin kept and PETG gears and ASA housing; ... ; margin short (then a warning says so)
        pref_h = np.array([env.mat_ids[int(i)] == K.first_build_housing for i in range(len(env.mat_ids))])
        slack = (F["od"] <= (1 - K.envelope_slack) * env.req.od_max_mm) & (F["length"] <= (1 - K.envelope_slack) * env.req.length_max_mm)
        tier = np.where(margin_ok, 0, 8) + np.where(pref[F["g"]], 0, 4) + np.where(pref_h[F["h"]], 0, 2) + np.where(slack, 0, 1)
        order_pref = order[np.argsort(tier[order], kind="stable")]

        def item(j):
            kind = int(F["kind"][j])
            return dict(kind=kind, params=res.var[KINDS[kind]].get(int(F["gid"][j])), cm=int(F["cm"][j]), cd=int(F["cd"][j]),
                        g=int(F["g"][j]), h=int(F["h"][j]))

        def pick_unique(ordr, limit):
            seen, picks = set(), []
            for j in ordr[:max(20000, limit * 40)]:
                key = (F["kind"][j], F["gid"][j], F["cm"][j], F["cd"][j], F["g"][j], F["h"][j])
                if key in seen:
                    continue
                seen.add(key); picks.append(j)
                if len(picks) >= limit:
                    break
            return picks
        if describe:
            req = env.req.model_dump()

            def verified(js):
                """Describe candidates and keep the ones spec.solve (the geometry the layout stage builds) accepts, with its length and diameter."""
                ds = _group_describe(env, [item(j) for j in js], detail=False, weights=res.weights)
                good = []
                for j, c in zip(js, ds):
                    ex = stack.verify_exact(_dp_dict(env, c), req)
                    c["exact"] = ex
                    ok = ex["ok"] and ex["length_mm"] <= env.req.length_max_mm + 1e-6 and ex["od_mm"] <= env.req.od_max_mm + 1e-6
                    c["layout_ok"] = bool(ok)
                    if ok:
                        good.append((j, c))
                return ds, good
            res.rejected_by_layout = 0
            chosen = None
            start, step = 0, 24
            while chosen is None and start < min(len(order_pref), 4000):
                js = pick_unique(order_pref[start:start + 400], step)
                if not js:
                    break
                ds, good = verified(js)
                res.rejected_by_layout += len(js) - len(good)
                if good:
                    chosen = good[0]
                start += 400
            if chosen is None:                                              # nothing passes the geometry solver: keep the search's own best, with a failing check
                js = pick_unique(order_pref, 1)
                ds, _ = verified(js)
                chosen = (js[0], ds[0])
            j0, c0 = chosen
            res.best = describe_one(env, c0["spec"], detail=True, weights=res.weights)
            res.best["exact"] = c0.get("exact"); res.best["layout_ok"] = c0.get("layout_ok")
            res.best["margin_ok"] = bool(F["margin"][j0] >= K.design_margin)
            res.best["tier"] = int(tier[j0])
            res.top = [res.best] + _group_describe(env, [item(j) for j in pick_unique(order_pref, n_top + 1) if j != j0][:n_top - 1], detail=False, weights=res.weights)
            # best per family and per motor
            res.best_by = {}
            for fam in res.kinds:
                m = np.nonzero(F["kind"] == KINDS.index(fam))[0]
                if len(m):
                    res.best_by[fam] = _group_describe(env, [item(m[np.argmin(F["score"][m])])], weights=res.weights)[0]
            for ci, mid in enumerate(env.motor_ids):
                m = np.nonzero(F["cm"] == ci)[0]
                if len(m):
                    res.best_by[mid] = _group_describe(env, [item(m[np.argmin(F["score"][m])])], weights=res.weights)[0]
            # alternatives: the best 'final' material set (any material, same margin rule), and the best per gear material
            res.alternatives = _alternatives(res, F, order, margin_ok, item, verified, pick_unique, j0)
            # pareto over cost, mass, volume, backlash, margin, risk
            vol = F["od"] ** 2 * F["length"] / 1e5
            O = np.stack([F["bom"], F["mass"] / 10, vol, F["backlash"] * 20, -F["margin"] * 20, F["risk"] * 20], 1)
            Oq = np.round(O * 2) / 2                       # a half unit per axis: fine enough to read, coarse enough to be quick
            _, uidx = np.unique(Oq, axis=0, return_index=True)
            pm = pareto_mask(Oq[uidx])
            sel = uidx[pm]
            sel = sel[np.argsort(F["score"][sel])][:n_pareto]
            res.pareto = _group_describe(env, [item(j) for j in sel], weights=res.weights)
            st["pareto_total"] = int(pm.sum())
        return
    res.feasible = False
    res.infeasible = infeasible_analysis(res, describe)
    if res.infeasible and res.infeasible.get("nearest"):
        res.best = res.infeasible["nearest"]
        res.top = [res.best]


# ====================================================================== infeasible analysis
def _pool_items(res, pool):
    d = pool.data
    if not d:
        return []
    ordr = np.argsort(d["score"])
    return [dict(kind=int(d["kind"][j]), params=res.var[KINDS[int(d["kind"][j])]].get(int(d["gid"][j])), cm=int(d["cm"][j]), cd=int(d["cd"][j]))
            for j in ordr]


def _exact_best_combo(res, items, key):
    """For each item pick the print-material pair with the smallest violation by `key(viol_row)`. Returns described candidates."""
    env = res.env
    out = []
    pairs = res.mat_pairs
    by = {0: [], 1: []}
    for j, it in enumerate(items):
        by[it["kind"]].append(j)
    best = [None] * len(items)
    for k, js in by.items():
        if not js:
            continue
        kind = KINDS[k]
        keys = PL_KEYS if kind == "planetary" else CY_KEYS
        P = {kk: np.array([items[j]["params"][kk] for j in js]) for kk in keys}
        cm = np.array([items[j]["cm"] for j in js]); cd = np.array([items[j]["cd"] for j in js])
        bestv = np.full(len(js), np.inf); bestp = np.zeros((len(js), 2), int); bestviol = np.zeros((len(js), len(REQS)))
        T = make_table(env, kind, P)
        M = mi_eval(env, T, np.arange(len(js)), cm, cd)
        for (g, h) in pairs:
            X = mat_eval(env, M, matsel_exact(env, np.full(len(js), g), np.full(len(js), h)), kind)
            v = key(X["viol"])
            better = v < bestv
            bestv = np.where(better, v, bestv); bestp[better] = (g, h); bestviol[better] = X["viol"][better]
        for a, j in enumerate(js):
            best[j] = (bestv[a], dict(items[j], g=int(bestp[a, 0]), h=int(bestp[a, 1])), bestviol[a])
    return best


def infeasible_analysis(res, describe=True):
    env, req = res.env, res.env.req
    pool_all, pool_one = res.pools
    if not pool_all.data:
        return dict(reason="no design passes the geometry rules", blocking=[], relax_one=[], nearest=None)
    items = _pool_items(res, pool_all)[:3000]
    ex = _exact_best_combo(res, items, lambda v: v.sum(1))
    j0 = int(np.argmin([e[0] for e in ex]))
    near_item = ex[j0][1]
    nearest = describe_one(env, dict(kind=KINDS[near_item["kind"]], params=near_item["params"], motor=env.motor_ids[near_item["cm"]],
                                     driver=env.driver_ids[near_item["cd"]], g=near_item["g"], h=near_item["h"]), detail=True, weights=res.weights)
    nearest["feasible"] = False
    values = _req_values(nearest["metrics"])
    required = _req_limits(req, env)
    blocking = []
    if env.window_violated:
        d0 = env.lib.raw_modules[nearest["driver"]]
        lo, hi = float(d0["v_min"]), float(d0["v_max"])
        blocking.append(dict(requirement="bus_v", title="supply voltage", required=float(req.bus_v), achieved=hi if req.bus_v > hi else lo,
                             shortfall_pct=float(100 * abs(req.bus_v - (hi if req.bus_v > hi else lo)) / req.bus_v),
                             limited_by=f"the only driver in the library works from {lo:g} to {hi:g} V"))
    for k, r in enumerate(REQS):
        v = nearest["violations"][r]
        if v > 1e-6:
            blocking.append(dict(requirement=r, title=REQ_SHORT[k], required=float(required[k]), achieved=float(values[k]), shortfall_pct=float(100 * v),
                                 limited_by=_limit_text(nearest, k), hint=HINTS.get(_limit_text(nearest, k), "")))
    relax = []
    for k, r in enumerate(REQS):
        its = _pool_items(res, pool_one[k])
        if not its:
            relax.append(dict(requirement=r, title=REQ_SHORT[k], possible=False, note="no design meets the other requirements either, so relaxing this one alone does not help"))
            continue
        exk = _exact_best_combo(res, its, lambda v, k=k: np.where(np.delete(v, k, 1).max(1) <= 1e-6, v[:, k], np.inf))
        cand = [(e[0], e[1]) for e in exk if np.isfinite(e[0])]
        if not cand:
            relax.append(dict(requirement=r, title=REQ_SHORT[k], possible=False,
                              note="no single requirement change makes this feasible with the materials in the library"))
            continue
        v, it = min(cand, key=lambda x: x[0])
        d = describe_one(env, dict(kind=KINDS[it["kind"]], params=it["params"], motor=env.motor_ids[it["cm"]], driver=env.driver_ids[it["cd"]],
                                   g=it["g"], h=it["h"]), detail=False, weights=res.weights)
        val = _req_values(d["metrics"])[k]
        relax.append(dict(requirement=r, title=REQ_SHORT[k], possible=True, required=float(required[k]), best_achievable=float(val),
                          change_pct=float(100 * v), design=_brief(d)))
    single = [x for x in relax if x["possible"]]
    single.sort(key=lambda x: x["change_pct"])
    return dict(reason="no design meets every requirement", blocking=blocking, relax_one=relax,
                single_blocker=(single[0] if single else None), nearest=nearest,
                note=("Relaxing only %s by %.1f%% would give a feasible joint." % (single[0]["title"], single[0]["change_pct"])) if single
                else "No relaxing of one requirement is enough: several limits interact. The nearest design misses by the amounts listed.")


def _req_values(m):
    return [m["torque_peak_nm"], m["torque_cont_nm"], m["speed_rad_s"], m["od_mm"], m["length_mm"], m["mass_g"], m["backlash_deg"], m["bom_gbp"]]


def _req_limits(req, env):
    return [req.torque_peak_nm, env.t_cont, req.speed_min_rad_s, req.od_max_mm, req.length_max_mm, req.mass_max_g, req.backlash_max_deg, req.bom_max_gbp]


HINTS = {
    "driver peak current": "needs a driver with more than the 8 A of the only driver in the library",
    "driver current": "needs a driver with more continuous current than the 3 A rms of the only driver in the library",
    "motor current limit": "needs a motor with a higher current rating",
    "bus voltage": "needs a higher supply voltage (24 V and up) or a lower-KV winding",
    "bus voltage (back-EMF at speed)": "needs a higher supply voltage, a lower ratio or a higher-KV winding",
    "winding heating at peak": "shorter peak time, vents or an aluminium motor ring (param thermal.r_wh_scale), or a motor with more copper",
    "winding temperature": "vents or an aluminium motor ring (param thermal.r_wh_scale), or a motor with more copper",
    "housing temperature": "a housing material with a higher temperature limit (ASA, PC)",
    "driver temperature": "a heat path from the driver board to the housing, or a cooler driver",
    "motor copper-loss limit": "a motor that can shed more heat, or vents",
    "sun tooth bending": "wider gears, a bigger module or a stronger material",
    "planet tooth bending": "wider gears, a bigger module or a stronger material",
    "ring tooth bending": "wider gears or a stronger housing material",
    "sun-planet contact stress": "wider gears or a larger sun",
    "planet-ring contact stress": "wider gears",
    "planet pin bending": "a planet bearing with a thicker pin",
    "disc lobe contact stress": "thicker discs, a larger ring radius, or a planetary reducer",
    "output pin bending": "thicker pins (a bigger roller bearing) or more pins",
    "electronics board": "a smaller circuit carrier: board area is estimated from the module sizes in the library",
    "motor": "a smaller motor",
    "output bearing": "a smaller output bearing",
    "reducer ring": "a smaller module, fewer teeth, or a lower ratio",
    "print clearance floor": "a looser backlash limit: 0.04 mm per flank is the smallest clearance the printer holds",
    "price of the parts": "a cheaper motor or smaller bearings; the motor is most of the cost",
    "parts and printed mass": "a lighter motor or less printed material",
    "stack of parts along the axis": "a thinner reducer or fewer electronics bays",
}


def _limit_text(c, k):
    return {0: c["limits"]["peak"], 1: c["limits"]["cont"], 2: "bus voltage (back-EMF at speed)", 3: c["limits"]["od_set_by"],
            4: "stack of parts along the axis", 5: "parts and printed mass", 6: "smallest printable clearance", 7: "price of the parts"}[k]


def _brief(c):
    return dict(family=c["family"], motor=c["motor"], ratio=c["ratio"], material_gears=c["material_gears"], material_housing=c["material_housing"],
                reducer=c["reducer"], metrics={k: c["metrics"][k] for k in ("torque_peak_nm", "torque_cont_nm", "speed_rad_s", "od_mm", "length_mm",
                                                                             "mass_g", "backlash_deg", "bom_gbp")})


# ====================================================================== DesignPoint, checks, entities
def design_point(env: Env, c: dict, search_info: dict | None = None) -> DesignPoint:
    m = c["metrics"]
    pred = {k: round(float(v), 4) for k, v in m.items() if isinstance(v, (int, float))}
    return DesignPoint(motor=c["motor"], driver=c["driver"], mcu=c["mcu"], reducer_type=c["reducer_type"], ratio=round(c["ratio"], 4),
                       reducer={k: v for k, v in c["reducer"].items()}, bearings=c["bearings"], material_gears=c["material_gears"],
                       material_housing=c["material_housing"], material_carrier=c["material_carrier"], i_peak_a=m["i_peak_a"],
                       i_cont_a=m["i_cont_a"], predicted=pred, search=search_info or {})


def _status(value, limit, sense, warn=None):
    """Informational checks are 'pass' with sense 'info': 'unknown' is kept for things the engineer still has to find out."""
    if sense == "info":
        return "pass", None
    if limit is None or value is None:
        return "unknown", None
    warn = K.design_margin if warn is None else warn
    if sense == "max":
        if not limit:
            return ("pass", 1.0) if value <= 1e-9 else ("fail", -1.0)
        margin = (limit - value) / abs(limit)
    else:
        margin = (value - limit) / abs(limit) if limit else 0.0
    st = "fail" if margin < 0 else ("warn" if margin < warn else "pass")
    return st, float(margin)


def checks_for(env: Env, c: dict, evidence: str = "pareto.json", exact: dict | None = None) -> list[Check]:
    """Every check of the chosen design, from the same arrays the search used (so the numbers match the search to the digit).
    `exact` is the answer of stack.verify_exact (spec.solve) for this design, when it was run."""
    d, req = c["_detail"], env.req
    T, M, X = d["T"], d["M"], d["X"]
    met = c["metrics"]
    kind = c["family"]
    out: list[Check] = []

    def add(cid, domain, title, value, limit, unit, sense, method, conf="calculated", ents=(), warn=None, ev="", status=None):
        st, mg = _status(value, limit, sense, warn)
        if status:
            st = status
        out.append(Check(id=cid, domain=domain, title=title, value=None if value is None else float(value), limit=None if limit is None else float(limit),
                         unit=unit, sense=sense, status=st, margin=mg, method=method, confidence=conf, entities=list(ents), evidence=ev or evidence))

    gi, hi = int(X["gi"]), int(X["hi"])
    tc0 = float(T["tc"])
    tp, tcn = env.t_peak + tc0, env.t_cont + tc0        # transmitted torques the teeth see (peak, continuous)
    # ---- headline capability
    add("check:size.torque_peak", "mechanical", "Peak torque the joint can deliver", met["torque_peak_nm"], req.torque_peak_nm, "Nm", "min",
        f"Smallest of motor and driver current, bus voltage, winding and driver heating over the peak time, every gear stress against its PEAK allowable and the bearing static loads; limited by: {c['limits']['peak']}.",
        "estimate", ["req:torque_peak_nm", "param:i_peak", "param:reducer.ratio", "param:friction.eta"])
    add("check:size.torque_cont", "mechanical", "Torque it can hold all day", met["torque_cont_nm"], env.t_cont, "Nm", "min",
        f"Largest current that keeps winding, housing, motor mount and driver inside their temperature limits at {req.speed_min_rad_s:g} rad/s, gear stress against the CONTINUOUS allowables and bearing life; limited by: {c['limits']['cont']}.",
        "estimate", ["req:torque_cont_nm", "param:i_cont", "param:thermal.r_winding_housing"])
    add("check:size.speed", "electrical", "Top speed while holding the continuous torque", met["speed_rad_s"], req.speed_min_rad_s, "rad/s", "min",
        "Voltage balance R i + (2/3) Kt w against bus voltage / sqrt(3), with the driver's FET resistance and the inductance term.",
        "calculated", ["req:speed_min_rad_s", "req:bus_v", "param:reducer.ratio", "param:motor"])
    add("check:size.od", "mechanical", "Outer diameter", met["od_mm"], req.od_max_mm, "mm", "max",
        f"Housing radius = ring root radius plus the M3 screws that pass outside the teeth (same rule as mech/spec.py), or circuit carrier, motor, output bearing; set by the {c['limits']['od_set_by']}."
        + (f" spec.solve gives {exact['od_mm']:.2f} mm." if exact and exact.get("ok") else ""), "calculated", ["req:od_max_mm", "param:reducer.type"], warn=K.envelope_slack)
    add("check:size.length", "mechanical", "Length", met["length_mm"], req.length_max_mm, "mm", "max",
        "Rear parts, motor, face width and front plate stacked as mech/spec.py does it (constants from spec.solve on a baseline design)."
        + (f" spec.solve on this design gives {exact['length_mm']:.2f} mm." if exact and exact.get("ok") else ""),
        "calculated", ["req:length_max_mm", "param:reducer.type"], warn=K.envelope_slack)
    add("check:size.mass", "mechanical", "Mass", met["mass_g"], req.mass_max_g, "g", "max",
        "Library masses for bought parts plus printed volumes calibrated to mechanics.json of a real build (fill factors fitted to its 353 g of printed parts).", "estimate",
        ["req:mass_max_g", "param:material.gears"])
    add("check:size.backlash", "mechanical", "Play at the output (new)", met["backlash_deg"], req.backlash_max_deg, "deg", "max",
        "From the print clearance per flank: planetary (j_sp + j_pr) / (2 r_carrier), cycloidal 2c/(E (N-1)) + 2c/R_pin.",
        "estimate", ["req:backlash_max_deg", "param:reducer.clearance_mm"])
    add("check:size.backlash_worn", "mechanical", "Play at the output after wear (3x)", met["backlash_worn_deg"], 3 * req.backlash_max_deg, "deg", "max",
        "Measured printed reducers roughly triple their play over their life (docs/research/checks.json).", "estimate",
        ["param:reducer.clearance_mm", "req:backlash_max_deg"])
    add("check:cost.bom", "cost", "Parts cost", met["bom_gbp"], req.bom_max_gbp, "GBP", "max",
        "Library prices for bought parts plus filament, with 15% waste (the bom stage prices the final list line by line).", "vendor" if M["risk"] < 0.6 else "estimate",
        ["req:bom_max_gbp", "param:motor", "param:material.gears"])
    add("check:cost.availability", "cost", "Risk that a part is hard to get", float(M["risk"]), None, "", "info",
        "Highest stock risk among motor, driver, boards and encoders, read from the library's own price and stock notes (0 = in stock, 1 = no price).",
        "vendor", ["param:motor", "param:driver"])
    # ---- material flags from the library
    mats = env.lib.raw_materials
    for role, key, mid, what in (("gears", "gear_ok", c["material_gears"], "gears"), ("housing", "motor_mount_ok", c["material_housing"], "housing and motor mount"),
                                 ("carrier", "carrier_ok", c["material_carrier"], "circuit carrier")):
        ok = bool(mats[mid].get(key, False))
        add(f"check:material.{role}", "mechanical", f"{mid} is allowed for the {what}", 1.0 if ok else 0.0, 1.0, "", "min",
            f"library/materials.json flag {key} of {mid} is {ok}. " + (mats[mid].get("notes", "") if not ok else "")[:200], "datasheet",
            [f"param:material.{role}"], status="pass" if ok else "fail")
    # ---- electrical
    i_pk_lim = float(M["caps_i"].min())
    add("check:elec.current_peak", "electrical", "Peak current against the driver and motor limits", float(M["i_p"]), i_pk_lim, "A", "max",
        "Current for the required peak torque against the smallest of driver peak (8 A, ADC range), motor limit, bus voltage, winding heating and driver heating over the peak time.",
        "calculated", ["param:i_peak", "param:driver", "param:motor", "req:torque_peak_nm"])
    add("check:elec.current_cont", "electrical", "Continuous current against the driver rating", float(M["i_c"]), float(M["i_dc"]), "A", "max",
        "Amplitude current for the continuous torque against 3 A rms (4.24 A amplitude), the driver's thermal rating from the research.",
        "calculated", ["param:i_cont", "param:driver", "req:torque_cont_nm"])
    add("check:elec.voltage", "electrical", "Voltage needed at the required speed and continuous torque", float(M["v_at_req"]), float(M["vlim"]), "V", "max",
        "|v| = sqrt((R i + (2/3) Kt w)^2 + (w_e L i)^2) against v_bus / sqrt(3).", "calculated", ["req:bus_v", "req:speed_min_rad_s", "param:motor"])
    drv = env.lib.raw_modules[c["driver"]]
    add("check:elec.bus_window", "electrical", "Supply voltage inside the driver's window", float(req.bus_v), float(drv["v_max"]), "V", "max",
        f"Driver accepts {drv['v_min']:g} to {drv['v_max']:g} V; over-voltage protection trips at 34 V so regeneration needs care.", "datasheet",
        ["req:bus_v", "param:driver"])
    # ---- thermal
    add("check:thermal.winding", "thermal", "Winding temperature at the continuous point", float(M["T_w"]), K.tw_max_c, "degC", "max",
        "Ambient + (copper + driver + gear friction heat) x R_housing_ambient + copper heat x R_winding_housing (13 K/W for a plain plastic mount).",
        "estimate", ["req:ambient_c", "param:thermal.r_winding_housing", "param:thermal.r_housing_ambient", "param:i_cont"])
    add("check:thermal.winding_peak", "thermal", "Winding temperature at the end of the peak", float(M["T_w_pk"]), K.tw_max_c, "degC", "max",
        "Continuous state plus adiabatic rise from the extra copper loss over the peak time, heat capacity scaled from the motor mass.",
        "estimate", ["req:torque_peak_s", "param:i_peak", "param:thermal.r_winding_housing"])
    tmax_h = float(env.mat["tmax"][hi])
    add("check:thermal.housing", "thermal", "Housing temperature", float(M["T_h"]), tmax_h, "degC", "max",
        f"Total heat in the closed shell times its surface resistance; limit is the long-term temperature of {c['material_housing']}.",
        "estimate", ["req:ambient_c", "param:material.housing", "param:thermal.r_housing_ambient", "param:i_cont"])
    t_mount = float(M["T_h"] + K.mount_face_frac * (M["T_w"] - M["T_h"]))
    add("check:thermal.mount_face", "thermal", "Motor mount face temperature (estimate)", t_mount, tmax_h, "degC", "max",
        f"Housing temperature + {K.mount_face_frac:g} x (winding - housing): the stator face sits part-way between them (fraction taken from the CalculiX run in docs/reports/make.json). "
        f"Plastic is not proven under load near its limit: the stress stage solves the real mount, vents or an aluminium ring (param thermal.r_wh_scale) lower it.",
        "estimate", ["param:material.housing", "param:thermal.r_winding_housing", "param:i_cont"])
    add("check:thermal.driver", "thermal", "Driver chip temperature, continuous", float(M["T_d"]), K.drv_tj_max_c, "degC", "max",
        f"Housing temperature + driver loss x {driver_thermal()[0]:.1f} K/W (TI's 25.7 K/W test board x {K.drv_real_board_factor:g} because the real board is smaller; estimate).", "estimate",
        ["param:driver", "param:i_cont", "param:thermal.r_housing_ambient"])
    r_ja, r_ba, tau = driver_thermal()
    add("check:thermal.driver_peak", "thermal", "Driver chip temperature at the end of the peak", float(M["T_d_pk"]), K.drv_tj_max_c, "degC", "max",
        f"Starts from the continuous state; the extra loss ({float(M['P_drv_pk'] - M['P_drv']):.1f} W at {min(float(M['i_p']), float(env.lib.raw_modules[c['driver']]['i_peak_a'])):.1f} A) crosses junction-to-board "
        f"{K.drv_rjb_k_w:g} K/W plus the board's own {r_ba:.0f} K/W with a time constant of {tau:.0f} s (board copper {K.drv_board_c_j_k:g} J/K), over {req.torque_peak_s:g} s. "
        f"Limit is the design limit {K.drv_tj_max_c:g} C; thermal shutdown is about {K.drv_tsd_c:g} C. All of these are estimates: the board's copper and thickness are to be measured.",
        "estimate", ["param:driver", "param:i_peak", "req:torque_peak_s", "param:driver.i_peak_a"])
    ct = mats[c["material_carrier"]]["t_max_c"]
    add("check:thermal.carrier", "thermal", "Circuit carrier temperature", float(M["T_h"]) + 5.0, float(ct), "degC", "max",
        f"Housing temperature + 5 K against the limit of {c['material_carrier']} (carriers are never fibre-filled).", "estimate",
        ["param:material.carrier", "check:thermal.housing"])
    # ---- stress, peak torque against the PEAK allowables and continuous torque against the continuous ones (library _gear_basis, no 1.8 factor)
    ab, abp = env.mat["ab"][gi], env.mat["abp"][gi]
    ac, acp = env.mat["ac"][gi], env.mat["acp"][gi]
    Eg = env.mat["E"][gi]
    from .gears import hertz_estar
    e1 = hertz_estar(Eg, Eg)
    basis = "plain Lewis bending, load-sharing factor 1.4, no fillet factor (library _gear_basis); "
    if kind == "planetary":
        for key, ttl, coef, ent in (("sun_bending", "Sun tooth bending stress", float(T["kbS"]), "param:reducer.face_mm"),
                                    ("planet_bending", "Planet tooth bending stress (reversed)", float(T["kbP"]) * K.idler_factor, "param:reducer.face_mm"),
                                    ("ring_bending", "Ring tooth bending stress", float(T["kbR"]), "param:material.gears")):
            idl = K.idler_factor if key == "planet_bending" else 1.0
            add(f"check:stress.{key}", "mechanical", ttl + ", at peak torque", coef * tp, abp * idl, "MPa", "max",
                basis + "peak torque against the peak allowable (0.4 x tensile).", "estimate", [ent, "param:reducer.module", "param:material.gears", "req:torque_peak_nm"])
            add(f"check:stress.{key}_cont", "mechanical", ttl + ", at continuous torque", coef * tcn, ab * idl, "MPa", "max",
                basis + "continuous torque against the continuous allowable (0.2 x tensile).", "estimate", [ent, "param:reducer.module", "param:material.gears", "req:torque_cont_nm"])
        for key, ttl, f, ents in (("contact_sun_planet", "Sun-planet contact stress", float(T["fH1"]), ["param:reducer.module", "param:reducer.face_mm"]),
                                  ("contact_planet_ring", "Planet-ring contact stress", float(T["fH2"]), ["param:reducer.module", "param:material.gears"])):
            add(f"check:stress.{key}", "mechanical", ttl + ", at peak torque", float(np.sqrt(e1 * f * tp)), acp, "MPa", "max",
                "Hertz line contact with the pitch-circle radii of curvature; peak torque against the peak contact allowable (1.0 x tensile).", "estimate",
                ents + ["param:material.gears", "req:torque_peak_nm"])
            add(f"check:stress.{key}_cont", "mechanical", ttl + ", at continuous torque", float(np.sqrt(e1 * f * tcn)), ac, "MPa", "max",
                "Hertz line contact; continuous torque against the continuous contact allowable (0.5 x tensile).", "estimate", ents + ["param:material.gears", "req:torque_cont_nm"])
        add("check:stress.planet_pin", "mechanical", "Planet pin bending stress", float(T["pin1"]) * tp, K.steel_pin_allow_mpa, "MPa", "max",
            "Steel pin between the carrier plates under sun and ring tooth forces; allowable is an estimate for ground steel.", "estimate",
            ["param:reducer.face_mm", "req:torque_peak_nm"])
        add("check:geom.contact_ratio", "mechanical", "Contact ratio of the sun-planet mesh", float(T["eps"]), K.contact_ratio_min, "", "min",
            "Transverse contact ratio of standard teeth; the herringbone helix adds overlap on top.", "calculated", ["param:reducer.module"], warn=0.05)
        add("check:geom.planet_gap", "mechanical", "Gap between neighbouring planet tips", float(T["tip_gap"]), K.tip_gap_min_mm, "mm", "min",
            "Centre distance between planets minus two tip diameters.", "calculated", ["param:reducer.n_planets", "param:reducer.module"], warn=0.5)
        z = [int(T["zs"]), int(T["zr"]), int(T["nn"])]
        add("check:geom.assembly", "mechanical", "Teeth divide evenly among the planets", float((z[0] + z[1]) % z[2]), 0.0, "", "max",
            f"(zs + zr) / n = ({z[0]} + {z[1]}) / {z[2]} must be a whole number so the planets can be pushed in.", "calculated", ["param:reducer.n_planets"])
        herr = float(T["hx"]) > 0
        add("check:geom.herringbone", "mechanical", "Teeth are herringbone (quiet, self-centring)", 1.0 if herr else 0.0, 1.0, "", "min",
            f"Helix {float(T['hx']):g} deg, half face {float(T['face']) / 2:g} mm (needs at least {max(K.herringbone_half_min_mm, K.herringbone_axial_pitches * np.pi * float(T['mod']) * np.cos(np.radians(K.herringbone_deg)) / np.tan(np.radians(K.herringbone_deg))):.1f} mm). "
            + ("" if herr else "A spur gear is chosen only where the face cannot carry a herringbone, or when the engineer locked helix 0."), "calculated",
            ["param:reducer.helix_deg", "param:reducer.face_mm"], status="pass" if herr else "warn")
    else:
        add("check:stress.disc_lobe_contact", "mechanical", "Disc lobe contact stress, at peak torque", float(np.sqrt(e1 * float(T["fH2"]) * tp)), acp, "MPa", "max",
            f"Hertz contact of the smallest lobe radius against the ring lobe, lobe sharing factor {K.k_sharing_cyc:g} (1 = ideal, 3 = one lobe per disc carries); peak allowable.",
            "estimate", ["param:reducer.disc_mm", "param:reducer.R_mm", "param:material.gears", "req:torque_peak_nm"])
        add("check:stress.disc_lobe_contact_cont", "mechanical", "Disc lobe contact stress, at continuous torque", float(np.sqrt(e1 * float(T["fH2"]) * tcn)), ac, "MPa", "max",
            "Same, continuous torque against the continuous contact allowable.", "estimate", ["param:reducer.disc_mm", "param:material.gears", "req:torque_cont_nm"])
        add("check:stress.output_pin", "mechanical", "Output pin bending stress", float(T["pin1"]) * tp, K.steel_pin_allow_mpa, "MPa", "max",
            "Worst-case cantilever of the steel pin under the disc forces (docs/research/checks.json: 143 MPa for a 4 mm pin at 3 Nm).", "estimate",
            ["param:reducer.pin_d_mm", "param:reducer.disc_mm", "req:torque_peak_nm"])
        add("check:geom.disc_wall_root", "mechanical", "Disc wall outside the pin holes", float(T["wall_root"]), K.disc_wall_min_mm, "mm", "min",
            "Disc root radius minus the outer edge of the pin holes.", "calculated", ["param:reducer.R_mm", "param:reducer.E"], warn=0.05)
        add("check:geom.disc_wall_seat", "mechanical", "Disc wall to the eccentric bearing seat", float(T["wall_seat"]), K.disc_wall_min_mm, "mm", "min",
            "Pin hole inner edge minus the bearing seat radius.", "calculated", ["param:bearing.eccentric", "param:reducer.R_mm"], warn=0.05)
        add("check:geom.hole_gap", "mechanical", "Wall between neighbouring pin holes", float(T["hole_gap"]), K.disc_wall_min_mm, "mm", "min",
            "Chord between hole centres minus the hole diameter.", "calculated", ["param:reducer.n_pins"], warn=0.05)
        add("check:geom.undercut", "mechanical", "Disc profile is free of undercut", float(T["rho"]) / float(T["Rr"]), K.undercut_margin, "", "min",
            "Smallest convex radius of the pin-centre curve divided by the ring lobe radius.", "calculated", ["param:reducer.Rr_mm", "param:reducer.E"], warn=0.2)
    # ---- bearings: loads against ratings (library/bearings.json c_n, c0_n with sources), static at the peak, life at the continuous torque
    bear = env.lib.raw_bearings
    rating_src = lambda b: f"{b} C = {bear[b].get('c_n', 0):g} N, C0 = {bear[b].get('c0_n', 0):g} N ({bear[b].get('rating_confidence', '?')}), derated x{K.bearing_derate:g} for budget bearings"
    conf_of = lambda *bs: "vendor" if all(bear[b].get("rating_confidence") == "vendor" for b in bs) else "estimate"
    life_txt = f"L10 = (C/P)^3 x 1e6 revolutions of the bearing, divided by the revolutions it makes per output turn; target {K.bearing_life_min_rev:g} output turns"

    def brg(name, bid, load1, c, c0, rev, ent, per):
        load_pk, load_ct = load1 * tp, load1 * tcn
        add(f"check:bearing.{name}_static", "mechanical", f"{per}: static load at the peak torque", load_pk, c0 / K.bearing_static_s0_min, "N", "max",
            f"{load_pk:.0f} N against C0 / {K.bearing_static_s0_min:g} (static safety factor, ISO 76). {rating_src(bid)}.", conf_of(bid), ent)
        life = (c / max(load_ct, 1e-9)) ** 3 * 1e6 / max(rev, 1.0)
        add(f"check:bearing.{name}_life", "mechanical", f"{per}: life at the continuous torque", life, K.bearing_life_min_rev, "output turns", "min",
            f"{life_txt}. Load {load_ct:.0f} N, {rev:.1f} turns per output turn. {rating_src(bid)}.", conf_of(bid), ent)
    if kind == "planetary":
        brg("planet", c["bearings"]["planet"], float(T["brg_load1"]), float(T["brg_c"]), float(T["brg_c0"]), float(T["brg_rev"]), ["param:bearing.planet", "req:torque_peak_nm"], "Planet bearing")
    else:
        brg("eccentric", c["bearings"]["eccentric"], float(T["brg_load1"]), float(T["brg_c"]), float(T["brg_c0"]), float(T["brg_rev"]), ["param:bearing.eccentric", "req:torque_peak_nm"], "Eccentric bearing")
        brg("roller", c["bearings"]["roller"], float(T["roll_load1"]), float(T["roll_c"]), float(T["roll_c0"]), float(T["brg_rev"]), ["param:bearing.roller", "req:torque_peak_nm"], "Pin roller bearing")
    # output bearings: arm weight, payload and a sideways knock on a lever the length of the arm, shared by two bearings a span apart
    ob = c["bearings"]["output"]
    span = float(M["span"])
    L_arm = req.arm_length_m
    m_arm = 0.3 * L_arm                                                      # kg, same arm model as the gravity torque
    f_w = 9.81 * (req.payload_kg + m_arm)
    m_w = 9.81 * (req.payload_kg * L_arm + m_arm * L_arm / 2)
    m_pk = m_w + K.knock_n * L_arm
    c0_o, c_o = bear[ob]["c0_n"] * K.bearing_derate, bear[ob]["c_n"] * K.bearing_derate
    p_pk = (f_w + K.knock_n) / 2 + m_pk * 1000.0 / span
    p_w = f_w / 2 + m_w * 1000.0 / span
    add("check:bearing.output_static", "mechanical", "Output bearings: static load with weight and a knock", p_pk, c0_o / K.bearing_static_s0_min, "N", "max",
        f"Worst bearing of the pair {span:.1f} mm apart: radial share of weight and a {K.knock_n:g} N knock plus the tilting moment / span. {rating_src(ob)}.", conf_of(ob),
        ["param:bearing.output", "req:payload_kg", "req:arm_length_m"])
    add("check:bearing.tilting", "mechanical", "Tilting moment on the output bearing pair", m_pk, (c0_o / K.bearing_static_s0_min - (f_w + K.knock_n) / 2) * span / 1000.0, "Nm", "max",
        f"Payload {req.payload_kg:g} kg and arm on {L_arm:g} m, plus a {K.knock_n:g} N knock at the tip. Limit: what two bearings {span:.1f} mm apart carry at C0 / {K.bearing_static_s0_min:g}. "
        "mechanics.json 'tilting' judges the printed seats as well.", conf_of(ob), ["param:bearing.output", "req:payload_kg", "req:arm_length_m"])
    life_o = (c_o / max(p_w, 1e-9)) ** 3 * 1e6
    add("check:bearing.output_life", "mechanical", "Output bearings: life under the arm's weight", life_o, K.bearing_life_min_rev, "output turns", "min",
        f"{life_txt}. Load {p_w:.0f} N from weight only (the torque does not load them radially). {rating_src(ob)}.", conf_of(ob), ["param:bearing.output", "req:payload_kg"])
    # ---- agreement with the geometry solver
    if exact is not None:
        if exact.get("ok"):
            add("check:size.layout_agrees", "model", "Sizing and the geometry solver agree on length", abs(exact["length_mm"] - met["length_mm"]), 0.3, "mm", "max",
                f"|spec.solve length {exact['length_mm']:.2f} mm - sizing {met['length_mm']:.2f} mm|; the layout stage builds from spec.solve.", "calculated", ["param:reducer.face_mm"], warn=0.5)
        else:
            add("check:size.layout_agrees", "model", "The geometry solver can build this design", 0.0, 1.0, "", "min", "spec.solve refuses: " + exact.get("reason", "?"),
                "calculated", ["param:reducer.type"], status="fail")
    # ---- model honesty
    add("check:model.reducer_friction", "model", "Gearbox efficiency and friction are estimates", float(T["eta"]), None, "", "info",
        f"eta {float(T['eta']):.2f} and Coulomb {float(T['tc']):.2f} Nm come from the research ranges; measure no-load friction after run-in.", "estimate",
        ["param:friction.eta", "param:friction.coulomb_nm"], status="unknown")
    add("check:model.driver_board", "model", "Driver board copper and thickness are not measured", K.drv_board_c_j_k, None, "J/K", "info",
        "Heat capacity (1.5 J/K) and the 1.3 x factor over TI's 25.7 K/W are estimates: measure the board when it arrives, then edit knuckle/recipes/joint/sizing/lib.py K and library/modules.json.",
        "estimate", ["param:driver"], status="unknown")
    return out


def entities_for(env: Env, c: dict, checks: list[Check]) -> list[Entity]:
    d = c["_detail"]; T, M, X = d["T"], d["M"], d["X"]
    req, met = env.req, c["metrics"]
    lib = env.lib
    mot = lib.raw_motors[c["motor"]]
    drv = lib.raw_modules[c["driver"]]
    kind = c["family"]
    E: list[Entity] = []
    add = lambda eid, title, domain, value=None, unit="", note="", conf=None, src="", dep=(): E.append(
        Entity(id=eid, title=title, domain=domain, value=value, unit=unit, note=note, confidence=conf, source=src, depends_on=list(dep)))
    for k in type(req).model_fields:
        add(f"req:{k}", REQ_TITLES[k], "requirement", getattr(req, k), REQ_UNITS[k], "Your requirement.", None, "design.toml")
    add("param:motor", "Motor", "electrical", c["motor"], "", mot["name"], "datasheet", "library/motors.json", ["req:torque_peak_nm", "req:speed_min_rad_s", "req:bus_v", "req:torque_cont_nm"])
    for k, t, u in (("Kt", "Motor torque per ampere", "Nm/A"), ("R", "Motor winding resistance (phase to neutral)", "ohm"),
                    ("L", "Motor winding inductance", "H"), ("p_cont_w", "Heat the motor may shed in still air", "W")):
        conf = mot["confidence"].get(k, "estimate" if k == "p_cont_w" else "datasheet")
        add(f"param:motor.{k}", t, "electrical", mot[k], u, "Phase-amplitude convention." if k == "Kt" else "", conf, "library/motors.json", ["param:motor"])
    add("param:driver", "Motor driver board", "electrical", c["driver"], "", drv["name"], "datasheet", "library/modules.json", ["req:bus_v", "req:torque_peak_nm"])
    add("param:driver.i_peak_a", "Driver short-burst current", "electrical", float(drv["i_peak_a"]), "A", "Amplitude; burst well under a second per the research.", "datasheet", "library/modules.json", ["param:driver"])
    add("param:driver.i_cont_rms_a", "Driver continuous current (rms)", "electrical", float(drv["i_cont_rms_a"]), "A", "Thermal estimate for this small board.", "estimate", "docs/research/checks.json", ["param:driver"])
    add("param:mcu", "Controller board", "electrical", c["mcu"], "", lib.raw_modules[c["mcu"]]["name"], "datasheet", "library/modules.json", ["param:driver"])
    add("param:reducer.type", "Gearbox type", "mechanical", kind, "", "Planetary or cycloidal, chosen by the search.", "calculated", "knuckle/recipes/joint/sizing/search.py",
        ["req:torque_peak_nm", "req:backlash_max_deg", "req:od_max_mm", "req:bom_max_gbp", "param:motor"])
    add("param:reducer.ratio", "Gear ratio", "mechanical", round(c["ratio"], 4), "", "Output turns once per this many motor turns.", "calculated", "knuckle/sizing",
        ["param:reducer.type", "param:motor", "req:speed_min_rad_s", "req:bus_v", "req:torque_peak_nm"])
    add("param:friction.eta", "Gearbox efficiency", "mechanical", float(T["eta"]), "", "Estimate from published printed reducers (0.65-0.90 range).", "estimate", "docs/research/checks.json", ["param:reducer.type"])
    add("param:friction.coulomb_nm", "Gearbox sticking friction", "mechanical", float(T["tc"]), "Nm", "Estimate; measure after run-in.", "estimate", "docs/research/checks.json", ["param:reducer.type"])
    red = c["reducer"]
    if kind == "planetary":
        for k, t, u, dep in (("zs", "Sun gear teeth", "", ["param:reducer.ratio"]), ("zp", "Planet gear teeth", "", ["param:reducer.ratio"]),
                             ("zr", "Ring gear teeth", "", ["param:reducer.ratio"]), ("module", "Gear module (tooth size)", "mm", ["req:torque_peak_nm", "param:material.gears", "req:od_max_mm"]),
                             ("n_planets", "Number of planets", "", ["req:torque_peak_nm", "param:reducer.zs"]),
                             ("face_mm", "Gear face width", "mm", ["req:torque_peak_nm", "param:material.gears", "req:length_max_mm"]),
                             ("pa_deg", "Pressure angle", "deg", ["req:torque_peak_nm"]), ("helix_deg", "Helix angle (herringbone)", "deg", ["req:torque_peak_nm"]),
                             ("clearance_mm", "Tooth clearance per flank when printed", "mm", ["req:backlash_max_deg"])):
            add(f"param:reducer.{k}", t, "mechanical", red[k], u, "", "calculated", "knuckle/sizing", dep + ["param:reducer.type"])
    else:
        for k, t, u, dep in (("R_mm", "Ring lobe circle radius", "mm", ["req:od_max_mm", "param:reducer.type"]), ("N", "Ring lobes", "", ["param:reducer.ratio"]),
                             ("Rr_mm", "Ring lobe radius", "mm", ["param:reducer.R_mm"]), ("E_mm", "Eccentricity", "mm", ["param:reducer.R_mm", "param:reducer.N"]),
                             ("disc_mm", "Disc thickness", "mm", ["req:torque_peak_nm", "param:material.gears"]), ("n_pins", "Output pins", "", ["req:torque_peak_nm"]),
                             ("pin_d_mm", "Output pin diameter", "mm", ["param:bearing.roller"]), ("pin_R_mm", "Output pin circle radius", "mm", ["param:reducer.R_mm", "param:bearing.eccentric"]),
                             ("clearance_mm", "Tooth clearance per flank when printed", "mm", ["req:backlash_max_deg"])):
            add("param:reducer." + {"E_mm": "E"}.get(k, k), t, "mechanical", red[k], u, "", "calculated", "knuckle/sizing", dep)
        add("param:bearing.eccentric", "Eccentric bearing", "mechanical", c["bearings"]["eccentric"], "", "", "vendor", "library/bearings.json", ["param:reducer.E"])
        add("param:bearing.roller", "Output pin roller bearing", "mechanical", c["bearings"]["roller"], "", "", "vendor", "library/bearings.json", ["param:reducer.pin_d_mm"])
    if kind == "planetary":
        add("param:bearing.planet", "Planet bearing", "mechanical", c["bearings"]["planet"], "", "Two per planet, one at each end.", "vendor", "library/bearings.json",
            ["param:reducer.zp", "param:reducer.face_mm"])
    add("param:thermal.r_wh_scale", "Motor mount heat path factor", "thermal", float(env.r_wh_scale), "", "1.0 = plain plastic mount; vents or an aluminium ring lower it.", "estimate",
        "knuckle/sizing", ["param:thermal.r_winding_housing"])
    add("param:weights", "Weights of the search score", "model", None, "", "cost, mass, length, od, backlash, margin, risk, unc, eff: how the search ranks designs that all pass.", "estimate",
        "knuckle/recipes/joint/sizing/model.py", ["param:reducer.type"])
    add("param:bearing.output", "Output bearing", "mechanical", c["bearings"]["output"], "", "Bore at least 37.5% of the outer diameter.", "vendor", "library/bearings.json", ["req:od_max_mm"])
    for role, eid, t in (("material_gears", "param:material.gears", "Gear material"), ("material_housing", "param:material.housing", "Housing material"),
                         ("material_carrier", "param:material.carrier", "Circuit carrier material")):
        mat = lib.raw_materials[c[role]]
        add(eid, t, "mechanical", c[role], "", mat["name"], "datasheet", "library/materials.json",
            ["req:ambient_c", "req:torque_peak_nm"] if role != "material_carrier" else ["param:material.housing", "req:ambient_c"])
    add("param:i_peak", "Peak current limit", "electrical", met["i_peak_a"], "A", "Set 15% above what the required peak torque needs, never above the driver.", "calculated", "knuckle/sizing",
        ["req:torque_peak_nm", "param:reducer.ratio", "param:motor.Kt", "param:friction.eta", "param:friction.coulomb_nm", "param:driver.i_peak_a"])
    add("param:i_cont", "Continuous current limit", "electrical", met["i_cont_a"], "A", "Largest current that keeps every part inside its temperature.", "estimate", "knuckle/sizing",
        ["req:torque_cont_nm", "req:ambient_c", "param:thermal.r_winding_housing", "param:thermal.r_housing_ambient", "param:driver.i_cont_rms_a", "param:material.housing", "param:motor.R"])
    for alias, base in (("param:i_peak_a", "param:i_peak"), ("param:i_cont_a", "param:i_cont")):       # the plant stage links to these names
        src = next(e for e in E if e.id == base)
        add(alias, src.title + " (as the plant names it)", "electrical", src.value, "A", src.note, src.confidence, "knuckle/sizing", [base])
    add("param:thermal.r_winding_housing", "Heat path winding to housing", "thermal", float(M["R_wh"]), "K/W", "13 K/W for a plain 3 mm plastic mount (CalculiX, library/motors.json); vents or an aluminium ring lower it.",
        "calculated", "library/motors.json", ["param:motor"])
    add("param:thermal.r_housing_ambient", "Heat path housing to room", "thermal", float(M["R_ha"]), "K/W", "Free convection plus radiation over the shell surface at 8 W/m2K.", "estimate", "knuckle/sizing",
        ["param:reducer.type", "param:material.housing"])
    ids = {e.id for e in E}
    for ck in checks:
        ents = set(ck.entities)
        dep = [x for x in dict.fromkeys(list(ck.entities)) if x in ids or x.startswith("check:")]
        E.append(Entity(id=ck.id, title=ck.title, domain=ck.domain, value=ck.value, unit=ck.unit, note=ck.method, confidence=ck.confidence,
                        source="sizing.json", depends_on=dep))
    ids = {e.id for e in E}
    for e in E:
        e.depends_on = [x for x in e.depends_on if x in ids and x != e.id]
    return E


# ====================================================================== fast path for studies
def evaluate_design(spec: dict, req: JointRequirements, rows: list[dict] | None = None, fixed: dict | None = None, lib=None) -> list[dict]:
    """Evaluate one design (a candidate's `spec`) with overrides per row. Each row may carry:
       {"req.<name>": v, "param.<name>": v (reducer geometry, e.g. param.mod, param.face), "motor": id, "g": int, "h": int}
       Returns one `metrics` dict per row (plus 'ok' and limit labels). Rows that share their requirements are batched."""
    from .lib import Lib
    lib = lib or Lib.load()
    rows = rows or [{}]
    groups: dict = {}
    for j, r in enumerate(rows):
        key = tuple(sorted((k, v) for k, v in r.items() if k.startswith("req.")))
        groups.setdefault(key, []).append(j)
    out = [None] * len(rows)
    kind = spec["kind"]
    keys = PL_KEYS if kind == "planetary" else CY_KEYS
    for key, js in groups.items():
        rq = req.model_copy(update={k[4:]: v for k, v in key})
        env = Env.make(rq, lib, fixed)
        P = {k: np.array([rows[j].get("param." + k, spec["params"][k]) for j in js], float) for k in keys}
        motors = [rows[j].get("motor", spec["motor"]) for j in js]
        cm = np.array([env.motor_ids.index(m) for m in motors])
        cd = np.full(len(js), env.driver_ids.index(spec["driver"]))
        gi = np.array([rows[j].get("g", spec["g"]) for j in js]); hi = np.array([rows[j].get("h", spec["h"]) for j in js])
        d = describe_rows(env, kind, P, cm, cd, gi, hi)
        for j, c in zip(js, d):
            ok = all(v <= 1e-9 for v in c["violations"].values())
            out[j] = dict(c["metrics"], ok=ok, limit_peak=c["limits"]["peak"], limit_cont=c["limits"]["cont"], feasible=ok,
                          **{"viol_" + k: v for k, v in c["violations"].items()})
    return out
