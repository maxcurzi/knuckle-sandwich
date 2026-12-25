"""Open designs: the program in its sandbox, what it may and may not do, the search, the attempts, and the loop that does not give up (with a scripted agent)."""
from __future__ import annotations

import json
import time

import pytest

from knuckle import engine, sandbox
from knuckle.agent import loop
from knuckle.agent import run as agent_run
from knuckle.agent.tools import Scope, Toolbox, ToolError
from knuckle.kit.design import Design, DesignError
from knuckle.recipes.open import program as P
from knuckle.schema import DesignIntent
from knuckle.store import Store, StoreError

needs_box = pytest.mark.skipif(not sandbox.status()["ok"], reason=sandbox.status()["note"])

ASKS = [dict(key="load_kg", label="Load it carries", unit="kg", sense="min", wanted=15), dict(key="reach_mm", label="Reach", unit="mm", sense="is", wanted=200),
        dict(key="mass_g", label="Mass", unit="g", sense="max", wanted=200, assumed=True)]
PROGRAM = '''
from knuckle.kit import material

def design(d):
    reach = d.ask("reach_mm")
    d.group("arm", "Bracket", "Arm", "Carries the shelf to the wall")
    t = d.param("web_mm", 1.5, "mm", lo=1, hi=14, group="arm")
    h = d.param("height_mm", 40, "mm", lo=30, hi=200, group="arm")
    m = material(d.choose("material", "PLA", ["PLA", "PETG"], group="arm"))
    held = m["yield_xy_mpa"] / 5 * t * h ** 2 / 6 / reach * 2 / 9.81
    d.check("load", "What it holds", held, answers="load_kg", how="M / W", group="arm")
    d.check("mass", "Mass", t * h * reach / 2 * m["density"] / 1000, answers="mass_g", group="arm")
    d.goal(minimise="mass")
    d.buy("screw", "4 x 40 mm wood screw", 0.10, qty=2, source="https://example.com/screw", kind="fastener")
    if d.quick:
        return
    from build123d import Box
    d.part("web", "Web", Box(reach, t, h), "PETG", group="arm", up=(0, 1, 0))
    d.step("Screw it on", "Two screws.", ["web", "screw"], ["screwdriver"], 5, "It does not move.")
'''


@pytest.fixture
def st(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "CACHE", tmp_path / "cache" / "stages")
    return Store(tmp_path / "home")


def draft(st: Store, program: str | None = PROGRAM, name="shelf") -> str:
    d = st.create_design("a bracket for a shelf that carries 15 kg", name=name)
    st.set_asks(d, ASKS)
    if program:
        st.set_program(d, {"design.py": program})
    return d


def box(st, d, role="designer", **k) -> Toolbox:
    return Toolbox(st, Scope(design=d, role=role, **k))


# ------------------------------------------------------------------ the record a program writes
def test_checks_take_their_limit_from_the_ask():
    d = Design(dict(name="x", asks=ASKS), quick=True)
    assert d.check("load", "Load", 20, answers="load_kg") and d.r["checks"]["load"]["limit"] == 15 and d.r["checks"]["load"]["sense"] == "min"
    assert not d.check("mass", "Mass", 0.3, answers="mass_g", unit="g") or d.r["checks"]["mass"]["status"] == "pass"
    with pytest.raises(DesignError, match="given condition"):
        d.check("reach", "Reach", 200, answers="reach_mm")
    with pytest.raises(DesignError, match="convert"):
        d.check("m2", "Mass", 0.2, answers="mass_g", unit="kg")
    with pytest.raises(DesignError, match="exactly one"):
        d.check("both", "Both", 1, at_most=2, at_least=0)
    with pytest.raises(DesignError, match="nobody asked"):
        d.ask("colour")


def test_an_estimate_needs_room_to_pass():
    d = Design(dict(name="x", asks=[]), quick=True)
    d.check("a", "a", 95, at_most=100, confidence="estimate")
    d.check("b", "b", 70, at_most=100, confidence="estimate")
    d.check("c", "c", 95, at_most=100)
    d.check("d", "d", None, at_most=100)
    assert [d.r["checks"][k]["status"] for k in "abcd"] == ["warn", "pass", "pass", "unknown"]


# ------------------------------------------------------------------ the sandbox
@needs_box
def test_a_program_cannot_reach_the_network_or_the_home_folder(st, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("do not read")
    prog = f'''
import os, socket
def design(d):
    got = []
    for f in ({str(secret)!r}, "/root/.claude.json", "/etc/shadow", os.path.expanduser("~/.ssh")):
        try:
            open(f).read(); got.append(f)
        except OSError:
            pass
    try:
        socket.create_connection(("1.1.1.1", 443), 2); got.append("network")
    except OSError:
        pass
    for f in ("/usr/x", "/design/design.py", "/app/x"):
        try:
            open(f, "w").write("x"); got.append("wrote " + f)
        except OSError:
            pass
    d.check("shut", "Shut in", ok=not got, how=" ".join(got))
    d.check("env", "Clean", ok=not [k for k in os.environ if "TOKEN" in k or "KEY" in k])
'''
    doc, _ = P.run(DesignIntent(name="x", program={"design.py": prog}), "quick")
    assert {k: (c["status"], c["how"]) for k, c in doc["record"]["checks"].items()} == {"shut": ("pass", ""), "env": ("pass", "")}


@needs_box
def test_errors_point_at_the_line_and_endless_programs_stop():
    with pytest.raises(P.ProgramError) as e:
        P.run(DesignIntent(name="x", program={"design.py": "def design(d):\n    a = 1\n    return a / 0\n"}), "quick")
    assert e.value.trouble["kind"] == "ZeroDivisionError" and "design.py:3" in str(e.value)
    with pytest.raises(P.ProgramError) as e:
        P.run(DesignIntent(name="x", program={"design.py": "def design(d):\n    while True: pass\n"}), "quick", timeout=3)
    assert e.value.trouble["kind"] == "TooSlow"


def test_without_a_sandbox_nothing_runs(monkeypatch):
    monkeypatch.delenv("KNUCKLE_SANDBOX", raising=False)
    monkeypatch.setattr(sandbox.shutil, "which", lambda *a, **k: None)
    with pytest.raises(sandbox.SandboxError):
        sandbox.run(["true"])


# ------------------------------------------------------------------ what an agent may do to a draft
def test_what_the_brief_states_cannot_be_loosened(st):
    d = draft(st)
    st.set_asks(d, [dict(ASKS[0], wanted=12), *ASKS[1:]])                          # before the first build it is still being read
    st.set_asks(d, ASKS)
    st.add_attempt(d, what="first", program="x", fails=["check:load"], score=0.5)
    for bad in ([dict(ASKS[0], wanted=10), *ASKS[1:]], ASKS[1:], [dict(ASKS[0], sense="max"), *ASKS[1:]]):
        with pytest.raises(StoreError, match="cannot be loosened"):
            st.set_asks(d, bad)
    st.set_asks(d, [dict(ASKS[0], wanted=20), *ASKS[1:]])                          # stricter is fine
    easier = [dict(ASKS[0], wanted=20), ASKS[1], dict(ASKS[2], wanted=400)]
    with pytest.raises(StoreError, match="needs a reason"):
        st.set_asks(d, easier)
    st.set_asks(d, easier, why="a steel bracket weighs more and the brief never mentioned the mass")
    assert "mass_g: 200 g became 400 g" in json.loads((st.dpath(d) / "asks_loosened.json").read_text())[0]["text"]


def test_roles_and_the_way_out(st):
    d = draft(st)
    b = box(st, d)
    with pytest.raises(ToolError, match="three full builds"):
        b.claim_impossible(["load_kg"], "x" * 100)
    with pytest.raises(ToolError, match="before anything"):
        b.use_recipe("joint")
    with pytest.raises(ToolError, match="say in `what`"):
        b.build_design("")
    n = st.create_design("a motorised joint", name="j")
    assert box(st, n).use_recipe("joint")["recipe"] == "joint"
    with pytest.raises(ToolError, match="has no program"):
        box(st, n).read_program()


@needs_box
def test_the_bench_from_failing_to_passing(st):
    d = draft(st, None)
    b = box(st, d)
    r = b.write_program("design.py", PROGRAM)
    assert "FAIL" in r["quick"]["checks"]["load"] and r["quick"]["ms_per_run"] < 40
    r = b.edit_program("design.py", '"web_mm", 1.5', '"web_mm", 2')
    assert r["places"] == 1 and "error" not in r["quick"]
    with pytest.raises(ToolError, match="not in the file"):
        b.edit_program("design.py", "nothing like this", "x")
    assert "error" in b.edit_program("design.py", "reach = d.ask", "reach = 1 / 0 + d.ask")["quick"]
    b.edit_program("design.py", "1 / 0 + ", "")
    a = b.build_design("thin web in PLA, to see where it stands")
    assert a["built"] and a["attempt"] == 1 and any("load" in f for f in a["failing"])
    s = b.search(seconds=6, apply_best=True)
    assert s["passed"] > 0 and s["applied"] and s["best"][0]["missing"] == 0
    a = b.build_design("the best web, height and filament of a search")
    assert a["attempt"] == 2 and not a["failing"], a
    log = st.attempts(d)
    assert log[0]["score"] > 0 and log[1]["score"] == 0 and log[1]["variants_tried"] == s["tried"] and log[1]["asks"]["load_kg"] == 15
    assert json.loads((st.build_dir / d / "attempts.json").read_text()) == log
    assert b.look()[:4] == b"\x89PNG" and b.look("web")[:4] == b"\x89PNG"
    assert loop.assess(st, d)["state"] == "passes"
    b.set_params({"web_mm": 3})
    assert loop.assess(st, d)["state"] == "not_built"
    st.go_back(d, 2)
    assert loop.assess(st, d)["state"] == "passes"
    assert "4" in b.try_code("print(2 + 2, d.ask('load_kg'))")["printed"] and not b.try_code("1/0")["ok"]


@needs_box
def test_a_change_to_an_accepted_design_is_proposed_from_a_copy(st):
    d = draft(st, PROGRAM.replace('"web_mm", 1.5', '"web_mm", 6').replace('"height_mm", 40', '"height_mm", 90'))
    assert st.build(d, "head")["build"]["ok"]
    st.finish_draft(d)
    head = st.head_id(d)
    b = box(st, d, "answer", thread="t123456")
    b.edit_program("design.py", "/ 5 *", "/ 6 *")
    assert "/ 5 *" in st.load_intent(d).program["design.py"]                        # the accepted one is untouched
    r = b.propose_variant({}, "a sixth of the strength leaves more room for creep", "More room")
    assert r["build_ok"] and r["variant"] != head and st.head_id(d) == head and r["changes"]
    st.accept(d, r["variant"])
    assert "/ 6 *" in st.load_intent(d).program["design.py"]


# ------------------------------------------------------------------ the loop, with an agent that follows a script
class Script:
    """Stands in for `claude`: each turn of the designer or the reviewer is a function that uses the real tools."""

    def __init__(self, monkeypatch, st, designer, reviewer=()):
        self.st, self.turns, self.seen = st, {"designer": list(designer), "reviewer": list(reviewer)}, []
        monkeypatch.setattr(agent_run, "run", self.run)

    def run(self, store, design, message, *, role="", **k):
        self.seen.append((role, message))
        todo = self.turns[role]
        text = (todo.pop(0) if todo else (lambda b: "nothing more"))(box(store, design, role)) or "done"
        return agent_run.RunResult(True, text=text if isinstance(text, str) else "done", session_id="s1", cost_usd=0.5, seconds=1)


def thread(st, d):
    return st.add_thread(d, f"design:{d}", "brief", None, "head", "engineer", "comment", "working")["id"]


GOOD = PROGRAM.replace('"web_mm", 1.5', '"web_mm", 6').replace('"height_mm", 40', '"height_mm", 90')


@needs_box
def test_the_loop_goes_on_until_the_checks_pass_and_the_review_is_answered(st, monkeypatch):
    d = st.create_design("a bracket for a shelf that carries 15 kg", name="shelf")

    def start(b):
        b.set_asks(ASKS, "Shelf bracket")
        b.write_program("design.py", PROGRAM)
        b.build_design("thin web, first try")

    def lazy(b):
        return "I think this is good enough."

    def better(b):
        b.write_program("design.py", GOOD)
        b.build_design("thicker and higher web")

    def creep(b):
        b.write_program("design.py", GOOD.replace("yield_xy_mpa\"] / 5", "yield_xy_mpa\"] / 6"))
        b.build_design("more room for creep")
        return "Creep: a sixth of the strength now."
    s = Script(monkeypatch, st, [start, lazy, better, creep, lambda b: "It is a bracket."],
               [lambda b: b.report_findings([dict(severity="serious", what="Creep over years", evidence="a fifth is not enough")], "mostly fine") and "",
                lambda b: b.report_findings([], "tried the root and the screws") and ""])
    t = thread(st, d)
    r = loop.work(st, d, t, limits=loop.Limits(10, 10, 20))
    assert r.ok and [x[0] for x in s.seen] == ["designer", "designer", "designer", "reviewer", "designer", "reviewer", "designer"]
    assert "Still failing" in s.seen[1][1] and "What it holds" in s.seen[2][1]        # a designer who stops early is told what fails
    assert "Creep over years" in s.seen[4][1] and "Creep: a sixth" in s.seen[5][1]    # findings go to the designer, answers to the reviewer
    assert not st.is_draft(d) and st.thread(d, t)["messages"][-1]["text"] == "It is a bracket."
    assert json.loads((st.build_dir / d / "effort.json").read_text())["state"] == "holds"


@needs_box
def test_out_of_rounds_the_closest_attempt_comes_back(st, monkeypatch):
    d = draft(st, None)
    web = lambda w: (lambda b: (b.write_program("design.py", PROGRAM.replace('"web_mm", 1.5', f'"web_mm", {w}')), b.build_design(f"web of {w} mm")) and "")
    Script(monkeypatch, st, [web(1.5), web(4), web(2)])
    t = thread(st, d)
    r = loop.work(st, d, t, limits=loop.Limits(10, 3, 20))
    last = st.thread(d, t)["messages"][-1]
    assert not r.ok and r.why == "rounds" and '"web_mm", 4' in st.load_intent(d).program["design.py"]
    assert "The closest is attempt 2" in last["text"] and "Still failing" in last["text"] and st.thread(d, t)["status"] == "open"
    m = st.manifest(d, "head")
    assert any(c["status"] == "fail" for c in m["checks"])                              # and it is still shown as failing


@needs_box
def test_a_claim_of_impossible_has_to_survive_the_reviewer(st, monkeypatch):
    d = draft(st, PROGRAM)
    for i in range(3):
        box(st, d).build_design(f"attempt number {i}")
    claim = lambda b: b.claim_impossible(["load_kg"], "The strength of the plastic allows 3 kg at this height, " * 3) and ""
    s = Script(monkeypatch, st, [claim, claim], [lambda b: b.report_findings([dict(severity="blocker", what="Make it higher")], "a higher web does it", False) and "",
                                                 lambda b: b.report_findings([], "no way out", True) and ""])
    t = thread(st, d)
    loop.work(st, d, t, limits=loop.Limits(10, 5, 20))
    assert "Make it higher" in s.seen[2][1]
    assert "don't think this can be done" in st.thread(d, t)["messages"][-1]["text"] and "no way out" in st.thread(d, t)["messages"][-1]["text"]


def test_a_brief_it_does_not_take(st, monkeypatch):
    d = st.create_design("something it should not make", name="no")
    Script(monkeypatch, st, [lambda b: b.decline("That is a part of a weapon, and I don't design those.") and ""])
    t = thread(st, d)
    r = loop.work(st, d, t, limits=loop.Limits(10, 5, 20))
    assert r.ok and st.thread(d, t)["messages"][-1]["text"].startswith("That is a part of a weapon") and st.is_draft(d)


def test_the_push_grows_when_nothing_helps():
    a = lambda n, score, fails: dict(n=n, score=score, fails=["check:x"] * fails, what="w", limits={}, asks={})
    assert loop.stuck([a(1, 1.0, 2), a(2, 0.5, 2)]) == 0
    assert loop.stuck([a(1, 1.0, 2), a(2, 0.99, 2), a(3, 1.2, 3)]) == 2
    assert loop.stuck([a(1, 1.0, 3), a(2, 1.1, 2), a(3, None, 1)]) == 1
    assert loop.best([a(1, 1.0, 3), a(2, 0.4, 1), a(3, None, 1), a(4, 0.4, 1)])["n"] == 4


def test_limits_that_move_are_seen():
    old = [dict(fails=[], limits={"check:a": 10.0, "check:b": 2.0, "check:c": 1.0}, at_least=["check:b"])]
    new = dict(fails=[], limits={"check:a": 12.0, "check:b": 2.5}, at_least=["check:b"])
    m = loop.moved_limits(old, new)
    assert len(m) == 2 and "check:a: limit 10 is now 12" in m[0] and "check:c is gone" in m[1]


@needs_box
def test_an_ask_is_answered_with_what_the_design_reaches():
    prog = '''
def design(d):
    load = d.ask("load_kg")
    d.check("root", "Stress at the root", load * 2, at_most=61, unit="MPa")
    d.check("tip", "Sag at the tip", load / 10, at_most=9, unit="mm")
    d.check("price", "Price", 30, at_most=20)
    %s
'''
    intent = lambda line: DesignIntent(name="x", asks=ASKS[:1], program={"design.py": prog % line})
    c = P.run(intent('d.holds("load_kg", "Weight it carries")'), "quick")[0]["record"]["checks"]["load_kg"]
    assert c["value"] == pytest.approx(30.5, rel=2e-3) and c["status"] == "pass" and "Stress at the root" in c["how"] and c["uses"] == ["check:root"]
    from knuckle.recipes.open.record import answered_with_itself
    doc = P.run(intent('d.check("load", "Load", load, answers="load_kg")'), "quick")[0]
    assert answered_with_itself(doc["record"], doc["knock_on"]["moves"]) == ["load_kg"]
