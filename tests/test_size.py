"""Sizing, parts list, pack and studies. Quick tests run in well under a minute on a busy machine; @slow ones sweep more."""
import json, os, shutil, tomllib
from pathlib import Path

import numpy as np
import pytest

from knuckle import engine
from knuckle.engine import Graph
from knuckle.recipes.joint import graph as G
from knuckle.schema import DesignIntent, DesignPoint, Check, Entity, Manifest, JointRequirements
from knuckle.recipes.joint.sizing import Lib, search, evaluate_design, design_point, checks_for, entities_for
from knuckle.recipes.joint.sizing import evaluate as ev
from knuckle.recipes.joint.sizing.gears import cycloid_rho_min, lewis_y, undercut_min_teeth, contact_ratio_external
from knuckle.recipes.joint.sizing.model import Env, planetary_table, cycloid_table, mi_eval, mat_eval, matsel_exact, REQS
from knuckle.recipes.joint.sizing.lib import K, k_override


@pytest.fixture(scope="module")
def lib():
    return Lib.load()


@pytest.fixture(scope="module")
def default_res(lib):
    return search(JointRequirements(), lib)


def intent():
    return DesignIntent(**tomllib.load(open(engine.ROOT / "designs/knuckle-one/design.toml", "rb")))


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """One real build of the size stage (default requirements) shared by the stage, bom, pack and study tests."""
    from unittest import mock
    cache = tmp_path_factory.mktemp("cache")
    import knuckle.recipes.joint.stages.size  # noqa: F401  (registers the stage)
    with mock.patch.object(engine, "CACHE", cache):
        it = intent()
        folders, recs = G.build(it, ["size"])
        _, recs2 = G.build(it, ["size"])
        yield dict(it=it, folders=folders, recs=recs, recs2=recs2, cache=cache)


# ----------------------------------------------------------------------------------- model against the numbers written in docs/research/checks.json
def test_cycloid_reference_geometry_reproduces_the_research_numbers(lib):
    """R33 N12 Rr3.5 E1.6, 7 mm discs, 6 pins, MR84ZZ rollers, 6802 eccentric bearings (docs/research/checks.json, 'COMMIT TO')."""
    env = Env.make(JointRequirements(), lib)
    assert abs(float(cycloid_rho_min(33, 12, 1.6)) - 9.9) < 0.1
    P = dict(R=[33.], N=[12.], Rr=[3.5], E=[1.6], t=[7.], n_pins=[6.], roller=[env.roller_bearings.index("MR84ZZ")], ecc=[env.ecc_bearings.index("6802-2RS")])
    T = cycloid_table(env, P)
    assert T["ok"][0] and T["ratio"][0] == 11
    assert T["pin_R"][0] == 20.0                                       # pins at 20.0 mm
    assert abs(T["wall_root"][0] - 2.2) < 0.01 and abs(T["wall_seat"][0] - 2.3) < 0.01 and abs(T["hole_gap"][0] - 8.6) < 0.01
    assert abs(2 * T["hole_r"][0] - 11.4) < 0.01                      # 11.4 mm holes
    assert abs(T["od_red"][0] - 82.0) < 1e-9                           # 2 x (33.1 + 2.0 + 1.75 + 2 x 1.75... screws outside the lobes) = what mech/spec.py builds
    # lobe force at 3 Nm: 28 N per disc (ideal sharing), Hertz about 21 MPa in PETG with ideal sharing
    assert abs(T["F_lobe1"][0] * 3.0 - 28.4) < 0.5
    petg = lib.mat_ids.index("PETG")
    E = env.mat["E"][petg]
    estar = E / (2 * (1 - K.poisson**2))
    f_ideal = T["fH2"][0] / K.k_sharing_cyc
    assert abs(np.sqrt(estar * f_ideal * 3.0) - 21.0) < 3.0           # library E of PETG is now 1700 MPa: a little stiffer than the research sheet assumed
    # play: 0.05 mm per flank gives 0.6 deg
    c = 0.05
    assert abs(np.degrees(c * (2 / (1.6 * 11) + 2 / 20.0)) - 0.61) < 0.02


def test_planetary_reference_geometry_reproduces_the_research_numbers(lib):
    """12/30/72, module 1.0, 25 deg, 3 planets (docs/research/checks.json): 7:1, tip gap 4.4 mm, undercut limit 11.2, about 10 MPa at 3 Nm."""
    env = Env.make(JointRequirements(), lib)
    P = dict(zs=[12.], zp=[30.], n=[3.], mod=[1.0], pa=[25.], hx=[20.], face=[13.])
    T = planetary_table(env, P)
    assert T["ok"][0] and T["ratio"][0] == 7.0
    assert abs(T["tip_gap"][0] - 4.4) < 0.1
    assert abs(float(undercut_min_teeth(25.0, 0.0)) - 11.2) < 0.05
    sigma_sun = T["kbS"][0] * (3.0 + T["tc"][0])
    assert 8.0 < sigma_sun < 13.0                                      # research: about 10 MPa with the 1.4 sharing factor
    # backlash of the 12/30/72 pair at 0.05 mm per flank: about 0.55 deg (COMPAct measured 0.59)
    c = 0.05; rc = 21.0
    assert abs(np.degrees(4 * c / rc) - 0.55) < 0.03


def test_electrical_power_balance(lib):
    """The amplitude convention: 1.5 vq iq = 1.5 R i^2 + (2/3 Kt w)(1.5 i) = copper loss + shaft power Kt i w (the 2/3 matters)."""
    mot = lib.raw_motors["mad5010-110"]
    i, w = 3.0, 100.0
    p_el = 1.5 * (mot["R"] * i + 2 / 3 * mot["Kt"] * w) * i
    assert abs(p_el - (1.5 * mot["R"] * i**2 + mot["Kt"] * i * w)) < 1e-9
    assert abs(mot["Kt"] * mot["kv"] * 2 * np.pi / 60 * 1.5 - 1.5 * mot["Kt"] * mot["kv"] * 2 * np.pi / 60) < 1e-12
    assert abs(8.27 / mot["kv"] - mot["Kt"]) < 0.001                  # Kt = 8.27/KV (library convention)


def test_speed_limit_is_the_voltage_balance(lib):
    """At the reported top speed the voltage needed equals the bus limit."""
    req = JointRequirements()
    env = Env.make(req, lib)
    P = dict(zs=[12.], zp=[30.], n=[3.], mod=[1.0], pa=[25.], hx=[20.], face=[14.])
    T = planetary_table(env, P)
    cm, cd, _ = env.combos()
    M = mi_eval(env, T, np.zeros(len(cm), int), cm, cd)
    k = 0
    N, Kt, L, pp = T["ratio"][0], env.mot["Kt"][k], env.mot["L"][k], env.mot["pp"][k]
    wm = M["speed_cont"][k] * N
    i = M["i_c"][k]
    v = np.sqrt((M["Rt"][k] * i + 2 / 3 * Kt * wm) ** 2 + (pp * wm * L * i) ** 2)
    assert abs(v - M["vlim"][k]) < 1e-6


def test_sizing_agrees_with_the_search_for_the_same_row(default_res, lib):
    """describe_one on the best candidate's spec gives the same numbers as the search found."""
    b = default_res.best
    again = ev.describe_one(default_res.env, b["spec"], detail=False)
    for k in ("torque_peak_nm", "torque_cont_nm", "mass_g", "bom_gbp", "od_mm", "length_mm"):
        assert again["metrics"][k] == pytest.approx(b["metrics"][k])


# ----------------------------------------------------------------------------------- six very different requirement sets
CASES = {
    "default": {},
    "small_fast": dict(torque_peak_nm=0.5, torque_cont_nm=0.2, speed_min_rad_s=40, od_max_mm=90, length_max_mm=90, mass_max_g=450, bom_max_gbp=120, payload_kg=0.05),
    "big_slow": dict(torque_peak_nm=5.0, torque_cont_nm=2.5, speed_min_rad_s=6, mass_max_g=900, bom_max_gbp=200),
    "tiny_od": dict(od_max_mm=64.0),
    "twelve_volt": dict(bus_v=12.0),
    "cheap": dict(bom_max_gbp=95.0),
    "impossible": dict(torque_peak_nm=30.0, torque_cont_nm=15.0, od_max_mm=60.0, length_max_mm=60.0, mass_max_g=300, backlash_max_deg=0.2, bom_max_gbp=60.0),
}


@pytest.mark.parametrize("name", [pytest.param(n, marks=() if n in ("small_fast", "tiny_od") else pytest.mark.slow) for n in CASES])
def test_requirement_sets(name, lib):
    req = JointRequirements(**CASES[name])
    res = search(req, lib)
    assert res.best is not None, "a design (or the nearest one) must always be returned"
    m = res.best["metrics"]
    if res.feasible:
        assert res.n_feasible > 0 and all(v <= 1e-9 for v in res.best["violations"].values())
        assert m["torque_peak_nm"] >= req.torque_peak_nm - 1e-9 and m["od_mm"] <= req.od_max_mm + 1e-9
        assert m["bom_gbp"] <= req.bom_max_gbp + 1e-9 and m["backlash_deg"] <= req.backlash_max_deg + 1e-9
        assert len(res.pareto) >= 1 and res.infeasible is None
    else:
        inf = res.infeasible
        assert inf and inf["blocking"], "the blocking requirement must be named"
        assert res.n_feasible == 0
        viol = {k for k, v in res.best["violations"].items() if v > 1e-6}
        named = {b["requirement"] for b in inf["blocking"]}
        assert viol <= named | {"bus_v"} and named - {"bus_v"} <= viol
        for b in inf["blocking"]:
            assert b["shortfall_pct"] > 0 and b["limited_by"] and "hint" in b
    assert res.deaths and sum(d["count"] for d in res.deaths) > 0
    assert res.stats["space"] > 1e6


@pytest.mark.slow
def test_case_outcomes_make_sense(lib):
    tiny = search(JointRequirements(**CASES["tiny_od"]), lib)
    assert not tiny.feasible
    b = {x["requirement"]: x for x in tiny.infeasible["blocking"]}
    assert "od_max_mm" in b and b["od_max_mm"]["limited_by"] == "electronics board"        # the board, not the gears, blocks it
    assert tiny.infeasible["single_blocker"]["requirement"] == "od_max_mm"
    # relaxing the diameter alone to what the nearest design needs is feasible
    need = tiny.infeasible["single_blocker"]["best_achievable"]
    assert search(JointRequirements(od_max_mm=need * 1.001), lib).feasible
    imp = search(JointRequirements(**CASES["impossible"]), lib)
    assert not imp.feasible and len(imp.infeasible["blocking"]) >= 3
    low = search(JointRequirements(**CASES["twelve_volt"]), lib)
    if low.feasible:
        assert low.best["metrics"]["speed_rad_s"] >= 12.0
    over = search(JointRequirements(bus_v=48.0), lib)                  # outside the driver's window: nearest design plus the voltage as blocker
    assert not over.feasible and any(b["requirement"] == "bus_v" for b in over.infeasible["blocking"])


def test_locks_are_respected(lib):
    r = search(JointRequirements(), lib, {"reducer.type": "planetary", "motor": "mad5010-110", "material.housing": "ASA", "reducer.module": 1.25})
    assert r.best["family"] == "planetary" and r.best["motor"] == "mad5010-110" and r.best["material_housing"] == "ASA"
    assert r.best["reducer"]["module"] == 1.25
    with pytest.raises(ValueError, match="hole pattern"):
        search(JointRequirements(), lib, {"motor": "gm5208-24"})


def test_dead_families_are_explained(default_res):
    reasons = {(d["family"], d["reason"]) for d in default_res.deaths}
    assert ("cycloidal", "disc lobe contact stress") in reasons       # PETG-class discs cannot carry 3 Nm
    assert any(d["requirement"] == "geometry" for d in default_res.deaths)
    assert all(0 <= d["share"] <= 1 for d in default_res.deaths)
    total = sum(d["count"] for d in default_res.deaths) + default_res.n_feasible
    assert total <= default_res.stats["space"] + 1


def test_pareto_is_non_dominated():
    rng = np.random.default_rng(1)
    O = rng.random((600, 4))
    m = ev.pareto_mask(O)
    for i in np.nonzero(m)[0]:
        assert not ((O <= O[i]).all(1) & (O < O[i]).any(1)).any()
    for i in np.nonzero(~m)[0][:100]:
        assert ((O <= O[i]).all(1) & (O < O[i]).any(1)).any() or (O == O[i]).all(1).sum() > 1


@pytest.mark.slow
def test_search_is_deterministic(lib, default_res):
    again = search(JointRequirements(), lib, describe=False)
    assert again.n_feasible == default_res.n_feasible


# ----------------------------------------------------------------------------------- the stage
def test_size_stage_files_and_contract(built):
    assert all(r.ok for r in built["recs"]), [r.error for r in built["recs"]]
    f = built["folders"]["size"]
    dp = DesignPoint(**json.loads((f / "sizing.json").read_text()))
    assert dp.motor in Lib.load().raw_motors and dp.reducer_type in ("planetary", "cycloidal")
    checks = [Check(**c) for c in json.loads((f / "checks.json").read_text())]
    ents = {e["id"]: Entity(**e) for e in json.loads((f / "entities.json").read_text())}
    ids = set(ents)
    assert all(d in ids for e in ents.values() for d in e.depends_on), "every depends_on target must exist"
    assert all(e in ids for c in checks for e in c.entities)
    assert all(c.id in ids for c in checks)
    needed = {"check:size.torque_peak", "check:size.torque_cont", "check:size.speed", "check:thermal.winding", "check:thermal.housing", "check:thermal.driver",
              "check:size.mass", "check:cost.bom", "check:size.od"}
    assert needed <= {c.id for c in checks}
    assert any(c.id.startswith("check:stress.") for c in checks)
    bear = [c for c in checks if c.id.startswith("check:bearing.")]
    assert {"check:bearing.planet_static", "check:bearing.planet_life", "check:bearing.output_static", "check:bearing.tilting", "check:bearing.output_life"} <= {c.id for c in bear}
    assert all(c.status in ("pass", "warn", "fail") for c in bear)          # judged against the ratings in library/bearings.json
    for c in checks:
        assert c.title and c.method                                   # plain title, one sentence of method
    for e in ents.values():
        assert e.title and e.domain
    par = json.loads((f / "pareto.json").read_text())
    assert par["candidates"][0]["id"] == par["best"] and "deaths" in par
    sens = json.loads((f / "sensitivity.json").read_text())
    assert len(sens["elasticity"]) == len(sens["inputs"]) and len(sens["elasticity"][0]) == len(sens["metrics"])
    assert built["recs2"][0].cached                                    # sizing is cached: the second build does not rerun it


def test_size_stage_reports_an_infeasible_requirement_without_failing(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "CACHE", tmp_path / "cache")
    import knuckle.recipes.joint.stages.size  # noqa: F401
    it = intent()
    it.requirements = it.requirements.model_copy(update=dict(od_max_mm=64.0))
    folders, recs = G.build(it, ["size"])
    assert recs[0].ok
    dp = json.loads((folders["size"] / "sizing.json").read_text())
    assert dp["search"]["feasible"] is False and dp["search"]["infeasible"]["blocking"][0]["requirement"] == "od_max_mm"
    cks = {c["id"]: c for c in json.loads((folders["size"] / "checks.json").read_text())}
    assert cks["check:size.feasible"]["status"] == "fail" and cks["check:size.od"]["status"] == "fail"


@pytest.mark.slow
def test_size_params_and_locks_change_the_result(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "CACHE", tmp_path / "cache")
    import knuckle.recipes.joint.stages.size  # noqa: F401
    it = intent()
    it.params["param:reducer.type"] = "planetary"
    it.locks = [__import__("knuckle.schema", fromlist=["Lock"]).Lock(target="param:material.housing", value="PC")]
    folders, _ = G.build(it, ["size"])
    dp = json.loads((folders["size"] / "sizing.json").read_text())
    assert dp["reducer_type"] == "planetary" and dp["material_housing"] == "PC"


# ----------------------------------------------------------------------------------- bom and pack
def _upstream(tmp_path, built):
    from knuckle.recipes.joint.make import fixture
    sz = json.loads((built["folders"]["size"] / "sizing.json").read_text())
    up, _ = fixture.make_upstream(tmp_path / "up", with_step=False, sizing=sz)
    up["size"] = built["folders"]["size"]
    return built["it"], up


def test_bom_stage(tmp_path, built):
    it, up = _upstream(tmp_path, built)
    from knuckle.recipes.joint.stages import bom
    out = tmp_path / "bom"; out.mkdir()
    ctx = engine.Ctx(it, out, up, lambda m: None)
    bom.bom_stage(ctx)
    d = json.loads((out / "bom.json").read_text())
    cats = {l["category"] for l in d["lines"]}
    assert {"motor", "driver", "bearing", "magnet", "screw", "wire"} <= cats
    mag = [l for l in d["lines"] if l["category"] == "magnet"][0]
    assert mag["spare_qty"] == 1                                       # one extra magnet
    scr = [l for l in d["lines"] if l["category"] == "screw"][0]
    assert scr["spare_qty"] >= 0.2 * scr["qty"]
    wire = [l for l in d["lines"] if l["category"] == "wire"][0]
    assert wire["spare_qty"] == pytest.approx(wire["qty"] * 0.2, abs=0.001)
    motor = [l for l in d["lines"] if l["category"] == "motor"][0]
    assert motor["supplier"] and motor["url"].startswith("http") and "stock" in motor["stock_note"].lower()
    assert d["measure_on_arrival"] and d["stock_caveats"]
    assert d["totals"]["total_gbp"] == pytest.approx(d["totals"]["parts_with_spares_gbp"] + d["totals"]["filament_gbp"], abs=0.02)
    assert d["totals"]["lines_without_price"] == len(d["totals"]["unpriced"])
    for l in d["lines"]:
        if l["unit_price_gbp"] is None:
            assert l["line_gbp"] is None                               # a missing price is never invented
    csv = (out / "bom.csv").read_text().splitlines()
    assert csv[0].startswith("id,category,item") and csv[-1].startswith("total")
    for c in json.loads((out / "checks.json").read_text()):
        Check(**c)
    ids = {e["id"] for e in json.loads((out / "entities.json").read_text())}
    assert "file:bom.json" in ids


def test_pack_stage_merges_validates_and_gates_the_release(tmp_path, built):
    it, up = _upstream(tmp_path, built)
    from knuckle.recipes.joint.stages import pack
    # one stage writes a dangling link and one malformed check: both must be reported, not hidden
    bad = tmp_path / "up" / "mechanics"
    (bad / "entities.json").write_text(json.dumps([dict(id="part:x", title="X", domain="mechanical", depends_on=["part:does_not_exist"])]))
    (bad / "checks.json").write_text(json.dumps([dict(id="check:mech.ok", domain="mechanical", title="ok", status="pass"), dict(id="check:mech.bad", domain="nope")]))
    out = tmp_path / "pack"; out.mkdir()
    pack.pack_stage(engine.Ctx(it, out, up, lambda m: None))
    man = Manifest(**json.loads((out / "manifest.json").read_text()))
    rep = json.loads((out / "pack_report.json").read_text())
    assert man.metrics["release_ok"] == 0.0 and rep["reasons"]
    cks = {c.id: c for c in man.checks}
    assert cks["check:pack.links"].status == "fail" and cks["check:pack.files_valid"].status == "fail" and cks["check:pack.release"].status == "fail"
    ids = {e.id for e in man.entities}
    assert all(d in ids for e in man.entities for d in e.depends_on)    # dangling links are stripped from the manifest, kept in the report
    assert rep["dangling_entities"][0]["missing"] == ["part:does_not_exist"]
    for k in ("torque_peak_nm", "torque_cont_nm", "speed_rad_s", "ratio", "od_mm", "length_mm", "mass_g", "backlash_deg", "bom_gbp", "efficiency",
              "tw_max_c", "checks_pass", "checks_fail", "release_ok"):
        assert k in man.metrics, k
    assert "pm_deg" not in man.metrics and "swingup_success" not in man.metrics    # missing sources are left out, not zero
    assert man.metrics["checks_fail"] == sum(1 for c in man.checks if c.status == "fail" and c.id != "check:pack.release")
    assert man.files["sizing.json"] == "sizing.json" and man.files["sizing"] == "sizing.json"
    for rel in man.files.values():
        assert (out / rel).exists()
    assert os.stat(out / "sizing.json").st_nlink >= 2                    # hard link into the stage folder, no copy
    assert "manifest.json" in man.files and not (out / "checks.json").exists()


def test_publish_and_index(tmp_path, built):
    it, up = _upstream(tmp_path, built)
    from knuckle.recipes.joint.stages import pack
    out = tmp_path / "pack"; out.mkdir()
    pack.pack_stage(engine.Ctx(it, out, up, lambda m: None))
    b = tmp_path / "build"
    pack.publish(out, b, "knuckle-one", "head", status="accepted", head=True, design_title="Knuckle One")
    pack.publish(out, b, "knuckle-one", "v2", parent="head", title="bigger bearings")
    pack.update_index(b, "knuckle-one", "Knuckle One", dict(id="v2", status="rejected"))
    pack.update_index(b, "knuckle-one", "Knuckle One", dict(id="v2", status="proposed"))           # an engineer's decision is not overwritten
    idx = json.loads((b / "index.json").read_text())
    assert idx[0]["design"] == "knuckle-one" and idx[0]["head"] == "head" and idx[0]["title"] == "Knuckle One"
    v = {x["id"]: x for x in idx[0]["variants"]}
    assert v["head"]["status"] == "accepted" and v["v2"]["status"] == "rejected" and v["v2"]["parent"] == "head"
    m = Manifest(**json.loads((b / "knuckle-one" / "v2" / "manifest.json").read_text()))
    assert m.variant == "v2" and m.parent == "head"


def test_pack_depends_on_every_registered_stage():
    import knuckle.recipes.joint.stages.pack as p
    g = G
    assert "pack" in g.stages and "pack" not in list(g.stages["pack"].deps)
    for n in g.stages:
        if n != "pack":
            assert n in list(g.stages["pack"].deps)


# ----------------------------------------------------------------------------------- studies
def test_study_and_sensitivity(default_res, lib):
    from knuckle.recipes.joint.studies import run_study, sensitivity
    it = intent()
    st = run_study(it, [{"id": "param:reducer.face_mm", "values": [8, 10, 12, 14, 16]}], ["torque_peak_nm", "mass_g", "check:size.od"], "what does face width buy?",
                   base=default_res.best, lib=lib)
    for k in ("id", "title", "question", "entity", "params", "columns", "rows", "best", "note", "seconds", "evaluated"):
        assert k in st
    assert st["evaluated"] == 5 and st["params"][0]["values"] == [8, 10, 12, 14, 16]
    tp = [r["torque_peak_nm"] for r in st["rows"]]
    assert tp == sorted(tp) and tp[-1] > tp[0]                          # wider teeth carry more
    ms = [r["mass_g"] for r in st["rows"]]
    assert ms == sorted(ms)
    assert st["seconds"] < 5.0
    s = sensitivity(default_res.best["spec"], JointRequirements(), lib=lib, best=default_res.best)
    i_bus = [x["id"] for x in s["inputs"]].index("req:bus_v")
    j_spd = [m["key"] for m in s["metrics"]].index("speed_rad_s")
    assert s["elasticity"][i_bus][j_spd] > 0.5                          # more volts, more speed
    j_od = [m["key"] for m in s["metrics"]].index("od_mm")
    assert abs(s["elasticity"][i_bus][j_od]) < 1e-9                     # the diameter does not depend on the supply


@pytest.mark.slow
def test_study_with_redesign_and_errors(default_res, lib, tmp_path):
    from knuckle.recipes.joint.studies import run_study
    it = intent()
    st = run_study(it, [{"id": "req:torque_peak_nm", "values": [2.0, 3.0]}], ["torque_peak_nm", "bom_gbp", "feasible"], "cost of torque", base=default_res.best, lib=lib,
                   out_dir=tmp_path)
    assert st["rows"][0]["feasible"] == 1.0 and (tmp_path / f"{st['id']}.json").exists()
    with pytest.raises(ValueError):
        run_study(it, [{"id": "param:nonsense.thing", "values": [1, 2]}], ["mass_g"], base=default_res.best, lib=lib)
    with pytest.raises(ValueError):
        run_study(it, [{"id": "param:reducer.face_mm", "values": [1, 2]}], ["bogus_metric"], base=default_res.best, lib=lib)


def test_k_override_is_thread_local():
    import threading
    seen = {}

    def other():
        seen["other"] = K.eta_planetary
    with k_override(eta_planetary=0.5):
        t = threading.Thread(target=other); t.start(); t.join()
        assert K.eta_planetary == 0.5
    assert seen["other"] == 0.85 and K.eta_planetary == 0.85


@pytest.mark.slow
def test_search_speed_is_reasonable(lib):
    import time
    t = time.process_time()
    res = search(JointRequirements(), lib, describe=False)
    cpu = time.process_time() - t
    assert res.stats["space"] > 3e8 and cpu < 12.0


# ----------------------------------------------------------------------------------- round 2: buildable default design
def test_default_design_follows_the_gear_basis_and_material_flags(default_res, lib):
    b = default_res.best
    mats = lib.raw_materials
    assert mats[b["material_gears"]]["gear_ok"] and mats[b["material_housing"]]["motor_mount_ok"] and mats[b["material_carrier"]]["carrier_ok"]
    assert b["material_gears"] != "PC"
    assert b["material_gears"] == "PETG"                                # first build: PETG when it keeps the margin
    assert b["margin_ok"] and b["margin"] >= K.design_margin - 1e-9
    assert b["layout_ok"] and b["exact"]["ok"]


def test_peak_uses_peak_allowables_and_continuous_uses_continuous(default_res):
    """Same plain Lewis stress, compared with different allowables: the peak check must have the doubled limit of the continuous one."""
    cks = {c.id: c for c in checks_for(default_res.env, default_res.best)}
    pk, ct = cks["check:stress.sun_bending"], cks["check:stress.sun_bending_cont"]
    assert pk.limit == pytest.approx(2 * ct.limit)
    assert pk.value / ct.value == pytest.approx((3.0 + 0.12) / (1.2 + 0.12), rel=1e-3)    # no 1.8 factor, no hidden multiplier
    assert pk.status != "fail" and ct.status != "fail"


def test_housing_and_length_follow_the_geometry_solver(default_res):
    """Sizing's diameter and length are what spec.solve builds, for the chosen design and for a few others."""
    from knuckle.recipes.joint.sizing import stack
    env = default_res.env
    req = env.req.model_dump()
    for c in default_res.top[:6] + list(default_res.pareto[:6]):
        ex = stack.verify_exact(dict(motor=c["motor"], reducer_type=c["reducer_type"], reducer=c["reducer"], bearings=c["bearings"]), req)
        if not ex["ok"]:
            continue
        assert ex["length_mm"] == pytest.approx(c["metrics"]["length_mm"], abs=0.35), c["reducer"]
        assert ex["od_mm"] == pytest.approx(c["metrics"]["od_mm"], abs=0.6), c["reducer"]


def test_herringbone_by_default_and_spur_only_when_forced(lib):
    env = Env.make(JointRequirements(), lib)
    P = dict(zs=[12., 12.], zp=[30., 30.], n=[3., 3.], mod=[1.0, 1.0], pa=[25., 25.], hx=[0., 20.], face=[14., 14.])
    T = planetary_table(env, P)
    assert (not T["ok"][0]) and T["ok"][1]                              # spur dies where a herringbone fits
    env2 = Env.make(JointRequirements(), lib, {"reducer.helix_deg": 0})
    assert planetary_table(env2, P)["ok"][0]                              # a lock wins
    P["face"] = [6., 6.]
    assert not planetary_table(env, P)["ok"][1]                            # too narrow for two helical halves (and no standard pin either)


def test_pins_only_exist_in_stock_lengths(lib):
    from knuckle.recipes.joint.sizing import stack
    ok = stack.pin_window_ok(np.array([4.0, 4.0, 3.0]), np.array([15.5, 17.5, 21.5]), np.array([17.3, 19.3, 23.3]))
    assert list(ok) == [False, True, False]


def test_driver_peak_heating_limits_a_long_peak(default_res, lib):
    """The same joint held at its peak for 30 s runs the driver hotter at the end than for 2 s; the 2 s case keeps the 125 C design limit."""
    b = default_res.best
    assert b["metrics"]["td_peak_c"] <= K.drv_tj_max_c
    assert b["metrics"]["td_peak_c"] > b["metrics"]["td_c"]
    env2 = Env.make(JointRequirements(torque_peak_s=30.0), lib)
    c2 = ev.describe_one(env2, b["spec"], detail=False)
    assert c2["metrics"]["td_peak_c"] > b["metrics"]["td_peak_c"] + 3.0
    # and the driver's heating is what caps the current once the peak is long enough
    env3 = Env.make(JointRequirements(torque_peak_s=600.0), lib)
    c3 = ev.describe_one(env3, b["spec"], detail=False)
    assert c3["limits"]["peak"] in ("driver heating over the peak", "winding heating at peak") or c3["metrics"]["torque_peak_nm"] < b["metrics"]["torque_peak_nm"]


def test_bearing_ratings_have_sources(lib):
    for k, b in lib.raw_bearings.items():
        assert b["c_n"] > 0 and b["c0_n"] > 0 and b["c0_n"] < b["c_n"] * 2 and b.get("rating_source") and b.get("rating_confidence") in ("vendor", "estimate")


def test_bearing_checks_can_fail(default_res):
    """A joint with a heavy payload on a tiny output bearing must fail the tilting or static check: the judgement is real."""
    env = default_res.env
    c = default_res.best
    cks = {k.id: k for k in checks_for(env, c)}
    assert cks["check:bearing.tilting"].limit > cks["check:bearing.tilting"].value
    heavy = env.req.model_copy(update=dict(payload_kg=40.0))
    env2 = Env.make(heavy, env.lib)
    c2 = ev.describe_one(env2, c["spec"], detail=True)
    cks2 = {k.id: k for k in checks_for(env2, c2)}
    assert cks2["check:bearing.tilting"].status == "fail" or cks2["check:bearing.output_static"].status == "fail"


def test_info_checks_are_pass_and_unknown_is_for_things_to_find_out(default_res):
    cks = checks_for(default_res.env, default_res.best)
    for c in cks:
        if c.sense == "info":
            assert c.status in ("pass", "unknown")
    assert next(c for c in cks if c.id == "check:cost.availability").status == "pass"
    assert next(c for c in cks if c.id == "check:model.driver_board").status == "unknown"


def test_mass_matches_the_mechanics_build(lib):
    """The real build of 12/36/84 (PC gears, ASA housing) weighed 683.9 g in mechanics.json: the model must be within 6 %."""
    req = JointRequirements()
    r = search(req, lib, fixed={"reducer.zs": 12, "reducer.zp": 36, "reducer.n_planets": 3, "reducer.module": 1.0, "reducer.face_mm": 14, "reducer.pa_deg": 25,
                                "reducer.helix_deg": 20, "material.gears": "PC", "material.housing": "ASA", "reducer.type": "planetary"}, describe=True)
    best = r.best
    assert best is not None
    assert abs(best["metrics"]["mass_g"] - 683.9) / 683.9 < 0.06, best["metrics"]["mass_g"]


def test_alternatives_and_pareto_file(built):
    f = built["folders"]["size"]
    par = json.loads((f / "pareto.json").read_text())
    alt = par["alternatives"]
    assert "final" in alt and "by_gear_material" in alt and "PETG" in alt["by_gear_material"]
    assert alt["final"]["material_housing"] in ("ASA", "PC", "PAHT-CF")


def test_every_param_the_agent_may_change_is_an_entity(built):
    from knuckle.recipes.joint.stages.size import FIXABLE
    ents = {e["id"] for e in json.loads((built["folders"]["size"] / "entities.json").read_text())}
    sz = json.loads((built["folders"]["size"] / "sizing.json").read_text())
    kind = sz["reducer_type"]
    skip = {"reducer.R_mm", "reducer.N", "reducer.Rr_mm", "reducer.E_mm", "reducer.disc_mm", "reducer.n_pins", "bearing.roller", "bearing.eccentric"} if kind == "planetary" else \
           {"reducer.module", "reducer.n_planets", "reducer.face_mm", "reducer.zs", "reducer.zp", "reducer.zr", "reducer.pa_deg", "reducer.helix_deg", "bearing.planet"}
    missing = [f"param:{k}" for k in FIXABLE if k not in skip and f"param:{k.replace('reducer.E_mm', 'reducer.E')}" not in ents]
    assert not missing, missing


def test_search_time_is_a_couple_of_seconds(lib):
    import time
    search(JointRequirements(), lib)
    t = time.time(); search(JointRequirements(), lib); dt = time.time() - t
    assert dt < 6.0, dt          # about 2 s on a quiet machine; the limit leaves room for the shared one


def test_pack_publishes_base_names_for_the_build_view(tmp_path, built):
    it, up = _upstream(tmp_path, built)
    from knuckle.recipes.joint.stages import pack
    (up["size"] / "plates").mkdir(exist_ok=True) if False else None
    d = tmp_path / "up" / "print"; (d / "plates").mkdir(parents=True, exist_ok=True)
    (d / "plates" / "plate_01_PETG.gcode.3mf").write_bytes(b"x")
    (d / "print.json").write_text("{}")
    up["print"] = d
    out = tmp_path / "pack"; out.mkdir()
    pack.pack_stage(engine.Ctx(it, out, up, lambda m: None))
    man = json.loads((out / "manifest.json").read_text())
    assert man["files"]["plate_01_PETG.gcode.3mf"] == "plates/plate_01_PETG.gcode.3mf"
    assert man["files"]["pareto.json"] == "pareto.json" and man["files"]["bom.csv"] == "bom.csv" if "bom.csv" in man["files"] else True


def test_pack_makes_the_rest_of_the_graph_optional_and_stubs_missing_stages():
    from knuckle.recipes.joint.stages import pack
    G.stages.pop("guide", None)                                # as if guide.py failed to import
    try:
        deps = list(G.stages["pack"].deps)
        assert "guide" in deps and G.stages["guide"].version == "stub" and G.stages["guide"].optional
        assert not G.stages["size"].optional
        assert all(G.stages[n].optional for n in deps if n != "size")
        assert "guide" in G.closure(["pack"])                    # no KeyError for an unregistered stage
    finally:
        if G.stages.get("guide") is not None and G.stages["guide"].version == "stub":
            del G.stages["guide"]


def test_bom_drops_solder_pads_and_prices_every_line(tmp_path, built):
    it, up = _upstream(tmp_path, built)
    from knuckle.recipes.joint.stages import bom
    import json as _j
    el = _j.loads((up["electronics"] / "electronics.json").read_text()) if (up["electronics"] / "electronics.json").exists() else {"modules": []}
    el.setdefault("modules", []).append(dict(id="module:motor", library_id="motor-pads", side="rear", x=0, y=0, rot_deg=0, pins={}))
    el["modules"].append(dict(id="module:oenc", library_id="harness-i2c", side="rear", x=0, y=0, rot_deg=0, pins={}))
    (up["electronics"] / "electronics.json").write_text(_j.dumps(el))
    out = tmp_path / "bom2"; out.mkdir()
    bom.bom_stage(engine.Ctx(it, out, up, lambda m: None))
    d = _j.loads((out / "bom.json").read_text())
    assert not any(l["library_id"] in ("motor-pads", "harness-i2c") for l in d["lines"])
    assert {x["library_id"] for x in d["not_bought"]} >= {"motor-pads", "harness-i2c"}
    for l in d["lines"]:
        assert l["unit_price_gbp"] is not None or l.get("price_missing_reason")
    assert bom.resolve(Lib.load(), {}, "5x20")["unit_price"] and bom.resolve(Lib.load(), {}, "standoff-M3x10-MF")["unit_price"]
