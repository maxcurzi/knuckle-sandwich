"""Exhaustive vectorised search over the discrete design space, with the reason every family died.

Space: motor x driver x reducer type x reducer geometry x gear material x housing material, plus derived choices
(clearance, planet or pin bearings, output bearing). Strategy:

1. Geometry rules kill whole variants before any physics (assembly, undercut, disc wall, ...). Counted with full weight.
2. Every surviving (variant, motor, driver) row is evaluated once with an *optimistic bound* over all print materials
   (strongest, hottest, lightest, cheapest of each). A row that fails here fails for every material: it dies once, counted
   with the weight of the materials it would have been crossed with.
3. Rows that pass are evaluated exactly for each (gear material, housing material) pair.
4. Feasible entries get a transparent score and a Pareto filter. If nothing is feasible, the nearest design and the
   single requirement that blocks it are returned instead of an error.
"""
from __future__ import annotations
import itertools, time
from dataclasses import dataclass, field
import numpy as np
from knuckle.schema import JointRequirements
from .lib import Lib, K
from .model import (Env, planetary_table, cycloid_table, mi_eval, mat_eval, matsel_bound, matsel_exact, score_of, DEFAULT_WEIGHTS,
                    REQS, REQ_SHORT, CAP_LABELS_PL, CAP_LABELS_CY, CONT_LABELS, PL_REASONS, CY_REASONS)

REQ_KEYS = REQS
TOL = 1e-9
FUNNEL = [2, 0, 1, 3, 4, 5, 6, 7]                     # order in which a dead row is blamed
OD_SRC = ["reducer ring", "electronics board", "motor", "output bearing"]
ROWCAP = 40_000

PL_GRID = dict(zs=list(range(12, 25)), zp=list(range(12, 41)), n=[3, 4, 5], mod=[0.8, 1.0, 1.25, 1.5, 2.0], pa=[20, 25], hx=[0, 20],
               face=[11, 12, 13, 14, 15, 16, 17, 18, 20, 22])
CY_GRID = dict(R=[float(x) for x in range(20, 41)], N=list(range(7, 23)), Rr=[2.5, 3.0, 3.5, 4.0, 5.0],
               E=[0.8, 1.0, 1.2, 1.4, 1.6, 1.8, 2.0, 2.4], t=[5, 6, 8, 10, 12], n_pins=[4, 6, 8])
PL_KEYS = ["zs", "zp", "n", "mod", "pa", "hx", "face"]
CY_KEYS = ["R", "N", "Rr", "E", "t", "n_pins", "roller", "ecc"]


class Tally:
    """reason -> counts. Keys are (family, requirement, label)."""
    def __init__(self):
        self.d: dict = {}

    def add(self, family, req, label, count, only=0, short=None):
        if count <= 0 and only <= 0:
            return
        r = self.d.setdefault((family, req, label), [0, 0, None])
        r[0] += int(count); r[1] += int(only)
        if short is not None and (r[2] is None or short < r[2]):
            r[2] = float(short)

    def rows(self, total):
        out = []
        for (fam, req, label), (c, o, s) in sorted(self.d.items(), key=lambda kv: -kv[1][0]):
            out.append(dict(family=fam, requirement=req, reason=label, count=c, share=c / total if total else 0.0,
                            fails_alone=o, closest_shortfall=s))
        return out


def _subset(M: dict, idx):
    return {k: (v[..., idx] if isinstance(v, np.ndarray) and v.ndim >= 1 and v.shape[-1] == len(M["vi"]) else v) for k, v in M.items()}


def _labels(kind, k, M, X):
    """(codes, names) of the limiting cause for requirement k, per row."""
    n = len(X["T_pk"])
    if k == 0:
        return X["lim_pk"], (CAP_LABELS_PL if kind == "planetary" else CAP_LABELS_CY)
    if k == 1:
        return X["lim_c"], CONT_LABELS
    if k == 2:
        return np.zeros(n, int), ["bus voltage (back-EMF at speed)"]
    if k == 3:
        return M["od_src"], OD_SRC
    return np.zeros(n, int), [["", "", "", "", "length", "mass", "print clearance floor", "parts cost"][k]]


def _tally_rows(tally: Tally, family, kind, M, X, weight, phys_ok=None):
    viol = X["viol"]
    bad = viol > TOL
    nb = bad.sum(1)
    first = np.full(len(viol), -1)
    ordered = bad[:, FUNNEL]
    anyb = ordered.any(1)
    first[anyb] = np.array(FUNNEL)[np.argmax(ordered[anyb], 1)]
    if phys_ok is not None:
        first = np.where(~phys_ok, 99, first)
    if tally is None:
        return first
    for k in np.unique(first):
        if k == -1:
            continue
        m = first == k
        if k == 99:
            tally.add(family, "geometry", "parts do not fit together (sun flange around the motor stub, or no steel pin of the right length)", int(m.sum()) * weight)
            continue
        codes, names = _labels(kind, k, M, X)
        cm_ = codes[m]; short = viol[m, k]; one = nb[m] == 1
        for u in np.unique(cm_):
            mm = cm_ == u
            tally.add(family, REQS[k], names[int(u)], int(mm.sum()) * weight, int((one & mm).sum()) * weight, short[mm].min())
    return first


@dataclass
class Pool:
    n: int
    keys: list = field(default_factory=list)
    data: dict = field(default_factory=dict)

    def add(self, score, **arrs):
        if len(score) == 0:
            return
        if not self.data:
            self.data = {"score": score.copy(), **{k: v.copy() for k, v in arrs.items()}}
        else:
            self.data["score"] = np.concatenate([self.data["score"], score])
            for k, v in arrs.items():
                self.data[k] = np.concatenate([self.data[k], v], axis=0)
        if len(self.data["score"]) > self.n * 2:
            keep = np.argpartition(self.data["score"], self.n)[: self.n]
            self.data = {k: v[keep] for k, v in self.data.items()}


class Variants:
    """Global store of the valid variant parameters per kind, so a pool entry can name its variant by one integer."""
    def __init__(self, keys):
        self.keys, self.parts, self.n = keys, [], 0

    def add(self, P: dict, idx):
        part = {k: np.asarray(P[k])[idx] for k in self.keys}
        m = len(next(iter(part.values())))
        self.parts.append(part)
        g0 = self.n
        self.n += m
        return g0 + np.arange(m)

    def freeze(self):
        self.arr = {k: (np.concatenate([p[k] for p in self.parts]) if self.parts else np.zeros(0)) for k in self.keys}
        return self

    def get(self, gid):
        return {k: self.arr[k][gid] for k in self.keys}


def _grid(g: dict, fixed: dict, mapping: dict):
    out = dict(g)
    for key, name in mapping.items():
        v = fixed.get(key)
        if v is not None:
            out[name] = [type(g[name][0])(v)] if name not in ("mod",) else [float(v)]
    return out


def _mesh(**axes):
    names = list(axes)
    arrs = np.meshgrid(*[np.asarray(axes[k], float) for k in names], indexing="ij")
    return {k: a.ravel() for k, a in zip(names, arrs)}


def _others_max(viol):
    """For every column k the maximum of the other columns, without a delete per column."""
    srt = np.sort(viol, 1)
    m1, m2 = srt[:, -1], srt[:, -2]
    am = viol.argmax(1)
    return [np.where(am == k, m2, m1) for k in range(viol.shape[1])]


def space_all(env, C):
    return 1


def search(req: JointRequirements, lib: Lib | None = None, fixed: dict | None = None, weights: dict | None = None,
           n_top: int = 40, n_pareto: int = 150, log=lambda m: None, describe: bool = True) -> "SearchResult":
    t0 = time.time()
    lib = lib or Lib.load()
    fixed = {k: v for k, v in (fixed or {}).items() if v is not None}
    w = dict(DEFAULT_WEIGHTS, **(fixed.get("weights") or {}))
    if weights:
        w.update(weights)
    env = Env.make(req, lib, fixed)
    cm_all, cd_all, dead_pairs = env.combos()
    C = len(cm_all)
    G = env.G
    gs = list(env.gear_idx) if fixed.get("material.gears") is None else [env.mat_ids.index(fixed["material.gears"])]
    hs = list(env.house_idx) if fixed.get("material.housing") is None else [env.mat_ids.index(fixed["material.housing"])]
    mat_pairs = [(g, h) for g in gs for h in hs]
    GH = len(mat_pairs)
    tally = Tally()
    stats = dict(rows_exact=0, rows_bound=0, variants_valid=0, variants_total=0, variants_early=0)
    kinds = ["planetary", "cycloidal"]
    if fixed.get("reducer.type") in kinds:
        kinds = [fixed["reducer.type"]]
    var = {"planetary": Variants(PL_KEYS), "cycloidal": Variants(CY_KEYS)}
    feas = []                                            # feasible entry arrays
    pool_all = Pool(2500)
    pool_one = [Pool(300) for _ in REQS]
    reserve = []                                         # variants killed on size or play alone: only needed if nothing is feasible
    space = 0
    ratio_lock = fixed.get("reducer.ratio")
    if env.window_violated:
        tally.add("both", "bus_v", "supply voltage outside every driver's window", space_all(env, C), 0, None)
    bs = env.board
    def L_lb(kind):
        sc = env.stack_consts(kind)
        g0 = np.nanmin(sc["g0"]) if np.isfinite(sc["g0"]).any() else 0.0
        return g0 + sc["gap"] + sc["chain"] + sc["face_plate"] + sc["gap"]

    def process(kind, T, P, count=True, early_kill=True):
        """T: table of variants that passed the geometry rules, P: their parameters."""
        nv = T["n"]
        if nv == 0 or C == 0:
            return
        fam = kind
        # variants whose reducer alone is too wide, too long or too loose die for every motor and material
        v_od = T["od_red"] / req.od_max_mm - 1
        v_len = (L_lb(kind) + T["face_eff"]) / req.length_max_mm - 1
        v_bl = T["backlash"] / req.backlash_max_deg - 1
        early = ((v_od > TOL) | (v_len > TOL) | (v_bl > TOL)) if early_kill else np.zeros(nv, bool)
        if count and early.any():
            first = np.where(v_od > TOL, 3, np.where(v_len > TOL, 4, 6))
            for k, lab, v in ((3, OD_SRC[0], v_od), (4, "length", v_len), (6, "print clearance floor", v_bl)):
                mk = early & (first == k)
                if mk.any():
                    tally.add(fam, REQS[k], lab, int(mk.sum()) * C * GH, 0, float(v[mk].min()))
        if early.any():
            ei = np.nonzero(early)[0]
            reserve.append((kind, {k: np.asarray(P[k])[ei] for k in P}))
            stats["variants_early"] += len(ei)
        ai = np.nonzero(~early)[0]
        if len(ai) == 0:
            return
        T = {k: (v[ai] if isinstance(v, np.ndarray) and v.shape[:1] == (nv,) else v) for k, v in T.items()}
        T["n"] = len(ai)
        P = {k: np.asarray(P[k])[ai] for k in P}
        nv = T["n"]
        gid = var[kind].add(P, np.arange(nv))
        step = max(1, ROWCAP // C)
        kid = 0 if kind == "planetary" else 1
        for s0 in range(0, nv, step):
            sl = np.arange(s0, min(nv, s0 + step))
            vi = np.repeat(sl, C)
            cm, cd = np.tile(cm_all, len(sl)), np.tile(cd_all, len(sl))
            M = mi_eval(env, T, vi, cm, cd)
            n = len(vi)
            stats["rows_bound"] += n
            ub = mat_eval(env, M, matsel_bound(env, n), kind)
            ub["req"], ub["t_cont"] = req, env.t_cont
            first = _tally_rows(tally if count else None, fam, kind, M, ub, GH, phys_ok=M["sun_ok"])
            okp = M["sun_ok"]
            if okp.any():
                ii = np.nonzero(okp)[0]
                v = ub["viol"][ii]
                pool_all.add(v.sum(1), kind=np.full(len(ii), kid), gid=gid[vi[ii]], cm=cm[ii], cd=cd[ii], viol=v)
                om = _others_max(v)
                for k in range(len(REQS)):
                    jj = np.nonzero(om[k] <= TOL)[0]
                    if len(jj):
                        pool_one[k].add(v[jj, k], kind=np.full(len(jj), kid), gid=gid[vi[ii[jj]]], cm=cm[ii[jj]], cd=cd[ii[jj]], viol=v[jj])
            alive = np.nonzero(first == -1)[0]
            if len(alive) == 0:
                continue
            Ma = _subset(M, alive)
            na = len(alive)
            for (g, h) in mat_pairs:
                gi, hi = np.full(na, g), np.full(na, h)
                X = mat_eval(env, Ma, matsel_exact(env, gi, hi), kind)
                X["req"], X["t_cont"], X["tmax_h"] = req, env.t_cont, env.mat["tmax"][hi]
                stats["rows_exact"] += na
                f2 = _tally_rows(tally if count else None, fam, kind, Ma, X, 1)
                ok = np.nonzero(f2 == -1)[0]
                if len(ok) == 0 or env.window_violated:
                    continue
                Mo, Xo = _subset(Ma, ok), {k: (v[ok] if isinstance(v, np.ndarray) and v.shape[:1] == (na,) else v) for k, v in X.items()}
                sc, margin, terms = score_of(Mo, Xo, w)
                feas.append(dict(kind=np.full(len(ok), kid), gid=gid[Mo["vi"]], cm=Mo["cm"], cd=Mo["cd"],
                                 g=np.full(len(ok), g), h=np.full(len(ok), h), score=sc, margin=margin,
                                 bom=Xo["bom"], mass=Xo["mass"], length=Mo["length"], od=Mo["od"], backlash=Mo["backlash"],
                                 risk=Mo["risk"], T_pk=Xo["T_pk"], T_c=Xo["T_c"], eff=Mo["eff_sys"]))

    # ------------------------------------------------------------------ planetary
    if "planetary" in kinds:
        g = _grid(PL_GRID, fixed, {"reducer.zs": "zs", "reducer.zp": "zp", "reducer.n_planets": "n", "reducer.module": "mod",
                                    "reducer.pa_deg": "pa", "reducer.helix_deg": "hx", "reducer.face_mm": "face"})
        if fixed.get("reducer.zr") is not None and fixed.get("reducer.zs") is not None:
            g["zp"] = [int((fixed["reducer.zr"] - fixed["reducer.zs"]) // 2)]
        P = _mesh(**{k: g[k] for k in PL_KEYS})
        space += len(P["zs"]) * C * GH
        stats["variants_total"] += len(P["zs"])
        T = planetary_table(env, P)
        dead = ~T["ok"]
        for r in np.unique(T["reason"][dead]):
            tally.add("planetary", "geometry", PL_REASONS[r - 1], int((T["reason"][dead] == r).sum()) * C * GH)
        keep = T["ok"].copy()
        if ratio_lock is not None:
            keep &= np.abs(T["ratio"] - float(ratio_lock)) <= 0.05
        idx = np.nonzero(keep)[0]
        Tk = {k: (v[idx] if isinstance(v, np.ndarray) and v.shape[:1] == (len(dead),) else v) for k, v in T.items()}
        Tk["n"] = len(idx)
        stats["variants_valid"] += len(idx)
        process("planetary", Tk, {k: P[k][idx] for k in PL_KEYS})

    # ------------------------------------------------------------------ cycloidal
    if "cycloidal" in kinds:
        g = _grid(CY_GRID, fixed, {"reducer.R_mm": "R", "reducer.N": "N", "reducer.Rr_mm": "Rr", "reducer.E_mm": "E",
                                    "reducer.disc_mm": "t", "reducer.n_pins": "n_pins"})
        rollers = list(range(len(env.roller_bearings))); eccs = list(range(len(env.ecc_bearings)))
        if fixed.get("bearing.roller") in env.roller_bearings:
            rollers = [env.roller_bearings.index(fixed["bearing.roller"])]
        if fixed.get("bearing.eccentric") in env.ecc_bearings:
            eccs = [env.ecc_bearings.index(fixed["bearing.eccentric"])]
        nt = len(g["t"])
        for R in g["R"]:
            P = _mesh(R=[R], N=g["N"], Rr=g["Rr"], E=g["E"], n_pins=g["n_pins"], roller=rollers, ecc=eccs)
            P["t"] = np.full(len(P["R"]), 7.0)
            space += len(P["R"]) * nt * C * GH
            stats["variants_total"] += len(P["R"]) * nt
            T0 = cycloid_table(env, P)
            dead = ~T0["ok"]
            for r in np.unique(T0["reason"][dead]):
                tally.add("cycloidal", "geometry", CY_REASONS[r - 1], int((T0["reason"][dead] == r).sum()) * nt * C * GH)
            keep = T0["ok"].copy()
            if ratio_lock is not None:
                keep &= np.abs(T0["ratio"] - float(ratio_lock)) <= 0.05
            idx = np.nonzero(keep)[0]
            if len(idx) == 0:
                continue
            P2 = {k: np.repeat(P[k][idx], nt) for k in P if k != "t"}
            P2["t"] = np.tile(np.asarray(g["t"], float), len(idx))
            T = cycloid_table(env, P2)
            stats["variants_valid"] += T["n"]
            process("cycloidal", T, P2)

    # nothing feasible: the size and play kills are needed to find the nearest design
    if not feas:
        from .evaluate import make_table
        for kind, P in reserve:
            process(kind, make_table(env, kind, {k: np.asarray(v) for k, v in P.items()}), P, count=False, early_kill=False)
    for v in var.values():
        v.freeze()
    stats["space"] = space
    stats["pairs_dead_voltage"] = dead_pairs
    res = SearchResult(env=env, fixed=fixed, weights=w, var=var, stats=stats, tally=tally, kinds=kinds, mat_pairs=mat_pairs)
    if feas:
        F = {k: np.concatenate([f[k] for f in feas]) for k in feas[0]}
        res.feasible_arrays = F
        res.n_feasible = len(F["score"])
    else:
        res.feasible_arrays, res.n_feasible = None, 0
    res.pools = (pool_all, pool_one)
    stats["seconds_search"] = round(time.time() - t0, 3)
    log(f"search: {space:,} candidates in the space, {stats['rows_bound']:,} rows bounded, {stats['rows_exact']:,} exact, "
        f"{res.n_feasible:,} feasible, {stats['seconds_search']} s")
    from . import evaluate as ev
    ev.finish(res, n_top=n_top, n_pareto=n_pareto, describe=describe)
    stats["seconds"] = round(time.time() - t0, 3)
    return res


@dataclass
class SearchResult:
    env: Env
    fixed: dict
    weights: dict
    var: dict
    stats: dict
    tally: Tally
    kinds: list
    mat_pairs: list
    feasible_arrays: dict | None = None
    n_feasible: int = 0
    pools: tuple = ()
    feasible: bool = False
    best: dict | None = None
    top: list = field(default_factory=list)
    pareto: list = field(default_factory=list)
    infeasible: dict | None = None
    deaths: list = field(default_factory=list)
    alternatives: dict = field(default_factory=dict)
    rejected_by_layout: int = 0
