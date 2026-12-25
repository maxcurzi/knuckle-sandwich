"""The stubborn part. An agent stops when it feels done; this loop stops when the design holds.

    round 1    the designer gets the brief
    after it   the loop itself looks: asks written down? program built? which checks fail?
    not yet    the designer gets what fails, what was tried and how close it came, and a push that grows: search wider, then another principle, then back to the best attempt
    passes     a reviewer, who has not seen the designer's reasoning, tries to break it; what they find goes back to the designer
    the end    everything passes and the review is answered, or the time, the money or the rounds are gone. Then the closest attempt is put back and the engineer reads how far it got

Limits never move: the store refuses to loosen what the brief states, and every limit that did move between attempts goes to the reviewer and into the studio.
KNUCKLE_DESIGN_MINUTES (90), KNUCKLE_DESIGN_ROUNDS (16) and KNUCKLE_DESIGN_USD (25) say how long it may go on.
"""
from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

from ..schema import REQUIREMENTS
from ..store import Store, clean_text, now, program_id, read_json, write_json
from . import prompt
from . import run as R
from .bench import _check, moved_limits

REVIEWS = 3


@dataclass
class Limits:
    minutes: float = 90
    rounds: int = 16
    usd: float = 25

    @classmethod
    def from_env(cls) -> "Limits":
        e = os.environ
        return cls(float(e.get("KNUCKLE_DESIGN_MINUTES", cls.minutes)), int(e.get("KNUCKLE_DESIGN_ROUNDS", cls.rounds)), float(e.get("KNUCKLE_DESIGN_USD", cls.usd)))


# ------------------------------------------------------------------ what the loop sees, without asking the agent
def assess(store: Store, d: str) -> dict:
    """{"state": declined | recipe | claimed | no_asks | no_program | not_built | broken | fails | passes, ...}"""
    folder = store.dpath(d)
    if (folder / "declined.json").exists():
        return dict(state="declined", reason=read_json(folder / "declined.json")["reason"])
    i = store.load_intent(d)
    if i.recipe in REQUIREMENTS:
        return dict(state="recipe")
    claim = read_json(folder / "claim.json")
    if claim and "holds" not in claim:
        return dict(state="claimed", claim=claim)
    if not i.asks:
        return dict(state="no_asks")
    if not i.program:
        return dict(state="no_program")
    tried = store.attempts(d)
    a = tried[-1] if tried else None
    if not a or a["program"] != program_id(i.program) or a["params"] != i.model_dump(mode="json")["params"] or a["asks"] != {x.key: x.wanted for x in i.asks}:
        return dict(state="not_built", last=a)
    if a["fails"] == ["build"]:
        return dict(state="broken", last=a, error=store.variant(d, "head")["build"].get("error", ""))
    checks = (store.manifest(d, "head") or {}).get("checks", [])
    return dict(state="fails" if a["fails"] else "passes", last=a, fails=[_check(c) for c in checks if c["status"] == "fail"], warns=[_check(c) for c in checks if c["status"] in ("warn", "unknown")])


def best(tried: list[dict]) -> dict | None:
    """The attempt that came closest: the least missing, then the fewest failing checks, then the later one."""
    ok = [a for a in tried if a["score"] is not None]
    return min(ok, key=lambda a: (a["score"], len(a["fails"]), -a["n"])) if ok else None


def stuck(tried: list[dict]) -> int:
    """How many builds in a row brought nothing: not one check fewer and not a tenth closer than the best before them."""
    n, top = 0, None
    for a in tried:
        s = (a["score"], len(a["fails"])) if a["score"] is not None else (1e9, 10 ** 6)
        if top is None or s[0] < 0.9 * top[0] or s[1] < top[1]:
            n, top = 0, s
        else:
            n += 1
    return n


def history(tried: list[dict], last: int = 10) -> str:
    rows = [f"  {a['n']}. {a['what'][:140]}: " + ("did not build" if a["score"] is None else "nothing fails" if not a["fails"] else f"{len(a['fails'])} fail ({', '.join(f.removeprefix('check:') for f in a['fails'][:5])}), missing {a['score']:.3g} in all")
            for a in tried[-last:]]
    return "\n".join(rows)


def moves(tried: list[dict]) -> list[str]:
    """Every limit that is easier or gone since the first attempts, once."""
    return list(dict.fromkeys(m for i, a in enumerate(tried) for m in moved_limits(tried[:i], a)))


def push(store: Store, d: str, s: dict) -> str:
    """What the designer is told next."""
    tried = store.attempts(d)
    if s["state"] == "no_asks":
        return "You stopped before writing down what the brief asks for. set_asks, then go on with the design."
    if s["state"] == "no_program":
        return "The asks are there and the program is not. Compare ways of doing it in try_code, then write design.py, search, build."
    if s["state"] == "not_built":
        return "What is on the bench has never been through a full build." + (f" The last build was attempt {s['last']['n']}." if s["last"] else "") + " build_design, and go on from what it says."
    if s["state"] == "broken":
        return f"The last build stopped with an error:\n{s['error'][:2500]}\nFix it and build again."
    n, top = stuck(tried), best(tried)
    text = "It does not hold yet. Still failing:\n" + "\n".join("- " + f for f in s["fails"][:14]) + f"\n\nWhat was tried:\n{history(tried)}\n\n"
    if n < 2:
        text += "Work out what drives each of these, change the design, build again. search first if a param could do it."
    elif n < 4:
        text += (f"The last {n} builds brought nothing. Stop adjusting by hand: open the ranges, add choices of material and of part, and search for a few minutes. If the search finds nothing that passes, its list of what stops "
                 "the best says which ask the idea itself cannot meet.")
    elif n < 7:
        text += (f"{n} builds without progress: the idea is the problem. Write down three other principles that could do this job, estimate each in try_code against the checks that fail, and rebuild the design around the best "
                 "one. Throwing the program away is fine.")
    else:
        text += (f"{n} builds without progress. The closest was attempt {top['n']}. Take a different road from there: split the job over two parts, buy the piece that fails, change the shape of the thing. If physics forbids it, "
                 "claim_impossible with the numbers." if top else "Start again with the simplest version that can build.")
    return text


def review_message(store: Store, d: str, s: dict, answers: str) -> str:
    tried, seen = store.attempts(d), read_json(store.dpath(d) / "reviews.json", []) or []
    text = f"Design '{d}', attempt {tried[-1]['n']}, says that every check passes. Review it.\nThe brief:\n\"\"\"\n{store.load_intent(d).brief}\n\"\"\"\n"
    if s["warns"]:
        text += "\nIts own warnings:\n" + "\n".join("- " + w for w in s["warns"][:14]) + "\n"
    m = moves(tried)
    if m:
        text += "\nLimits that moved between attempts. Each needs a good reason:\n" + "\n".join("- " + x for x in m[:14]) + "\n"
    old = [x["text"] for x in (read_json(store.dpath(d) / "asks_loosened.json", []) or [])]
    if old:
        text += "\nAssumed asks that the designer loosened:\n" + "\n".join("- " + x for x in old[-8:]) + "\n"
    if seen:
        text += "\nThe review before this one found:\n" + "\n".join(f"- {f['severity']}: {f['what']}" for f in seen[-1]["findings"]) + f"\nThe designer says about it:\n\"\"\"\n{answers[:3000]}\n\"\"\"\nCheck whether that is true, then look for what is left."
    return text


def claim_message(d: str, claim: dict, brief: str) -> str:
    return (f"Design '{d}'. The brief:\n\"\"\"\n{brief}\n\"\"\"\nThe designer claims that these asks cannot hold together, whatever the design: {', '.join(claim['asks'])}.\nThe argument:\n\"\"\"\n{claim['argument']}\n\"\"\"\n"
            "Try to refute it. Then report_findings with claim_holds true or false; if false, the first finding is the way out.")


# ------------------------------------------------------------------ the loop
def work(store: Store, d: str, thread: str, *, job: str = "", on_event: Callable[[dict], None] | None = None, cancel: threading.Event | None = None, limits: Limits | None = None, more: str = "") -> R.RunResult:
    """Design until it holds. `more` is what the engineer says when they send it back to work."""
    lim = limits or Limits.from_env()
    t0, spent, rounds, told, bad, last_error = time.time(), 0.0, 0, "", 0, ""
    p = store.dpath(d) / "effort.json"
    before = read_json(p, {}) or {}
    session = before.get("session", "")
    reviews = 0
    tools: list[str] = []

    def note(state: str, **kw):
        e = dict(state=state, started=before.get("started") or now(), rounds=(before.get("rounds") or 0) + rounds, seconds=round((before.get("seconds") or 0) + time.time() - t0), cost_usd=round((before.get("cost_usd") or 0) + spent, 2),
                 session=session, **kw)
        write_json(p, e)
        write_json(store.build_dir / d / "effort.json", {k: v for k, v in e.items() if k != "session"})
        store.emit({"type": "effort", "design": d, "job": job, "thread": thread, **{k: v for k, v in e.items() if k != "session"}})

    def turn(role: str, message: str, resume: str = "", minutes: float = 0) -> R.RunResult:
        nonlocal spent
        left = lim.minutes * 60 - (time.time() - t0)
        r = R.run(store, d, message, thread=thread, job=job, on_event=on_event, cancel=cancel, role=role, quiet=True, resume=resume, timeout=max(60, min(left, minutes * 60) if minutes else left),
                  budget=max(0.5, lim.usd - spent))
        spent += r.cost_usd or 0.0
        tools.extend(r.tools)
        return r

    i = store.load_intent(d)
    s = assess(store, d)
    if more:
        for f in ("claim.json", "declined.json"):
            (store.dpath(d) / f).unlink(missing_ok=True)
        message = f"The engineer sends design '{d}' back to work:\n\"\"\"\n{more}\n\"\"\"\nget_design shows where it stands. Do what they say, then go on until nothing fails."
    elif session or i.program:
        message = "Go on with this design. get_design shows where it stands.\n" + (push(store, d, s) if s["state"] not in ("passes", "claimed", "declined", "recipe") else "")
    else:
        message = prompt.first_message(d, i.brief, R.web_on())
    note("designing")
    end = ""
    while not end:
        if rounds >= lim.rounds:
            end = "rounds"
            break
        rounds += 1
        r = turn("designer", message, session)
        session = r.session_id or session
        told = r.text or told
        note("designing")
        if not r.ok:
            if r.why in ("cancelled", "no_agent", "login"):
                end = r.why
                last_error = r.error
                break
            if r.why in ("time", "money"):
                end = r.why
                break
            bad += 1
            last_error = r.error
            if bad >= 3:
                end = "error"
                break
        else:
            bad = 0
        s = assess(store, d)
        if s["state"] in ("declined", "recipe"):
            end = s["state"]
            break
        if time.time() - t0 > lim.minutes * 60:
            end = "time"
            break
        if spent >= lim.usd:
            end = "money"
            break
        if s["state"] == "claimed":
            note("reviewing")
            turn("reviewer", claim_message(d, s["claim"], i.brief), minutes=20)
            seen = read_json(store.dpath(d) / "reviews.json", []) or []
            v = seen[-1] if seen and seen[-1]["ts"] >= s["claim"]["ts"] else None
            holds = bool(v and v.get("claim_holds"))
            write_json(store.dpath(d) / "claim.json", {**s["claim"], "holds": holds, "verdict": v["verdict"] if v else ""})
            if holds:
                end = "impossible"
                break
            message = "The reviewer does not accept that it is impossible" + (f": {v['verdict']}\n" + "\n".join(f"- {f['what']} {f['evidence']}" for f in v["findings"]) if v else ".") + "\nGo on, and try that first."
            continue
        if s["state"] != "passes":
            message = push(store, d, s)
            continue
        if reviews >= REVIEWS:
            end = "holds"
            break
        reviews += 1
        note("reviewing")
        n0 = len(read_json(store.dpath(d) / "reviews.json", []) or [])
        turn("reviewer", review_message(store, d, s, told), minutes=25)
        seen = read_json(store.dpath(d) / "reviews.json", []) or []
        if len(seen) == n0:                                                                    # the reviewer stopped without a word: the design keeps its checks, and the engineer hears that nobody reviewed it
            end = "unreviewed"
            break
        hard = [f for f in seen[-1]["findings"] if f["severity"] in ("blocker", "serious")]
        if not hard:
            end = "holds"
            break
        message = ("Every check passes, and the reviewer found this:\n" + "\n".join(f"- {f['severity']}: {f['what']}" + (f" Evidence: {f['evidence']}" if f["evidence"] else "") + (f" ({f['entity']})" if f["entity"] else "") for f in seen[-1]["findings"])
                   + "\n\nFor each: change the design and give it a check of its own, or show with a calculation that the reviewer is wrong. Then build again. End your turn with one line per finding: what you did about it.")
    return finish(store, d, thread, end, s, turn, note, session, told, tools, time.time() - t0, spent, last_error)


WHY = {"time": "the time I had is up", "money": "the money set aside for this is spent", "rounds": "I have used all my rounds", "error": "the agent kept stopping with an error"}


def finish(store: Store, d: str, thread: str, end: str, s: dict, turn, note, session: str, told: str, tools: list[str], seconds: float, spent: float, error: str) -> R.RunResult:
    """Leave the design in its best state and tell the engineer in the thread how it stands."""
    tried = store.attempts(d)
    top = best(tried)
    out = dict(seconds=round(seconds, 1), cost_usd=round(spent, 2), tools=tools, session_id=session, posted=True)

    def say(text: str, status: str = "answered") -> None:
        store.add_message(d, thread, clean_text(text, 6000), "knuckle", "explain", "", status)

    if end == "recipe":
        note("recipe")
        return R.RunResult(True, **{**out, "posted": False})
    if end == "declined":
        note("declined")
        say(s["reason"])
        return R.RunResult(True, text=s["reason"], **out)
    if end in ("cancelled", "no_agent", "login") and not top:
        note("stopped", why=error)
        say(error or "Stopped.", "open")
        return R.RunResult(False, error=error or "Stopped.", why=end, **out)
    if end in ("holds", "unreviewed"):
        r = turn("designer", "It holds: every check passes" + (" and the review is answered" if end == "holds" else "; nobody has reviewed it yet") + ". Write to the engineer now, as plain text and without calling tools, under 180 words: what you "
                 "designed and why this way, the headline numbers with units and price, what you assumed, what is only estimated and how to measure it, and the hazard that matters most. No headings.", session, 5)
        text = r.text if r.ok and r.text else told or "Every check passes."
        if end == "unreviewed":
            text += "\n\nThe reviewer did not answer, so nobody has tried to break this design yet."
        note("holds", reviewed=end == "holds")
        store.finish_draft(d)
        say(text)
        return R.RunResult(True, text=text, **out)
    # it does not hold: put the closest attempt back and say how far it got
    if top and (tried[-1]["n"] != top["n"] or s["state"] == "not_built"):
        store.go_back(d, top["n"])
        store.build(d, "head", job="")
    if top:
        checks = (store.manifest(d, "head") or {}).get("checks", [])
        fails = [_check(c) for c in checks if c["status"] == "fail"]
        claim = read_json(store.dpath(d) / "claim.json") or {}
        head = (f"I don't think this can be done as asked. {claim.get('argument', '')}\nA reviewer tried to refute that and could not: {claim.get('verdict', '')}" if end == "impossible"
                else f"It does not hold yet, and {WHY.get(end, error or 'I was stopped')}." if fails else f"Every check passes, but {WHY.get(end, 'I was stopped')} before the review was finished.")
        text = (f"{head}\n\nI built {len(tried)} attempts and tried {sum(a['variants_tried'] for a in tried):,} versions in searches. The closest is attempt {top['n']}, which is what you see now."
                + ("\nStill failing:\n" + "\n".join("- " + f for f in fails[:8]) if fails else "") + "\n\nTell me to keep going, or change one of the asks.")
        store.finish_draft(d)
    else:
        text = f"There is no design that builds yet, and {WHY.get(end, 'I was stopped')}." + (f"\n{error}" if error else "") + (f"\nThe last build said:\n{s.get('error', '')[:800]}" if s.get("error") else "")
    note("impossible" if end == "impossible" else "stopped", why=WHY.get(end, error))
    say(text, "open")
    return R.RunResult(end == "impossible", text=text, error="" if end == "impossible" else text.split("\n")[0], why=end, **out)
