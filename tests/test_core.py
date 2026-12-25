"""The physics has to be right before anything built on it is worth looking at."""
import math
import numpy as np
import pytest
from knuckle.engine import ROOT
from knuckle.recipes.joint.sim import Sim, load_plant

P = load_plant(ROOT / "fixtures/plant.json")
FREE = dict(tc_out=0, ts_out=0, b_out=0, tc_rotor=0, b_rotor=0, eta=1.0)       # no losses in the gears


def test_no_load_speed():
    """A free motor on its own settles at 99.4 rpm per volt of supply. This is what the factor 2/3 is for."""
    s = Sim(P, **FREE, payload_m=0, arm_m=0)
    s.run(vq=P["v_bus"] / math.sqrt(3), n=3000)
    rpm_per_v = s.get().wm * 60 / math.tau / P["v_bus"]
    assert rpm_per_v == pytest.approx(99.4, rel=2e-3)


def test_stall_torque_and_current():
    """Held against a wall, the current is V/R and the torque at the output is Kt i N give or take friction."""
    s = Sim(P, payload_m=20.0, k_out=5000, c_out=20, alpha_cu=0)   # 40 Nm of gravity: cannot be lifted
    o = s.run(iq_ref=4.0, n=1500)
    lo, hi = ((4.0 * P["Kt"] + sg * P["tc_rotor"]) * P["ratio"] for sg in (-1, 1))
    assert o["iq"][-1] == pytest.approx(4.0, abs=1e-6)
    assert o["vq"][-1] == pytest.approx(4.0 * P["R"], rel=1e-3)
    assert abs(o["w"][-1]) < 1e-9                                                # friction holds it still
    ts = P["ts_out"] + (1 - P["eta"]) * hi
    assert lo - ts <= o["tau_out"][-1] <= hi + ts                                # what reaches the arm is inside the friction cone


def test_power_balance():
    """Electrical energy in plus work from outside = heat + stored energy, through a violent move with contact and stiction."""
    s = Sim(P)
    s.reset(0.4, 0.0, seed=3)
    e0 = s.energy()
    t = np.arange(4000) * 1e-3
    s.run(iq_ref=5 * np.sin(2 * np.pi * 1.7 * t) + 1.5 * np.sin(2 * np.pi * 11 * t), tau_ext=0.4 * np.sin(5 * t))
    e = s.energy()
    stored = sum(e[k] - e0[k] for k in ("kinetic", "height", "spring", "field"))
    gap = e["elec_in"] + e["external_in"] - (e["copper"] + e["friction"] + e["flank_damping"] + stored)
    assert e["elec_in"] > 5 and e["friction"] > 1
    assert abs(gap) < 2e-3 * e["elec_in"]


def test_motor_electrical_equals_mechanical_power():
    """1.5 v i - copper = Kt i w: with the 2/3 missing this would be off by half."""
    s = Sim(P, **FREE)
    s.run(iq_ref=2.0, n=60)
    x = s.get()
    assert 1.5 * (x.vq - P["R"] * (1 + P["alpha_cu"] * (x.Tw - 20)) * x.iq) * x.iq == pytest.approx(P["Kt"] * x.iq * x.wm, rel=1e-2)


def test_energy_decays():
    """Unpowered (open windings, no current) and swinging: mechanical energy never grows and the arm comes to rest."""
    s = Sim(P)
    s.reset(2.5, 0.0)
    e = []
    for _ in range(6000):
        s.step(0.0); x = s.energy(); e.append(x["kinetic"] + x["height"] + x["spring"])
    e = np.array(e)
    assert (np.diff(e) < 2e-6).all()
    assert e[-1] < 0.05 * e[0] and s.get().w == 0.0


def test_stiction_holds_exactly():
    """At an angle where gravity is smaller than static friction the arm does not creep, not even by rounding."""
    s = Sim(P)
    g = (0.5 * P["arm_m"] + P["payload_m"]) * P["arm_l"] * P["g"]
    q0 = math.asin(0.6 * P["ts_out"] / g)
    s.reset(q0, 0.0)
    o = s.run(iq_ref=0.0, n=5000)
    assert np.ptp(o["q"][100:]) == 0.0
    assert o["tau_out"][-1] == pytest.approx(-o["tau_grav"][-1], abs=1e-9)      # friction carries the load
    s.reset(math.asin(min(1, 1.6 * P["ts_out"] / g)), 0.0)                       # and beyond it the arm falls
    assert np.ptp(s.run(iq_ref=0.0, n=1000)["q"]) > 0.05


def test_friction_never_reverses():
    """Coasting without gravity: speed falls to zero and stays there; no sign change, no chatter."""
    s = Sim(P, g=0.0, backlash=0.0)
    s.reset(0.0, 5.0)
    o = s.run(iq_ref=0.0, n=3000)
    assert (o["w"] >= 0).all() and o["w"][-1] == 0.0 and (np.diff(o["w"]) <= 1e-3).all()


def test_step_size_convergence():
    """Halving the substep halves the error, and the default is within half a milliradian of the converged answer."""
    def final(h):
        s = Sim(P); s.set_substep(h); s.reset(0.3, 0.0)
        t = np.arange(1500) * 1e-3
        return s.run(iq_ref=2.5 * np.sin(2 * np.pi * 1.3 * t))["q"]
    ref = final(1e-6)
    err = [np.sqrt(np.mean((final(h) - ref) ** 2)) for h in (8e-5, 4e-5, 2e-5)]
    print("rms error (rad) at 80/40/20 us:", err)
    assert err[2] < 5e-4 and err[0] > 1.5 * err[1] > 2 * err[2]


def test_efficiency_enters_once():
    """Slow lift of a constant load, no dry friction: torque out / torque in = eta."""
    p = {**P, **FREE, "eta": 0.8, "g": 0.0, "b_out": 0.0}
    s = Sim(p)
    s.reset(0.0, 1.0)
    load = 1.0
    i = load / (0.8 * P["ratio"] * P["Kt"])
    o = s.run(iq_ref=i, tau_ext=-load, n=2000)
    assert o["w"][-1] == pytest.approx(o["w"][200], abs=0.05)                    # balance: neither speeds up nor slows down


def test_sensors():
    s = Sim(P)
    s.reset(1.0, 0.0, seed=7)
    o = s.run(iq_ref=1.5, n=400)
    lsb_m, lsb_o = math.tau / 2 ** P["enc_motor_bits"], math.tau / 2 ** P["enc_out_bits"]
    assert np.abs(o["qm_meas"] - (o["qm"] - o["wm"] * P["enc_delay"])).max() <= 0.5 * lsb_m + 1e-9
    assert np.abs(o["q_meas"] - (o["q"] - o["w"] * P["enc_delay"])).max() <= 0.5 * lsb_o + 1e-9
    counts = np.diff(o["q_meas"]) / lsb_o
    assert np.allclose(counts, np.round(counts), atol=1e-6)


def test_thermal_steady_state():
    s = Sim(P, C_w=0.05, C_h=0.2, payload_m=50.0)       # tiny heat capacities so that it settles in seconds
    o = s.run(iq_ref=3.0, n=8000)
    r = P["R"] * (1 + P["alpha_cu"] * (o["Tw"][-1] - 20))
    q = 1.5 * r * 9
    assert o["Th"][-1] == pytest.approx(P["T_amb"] + q * P["R_ha"], rel=1e-3)
    assert o["Tw"][-1] - o["Th"][-1] == pytest.approx(q * P["R_wh"], rel=1e-3)


def test_rejects_nonsense():
    with pytest.raises(ValueError):
        Sim(P, J_rotor=0.0)
    with pytest.raises(KeyError):
        Sim({"R": 1.0})


# ---------------------------------------------------------------------------------------------- learning
def _problem(task):
    from knuckle.recipes.joint.sim import Problem
    return Problem(ROOT / "fixtures/plant.json", task)


def test_swingup_cannot_be_lifted():
    """The task is what it says: at the continuous current the ideal motor torque is below gravity on every randomised joint."""
    from knuckle.recipes.joint.sim import Problem
    P0 = _problem("swingup")
    e = P0.exam(np.zeros(1377, np.float32), 1024, seed=3)
    assert (e["kt"] * P0.i_lim * P["ratio"] < e["grav_nm"]).all()
    assert e["success"].mean() == 0                                              # doing nothing does not pass


def test_training_is_reproducible_for_any_thread_count():
    from knuckle.recipes.joint.sim import Trainer
    w = []
    for threads in (1, 5):
        tr = Trainer(_problem("track"), envs=256, seed=9, threads=threads)
        for _ in range(3): tr.iterate()
        w.append(tr.policy().tobytes())
    assert w[0] == w[1]


def test_training_learns_quickly():
    """A small run on few threads: swing-up goes from nothing to mostly solved."""
    from knuckle.recipes.joint.sim import Trainer
    tr = Trainer(_problem("swingup"), envs=2048, seed=0, threads=4)
    while tr.stats()["samples"] < 6e6: tr.iterate()
    ok = _problem("swingup").exam(tr.policy(), 512, seed=11)["success"].mean()
    assert ok > 0.7, ok


def test_fast_and_reference_physics_agree():
    """f32 at 250 us and f64 at 20 us give the same score for the same classical controller on the same joints."""
    g = [45, 1.0, 120, 1.0, 0.08, 0.9, 0.9, 1.0]
    a, b = (_problem("track").exam(g, 256, seed=2, seconds=4, fine=f) for f in (False, True))
    assert np.array_equal(a["grav_nm"].astype(np.float32), b["grav_nm"].astype(np.float32))
    assert np.abs(np.median(a["rms_err"]) - np.median(b["rms_err"])) < 5e-4
    assert np.corrcoef(a["rms_err"], b["rms_err"])[0, 1] > 0.98


def test_live_pilot_is_the_same_controller():
    """The single-joint controller (firmware reference, live view) holds a target like the batched one does."""
    from knuckle.recipes.joint.sim import Pilot
    s = Sim(P); s.reset(0.8)
    n = 3000
    r = Pilot(P, "track", [45, 1.0, 120, 1.0, 0.08, 0.9, 0.9, 1.0]).run(s, np.stack([np.full(n, 0.8), np.zeros(n), np.zeros(n)]))
    assert abs(r["q"][-1] - 0.8) < 0.01 and np.abs(r["iq_ref"]).max() <= P["i_peak"]


def test_policy_file_roundtrip():
    from knuckle.recipes.joint.sim import flat, layers
    P0 = _problem("swingup")
    w = np.random.default_rng(0).normal(size=1377).astype(np.float32)
    f = dict(obs=[dict(name=n, scale=s) for n, s in zip("cos_q sin_q w q_err w_ref iq_prev tw_norm qm_lag".split(), P0.scale) if s], layers=layers(w, P0.scale))
    assert [len(l["W"]) for l in f["layers"]] == [32, 32, 1] and len(f["layers"][0]["W"][0]) == 6
    e = [P0.exam(x, 64, seed=1)["reward"] for x in (w, flat(f))]
    assert np.array_equal(*e)                                                    # unused inputs were zero anyway


@pytest.mark.slow
def test_webassembly_computes_the_same_bits():
    """The browser trains exactly the policy the native library trains."""
    import hashlib, json, shutil, subprocess
    from knuckle.recipes.joint.sim import Trainer
    if not shutil.which("node"): pytest.skip("no node")
    out = subprocess.run(["node", "--no-warnings", str(ROOT / "core/bench-wasm.mjs"), "--seconds", "0", "--parity", "2"], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-500:]
    js = json.loads(out.stdout)
    for task in ("swingup", "track"):
        tr = Trainer(_problem(task), envs=256, seed=5, threads=3)
        tr.iterate(); tr.iterate()
        assert hashlib.sha256(tr.policy().tobytes()).hexdigest() == js[task]["digest"]
    s = Sim(P); s.reset(0.3)
    assert s.run(iq_ref=2.5 * np.sin(2 * np.pi * 1.3 * np.arange(1000) * 1e-3))["q"][-1] == pytest.approx(js["sim_q"], abs=1e-9)


@pytest.mark.slow
def test_rust_unit_tests():
    """Includes the gradient check of the whole PPO loss against finite differences in f64."""
    import subprocess
    r = subprocess.run(["cargo", "test", "--release", "--lib", "-j", "4", "--", "--nocapture"], cwd=ROOT / "core", capture_output=True, text=True, timeout=900)
    print(r.stdout[-1500:])
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
