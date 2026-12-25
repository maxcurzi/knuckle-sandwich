"""Drive `claude -p` as the design agent, isolated to our MCP tools (flags measured in bench/agentic/RESULT.md). loop.py is the part that does not give up.

* no built-in tools except, for a design from a brief, web search and fetch (KNUCKLE_AGENT_WEB=off turns them off); only the knuckle MCP server (`--strict-mcp-config`), no user/project settings or hooks
  (`--setting-sources ""`), no slash commands or skills (`--disable-slash-commands`), our own system prompt;
* one claude session per comment thread (`--resume <session id>`, same working directory every time);
* the prompt goes in on stdin, never on the command line, so comment text can never be read as an option;
* text and tool calls stream out as events; a timeout kills the whole process group;
* if `claude` is not installed or not logged in the result says so and nothing else is affected.
"""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .. import engine
from ..schema import REQUIREMENTS
from ..store import Store, StoreError
from . import prompt
from .tools import ROLES

DEFAULT_MODEL = "opus"        # an alias of the claude command, so it never goes out of date
SERVER = "knuckle"
WEB = ("WebSearch", "WebFetch")


@dataclass
class RunResult:
    ok: bool
    text: str = ""
    error: str = ""
    session_id: str = ""
    cost_usd: float | None = None
    seconds: float = 0.0
    tools: list[str] = field(default_factory=list)
    timed_out: bool = False
    posted: bool = False       # the agent itself posted its answer with the reply tool
    why: str = ""              # for a failure: no_agent | time | money | cancelled | login | error


def claude_path() -> str | None:
    p = os.environ.get("KNUCKLE_CLAUDE") or shutil.which("claude")
    return p if p and os.access(p, os.X_OK) else None


def status() -> dict:
    p = claude_path()
    return {"available": bool(p), "path": p or "", "model": os.environ.get("KNUCKLE_AGENT_MODEL", DEFAULT_MODEL),
            "why_not": "" if p else "the `claude` command was not found on PATH (set KNUCKLE_CLAUDE to its path)"}


def _agent_dir(store: Store) -> Path:
    d = store.root / ".cache" / "agent"
    d.mkdir(parents=True, exist_ok=True)
    return d


def web_on() -> bool:
    return os.environ.get("KNUCKLE_AGENT_WEB", "on").lower() not in ("off", "0", "no")


def _mcp_config(store: Store, design: str, thread: str, variant: str, entity: str, run_id: str, role: str) -> Path:
    pp = os.pathsep.join(x for x in (str(engine.ROOT), os.environ.get("PYTHONPATH", "")) if x)
    env = {"PYTHONPATH": pp, "KNUCKLE_HOME": str(store.root), "KNUCKLE_DESIGN": design, "KNUCKLE_THREAD": thread,
           "KNUCKLE_VARIANT": variant, "KNUCKLE_ENTITY": entity, "KNUCKLE_RUN": run_id, "KNUCKLE_ROLE": role,
           "PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", "")}
    for k in ("TMPDIR", "KNUCKLE_CACHE", "KNUCKLE_STAGE_MODULES", "KNUCKLE_MAX_PROPOSALS", "KNUCKLE_SANDBOX", "KNUCKLE_SANDBOX_BIND", "KNUCKLE_QUICK_S", "KNUCKLE_FULL_S", "PYTHONDONTWRITEBYTECODE"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    cfg = {"mcpServers": {SERVER: {"command": sys.executable, "args": ["-m", "knuckle.agent.mcp_server"], "env": env}}}
    p = _agent_dir(store) / f"{run_id}.mcp.json"
    p.write_text(json.dumps(cfg))
    return p


def _short(obj, n=300) -> str:
    s = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, default=str)
    return s if len(s) <= n else s[:n] + "..."


def _brief(args: dict) -> str:
    """The arguments of a tool call for the log: a program is long, its size says enough."""
    return _short({k: f"{len(v.splitlines())} lines" if isinstance(v, str) and len(v) > 200 else v for k, v in args.items()} if isinstance(args, dict) else args)


def run(store: Store, design: str, message: str, *, thread: str = "", variant: str = "head", entity: str = "",
        job: str = "", timeout: float | None = None, model: str | None = None, new_session: bool = False,
        on_event: Callable[[dict], None] | None = None, cancel: threading.Event | None = None,
        role: str = "", quiet: bool = False, resume: str = "", budget: float | None = None) -> RunResult:
    """One agent turn. Never raises for agent-side problems: they come back in RunResult.error.
    A comment has a thread, and its answer is posted there. A `quiet` turn is a part of longer work (loop.py): nothing is posted, `resume` names the session to go on with."""
    role = role or ("recipe" if store.load_intent(design).recipe in REQUIREMENTS else "answer")
    t0 = time.time()
    timeout = float(timeout or os.environ.get("KNUCKLE_AGENT_TIMEOUT", 420))
    st = status()

    def ev(kind: str, **kw):
        e = {"type": "agent", "design": design, "thread": thread, "job": job, "role": role, "kind": kind, **kw}
        store.emit(e)
        if on_event:
            on_event(e)

    def fail(msg: str, why: str = "error", **kw) -> RunResult:
        ev("error", text=msg)
        if thread and not quiet:
            with contextlib.suppress(StoreError):
                store.add_message(design, thread, f"I could not answer this: {msg}", "knuckle", "explain", "", "open")
        kw.setdefault("seconds", round(time.time() - t0, 2))
        return RunResult(False, error=msg, why=why, **kw)

    ev("start")
    if not st["available"]:
        return fail(f"The design agent is not available: {st['why_not']}. Everything else still works (build, checks, studio).", "no_agent")

    if thread and not quiet:
        with contextlib.suppress(StoreError):
            store.set_thread_status(design, thread, "working")
        n_before = len(store.thread(design, thread)["messages"])
    else:
        n_before = 0
    sid = None if new_session else resume if quiet else store.session_id(design, thread) if thread else None
    run_id = uuid.uuid4().hex[:10]
    cfg = _mcp_config(store, design, thread, variant, entity, run_id, role)
    web = WEB if role in ("designer", "reviewer") and web_on() else ()
    allowed = ",".join([*(f"mcp__{SERVER}__{n}" for n in ROLES[role]), *web])
    system = {"designer": prompt.designer, "reviewer": prompt.reviewer}.get(role, lambda: prompt.SYSTEM)()
    cmd = [st["path"], "-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
           "--mcp-config", str(cfg), "--strict-mcp-config", "--tools", ",".join(web), "--allowedTools", allowed,
           "--setting-sources", "", "--disable-slash-commands", "--model", model or st["model"],
           "--system-prompt", system, "--max-budget-usd", f"{budget:.2f}" if budget else os.environ.get("KNUCKLE_AGENT_BUDGET_USD", "3")]
    if sid:
        cmd += ["--resume", sid]
    env = {k: v for k, v in os.environ.items() if not k.startswith("KNUCKLE_AGENT_")}
    env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] = "1"
    env.setdefault("MCP_TOOL_TIMEOUT", "2700000")          # a full build with slow tools can take minutes
    env.setdefault("MAX_MCP_OUTPUT_TOKENS", "40000")

    errlog = _agent_dir(store) / f"{run_id}.stderr"
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=open(errlog, "wb"), text=True,
                            cwd=_agent_dir(store), env=env, start_new_session=True)
    state = {"timed_out": False, "cancelled": False}

    def kill():
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGTERM)
        time.sleep(3)
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)

    done = threading.Event()

    def watchdog():
        while not done.wait(0.5):
            if time.time() - t0 > timeout:
                state["timed_out"] = True
                kill()
                return
            if cancel is not None and cancel.is_set():
                state["cancelled"] = True
                kill()
                return
    threading.Thread(target=watchdog, daemon=True).start()
    try:
        proc.stdin.write(message)
        proc.stdin.close()
    except BrokenPipeError:
        pass

    final, buf, last_flush, tools, names, result = "", "", time.time(), [], {}, {}
    sess = ""

    def flush():
        nonlocal buf, last_flush
        if buf:
            ev("text", text=buf)
            buf, last_flush = "", time.time()
    try:
        for line in proc.stdout:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            t = d.get("type")
            if t == "system" and d.get("subtype") == "init":
                sess = d.get("session_id", sess)
            elif t == "stream_event":
                e = d.get("event", {})
                if e.get("type") == "content_block_delta" and e.get("delta", {}).get("type") == "text_delta":
                    buf += e["delta"]["text"]
                    if time.time() - last_flush > 0.15 or "\n" in e["delta"]["text"]:
                        flush()
            elif t == "assistant":
                flush()
                for c in d.get("message", {}).get("content", []):
                    if c.get("type") == "tool_use":
                        n = c["name"].removeprefix(f"mcp__{SERVER}__")
                        names[c["id"]] = n
                        tools.append(n)
                        ev("tool", name=n, input=_brief(c.get("input", {})))
            elif t == "user":
                for c in d.get("message", {}).get("content", []) if isinstance(d.get("message", {}).get("content"), list) else []:
                    if c.get("type") == "tool_result":
                        body = c.get("content")
                        if isinstance(body, list):
                            body = " ".join(x.get("text", "") for x in body if isinstance(x, dict))
                        ev("tool_result", name=names.get(c.get("tool_use_id"), ""), ok=not c.get("is_error"), text=_short(body or "", 240))
            elif t == "result":
                result = d
                sess = d.get("session_id", sess)
        flush()
    finally:
        proc.wait()
        done.set()
    secs = round(time.time() - t0, 2)
    errtxt = ""
    with contextlib.suppress(OSError):
        errtxt = errlog.read_text()[-400:]
    with contextlib.suppress(OSError):
        errlog.unlink()
        cfg.unlink()
    cost = result.get("total_cost_usd")
    final = (result.get("result") or "").strip()

    if state["timed_out"]:
        return fail(f"The agent did not finish within {int(timeout)} s and was stopped. Ask again with a narrower question.", "time", seconds=secs, tools=tools, timed_out=True, session_id=sess)
    if state["cancelled"]:
        return fail("Stopped.", "cancelled", seconds=secs, tools=tools, session_id=sess)
    if not result or result.get("is_error"):
        msg = final or errtxt.strip() or f"claude exited with code {proc.returncode} and no result"
        if sid and ("No conversation found" in msg or ("session" in msg.lower() and "not found" in msg.lower())):
            ev("log", text="earlier session is gone, starting a new one")
            return run(store, design, message, thread=thread, variant=variant, entity=entity, job=job, timeout=timeout,
                       model=model, new_session=True, on_event=on_event, cancel=cancel, role=role, quiet=quiet, budget=budget)
        low, why = msg.lower(), "error"
        if result.get("subtype") == "error_max_budget_usd" or "budget" in low:
            why, msg = "money", msg if final else "The money set aside for this run is spent."
        if "login" in low or "authenticat" in low or "api key" in low:
            why = "login"
            msg = f"The `claude` command is not logged in ({msg[:160]}). Run `claude` once in a terminal and log in."
        return fail(msg[:600], why, seconds=secs, tools=tools, session_id=sess, cost_usd=cost)

    if quiet:
        ev("done", text=final, seconds=secs, cost_usd=cost, tools=tools)
        return RunResult(True, text=final, session_id=sess, cost_usd=cost, seconds=secs, tools=tools)
    if thread and sess:
        store.set_session_id(design, thread, sess)
    posted = bool(thread) and len(store.thread(design, thread)["messages"]) > n_before
    if thread and not posted and final:
        # the agent answered in plain text instead of calling reply: never leave the engineer without an answer
        store.add_message(design, thread, final, "knuckle", "explain", "", "answered")
        posted = True
    ev("done", text=final, seconds=secs, cost_usd=cost, tools=tools)
    return RunResult(True, text=final, session_id=sess, cost_usd=cost, seconds=secs, tools=tools, posted=posted)


# ------------------------------------------------------------------ entry points used by the server and the CLI
def ask(store: Store, design: str, text: str, *, thread: str = "", entity: str = "", variant: str = "head", anchor: dict | None = None,
        job: str = "", on_event=None, cancel=None, timeout=None) -> tuple[str, RunResult]:
    """Answer a comment. Creates the thread when none is given. Returns (thread id, result)."""
    if not thread:
        thread = store.add_thread(design, entity or f"design:{design}", text, anchor, variant, "engineer", "comment", "working")["id"]
    else:
        t = store.thread(design, thread)
        entity = entity or t["entity"]
        if not t["messages"] or t["messages"][-1]["text"] != text or t["messages"][-1]["author"] != "engineer":
            store.add_message(design, thread, text, "engineer", "comment", "", "working")
    vid = store.resolve(design, variant)
    title = ""
    with contextlib.suppress(Exception):
        m = store.manifest(design, vid)
        if m and entity:
            from ..store import EntityGraph
            title = EntityGraph(m).title(entity)
            title = "" if title == entity else title
    msg = prompt.comment_message(design, vid, entity, title, anchor, thread, text)
    return thread, run(store, design, msg, thread=thread, variant=vid, entity=entity, job=job, on_event=on_event, cancel=cancel, timeout=timeout)


def note_no_agent(store: Store, design: str) -> str:
    """Without the agent the brief cannot be read: record that plainly in a thread and return its id."""
    st = status()
    intent = store.load_intent(design)
    t = store.add_thread(design, f"design:{design}", intent.brief, None, "head", "engineer", "comment", "working")
    if intent.recipe in REQUIREMENTS:
        what = "built the DEFAULT requirements instead. Edit the requirements and rebuild, or start the agent and describe it again."
    else:
        what = f"nothing is designed yet. Start the agent and ask again, or write designs/{design}/program/design.py yourself (docs/DESIGNS.md) and build it."
    store.add_message(design, t["id"], f"The design agent is not available here ({st['why_not']}), so I could not read your brief and " + what, "knuckle", "explain", "", "answered")
    return t["id"]


def new_design(store: Store, design: str, *, job: str = "", on_event=None, cancel=None, timeout=None) -> tuple[str, RunResult]:
    """From a brief to a design. A recipe with fixed requirements takes one turn; an open design is worked on until it holds (loop.py)."""
    intent = store.load_intent(design)
    thread = store.add_thread(design, f"design:{design}", intent.brief, None, "head", "engineer", "comment", "working")["id"]
    if intent.recipe not in REQUIREMENTS:
        from . import loop
        res = loop.work(store, design, thread, job=job, on_event=on_event, cancel=cancel)
        if store.load_intent(design).recipe not in REQUIREMENTS:
            return thread, res
    msg = prompt.new_design_message(design, intent.brief, thread)
    return thread, run(store, design, msg, thread=thread, job=job, on_event=on_event, cancel=cancel,
                       timeout=timeout or float(os.environ.get("KNUCKLE_AGENT_TIMEOUT", 600)))


def push(store: Store, design: str, text: str = "", *, job: str = "", on_event=None, cancel=None, limits=None) -> tuple[str, RunResult]:
    """Send an open design back to work, with or without a word from the engineer."""
    from . import loop
    if not store.is_draft(design):
        store.reopen(design)
    thread = store.add_thread(design, f"design:{design}", text or "Keep going.", None, "head", "engineer", "comment", "working")["id"]
    return thread, loop.work(store, design, thread, job=job, on_event=on_event, cancel=cancel, limits=limits, more=text or "Keep going until every check passes.")
