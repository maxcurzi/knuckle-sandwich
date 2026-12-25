"""Store, build publishing, the agent's tools (locks!), the MCP wiring and the claude driver (against a fake `claude`).
All builds use tiny stub stages defined here; nothing here needs another subsystem."""
import asyncio
import json
import os
import stat
import sys
import textwrap
import threading
import time
import tomllib
from pathlib import Path

import pytest

from knuckle import engine
from knuckle.agent import run as agent_run
from knuckle.agent.mcp_server import build_server
from knuckle.agent.tools import ROLES, TOOL_NAMES, Scope, Toolbox, ToolError
from knuckle.engine import Graph
from knuckle.recipes import joint
from knuckle.schema import Manifest
from knuckle.store import Store, StoreError, intent_id, lock_violations, toml_dumps


def stub_graph(with_pack=True, sleep=0.0, fail_plant=False) -> Graph:
    g = Graph()

    @g.stage("size", uses=("requirements", "params:reducer."))
    def size(c):
        time.sleep(sleep)
        r = c.intent.requirements
        ratio = float(c.param("reducer.ratio", 7.0))
        tq = 0.0832 * 6.5 * ratio * 0.85          # Kt * i_peak * ratio * eta
        mass = 300 + 20 * ratio
        c.dump("sizing.json", {"ratio": ratio, "predicted": {"torque_peak_nm": tq, "mass_g": mass}})
        c.dump("checks.json", [
            dict(id="check:torque.peak", domain="mechanical", title="Peak torque", value=tq, limit=r.torque_peak_nm, unit="Nm", sense="min",
                 status="pass" if tq >= r.torque_peak_nm else "fail", margin=tq / r.torque_peak_nm - 1, method="Kt x i_peak x ratio x eta", confidence="calculated",
                 entities=["param:reducer.ratio", "req:torque_peak_nm"]),
            dict(id="check:mass", domain="cost", title="Mass", value=mass, limit=r.mass_max_g, unit="g", sense="max",
                 status="pass" if mass <= r.mass_max_g else "fail", margin=1 - mass / r.mass_max_g, method="sum of parts", confidence="estimate",
                 entities=["param:reducer.ratio"])])
        c.dump("entities.json", [
            dict(id="req:torque_peak_nm", title="Peak torque wanted", domain="mechanical", value=r.torque_peak_nm, unit="Nm", confidence="datasheet"),
            dict(id="param:reducer.ratio", title="Gear ratio", domain="mechanical", value=ratio, unit=":1", confidence="calculated"),
            dict(id="part:ring", title="Ring gear", domain="mechanical", value=72, unit="teeth", confidence="calculated", depends_on=["param:reducer.ratio"]),
            dict(id="check:torque.peak", title="Peak torque", domain="mechanical", value=tq, unit="Nm", depends_on=["param:reducer.ratio", "req:torque_peak_nm"]),
            dict(id="check:mass", title="Mass", domain="cost", value=mass, unit="g", depends_on=["param:reducer.ratio"])])

    @g.stage("plant", deps=("size",))
    def plant(c):
        if fail_plant:
            raise ValueError("plant exploded")
        s = c.load("size/sizing.json")
        c.dump("plant.json", {"j_out": 0.001 * s["ratio"] ** 2})
        c.dump("checks.json", [])
        c.dump("entities.json", [dict(id="param:plant.j_out", title="Output inertia", domain="control", value=0.001 * s["ratio"] ** 2, unit="kg m^2",
                                      confidence="estimate", depends_on=["param:reducer.ratio"])])

    if with_pack:
        @g.stage("pack", deps=("size", "plant"), optional=False)
        def pack(c):
            checks, ents = [], []
            for st in ("size", "plant"):
                checks += c.load(f"{st}/checks.json")
                ents += c.load(f"{st}/entities.json")
            fail = [x for x in checks if x["status"] == "fail"]
            c.dump("manifest.json", {"design": c.intent.name, "variant": "x", "intent": c.intent.model_dump(mode="json"),
                                     "metrics": {"release_ok": 0.0 if fail else 1.0, "mass_g": c.load("size/sizing.json")["predicted"]["mass_g"],
                                                 "torque_peak_nm": c.load("size/sizing.json")["predicted"]["torque_peak_nm"]},
                                     "checks": checks, "entities": ents, "files": {"sizing": "size/sizing.json"}})
            (c.out / "size").mkdir(exist_ok=True)
            (c.out / "size" / "sizing.json").write_text(c.path("size/sizing.json").read_text())
    return g


def use_stub(monkeypatch, graph: Graph) -> None:
    """The recipe `joint` with these stages in place of its own."""
    monkeypatch.setattr(joint.RECIPE, "graph", graph)
    monkeypatch.setattr(joint.RECIPE, "_loaded", True)
    monkeypatch.setattr(joint.RECIPE, "errors", [])


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "CACHE", tmp_path / "cache")
    use_stub(monkeypatch, stub_graph())
    st = Store(tmp_path / "home")
    (tmp_path / "home" / "library").mkdir(parents=True)
    d = st.create_design("A 3 Nm joint for a bench-top leg, 24 V, CAN bus", name="demo", recipe="joint")
    return st, d, tmp_path


def built(env):
    st, d, _ = env
    rec = st.build(d, "head")
    st.finish_draft(d)
    return rec


def box(env, **sc):
    st, d, _ = env
    return Toolbox(st, Scope(design=d, run="r1", **sc))


# ---------------------------------------------------------------- store
def test_toml_roundtrip_and_ids(env):
    st, d, _ = env
    st.add_lock(d, "param:reducer.type", "planetary", 'because "quotes" and\nnewline')
    st.set_draft_requirements(d, {"torque_peak_nm": 5})
    i = st.load_intent(d)
    assert i.requirements.torque_peak_nm == 5 and i.locks[0].reason.startswith('because "quotes"')
    assert tomllib.loads(toml_dumps({"a": {"param:x.y": [1, 2.5, "s"]}, "locks": [{"t": 1}]}))["a"]["param:x.y"] == [1, 2.5, "s"]
    assert intent_id(i) == intent_id(st.load_intent(d))
    # a lock that pins the value the design already has does not change what is built
    a = intent_id(st.load_intent(d))
    st.add_lock(d, "req:torque_peak_nm", None, "keep")
    assert intent_id(st.load_intent(d)) == a


def test_build_publishes_manifest_and_caches(env):
    st, d, _ = env
    rec = st.build(d, "head")
    assert rec["status"] == "accepted" and rec["build"]["ok"]
    m = st.manifest(d)
    Manifest(**m)
    assert m["design"] == d and m["variant"] == st.head_id(d) and [s["name"] for s in m["stages"]].count("pack") == 1
    idx = json.loads((st.build_dir / "index.json").read_text())
    assert idx[0]["design"] == d and idx[0]["head"] == st.head_id(d)
    rec2 = st.build(d, "head")
    assert all(s["cached"] for s in rec2["build"]["stages"])
    ev, _ = st.events_since(0)
    assert any(e["type"] == "stage" and e["state"] == "cached" for _, e in ev)


def test_refresh_keeps_designs_of_another_kind(env):
    st, d, _ = env
    path = st.build_dir / "index.json"
    robot = {"design": "the-dentist", "title": "The Dentist", "head": "v1", "kind": "robot", "variants": [{"id": "v1", "status": "accepted"}]}
    gone = [{**robot, "design": "no-folder"}, {"design": "old-joint", "title": "Old", "head": "x", "variants": []}]
    for name in ("the-dentist", "old-joint"):
        (st.build_dir / name).mkdir(parents=True)
    path.write_text(json.dumps([robot, *json.loads(path.read_text()), *gone]))
    st.refresh()
    st.refresh(d)
    joint, kept = json.loads(path.read_text())
    assert joint["design"] == d and joint["kind"] == "joint" and kept == robot
    (st.build_dir / "the-dentist").rmdir()
    st.refresh()
    assert [x["design"] for x in json.loads(path.read_text())] == [d]


def test_build_without_pack_is_honest(env, monkeypatch):
    st, d, _ = env
    use_stub(monkeypatch, stub_graph(with_pack=False))
    rec = st.build(d, "head", targets=["size", "plant"])
    m = st.manifest(d)
    assert m["metrics"]["release_ok"] == 0.0 and {c["id"] for c in m["checks"]} >= {"check:build.complete", "check:torque.peak"}
    assert rec["build"]["ok"]       # every requested stage built, the pack stage was just not asked for


def test_failed_stage_is_reported(env, monkeypatch):
    st, d, _ = env
    use_stub(monkeypatch, stub_graph(fail_plant=True))
    rec = st.build(d, "head")
    assert rec["status"] == "accepted" and not rec["build"]["ok"] and "plant exploded" in rec["build"]["error"]
    m = st.manifest(d)
    assert next(c for c in m["checks"] if c["id"] == "check:build.complete")["status"] == "fail"
    assert {s["name"]: s["ok"] for s in m["stages"]} == {"size": True, "plant": False, "pack": False}


def test_variant_flow_accept_reject(env):
    st, d, _ = env
    built(env)
    head = st.head_id(d)
    rec = st.propose(d, {"param:reducer.ratio": 9, "torque_peak_nm": 2.0}, by="engineer")
    assert rec["parent"] == head and set(rec["changes"]) == {"param:reducer.ratio", "req:torque_peak_nm"}
    assert st.propose(d, {"param:reducer.ratio": 9, "req:torque_peak_nm": 2.0})["id"] == rec["id"]    # same content, same id
    with pytest.raises(StoreError):
        st.accept(d, rec["id"])                         # not built yet
    st.build(d, rec["id"])
    cmp = st.compare(d, head, rec["id"])
    assert cmp["metrics"]["mass_g"]["delta"] == 40 and "check:mass" in {c["id"] for c in cmp["checks_changed"]}
    with pytest.raises(StoreError):
        st.reject(d, head)
    st.accept(d, rec["id"])
    assert st.head_id(d) == rec["id"] and st.load_intent(d).params["param:reducer.ratio"] == 9
    assert {v["id"]: v["status"] for v in st.variants(d)} == {head: "previous", rec["id"]: "accepted"}
    # going back is free: the old build is still there
    assert st.manifest(d, head) is not None
    st.accept(d, head)
    assert st.head_id(d) == head


def test_concurrent_thread_writes_keep_everything(env):
    st, d, _ = env
    t = st.add_thread(d, "param:reducer.ratio", "first")
    def w(i):
        for j in range(5):
            st.add_message(d, t["id"], f"m{i}-{j}", "engineer")
    ts = [threading.Thread(target=w, args=(i,)) for i in range(6)]
    [x.start() for x in ts]; [x.join() for x in ts]
    assert len(st.thread(d, t["id"])["messages"]) == 31
    assert json.loads((st.build_dir / d / "threads.json").read_text())[0]["id"] == t["id"]


def test_artifact_path_traversal(env):
    st, d, _ = env
    built(env)
    assert st.artifact_path(d, "head", "manifest.json").is_file()
    for bad in ("../../designs/demo/design.toml", "/etc/passwd", "size/../../x", "..%2f..%2fdesign.toml"):
        with pytest.raises(StoreError):
            st.artifact_path(d, "head", bad)


# ---------------------------------------------------------------- tools
def test_reading_tools(env):
    built(env)
    b = box(env)
    gd = b.get_design()
    assert gd["draft"] is False and gd["metrics"]["mass_g"] == 440 and gd["failing_checks"] == []
    fe = b.find_entities("gear ratio")
    assert fe["entities"][0]["id"] == "param:reducer.ratio"
    e = b.get_entity("param:reducer.ratio")
    down = {x["id"] for x in e["downstream"]}
    assert {"part:ring", "check:torque.peak", "param:plant.j_out"} <= down
    chk = b.get_entity("check:torque.peak")
    assert chk["check"]["method"] and {x["id"] for x in chk["upstream"]} == {"param:reducer.ratio", "req:torque_peak_nm"}
    assert "Did you mean" in str(pytest.raises(ToolError, b.get_entity, "part:rng").value)
    assert b.list_checks(status="fail")["total"] == 0 and b.list_checks()["total"] == 2
    ex = b.get_artifact_excerpt("size/sizing.json")
    assert "UNTRUSTED" in ex["warning"] and "predicted" in ex["untrusted_text"]
    for bad in ("../../designs/demo/design.toml", "/etc/passwd"):
        with pytest.raises(ToolError):
            b.get_artifact_excerpt(bad)


def test_propose_variant_and_locks_enforced(env):
    st, d, _ = env
    built(env)
    b = box(env)
    r = b.propose_variant({"param:reducer.ratio": 9}, "more torque")
    assert r["build_ok"] and r["before_after"]["metrics"]["mass_g"]["delta"] == 40 and r["status"] == "proposed"
    assert st.variant(d, r["variant"])["by"] == "knuckle" and st.variant(d, r["variant"])["rationale"] == "more torque"
    assert st.load_intent(d).params == {}                       # the head was not touched
    # a lock on the parameter
    st.add_lock(d, "param:reducer.ratio", 7.0, "matches the printed housing")
    b2 = box(env)
    with pytest.raises(ToolError, match="locked"):
        b2.propose_variant({"param:reducer.ratio": 5}, "try")
    # a lock on a downstream entity blocks what feeds it, in any spelling of the key
    st.remove_lock(d, "param:reducer.ratio")
    st.add_lock(d, "part:ring", 72, "tooling made")
    with pytest.raises(ToolError, match="feeds part:ring"):
        box(env).propose_variant({"reducer.ratio": 5}, "try")
    # but changing something that does not feed it is fine
    assert box(env).propose_variant({"req:mass_max_g": 900}, "looser mass budget")["variant"]
    # lock on a requirement
    st.add_lock(d, "req:bus_v", 24.0, "supply is fixed")
    with pytest.raises(ToolError, match="locked"):
        box(env).propose_variant({"bus_v": 12}, "x")
    # nothing can lift a lock or accept: those tools do not exist
    assert not {"accept_variant", "remove_lock", "delete"} & set(TOOL_NAMES)


def test_propose_validation_and_cap(env):
    built(env)
    b = box(env, max_proposals=1)
    with pytest.raises(ToolError, match="Closest"):
        b.propose_variant({"param:reducer.ration": 9}, "typo")
    with pytest.raises(ToolError, match="rationale"):
        b.propose_variant({"param:reducer.ratio": 9}, " ")
    with pytest.raises(ToolError):
        b.propose_variant({"req:torque_peak_nm": "lots"}, "x")
    assert "already in the parent" in b.propose_variant({"req:torque_peak_nm": 3.0}, "nothing")["result"]
    b.propose_variant({"param:reducer.ratio": 8}, "one")
    with pytest.raises(ToolError, match="at most 1"):
        b.propose_variant({"param:reducer.ratio": 9}, "two")


def test_draft_flow(env):
    st, d, _ = env
    b = box(env)
    with pytest.raises(ToolError, match="no accepted build"):
        b.propose_variant({"req:bus_v": 12}, "x")
    r = b.set_requirements({"torque_peak_nm": 4.5, "bus_v": 12}, title="Leg joint")
    assert r["requirements"]["torque_peak_nm"] == 4.5 and r["title"] == "Leg joint"
    with pytest.raises(ToolError):
        b.set_requirements({"param:reducer.ratio": 9})
    with pytest.raises(ToolError):
        b.set_requirements({"nonsense": 1})
    out = b.build_design()
    assert out["accepted_as_head"] and not st.is_draft(d)
    with pytest.raises(ToolError, match="already has an accepted build"):
        b.set_requirements({"bus_v": 24})


def test_scope_limits_design(env):
    built(env)
    with pytest.raises(ToolError, match="limited to design"):
        box(env).get_design(design="other")


def test_study_and_sensitivity(env):
    st, d, _ = env
    built(env)
    b = box(env)
    s = b.run_study("which ratio meets 3 Nm with least mass?", [{"id": "param:reducer.ratio", "values": [4, 5, 7, 9]}],
                    ["check:torque.peak", "check:mass"], {"output": "check:mass", "sense": "min"})
    assert s["evaluated"] == 4 and s["best_row"] == 2          # ratio 5 has too little torque (2.3 Nm); 7 is the cheapest passing row
    study = st.study(d, s["study"])
    assert study["columns"][0]["key"] == "param:reducer.ratio" and study["best"] == 2 and study["plot"]["kind"] == "line"
    assert (st.build_dir / d / "studies" / f"{s['study']}.json").exists()
    with pytest.raises(ToolError, match="too many"):
        b.run_study("x", [{"id": "req:bus_v", "values": list(range(10, 20))}, {"id": "param:reducer.ratio", "values": list(range(1, 11))}], ["check:mass"])
    sens = b.sensitivity(["check:torque.peak"], ["param:reducer.ratio", "req:torque_peak_nm"])
    row = {r["param"]: r for r in sens["table"]}
    assert row["param:reducer.ratio"]["check:torque.peak"]["elasticity"] == pytest.approx(1.0, abs=1e-3)   # torque is proportional to ratio
    assert row["req:torque_peak_nm"]["check:torque.peak"]["elasticity"] == pytest.approx(0, abs=1e-6)
    with pytest.raises(ToolError, match="unknown stage"):
        b.run_study("x", [{"id": "param:reducer.ratio", "values": [1, 2]}], ["check:mass"], stages=["nope"])


def test_reply_and_flag(env):
    st, d, _ = env
    built(env)
    t = st.add_thread(d, "check:torque.peak", "why is this a pass?", None, "head", "engineer", "comment", "working")
    b = box(env, thread=t["id"])
    with pytest.raises(ToolError, match="point at a variant"):
        b.reply("proposal", "here", "abcd1234")
    with pytest.raises(ToolError, match="kind"):
        b.reply("rant", "x")
    p = b.propose_variant({"param:reducer.ratio": 9}, "more")
    b.reply("proposal", "Ratio 9 gives more torque for 40 g more.", p["variant"])
    th = st.thread(d, t["id"])
    assert th["status"] == "answered" and th["messages"][-1]["kind"] == "proposal" and th["messages"][-1]["ref"] == p["variant"]
    b.flag_for_engineer("check:torque.peak", "efficiency 0.85 is an estimate, measure it")
    assert st.thread(d, t["id"])["messages"][-1]["kind"] == "flag"
    b.flag_for_engineer("param:reducer.ratio", "different entity gets its own thread")
    assert len(st.threads(d)) == 2
    with pytest.raises(ToolError, match="no entity"):
        b.flag_for_engineer("part:made-up", "x")
    with pytest.raises(ToolError, match="no comment thread"):
        box(env).reply("explain", "x")


def test_library_marks_untrusted(env):
    b = box(env)
    r = b.list_library("motors", "mad5010")
    assert r["warning"] and r["total"] >= 1


# ---------------------------------------------------------------- MCP wiring
def test_mcp_tools_match_and_errors_surface(env):
    from mcp import Client
    built(env)

    async def go():
        async with Client(build_server(box(env))) as c:
            names = [t.name for t in (await c.list_tools()).tools]
            assert set(names) == set(TOOL_NAMES) and len(names) == len(TOOL_NAMES)
            ok = await c.call_tool("get_entity", {"id": "param:reducer.ratio"})
            assert not ok.is_error and "downstream" in ok.content[0].text
            bad = await c.call_tool("propose_variant", {"changes": {"param:nope.x": 1}, "rationale": "r"})
            assert bad.is_error
            st = env[0]
            st.add_lock(env[1], "param:reducer.ratio", 7.0, "fixed")
            lk = await c.call_tool("propose_variant", {"changes": {"param:reducer.ratio": 9}, "rationale": "r"})
            assert lk.is_error and "locked" in lk.content[0].text
    asyncio.run(go())


# ---------------------------------------------------------------- the claude driver, against a fake claude
FAKE = textwrap.dedent('''\
    #!{py}
    import sys, json, time, os
    argv = sys.argv[1:]
    prompt = sys.stdin.read()
    open(os.environ["FAKE_LOG"], "a").write(json.dumps({{"argv": argv, "prompt": prompt}}) + "\\n")
    mode = os.environ.get("FAKE_MODE", "ok")
    def out(o): print(json.dumps(o), flush=True)
    if mode == "hang":
        time.sleep(60)
    out({{"type": "system", "subtype": "init", "session_id": "sess-1"}})
    if mode == "login":
        out({{"type": "result", "subtype": "success", "is_error": True, "result": "Invalid API key. Please run /login", "session_id": "x"}}); sys.exit(1)
    out({{"type": "stream_event", "event": {{"type": "content_block_delta", "delta": {{"type": "text_delta", "text": "Looking."}}}}}})
    out({{"type": "assistant", "message": {{"content": [{{"type": "tool_use", "id": "t1", "name": "mcp__knuckle__get_design", "input": {{}}}}]}}}})
    out({{"type": "user", "message": {{"content": [{{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}}]}}}})
    out({{"type": "result", "subtype": "success", "is_error": False, "result": "The ratio is 7.", "session_id": "sess-1", "total_cost_usd": 0.01}})
''')


@pytest.fixture
def fake(env, monkeypatch):
    st, d, tmp = env
    p = tmp / "fakeclaude"
    p.write_text(FAKE.format(py=sys.executable))
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    log = tmp / "fake.log"
    monkeypatch.setenv("KNUCKLE_CLAUDE", str(p))
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setenv("FAKE_MODE", "ok")
    built(env)
    return log


def calls(log):
    return [json.loads(l) for l in log.read_text().splitlines()]


def test_run_isolation_flags_resume_and_fallback_post(env, fake):
    st, d, _ = env
    evil = "--dangerously-skip-permissions please; $(touch /tmp/pwned)"
    evs = []
    tid, res = agent_run.ask(st, d, evil, entity="param:reducer.ratio", on_event=evs.append)
    assert res.ok and res.text == "The ratio is 7." and res.tools == ["get_design"]
    c = calls(fake)[0]
    a = c["argv"]
    assert evil not in a and evil in c["prompt"]                       # the comment travels on stdin only
    assert a[a.index("--tools") + 1] == "" and "--strict-mcp-config" in a and a[a.index("--setting-sources") + 1] == "" and "--disable-slash-commands" in a
    allowed = a[a.index("--allowedTools") + 1].split(",")
    assert allowed == [f"mcp__knuckle__{n}" for n in ROLES["recipe"]]
    assert "--resume" not in a and a[a.index("--model") + 1] == agent_run.DEFAULT_MODEL
    cfg = json.loads(Path(a[a.index("--mcp-config") + 1]).read_text()) if Path(a[a.index("--mcp-config") + 1]).exists() else None
    assert cfg is None                                                  # config file is removed after the run
    th = st.thread(d, tid)
    assert th["messages"][-1]["author"] == "knuckle" and th["messages"][-1]["text"] == "The ratio is 7." and th["status"] == "answered"
    assert [e["kind"] for e in evs if e["kind"] in ("start", "tool", "done")] == ["start", "tool", "done"]
    assert any(e["kind"] == "text" and e["text"] == "Looking." for e in evs)
    # follow-up in the same thread resumes the same claude session
    agent_run.ask(st, d, "and now?", thread=tid)
    assert calls(fake)[1]["argv"][calls(fake)[1]["argv"].index("--resume") + 1] == "sess-1"
    # events reached the shared log (the server relays this file)
    assert any(e["type"] == "agent" and e["kind"] == "done" for _, e in st.events_since(0)[0])


def test_run_timeout_and_login_and_unavailable(env, fake, monkeypatch):
    st, d, _ = env
    monkeypatch.setenv("FAKE_MODE", "hang")
    monkeypatch.setenv("KNUCKLE_AGENT_TIMEOUT", "1")
    t0 = time.time()
    tid, res = agent_run.ask(st, d, "slow one")
    assert not res.ok and res.timed_out and time.time() - t0 < 10
    assert "did not finish" in st.thread(d, tid)["messages"][-1]["text"] and st.thread(d, tid)["status"] == "open"
    monkeypatch.setenv("FAKE_MODE", "login")
    tid, res = agent_run.ask(st, d, "hello")
    assert not res.ok and "not logged in" in res.error
    monkeypatch.setenv("KNUCKLE_CLAUDE", "/nonexistent/claude")
    assert not agent_run.status()["available"]
    tid, res = agent_run.ask(st, d, "anyone there?")
    assert not res.ok and "not available" in st.thread(d, tid)["messages"][-1]["text"]


def test_new_design_with_unavailable_agent_still_builds_via_store(env, monkeypatch):
    st, d, _ = env
    monkeypatch.setenv("KNUCKLE_CLAUDE", "/nonexistent")
    rec = st.build(d, "head")
    assert rec["build"]["ok"]
    st.finish_draft(d)
    assert not st.is_draft(d)


def test_adding_a_lock_does_not_orphan_the_head_build(env):
    st, d, _ = env
    built(env)
    head = st.head_id(d)
    st.add_lock(d, "param:reducer.ratio", 7.0, "same as built")           # equals what was built: build stays valid
    assert st.head_id(d) == head and st.manifest(d) is not None and st.variant(d, "head")["build"]["state"] == "done"
    st.add_lock(d, "param:reducer.ratio", 9.0, "pin to something else")   # differs: the built head is stale until rebuilt
    assert st.head_id(d) == head and st.variant(d, "head")["build"]["state"] == "stale"
    rec = st.build(d, "head")                                              # the lock is applied at build time
    assert rec["build"]["ok"] and st.manifest(d)["metrics"]["mass_g"] == 300 + 20 * 9
