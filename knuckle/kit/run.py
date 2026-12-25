"""Runs a design program. Started by knuckle/recipes/open inside the sandbox: python -m knuckle.kit.run job.json

job: {mode: "quick" | "full" | "search" | "code", intent, set: {"param:x": 1, "req:y": 2}, program: folder, out: folder, cache: folder, ...}
Writes out/result.json (or out/error.json) and, in full mode, the shapes, pictures and evidence next to it.
"""
from __future__ import annotations

import contextlib
import importlib.util
import inspect
import io
import json
import os
import re
import sys
import time
import traceback
from pathlib import Path
from typing import Any

from .design import Design, DesignError, dumps

NUDGE = 0.02


def load(program: Path):
    """The `design(d)` function of program/design.py."""
    f = Path(program) / "design.py"
    if not f.is_file():
        raise DesignError("there is no design.py yet")
    sys.path.insert(0, str(program))
    spec = importlib.util.spec_from_file_location("design", f)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["design"] = mod
    spec.loader.exec_module(mod)
    fn = getattr(mod, "design", None)
    if not callable(fn):
        raise DesignError("design.py has to define `def design(d):`")
    return fn


def trouble(e: BaseException, program: Path) -> dict:
    """What went wrong, with the lines of the program that led there and without the insides of the libraries."""
    frames = [f for f in traceback.extract_tb(e.__traceback__) if str(Path(f.filename)).startswith(str(program))]
    where = [f"{Path(f.filename).relative_to(program)}:{f.lineno}  {f.line}" for f in frames[-6:]]
    last = traceback.extract_tb(e.__traceback__)
    inside = f"{Path(last[-1].filename).name}:{last[-1].lineno} {last[-1].name}" if last and not where[-1:] == [f"{last[-1].filename}"] else ""
    if isinstance(e, SyntaxError):
        where = [f"{Path(e.filename or 'design.py').name}:{e.lineno}  {(e.text or '').strip()}"]
    return dict(kind=type(e).__name__, message=str(e)[:1500], where=where, inside=inside)


class Runner:
    def __init__(self, job: dict):
        self.job, self.program, self.out = job, Path(job["program"]), Path(job["out"])
        self.fn, self.base = None, dict(job.get("set") or {})
        self.goal = job.get("goal") or []

    def make(self, set_: dict | None = None, quick: bool = True, out: Path | None = None, log=None) -> Design:
        if self.fn is None:
            self.fn = load(self.program)
        d = Design(self.job["intent"], out or self.out, quick, {**self.base, **(set_ or {})}, self.job.get("cache"), log, self.program)
        self.fn(d)
        return d

    def stretch(self, d: Design) -> Design:
        """Fill in the checks that d.holds() asked for: raise the ask until another check fails."""
        for key, c in d.r["checks"].items():
            if not c.get("stretch"):
                continue
            want = d.ask(key)

            def first_fail(x: float) -> list[str] | None:
                with contextlib.redirect_stdout(io.StringIO()):
                    try:
                        r = self.make({f"req:{key}": x}).r["checks"]
                    except DesignError as e:
                        return [str(e)[:80]]
                return [k for k, o in r.items() if o["status"] == "fail" and not o.get("stretch") and k in feels] or None
            with contextlib.redirect_stdout(io.StringIO()):
                a, b = self.make().r["checks"], self.make({f"req:{key}": want * (1 + NUDGE) or NUDGE}).r["checks"]
            feels = {k for k in a if k in b and not a[k].get("stretch") and (a[k]["value"], a[k]["limit"]) != (b[k]["value"], b[k]["limit"])}
            if not feels:
                c.update(status="fail", margin=-1.0, value=None, how="No check in the quick part changes when this ask changes, so nothing here depends on it.")
                continue
            lo, hi, why = 0.0, None, first_fail(want)
            if why:
                hi = want
            else:
                lo, x = want, want * 1.5
                for _ in range(8):
                    w = first_fail(x)
                    if w:
                        hi, why = x, w
                        break
                    lo, x = x, x * 1.5
            if hi is not None:
                for _ in range(14):
                    m = (lo + hi) / 2
                    w = first_fail(m)
                    lo, hi, why = (lo, m, w) if w else (m, hi, why)
            v = float(f"{lo:.4g}")
            gives = " and ".join(a[k]["title"] if k in a else k for k in (why or [])[:2])
            c.update(value=v, status="fail" if v < want * (1 - 1e-3) else "pass", margin=(v - want) / want if want else None, uses=[f"check:{k}" for k in (why or []) if k in a],
                     confidence="estimate" if any(a[k]["confidence"] == "estimate" for k in feels) else "calculated",
                     how=f"Raised until the first other check fails: {gives}." if why else f"Raised to {lo / want:.0f} times the ask and nothing failed.")
        return d

    def score(self, params: dict[str, Any]) -> dict:
        """One variant for the search. An error in the program is a bad variant, not the end of the search."""
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                d = self.make({f"param:{k}": v for k, v in params.items()})
            vals = d.values()
            g = 0.0
            for t in self.goal or d.r["goal"]:
                v = vals.get(t["key"] if ":" in t["key"] else d._ref(t["key"]))
                if v is None:
                    v = d.r["params"].get(t["key"].removeprefix("param:"), {}).get("value")
                if v is None:
                    raise DesignError(f"the goal '{t['key']}' is not worked out in the quick part")
                g += (1 if t["sense"] == "min" else -1) * t.get("weight", 1.0) * float(v)
            return dict(missing=d.missing(), goal=g, fails=[f"check:{k}" for k, c in d.r["checks"].items() if c["status"] == "fail"], values={k: v for k, v in vals.items() if v is not None})
        except Exception as e:
            return dict(missing=1e6, goal=0.0, fails=[], values={}, error=f"{type(e).__name__}: {e}"[:300])


_R: Runner | None = None


def _score(p):
    return _R.score(p)


def knock_on(r: Runner, base: Design, seconds: float = 40) -> dict:
    """Which numbers move when one param or ask moves, found by moving it. {result id: {param or req id: percent per percent}}; a choice counts as 1."""
    t0, v0, out, skipped = time.time(), base.values(), {}, []
    turns = []
    for k, p in base.r["params"].items():
        v = p["value"]
        if p.get("options"):
            nxt = [o for o in p["options"] if o != v]
            if nxt:
                turns.append((f"param:{k}", nxt[(p["options"].index(v)) % len(nxt)], None))
        elif isinstance(v, (int, float)):
            for s in (1, -1):
                w = v + s * (max(1, round(abs(v) * NUDGE)) if isinstance(v, int) else (abs(v) * NUDGE or 0.01 * ((p.get("hi") or 1) - (p.get("lo") or 0)) or 0.01))
                if (p.get("lo") is None or w >= p["lo"]) and (p.get("hi") is None or w <= p["hi"]):
                    turns.append((f"param:{k}", w, (w - v) / v if v else None))
                    break
    for k in sorted(base._asked):
        v = base.ask(k)
        turns.append((f"req:{k}", v * (1 + NUDGE) if v else 0.01, NUDGE if v else None))
    for key, w, rel in turns:
        if time.time() - t0 > seconds:
            skipped.append(key)
            continue
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                v1 = r.make({key: w}).values()
        except Exception:
            skipped.append(key)
            continue
        for q in set(v0) | set(v1):
            a, b = v0.get(q), v1.get(q)
            if a is None and b is None:
                continue
            if a is None or b is None:
                out.setdefault(q, {})[key] = 1.0
            elif abs(b - a) > 1e-9 * max(abs(a), abs(b), 1e-12):
                out.setdefault(q, {})[key] = round((b - a) / abs(a) / rel, 4) if rel and a else 1.0
    lim = {f"check:{k}": f"req:{c['answers']}" for k, c in base.r["checks"].items() if c["answers"]}
    for c, a in lim.items():
        out.setdefault(c, {}).setdefault(a, 0.0)
    return dict(moves=out, skipped=skipped)


def quick(job: dict) -> dict:
    r = Runner(job)
    d = r.make(quick=True)
    t = time.time()
    n = 0
    while n < 5 and time.time() - t < 0.5:
        with contextlib.redirect_stdout(io.StringIO()):
            d = r.make(quick=True)
        n += 1
    ms = (time.time() - t) / max(n, 1) * 1000
    r.stretch(d)
    return dict(record=d.r, asked=sorted(d._asked), missing=d.missing(), quick_ms=round(ms, 3), knock_on=knock_on(r, d))


def full(job: dict) -> dict:
    r = Runner(job)
    log = lambda s: print(f"@log {s}", flush=True)
    d = r.stretch(r.make(quick=False, log=log))
    geo = {}
    if any(s is not None for s in d._shapes.values()):
        from . import geometry
        log("drawing the parts")
        geo = geometry.build(d)
    pictures = {}
    if (d.out / "assembly.glb").exists():
        from . import look
        log("taking pictures")
        pictures = look.shots(d.out / "assembly.glb", d.out / "views", {f"part:{k}": p["explode"] for k, p in {**d.r["parts"], **d.r["bought"]}.items()})
    return dict(record=d.r, asked=sorted(d._asked), missing=d.missing(), geometry=geo, runs=d.tools.runs, pictures={k: f"views/{v}" for k, v in pictures.items()})


def search(job: dict) -> dict:
    global _R
    from .search import search as go
    _R = r = Runner(job)
    d = r.make(quick=True)
    fixed = {k.removeprefix("param:") for k in job.get("fixed", [])}
    params = d.r["params"]
    for k, (lo, hi) in (job.get("ranges") or {}).items():
        k = k.removeprefix("param:")
        if k not in params:
            raise DesignError(f"there is no param '{k}' to search. There is {', '.join(params)}")
        params[k].update(lo=lo, hi=hi)
    import multiprocessing as mp
    n = int(job.get("workers") or min(os.cpu_count() or 1, 8))
    kw = dict(seconds=float(job.get("seconds", 60)), tries=int(job.get("tries", 20_000)), seed=int(job.get("seed", 0)), log=lambda s: print(f"@log {s}", flush=True))
    if n < 2:
        return go(_score, params, fixed, r.goal or d.r["goal"], **kw)
    with mp.get_context("fork").Pool(n) as pool:
        return go(_score, params, fixed, r.goal or d.r["goal"], pool=pool, **kw)


def code(job: dict) -> dict:
    """A few lines the agent wants to try: `d` is the design after its quick part (or an empty one), `tools` are its tools."""
    r = Runner(job)
    try:
        d = r.make(quick=True)
    except Exception as e:
        print(f"(the program itself does not run yet: {type(e).__name__}: {e}; d is empty)")
        d = Design(job["intent"], r.out, True, r.base, job.get("cache"), None, r.program)
    d.quick = False
    d.log = lambda s: print(s, flush=True)
    import build123d
    import numpy as np
    import knuckle.kit as kit
    ns = {"d": d, "tools": d.tools, "np": np, "bd": build123d, "material": kit.material, "__name__": "try_code"}
    exec(compile(job["code"], "<your code>", "exec"), ns)
    return dict(ok=True, runs=d.tools.runs)


def main() -> int:
    job = json.loads(Path(sys.argv[1]).read_text())
    out = Path(job["out"])
    try:
        doc = {"quick": quick, "full": full, "search": search, "code": code}[job["mode"]](job)
        (out / "result.json").write_text(dumps(doc))
        return 0
    except BaseException as e:
        if isinstance(e, KeyboardInterrupt):
            raise
        t = trouble(e, Path(job["program"]))
        (out / "error.json").write_text(dumps(t))
        if job["mode"] == "code":
            traceback.print_exc(limit=-4)
        return 3


if __name__ == "__main__":
    sys.exit(main())
