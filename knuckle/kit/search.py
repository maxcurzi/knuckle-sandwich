"""Brute force over the quick part of a design program: thousands of variants, scored by what they miss and then by the goal.

First an even spread over the whole space (Sobol points), then differential evolution from the best of them. A design that passes every check always beats one that does not;
between two that fail, the one that misses by less wins. No gradients and no model of the problem, so any program can be searched.
"""
from __future__ import annotations

import math
import time
from collections import Counter
from typing import Any, Callable

import numpy as np

FAILED = 1e6


class Axis:
    """One param the search may move, seen as a number from 0 to 1."""

    def __init__(self, key: str, p: dict):
        self.key, self.options, self.lo, self.hi, self.step = key, p.get("options"), p.get("lo"), p.get("hi"), p.get("step")
        self.whole = isinstance(p["value"], int) and not isinstance(p["value"], bool) and self.options is None
        self.log = self.options is None and self.lo is not None and self.lo > 0 and self.hi / self.lo > 50

    def value(self, u: float) -> Any:
        u = min(max(float(u), 0.0), 1.0)
        if self.options is not None:
            return self.options[min(int(u * len(self.options)), len(self.options) - 1)]
        v = self.lo * (self.hi / self.lo) ** u if self.log else self.lo + u * (self.hi - self.lo)
        if self.step:
            v = min(self.lo + round((v - self.lo) / self.step) * self.step, self.hi)
        return int(round(v)) if self.whole else float(f"{v:.6g}")

    def place(self, v: Any) -> float:
        if self.options is not None:
            return (self.options.index(v) + 0.5) / len(self.options) if v in self.options else 0.5
        if self.hi == self.lo:
            return 0.5
        return math.log(v / self.lo) / math.log(self.hi / self.lo) if self.log else (v - self.lo) / (self.hi - self.lo)


def axes(params: dict[str, dict], fixed: set[str]) -> list[Axis]:
    out = []
    for k, p in params.items():
        if k in fixed:
            continue
        if p.get("options") is not None:
            if len(p["options"]) > 1:
                out.append(Axis(k, p))
        elif p.get("lo") is not None and p.get("hi") is not None and p["hi"] > p["lo"]:
            out.append(Axis(k, p))
    return out


def search(evaluate: Callable[[dict[str, Any]], dict], params: dict[str, dict], fixed: set[str], goal: list[dict], seconds: float = 60, tries: int = 20_000, seed: int = 0,
           pool=None, log: Callable[[str], None] = lambda s: None) -> dict:
    """evaluate({key: value}) -> {"missing", "goal", "fails": [check], "values": {...}, "error"}. Returns the best designs found, and what stopped the others."""
    ax = axes(params, fixed)
    t0 = time.time()
    start = evaluate({})
    doc: dict[str, Any] = dict(axes=[a.key for a in ax], left_alone=sorted(set(params) - {a.key for a in ax}), start=_row({}, start))
    if not ax:
        return doc | dict(tried=1, best=[doc["start"]], passed=int(start["missing"] == 0), note="no param has lo and hi or options, so there is nothing to search")
    from scipy.stats import qmc
    n = len(ax)
    seen: dict[tuple, tuple[float, float, dict, dict]] = {}
    stats, history, stop = Counter(), [], Counter()
    rng = np.random.default_rng(seed)

    def out_of_time():
        return time.time() - t0 > seconds or stats["tried"] >= tries

    def score(U: np.ndarray) -> np.ndarray:
        """(missing, goal) of every row, each distinct design worked out once."""
        rows = [{a.key: a.value(u) for a, u in zip(ax, x)} for x in U]
        keys = [tuple(r.values()) for r in rows]
        new = {k: r for k, r in zip(keys, rows) if k not in seen}
        got = pool.map(evaluate, list(new.values()), chunksize=max(1, len(new) // 64)) if pool and len(new) > 8 else map(evaluate, new.values())
        for (k, r), e in zip(new.items(), got):
            stats["tried"] += 1
            stats["broken"] += bool(e.get("error"))
            stats["passed"] += e["missing"] == 0 and not e.get("error")
            stop.update(e["fails"])
            seen[k] = (FAILED if e.get("error") else e["missing"], e["goal"], r, e)
        return np.array([seen[k][:2] for k in keys])

    def better(a, b):
        return (a[:, 0] < b[:, 0] - 1e-12) | ((np.abs(a[:, 0] - b[:, 0]) <= 1e-12) & (a[:, 1] < b[:, 1]))

    m = int(2 ** math.ceil(math.log2(min(max(64, 24 * n), 2048))))
    U = qmc.Sobol(n, seed=seed).random(m)
    U[0] = [a.place(params[a.key]["value"]) for a in ax]
    batch, S = [], np.zeros((0, 2))
    for i in range(0, m, 128):
        S = np.vstack([S, score(U[i:i + 128])])
        if out_of_time():
            break
    U = U[:len(S)]
    size = min(max(24, 6 * n), 96, len(U))
    o = np.lexsort((S[:, 1], S[:, 0]))[:size]
    X, F = U[o].copy(), S[o].copy()
    history.append(dict(tried=stats["tried"], missing=float(F[0, 0]), goal=float(F[0, 1])))
    log(f"search: {stats['tried']} spread over {n} params, {stats['passed']} pass every check")
    calm = 0
    while not out_of_time() and calm < 40 and size >= 8:
        k = len(X)
        a, b, c = (np.array([rng.choice(k, 3, replace=False) for _ in range(k)]).T)
        lead = np.argmin(F[:, 0] * 1e9 + F[:, 1])
        w = rng.uniform(0.35, 0.95, (k, 1))
        V = X[a] + w * (X[b] - X[c]) + np.where(rng.random((k, 1)) < 0.4, w * (X[lead] - X[a]), 0)
        V = np.where((V < 0) | (V > 1), rng.random(V.shape), V)
        cross = rng.random((k, n)) < 0.85
        cross[np.arange(k), rng.integers(0, n, k)] = True
        V = np.where(cross, V, X)
        G = score(V)
        win = better(G, F)
        before = tuple(F[np.lexsort((F[:, 1], F[:, 0]))[0]])
        X[win], F[win] = V[win], G[win]
        now = tuple(F[np.lexsort((F[:, 1], F[:, 0]))[0]])
        gain = before[0] - now[0] > 1e-6 or before[1] - now[1] > 1e-5 * max(abs(before[1]), 1e-9)
        calm = 0 if gain else calm + 1
        if gain:
            history.append(dict(tried=stats["tried"], missing=float(now[0]), goal=float(now[1])))
        if (np.ptp(X, axis=0) < 1e-6).all():
            break
    order = sorted(seen.values(), key=lambda s: (s[0], s[1]))
    best, kept = [], []
    for s in order:                                                                           # a few good ones that differ, instead of ten copies of the winner
        u = np.array([a.place(s[2][a.key]) for a in ax])
        if all(np.abs(u - v).max() > 0.08 for v in kept):
            best.append(_row(s[2], s[3])); kept.append(u)
        if len(best) == 6:
            break
    top = [s for s in order[:200]]
    edge = {}
    for i, a in enumerate(ax):                                                                # the winner sits on the end of a range: the range may be too narrow
        if a.options is None:
            v = best[0]["set"][a.key]
            if abs(v - a.lo) < 1e-9 * max(1, abs(a.lo)) or abs(v - a.hi) < 1e-9 * max(1, abs(a.hi)):
                edge[a.key] = v
    return doc | dict(tried=stats["tried"], passed=stats["passed"], broken=stats["broken"], seconds=round(time.time() - t0, 2), best=best, history=history, at_the_end_of_its_range=edge,
                      stopped_by=[dict(check=c, share=round(k / max(stats["tried"], 1), 3)) for c, k in stop.most_common(8)],
                      stops_the_best=[c for c, _ in Counter(f for s in top for f in s[3]["fails"]).most_common(4)] if best[0]["missing"] else [],
                      note="" if best[0]["missing"] == 0 else "no variant passes every check: change the design itself, or show the person how close it gets")


def _row(set_: dict, e: dict) -> dict:
    return dict(set=set_, missing=e["missing"], goal=e["goal"], fails=e["fails"], values=e.get("values", {}), **({"error": e["error"]} if e.get("error") else {}))
