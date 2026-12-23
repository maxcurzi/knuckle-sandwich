import tomllib
import pytest
from knuckle import engine
from knuckle.engine import Graph
from knuckle.schema import DesignIntent


@pytest.fixture
def intent():
    return DesignIntent(**tomllib.load(open(engine.ROOT / "designs/knuckle-one/design.toml", "rb")))


def test_cache_cutoff_and_failures(intent, tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "CACHE", tmp_path)
    g, ran = Graph(), []

    @g.stage("a", uses=("requirements",))
    def a(c): ran.append("a"); c.dump("x.json", c.intent.requirements.torque_peak_nm > 1)

    @g.stage("b", deps=("a",), uses=("params:reducer.",))
    def b(c): ran.append("b"); c.dump("y.json", [c.load("a/x.json"), c.param("reducer.type")])

    @g.stage("bad", deps=("a",))
    def bad(c): raise ValueError("no")

    @g.stage("after", deps=("bad", "b"))
    def after(c): ran.append("after")

    _, r = g.build(intent)
    assert {x.name: x.ok for x in r} == {"a": True, "b": True, "bad": False, "after": False}
    assert ran == ["a", "b"]

    ran.clear(); intent.requirements.torque_peak_nm = 4      # a reruns, same output, so b does not
    g.build(intent, ["b"]); assert ran == ["a"]

    ran.clear(); intent.params["param:reducer.type"] = "planetary"
    f, _ = g.build(intent, ["b"]); assert ran == ["b"]
    assert "planetary" in (f["b"] / "y.json").read_text()

    ran.clear(); intent.params.clear(); intent.requirements.torque_peak_nm = 3   # reverting is free
    g.build(intent, ["b"]); assert ran == []
