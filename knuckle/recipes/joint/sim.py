"""Python face of the Rust core (core/, C ABI in docs/ARCHITECTURE.md).

    from knuckle.recipes.joint.sim import Sim, load_plant
    sim = Sim(load_plant("fixtures/plant.json"))        # or Sim(plant_dict, payload_m=0.5)
    sim.reset(q=0.0, seed=1)
    for k in range(1000):
        s = sim.step(iq_ref=1.0)                        # one control period (dt_ctrl, 1 ms); s is a State
    log = sim.run(iq_ref=np.full(1000, 1.0))            # the same in one call: dict of arrays

Angles: 0 = arm hanging down, pi = upright, radians at the output unless the name says motor (qm, wm).
Electrical values are phase amplitudes. Positive `tau_ext` pushes the arm towards +q.
"""
from __future__ import annotations
import ctypes as C, json, os, subprocess
from pathlib import Path
from typing import NamedTuple
import numpy as np
from knuckle.schema import PLANT_KEYS

ROOT = Path(__file__).resolve().parents[3]
LIB = Path(os.environ.get("KNUCKLE_CORE", ROOT / "core/target/release/libknuckle_core.so"))
# Optional entries of plant.json: current-loop bandwidth (Hz), speed-estimate filter (s), resistance outside the motor (ohm), smooth
# encoder errors (rad, at the motor shaft and at the output), pinion turns of the output encoder per output turn
EXTRA = {"i_loop_hz": 300.0, "w_filter_s": 0.002, "R_ext": 0.0, "enc_motor_err": 0.0, "enc_out_err": 0.0, "enc_out_turns": 3.0}
EXTRA_KEYS = list(EXTRA)
SIGNALS = "t qm wm q w iq vq Tw Th tau_out i_bus p_loss qm_meas q_meas w_est tau_grav".split()
ENERGIES = "elec_in copper friction flank_damping external_in kinetic height spring field".split()


class State(NamedTuple):
    t: float         # s
    qm: float        # motor angle, rad
    wm: float        # motor speed, rad/s
    q: float         # output angle, rad
    w: float         # output speed, rad/s
    iq: float        # A, phase amplitude
    vq: float        # V, phase-neutral amplitude
    Tw: float        # winding, degC
    Th: float        # housing, degC
    tau_out: float   # Nm the joint puts into the arm, mean over the last period
    i_bus: float     # A from the supply (negative: braking energy goes back), mean over the last period
    p_loss: float    # W turned into heat, mean over the last period
    qm_meas: float   # motor encoder: delayed, smooth error, 14-bit counts, turns tracked, rad
    q_meas: float    # output encoder: delayed, smooth error, 12-bit counts, rad
    w_est: float     # output speed estimate from the motor encoder (first-order filter, w_filter_s), rad/s
    tau_grav: float  # Nm gravity puts on the arm


def build(force=False):
    """Compile the core if the library is missing or older than its sources."""
    src = list((ROOT / "core/src").glob("*.rs")) + [ROOT / "core/Cargo.toml"]
    if force or not LIB.exists() or (("KNUCKLE_CORE" not in os.environ) and LIB.stat().st_mtime < max(p.stat().st_mtime for p in src)):
        r = subprocess.run(["cargo", "build", "--release", "-j", "4", "--lib"], cwd=ROOT / "core", capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError("the Rust core does not compile:\n" + r.stderr[-3000:])
        LIB.touch()
    return LIB


_lib = None
_D, _F = C.POINTER(C.c_double), C.POINTER(C.c_float)
CTRL = C.CFUNCTYPE(C.c_double, C.c_void_p, _D)          # double ctrl(void *user, const double state[16]) -> iq_ref


def lib():
    global _lib
    if _lib is None:
        L = C.CDLL(str(build()))
        P, D, N = C.c_void_p, C.c_double, C.c_size_t
        for name, res, args in [
            ("kn_keys", C.c_char_p, []), ("kn_n_keys", N, []), ("kn_new", P, [_D, N]), ("kn_free", None, [P]),
            ("kn_reset", None, [P, D, D, C.c_uint64]), ("kn_step", None, [P, D, D, D]), ("kn_step_v", None, [P, D, D, D]),
            ("kn_get", None, [P, _D]), ("kn_energy", None, [P, _D]), ("kn_set_param", C.c_int, [P, N, D]),
            ("kn_set_substep", None, [P, D]), ("kn_set_state", None, [P, _D]),
            ("kn_run", None, [P, C.c_int, _D, _D, N, D, _D]),
            ("kn_run_ctrl", None, [P, C.c_void_p, C.c_void_p, _D, N, D, _D]),
            ("kn_tr_new", P, [_D, _D, _D, N, C.c_int, N, C.c_uint32, N, _D, _D]), ("kn_tr_free", None, [P]),
            ("kn_tr_iterate", None, [P]), ("kn_tr_tick", C.c_int, [P]), ("kn_tr_stats", None, [P, _D]), ("kn_tr_envs", N, [P]),
            ("kn_tr_horizon", N, [P]), ("kn_tr_q", _F, [P]), ("kn_tr_ref", _F, [P]), ("kn_tr_policy", N, [P, _F]),
            ("kn_tr_set_policy", None, [P, _F]), ("kn_policy_len", N, []),
            ("kn_exam", N, [_D, _D, _D, N, C.c_int, _D, N, C.c_uint32, D, C.c_int, N, _F, _D, _D]),
            ("kn_task", C.c_int, [_D, _D, _D, N, C.c_int, _D]),
            ("kn_exam_gains", C.c_int, [_D, _D, _D, N, C.c_int, _D, N, C.c_uint32, D, N, _D, N, _D]),
            ("kn_live_new", P, [_D, N, C.c_int, _F, _D]), ("kn_live_free", None, [P]), ("kn_live_reset", None, [P]),
            ("kn_live_act", D, [P, _D, D, D, D]), ("kn_live_run", None, [P, P, N, D, D, D, D]),
        ]:
            f = getattr(L, name); f.restype, f.argtypes = res, args
        keys = L.kn_keys().decode().split()
        if keys != PLANT_KEYS + EXTRA_KEYS:
            raise RuntimeError(f"parameter order differs between the Rust core and knuckle/schema.py: {keys}")
        _lib = L
    return _lib


def load_plant(src) -> dict[str, float]:
    """plant.json (path, parsed JSON or Plant model) -> {name: value}."""
    if isinstance(src, (str, Path)):
        src = json.loads(Path(src).read_text())
    if hasattr(src, "model_dump"):
        src = src.model_dump()
    src = src.get("params", src)
    return {k: float(v["value"] if isinstance(v, dict) else v) for k, v in src.items()}


def vector(params) -> np.ndarray:
    """{name: value} -> array in the core's order, extras filled in with their defaults."""
    p = {**EXTRA, **load_plant(params)}
    if missing := [k for k in PLANT_KEYS if k not in p]:
        raise KeyError(f"plant parameters missing: {missing}")
    return np.array([p[k] for k in PLANT_KEYS + EXTRA_KEYS], dtype=np.float64)


def _ptr(a):
    return a.ctypes.data_as(_D)


def _col(x, n):
    return np.ascontiguousarray(np.broadcast_to(np.asarray(x, dtype=np.float64), (n,)))


class Sim:
    def __init__(self, params, **override):
        self.params = {**EXTRA, **load_plant(params), **{k: float(v) for k, v in override.items()}}
        v = vector(self.params)
        self._L, self._s = lib(), None
        self._s = self._L.kn_new(_ptr(v), len(v))
        if not self._s:
            raise ValueError("the core rejected these parameters (a non-finite value, or zero/negative where it must be positive)")
        self.dt = self.params["dt_ctrl"]
        self._o = np.zeros(16)

    def __del__(self):
        if getattr(self, "_s", None):
            self._L.kn_free(self._s); self._s = None

    def reset(self, q=0.0, w=0.0, seed=0) -> State:
        """Seed 0: gear centred in its play, sensor counts aligned. Other seeds draw both at random."""
        self._L.kn_reset(self._s, q, w, seed); return self.get()

    def step(self, iq_ref=0.0, tau_ext=0.0, dt=None) -> State:
        self._L.kn_step(self._s, iq_ref, tau_ext, dt or self.dt); return self.get()

    def step_v(self, vq=0.0, tau_ext=0.0, dt=None) -> State:
        self._L.kn_step_v(self._s, vq, tau_ext, dt or self.dt); return self.get()

    def get(self) -> State:
        self._L.kn_get(self._s, _ptr(self._o)); return State(*self._o.tolist())

    def energy(self) -> dict[str, float]:
        """Joules since reset (first five) and stored now (last four). elec_in + external_in = losses + change in stored."""
        o = np.zeros(9); self._L.kn_energy(self._s, _ptr(o)); return dict(zip(ENERGIES, o.tolist()))

    def set(self, **params):
        """Change parameters while running, e.g. set(payload_m=0.5)."""
        keys = PLANT_KEYS + EXTRA_KEYS
        for k, v in params.items():
            if not self._L.kn_set_param(self._s, keys.index(k), float(v)):
                raise ValueError(f"the core rejected {k} = {v}")
            self.params[k] = float(v)

    def set_substep(self, h):
        self._L.kn_set_substep(self._s, h)

    def set_state(self, q=0.0, deflection=0.0, wm=0.0, w=0.0, iq=0.0, Tw=None, Th=None):
        a = self.params["T_amb"]
        self._L.kn_set_state(self._s, _ptr(np.array([q, deflection, wm, w, iq, a if Tw is None else Tw, a if Th is None else Th])))

    def run(self, iq_ref=None, vq=None, tau_ext=0.0, n=None, dt=None) -> dict[str, np.ndarray]:
        """Many control periods in one call. Inputs are arrays or constants (then give n). Returns {signal: array}."""
        u = vq if vq is not None else iq_ref
        n = n or len(u)
        u, te, out = _col(u, n), _col(tau_ext, n), np.empty((n, 16))
        self._L.kn_run(self._s, vq is not None, _ptr(u), _ptr(te), n, dt or self.dt, _ptr(out))
        return dict(zip(SIGNALS, out.T))

    def run_ctrl(self, ctrl, n, user=None, tau_ext=0.0, dt=None) -> dict[str, np.ndarray]:
        """Closed loop. `ctrl` is a Python function (state16) -> iq_ref, or the address of a C function
        `double ctrl(void *user, const double state[16])` (ctypes.cast(lib.fn, c_void_p)) for native speed."""
        te, out = _col(tau_ext, n), np.empty((n, 16))
        keep = None
        if callable(ctrl) and not isinstance(ctrl, (C.c_void_p, int)):
            keep = CTRL(lambda _u, s: float(ctrl(s[:16]))); ctrl = C.cast(keep, C.c_void_p)
        self._L.kn_run_ctrl(self._s, ctrl, user, _ptr(te), n, dt or self.dt, _ptr(out))
        return dict(zip(SIGNALS, out.T))


# ------------------------------------------------------------------------------------------------ learning
TASKS = {"swingup": 0, "track": 1}
OBS = "cos_q sin_q w q_err w_ref iq_prev tw_norm qm_lag".split()
HYPER = "lr gamma lam clip entropy epochs minibatches horizon kl vf_lr log_std0 log_std_min grad_clip plan".split()
STATS = "iter samples reward good episodes kl lr log_std loss_pi loss_v".split()
SCORES = ("success rms_err max_err settle_s rms_iq max_iq mean_abs_diq max_w tw_max tw_est_err reward "
          "grav_nm tc_nm play_rad kt load_loss").split()
THREADS = min(8, os.cpu_count() or 1)
_H = 32


def ranges(plant) -> tuple[np.ndarray, np.ndarray]:
    """Multiplicative randomisation per parameter from Plant.rand (1..1 where none is given)."""
    p = plant if isinstance(plant, dict) else json.loads(Path(plant).read_text())
    p = p.get("params", p)
    r = [(p.get(k) or {}).get("rand") if isinstance(p.get(k), dict) else None for k in PLANT_KEYS + EXTRA_KEYS]
    r = np.array([x or (1.0, 1.0) for x in r], dtype=np.float64)
    return r[:, 0].copy(), r[:, 1].copy()


class Problem:
    """A task on a plant: parameter vector and randomisation ranges, ready for the core."""
    def __init__(self, plant, task: str, rew=None):
        self.p, (self.lo, self.hi), self.task = vector(plant), ranges(plant), task
        self.rew = None if rew is None else np.array([np.nan if x is None else x for x in rew], dtype=np.float64)
        o = np.zeros(14)
        if not lib().kn_task(*self.args(), _ptr(o)):
            raise ValueError("the core rejected this plant")
        self.rate_hz, self.i_lim, lo, hi, self.payload_nom, self.steps = o[:6]
        self.payload, self.scale = (lo, hi), o[6:].tolist()

    def args(self):
        return _ptr(self.p), _ptr(self.lo), _ptr(self.hi), len(self.p), TASKS[self.task]

    def _rew(self):
        return None if self.rew is None else _ptr(self.rew)

    def exam(self, pilot, episodes=2048, seed=1, seconds=None, fine=False, threads=THREADS) -> dict[str, np.ndarray]:
        """Score a controller on randomised episodes. `pilot`: policy weights (float32 vector) or 8 classical gains.
        The same seed gives the same joints and trajectories to every pilot. `fine`: f64 with 20 us substeps."""
        pilot = np.asarray(pilot)
        n = -(-episodes // 64) * 64
        out = np.empty((n, len(SCORES)))
        net = pilot.size == lib().kn_policy_len()
        w = np.ascontiguousarray(pilot, dtype=np.float32 if net else np.float64)
        f = w.ctypes.data_as(_F) if net else None
        seconds = seconds or {"swingup": 8.0, "track": 10.0}[self.task]
        r = lib().kn_exam(*self.args(), self._rew(), episodes, seed, seconds, int(fine), threads, f, None if net else _ptr(w), _ptr(out))
        if r != n:
            raise RuntimeError("exam failed")
        return dict(zip(SCORES, out.T))


    def score_gains(self, gains, episodes=512, seed=1, seconds=None, threads=THREADS) -> np.ndarray:
        """Mean reward + share of successes for many sets of classical gains [m, 8] on the same episodes, in one parallel call."""
        g = np.ascontiguousarray(gains, dtype=np.float64).reshape(-1, 8)
        out = np.empty(len(g))
        if not lib().kn_exam_gains(*self.args(), self._rew(), episodes, seed, seconds or {"swingup": 8.0, "track": 10.0}[self.task], threads, _ptr(g), len(g), _ptr(out)):
            raise RuntimeError("exam failed")
        return out


class Trainer:
    """PPO on thousands of joints. `for _ in range(n): tr.iterate()`, then `tr.policy()`."""
    def __init__(self, problem: Problem, envs=4096, seed=0, threads=THREADS, **hyper):
        if bad := set(hyper) - set(HYPER):
            raise KeyError(bad)
        h = np.array([hyper.get(k, np.nan) for k in HYPER], dtype=np.float64)
        self.problem, self._L = problem, lib()
        self._t = self._L.kn_tr_new(*problem.args(), envs, seed, threads, _ptr(h), problem._rew())
        if not self._t:
            raise ValueError("the core rejected this training problem")

    def __del__(self):
        if getattr(self, "_t", None):
            self._L.kn_tr_free(self._t); self._t = None

    def iterate(self) -> dict[str, float]:
        self._L.kn_tr_iterate(self._t); return self.stats()

    def tick(self) -> int:
        return self._L.kn_tr_tick(self._t)

    def stats(self) -> dict[str, float]:
        o = np.zeros(len(STATS)); self._L.kn_tr_stats(self._t, _ptr(o)); return dict(zip(STATS, o.tolist()))

    def policy(self) -> np.ndarray:
        w = np.empty(self._L.kn_policy_len(), dtype=np.float32)
        self._L.kn_tr_policy(self._t, w.ctypes.data_as(_F)); return w

    def set_policy(self, w):
        w = np.ascontiguousarray(w, dtype=np.float32); self._L.kn_tr_set_policy(self._t, w.ctypes.data_as(_F))

    def angles(self) -> tuple[np.ndarray, np.ndarray]:
        """Output angle and reference of every joint during the last rollout, [step, joint]."""
        shape = self._L.kn_tr_horizon(self._t), self._L.kn_tr_envs(self._t)
        return tuple(np.ctypeslib.as_array(f(self._t), shape=shape).copy() for f in (self._L.kn_tr_q, self._L.kn_tr_ref))


class Pilot:
    """One controller for one Sim, exactly as the firmware runs it: `pilot.act(sim.get(), q_ref, w_ref, a_ref)` once per control
    period. `plant` is the controller's data sheet, `ctrl` policy weights or 8 classical gains. Swing-up ignores the reference."""
    def __init__(self, plant, task: str, ctrl):
        self._L, v, ctrl = lib(), vector(plant), np.asarray(ctrl)
        net = ctrl.size == self._L.kn_policy_len()
        w = np.ascontiguousarray(ctrl, dtype=np.float32 if net else np.float64)
        self._c = self._L.kn_live_new(_ptr(v), len(v), TASKS[task], w.ctypes.data_as(_F) if net else None, None if net else _ptr(w))
        if not self._c:
            raise ValueError("the core rejected this controller")

    def __del__(self):
        if getattr(self, "_c", None):
            self._L.kn_live_free(self._c); self._c = None

    def reset(self):
        self._L.kn_live_reset(self._c)

    def act(self, state, q_ref=0.0, w_ref=0.0, a_ref=0.0) -> float:
        return self._L.kn_live_act(self._c, _ptr(np.array(state, dtype=np.float64)), q_ref, w_ref, a_ref)

    def run(self, sim: Sim, ref=None, n=None, tau_ext=0.0) -> dict[str, np.ndarray]:
        """Closed loop. `ref`: (q, w, a) arrays, one entry per control period."""
        n = n or len(ref[0])
        rows = np.empty((n, 17))
        q, w, a = ref if ref is not None else np.zeros((3, n))
        for k in range(n):
            u = self.act(sim.get(), q[k], w[k], a[k])
            rows[k, :16], rows[k, 16] = sim.step(u, tau_ext), u
        return dict(zip(SIGNALS + ["iq_ref"], rows.T))


def layers(w, scale) -> list[dict]:
    """Flat weights -> [{W, b}] with rows = outputs, inputs that the task does not use removed."""
    use = [i for i, s in enumerate(scale) if s]
    n, h = len(OBS), _H
    cut = np.cumsum([h * n, h, h * h, h, h, 1])
    a = np.split(np.asarray(w, dtype=np.float32), cut[:-1])
    return [{"W": a[0].reshape(h, n)[:, use].tolist(), "b": a[1].tolist()},
            {"W": a[2].reshape(h, h).tolist(), "b": a[3].tolist()},
            {"W": [a[4].tolist()], "b": a[5].tolist()}]


def flat(policy: dict) -> np.ndarray:
    """Policy file -> flat weights for `exam` and `set_policy`."""
    names = [o["name"] for o in policy["obs"]]
    w1 = np.zeros((_H, len(OBS)), dtype=np.float32)
    w1[:, [OBS.index(n) for n in names]] = np.array(policy["layers"][0]["W"], dtype=np.float32)
    parts = [w1, policy["layers"][0]["b"]] + [x for l in policy["layers"][1:] for x in (l["W"], l["b"])]
    return np.concatenate([np.asarray(x, dtype=np.float32).ravel() for x in parts])
