"""Same joint, same task, same network size, same exam: our Rust PPO against Stable-Baselines3 PPO. Training time only (exams are not counted)."""
import sys, os, time, json, pathlib, ctypes as C
# KNUCKLE_CORE must point at a core built with ffi_env.rs added to core/src and `pub mod ffi_env;` in lib.rs (ffi_learn::spec made public)
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import numpy as np
import knuckle.recipes.joint.sim as K
who, task, seed, cap = sys.argv[1], sys.argv[2], int(sys.argv[3]), float(sys.argv[4])
P = os.environ["PLANT"]  # a plant.json of the finished joint
pr = K.Problem(P, task)
EX = dict(episodes=1024, seed=777, threads=8)
key = "success"
def score(w): return float(np.mean(pr.exam(w, **EX)[key]))
curve = []; busy = 0.0; hit = 0
def log(w, samples):
    global hit
    s = score(w); curve.append([round(busy, 2), int(samples), round(s, 4)]); print(who, seed, *curve[-1], flush=True); hit = hit + 1 if s >= .95 else 0
if who == "own":
    t = time.time(); tr = K.Trainer(pr, envs=4096, seed=seed, threads=8); busy += time.time() - t
    i = 0
    while busy < cap and hit < 3:
        t = time.time(); st = tr.iterate(); busy += time.time() - t; i += 1
        if i % 10 == 0: log(tr.policy(), st["samples"])
else:
    import torch
    from stable_baselines3 import PPO
    from stable_baselines3.common.vec_env import VecEnv
    from stable_baselines3.common.callbacks import BaseCallback
    from gymnasium import spaces
    NE = int(os.environ.get("NE", 2048)); NS = int(os.environ.get("NS", 64)); torch.set_num_threads(int(os.environ.get("TNT", 2))); G = float(os.environ.get("GAM", .99))
    L = K.lib(); F, U8, D = C.POINTER(C.c_float), C.POINTER(C.c_uint8), C.POINTER(C.c_double)
    L.kn_env_new.restype = C.c_void_p; L.kn_env_new.argtypes = [D, D, D, C.c_size_t, C.c_int, C.c_size_t, C.c_uint64, C.c_size_t]
    L.kn_env_obs.argtypes = [C.c_void_p, F]; L.kn_env_step.argtypes = [C.c_void_p, F, F, F, U8, F]
    f = lambda a: a.ctypes.data_as(F)
    class V(VecEnv):
        def __init__(s):
            super().__init__(NE, spaces.Box(-np.inf, np.inf, (8,), np.float32), spaces.Box(-1.0, 1.0, (1,), np.float32))
            s.e = L.kn_env_new(*pr.args(), NE, seed, 6); s.o = np.empty((NE, 8), np.float32); s.z = s.o.copy(); s.r = np.empty(NE, np.float32); s.d = np.empty(NE, np.uint8); s.I = [{} for _ in range(NE)]
        def reset(s): L.kn_env_obs(s.e, f(s.o)); return s.o.copy()
        def step_async(s, a): s.a = np.ascontiguousarray(a[:, 0], dtype=np.float32)
        def step_wait(s):
            L.kn_env_step(s.e, f(s.a), f(s.o), f(s.r), s.d.ctypes.data_as(U8), f(s.z)); I = s.I
            if s.d.any():
                I = list(s.I)
                for i in np.flatnonzero(s.d): I[i] = {"terminal_observation": s.z[i].copy(), "TimeLimit.truncated": True}
            return s.o.copy(), s.r * (2 * (1 - G)), s.d.astype(bool), I
        def close(s): pass
        def get_attr(s, *a, **k): return [None] * NE
        def set_attr(s, *a, **k): pass
        def env_method(s, *a, **k): return [None] * NE
        def env_is_wrapped(s, *a, **k): return [False] * NE
    H = K._H
    def weights(m):
        p = m.policy; n = p.mlp_extractor.policy_net; g = lambda t: t.detach().numpy().astype(np.float32).ravel()
        return np.concatenate([g(n[0].weight), g(n[0].bias), g(n[2].weight), g(n[2].bias), g(p.action_net.weight), g(p.action_net.bias)])
    class CB(BaseCallback):
        t0 = None; it = 0
        def _on_training_start(s): s.t0 = time.time()
        def _on_rollout_end(s):
            global busy
            s.it += 1
            if s.it % (5 if NS == 64 else 10) == 0: busy += time.time() - s.t0; log(weights(s.model), s.num_timesteps); s.t0 = time.time()
        def _on_step(s): return busy < cap and hit < 3
    env = V()
    m = PPO("MlpPolicy", env, n_steps=NS, batch_size=NE * NS // 8, ent_coef=float(os.environ.get("ENT", 0)), n_epochs=4, learning_rate=float(os.environ.get("LR", 3e-4)), gamma=G, gae_lambda=.95, device="cpu", seed=seed,
            policy_kwargs=dict(net_arch=dict(pi=[H, H], vf=[64, 64]), activation_fn=torch.nn.Tanh, log_std_init=float(os.environ.get("LSI", 0))))
    m.learn(10**9, callback=CB())
to95 = next((c for c in curve if c[2] >= .95), None)
print("RESULT", json.dumps(dict(who=who, task=task, seed=seed, to_95=to95, best=max(c[2] for c in curve), last=curve[-1], curve=curve, load=os.getloadavg()[0])))
