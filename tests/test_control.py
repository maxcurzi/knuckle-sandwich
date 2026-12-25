"""Control design, closed-loop behaviour of the firmware C against the physics core, and parameter identification."""
from __future__ import annotations
import json
import math
import shutil
from pathlib import Path
import numpy as np
import pytest

from knuckle.recipes.joint.ctrl import design, headers, identify, model, runs, simlib, sil, virtual_joint
from knuckle.schema import Check, Entity

ROOT = Path(__file__).resolve().parents[1]
PLANT = ROOT / "fixtures" / "plant.json"
needs_core = pytest.mark.skipif(simlib.lib_kind() != "rust-core", reason="needs core/target/release/libknuckle_core.so")


@pytest.fixture(scope="module")
def vals():
    return model.load_values(PLANT)


@pytest.fixture(scope="module")
def inc():
    return virtual_joint.headers_for(PLANT)            # designs once, cached by plant content


# ------------------------------------------------------------------------------------------------ design
def test_observer_is_stable_and_gains_are_finite(vals):
    v, rand, _ = vals
    obs = design.observer_design(v)
    A, L, C = obs["Ad"], obs["Lc"], obs["Cd"]
    assert np.all(np.isfinite(L))
    assert np.abs(np.linalg.eigvals(A - A @ L @ C)).max() < 1.0
    # the filter must trust the motor encoder for the motor angle and the output encoder for the output angle
    assert L[0, 0] > 0.9 and L[2, 1] > 0.5


def test_cascade_is_robust_over_the_plant_corners(vals):
    v, rand, _ = vals
    res = design.design_cascade(v, rand)
    assert res["feasible"], res["worst"]
    w = res["worst"]
    assert w["stable"] and w["ms"] <= 2.0 and w["pm"] >= 35.0 and w["gm_up"] >= 6.0 and w["gm_low"] >= 6.0
    g = res["gains"]
    assert 2.0 <= g["wv_hz"] <= 15.0 and g["kpv"] > 0 and g["kiv"] > 0 and g["kpp"] > 0
    # the velocity loop must stay well below the first structural resonance of the lightest arm
    assert 2 * math.pi * g["wv_hz"] < 0.25 * 2 * math.pi * model.derived(v)["f_res_hz"]


def test_current_loop_pi_cancels_the_electrical_pole(vals):
    v, _, _ = vals
    c = design.current_loop(v)
    assert c["kp"] / c["ki"] == pytest.approx(v["L"] / v["R"], rel=1e-9)
    b = design.current_loop_bode(v)
    assert b["pm_deg"] > 45 and b["gm_db"] > 6


def test_generated_header_has_what_the_core_includes(vals, inc):
    h = (inc / "ctrl_gains.h").read_text()
    for name in ("KN_KPV", "KN_KIV", "KN_KPP", "KN_DB", "KN_FF_ACC", "KN_I_PEAK", "KN_TW_MAX", "KN_NX", "KN_OBS_AD", "KN_OBS_BD", "KN_OBS_L", "KN_ABS_TOL", "KN_T_REF"):
        assert name in h


# ------------------------------------------------------------------------------------------------ closed loop (firmware C + physics core)
@needs_core
def test_move_settles_without_hunting_and_respects_limits(vals, inc):
    v, _, _ = vals
    log = runs.standard_episode(inc, v)
    m = runs.episode_metrics(log)
    assert m["fault"] == 0 and m["state_end"] == 2
    assert m["settle_s"] < 0.6
    assert m["overshoot_rad"] < 0.02
    assert abs(m["err_rest1_rad"]) < 5e-3 and abs(m["err_rest2_rad"]) < 5e-3
    assert m["ptp_rest_rad"] < 1e-3
    assert np.abs(log["iq"]).max() <= v["i_peak"] * 1.05          # the current limit is real
    assert abs(log["iq_ref"]).max() <= v["i_peak"] + 1e-6


@needs_core
def test_holds_against_a_load_step(vals, inc):
    v, _, _ = vals
    m = runs.episode_metrics(runs.standard_episode(inc, v))
    assert m["dist_dev_rad"] < 0.02                               # 0.4 Nm pushes the arm less than 1.2 degrees
    assert m["recover_s"] < 0.2


@needs_core
@pytest.mark.parametrize("over", [dict(backlash=3.0), dict(payload_m=0.0), dict(payload_m=1.7), dict(k_out=0.6), dict(tc_out=2.9, ts_out=2.9)])
def test_range_ends_do_not_break_the_loop(vals, inc, over):
    v, _, _ = vals
    pv = dict(v)
    for k, f in over.items():
        pv[k] = v[k] * f
    m = runs.episode_metrics(runs.standard_episode(inc, pv))
    assert m["fault"] == 0 and m["state_end"] == 2
    assert m["settle_s"] < 1.0 and abs(m["err_rest2_rad"]) < 0.012
    assert m["overshoot_rad"] < 0.06


@needs_core
def test_rest_with_triple_backlash_does_not_hunt(vals, inc):
    v, _, _ = vals
    pv = dict(v); pv["backlash"] = 3 * v["backlash"]
    j = sil.Sil(inc, pv); j.arm(); j.at(0.1, "MOVE", 0.3, 6.0, 40.0); j.disturb(3.0, 5.0, 0.1)
    log = j.run(8.0)
    assert np.ptp(log["q"][int(6.0 / v["dt_ctrl"]):]) < 2e-3
    assert np.ptp(log["q"][int(2.0 / v["dt_ctrl"]):int(2.9 / v["dt_ctrl"])]) < 2e-3


@needs_core
def test_firmware_thermal_model_follows_the_plant(vals, inc):
    v, _, _ = vals
    j = sil.Sil(inc, v); j.arm(); j.at(0.1, "MOVE", 0.3, 6.0, 40.0); j.disturb(1.0, 120.0, -1.0)
    log = j.run(120.0)
    assert log["fault"].max() == 0
    assert np.abs(log["tw_model"] - log["Tw"]).max() < 3.0
    assert log["Tw"].max() > v["T_amb"] + 3.0                     # it really heated, the comparison means something


@needs_core
def test_driver_i2t_limiter_folds_back_to_the_continuous_current(vals, inc):
    v, _, _ = vals
    j = sil.Sil(inc, v); j.arm(); j.at(0.1, "TORQUE", 3.0); j.disturb(0.0, 40.0, -3.0)    # push 3 Nm: about the peak current
    for k in range(1, 400):
        j.at(0.1 + 0.1 * k, "HEARTBEAT")                                                  # a torque command must be refreshed
    log = j.run(40.0)
    assert log["fault"].max() == 0
    assert log["i_limit"][int(1.0 / v["dt_ctrl"])] == pytest.approx(v["i_peak"])           # peak is available at first
    assert log["i_limit"][-1] == pytest.approx(v["i_cont"])                                # then the limiter folds back
    assert log["limit_reason"][-1] == 4
    assert np.abs(log["iq"][-int(5 / v["dt_ctrl"]):]).max() <= v["i_cont"] * 1.02


# ------------------------------------------------------------------------------------------------ identification
@needs_core
@pytest.mark.slow
def test_identification_recovers_hidden_parameters(vals, inc):
    v, _, _ = vals
    truth = dict(v)
    hidden = dict(tc_out=1.8, ts_out=1.5, b_out=2.0, backlash=2.0, payload_m=1.5, k_out=1.4, tc_rotor=1.5)
    for k, f in hidden.items():
        truth[k] = v[k] * f
    j = sil.Sil(inc, truth); j.arm(); j.at(0.1, "IDENT")
    lg = j.run(52.0)
    assert int(lg["state"][-1]) == 2 and lg["fault"].max() == 0   # the on-board routine ran to the end
    log = dict(t=lg["t"], iq_ref=lg["iq_ref"], iq=lg["iq"], qm_meas=lg["qm_meas"], q_meas=lg["q_meas"], tau_ext=lg["tau_ext"])
    fit = identify.fit_mechanics(log, v, max_nfev=25)
    p = {k: r["value"] for k, r in fit["params"].items()}
    rel = lambda k: abs(p[k] - truth[k]) / truth[k]
    assert fit["rms_after"] < 0.2 * fit["rms_before"]
    assert rel("payload_m") < 0.08
    assert rel("tc_out") < 0.30 and rel("ts_out") < 0.30
    assert rel("backlash") < 0.30
    assert rel("b_out") < 0.5
    assert rel("k_out") < 0.4
    # better than the nominal guess for every parameter that matters
    for k in ("tc_out", "ts_out", "payload_m", "backlash", "b_out"):
        assert abs(p[k] - truth[k]) < abs(v[k] - truth[k])


def test_thermal_identification_from_a_simulated_log(vals):
    v, _, _ = vals
    truth = dict(v); truth.update(C_w=1.5 * v["C_w"], R_wh=0.8 * v["R_wh"], C_h=0.7 * v["C_h"], R_ha=1.3 * v["R_ha"])
    t = np.arange(0, 900.0, 0.5)
    iq = np.where((t % 300) < 150, 3.0, 0.5)                           # on / off duty
    Tw, Th = identify.thermal_simulate(t, iq, truth)
    rng = np.random.default_rng(3)
    log = dict(t=t, iq_ref=iq, iq=iq, Tw=Tw + rng.normal(0, 0.1, len(t)), Th=Th + rng.normal(0, 0.1, len(t)))
    fit = identify.fit_thermal(log, v)
    for k in ("C_w", "R_wh", "C_h", "R_ha"):
        assert fit["params"][k]["value"] == pytest.approx(truth[k], rel=0.1), k
    assert fit["rms_after"] < 0.2


def test_thermal_identification_skipped_without_temperatures(vals):
    v, _, _ = vals
    assert identify.fit_thermal(dict(t=np.arange(10.0), iq_ref=np.zeros(10)), v) is None


@needs_core
def test_reducer_regression_finds_backlash_and_stiffness(vals, inc):
    v, _, _ = vals
    truth = dict(v); truth.update(backlash=2 * v["backlash"], k_out=1.4 * v["k_out"])
    j = sil.Sil(inc, truth); j.arm(); j.at(0.1, "IDENT")
    lg = j.run(52.0)
    log = dict(t=lg["t"], iq_ref=lg["iq_ref"], iq=lg["iq"], qm_meas=lg["qm_meas"], q_meas=lg["q_meas"])
    pre = identify.prefit_reducer(log, v)
    assert pre is not None
    assert pre["backlash"] == pytest.approx(truth["backlash"], rel=0.25)
    assert pre["k_out"] == pytest.approx(truth["k_out"], rel=0.35)


# ------------------------------------------------------------------------------------------------ the stage
@needs_core
@pytest.mark.slow
def test_control_stage_writes_the_documented_files(tmp_path):
    from knuckle.engine import Ctx
    from knuckle.recipes.joint import graph
    import knuckle.recipes.joint.stages.control  # noqa: F401  (registers the stage)
    from knuckle.schema import DesignIntent
    pdir = tmp_path / "plant"; pdir.mkdir(); shutil.copy(PLANT, pdir / "plant.json")
    out = tmp_path / "out"; out.mkdir()
    graph.stages["control"].fn(Ctx(DesignIntent(name="t", recipe="joint"), out, {"plant": pdir}, lambda m: None))
    ctl = json.loads((out / "control.json").read_text())
    assert (out / "ctrl_gains.h").exists()
    # plot format of docs/ARCHITECTURE.md
    for b in ctl["bode"]:
        assert set(b) >= {"id", "title", "w", "mag_db", "phase_deg", "margins"} and set(b["margins"]) >= {"gm_db", "pm_deg", "w_gc"}
        assert len(b["w"]) == len(b["mag_db"]) == len(b["phase_deg"]) > 50
    for s in ctl["steps"]:
        assert set(s) >= {"id", "title", "unit", "t", "series"} and all(len(x["y"]) == len(s["t"]) for x in s["series"])
    for g in ctl["gains"].values():
        assert set(g) >= {"value", "unit", "note"}
    ids = {b["id"] for b in ctl["blocks"]}
    for b in ctl["blocks"]:
        assert set(b) >= {"id", "title", "kind", "equation", "x", "y", "entities"}
    for l in ctl["links"]:
        assert l["from"] in ids and l["to"] in ids and l["signal"]
    checks = [Check(**c) for c in json.loads((out / "checks.json").read_text())]
    ents = [Entity(**e) for e in json.loads((out / "entities.json").read_text())]
    assert {c.id for c in checks} >= {"check:control.phase_margin", "check:control.mc_success", "check:control.stable"}
    ent_ids = {e.id for e in ents}
    for e in ents:                                                       # every link points at something that exists here or upstream (plant, req)
        for d in e.depends_on:
            assert d in ent_ids or d.startswith(("param:plant.", "req:")), (e.id, d)
        assert e.title and e.confidence
    assert ctl["design"]["physics_library"] == "rust-core"
    assert (out / "sil" / "ctrl_gains.h").exists()
