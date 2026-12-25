"""ctypes binding of the physics core's C ABI (docs/ARCHITECTURE.md, "Interface: Rust core C ABI").

The real library `core/target/release/libknuckle_core.so` is used when it exists (or `$KNUCKLE_CORE_LIB`). Until it does, the
stand-in plant in knuckle/recipes/joint/ctrl/standin/kn_standin.c is compiled and used; every result carries `lib_kind` ("rust-core" or
"standin") so that no number from the stand-in can be mistaken for core evidence.
"""
from __future__ import annotations
import ctypes
import hashlib
import os
import subprocess
from pathlib import Path
import numpy as np
from knuckle.schema import PLANT_KEYS
from .model import vector

ROOT = Path(__file__).resolve().parents[4]
STANDIN_SRC = Path(__file__).with_name("standin") / "kn_standin.c"
CACHE = Path(os.environ.get("KNUCKLE_CACHE", ROOT / ".cache")) / "ctrl"
_libs: dict[str, tuple[ctypes.CDLL, str]] = {}


def find_core() -> Path | None:
    env = os.environ.get("KNUCKLE_CORE_LIB")
    for p in ([Path(env)] if env else []) + [ROOT / "core" / "target" / "release" / "libknuckle_core.so"]:
        if p.exists():
            return p
    return None


def build_so(src: Path, name: str, extra: list[str] | None = None, cc: str = "gcc") -> Path:
    """Compile with gcc into the cache under a content-hashed name (ctypes caches by path: never reuse a name)."""
    CACHE.mkdir(parents=True, exist_ok=True)
    srcs = [src] if isinstance(src, Path) else list(src)
    h = hashlib.sha256()
    for s in srcs:
        h.update(Path(s).read_bytes())
    h.update(" ".join(extra or []).encode())
    out = CACHE / f"{name}-{h.hexdigest()[:12]}.so"
    if not out.exists():
        tmp = out.with_suffix(f".{os.getpid()}.tmp")
        cmd = [cc, "-O2", "-shared", "-fPIC", "-o", str(tmp), *map(str, srcs), *(extra or []), "-lm"]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError("C build failed:\n" + r.stderr[-4000:])
        tmp.rename(out)
    return out


def _load() -> tuple[ctypes.CDLL, str]:
    core = find_core()
    key = str(core) if core else "standin"
    if key in _libs:
        return _libs[key]
    if core:
        lib, kind = ctypes.CDLL(str(core)), "rust-core"
    else:
        so = build_so(STANDIN_SRC, "kn_standin")
        lib, kind = ctypes.CDLL(str(so)), "standin"
        lib.kn_standin_keys.restype = ctypes.c_char_p
        if lib.kn_standin_keys().decode().split() != PLANT_KEYS:
            raise RuntimeError("stand-in plant parameter order differs from schema.PLANT_KEYS")
    lib.kn_new.restype = ctypes.c_void_p
    lib.kn_new.argtypes = [ctypes.POINTER(ctypes.c_double), ctypes.c_size_t]
    lib.kn_free.argtypes = [ctypes.c_void_p]
    lib.kn_reset.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_double, ctypes.c_uint64]
    lib.kn_step.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_double, ctypes.c_double]
    lib.kn_step_v.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_double, ctypes.c_double]
    lib.kn_get.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_double)]
    if hasattr(lib, "kn_set_param"):                 # extras of the real core, used by the identification
        lib.kn_set_param.restype = ctypes.c_int
        lib.kn_set_param.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_double]
        lib.kn_set_state.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_double)]
        lib.kn_run.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_double), ctypes.c_size_t,
                               ctypes.c_double, ctypes.POINTER(ctypes.c_double)]
    _libs[key] = (lib, kind)
    return lib, kind


GET_NAMES = "t qm wm q w iq vq Tw Th tau_out i_bus p_loss qm_meas q_meas w_est tau_grav".split()


def lib_kind() -> str:
    return _load()[1]


class Sim:
    """One plant instance. `vals` is a dict of PLANT_KEYS floats."""

    def __init__(self, vals: dict[str, float]):
        self.lib, self.kind = _load()
        arr = vector(vals)
        self.h = self.lib.kn_new(arr.ctypes.data_as(ctypes.POINTER(ctypes.c_double)), len(arr))
        if not self.h:
            raise RuntimeError("kn_new refused the parameter vector")
        self._buf = (ctypes.c_double * 16)()
        self.dt = vals["dt_ctrl"]

    def __del__(self):
        try:
            self.lib.kn_free(self.h)
        except Exception:
            pass

    def reset(self, q=0.0, w=0.0, seed=1):
        self.lib.kn_reset(self.h, q, w, seed)

    def step(self, iq_ref: float, tau_ext: float = 0.0, dt: float | None = None):
        self.lib.kn_step(self.h, iq_ref, tau_ext, dt or self.dt)

    def step_v(self, vq: float, tau_ext: float = 0.0, dt: float | None = None):
        self.lib.kn_step_v(self.h, vq, tau_ext, dt or self.dt)

    def get(self) -> np.ndarray:
        self.lib.kn_get(self.h, self._buf)
        return np.frombuffer(self._buf, dtype=np.float64).copy()

    # ---- real core only (the identification needs them) -------------------------------------------------------------------
    def set(self, **params):
        """Change plant parameters while running (kn_set_param)."""
        if not hasattr(self.lib, "kn_set_param"):
            raise RuntimeError("this plant library cannot change parameters at run time (stand-in)")
        for k, v in params.items():
            if not self.lib.kn_set_param(self.h, PLANT_KEYS.index(k), float(v)):
                raise ValueError(f"the core rejected {k} = {v}")

    def set_state(self, q=0.0, deflection=0.0, wm=0.0, w=0.0, iq=0.0, Tw=None, Th=None, T_amb=25.0):
        """Teleport: output angle, shaft deflection qm/N - q, speeds, current, temperatures."""
        x = np.array([q, deflection, wm, w, iq, T_amb if Tw is None else Tw, T_amb if Th is None else Th], dtype=np.float64)
        self.lib.kn_set_state(self.h, x.ctypes.data_as(ctypes.POINTER(ctypes.c_double)))

    def run(self, iq_ref, tau_ext=0.0, dt=None) -> dict[str, np.ndarray]:
        """Many control periods in one call; returns {signal: array} with the names of GET_NAMES."""
        u = np.ascontiguousarray(iq_ref, dtype=np.float64); n = len(u)
        te = np.ascontiguousarray(np.broadcast_to(np.asarray(tau_ext, dtype=np.float64), (n,)))
        out = np.empty((n, 16))
        P = ctypes.POINTER(ctypes.c_double)
        self.lib.kn_run(self.h, 0, u.ctypes.data_as(P), te.ctypes.data_as(P), n, dt or self.dt, out.ctypes.data_as(P))
        return {k: out[:, i].copy() for i, k in enumerate(GET_NAMES)}
