"""d.tools: calls a tool of the toolbox, keeps the answer so that the same question is free the next time, and writes down the evidence."""
from __future__ import annotations

import hashlib
import inspect
import io
import json
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from .design import DesignError, dumps


_MEMO: dict[str, "Answer"] = {}
_IDENTITY: dict[int, tuple[str, str, str]] = {}


class Answer(dict):
    """What a tool said. Reads as a dict or with dots: r["max_mpa"] or r.max_mpa. r.path("mesh.vtu") is one of its files."""
    folder: Path

    def __getattr__(self, k):
        try:
            return self[k]
        except KeyError:
            raise AttributeError(f"the tool returned no '{k}'. It returned: {', '.join(self)}") from None

    def path(self, name: str) -> Path:
        return self.folder / (self.get("files") or {}).get(name, name)


def fingerprint(x: Any) -> Any:
    """Something JSON can hold that is the same whenever the argument means the same."""
    if x is None or isinstance(x, (str, bool, int)):
        return x
    if isinstance(x, float):
        return float(f"{x:.10g}")
    if isinstance(x, dict):
        return {str(k): fingerprint(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, set)):
        return [fingerprint(v) for v in x]
    if isinstance(x, Path):
        return {"file": hashlib.sha256(x.read_bytes()).hexdigest()} if x.is_file() else str(x)
    if hasattr(x, "tolist"):
        return fingerprint(x.tolist())
    if hasattr(x, "wrapped"):
        from build123d.topology.shape_core import BRepTools
        b = io.BytesIO()
        s = x.copy() if hasattr(x, "copy") else x
        BRepTools.Clean_s(s.wrapped)
        BRepTools.Write_s(s.wrapped, b)
        return {"shape": hashlib.sha256(b.getvalue()).hexdigest()}
    if hasattr(x, "vertices") and hasattr(x, "faces"):
        return {"mesh": hashlib.sha256(x.vertices.tobytes() + x.faces.tobytes()).hexdigest()}
    raise DesignError(f"a tool cannot take a {type(x).__name__}")


def short(x: Any, depth: int = 0) -> Any:
    """The argument or answer in a few words, for the evidence."""
    if isinstance(x, float):
        return float(f"{x:.5g}")
    if isinstance(x, str):
        return x if len(x) <= 300 else x[:300] + "…"
    if x is None or isinstance(x, (bool, int)):
        return x
    if hasattr(x, "wrapped"):
        b = x.bounding_box().size
        return f"solid, {b.X:.4g} x {b.Y:.4g} x {b.Z:.4g} mm"
    if isinstance(x, dict):
        return {str(k): short(v, depth + 1) for k, v in list(x.items())[:24]} if depth < 3 else f"{len(x)} entries"
    if hasattr(x, "tolist"):
        x = x.tolist()
    if isinstance(x, (list, tuple)):
        return [short(v, depth + 1) for v in x[:12]] + ([f"… {len(x)} in all"] if len(x) > 12 else []) if depth < 3 else f"{len(x)} entries"
    return short(str(x))


class Bench:
    def __init__(self, design, cache: Path | None, program: Path | None):
        self._d, self._cache, self._program = design, cache, program
        self._tools, self.runs = None, []

    def _all(self):
        if self._tools is None:
            from ..tools import of_design
            self._tools = of_design(self._program)
        return self._tools

    def __dir__(self):
        return list(self._all())

    def __getattr__(self, name: str):
        if name.startswith("_"):
            raise AttributeError(name)
        tools = self._all()
        if name not in tools:
            raise DesignError(f"there is no tool '{name}'. There is {', '.join(sorted(tools))}. A design can bring its own in tools/{name}.py")
        t = tools[name]

        def call(*a, title: str = "", uses=(), **k) -> Answer:
            return self._call(t, a, k, title, uses)
        call.__doc__ = t.manual()
        return call

    def _call(self, t, a, k, title, uses) -> Answer:
        from ..tools import ToolProblem
        d = self._d
        if d.quick and not t.fast:
            raise DesignError(f"the tool '{t.id}' takes too long for the quick part: call it after `if d.quick: return`")
        try:
            bound = inspect.signature(t.call).bind(Path("."), *a, **k)
        except TypeError as e:
            raise DesignError(f"wrong call of d.tools.{t.id}: {e}. It is called like this: {t.manual().splitlines()[0]}") from None
        args = {n: v for i, (n, v) in enumerate(bound.arguments.items()) if i}
        key = hashlib.sha256(json.dumps([*self._identity(t), fingerprint(args)], sort_keys=True).encode()).hexdigest()[:20]
        if key in _MEMO:
            return _MEMO[key]
        if d.quick:                                                                          # thousands of times a minute: no folder, no evidence
            if not t.installed():
                raise ToolProblem(f"the tool '{t.id}' needs {t.engine}, which is not installed. {t.install}")
            tmp = Path(tempfile.mkdtemp(prefix=f"{t.id}-"))
            try:
                ans = Answer(json.loads(dumps(t.call(tmp, *a, **k))))
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            ans.folder = tmp
            if len(_MEMO) > 20_000:
                _MEMO.clear()
            _MEMO[key] = ans
            return ans
        t0 = time.time()
        folder = (self._cache or d.out / ".tools") / t.id / key
        cached = (folder / "answer.json").exists()
        if not cached:
            if not t.installed():
                raise ToolProblem(f"the tool '{t.id}' needs {t.engine}, which is not installed. {t.install}")
            tmp = folder.with_name(f".{key}.tmp")
            shutil.rmtree(tmp, ignore_errors=True)
            tmp.mkdir(parents=True)
            if not d.quick:
                d.log(f"{t.id}: {title or t.title} ({t.engine})")
            out = t.call(tmp, *a, **k)
            if not isinstance(out, dict):
                raise ToolProblem(f"the tool '{t.id}' returned a {type(out).__name__} instead of a dict")
            out["files"] = {n: str(Path(p).relative_to(tmp)) if Path(p).is_absolute() else str(p) for n, p in (out.get("files") or {}).items()}
            (tmp / "answer.json").write_text(dumps({"seconds": round(time.time() - t0, 3), "answer": out}))
            shutil.rmtree(folder, ignore_errors=True)
            tmp.rename(folder)
        doc = json.loads((folder / "answer.json").read_text())
        ans = Answer(doc["answer"])
        ans.folder = folder
        n = f"{t.id}-{sum(r['tool'] == t.id for r in self.runs) + 1}"
        keep = {}
        for name, rel in (ans.get("files") or {}).items():
            if (folder / rel).is_file() and (folder / rel).stat().st_size < 8_000_000:
                dst = d.out / "evidence" / n / re.sub(r"[^A-Za-z0-9_.\-]", "_", name)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(folder / rel, dst)
                keep[name] = str(dst.relative_to(d.out))
        self.runs.append(dict(id=f"run:{n}", tool=t.id, engine=f"{t.engine} {t.installed()}".strip(), title=title or t.title, seconds=doc["seconds"], cached=cached, inputs=short(args),
                              outputs=short({x: y for x, y in ans.items() if x not in ("files", "warnings")}), warnings=[str(w) for w in ans.get("warnings") or []], files=keep,
                              entities=[d._ref(u) for u in uses]))
        if not cached:
            d.log(f"{t.id}: done in {doc['seconds']:.1f} s")
        return ans

    @staticmethod
    def _identity(t) -> tuple[str, str, str]:
        """Tool, its source and the version behind it: a new version asks again."""
        if id(t) not in _IDENTITY:
            _IDENTITY[id(t)] = (t.id, hashlib.sha256(Path(inspect.getsourcefile(t.call)).read_bytes()).hexdigest(), t.installed())
        return _IDENTITY[id(t)]
