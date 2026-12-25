"""Plant stage: parameters with sources, and four simulators that agree."""
import json, math, shutil, tomllib
import numpy as np
import pytest
from knuckle.engine import Ctx, ROOT
from knuckle.schema import PLANT_KEYS, DesignIntent, Plant
from knuckle.recipes.joint import sim as core
from knuckle.recipes.joint.stages import plant as pl

FIX = core.load_plant(ROOT / "fixtures/plant.json") | core.EXTRA


@pytest.fixture
def ctx(tmp_path):
    intent = DesignIntent(**tomllib.load(open(ROOT / "designs/knuckle-one/design.toml", "rb")))
    (tmp_path / "size").mkdir(); (tmp_path / "plant").mkdir()
    shutil.copy(ROOT / "fixtures/sizing.json", tmp_path / "size/sizing.json")
    return Ctx(intent, tmp_path / "plant", {"size": tmp_path / "size"}, print)


def test_parameters_complete_and_sourced(ctx):
    P, dep, notes = pl.derive(ctx)
    Plant(params=P)
    assert set(PLANT_KEYS) <= set(P) and set(P) == set(pl.TITLES)
    assert all(v.source and v.confidence for v in P.values())
    assert all(v.rand is None or v.rand[0] <= 1 <= v.rand[1] for v in P.values())
    assert any("mechanics" in n for n in notes)                                 # says plainly what was assumed
    core.Sim({k: v.value for k, v in P.items()})


def test_measured_value_overrides(ctx):
    ctx.intent.params["param:plant.tc_out"] = 0.21
    P, _, _ = pl.derive(ctx)
    assert P["tc_out"].value == 0.21 and P["tc_out"].confidence == "measured" and P["tc_out"].rand == (0.9, 1.1)


def test_uses_finished_mechanics(ctx, tmp_path):
    m = tmp_path / "mechanics"; m.mkdir(); ctx.inputs["mechanics"] = m
    (m / "assembly.json").write_text(json.dumps({"parts": [dict(id="part:sun", role="motor", kind="printed"), dict(id="part:hub", role="output", kind="printed")]}))
    (m / "mechanics.json").write_text(json.dumps(dict(inertia=dict(rotor_added_kgm2=2e-6, output_kgm2=3e-4), backlash_deg=0.4, mass_by_kind=dict(printed=300),
                                                      arm=dict(mass_kg=0.05, com_m=0.08, inertia_kgm2=6e-4, length_m=0.2))))
    P, dep, _ = pl.derive(ctx)
    assert P["J_rotor"].value == pytest.approx(3.5e-5) and P["J_out"].value == 3e-4 and P["backlash"].value == pytest.approx(math.radians(0.4))
    assert 0.5 * P["arm_m"].value * P["arm_l"].value == pytest.approx(0.05 * 0.08)      # same gravity torque


def test_mjcf_is_the_same_joint():
    import mujoco
    m = mujoco.MjModel.from_xml_string(pl.mjcf(FIX))
    d = mujoco.MjData(m); d.qpos[1] = math.pi / 2; d.qpos[0] = FIX["ratio"] * math.pi / 2
    mujoco.mj_forward(m, d)
    M = np.zeros((2, 2)); mujoco.mj_fullM(m, d, M) if mujoco.mj_fullM.__doc__ and "d: " in mujoco.mj_fullM.__doc__.split("\n")[0] else mujoco.mj_fullM(m, M, d.qM)
    J = FIX["J_out"] + FIX["arm_J"] + FIX["payload_m"] * FIX["arm_l"] ** 2
    assert M[1, 1] == pytest.approx(J, rel=1e-6) and M[0, 0] == pytest.approx(FIX["J_rotor"], rel=1e-6)
    grav = (0.5 * FIX["arm_m"] + FIX["payload_m"]) * FIX["arm_l"] * FIX["g"]
    assert d.qfrc_bias[1] == pytest.approx(grav, rel=1e-6)                       # q = 90 deg: gravity pulls back towards 0


def test_rust_against_mujoco():
    sc = next(s for s in pl.scenarios(FIX) if s["id"] == "fall") | {"secs": 2.0}
    s = core.Sim(FIX); s.reset(sc["q0"])
    f = s.run(iq_ref=0.0, n=20000, dt=1e-4)
    o = pl.run_mujoco(FIX, np.r_[0.0, f["iq"]], 1e-4, sc["q0"], np.zeros(20000))
    assert np.sqrt(np.mean((f["q"] - o["q"]) ** 2)) < 5e-4


@pytest.mark.slow
def test_whole_stage(ctx):
    pl.plant_stage(ctx)
    checks = {c["id"]: c for c in json.loads((ctx.out / "checks.json").read_text())}
    bad = {k: (c["value"], c["limit"]) for k, c in checks.items() if k.startswith("check:model") and c["status"] not in ("pass", "warn")}
    assert not bad
    ids = {e["id"] for e in json.loads((ctx.out / "entities.json").read_text())}
    assert {f"param:plant.{k}" for k in PLANT_KEYS} <= ids
