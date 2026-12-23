"""Software-in-the-loop: compile firmware/core (the firmware's own control C) for the host and close it around the physics core.

    j = Sil(include_dir, plant_values)        # include_dir holds ctrl_gains.h, kn_hw.h, kn_policy_data.c
    j.arm(); j.move(0.5); log = j.run(3.0)

`include_dir` is where the control stage wrote its headers. Plain C99 floats, the same translation units as the ESP32 build.
"""
from __future__ import annotations
import ctypes
import numpy as np
from pathlib import Path
from . import simlib
from .model import vector  # noqa: F401  (re-export convenience)

ROOT = Path(__file__).resolve().parents[2]
CORE_DIR = ROOT / "firmware" / "core"
HOST_DIR = ROOT / "firmware" / "host"

# message codes (kn_core.h)
M = dict(HELLO=0x01, ARM=0x02, DISARM=0x03, CLEAR=0x04, MOVE=0x10, STREAM=0x11, VELOCITY=0x12, TORQUE=0x13, POLICY=0x14, IDLE=0x15,
         HEARTBEAT=0x16, SET_PARAM=0x20, ZERO=0x40, IDENT=0x41)
INJECT = dict(M_OK=100, P_OK=101, VBUS=102, DRV_FAULT=103, FREEZE_P=104, SLIP_P=105, IQ_BIAS=106, SLIP_M=107, FREEZE_M=108)
STATE_NAMES = ["boot", "disarmed", "armed", "calibrating", "identifying", "fault"]
FAULTS = ["overcurrent", "winding_overtemp", "housing_overtemp", "driver_i2t", "motor_encoder", "output_encoder", "encoder_mismatch",
          "stall", "stale_command", "vbus_low", "vbus_high", "driver", "abs_unresolved", "calibration", "bad_input"]
MODES = ["idle", "position", "stream", "velocity", "torque", "policy_track", "policy_swingup"]
LOG_COLS = ("t q qm w wm iq tau_ext iq_ref th_ref q_hat w_hat state fault tw_model th_model Tw Th hold mode d_hat e_pos i_limit "
            "limit_reason qm_meas q_meas w_ref").split()
STATE_COLS = ("qh wh qmh wmh dh q_abs qm_abs iq_ref th_ref w_ref a_ref tw th i_limit limit_reason hold state mode fault abs_valid xi e_pos "
              "ident_phase resid gap i_break_p i_break_n fault_hist ok_ticks i2_lp off_m off_p").split()


def fault_names(mask: int) -> list[str]:
    return [n for i, n in enumerate(FAULTS) if int(mask) >> i & 1]


class Ev(ctypes.Structure):
    _fields_ = [("t", ctypes.c_double), ("cmd", ctypes.c_int), ("a", ctypes.c_double), ("b", ctypes.c_double),
                ("c", ctypes.c_double), ("d", ctypes.c_double)]


class Dist(ctypes.Structure):
    _fields_ = [("t0", ctypes.c_double), ("t1", ctypes.c_double), ("v", ctypes.c_double)]


def build_host_lib(include_dir: str | Path, extra_flags: list[str] | None = None) -> ctypes.CDLL:
    inc = Path(include_dir)
    srcs = sorted(CORE_DIR.glob("*.c")) + [HOST_DIR / "kn_sil.c"]
    pol = inc / "kn_policy_data.c"
    if not pol.exists():
        raise FileNotFoundError(f"{pol} missing: the stage must write it (an empty policy table is fine)")
    srcs.append(pol)
    hdr = b"".join(p.read_bytes() for p in sorted(inc.glob("*.h")))
    # include the header content in the cache key through an extra define that changes with it
    import hashlib
    tag = hashlib.sha256(hdr + b"".join(p.read_bytes() for p in srcs)).hexdigest()[:12]
    flags = ["-O2", "-std=c99", "-Wall", "-Wextra", "-Wdouble-promotion", f"-I{CORE_DIR}", f"-I{inc}", f"-DKN_BUILD_TAG=0x{tag[:8]}"] + (extra_flags or [])
    so = simlib.build_so(srcs, f"kn_host_{tag}", flags)
    lib = ctypes.CDLL(str(so))
    lib.sil_new.restype = ctypes.c_void_p
    lib.sil_free.argtypes = [ctypes.c_void_p]
    lib.sil_attach.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_double]
    lib.sil_set_env.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_double, ctypes.c_int]
    lib.sil_run_n.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.sil_cmd.argtypes = [ctypes.c_void_p, ctypes.c_int] + [ctypes.c_double] * 4
    lib.sil_state.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_double)]
    lib.sil_rx.restype = ctypes.c_size_t
    lib.sil_rx.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p]
    lib.sil_link_tick.restype = ctypes.c_size_t
    lib.sil_link_tick.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t]
    lib.sil_episode.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(Ev), ctypes.c_int, ctypes.POINTER(Dist), ctypes.c_int,
                                ctypes.POINTER(ctypes.c_double)]
    lib.sil_log_cols.restype = ctypes.c_int
    D, PD, PI = ctypes.c_double, ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_int)
    lib.sil_abs_resolve.argtypes = [D, D, PD, PI, PD, PD]
    lib.sil_abs_resolve.restype = ctypes.c_int
    lib.sil_policy_eval.argtypes = [ctypes.c_int, PD]
    lib.sil_policy_eval.restype = ctypes.c_double
    lib.sil_n_policies.restype = ctypes.c_int
    lib.sil_can_rx.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
    lib.sil_can_status.argtypes = [ctypes.c_void_p, ctypes.c_int, PI, ctypes.c_char_p]
    return lib


class Sil:
    def __init__(self, include_dir, vals: dict[str, float], q0: float = 0.0, w0: float = 0.0):
        self.lib = build_host_lib(include_dir)
        assert self.lib.sil_log_cols() == len(LOG_COLS)
        self.sim = simlib.Sim(vals)
        self.sim.reset(q0, w0, 1)
        self.vals = vals
        self.h = self.lib.sil_new()
        sl = self.sim.lib
        self.lib.sil_attach(self.h, self.sim.h, ctypes.cast(sl.kn_step, ctypes.c_void_p), ctypes.cast(sl.kn_get, ctypes.c_void_p), vals["dt_ctrl"])
        self.lib_kind = self.sim.kind
        self.dt = vals["dt_ctrl"]
        self._ev: list[Ev] = []
        self._dist: list[Dist] = []

    def __del__(self):
        try:
            self.lib.sil_free(self.h)
        except Exception:
            pass

    # ------------------------------------------------------------------ direct use
    def cmd(self, name: str, a=0.0, b=0.0, c=0.0, d=0.0) -> int:
        code = M[name] if name in M else INJECT[name]
        return int(self.lib.sil_cmd(self.h, code, a, b, c, d))

    def state(self) -> dict[str, float]:
        buf = (ctypes.c_double * 32)()
        self.lib.sil_state(self.h, buf)
        return dict(zip(STATE_COLS, list(buf)))

    def settle_boot(self, n=60):
        """Let the vernier resolve while disarmed."""
        self.lib.sil_run_n(self.h, n)
        return self.state()

    def arm(self) -> int:
        self.settle_boot()
        return self.cmd("ARM")

    # ------------------------------------------------------------------ scripted episodes
    def at(self, t: float, name: str, a=0.0, b=0.0, c=0.0, d=0.0):
        code = M[name] if name in M else INJECT[name]
        self._ev.append(Ev(t, code, a, b, c, d))
        return self

    def disturb(self, t0: float, t1: float, tau: float):
        self._dist.append(Dist(t0, t1, tau))
        return self

    def run(self, seconds: float) -> dict[str, np.ndarray]:
        n = int(round(seconds / self.dt))
        log = np.zeros((n, len(LOG_COLS)))
        ev = sorted(self._ev, key=lambda e: e.t)
        t0 = self.state_time()
        # events are given relative to the start of this run
        evs = (Ev * max(1, len(ev)))(*[Ev(e.t + t0, e.cmd, e.a, e.b, e.c, e.d) for e in ev])
        ds = (Dist * max(1, len(self._dist)))(*[Dist(d.t0 + t0, d.t1 + t0, d.v) for d in self._dist])
        self.lib.sil_episode(self.h, n, evs, len(ev), ds, len(self._dist), log.ctypes.data_as(ctypes.POINTER(ctypes.c_double)))
        self._ev, self._dist = [], []
        out = {c: log[:, i] for i, c in enumerate(LOG_COLS)}
        out["t"] = out["t"] - t0
        return out

    def state_time(self) -> float:
        return float(self.sim.get()[0])


def metrics_step(log: dict[str, np.ndarray], ref_t0: float, target: float, tol_frac=0.02, band_abs=2e-3) -> dict:
    """Overshoot, settling time and steady error of an output-angle step recorded in `log`."""
    t, q = log["t"], log["q"]
    i0 = int(np.searchsorted(t, ref_t0))
    q0 = q[i0 - 1] if i0 > 0 else q[0]
    step = target - q0
    y = (q[i0:] - q0)
    ts = t[i0:] - ref_t0
    over = float(max(0.0, (y.max() - step) * np.sign(step))) if step != 0 else 0.0
    band = max(abs(step) * tol_frac, band_abs)
    out_of_band = np.abs(q[i0:] - target) > band
    idx = np.where(out_of_band)[0]
    settle = float(ts[idx[-1]] + (ts[1] - ts[0])) if len(idx) else 0.0
    if len(idx) and idx[-1] == len(ts) - 1:
        settle = float("inf")
    tail = q[-int(0.1 * len(q)):]
    return dict(overshoot_rad=over, settle_s=settle, steady_err_rad=float(abs(tail.mean() - target)))
