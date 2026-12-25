"""The agent's workbench for open designs: write the program, try things, run it, search it, look at it. Every rule that matters is enforced here and in the store, not by the prompt.

A draft is worked on directly. Once the engineer has accepted a design, the agent works on a copy, and propose_variant builds the copy next to the accepted one.
"""
from __future__ import annotations

import difflib
import time
from pathlib import Path
from typing import Any

from .. import recipes, sandbox
from ..recipes.open import program as P
from ..recipes.open.record import answered_with_itself
from ..recipes.open.workshop import load as workshop
from ..schema import DesignIntent
from ..store import REQUIREMENTS, StoreError, clean_text, effective_intent, normalise_key, now, program_id, read_json, write_json


class ToolError(Exception):
    """Shown to the agent as a failed tool call."""


def tidy(e: P.ProgramError) -> str:
    return str(e) + (f"\nIt printed:\n{e.out[-1500:]}" if e.out.strip() else "")


class Bench:
    """Mixed into Toolbox: needs self.store, self.scope, self._design, self._wrap."""

    searched = 0                     # versions tried by searches since the last build

    # ------------------------------------------------------------ the copy that is worked on
    def _work_file(self, d: str) -> Path:
        return self.store.root / ".cache" / "agent" / "work" / f"{d}-{self.scope.thread or 'open'}.json"

    def _open(self, d: str) -> DesignIntent:
        """The design as the agent has it on the bench."""
        st = self.store
        i = self._wrap(st.load_intent, d)
        if i.recipe in REQUIREMENTS:
            raise ToolError(f"this design follows the recipe '{i.recipe}', which has no program: change its requirements and params with propose_variant")
        if st.is_draft(d):
            return i
        base = self._wrap(st.resolve, d, self.scope.variant)
        w = read_json(self._work_file(d))
        i = st.intent_for(d, base)
        if w and w.get("base") == base:
            i = i.model_copy(update={"program": w["program"], "params": w["params"]})
        return i

    def _keep(self, d: str, program: dict[str, str] | None = None, params: dict[str, Any] | None = None) -> None:
        st = self.store
        if st.is_draft(d):
            if program is not None:
                self._wrap(st.set_program, d, program)
            if params is not None:
                self._wrap(st.set_draft_params, d, params)
            return
        i = self._open(d)
        write_json(self._work_file(d), {"base": self._wrap(st.resolve, d, self.scope.variant), "program": program if program is not None else i.program, "params": params if params is not None else i.params, "ts": now()})

    # ------------------------------------------------------------ the brief as numbers
    def use_recipe(self, recipe: str, design: str | None = None) -> dict:
        d = self._design(design)
        if recipe not in recipes.names():
            raise ToolError(f"there is {', '.join(recipes.names())}")
        i = self._wrap(self.store.load_intent, d)
        if not self.store.is_draft(d) or i.program or i.asks or self.store.attempts(d):
            raise ToolError("the recipe can only be chosen before anything else")
        self.store.save_intent(d, DesignIntent(name=i.name, title=i.title, brief=i.brief, recipe=recipe))
        return self.get_design(design=design)

    def set_asks(self, asks: list[dict], title: str | None = None, why: str = "", design: str | None = None) -> dict:
        d = self._design(design)
        i = self._wrap(self.store.set_asks, d, asks, title, why)
        return {"asks": [f"{a.key}: {({'max': 'at most', 'min': 'at least', 'is': 'given'})[a.sense]} {a.wanted:g} {a.unit}" + (" (assumed)" if a.assumed else "") for a in i.asks], "title": i.title,
                "next": "write the program: write_program('design.py', ...). Every ask that is not a given condition needs a check with answers='<key>'."}

    # ------------------------------------------------------------ the program
    def read_program(self, path: str = "", start_line: int = 1, max_lines: int = 400, design: str | None = None) -> dict:
        prog = self._open(self._design(design)).program
        if not path:
            return {"files": {k: len(v.splitlines()) for k, v in prog.items()}, "note": "" if prog else "no program yet"}
        if path not in prog:
            raise ToolError(f"there is no '{path}'. Files: {', '.join(prog) or 'none'}")
        lines = prog[path].splitlines()
        a = max(1, start_line)
        return {"path": path, "lines": len(lines), "text": "\n".join(f"{n:4d}  {s}" for n, s in enumerate(lines[a - 1:a - 1 + min(max_lines, 900)], a))}

    def write_program(self, path: str, text: str, design: str | None = None) -> dict:
        d = self._design(design)
        prog = {**self._open(d).program, path: text if text.endswith("\n") else text + "\n"}
        self._keep(d, program=prog)
        return {"saved": path, "lines": len(text.splitlines())} | self._try(d)

    def edit_program(self, path: str, old: str, new: str, all: bool = False, design: str | None = None) -> dict:
        d = self._design(design)
        prog = dict(self._open(d).program)
        if path not in prog:
            raise ToolError(f"there is no '{path}'. Files: {', '.join(prog) or 'none'}")
        n = prog[path].count(old) if old else 0
        if n == 0:
            near = difflib.get_close_matches(old.strip().splitlines()[0] if old.strip() else "", [x.strip() for x in prog[path].splitlines()], n=2, cutoff=0.5)
            raise ToolError("that text is not in the file; it has to match exactly" + (f". Close: {near}" if near else ""))
        if n > 1 and not all:
            raise ToolError(f"that text is there {n} times: give more of its surroundings, or all=true")
        prog[path] = prog[path].replace(old, new)
        self._keep(d, program=prog)
        return {"changed": path, "places": n} | self._try(d)

    def delete_program_file(self, path: str, design: str | None = None) -> dict:
        d = self._design(design)
        prog = dict(self._open(d).program)
        if prog.pop(path, None) is None:
            raise ToolError(f"there is no '{path}'")
        self._keep(d, program=prog)
        return {"deleted": path}

    def set_params(self, values: dict[str, Any], design: str | None = None) -> dict:
        """Set params without touching the program; None takes the program's own value again."""
        d = self._design(design)
        i = self._open(d)
        new = {**i.params, **{normalise_key(k): v for k, v in values.items()}}
        self._keep(d, params={k: v for k, v in new.items() if v is not None})
        return {"params_set": self._open(d).params} | self._try(d)

    # ------------------------------------------------------------ trying it
    def _try(self, d: str) -> dict:
        """Run the quick part after every change, so that a mistake shows at once."""
        try:
            return {"quick": self._quick(d)}
        except ToolError as e:
            return {"quick": {"error": str(e)}}

    def _quick(self, d: str) -> dict:
        i = effective_intent(self._open(d))
        try:
            doc, said = P.run(i, "quick")
        except P.ProgramError as e:
            raise ToolError(tidy(e)) from None
        except sandbox.SandboxError as e:
            raise ToolError(f"the program cannot run here: {e}") from None
        r = doc["record"]
        rows = {}
        for k, c in r["checks"].items():
            sign = {"max": "<=", "min": ">="}.get(c["sense"], "")
            rows[k] = f"{c['status'].upper()}  {_f(c['value'])} {sign} {_f(c['limit'])} {c['unit']}".rstrip() if c["limit"] is not None else c["status"].upper()
        answered = {c["answers"] for c in r["checks"].values()}
        ms = doc["quick_ms"]
        echo = answered_with_itself(r, doc["knock_on"]["moves"])
        out = {"checks": rows, "numbers": {k: f"{_f(n['value'])} {n['unit']}".strip() for k, n in r["nums"].items()}, "params": {k: p["value"] for k, p in r["params"].items()}, "ms_per_run": round(ms, 2)}
        left = [a.key for a in i.asks if a.sense != "is" and a.key not in answered]
        if left:
            out["asks_without_a_quick_check"] = left
        if echo:
            out["answered_with_itself"] = f"{', '.join(echo)}: the check repeats the ask, which proves nothing and fails the build. Work out what the design reaches, or use d.holds('{echo[0]}', 'title')"
        if ms > 40:
            out["slow"] = f"{ms:.0f} ms a run is slow for a search. Import build123d after `if d.quick: return`, and keep loops short."
        if said.strip():
            out["printed"] = said[-1500:]
        return out

    def run_quick(self, design: str | None = None) -> dict:
        return self._quick(self._design(design))

    def try_code(self, code: str, seconds: int = 300, design: str | None = None) -> dict:
        d = self._design(design)
        i = effective_intent(self._open(d))
        if not i.program:
            i = i.model_copy(update={"program": {"design.py": "def design(d):\n    pass\n"}})
        try:
            _, said = P.run(i, "code", code=code, timeout=max(10, min(int(seconds), 1200)))
        except P.ProgramError as e:
            return {"ok": False, "printed": (e.out or str(e))[-6000:]}
        except sandbox.SandboxError as e:
            raise ToolError(str(e)) from None
        return {"ok": True, "printed": said[-9000:] or "(nothing was printed; use print)"}

    def search(self, seconds: int = 60, minimise: str = "", maximise: str = "", ranges: dict[str, list[float]] | None = None, keep_fixed: list[str] | None = None, apply_best: bool = False,
               design: str | None = None) -> dict:
        d = self._design(design)
        i = self._open(d)
        goal = [dict(key=minimise or maximise, sense="min" if minimise else "max", weight=1.0)] if minimise or maximise else []
        fixed = [l.target for l in i.locks if l.target.startswith("param:")] + [normalise_key(k) for k in keep_fixed or []]
        eff = effective_intent(i)
        pinned = [l.target for l in i.locks]
        eff = eff.model_copy(update={"params": {k: v for k, v in eff.params.items() if k in fixed or k in pinned}})         # the search starts from the program's own values, not from the last search
        try:
            doc, _ = P.run(eff, "search", seconds=max(5, min(int(seconds), 900)), goal=goal, ranges=ranges or {}, fixed=fixed, timeout=max(60, seconds * 2 + 60),
                           log=lambda s: self.store.emit({"type": "log", "design": d, "stage": "search", "text": s}))
        except P.ProgramError as e:
            raise ToolError(tidy(e)) from None
        self.searched += int(doc.get("tried") or 0)
        self.store.emit({"type": "search", "design": d, "tried": doc.get("tried"), "passed": doc.get("passed"), "seconds": doc.get("seconds")})
        out = {k: doc[k] for k in ("tried", "passed", "broken", "seconds", "axes", "stopped_by", "stops_the_best", "at_the_end_of_its_range", "note") if doc.get(k)}
        out["best"] = [{"set": {k: _r(v) for k, v in b["set"].items()}, "missing": _r(b["missing"]), "goal": _r(b["goal"]), "fails": b["fails"], **({"error": b["error"]} if b.get("error") else {})} for b in doc["best"][:4]]
        if doc["best"] and doc["best"][0].get("values"):
            out["best_values"] = {k: _r(v) for k, v in doc["best"][0]["values"].items()}
        if apply_best and doc["best"] and not doc["best"][0].get("error") and doc["best"][0]["set"]:
            self._keep(d, params={**i.params, **{f"param:{k}": v for k, v in doc["best"][0]["set"].items()}})
            out["applied"] = "the best set is on the bench: build to confirm it"
        return out

    # ------------------------------------------------------------ building a draft
    def build_draft(self, what: str, by: str = "agent", design: str | None = None) -> dict:
        """Full build of a draft, written into the list of attempts."""
        d = self._design(design)
        st = self.store
        i = st.load_intent(d)
        if not i.asks:
            raise ToolError("set_asks first: without asks there is nothing to hold the design against")
        if not i.program:
            raise ToolError("there is no program yet: write_program('design.py', ...)")
        t0 = time.time()
        try:
            rec = st.build(d, "head", job=self.scope.run)
        except StoreError as e:
            raise ToolError(str(e)) from None
        m = st.manifest(d, rec["id"]) or {}
        ok = bool(rec["build"].get("ok"))
        checks = m.get("checks", []) if ok else []
        bad = sorted((c for c in checks if c["status"] == "fail"), key=lambda c: c.get("margin") if c.get("margin") is not None else -1)
        score = sum(min(-(c.get("margin") if c.get("margin") is not None else -1.0), 1e3) for c in bad) if ok else None
        before = st.attempts(d)
        st.save_program(d, i.program)
        a = st.add_attempt(d, what=clean_text(what, 400), program=program_id(i.program), params=i.params, fails=[c["id"] for c in bad] if ok else ["build"], score=score,
                           limits={c["id"]: c["limit"] for c in checks if c.get("limit") is not None}, at_least=[c["id"] for c in checks if c["sense"] == "min" and c.get("limit") is not None], asks={a.key: a.wanted for a in i.asks}, variants_tried=self.searched, seconds=round(time.time() - t0, 1), by=by)
        self.searched = 0
        out: dict[str, Any] = {"attempt": a["n"], "seconds": a["seconds"]}
        if not ok:
            return out | {"built": False, "error": rec["build"].get("error", "")}
        out |= {"built": True, "failing": [_check(c) for c in bad], "warnings": [_check(c) for c in checks if c["status"] == "warn"], "unknown": [_check(c) for c in checks if c["status"] == "unknown"],
                "passing": sum(c["status"] == "pass" for c in checks), "metrics": _r(m.get("metrics", {}))}
        runs = read_json(st.vdir(d, rec["id"]) / "runs.json", []) or []
        said = [f"{r['id']}: {w}" for r in runs for w in r["warnings"]]
        if said:
            out["tools_warn"] = said[:12]
        moved = moved_limits(before, a)
        if moved:
            out["limits_that_moved"] = moved
        res = read_json(st.vdir(d, rec["id"]) / "result.json") or {}
        if res.get("said"):
            out["printed"] = res["said"][-1200:]
        return out

    # ------------------------------------------------------------ looking
    def look(self, view: str = "sheet", variant: str | None = None, design: str | None = None) -> bytes:
        """A picture of the last build: PNG bytes."""
        d = self._design(design)
        vid = self._wrap(self.store.resolve, d, variant or self.scope.variant)
        folder = self.store.vdir(d, vid)
        from ..kit import look as L
        if not (folder / "assembly.glb").exists():
            raise ToolError("there is nothing to look at: build a design that draws parts first")
        if view == "sheet":
            return L.sheet(folder / "views")
        import io

        from PIL import Image
        if view in L.VIEWS or view == "apart":
            f = folder / "views" / f"{view}.png"
            if f.exists():
                return f.read_bytes()
        items = L.load_glb(folder / "assembly.glb")
        names = {n.split(".")[0] for n, *_ in items}
        want = {f"part:{x.strip().removeprefix('part:')}" for x in view.split(",")}
        if not want <= names:
            raise ToolError(f"view is 'sheet', one of {', '.join([*L.VIEWS, 'apart'])}, or parts by key: {', '.join(sorted(n[5:] for n in names))}")
        b = io.BytesIO()
        Image.fromarray(L.render(items, *L.VIEWS["iso"], size=(900, 700), only=want)).save(b, "PNG", optimize=True)
        return b.getvalue()

    # ------------------------------------------------------------ the toolbox
    def list_tools(self) -> dict:
        from ..tools import broken, builtin
        rows = [{"id": t.id, "for": t.title, "field": t.field, "engine": t.engine, "fast": t.fast, "installed": bool(t.installed())} for t in builtin().values()]
        w = workshop()
        return {"tools": rows, "call": "d.tools.<id>(...) in the program, tools.<id>(...) in try_code; tool_help(id) is the manual", **({"broken": broken()} if broken() else {}),
                "workshop": {k: w[k] for k in ("printer", "tools", "not_here", "money")}, "python": "numpy, scipy, build123d, trimesh, shapely, sympy, control, mujoco, networkx are there too",
                "missing_one": "write an adapter in tools/<id>.py of the program (tool_help('adapter') shows how)"}

    def tool_help(self, id: str) -> str:
        from ..tools import builtin
        if id in ("kit", "design"):
            return (Path(__file__).resolve().parents[2] / "docs" / "DESIGNS.md").read_text()
        if id == "adapter":
            return (Path(__file__).resolve().parents[1] / "tools" / "frame.py").read_text()
        if id == "materials":
            from ..kit import materials
            return "\n".join(f"{k}: " + ", ".join(f"{a}={b}" for a, b in m.items() if a in ("density", "E_mpa", "yield_mpa", "yield_xy_mpa", "tensile_mpa", "k_w_mk", "t_max_c", "price_gbp_kg")) for k, m in materials.all().items())
        t = builtin().get(id)
        if not t:
            raise ToolError(f"there is no tool '{id}'. There is {', '.join(builtin())}, and 'kit' (how to write a design), 'materials', 'adapter'")
        return t.manual() + (f"\n\nInstalled: {t.engine} {t.installed()}" if t.installed() else f"\n\nNOT INSTALLED here. The engineer can install it: {t.install}")

    # ------------------------------------------------------------ the ways to stop early
    def claim_impossible(self, asks: list[str], argument: str, design: str | None = None) -> dict:
        """The reviewer gets this claim and tries to refute it."""
        d = self._design(design)
        known = [a.key for a in self._open(d).asks]
        if not asks or any(a not in known for a in asks):
            raise ToolError(f"name the asks that cannot hold together: {', '.join(known)}")
        if len(self.store.attempts(d)) < 3:
            raise ToolError("three full builds and a search come first. Until then try another way of doing it")
        if len(argument.strip()) < 80:
            raise ToolError("the argument has to show it with numbers: which law, which values, how far off")
        write_json(self.store.dpath(d) / "claim.json", {"ts": now(), "attempt": len(self.store.attempts(d)), "asks": asks, "argument": clean_text(argument, 3000)})
        return {"noted": True, "next": "end your turn now. A reviewer tries to refute this. If they can, you go on"}

    def decline(self, reason: str, design: str | None = None) -> dict:
        d = self._design(design)
        if len(reason.strip()) < 20:
            raise ToolError("say why in a sentence or two")
        write_json(self.store.dpath(d) / "declined.json", {"ts": now(), "reason": clean_text(reason, 1200)})
        return {"noted": True, "next": "end your turn now"}

    # ------------------------------------------------------------ the reviewer
    def report_findings(self, findings: list[dict], verdict: str, claim_holds: bool | None = None, design: str | None = None) -> dict:
        d = self._design(design)
        rows = []
        for f in findings[:12]:
            sev = f.get("severity", "serious")
            if sev not in ("blocker", "serious", "minor"):
                raise ToolError("severity is blocker, serious or minor")
            rows.append({"severity": sev, "what": clean_text(str(f.get("what", "")), 500), "evidence": clean_text(str(f.get("evidence", "")), 900), "entity": str(f.get("entity", ""))[:100]})
        p = self.store.dpath(d) / "reviews.json"
        log = read_json(p, []) or []
        log.append({"ts": now(), "attempt": len(self.store.attempts(d)), "verdict": clean_text(verdict, 900), "claim_holds": claim_holds, "findings": rows})
        write_json(p, log)
        write_json(self.store.build_dir / d / "reviews.json", log)
        return {"noted": len(rows)}


def moved_limits(before: list[dict], a: dict) -> list[str]:
    """Checks whose limit is easier than in the build before, or that are gone. Sometimes right (another material), always worth a reason."""
    old = next((x for x in reversed(before) if x["fails"] != ["build"]), None)
    if old is None or a["fails"] == ["build"]:
        return []
    out = []
    for k, v in old["limits"].items():
        w = a["limits"].get(k)
        if w is None:
            out.append(f"{k} is gone (its limit was {v:g})")
        elif (v - w if k in a.get("at_least", ()) else w - v) > 1e-6 * max(abs(v), 1e-9):
            out.append(f"{k}: limit {v:g} is now {w:g}, which is easier")
    return out


def _f(x) -> str:
    return "?" if x is None else f"{x:.4g}"


def _r(x, n: int = 4):
    if isinstance(x, bool) or x is None:
        return x
    if isinstance(x, float):
        return float(f"{x:.{n}g}")
    if isinstance(x, dict):
        return {k: _r(v, n) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_r(v, n) for v in x]
    return x


def _check(c: dict) -> str:
    s = f"{c['id'].removeprefix('check:')}: {c['title']}"
    if c.get("limit") is not None:
        s += f", {_f(c.get('value'))} {c['unit']} where {'at most' if c['sense'] == 'max' else 'at least'} {_f(c['limit'])} is allowed"
    return s + (f". {c['method'][:260]}" if c.get("method") else "")
