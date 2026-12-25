"""The HTTP API, security guards, the job queue and server-sent events, with stub stages and no agent installed."""
import inspect
import json
import shutil
import socket
import threading
import time
import urllib.request

import pytest
from fastapi.testclient import TestClient

from knuckle import engine, server
from knuckle.store import Store
from test_agent import stub_graph


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(engine, "graph", stub_graph(sleep=0.0))
    monkeypatch.setattr(Store, "load_stages", lambda self: [])
    monkeypatch.setenv("KNUCKLE_CLAUDE", "/nonexistent/claude")
    st = Store(tmp_path / "home")
    app = server.create_app(st)
    c = TestClient(app, base_url="http://localhost")
    c.st, c.jobs = st, app.app.state.jobs
    return c


def wait_job(c, jid, states=("done", "failed", "superseded", "cancelled"), timeout=20):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = c.get(f"/api/jobs/{jid}").json()
        if j["state"] in states:
            return j
        time.sleep(0.05)
    raise AssertionError(f"job {jid} stuck: {j}")


def new_design(c, brief="A 3 Nm joint for a bench-top leg"):
    r = c.post("/api/designs", json={"brief": brief, "name": "demo"})
    assert r.status_code == 200, r.text
    j = wait_job(c, r.json()["job"])
    assert j["state"] == "done", j
    return "demo"


def test_health_and_new_design_without_agent(api):
    h = api.get("/api/health").json()
    assert h["agent"] is False and h["version"] and "claude" in h["agent_note"]
    d = new_design(api)
    st = api.st
    assert not st.is_draft(d)
    th = api.get(f"/api/designs/{d}/threads").json()
    assert len(th) == 1 and th[0]["messages"][-1]["author"] == "knuckle" and "not available" in th[0]["messages"][-1]["text"]
    idx = api.get("/data/index.json").json()
    assert idx[0]["design"] == d and idx[0]["head"] == st.head_id(d) and idx[0]["variants"][0]["status"] == "accepted"
    m = api.get(f"/data/{d}/{st.head_id(d)}/manifest.json").json()
    assert m["design"] == d and m["variant"] == st.head_id(d)
    assert api.get(f"/data/{d}/threads.json").json()[0]["id"] == th[0]["id"]
    assert api.get("/").status_code == 200                      # studio or the honest fallback page
    assert api.get("/api/designs").json()[0]["design"] == d
    assert api.get("/api/nothing").status_code == 404


def test_variants_locks_accept_flow(api):
    d = new_design(api)
    head = api.st.head_id(d)
    r = api.post(f"/api/designs/{d}/build", json={"changes": {"param:reducer.ratio": 9}, "title": "more ratio"})
    assert r.status_code == 200
    vid = r.json()["variant"]
    assert wait_job(api, r.json()["job"])["state"] == "done"
    v = {x["id"]: x for x in api.get(f"/api/designs/{d}").json()["variants"]}
    assert v[vid]["status"] == "proposed" and v[vid]["parent"] == head and v[vid]["by"] == "engineer"
    cmp = api.get(f"/api/designs/{d}/compare", params={"a": "head", "b": vid}).json()
    assert cmp["metrics"]["mass_g"]["delta"] == 40
    # building the same thing again is instant and returns the same variant
    r2 = api.post(f"/api/designs/{d}/build", json={"changes": {"reducer.ratio": 9}}).json()
    assert r2["variant"] == vid and api.get(f"/api/jobs/{r2['job']}").json()["state"] == "done"
    # locks: the engineer can lock, and then even the engineer's own build must unlock first
    assert api.post(f"/api/designs/{d}/locks", json={"target": "param:reducer.ratio", "value": 9, "reason": "housing"}).status_code == 200
    blocked = api.post(f"/api/designs/{d}/build", json={"changes": {"param:reducer.ratio": 5}})
    assert blocked.status_code == 409 and "locked" in blocked.json()["error"]
    assert api.delete(f"/api/designs/{d}/locks/param:reducer.ratio").status_code == 200
    assert api.delete(f"/api/designs/{d}/locks/param:reducer.ratio").status_code == 404
    assert api.post(f"/api/designs/{d}/variants/{vid}/accept").status_code == 200
    assert api.st.head_id(d) == vid and api.st.load_intent(d).params["param:reducer.ratio"] == 9
    assert api.post(f"/api/designs/{d}/variants/{vid}/reject").status_code == 409     # the head cannot be rejected
    assert api.post(f"/api/designs/{d}/variants/{head}/reject").status_code == 200


def test_threads_and_agent_unavailable(api):
    d = new_design(api)
    t = api.post(f"/api/designs/{d}/threads", json={"entity": "check:mass", "anchor": {"point": [1, 2, 3]}, "variant": "head", "text": "why 440 g?"}).json()
    assert t["entity"] == "check:mass" and t["messages"][0]["author"] == "engineer"
    for _ in range(100):
        th = api.get(f"/api/designs/{d}/threads").json()
        cur = next(x for x in th if x["id"] == t["id"])
        if cur["status"] != "working":
            break
        time.sleep(0.05)
    assert cur["status"] == "open" and "could not answer" in cur["messages"][-1]["text"]
    assert api.patch(f"/api/designs/{d}/threads/{t['id']}", json={"status": "resolved"}).json()["status"] == "resolved"
    assert api.patch(f"/api/designs/{d}/threads/{t['id']}", json={"status": "bogus"}).status_code == 422
    m = api.post(f"/api/designs/{d}/threads/{t['id']}/messages", json={"text": "and now?"})
    assert m.status_code == 200
    a = api.post(f"/api/designs/{d}/ask", json={"text": "what limits the torque?", "entity": "check:torque.peak"})
    assert a.status_code == 200 and wait_job(api, a.json()["job"])["state"] == "failed"      # no agent: said so, nothing else broke


def robot(st, name="mower"):
    """What the exporter of a robot leaves behind: a row in the index and a build folder, but no design.toml."""
    (st.build_dir / name / "v1").mkdir(parents=True)
    rows = json.loads((st.build_dir / "index.json").read_text())
    (st.build_dir / "index.json").write_text(json.dumps(rows + [{"design": name, "title": "Mower", "head": "v1", "kind": "robot", "variants": [{"id": "v1"}]}]))
    return name


def test_comments_on_a_robot_are_kept_and_nobody_is_asked(api):
    joint, d = new_design(api), robot(api.st)
    said = len(api.jobs.jobs)
    t = api.post(f"/api/designs/{d}/threads", json={"entity": "part:coil", "anchor": {"point": [1, 2, 3]}, "variant": "v1", "text": "thicker wire?"})
    assert t.status_code == 200 and t.json()["status"] == "open" and t.json()["anchor"]["point"] == [1, 2, 3], t.text
    tid = t.json()["id"]
    m = api.post(f"/api/designs/{d}/threads/{tid}/messages", json={"text": "or a second turn"}).json()
    assert m["status"] == "open" and [x["text"] for x in m["messages"]] == ["thicker wire?", "or a second turn"]
    assert api.patch(f"/api/designs/{d}/threads/{tid}", json={"status": "resolved"}).json()["status"] == "resolved"
    assert len(api.jobs.jobs) == said                                                       # no agent, no build
    assert api.get(f"/data/{d}/threads.json").json() == api.get(f"/api/designs/{d}/threads").json()
    # it is still a robot: listed once, not one of our designs, and nothing else than talk works on it
    assert [r["design"] for r in api.get("/data/index.json").json()] == [joint, d] and api.st.designs() == [joint]
    for path, body in (("build", {}), ("ask", {"text": "why?"}), ("locks", {"target": "param:x", "value": 1})):
        assert api.post(f"/api/designs/{d}/{path}", json=body).status_code == 404, path
    # a design that does not exist cannot be commented on, and gets no folder
    assert api.post("/api/designs/nobody/threads", json={"entity": "part:coil", "text": "x"}).status_code == 404
    assert not (api.st.designs_dir / "nobody").exists()


def test_comments_outlive_the_build_folder(api):
    d = robot(api.st)
    api.post(f"/api/designs/{d}/threads", json={"entity": "part:coil", "variant": "v1", "text": "keep me"})
    shutil.rmtree(api.st.build_dir)
    again = TestClient(server.create_app(api.st), base_url="http://localhost")
    assert again.get(f"/data/{d}/threads.json").status_code == 404                           # no robot to look at
    robot(api.st)                                                                            # its exporter runs while the server is up
    assert again.get(f"/data/{d}/threads.json").json()[0]["messages"][0]["text"] == "keep me"
    # comments that cannot be read are one design's problem
    (api.st.designs_dir / d / "threads.json").write_text("[oops")
    assert TestClient(server.create_app(api.st), base_url="http://localhost").get("/api/health").status_code == 200


def test_guards(api):
    d = new_design(api)
    # path traversal into designs/ and out of build/
    for p in ("/data/../designs/demo/design.toml", "/data/%2e%2e/designs/demo/design.toml", "/data/..%2fdesigns/demo/design.toml",
              f"/data/{d}/../../designs/demo/design.toml", "/%2e%2e/%2e%2e/etc/passwd"):
        r = api.get(p)
        assert r.status_code in (404, 400, 307) or "name =" not in r.text, p
        assert "brief" not in r.text, p
    assert api.get(f"/api/designs/..%2f..%2fetc").status_code in (404, 400)
    assert api.get("/api/designs/Bad_Name").status_code == 400
    assert api.post("/api/designs", json={"brief": "x" * 5000}).status_code == 422
    big = api.post("/api/designs", content=b'{"brief": "' + b"a" * 70000 + b'"}', headers={"content-type": "application/json"})
    assert big.status_code == 413
    assert api.post("/api/designs", content=b"brief=hello", headers={"content-type": "text/plain"}).status_code == 415
    assert api.post("/api/designs", json={"brief": "fine brief"}, headers={"origin": "http://evil.example"}).status_code == 403
    ok = api.post(f"/api/designs/{d}/build", json={}, headers={"origin": "http://localhost"})
    assert ok.status_code == 200
    # shell metacharacters in text are just text
    t = api.post(f"/api/designs/{d}/threads", json={"entity": "check:mass", "text": "$(rm -rf /) `id` ; --help\n"}).json()
    assert t["messages"][0]["text"].startswith("$(rm")
    assert api.post(f"/api/designs/{d}/threads", json={"entity": "bad id; ls", "text": "x"}).status_code == 422
    assert api.post(f"/api/designs/{d}/build", json={"changes": {"param:x": {"nested": 1}}}).status_code == 422
    # a proxy that keeps the /knuckle/ prefix works too
    assert api.get("/knuckle/api/health").status_code == 200 and api.get("/knuckle/data/index.json").status_code == 200
    r = api.get("/knuckle", follow_redirects=False)     # the page's relative addresses need the slash
    assert r.status_code == 307 and r.headers["location"] == "knuckle/"
    # loopback only: serve() has no host argument
    assert "host" not in inspect.signature(server.serve).parameters


def test_newer_build_supersedes_older(api, monkeypatch):
    monkeypatch.setattr(engine, "graph", stub_graph(sleep=0.7))
    d = new_design(api)
    a = api.post(f"/api/designs/{d}/build", json={"changes": {"param:reducer.ratio": 5}}).json()
    for _ in range(100):
        if api.get(f"/api/jobs/{a['job']}").json()["state"] == "running":
            break
        time.sleep(0.02)
    b = api.post(f"/api/designs/{d}/build", json={"changes": {"param:reducer.ratio": 9}}).json()
    c = api.post(f"/api/designs/{d}/build", json={"changes": {"param:reducer.ratio": 11}}).json()
    ja, jb, jc = (wait_job(api, x["job"]) for x in (a, b, c))
    assert ja["state"] == "superseded" and jb["state"] == "superseded" and jc["state"] == "done"
    ids = {v["id"] for v in api.get(f"/api/designs/{d}").json()["variants"]}
    assert c["variant"] in ids and a["variant"] not in ids and b["variant"] not in ids      # nobody ever saw those builds
    assert api.st.manifest(d, c["variant"]) is not None


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def test_sse_stream_over_real_socket(tmp_path, monkeypatch):
    import uvicorn
    monkeypatch.setattr(engine, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(engine, "graph", stub_graph())
    monkeypatch.setattr(Store, "load_stages", lambda self: [])
    monkeypatch.setenv("KNUCKLE_CLAUDE", "/nonexistent/claude")
    st = Store(tmp_path / "home")
    app = server.create_app(st)
    port = free_port()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    for _ in range(100):
        if srv.started:
            break
        time.sleep(0.05)
    try:
        base = f"http://127.0.0.1:{port}"
        req = urllib.request.Request(f"{base}/api/designs", data=json.dumps({"brief": "A joint", "name": "demo"}).encode(), headers={"content-type": "application/json"})
        job = json.loads(urllib.request.urlopen(req).read())["job"]
        got, ids = [], []
        with urllib.request.urlopen(f"{base}/api/events?since=0", timeout=15) as r:
            assert r.headers["content-type"].startswith("text/event-stream")
            t0 = time.time()
            while time.time() - t0 < 12:
                line = r.readline().decode()
                if line.startswith("id:"):
                    ids.append(int(line[3:]))
                if line.startswith("data:"):
                    e = json.loads(line[5:])
                    got.append(e)
                    if e["type"] == "job" and e.get("job") == job and e["state"] == "done":
                        break
        types = {e["type"] for e in got}
        assert {"stage", "job", "variant", "thread"} <= types
        assert ids == sorted(ids) and any(e["type"] == "stage" and e["stage"] == "size" and e["state"] == "done" for e in got)
        # resume: Last-Event-ID continues after the given offset
        req = urllib.request.Request(f"{base}/api/events", headers={"Last-Event-ID": str(ids[-1])})
        with urllib.request.urlopen(req, timeout=5) as r:
            assert r.readline().decode().startswith("retry:")
    finally:
        srv.should_exit = True
        th.join(5)
