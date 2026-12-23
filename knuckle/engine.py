"""Content-hash build graph: a stage reruns only if its code, its inputs or its slice of the intent changed.

Chosen over doit, Snakemake, joblib and Bazel in bench/ (own store restores reverted designs for free, no daemon).
"""
from __future__ import annotations
import hashlib, inspect, json, os, shutil, threading, time, traceback
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from .schema import DesignIntent, StageRecord

ROOT = Path(__file__).resolve().parent.parent
CACHE = Path(os.environ.get("KNUCKLE_CACHE", ROOT / ".cache" / "stages"))


@dataclass
class Ctx:
    """What a stage gets. Read inputs with `load`, write files into `out`."""
    intent: DesignIntent
    out: Path
    inputs: dict[str, Path]
    log: Callable[[str], None]

    def path(self, name: str) -> Path:
        """`stage/file.json` -> absolute path of an upstream artefact."""
        stage, _, rel = name.partition("/")
        return self.inputs[stage] / rel

    def load(self, name: str):
        return json.loads(self.path(name).read_text())

    def dump(self, rel: str, obj) -> Path:
        p = self.out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if hasattr(obj, "model_dump"):
            obj = obj.model_dump(mode="json")
        p.write_text(json.dumps(obj, indent=1))
        return p

    def param(self, key: str, default=None):
        """Override from the design intent, e.g. param('reducer.type'). Locks win over params."""
        eid = f"param:{key}"
        for l in self.intent.locks:
            if l.target == eid and l.value is not None:
                return l.value
        return self.intent.params.get(eid, default)


@dataclass
class Stage:
    name: str
    fn: Callable[[Ctx], None]
    deps: tuple[str, ...] = ()
    uses: tuple[str, ...] = ()             # intent slices: "requirements", "params:reducer.", "brief"
    files: tuple[str, ...] = ()            # extra source files or globs (repo-relative) that define the result
    version: str = "1"
    optional: bool = False                 # a failure is reported but does not stop the build


@dataclass
class Graph:
    stages: dict[str, Stage] = field(default_factory=dict)

    def stage(self, name, deps=(), uses=(), files=(), version="1", optional=False):
        def deco(fn):
            self.stages[name] = Stage(name, fn, tuple(deps), tuple(uses), tuple(files), version, optional)
            return fn
        return deco

    def closure(self, targets):
        need, todo = set(), list(targets)
        while todo:
            n = todo.pop()
            if n not in need:
                need.add(n); todo += self.stages[n].deps
        return need

    def _key(self, s: Stage, intent: DesignIntent, dep_digests: dict[str, str]) -> str:
        h = hashlib.sha256()
        put = lambda *a: h.update(json.dumps(a, sort_keys=True, default=str).encode())
        put(s.name, s.version, {d: dep_digests[d] for d in s.deps})
        src = Path(inspect.getsourcefile(s.fn))
        for f in sorted({src, *(p for g in s.files for p in ROOT.glob(g) if p.is_file())}):
            h.update(f.read_bytes())
        for u in s.uses:
            if u.startswith("params:"):
                pre = "param:" + u[7:]
                put({k: v for k, v in intent.params.items() if k.startswith(pre)},
                    [l.model_dump() for l in intent.locks if l.target.startswith(pre)])
            else:
                v = getattr(intent, u)
                put(u, v.model_dump() if hasattr(v, "model_dump") else v)
        return h.hexdigest()[:20]

    @staticmethod
    def _digest(folder: Path) -> str:
        """Digest of the outputs, so an upstream rerun with identical results stops there (early cut-off)."""
        h = hashlib.sha256()
        for p in sorted(folder.rglob("*")):
            if p.is_file() and p.name != "_stage.json":
                h.update(str(p.relative_to(folder)).encode()); h.update(p.read_bytes())
        return h.hexdigest()[:20]

    def build(self, intent: DesignIntent, targets=None, on_event=lambda e: None, workers=4):
        """Run what is needed. Returns ({stage: folder}, [StageRecord])."""
        need = self.closure(targets or self.stages)
        CACHE.mkdir(parents=True, exist_ok=True)
        folders, digests, records, failed = {}, {}, [], set()
        lock = threading.Lock()

        def run(name):
            s, t0 = self.stages[name], time.time()
            key = self._key(s, intent, digests)
            dst = CACHE / name / key
            meta = dst / "_stage.json"
            if meta.exists():
                m = json.loads(meta.read_text())
                on_event({"type": "stage", "stage": name, "state": "cached", "seconds": m["seconds"]})
                return dst, m["digest"], StageRecord(name=name, key=key, seconds=m["seconds"], cached=True, ok=True)
            on_event({"type": "stage", "stage": name, "state": "running"})
            tmp = CACHE / name / f".{key}.{os.getpid()}.{threading.get_ident()}"
            shutil.rmtree(tmp, ignore_errors=True); tmp.mkdir(parents=True)
            ctx = Ctx(intent, tmp, {d: folders[d] for d in s.deps if d in folders},
                      lambda m: on_event({"type": "log", "stage": name, "text": m}))
            try:
                s.fn(ctx)
            except Exception as e:
                shutil.rmtree(tmp, ignore_errors=True)
                err = f"{type(e).__name__}: {e}"
                on_event({"type": "stage", "stage": name, "state": "failed", "error": err, "trace": traceback.format_exc()})
                return None, "", StageRecord(name=name, key=key, seconds=time.time() - t0, cached=False, ok=False, error=err)
            sec = round(time.time() - t0, 3)
            dig = self._digest(tmp)
            (tmp / "_stage.json").write_text(json.dumps({"seconds": sec, "digest": dig}))
            with lock:
                if dst.exists(): shutil.rmtree(tmp)
                else: tmp.rename(dst)
            on_event({"type": "stage", "stage": name, "state": "done", "seconds": sec})
            return dst, dig, StageRecord(name=name, key=key, seconds=sec, cached=False, ok=True)

        with ThreadPoolExecutor(workers) as ex:
            running, done = {}, set()
            while True:
                for n in sorted(need - done - set(running.values())):
                    deps = self.stages[n].deps
                    hard = [d for d in deps if d in failed and not self.stages[d].optional]
                    if hard:
                        failed.add(n); done.add(n)
                        records.append(StageRecord(name=n, key="", seconds=0, cached=False, ok=False, error="needs " + ", ".join(hard)))
                        on_event({"type": "stage", "stage": n, "state": "skipped"})
                    elif all(d in done for d in deps):
                        for d in deps: digests.setdefault(d, "missing")
                        running[ex.submit(run, n)] = n
                if not running:
                    if need <= done: break
                    continue
                for f in wait(running, return_when=FIRST_COMPLETED).done:
                    n = running.pop(f); folder, dig, rec = f.result()
                    records.append(rec); done.add(n)
                    if folder: folders[n], digests[n] = folder, dig
                    else: failed.add(n)
        return folders, records


graph = Graph()
