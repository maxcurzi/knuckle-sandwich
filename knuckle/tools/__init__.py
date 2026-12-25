"""The toolbox: other people's engineering programs, each behind the same small plug.

A tool is one file in this folder (or in a design's own `tools/` folder) that defines `TOOL = Tool(...)`. It says what it is for, how to call it, which program does the work,
how to install that program, and the textbook cases it has to get right. `knuckle tools` lists them, `knuckle tools check` runs the cases.

A tool gets an empty folder to work in and plain arguments, and returns a dict: numbers first, `files` for anything worth keeping, `warnings` for what a careful engineer would add.
"""
from __future__ import annotations

import functools
import importlib
import importlib.util
import inspect
import pkgutil
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable


class ToolProblem(RuntimeError):
    """The tool could not answer. The message says why, in words that help whoever called it."""


@dataclass
class Case:
    """A problem with a known answer."""
    what: str
    got: float
    want: float
    tol: float                             # as a fraction of `want`
    source: str                            # the textbook, formula or standard the answer comes from
    unit: str = ""

    @property
    def ok(self) -> bool:
        return abs(self.got - self.want) <= self.tol * max(abs(self.want), 1e-12)


_VERSIONS: dict[str, str] = {}


@dataclass
class Tool:
    id: str                                # "stress": what the program calls, d.tools.stress(...)
    title: str                             # "Stress and stiffness of solid parts"
    field: str                             # one of the domains of a check
    call: Callable[..., dict]              # call(work: Path, ...) -> dict. Its docstring is the manual the agent reads
    engine: str                            # "gmsh + CalculiX"
    licence: str
    url: str
    version: Callable[[], str]             # "" when the program is not installed
    install: str                           # one line for the person
    example: str                           # a call that runs
    cases: Callable[[Callable[..., dict]], list[Case]]   # gets `call` with the folder taken care of
    fast: bool = False                     # milliseconds: allowed in the quick part of a design program
    limits: str = ""                       # what it leaves out, in one or two sentences

    def installed(self) -> str:
        if self.id not in _VERSIONS:
            try:
                _VERSIONS[self.id] = self.version() or ""
            except Exception:
                _VERSIONS[self.id] = ""
        return _VERSIONS[self.id]

    def manual(self) -> str:
        sig = str(inspect.signature(self.call))
        sig = re.sub(r"^\(work[^,)]*,?\s*", "(", sig)
        doc = inspect.cleandoc(self.call.__doc__ or "")
        return f"d.tools.{self.id}{sig}\n\n{doc}\n\nExample:\n{inspect.cleandoc(self.example)}" + (f"\n\nWhat it leaves out: {self.limits}" if self.limits else "")


def _load(path: Path, name: str) -> Tool:
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    t = getattr(mod, "TOOL", None)
    if not isinstance(t, Tool):
        raise ToolProblem(f"{path.name} does not define TOOL = Tool(...)")
    return t


@functools.lru_cache(1)
def builtin() -> dict[str, Tool]:
    """Every tool of KnuckleSandwich by id. One whose own import fails is left out and named in `broken()`."""
    out, bad = {}, {}
    for m in sorted(pkgutil.iter_modules(__path__), key=lambda m: m.name):
        if m.name.startswith("_"):
            continue
        try:
            t = importlib.import_module(f"{__name__}.{m.name}").TOOL
            out[t.id] = t
        except Exception as e:
            bad[m.name] = f"{type(e).__name__}: {e}"
    _broken.clear(); _broken.update(bad)
    return out


_broken: dict[str, str] = {}


def broken() -> dict[str, str]:
    builtin()
    return dict(_broken)


def of_design(program: Path | None) -> dict[str, Tool]:
    """The tools of a design: every built-in one, and the adapters in its own tools/ folder, which win."""
    out = dict(builtin())
    if program and (Path(program) / "tools").is_dir():
        for f in sorted((Path(program) / "tools").glob("*.py")):
            if not f.name.startswith("_"):
                t = _load(f, f"design_tool_{f.stem}")
                out[t.id] = t
    return out


def check(t: Tool) -> dict:
    """Run the known cases of a tool in a throwaway folder."""
    v = t.installed()
    if not v:
        return {"id": t.id, "ok": False, "version": "", "error": f"not installed. {t.install}", "cases": [], "seconds": 0}
    t0, n = time.time(), 0
    with tempfile.TemporaryDirectory(prefix=f"check-{t.id}-") as tmp:
        def call(*a, **k):
            nonlocal n
            n += 1
            w = Path(tmp) / f"{n:02d}"
            w.mkdir()
            return t.call(w, *a, **k)
        try:
            cases, err = t.cases(call), ""
        except Exception as e:
            cases, err = [], f"{type(e).__name__}: {e}"
    return {"id": t.id, "ok": bool(cases) and all(c.ok for c in cases), "version": v, "error": err, "seconds": round(time.time() - t0, 1),
            "cases": [dict(what=c.what, got=c.got, want=c.want, tol=c.tol, unit=c.unit, source=c.source, ok=c.ok) for c in cases]}


# ------------------------------------------------------------------ helpers for adapters
def command(name: str, *names: str) -> str:
    """Path of an installed program, by the first of several names that exists; "" if none does."""
    return next((p for p in (shutil.which(n) for n in (name, *names)) if p), "")


def run(cmd: list[str], work: Path, timeout: float = 900, stdin: str | None = None, env: dict | None = None, ok_codes=(0,)) -> str:
    """Run an installed program in `work` and return what it printed. A failure becomes a ToolProblem with the end of its output."""
    import os
    try:
        r = subprocess.run([str(c) for c in cmd], cwd=work, input=stdin, text=True, errors="replace", stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout, env={**os.environ, **(env or {})})
    except FileNotFoundError:
        raise ToolProblem(f"{cmd[0]} is not installed") from None
    except subprocess.TimeoutExpired as e:
        raise ToolProblem(f"{Path(str(cmd[0])).name} did not finish in {timeout:.0f} s. {str(e.stdout or '')[-300:]}") from None
    if ok_codes is not None and r.returncode not in ok_codes:
        raise ToolProblem(f"{Path(str(cmd[0])).name} stopped with code {r.returncode}: {r.stdout[-900:].strip()}")
    return r.stdout


def first_version(cmd: list[str], pattern: str = r"(\d+(?:\.\d+)+)") -> str:
    """The version a program prints, or ""."""
    if not shutil.which(cmd[0]):
        return ""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=20, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    m = re.search(pattern, r.stdout + r.stderr)
    return m.group(1) if m else "installed"


def package_version(name: str) -> str:
    import importlib.metadata as md
    try:
        return md.version(name)
    except md.PackageNotFoundError:
        return ""


def step_file(shape: Any, path: Path) -> Path:
    """Write a build123d shape as STEP (mm), or pass an existing file through."""
    if isinstance(shape, (str, Path)):
        return Path(shape)
    from build123d import export_step
    export_step(shape, str(path))
    return path
