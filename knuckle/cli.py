"""`knuckle`: the command line. Compact output, live stage progress, works with or without the agent and the server.

  knuckle new "<brief>"            one prompt in: the agent designs, builds, fails and tries again until every check passes
  knuckle push [design] ["..."]    send a design back to work, with or without a word from you
  knuckle search [design]          brute force: thousands of versions of the quick part of a design
  knuckle tools [check|help]       the engineering tools, their textbook checks, and how to call them
  knuckle build [design] [--set key=value ...]   build the accepted design, or a variant with changes
  knuckle ask "<question>"         talk to the agent about the design (explain, study or proposal)
  knuckle status [design]          designs, variants, checks, open threads
  knuckle why <entity>             what an element is, what feeds it, what it affects (no agent needed)
  knuckle open [design]            start the server if needed and show the studio URL
  knuckle serve                    run the server on 127.0.0.1
  knuckle doctor                   tool versions
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import importlib.metadata as md
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

from . import __version__, engine, recipes
from .agent import run as agent_run
from .schema import REQUIREMENTS
from .store import EntityGraph, Store, StoreError, intent_id

DEFAULT_PORT = 8803

# ------------------------------------------------------------------ terminal
TTY = sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def sgr(code: str):
    return (lambda s: f"\x1b[{code}m{s}\x1b[0m") if TTY else (lambda s: str(s))


bold, dim, red, green, yellow, cyan, mag = sgr("1"), sgr("2"), sgr("31"), sgr("32"), sgr("33"), sgr("36"), sgr("35")
STATUS_MARK = {"pass": green("pass"), "warn": yellow("warn"), "fail": red("FAIL"), "unknown": dim("????")}


def width() -> int:
    return max(60, min(shutil.get_terminal_size((100, 24)).columns, 120))


def clip(s: str, n: int) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1] + "…"


def num(v) -> str:
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float):
        return f"{v:.4g}"
    return str(v)


def say(*a):
    print(*a, flush=True)


def die(msg: str, code: int = 1):
    print(red("error: ") + msg, file=sys.stderr)
    sys.exit(code)


# ------------------------------------------------------------------ live stage progress
class Progress:
    """One line per stage. On a terminal the block redraws in place with a spinner and a running clock;
    in a pipe or a log each finished stage prints one plain line."""

    FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

    def __init__(self, stages: list[str] | None = None):
        self.order: list[str] = list(stages or [])
        self.state: dict[str, dict] = {s: {"s": "queued"} for s in self.order}
        self.lock = threading.Lock()
        self.drawn = 0
        self.t0 = time.time()
        self.stop = threading.Event()
        self.t = threading.Thread(target=self._tick, daemon=True)
        if TTY:
            self.t.start()

    def _line(self, name: str, st: dict, frame: int) -> str:
        s = st["s"]
        w = max([len(n) for n in self.order] + [8])
        if s == "running":
            return f"  {cyan(self.FRAMES[frame % 10])} {name:<{w}}  {dim(f'{time.time() - st['t']:.1f}s')}"
        if s == "done":
            return f"  {green('✓')} {name:<{w}}  {st['sec']:.2f}s"
        if s == "cached":
            return f"  {dim('↺')} {name:<{w}}  {dim('cached')}"
        if s == "failed":
            return f"  {red('✗')} {name:<{w}}  {red(clip(st.get('err', ''), width() - w - 8))}"
        if s == "skipped":
            return f"  {yellow('–')} {name:<{w}}  {dim('skipped: an earlier stage failed')}"
        return f"  {dim('·')} {dim(name)}"

    def _draw(self, frame=0):
        if not TTY:
            return
        with self.lock:
            out = [self._line(n, self.state[n], frame) for n in self.order]
            if self.drawn:
                sys.stdout.write(f"\x1b[{self.drawn}A")
            sys.stdout.write("".join(f"\x1b[2K{l}\n" for l in out))
            sys.stdout.flush()
            self.drawn = len(out)

    def _tick(self):
        f = 0
        while not self.stop.wait(0.1):
            f += 1
            self._draw(f)

    def event(self, e: dict):
        if e.get("type") == "log" and e.get("stage") not in (None, "-") and not TTY:
            return
        if e.get("type") != "stage":
            return
        name, s = e["stage"], e["state"]
        with self.lock:
            if name not in self.state:
                self.order.append(name)
                self.state[name] = {"s": "queued"}
            st = self.state[name]
            if s == "running":
                st.update(s="running", t=time.time())
            elif s == "done":
                st.update(s="done", sec=e.get("seconds", 0))
            elif s in ("cached", "skipped"):
                st.update(s=s)
            elif s == "failed":
                st.update(s="failed", err=e.get("error", ""))
        if TTY:
            self._draw()
        else:
            line = self._line(name, st, 0)
            if st["s"] != "running":
                say(line)

    def close(self):
        self.stop.set()
        if TTY:
            self._draw()


def tail_events(store: Store, handler, stop: threading.Event, design: str | None = None) -> threading.Thread:
    """Relay events written by other processes (the agent's MCP subprocess) while we wait."""
    pos = store.events_end()

    def loop():
        nonlocal pos
        while not stop.is_set():
            evs, pos = store.events_since(pos)
            for _, e in evs:
                if design is None or e.get("design") == design:
                    handler(e)
            stop.wait(0.15)
    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return t


# ------------------------------------------------------------------ helpers
def store_() -> Store:
    return Store()


def pick_design(st: Store, arg: str | None, quiet=False) -> str:
    d = arg or os.environ.get("KNUCKLE_DESIGN")
    if d:
        try:
            st.need(d)
        except StoreError as e:
            die(str(e))
        return d
    d = st.default_design()
    if not d:
        die('no design yet. Start one with:  knuckle new "<what you want to build>"')
    if len(st.designs()) > 1 and not quiet:
        say(dim(f"(using design '{d}', the most recently changed; pass a name to choose)"))
    return d


def parse_sets(items: list[str]) -> dict:
    out = {}
    for it in items or []:
        if "=" not in it:
            die(f"--set wants key=value, got '{it}'")
        k, v = it.split("=", 1)
        try:
            val = json.loads(v)
        except ValueError:
            val = v
        out[k.strip()] = val
    return out


def print_summary(st: Store, d: str, vid: str, rec: dict | None = None):
    rec = rec or st.variant(d, vid)
    m = st.manifest(d, vid)
    b = rec.get("build", {})
    if not m:
        say(red("no manifest was produced") + (f": {b.get('error')}" if b.get("error") else ""))
        return
    checks = m.get("checks", [])
    cnt = {k: sum(1 for c in checks if c["status"] == k) for k in ("pass", "warn", "fail", "unknown")}
    say("")
    say(f"{bold(rec.get('title') or d)}  {dim('variant')} {cyan(vid)}  {dim(rec.get('status', ''))}")
    mets = m.get("metrics", {})
    if mets:
        keys = [k for k in mets if k != "release_ok"]
        cols = 2 if width() >= 90 else 1
        rows = [f"{k:<24}{num(mets[k]):>10}" for k in keys]
        for i in range(0, len(rows), cols):
            say("  " + "   ".join(rows[i:i + cols]))
    say(f"  checks: {green(str(cnt['pass']) + ' pass')}  {yellow(str(cnt['warn']) + ' warn')}  {red(str(cnt['fail']) + ' fail')}  {dim(str(cnt['unknown']) + ' unknown')}")
    for c in [c for c in checks if c["status"] == "fail"][:8]:
        lim = f" (limit {num(c['limit'])})" if c.get("limit") is not None else ""
        say(f"    {STATUS_MARK['fail']} {c['title']}: {num(c['value']) if c.get('value') is not None else '?'} {c.get('unit', '')}{lim}")
    ro = mets.get("release_ok")
    if ro is not None:
        say("  " + (green("release ok: every check passes and every stage built") if ro else yellow("not releasable yet: see the failing checks and stages")))
    if not b.get("ok", True):
        say("  " + red("build problems: ") + clip(b.get("error", ""), width() - 20))
    say(dim(f"  built in {b.get('seconds', '?')}s  ·  build/{d}/{vid}/manifest.json"))


def print_compare(cmp: dict):
    say("")
    say(bold("before → after"))
    for k, v in cmp["metrics"].items():
        if v["delta"] in (None, 0) or k == "release_ok":
            continue
        arrow = f"{num(v['before'])} → {num(v['after'])}"
        pct = f"  ({v['pct']:+.1f}%)" if v["pct"] is not None else ""
        say(f"  {k:<24}{arrow}{dim(pct)}")
    for c in cmp["checks_changed"][:12]:
        a, b = c["before"], c["after"]
        say(f"  {c['title'][:44]:<44} {STATUS_MARK.get((a or {}).get('status', 'unknown'))} → {STATUS_MARK.get((b or {}).get('status', 'unknown'))}")
    if cmp["newly_failing"]:
        say("  " + red("now failing: ") + ", ".join(cmp["newly_failing"]))
    if cmp["newly_passing"]:
        say("  " + green("now passing: ") + ", ".join(cmp["newly_passing"]))


def stage_order(graph, names) -> list[str]:
    done, out = set(), []
    names = set(names)
    while names - done:
        for n in sorted(names - done):
            if all(d in done or d not in names for d in graph.stages[n].deps):
                out.append(n)
                done.add(n)
    return out


def do_build(st: Store, d: str, vid: str, targets=None, workers=4) -> dict:
    recipe = st.recipe(d)
    graph = recipe.graph
    for e in recipe.errors:
        say(yellow("stage not loaded: ") + e)
    if not graph.stages:
        die("no stages are registered yet, so there is nothing to build")
    tg = targets or (["pack"] if "pack" in graph.stages else list(graph.stages))
    bad = [t for t in tg if t not in graph.stages]
    if bad:
        die(f"unknown stage {', '.join(bad)}; registered: {', '.join(graph.stages)}")
    p = Progress(stage_order(graph, graph.closure(tg)))
    p._draw()
    try:
        return st.build(d, vid, on_event=p.event, targets=targets, workers=workers)
    finally:
        p.close()


# ------------------------------------------------------------------ agent in the terminal
def run_agent_cli(st: Store, d: str, fn, *a, **kw):
    """Run an agent entry point, rendering its tool calls and any build progress it triggers."""
    prog = Progress([])
    stop = threading.Event()
    streamed = []

    def on_agent(e: dict):
        k = e.get("kind")
        if k == "tool":
            say(dim(f"  ⚙ {e['name']} {clip(e.get('input', ''), width() - len(e['name']) - 8)}"))
        elif k == "tool_result" and not e.get("ok"):
            say(red(f"    ✗ {e.get('name', '')}: ") + clip(e.get("text", ""), width() - 20))

    def on_other(e: dict):
        if e.get("type") == "stage":
            prog.event(e)
        elif e.get("type") == "agent":
            on_agent(e)

    tail_events(st, on_other, stop, d)
    try:
        return fn(st, d, *a, **kw), "".join(streamed)
    finally:
        time.sleep(0.4)
        stop.set()
        prog.close()


def show_thread_answer(st: Store, d: str, tid: str, streamed: str):
    t = st.thread(d, tid)
    msgs = [m for m in t["messages"] if m["author"] == "knuckle"]
    if not msgs:
        return
    m = msgs[-1]
    say("")
    if m["text"].strip() == streamed.strip():
        return
    say(bold(f"knuckle ({m['kind']})") + (dim(f"  ref {m['ref']}") if m.get("ref") else ""))
    for para in m["text"].split("\n"):
        say("  " + para)


# ------------------------------------------------------------------ commands
def _limits(a):
    from .agent.loop import Limits
    l = Limits.from_env()
    l.minutes, l.usd, l.rounds = a.minutes or l.minutes, a.usd or l.usd, a.rounds or l.rounds
    for k, v in (("MINUTES", l.minutes), ("USD", l.usd), ("ROUNDS", l.rounds)):
        os.environ[f"KNUCKLE_DESIGN_{k}"] = str(v)
    return l


def _after_work(st: Store, name: str, thread: str, res, streamed: str):
    show_thread_answer(st, name, thread, streamed)
    tried = st.attempts(name)
    if tried:
        say(dim(f"\n  {len(tried)} attempts, {sum(a['variants_tried'] for a in tried):,} versions tried in searches, {res.seconds / 60:.0f} min" + (f", ${res.cost_usd:.2f}" if res.cost_usd else "")))
    if not res.ok:
        say(yellow(f"  not there yet. Go on with:  knuckle push {name}"))


def cmd_new(a):
    st = store_()
    name = st.create_design(a.brief, a.name, recipe=a.recipe)
    say(f"{bold('new design')} {cyan(name)}  {dim('designs/' + name + '/')}")
    ag, fixed = agent_run.status(), a.recipe in REQUIREMENTS
    lim = _limits(a)
    if ag["available"]:
        say(dim(f"  agent: {ag['model']}. " + ("It reads the brief, sets requirements, states assumptions, builds." if fixed else f"It designs until every check passes, for at most {lim.minutes:g} minutes.")))
        (thread, res), streamed = run_agent_cli(st, name, agent_run.new_design)
        _after_work(st, name, thread, res, streamed)
        if not res.ok:
            if st.is_draft(name) and fixed:
                say(yellow("  The design exists with default requirements. Edit designs/%s/design.toml and run: knuckle build %s" % (name, name)))
            sys.exit(2)
    else:
        say(yellow(f"  agent not available ({ag['why_not']})."))
        agent_run.note_no_agent(st, name)
        if not fixed:
            say(yellow(f"  Nothing is designed yet. Write designs/{name}/program/design.py (docs/DESIGNS.md), then: knuckle build {name}"))
            sys.exit(2)
        say(yellow("  Building the DEFAULT requirements (the brief was not read). Edit designs/%s/design.toml and rebuild." % name))
        rec = do_build(st, name, "head")
        if rec["build"].get("ok"):
            st.finish_draft(name)
    if not st.is_draft(name):
        print_summary(st, name, st.head_id(name))
    say(dim(f"\n  next:  knuckle why <entity>   knuckle ask \"...\"   knuckle open {name}"))


def cmd_push(a):
    st = store_()
    d, text = a.design, a.text
    if d and d not in st.designs() and not text:                      # knuckle push "make it lighter"
        d, text = None, d
    d = pick_design(st, d)
    if st.load_intent(d).recipe in REQUIREMENTS:
        die("a design of this recipe is changed with  knuckle ask  or  knuckle build --set")
    ag = agent_run.status()
    if not ag["available"]:
        die(f"the design agent is not available: {ag['why_not']}")
    (thread, res), streamed = run_agent_cli(st, d, agent_run.push, text or "", limits=_limits(a))
    _after_work(st, d, thread, res, streamed)
    if not res.ok:
        sys.exit(2)


def cmd_search(a):
    """The search the agent uses, by hand. Changes nothing unless --apply, which proposes the best version as a variant."""
    from .recipes.open import program
    st = store_()
    d = pick_design(st, a.design)
    i = st.load_intent(d)
    if i.recipe in REQUIREMENTS:
        die("only an open design, written as a program, can be searched this way")
    goal = [dict(key=a.minimise or a.maximise, sense="min" if a.minimise else "max", weight=1.0)] if a.minimise or a.maximise else []
    try:
        doc, _ = program.run(i, "search", seconds=a.seconds, goal=goal, fixed=[l.target for l in i.locks] + [f"param:{k.removeprefix('param:')}" for k in a.keep], timeout=a.seconds * 2 + 60, log=lambda s: say(dim("  " + s)))
    except program.ProgramError as e:
        die(str(e))
    say(f"{bold(format(doc['tried'], ','))} versions in {doc.get('seconds', 0):.0f} s, {doc['passed']:,} pass every check" + (f"  {dim(doc['note'])}" if doc.get("note") else ""))
    for b in doc["best"][:5]:
        say(f"  {green('passes') if b['missing'] == 0 else red('misses')}  goal {num(b['goal'])}  {', '.join(f'{k}={num(v)}' for k, v in b['set'].items())}" + (f"  {red(', '.join(b['fails'][:4]))}" if b["fails"] else ""))
    for x in (doc.get("stopped_by") or [])[:6]:
        say(dim(f"  {x['check']} stops {x['share']:.0%} of them"))
    if doc.get("at_the_end_of_its_range"):
        say(yellow(f"  at the end of their range: {', '.join(doc['at_the_end_of_its_range'])}"))
    if a.apply and doc["best"] and doc["best"][0]["set"]:
        rec = st.propose(d, {f"param:{k}": v for k, v in doc["best"][0]["set"].items()}, "Best of a search", f"best of {doc['tried']} versions", "engineer")
        say(f"\n{bold('variant')} {cyan(rec['id'])}")
        print_summary(st, d, rec["id"], do_build(st, d, rec["id"]))


def cmd_tools(a):
    from . import tools as T
    all_ = T.builtin()
    for k, v in T.broken().items():
        say(red(f"✗ {k}") + f"  {v}")
    pick = [all_[i] if i in all_ else die(f"there is no tool '{i}'. There is {', '.join(all_)}") for i in a.id] or list(all_.values())
    if a.what == "help":
        for t in pick:
            say(bold(t.title) + dim(f"  {t.engine} {t.installed() or 'not installed'}, {t.licence}, {t.url}") + "\n" + t.manual() + "\n")
        return
    if a.what == "list":
        for t in sorted(pick, key=lambda t: (t.field, t.id)):
            v = t.installed()
            say(f"  {green('✓') if v else yellow('–')} {t.id:<11}{t.title:<58}{dim(t.engine + (' ' + v if v else '. ' + t.install))}")
        return
    bad = 0
    for t in pick:
        r = T.check(t)
        good = sum(c["ok"] for c in r["cases"])
        state = green("✓") if r["ok"] else yellow("–") if not r["version"] else red("✗")
        bad += bool(r["version"]) and not r["ok"]
        say(f"  {state} {t.id:<11}{good}/{len(r['cases'])} cases right  {dim(str(r['seconds']) + ' s  ' + (r['error'] or t.engine + ' ' + r['version']))}")
        for c in r["cases"]:
            if not c["ok"] or a.verbose:
                say(f"      {'  ' if c['ok'] else red('✗ ')}{c['what']}: {num(c['got'])} {c['unit']}, should be {num(c['want'])} within {c['tol']:.1%}  {dim(c['source'])}")
    if bad:
        sys.exit(1)


def cmd_build(a):
    st = store_()
    d = pick_design(st, a.design)
    sets = parse_sets(a.set)
    if sets:
        try:
            rec = st.propose(d, sets, a.title or "", "", "engineer")
        except StoreError as e:
            die(str(e))
        if rec["id"] == st.head_id(d):
            say(dim("those values are what the accepted design already has: building the accepted design"))
        else:
            say(f"{bold('variant')} {cyan(rec['id'])}  {dim(', '.join(f'{k}={v}' for k, v in rec['changes'].items()))}")
        vid = rec["id"]
    else:
        vid = st.head_id(d)
    try:
        rec = do_build(st, d, vid, a.stage or None, a.workers)
    except StoreError as e:
        die(str(e))
    print_summary(st, d, vid, rec)
    if sets and vid != st.head_id(d) and rec["build"].get("ok") and st.manifest(d, st.head_id(d)):
        print_compare(st.compare(d, st.head_id(d), vid))
    if a.accept and rec["build"].get("ok"):
        st.accept(d, vid)
        say(green("accepted: this is now the design"))
    elif sets and vid != st.head_id(d):
        say(dim(f"\n  accept with:  knuckle accept {vid}   (or reject with: knuckle reject {vid})"))
    if not rec["build"].get("ok"):
        sys.exit(2)


def cmd_accept(a, reject=False):
    st = store_()
    d = pick_design(st, a.design, quiet=True)
    if not reject and a.variant in ("head", st.head_id(d)) and st.is_draft(d):
        if not st.variant(d, "head")["build"].get("ok"):
            die("this draft has no build that worked yet")
        st.finish_draft(d)
        say(green("accepted ") + cyan(st.head_id(d)))
        return
    try:
        rec = st.reject(d, a.variant) if reject else st.accept(d, a.variant)
    except StoreError as e:
        die(str(e))
    say((yellow("rejected ") if reject else green("accepted ")) + cyan(rec["id"]))


def cmd_ask(a):
    st = store_()
    d = pick_design(st, a.design)
    if st.is_draft(d):
        die("this design has not been built yet: run  knuckle build")
    ag = agent_run.status()
    if not ag["available"]:
        die(f"the design agent is not available: {ag['why_not']}. The other commands still work.")
    (r, streamed) = run_agent_cli(st, d, agent_run.ask, a.text, thread=a.thread or "", entity=a.entity or "", variant=a.variant)
    tid, res = r
    if not res.ok:
        die(res.error, 2)
    show_thread_answer(st, d, tid, streamed)
    say(dim(f"\n  thread {tid}  ·  {res.seconds}s" + (f"  ·  ${res.cost_usd:.3f}" if res.cost_usd else "")))


def cmd_status(a):
    st = store_()
    ag = agent_run.status()
    if not a.design and not st.designs():
        say("no designs yet.  " + dim('knuckle new "<brief>"'))
        say(dim(f"agent: {'ready (' + ag['model'] + ')' if ag['available'] else 'not available: ' + ag['why_not']}"))
        return
    if not a.design and len(st.designs()) > 1:
        for n in st.designs():
            i = st.load_intent(n)
            say(f"{bold(n):<28} {clip(i.title, 40):<40} head {cyan(st.head_id(n))}{dim('  draft') if st.is_draft(n) else ''}")
        return
    d = pick_design(st, a.design, quiet=True)
    i = st.load_intent(d)
    head = st.head_id(d)
    say(f"{bold(d)}  {clip(i.title, 60)}  {dim('draft: not built yet') if st.is_draft(d) else ''}")
    say(dim(f"  {clip(i.brief, width() - 4)}"))
    for v in st.variants(d):
        mark = green("●") if v["id"] == head else " "
        ch = ", ".join(f"{k.split(':', 1)[1]}={num(x)}" for k, x in v.get("changes", {}).items())
        b = v.get("build", {})
        ro = f"  release_ok={b['release_ok']:g}" if b.get("release_ok") is not None else ""
        say(f"  {mark} {cyan(v['id'])}  {v['status']:<9} {clip(v.get('title', ''), 30):<30} {dim(clip(ch, 40))}{dim(ro)}")
    for l in i.locks:
        say(f"  {yellow('lock')} {l.target} = {num(l.value)}  {dim(l.reason)}")
    m = st.manifest(d, head)
    if m:
        c = m.get("checks", [])
        say(f"  head checks: {sum(1 for x in c if x['status'] == 'pass')} pass, {sum(1 for x in c if x['status'] == 'warn')} warn, "
            f"{red(str(sum(1 for x in c if x['status'] == 'fail')) + ' fail')}")
    th = st.threads(d)
    op = [t for t in th if t["status"] in ("open", "working")]
    say(f"  threads: {len(th)}  ({len(op)} open)  ·  studies: {len(st.studies(d))}")
    say(dim(f"  agent: {'ready (' + ag['model'] + ')' if ag['available'] else 'not available: ' + ag['why_not']}  ·  server: {'running' if server_up(port()) else 'not running'}"))


def cmd_why(a):
    st = store_()
    d = pick_design(st, a.design, quiet=True)
    m = st.manifest(d, a.variant)
    if not m:
        die("this variant has not been built yet: run  knuckle build")
    g = EntityGraph(m)
    eid = a.entity
    if eid not in g.entities and eid not in g.checks:
        import difflib
        hits = [k for k in list(g.entities) + list(g.checks) if eid.lower() in k.lower() or eid.lower() in g.title(k).lower()]
        hits = hits or difflib.get_close_matches(eid, list(g.entities) + list(g.checks), n=8, cutoff=0.4)
        die(f"no entity '{eid}'." + (" Did you mean:\n  " + "\n  ".join(hits[:10]) if hits else ""))
    e, c = g.entities.get(eid), g.checks.get(eid)
    say(f"{bold(g.title(eid))}  {dim(eid)}")
    if e:
        val = f"{num(e['value'])} {e.get('unit', '')}".strip() if e.get("value") is not None else "(no value)"
        say(f"  value      {val}   {dim(e.get('confidence') or '')}")
        if e.get("note"):
            say(f"  note       {e['note']}")
        if e.get("source"):
            say(f"  source     {dim(e['source'])}")
    if c:
        lim = f"  limit {num(c['limit'])}" if c.get("limit") is not None else ""
        say(f"  check      {STATUS_MARK[c['status']]}  value {num(c['value']) if c.get('value') is not None else '?'} {c.get('unit', '')}{lim}  margin {num(c['margin']) if c.get('margin') is not None else '?'}")
        say(f"  method     {c.get('method', '')}  {dim(c.get('confidence', ''))}")
    for title, direction in (("depends on", "up"), ("affects", "down")):
        rows = g.walk(eid, direction, a.depth, 40)
        say(f"\n  {bold(title)}" + (dim("  (nothing)") if not rows else ""))
        for i, dist in rows:
            x, ck = g.entities.get(i), g.checks.get(i)
            tail = ""
            if ck:
                tail = f"  {STATUS_MARK[ck['status']]} {num(ck['value']) if ck.get('value') is not None else ''} {ck.get('unit', '')}"
            elif x and x.get("value") is not None:
                tail = dim(f"  {num(x['value'])} {x.get('unit', '')}")
            say(f"  {'  ' * (dist - 1)}{'←' if direction == 'up' else '→'} {g.title(i)}  {dim(i)}{tail}")
    locks = [l for l in st.load_intent(d).locks if l.target == eid]
    for l in locks:
        say(f"\n  {yellow('locked')} at {num(l.value)}: {l.reason}")


def port() -> int:
    return int(os.environ.get("KNUCKLE_PORT", DEFAULT_PORT))


def server_up(p: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{p}/api/health", timeout=1.0) as r:
            return json.loads(r.read()).get("version") is not None
    except Exception:
        return False


def cmd_serve(a):
    from .server import serve
    p = a.port or port()
    say(f"{bold('KnuckleSandwich')} {__version__}  http://127.0.0.1:{p}/   {dim('(loopback only; put a proxy in front for other machines)')}")
    ag = agent_run.status()
    say(dim(f"  agent: {'ready (' + ag['model'] + ')' if ag['available'] else 'not available: ' + ag['why_not']}"))
    serve(p)


def cmd_open(a):
    st = store_()
    p = port()
    if not server_up(p):
        log = st.run_dir / "server.log"
        st.run_dir.mkdir(parents=True, exist_ok=True)
        subprocess.Popen([sys.executable, "-m", "knuckle.cli", "serve", "--port", str(p)], stdout=open(log, "ab"), stderr=subprocess.STDOUT,
                         stdin=subprocess.DEVNULL, start_new_session=True, cwd=engine.ROOT)
        for _ in range(60):
            if server_up(p):
                break
            time.sleep(0.2)
        else:
            die(f"the server did not start; see {log}")
        say(dim("started the server in the background"))
    d = (a.design or os.environ.get("KNUCKLE_DESIGN") or st.default_design() or "")
    url = f"http://127.0.0.1:{p}/" + (f"#/{d}" if d else "")
    say(f"{bold('studio')}  {url}")
    if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        shutil.which("xdg-open") and subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _ver(cmd: list[str], pat: int = 0) -> str | None:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=8, stdin=subprocess.DEVNULL)
    except FileNotFoundError:
        return None
    except Exception as e:
        return f"error: {type(e).__name__}"
    out = (r.stdout + r.stderr).strip().splitlines()
    return clip(out[pat] if out else f"exit {r.returncode}", 60)


def _pyver(mod: str) -> str | None:
    try:
        return md.version(mod)
    except md.PackageNotFoundError:
        return None


def cmd_doctor(a):
    home = Path.home()
    py_deps = ["build123d", "manifold3d", "trimesh", "mujoco", "numpy", "scipy", "pydantic", "fastapi", "uvicorn", "mcp", "fmpy", "gmsh", "meshio", "shapely", "matplotlib"]
    tools = {
        "claude": lambda: _ver(["claude", "--version"]),
        "agy": lambda: _ver([str(home / ".local/bin/agy"), "--version"]),
        "uv": lambda: _ver(["uv", "--version"]),
        "rustc": lambda: _ver(["rustc", "--version"]),
        "cargo": lambda: _ver(["cargo", "--version"]),
        "kicad-cli": lambda: _ver(["kicad-cli", "version"]),
        "pcbnew (system python)": lambda: _ver(["/usr/bin/python3", "-c", "import pcbnew;print(pcbnew.Version())"]),
        "ccx (CalculiX)": lambda: _ver(["ccx", "-v"]) if shutil.which("ccx") else None,
        "gmsh (cli)": lambda: _ver(["gmsh", "--version"]),
        "java (freerouting)": lambda: _ver(["java", "-version"]),
        "platformio": lambda: _ver(["pio", "--version"]),
        "openmodelica (omc)": lambda: _ver(["omc", "--version"]),
        "Bambu Studio": lambda: "present" if (home / "bs-test/bambu-studio/AppRun").exists() else None,
        "node": lambda: _ver(["node", "--version"]),
    }
    jobs = {}
    with cf.ThreadPoolExecutor(6) as ex:
        for k, f in tools.items():
            jobs[k] = ex.submit(f)
        say(bold("python packages") + dim(f"  (python {sys.version.split()[0]}, knuckle {__version__})"))
        missing_py = 0
        for m in py_deps:
            v = _pyver(m)
            missing_py += v is None
            say(f"  {green('✓') if v else red('✗')} {m:<24}{v or red('missing')}")
        say("\n" + bold("tools"))
        required = {"claude": "needed for the agent"}
        for k, fu in jobs.items():
            v = fu.result()
            ok = v is not None and not str(v).startswith("error")
            note = f"  {dim(required[k])}" if k in required and not ok else ""
            say(f"  {green('✓') if ok else (yellow('–') if k not in required else red('✗'))} {k:<24}{v if ok else dim(v or 'not found')}{note}")
    from . import sandbox
    from . import tools as T
    box = sandbox.status()
    say("\n" + bold("sandbox") + "  " + (green(box["note"]) if box["shut_in"] else (yellow if box["ok"] else red)(box["note"])))
    have = T.builtin()
    out = [t.id for t in have.values() if not t.installed()]
    say(bold("toolbox") + f"  {len(have) - len(out)} of {len(have)} tools ready" + (f", without {', '.join(out)}" if out else "") + dim("  (knuckle tools)"))
    ag = agent_run.status()
    say(bold("agent") + f"  {'ready, model ' + ag['model'] if ag['available'] else red('not available: ' + ag['why_not'])}")
    for n in recipes.names():
        r = recipes.get(n)
        errs = r.load()
        say(bold(f"recipe {n}") + f"  {len(r.graph.stages)} steps: {', '.join(r.graph.stages) or 'none'}")
        for e in errs:
            say(f"  {yellow('!')} {clip(e, width() - 6)}")
    say(bold("server") + f"  {'running on port ' + str(port()) if server_up(port()) else 'not running'}")
    if missing_py:
        sys.exit(1)


# ------------------------------------------------------------------ entry
def main(argv=None):
    ap = argparse.ArgumentParser(prog="knuckle", description="Engineering design from a brief, in any field, on open source tools.")
    ap.add_argument("--version", action="version", version=f"knuckle {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("new", help="start a design from a brief")
    p.add_argument("brief")
    p.add_argument("--name", help="design folder name (default: from the brief)")
    p.add_argument("--recipe", default="open", choices=recipes.names(), help="open: anything, written as a program (default). joint: the fixed chain for motorised joints")
    p.set_defaults(fn=cmd_new)
    q = sub.add_parser("push", help="send a design back to work until every check passes")
    q.add_argument("design", nargs="?")
    q.add_argument("text", nargs="?", help="what you want changed; without it the agent goes on with what fails")
    q.set_defaults(fn=cmd_push)
    for x in (p, q):
        x.add_argument("--minutes", type=float, help="how long it may work (default 90)")
        x.add_argument("--usd", type=float, help="how much the agent may cost (default 25)")
        x.add_argument("--rounds", type=int, help="how many rounds (default 16)")
    p = sub.add_parser("search", help="try thousands of versions of an open design")
    p.add_argument("design", nargs="?")
    p.add_argument("--seconds", type=float, default=30)
    p.add_argument("--minimise", default="", metavar="KEY")
    p.add_argument("--maximise", default="", metavar="KEY")
    p.add_argument("--keep", action="append", default=[], metavar="PARAM", help="leave this param alone")
    p.add_argument("--apply", action="store_true", help="build the best one as a variant")
    p.set_defaults(fn=cmd_search)
    p = sub.add_parser("tools", help="the engineering tools: list, check, help")
    p.add_argument("what", nargs="?", default="list", choices=["list", "check", "help"])
    p.add_argument("id", nargs="*")
    p.add_argument("--verbose", "-v", action="store_true", help="show every case")
    p.set_defaults(fn=cmd_tools)
    p = sub.add_parser("build", help="build the accepted design, or a variant with --set")
    p.add_argument("design", nargs="?")
    p.add_argument("--set", "-s", action="append", default=[], metavar="KEY=VALUE", help="req or param change, e.g. torque_peak_nm=4 or reducer.type=cycloidal")
    p.add_argument("--title")
    p.add_argument("--stage", action="append", help="build only this stage and what it needs")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--accept", action="store_true", help="accept the variant if it builds")
    p.set_defaults(fn=cmd_build)
    for nm, rj in (("accept", False), ("reject", True)):
        p = sub.add_parser(nm, help=f"{nm} a variant")
        p.add_argument("variant")
        p.add_argument("--design")
        p.set_defaults(fn=lambda a, rj=rj: cmd_accept(a, rj))
    p = sub.add_parser("ask", help="ask the agent")
    p.add_argument("text")
    p.add_argument("--design")
    p.add_argument("--entity", help="the element you are pointing at, e.g. check:thermal.winding")
    p.add_argument("--thread")
    p.add_argument("--variant", default="head")
    p.set_defaults(fn=cmd_ask)
    p = sub.add_parser("status", help="designs, variants, checks")
    p.add_argument("design", nargs="?")
    p.set_defaults(fn=cmd_status)
    p = sub.add_parser("why", help="explain an entity from the build data")
    p.add_argument("entity")
    p.add_argument("--design")
    p.add_argument("--variant", default="head")
    p.add_argument("--depth", type=int, default=2)
    p.set_defaults(fn=cmd_why)
    p = sub.add_parser("open", help="start the server if needed and show the URL")
    p.add_argument("design", nargs="?")
    p.set_defaults(fn=cmd_open)
    p = sub.add_parser("serve", help="run the server (127.0.0.1)")
    p.add_argument("--port", type=int)
    p.set_defaults(fn=cmd_serve)
    p = sub.add_parser("doctor", help="tool versions")
    p.set_defaults(fn=cmd_doctor)
    a = ap.parse_args(argv)
    try:
        a.fn(a)
    except StoreError as e:
        die(str(e))
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    main()
