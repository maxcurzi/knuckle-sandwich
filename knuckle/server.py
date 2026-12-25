"""FastAPI server: the documented API (docs/ARCHITECTURE.md), server-sent events, a job queue, the studio and its data.

* binds to 127.0.0.1 only (`serve` has no host option on purpose); put a proxy in front for the tailnet
* every URL the studio uses is relative, and a leading /knuckle/ is accepted, so it works at / and behind a /knuckle/ proxy
* one build at a time (also across processes: the agent's MCP subprocess takes the same file lock); a newer build request
  for a design supersedes older queued ones and stops a running one at the next stage boundary
* the agent runs in parallel (at most 2 at once), never blocks the API, and its answers arrive as thread events
* body limit 64 kB, JSON only for writes, same-origin check, validated ids, traversal-safe static files
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import queue
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, field_validator
from starlette.staticfiles import StaticFiles

from . import __version__, engine, recipes
from .agent import run as agent_run
from .schema import REQUIREMENTS
from .store import NAME_RE, Cancelled, Store, StoreError, now

MAX_BODY = 64 * 1024
STUDIO_DIST = engine.ROOT / "studio" / "dist"
PROXY_PREFIX = "/knuckle"


# ------------------------------------------------------------------ request models
class Scalar:
    @staticmethod
    def ok(v: Any) -> bool:
        if isinstance(v, (bool, int, float)) or v is None:
            return True
        if isinstance(v, str):
            return len(v) <= 200
        return isinstance(v, list) and len(v) <= 16 and all(Scalar.ok(x) and not isinstance(x, list) for x in v)


class NewDesign(BaseModel):
    brief: str = Field(min_length=3, max_length=4000)
    name: str | None = Field(default=None, pattern=NAME_RE.pattern)
    recipe: str = Field(default="open", pattern=r"^[a-z]{2,20}$")


class Ask(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    thread: str | None = Field(default=None, pattern=r"^t[0-9a-f]{6,12}$")
    entity: str = Field(default="", max_length=120, pattern=r"^([a-z]{2,12}:[A-Za-z0-9_.\-/]{1,100})?$")
    variant: str = Field(default="head", pattern=r"^(head|[a-z0-9]{4,16})$")


class Anchor(BaseModel):
    point: tuple[float, float, float] | None = None
    plot: tuple[float, float] | None = None


class Push(BaseModel):
    text: str = Field(default="", max_length=4000)


class NewThread(BaseModel):
    entity: str = Field(pattern=r"^[a-z]{2,12}:[A-Za-z0-9_.\-/]{1,100}$")
    anchor: Anchor = Anchor()
    variant: str = Field(default="head", pattern=r"^[a-z0-9]{1,16}$")   # a robot names its own, such as v1
    text: str = Field(min_length=1, max_length=8000)


class NewMessage(BaseModel):
    text: str = Field(min_length=1, max_length=8000)


class ThreadPatch(BaseModel):
    status: str = Field(pattern=r"^(open|working|answered|resolved)$")


class BuildReq(BaseModel):
    changes: dict[str, Any] = {}
    title: str = Field(default="", max_length=80)
    parent: str | None = Field(default=None, pattern=r"^(head|[a-z0-9]{4,16})$")

    @field_validator("changes")
    @classmethod
    def _changes(cls, v):
        if len(v) > 40:
            raise ValueError("at most 40 changes")
        for k, x in v.items():
            if not isinstance(k, str) or len(k) > 90 or not Scalar.ok(x):
                raise ValueError(f"bad change {k!r}: values must be numbers, booleans or short strings")
        return v


class LockReq(BaseModel):
    target: str = Field(pattern=r"^[a-z]{2,12}:[A-Za-z0-9_.\-/]{1,100}$")
    value: Any = None
    reason: str = Field(default="", max_length=300)

    @field_validator("value")
    @classmethod
    def _value(cls, v):
        if not Scalar.ok(v):
            raise ValueError("lock value must be a number, boolean or short string")
        return v


# ------------------------------------------------------------------ jobs
@dataclass
class Job:
    id: str
    kind: str                       # build | new | agent
    design: str
    variant: str = ""
    thread: str = ""
    state: str = "queued"           # queued running done failed superseded cancelled
    created: str = field(default_factory=now)
    started: str = ""
    ended: str = ""
    error: str = ""
    result: dict = field(default_factory=dict)
    supersedable: bool = False
    cancel: threading.Event = field(default_factory=threading.Event)

    def view(self) -> dict:
        return {k: getattr(self, k) for k in ("id", "kind", "design", "variant", "thread", "state", "created", "started", "ended", "error", "result")}


class Jobs:
    def __init__(self, store: Store):
        self.store = store
        self.jobs: dict[str, Job] = {}
        self.lock = threading.Lock()
        self.q: queue.Queue[Job | None] = queue.Queue()
        self.agents = ThreadPoolExecutor(2, thread_name_prefix="agent")
        self.worker = threading.Thread(target=self._build_loop, daemon=True, name="build-queue")
        self.worker.start()

    def _set(self, job: Job, state: str, **kw):
        job.state = state
        if state == "running":
            job.started = now()
        if state in ("done", "failed", "superseded", "cancelled"):
            job.ended = now()
        for k, v in kw.items():
            setattr(job, k, v)
        self.store.emit({"type": "job", "job": job.id, "kind": job.kind, "design": job.design, "variant": job.variant,
                         "thread": job.thread, "state": state, "error": job.error})

    def _new(self, **kw) -> Job:
        j = Job(id="j" + uuid.uuid4().hex[:8], **kw)
        with self.lock:
            self.jobs[j.id] = j
            for old in [k for k in list(self.jobs) if len(self.jobs) > 200 and self.jobs[k].state in ("done", "failed", "superseded", "cancelled")][:50]:
                self.jobs.pop(old, None)
        return j

    def get(self, jid: str) -> Job:
        j = self.jobs.get(jid)
        if not j:
            raise StoreError(f"no job '{jid}'", 404)
        return j

    # ---- builds
    def submit_build(self, design: str, variant: str, supersedable: bool = False, finish_draft: bool = False) -> Job:
        j = self._new(kind="build", design=design, variant=variant, supersedable=supersedable)
        j.result = {"finish_draft": finish_draft}
        if supersedable:
            with self.lock:
                others = [o for o in self.jobs.values() if o is not j and o.kind == "build" and o.design == design and o.supersedable
                          and o.state in ("queued", "running") and o.variant != variant]
            for o in others:
                o.cancel.set()
                if o.state == "queued":
                    self._set(o, "superseded", error=f"replaced by a newer request ({j.id})")
                    self.store.drop_variant(design, o.variant)
        self._set(j, "queued")
        self.q.put(j)
        return j

    def _build_loop(self):
        while True:
            j = self.q.get()
            if j is None:
                return
            if j.state != "queued":
                continue
            self._set(j, "running")
            try:
                rec = self.store.build(j.design, j.variant, job=j.id, cancelled=j.cancel.is_set)
                ok = bool(rec["build"].get("ok"))
                if ok and j.result.get("finish_draft"):
                    self.store.finish_draft(j.design)
                self._set(j, "done" if ok else "failed", error=rec["build"].get("error", ""),
                          result={"variant": rec["id"], "ok": ok, "release_ok": rec["build"].get("release_ok")})
            except Cancelled:
                self._set(j, "superseded", error="replaced by a newer request")
                self.store.drop_variant(j.design, j.variant)
            except Exception as e:
                self._set(j, "failed", error=f"{type(e).__name__}: {e}"[:500])

    # ---- agent
    def agent_busy(self, design: str, thread: str) -> bool:
        return any(j.thread == thread and j.state in ("queued", "running") for j in self.jobs.values() if j.design == design and j.kind in ("agent", "new"))

    def submit_agent(self, design: str, thread: str, text: str, entity: str, variant: str, anchor: dict | None) -> Job:
        j = self._new(kind="agent", design=design, thread=thread, variant=variant)
        self._set(j, "queued")

        def work():
            if j.cancel.is_set():
                return self._set(j, "cancelled")
            self._set(j, "running")
            try:
                _, res = agent_run.ask(self.store, design, text, thread=thread, entity=entity, variant=variant, anchor=anchor, job=j.id, cancel=j.cancel)
                self._set(j, "done" if res.ok else "failed", error=res.error, result={"seconds": res.seconds, "tools": res.tools})
            except Exception as e:
                self._set(j, "failed", error=f"{type(e).__name__}: {e}"[:500])
                with contextlib.suppress(StoreError):
                    self.store.add_message(design, thread, f"I could not answer this: {e}", "knuckle", "explain", "", "open")
        self.agents.submit(work)
        return j

    def submit_push(self, design: str, text: str) -> Job:
        """Back to work on an open design, until it holds or the time is up."""
        if any(o.design == design and o.kind == "new" and o.state in ("queued", "running") for o in self.jobs.values()):
            raise StoreError("the agent is still working on this design", 409)
        j = self._new(kind="new", design=design)
        self._set(j, "queued")

        def work():
            self._set(j, "running")
            try:
                j.thread, res = agent_run.push(self.store, design, text, job=j.id, cancel=j.cancel)
                self._set(j, "done" if res.ok else "failed", error=res.error, result={"seconds": res.seconds, "tools": res.tools[-200:]})
            except Exception as e:
                self._set(j, "failed", error=f"{type(e).__name__}: {e}"[:500])
        self.agents.submit(work)
        return j

    def submit_new(self, design: str) -> Job:
        """New design: the agent works from the brief until it holds. Without the agent a recipe is built with its defaults, and the thread says so."""
        j = self._new(kind="new", design=design)
        self._set(j, "queued")

        def work():
            self._set(j, "running")
            try:
                if agent_run.status()["available"]:
                    thread, res = agent_run.new_design(self.store, design, job=j.id, cancel=j.cancel)
                    j.thread = thread
                    if res.ok and self.store.is_draft(design) and self.store.load_intent(design).recipe in REQUIREMENTS:
                        self.store.add_message(design, thread, "The design was not built yet when I finished. Ask me to build it, or use the build button.", "knuckle", "flag", "", "open")
                    self._set(j, "done" if res.ok else "failed", error=res.error, result={"seconds": res.seconds, "tools": res.tools})
                    return
                j.thread = agent_run.note_no_agent(self.store, design)
                if self.store.load_intent(design).recipe not in REQUIREMENTS:
                    return self._set(j, "failed", error=f"the design agent is not available: {agent_run.status()['why_not']}")
                rec = self.store.build(design, "head", job=j.id)
                ok = bool(rec["build"].get("ok"))
                if ok:
                    self.store.finish_draft(design)
                self._set(j, "done" if ok else "failed", error=rec["build"].get("error", ""), result={"variant": rec["id"], "ok": ok})
            except Exception as e:
                self._set(j, "failed", error=f"{type(e).__name__}: {e}"[:500])
        self.agents.submit(work)
        return j

    def cancel(self, jid: str) -> Job:
        j = self.get(jid)
        if j.state in ("queued", "running"):
            j.cancel.set()
            if j.state == "queued":
                self._set(j, "cancelled")
        return j


# ------------------------------------------------------------------ ASGI guards
class Guard:
    """Pure ASGI middleware: strips an optional /knuckle prefix, caps request bodies, requires JSON for writes,
    and refuses cross-origin writes (a browser page on another site cannot drive this server)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        path = scope["path"]
        if path == PROXY_PREFIX and scope["type"] == "http" and scope["method"] in ("GET", "HEAD"):
            # without the slash at the end every relative address of the page would miss the prefix
            await send({"type": "http.response.start", "status": 307, "headers": [(b"location", PROXY_PREFIX[1:].encode() + b"/"), (b"content-length", b"0")]})
            return await send({"type": "http.response.body", "body": b""})
        if path == PROXY_PREFIX or path.startswith(PROXY_PREFIX + "/"):
            scope = dict(scope, path=path[len(PROXY_PREFIX):] or "/", raw_path=(scope.get("raw_path") or b"")[len(PROXY_PREFIX):] or b"/")
        if scope["type"] == "http" and scope["method"] not in ("GET", "HEAD", "OPTIONS"):
            h = {k.decode("latin1").lower(): v.decode("latin1") for k, v in scope["headers"]}
            err = None
            if not h.get("content-type", "").lower().startswith("application/json") and h.get("content-length", "0") != "0":
                err = (415, "writes must be application/json")
            elif "origin" in h and h["origin"].split("://", 1)[-1] != h.get("host", ""):
                err = (403, "cross-origin write refused")
            elif int(h.get("content-length", "0") or 0) > MAX_BODY:
                err = (413, f"body larger than {MAX_BODY} bytes")
            if err:
                body = json.dumps({"error": err[1]}).encode()
                await send({"type": "http.response.start", "status": err[0], "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
                return await send({"type": "http.response.body", "body": body})
            seen = 0

            async def limited():
                nonlocal seen
                m = await receive()
                if m["type"] == "http.request":
                    seen += len(m.get("body", b""))
                    if seen > MAX_BODY:
                        raise StoreError(f"body larger than {MAX_BODY} bytes", 413)
                return m
            return await self.app(scope, limited, send)
        return await self.app(scope, receive, send)


class DataFiles(StaticFiles):
    async def get_response(self, path, scope):
        r = await super().get_response(path, scope)
        r.headers["Cache-Control"] = "no-cache"
        return r


FALLBACK_HTML = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>KnuckleSandwich</title><style>body{font:16px/1.5 system-ui;margin:2rem auto;max-width:42rem;padding:0 1rem;background:#111;color:#eee}a{color:#ffd23f}code{background:#222;padding:.1em .3em}</style>
<h1>KnuckleSandwich</h1><p>The server is running, but the studio has not been built yet (<code>studio/dist</code> is missing).
The data it will show is already here:</p><ul id=l><li>loading</li></ul>
<script>fetch('data/index.json').then(r=>r.json()).then(d=>{l.innerHTML=d.length?d.map(x=>'<li><b>'+x.design+'</b> head '+x.head+': <a href="data/'+x.design+'/'+x.head+'/manifest.json">manifest</a></li>').join(''):'<li>no designs yet: <code>knuckle new "..."</code></li>'}).catch(()=>l.innerHTML='<li>no data yet</li>')</script>"""


# ------------------------------------------------------------------ app
def create_app(store: Store | None = None) -> FastAPI:
    store = store or Store()
    store.build_dir.mkdir(parents=True, exist_ok=True)
    store.trim_events()
    store.refresh()
    jobs = Jobs(store)
    app = FastAPI(title="KnuckleSandwich", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store, app.state.jobs = store, jobs

    @app.exception_handler(StoreError)
    async def _store_err(_, e: StoreError):
        return JSONResponse({"error": str(e)}, status_code=e.code)

    def D(design: str) -> str:
        store.need(design)
        return design

    # ---- health
    @app.get("/api/health")
    def health():
        a = agent_run.status()
        return {"agent": a["available"], "agent_model": a["model"], "agent_note": a["why_not"], "version": __version__,
                "designs": len(store.designs()), "building": sum(1 for j in jobs.jobs.values() if j.state == "running" and j.kind == "build")}

    # ---- designs
    @app.get("/api/designs")
    def list_designs():
        return json.loads((store.build_dir / "index.json").read_text()) if (store.build_dir / "index.json").exists() else []

    @app.post("/api/designs")
    def new_design(body: NewDesign):
        if body.recipe not in recipes.names():
            raise StoreError(f"no recipe called '{body.recipe}'; there is {', '.join(recipes.names())}")
        name = store.create_design(body.brief, body.name, recipe=body.recipe)
        job = jobs.submit_new(name)
        return {"design": name, "job": job.id}

    @app.get("/api/designs/{design}")
    def get_design(design: str):
        d = D(design)
        i = store.load_intent(d)
        return {"design": d, "title": i.title, "brief": i.brief, "recipe": i.recipe, "draft": store.is_draft(d), "head": store.head_id(d), "asks": [a.model_dump() for a in i.asks],
                "requirements": i.requirements.model_dump(), "params": i.params, "locks": [l.model_dump() for l in i.locks],
                "variants": store.variants(d), "decisions": store.decisions(d)[-30:]}

    @app.post("/api/designs/{design}/push")
    def push(design: str, body: Push):
        """Send an open design back to work: the agent goes on until every check passes or its time is up."""
        d = D(design)
        if store.load_intent(d).recipe in REQUIREMENTS:
            raise StoreError("a design of this recipe is changed by proposing a variant")
        return {"design": d, "job": jobs.submit_push(d, body.text).id}

    @app.get("/api/tools")
    def toolbox():
        from .tools import broken, builtin
        return {"tools": [{"id": t.id, "title": t.title, "field": t.field, "engine": t.engine, "url": t.url, "installed": t.installed() or "", "install": t.install} for t in builtin().values()], "broken": broken()}

    @app.post("/api/designs/{design}/ask")
    def ask(design: str, body: Ask):
        d = D(design)
        if store.is_draft(d) and not body.thread:
            raise StoreError("this design has not been built yet; wait for the first build", 409)
        thread = body.thread
        if thread:
            store.thread(d, thread)
            if jobs.agent_busy(d, thread):
                raise StoreError("the agent is still answering this thread", 409)
        else:
            thread = store.add_thread(d, body.entity or f"design:{d}", body.text, None, body.variant, "engineer", "comment", "working")["id"]
        if body.thread:
            store.add_message(d, thread, body.text, "engineer", "comment", "", "working")
        job = jobs.submit_agent(d, thread, body.text, body.entity, body.variant, None)
        return {"job": job.id, "thread": thread}

    # ---- threads. The agent answers for our own designs. A comment on any other kind, such as a robot, is kept and stays open.
    @app.get("/api/designs/{design}/threads")
    def get_threads(design: str):
        return store.threads(design)

    @app.post("/api/designs/{design}/threads")
    def new_thread(design: str, body: NewThread):
        d, answers = design, store.answers(design)
        if answers:
            store.resolve(d, body.variant)
        t = store.add_thread(d, body.entity, body.text, body.anchor.model_dump(), body.variant, "engineer", "comment", "working" if answers else "open")
        if answers:
            jobs.submit_agent(d, t["id"], body.text, body.entity, body.variant, body.anchor.model_dump())
        return store.thread(d, t["id"])

    @app.post("/api/designs/{design}/threads/{tid}/messages")
    def add_message(design: str, tid: str, body: NewMessage):
        d = design
        t = store.thread(d, tid)
        if not store.answers(d):
            return store.add_message(d, tid, body.text, "engineer", "comment", "", "open")
        if jobs.agent_busy(d, tid):
            raise StoreError("the agent is still answering this thread", 409)
        store.add_message(d, tid, body.text, "engineer", "comment", "", "working")
        jobs.submit_agent(d, tid, body.text, t["entity"], t["variant"], t.get("anchor"))
        return store.thread(d, tid)

    @app.patch("/api/designs/{design}/threads/{tid}")
    def patch_thread(design: str, tid: str, body: ThreadPatch):
        return store.set_thread_status(design, tid, body.status)

    # ---- variants
    @app.get("/api/designs/{design}/compare")
    def compare(design: str, a: str = "head", b: str = "head"):
        d = D(design)
        return store.compare(d, store.resolve(d, a), store.resolve(d, b))

    @app.post("/api/designs/{design}/variants/{vid}/accept")
    def accept(design: str, vid: str):
        d = D(design)
        return store.accept(d, store.resolve(d, vid))

    @app.post("/api/designs/{design}/variants/{vid}/reject")
    def reject(design: str, vid: str):
        d = D(design)
        return store.reject(d, store.resolve(d, vid))

    @app.post("/api/designs/{design}/build")
    def build(design: str, body: BuildReq):
        d = D(design)
        if body.changes:
            rec = store.propose(d, body.changes, body.title, "", "engineer", body.parent)
        else:
            rec = store.variant(d, body.parent or "head")
        if rec["build"].get("state") == "done":
            j = jobs._new(kind="build", design=d, variant=rec["id"])
            jobs._set(j, "done", result={"variant": rec["id"], "ok": True, "cached": "already built"})
        else:
            j = jobs.submit_build(d, rec["id"], supersedable=bool(body.changes), finish_draft=store.is_draft(d) and rec["id"] == store.head_id(d))
        return {"job": j.id, "variant": rec["id"]}

    # ---- locks
    @app.post("/api/designs/{design}/locks")
    def add_lock(design: str, body: LockReq):
        l = store.add_lock(D(design), body.target, body.value, body.reason)
        return l.model_dump()

    @app.delete("/api/designs/{design}/locks/{target:path}")
    def del_lock(design: str, target: str):
        store.remove_lock(D(design), target)
        return {"removed": target}

    # ---- studies, jobs, events
    @app.get("/api/designs/{design}/studies")
    def studies(design: str):
        return store.studies(D(design))

    @app.get("/api/jobs")
    def list_jobs():
        return [j.view() for j in list(jobs.jobs.values())[-50:]]

    @app.get("/api/jobs/{jid}")
    def get_job(jid: str):
        return jobs.get(jid).view()

    @app.delete("/api/jobs/{jid}")
    def cancel_job(jid: str):
        return jobs.cancel(jid).view()

    @app.get("/api/events")
    async def events(request: Request, design: str | None = Query(default=None, pattern=NAME_RE.pattern), since: int | None = Query(default=None, ge=0),
                     last_event_id: str | None = Header(default=None)):
        try:
            pos = int(last_event_id) if last_event_id else (since if since is not None else store.events_end())
        except ValueError:
            pos = store.events_end()

        async def gen():
            nonlocal pos
            idle = 0.0
            yield "retry: 3000\n\n"
            while True:
                if await request.is_disconnected():
                    return
                evs, new = store.events_since(pos)
                for end, e in evs:
                    if design is None or e.get("design") in (design, None):
                        yield f"id: {end}\ndata: {json.dumps(e, ensure_ascii=False)}\n\n"
                if evs:
                    pos, idle = new, 0.0
                    continue
                pos = new if new < pos else pos
                await asyncio.sleep(0.25)
                idle += 0.25
                if idle >= 15:
                    idle = 0.0
                    yield ": keep-alive\n\n"
        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"})

    @app.get("/api/{rest:path}")
    def api_404(rest: str):
        return JSONResponse({"error": f"no such endpoint api/{rest}"}, status_code=404)

    # ---- static: data from build/, studio from studio/dist
    @app.get("/data/{design}/threads.json")
    def threads_file(design: str):
        """The comments themselves. The copy in build/ is for a studio without a server, and goes when build/ is thrown away."""
        return store.threads(design)

    app.mount("/data", DataFiles(directory=store.build_dir), name="data")
    if (STUDIO_DIST / "index.html").exists():
        app.mount("/", StaticFiles(directory=STUDIO_DIST, html=True), name="studio")
    else:
        @app.get("/", response_class=HTMLResponse)
        def home():
            return FALLBACK_HTML
    return Guard(app)  # type: ignore[return-value]


def serve(port: int = 8803, store: Store | None = None) -> None:
    """Run the server. Loopback only: there is deliberately no host option."""
    import uvicorn
    app = create_app(store)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning", access_log=False,
                timeout_graceful_shutdown=5)   # an open /api/events stream never ends by itself
