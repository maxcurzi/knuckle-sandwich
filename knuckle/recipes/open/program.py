"""Runs a design program in the sandbox and reads back what it wrote. The only place where the outside of the sandbox meets the inside."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable

from knuckle import engine, sandbox
from knuckle.schema import DesignIntent

QUICK_S = float(os.environ.get("KNUCKLE_QUICK_S", 120))
FULL_S = float(os.environ.get("KNUCKLE_FULL_S", 2400))


class ProgramError(RuntimeError):
    """The design program stopped. `trouble` has the kind of error, the message and the lines of the program that led to it."""

    def __init__(self, trouble: dict, out: str = ""):
        self.trouble, self.out = trouble, out
        where = "\n".join("  " + w for w in trouble.get("where") or [])
        super().__init__(f"{trouble['kind']}: {trouble['message']}" + (f"\n{where}" if where else "") + (f"\n  in {trouble['inside']}" if trouble.get("inside") and not where else ""))


def settings(intent: DesignIntent) -> dict[str, Any]:
    """What the design sets from outside: param overrides and the locks that pin a value."""
    out = {k: v for k, v in intent.params.items()}
    out.update({l.target: l.value for l in intent.locks if l.value is not None and l.target.startswith("param:")})
    return out


def run(intent: DesignIntent, mode: str, out: Path | None = None, *, log: Callable[[str], None] = lambda s: None, timeout: float | None = None,
        cancel: threading.Event | None = None, **more) -> tuple[dict, str]:
    """-> (what the program wrote, what it printed). Raises ProgramError. Files land in `out`."""
    if not intent.program:
        raise ProgramError(dict(kind="NoProgram", message="this design has no program yet: write program/design.py (docs/DESIGNS.md)"))
    work = Path(tempfile.mkdtemp(prefix="knuckle-program-", dir=os.environ.get("TMPDIR") or None))
    own = out is None
    out = Path(out) if out else work / "out"
    try:
        src = work / "program"
        for name, text in intent.program.items():
            p = src / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        out.mkdir(parents=True, exist_ok=True)
        cache = engine.CACHE.parent / "tools" / intent.name                                  # one per design: a program can only spoil its own answers
        cache.mkdir(parents=True, exist_ok=True)
        about = dict(name=intent.name, title=intent.title, brief=intent.brief, asks=[a.model_dump() for a in intent.asks])
        job = dict(mode=mode, intent=about, set=settings(intent), program="/design", out="/out", cache="/cache", **more)
        (work / "job.json").write_text(json.dumps(job))
        talk = []

        def line(s: str):
            if s.startswith("@log "):
                log(s[5:])
            else:
                talk.append(s)
                if len(talk) > 400:
                    talk.pop(0)
        limit = timeout or (QUICK_S if mode in ("quick", "code") else FULL_S)
        python = shutil.which("python", path=str(Path(os.sys.executable).parent)) or os.sys.executable
        r = sandbox.run([python, "-m", "knuckle.kit.run", "/job.json"], ro={src: "/design", work / "job.json": "/job.json"}, rw={out: "/out", cache: "/cache"}, timeout=limit, on_line=line, cancel=cancel)
        said = "\n".join(talk)
        if r.cancelled:
            raise ProgramError(dict(kind="Stopped", message="stopped"))
        if r.timed_out:
            raise ProgramError(dict(kind="TooSlow", message=f"the program did not finish within {limit:.0f} s" + (" (the quick part has to take milliseconds: put slow work after `if d.quick: return`)" if mode == "quick" else "")), said)
        err = out / "error.json"
        if err.is_file():
            t = json.loads(err.read_text())
            err.unlink()
            raise ProgramError(t, said)
        res = out / "result.json"
        if not res.is_file():
            raise ProgramError(dict(kind="Crashed", message=f"the program ended with code {r.code} and wrote nothing. The end of what it printed: {said[-800:]}"), said)
        doc = json.loads(res.read_text())
        for p in out.rglob("*"):                                                              # nothing in the results may point outside them
            if p.is_symlink():
                p.unlink()
        return doc, said
    finally:
        shutil.rmtree(work, ignore_errors=True) if own or out.parent != work else None
        shutil.rmtree(work, ignore_errors=True)
