"""Stage `learn`: two skills learned by trial and error on thousands of slightly different copies of this joint, and an honest exam
against a classical controller tuned with the same care on the same joints.

swingup  a payload the motor cannot lift by pushing: swing it up and balance it
track    follow a moving target with unknown payload, friction, play and wear

Training runs in core/src/ppo.rs (the browser runs the same code). Everything is decided on separate random joints: training,
choosing the best snapshot (validation), and the final exam, which uses the reference physics (f64, 20 us) instead of the
faster training physics. Writes policy_<task>.json, learn.json, checks.json, entities.json.
"""
from __future__ import annotations
import json, math, os, shutil, subprocess, time
from pathlib import Path
import numpy as np
from .. import graph
from knuckle.engine import ROOT
from knuckle.schema import PLANT_KEYS, Check, Entity
from .. import sim as core

ITERS = {"swingup": 400, "track": 260}
ENVS = 4096
SEEDS = dict(train=0, tune=1000, validate=7, exam=99)
GAIN_NAMES = {
    "swingup": ["energy gain", "energy margin", "catch angle (rad)", "catch speed (rad/s)", "Kp (Nm/rad)", "Kd (Nm s/rad)", "friction share", "turn-round speed (rad/s)"],
    "track": ["Kp (Nm/rad)", "Kd (Nm s/rad)", "Ki (Nm/rad s)", "friction share", "friction speed (rad/s)", "integrator limit (Nm)", "model share", "load-loss share"],
}
# search box for the classical gains (log scale), stiffness-like gains in units of the joint's gravity torque and inertia
BOX = {
    "swingup": ([1, .03, .2, 3, 2, .1, .3, .05], [50, .4, 1.2, 25, 25, 2.5, 2, 1.5]),
    "track": ([10, .1, 20, .2, .01, .3, .5, .2], [300, 8, 3000, 2.5, .5, 3, 1.5, 2.5]),
}
OBS_MEANING = {
    "cos_q": "cos of the output encoder angle, 0 = hanging down", "sin_q": "sin of the output encoder angle", "w": "estimated output speed, rad/s",
    "q_err": "target minus output encoder, wrapped to [-pi, pi], rad", "w_ref": "target speed, rad/s", "iq_prev": "last current command after limiting, A",
    "tw_norm": "(winding estimate - room) / (T_w_max - room), from the firmware's thermal model", "qm_lag": "motor encoder / ratio - output encoder, rad",
}


def tune_classic(P: core.Problem, log, pop=40, rounds=12, episodes=384) -> tuple[np.ndarray, float]:
    """Cross-entropy search over the eight gains, scored like the policy's snapshots: same reward plus share of successes."""
    lo, hi = (np.array(b, dtype=float) for b in BOX[P.task])
    if P.task == "swingup":                                              # Kp and Kd scale with what has to be held up
        g = (0.5 * P.p[PLANT_KEYS.index("arm_m")] + P.payload_nom) * P.p[PLANT_KEYS.index("arm_l")] * 9.81
        lo[4:6] *= g; hi[4:6] *= g
    r, m, s, best = np.random.default_rng(SEEDS["tune"]), np.log(np.sqrt(lo * hi)), np.log(hi / lo) / 3, None
    t0 = time.time()
    for k in range(rounds):
        X = np.exp(np.clip(m + s * r.standard_normal((pop, 8)), np.log(lo / 2), np.log(hi * 2)))
        if best is not None:
            X[0] = best
        f = P.score_gains(X, episodes, seed=SEEDS["tune"] + k)
        o = np.argsort(-f)
        el, best = np.log(X[o[:7]]), X[o[0]]
        m, s = 0.2 * m + 0.8 * el.mean(0), 0.2 * s + 0.8 * (el.std(0) + 0.02)
    cand = [np.exp(m), best]                                             # the centre is usually sturdier than the luckiest sample
    f = P.score_gains(np.array(cand), 2048, seed=SEEDS["validate"])
    log(f"{P.task}: classical controller tuned in {time.time() - t0:.0f} s ({pop * rounds * episodes:,} episodes)")
    return cand[int(np.argmax(f))], time.time() - t0


def train(P: core.Problem, log, iters: int) -> dict:
    tr = core.Trainer(P, envs=ENVS, seed=SEEDS["train"], plan=iters)
    best, curve, busy, solved, load0 = (-9e9, None, 0), [], 0.0, None, os.getloadavg()[0]
    for k in range(1, iters + 1):
        t0 = time.perf_counter()
        s = tr.iterate()
        busy += time.perf_counter() - t0
        if k % 10 == 0 or k == 1:
            w = tr.policy()
            e = P.exam(w, 1024, seed=SEEDS["validate"])
            ok, score = float(e["success"].mean()), float(e["reward"].mean() + e["success"].mean())
            curve.append(dict(iter=k, samples=int(s["samples"]), seconds=round(busy, 2), success=ok, rms_median=float(np.median(e["rms_err"])),
                              reward=float(e["reward"].mean()), noise=math.exp(s["log_std"])))
            if solved is None and ok >= 0.95:
                solved = dict(seconds=round(busy, 2), samples=int(s["samples"]))
            if score > best[0]:
                best = (score, w, k)
            if k % 50 == 0:
                log(f"{P.task}: iteration {k}, {s['samples'] / 1e6:.0f} M steps, {busy:.0f} s, success {ok:.3f}, median error {curve[-1]['rms_median'] * 1e3:.1f} mrad")
    n = tr.stats()["samples"]
    ticks = 1.0 / P.rate_hz / P.p[PLANT_KEYS.index("dt_ctrl")]
    return dict(weights=best[1], best_iter=best[2], curve=curve, seconds=busy, samples=int(n), steps_per_s=n / busy, physics_steps_per_s=n * ticks * 4 / busy,
                to_95=solved, envs=ENVS, threads=core.THREADS, load=[round(load0, 1), round(os.getloadavg()[0], 1)])


def summary(e: dict, lsb: float) -> dict:
    q = lambda k, p: float(np.nanpercentile(e[k], p))
    ok = e["success"] > 0.5
    s = e["settle_s"][ok]
    return dict(success=float(ok.mean()), failures=int((~ok).sum()), rms_median=q("rms_err", 50), rms_p95=q("rms_err", 95), rms_worst=q("rms_err", 100), peak_median=q("max_err", 50), peak_worst=q("max_err", 100),
                settle_median_s=float(np.median(s)) if len(s) else None, settle_worst_s=float(s.max()) if len(s) else None, rms_iq=float(e["rms_iq"].mean()), max_iq=q("max_iq", 100),
                current_jerk=float(e["mean_abs_diq"].mean()), hottest_winding_c=q("tw_max", 100), max_speed=q("max_w", 100), reward=float(e["reward"].mean()))


def hardest(e: dict, n=5) -> list[dict]:
    o = np.argsort(-(np.where(e["success"] > 0.5, 0, 10) + e["rms_err"]))[:n]
    return [dict(success=bool(e["success"][i] > 0.5), rms_err=float(e["rms_err"][i]), gravity_nm=float(e["grav_nm"][i]), friction_nm=float(e["tc_nm"][i]),
                 play_deg=float(np.degrees(e["play_rad"][i])), load_loss=float(e["load_loss"][i])) for i in o]


def by_friction(ep: dict, ec: dict, task: str) -> list[dict]:
    """The same joints sorted by gear friction in four equal groups: where does each controller struggle?"""
    edge = np.quantile(ep["tc_nm"], [0, .25, .5, .75, 1])
    rows = []
    for a, b in zip(edge[:-1], edge[1:]):
        m = (ep["tc_nm"] >= a) & (ep["tc_nm"] <= b)
        rows.append(dict(friction_nm=[float(a), float(b)], episodes=int(m.sum()), policy_success=float(ep["success"][m].mean()), classic_success=float(ec["success"][m].mean()),
                         policy_rms=float(np.median(ep["rms_err"][m])), classic_rms=float(np.median(ec["rms_err"][m]))))
    return rows


def traces(P: core.Problem, pilots: dict, e: dict) -> list[dict]:
    """One nominal and one hard joint, step by step in the reference simulator, for the plots."""
    par = dict(zip(PLANT_KEYS + core.EXTRA_KEYS, P.p.tolist()))
    swing = P.task == "swingup"
    par["payload_m"] = P.payload_nom if swing else par["payload_m"]
    hi = dict(zip(PLANT_KEYS + core.EXTRA_KEYS, P.hi.tolist()))
    hard = {**par, "tc_out": par["tc_out"] * (1 + 0.8 * (hi["tc_out"] - 1)), "ts_out": par["ts_out"] * (1 + 0.8 * (hi["ts_out"] - 1)), "backlash": par["backlash"] * hi["backlash"],
            "payload_m": P.payload[1]}
    n = 5000 if swing else 6000
    t = np.arange(n) * 1e-3
    if swing:
        ref = np.stack([np.full(n, math.pi), np.zeros(n), np.zeros(n)])
    else:
        a, o = np.array([0.35, -0.3, 0.2]), 2 * np.pi * np.array([0.17, 0.42, 0.73])
        ref = np.stack([0.6 + (a[:, None] * (1 - np.cos(o[:, None] * t))).sum(0), (a[:, None] * o[:, None] * np.sin(o[:, None] * t)).sum(0),
                        (a[:, None] * o[:, None] ** 2 * np.cos(o[:, None] * t)).sum(0)])
    out = []
    for name, q in (("typical joint", par), ("stiff, worn joint with the heaviest load", hard)):
        row = dict(joint=name, payload_kg=q["payload_m"], friction_nm=q["tc_out"], play_deg=math.degrees(q["backlash"]), t=[round(float(x), 3) for x in t[::20]], ref=[round(float(x), 4) for x in ref[0][::20]], runs={})
        for who, ctrl in pilots.items():
            s = core.Sim(q); s.reset(0.0 if swing else float(ref[0][0]), seed=5)
            r = core.Pilot(par, P.task, ctrl).run(s, ref)
            row["runs"][who] = {k: [round(float(x), 5) for x in r[k][::20]] for k in ("q", "iq", "w")}
            if swing:                                                    # upright is pi, 3 pi, -pi ...: the one this arm ended at
                row["runs"][who]["goal"] = float(math.pi * (2 * round((r["q"][-1] / math.pi - 1) / 2) + 1))
        out.append(row)
    return out


def policy_file(P: core.Problem, w, metrics: dict, curve: list) -> dict:
    """Contract format. Test vectors let the firmware prove that it computes the same numbers."""
    use = [i for i, s in enumerate(P.scale) if s]
    L = core.layers(w, P.scale)
    r = np.random.default_rng(3)
    span = dict(cos_q=1, sin_q=1, w=6, q_err=.05, w_ref=2, iq_prev=P.i_lim, tw_norm=.5, qm_lag=.01)
    vec = []
    for _ in range(8):
        raw = [float(r.uniform(-1, 1) * span[core.OBS[i]]) for i in use]
        x = np.array(raw) * [P.scale[i] for i in use]
        for k, l in enumerate(L):
            x = np.array(l["W"]) @ x + np.array(l["b"])
            x = np.tanh(x) if k < 2 else x
        vec.append(dict(obs=raw, iq_ref=float(np.clip(x[0], -1, 1) * P.i_lim)))
    return dict(task=P.task, rate_hz=P.rate_hz, obs=[dict(name=core.OBS[i], scale=P.scale[i], meaning=OBS_MEANING[core.OBS[i]]) for i in use], layers=L, W_layout="out_in",
                activation="tanh", action="iq_ref", action_scale=float(P.i_lim), limit="clip to +-action_scale, then the firmware's thermal limit; hold until the next policy step",
                payload_range_kg=[float(x) for x in P.payload], test_vectors=vec, metrics=metrics, curve=curve)


def wasm_speed(log) -> dict | None:
    """Same trainer in WebAssembly under Node, a few seconds, as a stand-in for a browser tab."""
    js, wasm = ROOT / "core/bench-wasm.mjs", ROOT / "studio/src/core/knuckle_core.wasm"
    if not (js.exists() and wasm.exists() and shutil.which("node")):
        return None
    r = subprocess.run(["node", str(js), "--seconds", "4"], capture_output=True, text=True, timeout=120)
    if r.returncode:
        log("WebAssembly speed test failed: " + r.stderr[-300:]); return None
    return json.loads(r.stdout.strip().splitlines()[-1])


@graph.stage("learn", deps=("plant",), uses=("params:learn.",),
             files=("core/src/*.rs", "core/Cargo.toml", "core/bench-wasm.mjs", "knuckle/recipes/joint/sim.py", "studio/src/core/knuckle_core.wasm"))
def learn_stage(ctx):
    plant = ctx.load("plant/plant.json")
    par = core.load_plant(plant)
    lsb = math.tau / 2 ** par["enc_out_bits"]
    t_all, C, E, out = time.time(), [], [], dict(tasks={}, method={
        "training": "PPO, hand-written in Rust (core/src/ppo.rs): two hidden layers of 32, advantage estimation, Adam, step size adapted to the measured policy change",
        "randomised": {k: v["rand"] for k, v in plant["params"].items() if v.get("rand")},
        "seen_by_the_policy": OBS_MEANING, "never_seen": "true angles, speeds, payload, friction, temperatures",
        "exam": "2048 joints and trajectories that were never used for training, tuning or choosing; reference physics (f64, 20 us steps); both controllers get the same ones",
        "classical": {"swingup": "energy pumping with the direction from the output encoder, then PD with gravity feed-forward, 1 kHz", "track": "computed torque with friction feed-forward, PI + D, 1 kHz",
                      "tuning": "cross-entropy search over eight gains on the policy's own reward and randomisation"}})
    names = {"swingup": "Swing-up and balance", "track": "Follow a moving target"}
    for task in ("swingup", "track"):
        P = core.Problem(plant, task)
        gains, t_tune = tune_classic(P, ctx.log)
        T = train(P, ctx.log, int(ctx.param("learn.iterations", ITERS[task])))
        w = T.pop("weights")
        t0 = time.time()
        ep, ec = (P.exam(x, 2048, seed=SEEDS["exam"], fine=True) for x in (w, gains))
        ef = P.exam(w, 2048, seed=SEEDS["exam"])
        sp, sc = summary(ep, lsb), summary(ec, lsb)
        ctx.log(f"{task}: exam on 2048 unseen joints in {time.time() - t0:.0f} s. Learned: {sp['success']:.1%}, median {sp['rms_median'] * 1e3:.1f} mrad, worst {sp['rms_worst'] * 1e3:.0f}. "
                f"Classical: {sc['success']:.1%}, median {sc['rms_median'] * 1e3:.1f} mrad, worst {sc['rms_worst'] * 1e3:.0f}")
        both = dict(only_policy=int(((ep["success"] > .5) & (ec["success"] < .5)).sum()), only_classic=int(((ep["success"] < .5) & (ec["success"] > .5)).sum()),
                    neither=int(((ep["success"] < .5) & (ec["success"] < .5)).sum()), policy_more_accurate=float((ep["rms_err"] < ec["rms_err"]).mean()))
        metrics = dict(exam_episodes=len(ep["success"]), policy=sp, classic=sc, head_to_head=both)
        ctx.dump(f"policy_{task}.json", policy_file(P, w, metrics, T["curve"]))
        curve = T.pop("curve")
        out["tasks"][task] = dict(
            title=names[task], rate_hz=P.rate_hz, current_limit_a=float(P.i_lim), payload_kg=[float(x) for x in P.payload], training=T, curve=curve, exam=metrics,
            hardest_for_policy=hardest(ep), hardest_for_classic=hardest(ec), by_friction=by_friction(ep, ec, task),
            classic_gains={n: float(g) for n, g in zip(GAIN_NAMES[task], gains)}, classic_gains_raw=[float(g) for g in gains], classic_tuning_s=round(t_tune, 1),
            training_physics_gap=dict(success=float(ef["success"].mean() - sp["success"]), rms_median=float(np.median(ef["rms_err"]) - sp["rms_median"])),
            traces=traces(P, {"policy": w, "classic": gains}, ep))
        pid = [f"param:plant.{k}" for k in ("payload_m", "tc_out", "eta", "backlash", "k_out", "Kt")]

        def check(cid, ttl, v, lim, unit, sense, method, ents=(), dom="learning", warn=0.02):
            m = None if sense == "info" else ((lim - v) if sense == "max" else (v - lim)) / abs(lim)
            C.append(Check(id=cid, domain=dom, title=ttl, value=v, limit=lim, unit=unit, sense=sense, status="pass" if m is None else "fail" if m < 0 else "warn" if m < warn else "pass", margin=m,
                           method=method, confidence="calculated", entities=[f"block:policy.{task}", *ents], evidence="learn.json"))
        if task == "swingup":
            check("check:learn.swingup_success", "Swings the heavy payload up and holds it", sp["success"] * 100, 95.0, "%", "min",
                  f"Share of 2048 unseen joints where the arm stands within 0.2 rad of upright, slower than 1 rad/s, for the whole last second of 8 s. The payload ({P.payload[0]:.2f} to {P.payload[1]:.2f} kg) is too heavy "
                  f"to lift by pushing at the continuous current ({P.i_lim:.2f} A). The tuned classical controller reaches {sc['success']:.1%} on the same joints{' and is the better choice' if sc['success'] > sp['success'] else ''}.", pid)
        else:
            check("check:learn.track_rms", "Tracking error of the learned controller", sp["rms_median"] * 1e3, 10.0, "mrad", "max",
                  f"Median rms error over 2048 unseen joints and trajectories, 10 s each; worst joint {sp['rms_worst'] * 1e3:.0f} mrad, {sp['failures']} strayed more than 50 mrad at some moment. One count of the output encoder is {lsb * 1e3:.1f} mrad. "
                  f"The tuned classical controller reaches {sc['rms_median'] * 1e3:.1f} mrad (worst {sc['rms_worst'] * 1e3:.0f}, {sc['failures']} strayed): {'use it for tracking' if sc['rms_median'] < sp['rms_median'] else 'the learned one is better here'}. "
                  f"Mean change of the current command every {1e3 / P.rate_hz:.0f} ms: {sp['current_jerk']:.2f} A learned, {sc['current_jerk']:.2f} A classical (more means more buzz).", pid)
        check(f"check:learn.{task}_physics_gap", f"{names[task]}: training shortcuts do not matter", abs(out["tasks"][task]["training_physics_gap"]["success"]) * 100, 2.0, "%", "max",
              "Difference in success between the fast training physics (f32, 250 us) and the reference physics (f64, 20 us) on the same joints.", ["check:model.openmodelica"], "model", 0.1)
        check(f"check:learn.{task}_heat", f"{names[task]}: hottest winding", max(sp["hottest_winding_c"], sc["hottest_winding_c"]), par["T_w_max"], "degC", "max",
              "Highest winding temperature in any exam episode, starting cold. An episode lasts only seconds, so this does not give a continuous rating.", ["param:plant.T_w_max", "param:plant.R_wh"], "thermal", 0.1)
        E.append(Entity(id=f"block:policy.{task}", title=f"Learned controller: {names[task].lower()}", domain="learning", value=round(sp["success"] * 100, 2), unit="% of unseen joints",
                        note=f"Small neural network (32-32), {P.rate_hz:.0f} decisions per second, trained for {T['seconds']:.0f} s on {ENVS} simulated joints.", confidence="calculated", source=f"policy_{task}.json",
                        depends_on=pid + ["param:plant.enc_out_bits", "param:plant.enc_delay", "param:plant.i_cont" if task == "swingup" else "param:plant.i_peak", f"block:classic.{task}"]))
        E.append(Entity(id=f"block:classic.{task}", title=f"Classical controller for comparison: {names[task].lower()}", domain="learning", value=round(sc["success"] * 100, 2), unit="% of unseen joints",
                        note=out["method"]["classical"][task] + ". Tuned on the same joints.", confidence="calculated", source="learn.json", depends_on=pid))
        E.append(Entity(id=f"plot:learn.{task}", title=f"Learning curve: {names[task].lower()}", domain="learning", note="Success on fixed test joints after each stage of training.", source="learn.json", depends_on=[f"block:policy.{task}"]))
        E.append(Entity(id=f"file:policy_{task}", title=f"Network weights: {names[task].lower()}", domain="learning", value=f"policy_{task}.json", source="knuckle/recipes/joint/stages/learn.py", depends_on=[f"block:policy.{task}"]))
        if task == "swingup":
            E.append(Entity(id="param:learn.swing_payload_kg", title="Payload for the swing-up demo", domain="learning", value=round(P.payload_nom, 2), unit="kg", confidence="calculated",
                            note="A mass that the motor cannot simply lift. It moves fast: clamp the joint and keep clear.", source="core/src/env.rs", depends_on=["param:plant.i_cont", "param:plant.Kt", "param:plant.ratio", "param:plant.arm_l"]))
    out["browser"] = wasm_speed(ctx.log)
    out["seconds"] = round(time.time() - t_all, 1)
    ctx.dump("learn.json", out)
    ctx.dump("checks.json", [c.model_dump(mode="json") for c in C])
    for c in C:
        E.append(Entity(id=c.id, title=c.title, domain=c.domain, value=c.value, unit=c.unit, note=c.method, confidence=c.confidence, source=c.evidence, depends_on=c.entities))
    ctx.dump("entities.json", [e.model_dump(mode="json") for e in E])
