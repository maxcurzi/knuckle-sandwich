"""Everything that persists about a design, as readable files, with safe concurrent writes.

designs/<name>/
    design.toml          the accepted intent (recipe, requirements or asks, params, locks): the HEAD
    program/             recipe `open`: the files of the design program, design.py first. Part of the HEAD: edit them and build
    programs/<sha>.json  every program a variant was made with, {path: text}
    state.json           {"draft": bool}   a draft has a brief but no accepted build yet
    variants/<id>.json   parent + changes + rationale + build record. <id> is derived from the CONTENT of the
                         resolved intent, so the same change set always gives the same variant (and build folder)
    threads.json         comments (list of schema.Thread)
    studies/<id>.json    parameter sweeps
    decisions.json       log of what the engineer decided (accept, reject, lock, unlock, requirement edits)
    agent_sessions.json  thread id -> claude session id (resume)
build/                   (static data the studio reads) index.json, <design>/<variant>/..., <design>/threads.json, <design>/studies/
.cache/run/events.jsonl  event log shared by CLI, server and MCP subprocesses (server relays it as SSE)

Several processes write here (CLI, server, one MCP subprocess per agent run), so every write is
write-temp-then-rename, read-modify-write happens under an advisory file lock, and there is one global
build lock so only one build runs at a time on this machine.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import threading
import time
import tomllib
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import engine, recipes
from .schema import REQUIREMENTS, Ask, Attempt, Check, DesignIntent, Lock, Manifest, Message, StageRecord, Thread

ROOT = engine.ROOT
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
VID_RE = re.compile(r"^[a-z0-9]{4,16}$")
KEY_RE = re.compile(r"^(req|param):[A-Za-z0-9_.\-]{1,80}$")
EID_RE = re.compile(r"^[a-z]{2,12}:[A-Za-z0-9_.\-/]{1,100}$")
TID_RE = re.compile(r"^t[0-9a-f]{6,12}$")
STUDY_RE = re.compile(r"^s[0-9a-f]{6,12}$")
FILE_RE = re.compile(r"^(?!.*\.\.)[A-Za-z0-9_][A-Za-z0-9_\-./]{0,120}$")
PROGRAM_FILES, PROGRAM_BYTES = 60, 600_000        # what a design program may weigh, all files together


class StoreError(Exception):
    """A request that cannot be done; the message is meant for the person or the agent reading it."""

    def __init__(self, msg: str, code: int = 400):
        super().__init__(msg)
        self.code = code


class Cancelled(Exception):
    pass


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:6]}")
    tmp.write_text(text)
    os.replace(tmp, path)


def write_json(path: Path, obj: Any) -> None:
    atomic_write(path, json.dumps(obj, indent=1, ensure_ascii=False, default=str) + "\n")


def read_json(path: Path, default=None):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return default


# ------------------------------------------------------------------ minimal TOML writer (tomllib only reads)
def _tv(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if v != v or v in (float("inf"), float("-inf")):
            raise ValueError("TOML cannot hold nan or inf")
        return repr(v)
    if isinstance(v, str):
        return json.dumps("".join(c for c in v if c >= " " or c in "\n\t"), ensure_ascii=True)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_tv(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{" + ", ".join(f"{_tk(k)} = {_tv(x)}" for k, x in v.items()) + "}"
    raise TypeError(f"cannot write {type(v).__name__} to TOML")


def _tk(k: str) -> str:
    return k if re.fullmatch(r"[A-Za-z0-9_-]+", k) else json.dumps(k)


def toml_dumps(d: dict) -> str:
    out = []
    for k, v in d.items():
        if not isinstance(v, dict) and not (isinstance(v, list) and v and all(isinstance(x, dict) for x in v)):
            out.append(f"{_tk(k)} = {_tv(v)}")
    for k, v in d.items():
        if isinstance(v, dict):
            out.append(f"\n[{_tk(k)}]")
            out += [f"{_tk(a)} = {_tv(b)}" for a, b in v.items()]
        elif isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
            for item in v:
                out.append(f"\n[[{_tk(k)}]]")
                out += [f"{_tk(a)} = {_tv(b)}" for a, b in item.items()]
    return "\n".join(out) + "\n"


# ------------------------------------------------------------------ intent helpers
def split_key(key: str) -> tuple[str, str]:
    if not KEY_RE.match(key):
        raise StoreError(f"'{key}' is not a valid key; use 'req:<name>' or 'param:<dotted.name>'")
    kind, _, name = key.partition(":")
    return kind, name


def normalise_key(key: str, intent: DesignIntent | None = None) -> str:
    """Accept 'torque_peak_nm', 'reducer.type', 'req:..' or 'param:..' and return the prefixed form. A bare name is a requirement if the design has one of that name."""
    if ":" in key:
        return key
    return ("req:" if intent is not None and key in intent.requirements.model_dump() else "param:") + key


def program_id(program: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(program, sort_keys=True).encode()).hexdigest()[:12] if program else ""


def check_program(program: dict[str, str]) -> dict[str, str]:
    """The files of a design program, or a StoreError that says what is wrong with them."""
    if len(program) > PROGRAM_FILES or sum(len(t.encode()) for t in program.values()) > PROGRAM_BYTES:
        raise StoreError(f"a design program may have at most {PROGRAM_FILES} files and {PROGRAM_BYTES // 1000} kB in total")
    for f in program:
        if not FILE_RE.match(f) or f.endswith("/") or "//" in f:
            raise StoreError(f"'{f}' is not a valid file name in a design program (relative, letters, digits, . _ - /)")
    return dict(sorted(program.items()))


def snapshot(intent: DesignIntent) -> dict:
    """What a variant keeps of its intent. The program is kept by its id, see Store.save_program."""
    d = {"requirements": intent.requirements.model_dump(), "params": dict(intent.params)}
    if intent.recipe not in REQUIREMENTS:
        d |= {"asks": [a.model_dump() for a in intent.asks], "program": program_id(intent.program)}
    return d


def with_requirements(intent: DesignIntent, values: dict[str, Any], params: dict[str, Any]) -> DesignIntent:
    """The same design with other requirement values and params. For an open design the values go into its asks."""
    d = intent.model_dump()
    d.update(params=params, requirements=values)
    if intent.asks:
        d["asks"] = [{**a.model_dump(), "wanted": values.get(a.key, a.wanted)} for a in intent.asks]
    try:
        return DesignIntent(**d)
    except Exception as e:
        raise StoreError(f"invalid requirement value: {e}") from None


def apply_changes(intent: DesignIntent, changes: dict[str, Any]) -> DesignIntent:
    """A copy of the intent with changes applied. Value None on a param removes the override."""
    req = intent.requirements.model_dump()
    params = dict(intent.params)
    for key, val in changes.items():
        key = normalise_key(key, intent)
        kind, name = split_key(key)
        if kind == "req":
            if name not in req:
                raise StoreError(f"unknown requirement '{name}'. Known: {', '.join(req) or 'none yet'}")
            if val is None:
                raise StoreError(f"requirement '{name}' cannot be removed, only changed")
            req[name] = val
        elif val is None:
            params.pop(key, None)
        else:
            params[key] = val
    return with_requirements(intent, req, params)


def effective_intent(intent: DesignIntent) -> DesignIntent:
    """Locks that pin a value win over the plain value; this is what the engine sees and what ids are hashed from."""
    req = intent.requirements.model_dump()
    params = dict(intent.params)
    for l in intent.locks:
        if l.value is None:
            continue
        kind, _, name = l.target.partition(":")
        if kind == "req" and name in req:
            req[name] = l.value
        elif kind == "param":
            params[l.target] = l.value
    return with_requirements(intent, req, params)


def intent_id(intent: DesignIntent) -> str:
    """Content id of what a design IS (requirements, param overrides and its program). Locks are the engineer's constraints, applied at build
    time through effective_intent and part of the engine's cache key, so adding a lock does not rename the head."""
    d = {"req": intent.requirements.model_dump(), "params": intent.params}
    if intent.program:
        d["program"] = program_id(intent.program)
    return hashlib.sha256(json.dumps(d, sort_keys=True, default=str).encode()).hexdigest()[:8]


def diff_changes(base: DesignIntent, new: DesignIntent) -> dict[str, Any]:
    out: dict[str, Any] = {}
    b, n = base.requirements.model_dump(), new.requirements.model_dump()
    for k in n:
        if k not in b or n[k] != b[k]:
            out[f"req:{k}"] = n[k]
    for k in set(base.params) | set(new.params):
        if base.params.get(k) != new.params.get(k):
            out[k] = new.params.get(k)
    if base.program != new.program:
        out["program"] = program_id(new.program)
    return out


def slugify(text: str, fallback: str = "design") -> str:
    stop = {"a", "an", "the", "for", "that", "i", "can", "and", "to", "of", "with", "it", "my", "in", "on", "is"}
    words = [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in stop][:4]
    s = "-".join(words)[:30].strip("-")
    return s if s and NAME_RE.match(s) else fallback


def clean_text(s: str, limit: int) -> str:
    s = "".join(c for c in str(s) if c >= " " or c in "\n\t")
    return s[:limit].strip()


# ------------------------------------------------------------------ entity graph (upstream / downstream)
class EntityGraph:
    def __init__(self, manifest: dict):
        self.entities: dict[str, dict] = {e["id"]: e for e in manifest.get("entities", [])}
        self.checks: dict[str, dict] = {c["id"]: c for c in manifest.get("checks", [])}
        self.down: dict[str, set[str]] = {}
        for e in self.entities.values():
            for u in e.get("depends_on", []):
                self.down.setdefault(u, set()).add(e["id"])
        for c in self.checks.values():
            for u in c.get("entities", []):
                self.down.setdefault(u, set()).add(c["id"])

    def title(self, eid: str) -> str:
        e = self.entities.get(eid)
        if e:
            return e.get("title", eid)
        c = self.checks.get(eid)
        return c.get("title", eid) if c else eid

    def upstream_of(self, eid: str) -> list[str]:
        e = self.entities.get(eid)
        if e:
            return list(e.get("depends_on", []))
        c = self.checks.get(eid)
        return list(c.get("entities", [])) if c else []

    def walk(self, eid: str, direction: str, depth: int = 3, limit: int = 60) -> list[tuple[str, int]]:
        """Breadth-first closure with distance. direction 'up' or 'down'."""
        seen, order, frontier = {eid}, [], [eid]
        for d in range(1, depth + 1):
            nxt = []
            for x in frontier:
                nbrs = self.upstream_of(x) if direction == "up" else sorted(self.down.get(x, ()))
                for n in nbrs:
                    if n not in seen:
                        seen.add(n)
                        order.append((n, d))
                        nxt.append(n)
                        if len(order) >= limit:
                            return order
            frontier = nxt
        return order

    def upstream_params(self, eid: str) -> set[str]:
        """Every req:/param: entity id that the given entity (transitively) depends on, including itself."""
        out = {eid} if eid.split(":")[0] in ("req", "param") else set()
        for n, _ in self.walk(eid, "up", depth=12, limit=2000):
            if n.split(":")[0] in ("req", "param"):
                out.add(n)
        return out


def lock_violations(intent: DesignIntent, changes: dict[str, Any], manifest: dict | None = None) -> list[str]:
    """Why a change set may not be applied. A lock on req:/param: blocks that key; a lock on any other entity
    blocks every req:/param: it (transitively) depends on. A change that sets the locked value is a no-op, not a violation."""
    msgs = []
    graph = EntityGraph(manifest) if manifest else None
    for lock in intent.locks:
        t = lock.target
        why = f" Reason given: {lock.reason}" if lock.reason else ""
        if t.split(":")[0] in ("req", "param"):
            if t in changes and (lock.value is None or changes[t] != lock.value):
                msgs.append(f"{t} is locked by the engineer{' at ' + repr(lock.value) if lock.value is not None else ''}.{why}")
        elif graph:
            hit = sorted(k for k in graph.upstream_params(t) if k in changes)
            for k in hit:
                msgs.append(f"{k} feeds {t}, which the engineer locked.{why}")
    return msgs


# ------------------------------------------------------------------ the store
class Store:
    def __init__(self, root: Path | str | None = None):
        root = Path(root or os.environ.get("KNUCKLE_HOME") or ROOT)
        self.root = root
        self.designs_dir = root / "designs"
        self.build_dir = root / "build"
        self.run_dir = root / ".cache" / "run"
        self.events_file = self.run_dir / "events.jsonl"
        self._tl = threading.local()
        self._mfcache: dict[Path, tuple[float, dict]] = {}

    # ---- locking
    @contextlib.contextmanager
    def _flock(self, path: Path, shared=False):
        held = getattr(self._tl, "held", None)
        if held is None:
            held = self._tl.held = {}
        if held.get(path):
            held[path] += 1
            try:
                yield
            finally:
                held[path] -= 1
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_SH if shared else fcntl.LOCK_EX)
            held[path] = 1
            try:
                yield
            finally:
                held[path] = 0
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def lock(self, design: str):
        return self._flock(self.designs_dir / design / ".lock")

    # ---- paths / validation
    def dpath(self, design: str) -> Path:
        if not NAME_RE.match(design or ""):
            raise StoreError(f"'{design}' is not a valid design name (lowercase letters, digits, dashes)")
        return self.designs_dir / design

    def need(self, design: str) -> Path:
        p = self.dpath(design)
        if not (p / "design.toml").exists():
            raise StoreError(f"no design called '{design}'", 404)
        return p

    def answers(self, design: str) -> bool:
        """Is this one of our own designs, which the agent can answer for and the pipeline can build?"""
        return (self.dpath(design) / "design.toml").exists()

    def talk(self, design: str) -> Path:
        """The folder that keeps the comments on a design. A design that came in through its own exporter has no design.toml: its
        row in the index and its build folder say that it exists, and it gets a folder here with the first comment."""
        p = self.dpath(design)
        if self.answers(design):
            return p
        try:
            rows = read_json(self.build_dir / "index.json", []) or []
        except ValueError:  # half written: whoever writes it is about to finish
            raise StoreError("the list of designs is being written, try again", 503) from None
        if any(r.get("design") == design and self._exported(r) for r in rows) and (self.build_dir / design).is_dir():
            return p
        raise StoreError(f"no design called '{design}'", 404)

    @staticmethod
    def _exported(row: dict) -> bool:
        """Did an exporter of its own put this design in the index (robots/dentist/studio.py), instead of this store?"""
        return bool(row.get("exported")) or row.get("kind") == "robot"

    def designs(self) -> list[str]:
        if not self.designs_dir.exists():
            return []
        return sorted(p.name for p in self.designs_dir.iterdir() if (p / "design.toml").exists() and NAME_RE.match(p.name))

    def default_design(self) -> str | None:
        names = self.designs()
        if len(names) == 1:
            return names[0]
        if not names:
            return None
        return max(names, key=lambda n: (self.designs_dir / n / "design.toml").stat().st_mtime)

    # ---- events (shared by every process)
    def emit(self, event: dict) -> None:
        event = {"ts": now(), **event}
        self.run_dir.mkdir(parents=True, exist_ok=True)
        line = (json.dumps(event, default=str, ensure_ascii=False) + "\n").encode()
        fd = os.open(self.events_file, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, line)
        finally:
            os.close(fd)

    def events_since(self, offset: int, limit: int = 500) -> tuple[list[tuple[int, dict]], int]:
        """Events after byte offset. Returns ([(end_offset, event)], new_offset)."""
        try:
            size = self.events_file.stat().st_size
        except FileNotFoundError:
            return [], 0
        if offset > size:
            offset = 0  # file was truncated
        out, pos = [], offset
        with open(self.events_file, "rb") as f:
            f.seek(offset)
            while len(out) < limit:
                line = f.readline()
                if not line or not line.endswith(b"\n"):
                    break
                pos += len(line)
                try:
                    out.append((pos, json.loads(line)))
                except ValueError:
                    pass
        return out, pos

    def events_end(self) -> int:
        try:
            return self.events_file.stat().st_size
        except FileNotFoundError:
            return 0

    def trim_events(self, max_bytes: int = 8_000_000) -> None:
        if self.events_end() > max_bytes:
            with contextlib.suppress(OSError):
                self.events_file.write_text("")

    # ---- design intent
    def load_intent(self, design: str) -> DesignIntent:
        p = self.need(design)
        try:
            intent = DesignIntent(**tomllib.loads((p / "design.toml").read_text()))
            recipes.get(intent.recipe)
        except Exception as e:
            raise StoreError(f"designs/{design}/design.toml is not valid: {e}", 500) from None
        folder = p / "program"
        if folder.is_dir():
            files = {f.relative_to(folder).as_posix(): f for f in sorted(folder.rglob("*")) if f.is_file() and not f.is_symlink()
                     and "__pycache__" not in f.parts and not f.name.startswith(".")}
            try:
                intent.program = check_program({k: f.read_text() for k, f in files.items()})
            except UnicodeDecodeError:
                raise StoreError(f"designs/{design}/program holds a file that is not text", 500) from None
        return intent

    # ---- design programs
    def save_program(self, design: str, program: dict[str, str]) -> str:
        """Keep a program under its id, so that every variant can be built again. Returns the id."""
        pid = program_id(check_program(program))
        if pid:
            f = self.dpath(design) / "programs" / f"{pid}.json"
            if not f.exists():
                write_json(f, program)
        return pid

    def program(self, design: str, pid: str) -> dict[str, str]:
        if not pid:
            return {}
        d = read_json(self.dpath(design) / "programs" / f"{pid}.json") if re.fullmatch(r"[0-9a-f]{12}", pid) else None
        if d is None:
            raise StoreError(f"the program {pid} of design '{design}' is not there", 404)
        return d

    def _write_program(self, design: str, program: dict[str, str]) -> None:
        """Make designs/<name>/program/ hold exactly these files. What was there before is in programs/ if a variant used it."""
        folder = self.dpath(design) / "program"
        for f in sorted(folder.rglob("*"), reverse=True) if folder.is_dir() else []:
            if f.is_file() and f.relative_to(folder).as_posix() not in program and not f.name.startswith("."):
                f.unlink()
            elif f.is_dir() and not any(f.iterdir()):
                f.rmdir()
        for name, text in check_program(program).items():
            if not (folder / name).is_file() or (folder / name).read_text() != text:
                atomic_write(folder / name, text)

    def save_intent(self, design: str, intent: DesignIntent) -> None:
        d = intent.model_dump(mode="json", exclude_none=False)
        locks = []
        for l in intent.locks:
            item = {"target": l.target, "reason": l.reason, "by": l.by}
            if l.value is not None:
                item["value"] = l.value
            locks.append(item)
        doc = {"name": intent.name, "title": intent.title, "brief": intent.brief, "recipe": intent.recipe}
        doc |= {"params": d["params"], "asks": d["asks"]} if intent.recipe not in REQUIREMENTS else {"requirements": d["requirements"], "params": d["params"]}
        if locks:
            doc["locks"] = locks
        with self.lock(design):
            if intent.program:
                self.save_program(design, intent.program)
                self._write_program(design, intent.program)
            atomic_write(self.dpath(design) / "design.toml", toml_dumps(doc))

    def state(self, design: str) -> dict:
        return read_json(self.dpath(design) / "state.json", {}) or {}

    def is_draft(self, design: str) -> bool:
        return bool(self.state(design).get("draft"))

    def create_design(self, brief: str, name: str | None = None, title: str = "",
                      requirements: dict | None = None, recipe: str = "open") -> str:
        brief = clean_text(brief, 4000)
        if len(brief) < 3:
            raise StoreError("the brief is empty")
        base = name or slugify(brief)
        if not NAME_RE.match(base):
            raise StoreError(f"'{base}' is not a valid design name")
        with self._flock(self.designs_dir / ".create.lock"):
            n, cand = 1, base
            while (self.designs_dir / cand / "design.toml").exists():
                if name:
                    raise StoreError(f"design '{name}' already exists", 409)
                n += 1
                cand = f"{base[:36]}-{n}"
            intent = DesignIntent(name=cand, title=clean_text(title, 80) or " ".join(brief.split()[:6]).strip(".,;:"),
                                  brief=brief, recipe=recipe, requirements=requirements or {})
            (self.designs_dir / cand).mkdir(parents=True, exist_ok=True)
            self.save_intent(cand, intent)
            write_json(self.designs_dir / cand / "state.json", {"draft": True})
        self.decide(cand, "created", "design", "engineer", brief[:200])
        self.refresh(cand)
        self.emit({"type": "variant", "design": cand, "what": "design-created"})
        return cand

    def set_draft_requirements(self, design: str, changes: dict[str, Any], title: str | None = None, by="knuckle") -> DesignIntent:
        """Edit the requirements of a design that has no accepted build yet. Locks still apply."""
        with self.lock(design):
            if not self.is_draft(design):
                raise StoreError("this design already has an accepted build; propose a variant instead", 409)
            intent = self.load_intent(design)
            changes = {normalise_key(k, intent): v for k, v in changes.items()}
            bad = lock_violations(intent, changes)
            if bad:
                raise StoreError(" ".join(bad), 409)
            new = apply_changes(intent, changes)
            if title:
                new = new.model_copy(update={"title": clean_text(title, 80)})
            self.save_intent(design, new)
        self.decide(design, "requirements", ",".join(changes) or "title", by, json.dumps(changes, default=str)[:300])
        self.refresh(design)
        return new

    # ---- open designs: asks, program, attempts
    def set_asks(self, design: str, asks: list[dict], title: str | None = None, why: str = "", by: str = "knuckle") -> DesignIntent:
        """Write down what the brief asks for. Once the first full build has been held against them, an ask can be added or made stricter; one the
        brief itself states can no longer be loosened or dropped, and an assumed one only with a reason that the engineer gets to see."""
        with self.lock(design):
            if not self.is_draft(design) and by != "engineer":
                raise StoreError("this design is accepted: what it is asked to do is changed by the engineer, or with propose_variant for them to accept", 409)
            intent = self.load_intent(design)
            if intent.recipe in REQUIREMENTS:
                raise StoreError(f"a design of the recipe '{intent.recipe}' has fixed requirements")
            try:
                new = [Ask(**a) for a in asks]
            except Exception as e:
                raise StoreError(f"an ask is not valid: {e}") from None
            if len({a.key for a in new}) != len(new):
                raise StoreError("two asks have the same key")
            for a in new:
                if not re.fullmatch(r"[a-z][a-z0-9_]{0,40}", a.key):
                    raise StoreError(f"'{a.key}' is not a valid key: lower case letters, digits and _, for example load_kg")
            old, now_ = {a.key: a for a in intent.asks}, {a.key: a for a in new}
            soft = []
            if self.attempts(design) and by != "engineer":
                for k, a in old.items():
                    b = now_.get(k)
                    easier = b is None or b.sense != a.sense or b.unit != a.unit or (b.wanted > a.wanted if a.sense == "max" else b.wanted < a.wanted if a.sense == "min" else b.wanted != a.wanted)
                    if easier and not a.assumed:
                        raise StoreError(f"the brief itself asks for '{k}' ({a.wanted:g} {a.unit}): it cannot be loosened or dropped. Change the design until it holds")
                    if easier:
                        soft.append(k)
                if soft and len(clean_text(why, 400)) < 15:
                    raise StoreError(f"loosening your own assumption ({', '.join(soft)}) needs a reason in `why`; the engineer will read it")
            d = intent.model_dump() | {"asks": [a.model_dump() for a in new]}
            if title:
                d["title"] = clean_text(title, 80)
            intent = DesignIntent(**d)
            self.save_intent(design, intent)
            if soft:                                                                        # the reviewer and the engineer get to see these
                p = self.dpath(design) / "asks_loosened.json"
                write_json(p, (read_json(p, []) or []) + [{"ts": now(), "text": f"{k}: {old[k].wanted:g} {old[k].unit} became " + (f"{now_[k].wanted:g} {now_[k].unit}" if k in now_ else "nothing") + f". {clean_text(why, 400)}"} for k in soft])
        self.decide(design, "asks", ",".join(now_), by, clean_text(why, 400) or ", ".join(f"{a.key} {a.wanted:g} {a.unit}" for a in new)[:400])
        self.refresh(design)
        return intent

    def set_program(self, design: str, program: dict[str, str]) -> DesignIntent:
        """Replace the program of a design that is still a draft."""
        with self.lock(design):
            if not self.is_draft(design):
                raise StoreError("this design is accepted; change a copy and propose it as a variant", 409)
            intent = self.load_intent(design).model_copy(update={"program": check_program(program)})
            self._write_program(design, intent.program)
        return intent

    def set_draft_params(self, design: str, params: dict[str, Any]) -> DesignIntent:
        with self.lock(design):
            if not self.is_draft(design):
                raise StoreError("this design is accepted; propose a variant instead", 409)
            intent = self.load_intent(design)
            bad = lock_violations(intent, {k: v for k, v in params.items() if v != intent.params.get(k)})
            if bad:
                raise StoreError(" ".join(bad), 409)
            intent = intent.model_copy(update={"params": {k: v for k, v in params.items() if v is not None}})
            self.save_intent(design, intent)
        return intent

    def attempts(self, design: str) -> list[dict]:
        return read_json(self.dpath(design) / "attempts.json", []) or []

    def add_attempt(self, design: str, **kw) -> dict:
        """One full build of a draft: what was tried and how close it got. Never rewritten."""
        with self.lock(design):
            log = self.attempts(design)
            a = Attempt(n=len(log) + 1, ts=now(), **kw).model_dump(mode="json")
            log.append(a)
            write_json(self.dpath(design) / "attempts.json", log)
            write_json(self.build_dir / design / "attempts.json", log)
        self.emit({"type": "attempt", "design": design, "attempt": a})
        return a

    def go_back(self, design: str, n: int) -> DesignIntent:
        """Make attempt n of a draft the current one again."""
        a = next((x for x in self.attempts(design) if x["n"] == n), None)
        if a is None:
            raise StoreError(f"there is no attempt {n}", 404)
        self.set_program(design, self.program(design, a["program"]))
        return self.set_draft_params(design, a["params"])

    # ---- locks
    def add_lock(self, design: str, target: str, value: Any, reason: str, by="engineer") -> Lock:
        if not EID_RE.match(target):
            raise StoreError(f"'{target}' is not an entity id")
        with self.lock(design):
            intent = self.load_intent(design)
            if value is None and target.split(":")[0] == "req":
                value = getattr(intent.requirements, target.split(":", 1)[1], None)
            if value is None and target.startswith("param:"):
                value = intent.params.get(target)
            lock = Lock(target=target, value=value, reason=clean_text(reason, 300), by=by)
            locks = [l for l in intent.locks if l.target != target] + [lock]
            self.save_intent(design, intent.model_copy(update={"locks": locks}))
            # a lock that pins a value the built head does not have makes that build stale (a rebuild applies it)
            m = self.manifest(design, intent_id(intent)) if value is not None else None
            ent = next((e for e in (m or {}).get("entities", []) if e["id"] == target), None)
            if ent is not None and ent.get("value") != value:
                rec = self.variant(design, "head")
                rec["build"] = {**rec.get("build", {}), "state": "stale"}
                write_json(self._vpath(design, rec["id"]), rec)
        self.decide(design, "lock", target, by, lock.reason)
        self.refresh(design)
        return lock

    def remove_lock(self, design: str, target: str, by="engineer") -> None:
        with self.lock(design):
            intent = self.load_intent(design)
            if not any(l.target == target for l in intent.locks):
                raise StoreError(f"{target} is not locked", 404)
            self.save_intent(design, intent.model_copy(update={"locks": [l for l in intent.locks if l.target != target]}))
        self.decide(design, "unlock", target, by, "")
        self.refresh(design)

    def decide(self, design: str, kind: str, target: str, by: str, text: str) -> None:
        p = self.dpath(design) / "decisions.json"
        with self.lock(design):
            log = read_json(p, []) or []
            log.append({"ts": now(), "kind": kind, "target": target, "by": by, "text": text})
            write_json(p, log[-500:])

    def decisions(self, design: str) -> list[dict]:
        return read_json(self.need(design) / "decisions.json", []) or []

    # ---- variants
    def _vpath(self, design: str, vid: str) -> Path:
        if not VID_RE.match(vid or ""):
            raise StoreError(f"'{vid}' is not a valid variant id")
        return self.dpath(design) / "variants" / f"{vid}.json"

    def head_id(self, design: str) -> str:
        return intent_id(self.load_intent(design))

    def resolve(self, design: str, vid: str | None) -> str:
        if not vid or vid == "head":
            return self.head_id(design)
        self._vpath(design, vid)
        return vid

    def variant(self, design: str, vid: str | None) -> dict:
        vid = self.resolve(design, vid)
        rec = read_json(self._vpath(design, vid))
        if rec is None:
            if vid == self.head_id(design):
                return self._ensure_head(design)
            raise StoreError(f"design '{design}' has no variant '{vid}'", 404)
        return rec

    def variants(self, design: str) -> list[dict]:
        d = self.need(design) / "variants"
        recs = [read_json(p) for p in d.glob("*.json")] if d.exists() else []
        recs = [r for r in recs if r]
        head = self.head_id(design)
        if head not in {r["id"] for r in recs}:
            recs.append(self._head_stub(design))
        return sorted(recs, key=lambda r: (r.get("created", ""), r["id"]))

    def _head_stub(self, design: str) -> dict:
        i = self.load_intent(design)
        return {"id": intent_id(i), "design": design, "title": i.title or design, "parent": "", "created": now(),
                "status": "accepted", "changes": {}, "rationale": "", "by": "engineer", "unsaved": True,
                "intent": snapshot(i), "build": {"state": "none"}}

    def _ensure_head(self, design: str) -> dict:
        with self.lock(design):
            head = self.head_id(design)
            rec = read_json(self._vpath(design, head))
            if rec is None:
                rec = self._head_stub(design)
                rec.pop("unsaved", None)
                self.save_program(design, self.load_intent(design).program)
                write_json(self._vpath(design, head), rec)
            return rec

    def _save_variant(self, design: str, rec: dict) -> None:
        with self.lock(design):
            write_json(self._vpath(design, rec["id"]), rec)

    def intent_for(self, design: str, vid: str | None) -> DesignIntent:
        """The full intent of a variant: its requirements, params and program with the design's CURRENT locks."""
        head = self.load_intent(design)
        rec = self.variant(design, vid)
        return head if rec["id"] == intent_id(head) else self._restore(design, head, rec["intent"])

    def _restore(self, design: str, head: DesignIntent, kept: dict) -> DesignIntent:
        """The head with what a variant record kept, see `snapshot`."""
        d = head.model_dump()
        d.update(requirements=kept["requirements"], params=dict(kept["params"]))
        if "asks" in kept:
            d.update(asks=kept["asks"], program=self.program(design, kept.get("program", "")))
        return DesignIntent(**d)

    def propose(self, design: str, changes: dict[str, Any], title: str = "", rationale: str = "",
                by: str = "engineer", parent: str | None = None, check_locks: bool = True, program: dict[str, str] | None = None) -> dict:
        """Create (not build) a variant: parent + changes, and for an open design another program. Idempotent: the same content gives the same variant."""
        if not changes and program is None:
            raise StoreError("no changes given")
        base = self.resolve(design, parent)
        self.variant(design, base)  # make sure the head record exists
        base_intent = self.intent_for(design, base)
        changes = {normalise_key(k, base_intent): v for k, v in changes.items()}
        if len(changes) > 40:
            raise StoreError("too many changes at once (limit 40)")
        if check_locks:
            bad = lock_violations(base_intent, changes, self._graph_manifest(design, base))
            if bad:
                raise StoreError("Blocked by a lock: " + " ".join(bad), 409)
        new = apply_changes(base_intent, changes)
        if program is not None:
            if new.recipe in REQUIREMENTS:
                raise StoreError(f"a design of the recipe '{new.recipe}' has no program")
            new.program = check_program(program)
        vid = intent_id(new)
        with self.lock(design):
            existing = read_json(self._vpath(design, vid))
            if existing:
                return existing
            self.save_program(design, new.program)
            rec = {"id": vid, "design": design, "title": clean_text(title, 80) or self._auto_title(changes) or "Another program",
                   "parent": base, "created": now(), "status": "building",
                   "changes": diff_changes(base_intent, new), "rationale": clean_text(rationale, 1500), "by": by,
                   "intent": snapshot(new),
                   "build": {"state": "queued"}}
            if not rec["changes"]:
                return self.variant(design, "head")  # nothing actually differs from the parent
            write_json(self._vpath(design, vid), rec)
        self.refresh(design)
        self.emit({"type": "variant", "design": design, "variant": vid, "status": "building", "parent": base})
        return rec

    @staticmethod
    def _auto_title(changes: dict) -> str:
        items = [f"{k.split(':', 1)[1]} = {v}" for k, v in list(changes.items())[:3]]
        return ", ".join(items) + (" ..." if len(changes) > 3 else "")

    def drop_variant(self, design: str, vid: str) -> None:
        """Forget a variant that never finished (superseded before it ran)."""
        with self.lock(design):
            rec = read_json(self._vpath(design, vid))
            if rec and rec["build"].get("state") in ("queued", None) and rec["id"] != self.head_id(design):
                self._vpath(design, vid).unlink(missing_ok=True)
        self.refresh(design)

    def set_status(self, design: str, vid: str, status: str, **extra) -> dict:
        with self.lock(design):
            rec = self.variant(design, vid)
            rec["status"] = status
            rec.update(extra)
            write_json(self._vpath(design, rec["id"]), rec)
        self.refresh(design)
        self.emit({"type": "variant", "design": design, "variant": rec["id"], "status": status})
        return rec

    def accept(self, design: str, vid: str, by="engineer") -> dict:
        with self.lock(design):
            rec = self.variant(design, vid)
            if rec["build"].get("state") != "done":
                raise StoreError("this variant has not built successfully, so it cannot be accepted", 409)
            cur = self.load_intent(design)
            new = self._restore(design, cur, rec["intent"])
            bad = lock_violations(cur, diff_changes(cur, new), self._graph_manifest(design, self.head_id(design)))
            if bad:
                raise StoreError("Blocked by a lock: " + " ".join(bad) + " Remove the lock first.", 409)
            old_head = self.head_id(design)
            self.save_intent(design, new)
            write_json(self.dpath(design) / "state.json", {"draft": False})
            if old_head != rec["id"]:
                old = read_json(self._vpath(design, old_head))
                if old:
                    old["status"] = "previous"
                    write_json(self._vpath(design, old_head), old)
            rec["status"] = "accepted"
            write_json(self._vpath(design, rec["id"]), rec)
        self.decide(design, "accept", rec["id"], by, rec.get("rationale", "")[:200])
        self.refresh(design)
        self.emit({"type": "variant", "design": design, "variant": rec["id"], "status": "accepted"})
        return rec

    def finish_draft(self, design: str) -> None:
        with self.lock(design):
            write_json(self.dpath(design) / "state.json", {"draft": False})
        self.decide(design, "accept", self.head_id(design), "engineer", "first build of the design")
        self.refresh(design)

    def reopen(self, design: str) -> None:
        """Send a design back to work: it becomes a draft again. What it was stays in its attempts and programs."""
        with self.lock(design):
            if self.load_intent(design).recipe in REQUIREMENTS:
                raise StoreError("a design of this recipe is changed by proposing a variant")
            write_json(self.dpath(design) / "state.json", {"draft": True})
        self.decide(design, "reopen", self.head_id(design), "engineer", "sent back to work")
        self.refresh(design)

    def reject(self, design: str, vid: str, by="engineer") -> dict:
        rec = self.variant(design, vid)
        if rec["id"] == self.head_id(design):
            raise StoreError("the accepted design cannot be rejected; accept another variant instead", 409)
        rec = self.set_status(design, rec["id"], "rejected")
        self.decide(design, "reject", rec["id"], by, "")
        return rec

    # ---- manifests and comparison
    def vdir(self, design: str, vid: str) -> Path:
        return self.build_dir / self.need(design).name / vid

    def manifest(self, design: str, vid: str | None = None) -> dict | None:
        vid = self.resolve(design, vid)
        p = self.vdir(design, vid) / "manifest.json"
        try:
            mt = p.stat().st_mtime
        except FileNotFoundError:
            return None
        hit = self._mfcache.get(p)
        if hit and hit[0] == mt:
            return hit[1]
        m = json.loads(p.read_text())
        self._mfcache[p] = (mt, m)
        return m

    def _graph_manifest(self, design: str, vid: str) -> dict | None:
        try:
            return self.manifest(design, vid)
        except Exception:
            return None

    def compare(self, design: str, a: str, b: str) -> dict:
        """Before/after over metrics, checks and parameter-like entities. a = before, b = after."""
        ma, mb = self.manifest(design, a), self.manifest(design, b)
        if ma is None or mb is None:
            missing = a if ma is None else b
            raise StoreError(f"variant {missing} has no build to compare", 404)
        metrics = {}
        for k in sorted(set(ma.get("metrics", {})) | set(mb.get("metrics", {}))):
            x, y = ma.get("metrics", {}).get(k), mb.get("metrics", {}).get(k)
            metrics[k] = {"before": x, "after": y,
                          "delta": (y - x) if x is not None and y is not None else None,
                          "pct": round(100 * (y - x) / abs(x), 2) if x not in (None, 0) and y is not None else None}
        ca = {c["id"]: c for c in ma.get("checks", [])}
        cb = {c["id"]: c for c in mb.get("checks", [])}
        checks = []
        for cid in sorted(set(ca) | set(cb)):
            x, y = ca.get(cid), cb.get(cid)
            checks.append({"id": cid, "title": (y or x)["title"], "unit": (y or x).get("unit", ""),
                           "limit": (y or x).get("limit"),
                           "before": {"status": x["status"], "value": x.get("value")} if x else None,
                           "after": {"status": y["status"], "value": y.get("value")} if y else None,
                           "changed": (x or {}).get("status") != (y or {}).get("status") or (x or {}).get("value") != (y or {}).get("value")})
        ea = {e["id"]: e for e in ma.get("entities", [])}
        eb = {e["id"]: e for e in mb.get("entities", [])}
        ents = [{"id": i, "title": eb[i]["title"], "unit": eb[i].get("unit", ""), "before": ea[i].get("value"), "after": eb[i].get("value")}
                for i in sorted(set(ea) & set(eb)) if ea[i].get("value") != eb[i].get("value") and i.split(":")[0] in ("req", "param", "part")]
        newly_fail = [c["id"] for c in checks if c["after"] and c["after"]["status"] == "fail" and not (c["before"] and c["before"]["status"] == "fail")]
        fixed = [c["id"] for c in checks if c["before"] and c["before"]["status"] == "fail" and not (c["after"] and c["after"]["status"] == "fail")]
        return {"design": design, "before": a, "after": b, "metrics": metrics,
                "checks_changed": [c for c in checks if c["changed"]], "newly_failing": newly_fail, "newly_passing": fixed,
                "entities_changed": ents[:60], "n_entities_changed": len(ents)}

    # ---- building
    def recipe(self, design: str) -> recipes.Recipe:
        """The recipe of a design, with its stages loaded. A stage that does not import is in `recipe.errors`."""
        r = recipes.get(self.load_intent(design).recipe)
        r.load()
        return r

    @contextlib.contextmanager
    def build_lock(self, on_wait: Callable[[], None] | None = None, timeout: float = 3600):
        """One build at a time on this machine, across processes."""
        path = self.run_dir / "build.lock"
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            t0, told = time.time(), False
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if not told and on_wait:
                        on_wait()
                        told = True
                    if time.time() - t0 > timeout:
                        raise StoreError("another build has been running for too long; try again later", 503)
                    time.sleep(0.25)
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    def build(self, design: str, vid: str | None = None, on_event: Callable[[dict], None] | None = None,
              targets: list[str] | None = None, workers: int = 4, job: str = "",
              cancelled: Callable[[], bool] | None = None) -> dict:
        """Build one variant and publish it under build/<design>/<variant>/. Returns the variant record."""
        rec = self.variant(design, vid)
        vid = rec["id"]
        is_head = vid == self.head_id(design)

        def ev(e: dict):
            e = {**e, "design": design, "variant": vid}
            if job:
                e["job"] = job
            self.emit(e)
            if on_event:
                on_event(e)

        def stage_ev(e: dict):
            if cancelled and cancelled() and e.get("type") == "stage" and e.get("state") == "running":
                raise Cancelled()
            ev(e)

        recipe = self.recipe(design)
        graph, errors = recipe.graph, recipe.errors
        for er in errors:
            ev({"type": "log", "stage": "-", "text": f"stage module not loaded: {er}"})
        names = list(graph.stages)
        if not names:
            raise StoreError("no stages are registered, so there is nothing to build yet" + (f" ({'; '.join(errors)})" if errors else ""), 503)
        tg = targets or (["pack"] if "pack" in graph.stages else names)
        missing = [t for t in tg if t not in graph.stages]
        if missing:
            raise StoreError(f"unknown stage(s): {', '.join(missing)}. Registered: {', '.join(names)}")
        closure = sorted(graph.closure(tg))
        intent = effective_intent(self.intent_for(design, vid))

        with self.build_lock(on_wait=lambda: ev({"type": "log", "stage": "-", "text": "waiting for another build to finish"})):
            self.set_status(design, vid, "accepted" if is_head else "building",
                            build={**rec["build"], "state": "running", "started": now(), "stages": closure})
            t0 = time.time()
            try:
                folders, records = graph.build(intent, tg, on_event=stage_ev, workers=workers)
            except Cancelled:
                self.set_status(design, vid, "building", build={"state": "queued"})
                raise
            except Exception as e:
                self.set_status(design, vid, "failed", build={"state": "failed", "error": f"{type(e).__name__}: {e}"})
                raise
            seconds = round(time.time() - t0, 2)
            ok = all(r.ok for r in records)
            err = "; ".join(f"{r.name}: {r.error}" for r in records if not r.ok)[:2400]
            try:
                self._publish(design, vid, rec, intent, folders, records)
            except Exception as e:
                self.set_status(design, vid, "failed", build={"state": "failed", "error": f"could not publish: {e}"})
                raise
            m = self.manifest(design, vid) or {}
            build = {"state": "done" if ok else "failed", "ok": ok, "seconds": seconds, "finished": now(),
                     "error": err, "release_ok": (m.get("metrics") or {}).get("release_ok"),
                     "stages": [{"name": r.name, "ok": r.ok, "cached": r.cached, "seconds": r.seconds, "error": r.error} for r in records]}
            status = "accepted" if is_head else ("proposed" if ok else "failed")
            rec = self.set_status(design, vid, status, build=build)
        ev({"type": "job", "state": "built" if ok else "failed", "seconds": seconds, "error": err})
        return rec

    def _publish(self, design: str, vid: str, rec: dict, intent: DesignIntent, folders: dict, records: list[StageRecord]) -> None:
        dest = self.build_dir / design / vid
        tmp = dest.with_name(f".{vid}.{os.getpid()}.{uuid.uuid4().hex[:6]}")
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        try:
            pack = folders.get("pack")
            if pack is not None and (pack / "manifest.json").exists():
                shutil.copytree(pack, tmp, dirs_exist_ok=True, ignore=shutil.ignore_patterns("_stage.json"))
                man = json.loads((tmp / "manifest.json").read_text())
            else:
                man = self._assemble(tmp, folders, records)
            man.update({"design": design, "variant": vid, "parent": rec.get("parent", ""), "title": rec.get("title", ""),
                        "created": rec.get("created", now()),
                        "intent": intent.model_dump(mode="json", exclude={"program"}), "kind": recipes.get(intent.recipe).kind,
                        "stages": [r.model_dump(mode="json") for r in records]})
            Manifest(**man)  # contract check: refuse to publish something the studio cannot read
            write_json(tmp / "manifest.json", man)
            old = None
            if dest.exists():
                old = dest.with_name(f".old-{vid}.{uuid.uuid4().hex[:6]}")
                os.replace(dest, old)
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.replace(tmp, dest)
            if old:
                shutil.rmtree(old, ignore_errors=True)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _assemble(self, tmp: Path, folders: dict, records: list[StageRecord]) -> dict:
        """No usable pack stage: merge what the stages that did run wrote, and say plainly that the build is incomplete."""
        checks, entities, files = [], [], {}
        for name, folder in sorted(folders.items()):
            dst = tmp / name
            shutil.copytree(folder, dst, ignore=shutil.ignore_patterns("_stage.json"))
            for p in dst.rglob("*"):
                if p.is_file():
                    files[f"{name}/{p.relative_to(dst)}"] = f"{name}/{p.relative_to(dst)}"
            for fname, sink in (("checks.json", checks), ("entities.json", entities)):
                f = dst / fname
                if f.exists():
                    try:
                        sink += json.loads(f.read_text())
                    except ValueError:
                        pass
        bad = [r.name for r in records if not r.ok]
        checks.append(Check(id="check:build.complete", domain="model", title="Every stage of the build finished",
                            value=float(len(records) - len(bad)), limit=float(len(records)), unit="stages", sense="min",
                            status="fail" if bad else "pass", margin=-len(bad) / max(1, len(records)) if bad else 0.0,
                            method="Engine stage records: " + (f"failed or skipped: {', '.join(bad)}" if bad else "all ok") + "; the pack stage did not produce a manifest, so this is an unpacked partial result.",
                            confidence="calculated").model_dump(mode="json"))
        return {"design": "", "variant": "", "metrics": {"release_ok": 0.0}, "checks": checks, "entities": entities,
                "files": files, "intent": {"name": "x"}}

    # ---- index and mirrors (what the read-only studio sees)
    def refresh(self, design: str | None = None) -> None:
        """Rewrite build/index.json. A design that came in through its own exporter has no design.toml: the exporter wrote
        its row, and the row stays as long as its folder is there."""
        names = self.designs()
        index = []
        for n in names:
            try:
                intent = self.load_intent(n)
                vs = self.variants(n)
            except StoreError:
                continue
            index.append({"design": n, "title": intent.title or n, "kind": recipes.get(intent.recipe).kind, "head": intent_id(intent), "brief": intent.brief,
                          "draft": self.is_draft(n),
                          "variants": [{"id": v["id"], "title": v.get("title", ""), "parent": v.get("parent", ""),
                                        "created": v.get("created", ""), "status": v.get("status", ""),
                                        "built": v.get("build", {}).get("state") == "done",
                                        "by": v.get("by", ""), "rationale": v.get("rationale", ""),
                                        "changes": v.get("changes", {})} for v in vs]})
        path = self.build_dir / "index.json"
        with self._flock(self.build_dir / ".index.lock"):
            try:
                old = read_json(path, []) or []
            except ValueError:  # half written: everything but the other kinds can be worked out anew
                old = []
            index += [d for d in old if self._exported(d) and d.get("design") and d["design"] not in names
                      and (self.build_dir / d["design"]).is_dir()]
            write_json(path, index)
        if design and (self.designs_dir / design).exists():
            d = self.designs_dir / design
            with self.lock(design):
                threads = read_json(d / "threads.json", [])
                write_json(self.build_dir / design / "threads.json", threads)
                sdir = d / "studies"
                if sdir.exists():
                    for p in sdir.glob("*.json"):
                        atomic_write(self.build_dir / design / "studies" / p.name, p.read_text())

    # ---- threads
    def threads(self, design: str) -> list[dict]:
        return read_json(self.talk(design) / "threads.json", []) or []

    def thread(self, design: str, tid: str) -> dict:
        if not TID_RE.match(tid or ""):
            raise StoreError(f"'{tid}' is not a thread id")
        for t in self.threads(design):
            if t["id"] == tid:
                return t
        raise StoreError(f"no thread '{tid}'", 404)

    def _mutate_threads(self, design: str, fn: Callable[[list[dict]], Any]) -> Any:
        p = self.talk(design) / "threads.json"
        with self.lock(design):
            ts = read_json(p, []) or []
            out = fn(ts)
            for t in ts:
                Thread(**t)  # contract check
            write_json(p, ts)
        self.refresh(design)
        return out

    def add_thread(self, design: str, entity: str, text: str, anchor: dict | None = None, variant: str = "head",
                   author: str = "engineer", kind: str = "comment", status: str = "open") -> dict:
        if not EID_RE.match(entity):
            raise StoreError(f"'{entity}' is not an entity id")
        text = clean_text(text, 8000)
        if not text:
            raise StoreError("the comment is empty")
        t = Thread(id="t" + uuid.uuid4().hex[:8], entity=entity, anchor=anchor or {}, variant=variant, status=status,
                   messages=[Message(author=author, ts=now(), text=text, kind=kind)]).model_dump(mode="json")
        self._mutate_threads(design, lambda ts: ts.append(t))
        self.emit({"type": "thread", "design": design, "thread": t["id"], "what": "created"})
        return t

    def add_message(self, design: str, tid: str, text: str, author: str = "engineer", kind: str = "comment",
                    ref: str = "", status: str | None = None) -> dict:
        text = clean_text(text, 8000)
        if not text:
            raise StoreError("the message is empty")
        msg = Message(author=author, ts=now(), text=text, kind=kind, ref=ref).model_dump(mode="json")

        def f(ts):
            for t in ts:
                if t["id"] == tid:
                    t["messages"].append(msg)
                    if status:
                        t["status"] = status
                    return t
            raise StoreError(f"no thread '{tid}'", 404)
        t = self._mutate_threads(design, f)
        self.emit({"type": "thread", "design": design, "thread": tid, "what": "message", "author": author, "kind": kind})
        return t

    def set_thread_status(self, design: str, tid: str, status: str) -> dict:
        if status not in ("open", "working", "answered", "resolved"):
            raise StoreError("status must be open, working, answered or resolved")

        def f(ts):
            for t in ts:
                if t["id"] == tid:
                    t["status"] = status
                    return t
            raise StoreError(f"no thread '{tid}'", 404)
        t = self._mutate_threads(design, f)
        self.emit({"type": "thread", "design": design, "thread": tid, "what": "status", "status": status})
        return t

    # ---- agent sessions (resume)
    def session_id(self, design: str, tid: str) -> str | None:
        return (read_json(self.need(design) / "agent_sessions.json", {}) or {}).get(tid)

    def set_session_id(self, design: str, tid: str, sid: str) -> None:
        p = self.need(design) / "agent_sessions.json"
        with self.lock(design):
            d = read_json(p, {}) or {}
            d[tid] = sid
            write_json(p, d)

    # ---- studies
    def save_study(self, design: str, study: dict) -> dict:
        sid = study.setdefault("id", "s" + uuid.uuid4().hex[:8])
        if not STUDY_RE.match(sid):
            raise StoreError("bad study id")
        write_json(self.need(design) / "studies" / f"{sid}.json", study)
        self.refresh(design)
        self.emit({"type": "study", "design": design, "study": sid})
        return study

    def study(self, design: str, sid: str) -> dict:
        if not STUDY_RE.match(sid or ""):
            raise StoreError(f"'{sid}' is not a study id")
        s = read_json(self.need(design) / "studies" / f"{sid}.json")
        if s is None:
            raise StoreError(f"no study '{sid}'", 404)
        return s

    def studies(self, design: str) -> list[dict]:
        d = self.need(design) / "studies"
        return [read_json(p) for p in sorted(d.glob("*.json"))] if d.exists() else []

    # ---- artefacts
    def artifact_path(self, design: str, vid: str, rel: str) -> Path:
        """Resolve a file inside a variant's build folder; refuses anything that escapes it."""
        base = self.vdir(design, self.resolve(design, vid)).resolve()
        p = (base / rel).resolve()
        if base != p and base not in p.parents:
            raise StoreError("path leaves the build folder", 400)
        if not p.is_file():
            raise StoreError(f"no such artefact '{rel}'", 404)
        return p
