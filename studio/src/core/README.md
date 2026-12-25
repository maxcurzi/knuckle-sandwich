# The physics core in the browser

`knuckle_core.wasm` (266 KB, about 87 KB compressed) is the Rust crate in `/core`, compiled for WebAssembly with SIMD. The same source also
builds the native library that the pipeline uses, and the FMU. `index.ts` is the whole wrapper: there is no generated
glue code, and there are no dependencies.

| File | What it is |
|---|---|
| `index.ts` | `loadCore()`, one live joint (`Sim`), controllers (`Pilot`), the trainer (`Trainer`), exams (`Core.evaluate`) |
| `train.ts` | `startTraining()`: runs the trainer in a worker and calls you back |
| `trainer.worker.ts` | the worker behind it |
| `knuckle_core.wasm` | built by `core/build-wasm.sh`; do not edit |

## One joint, live

```ts
import { loadCore } from './core';
const core = await loadCore();                          // finds the wasm next to the module, also under a base path
const sim = core.createSim(plantJson, { payload_m: 0.4 });   // plant.json as it is, plus overrides
sim.reset(2.5);                                         // start angle in rad; 0 = arm hanging down, pi = upright

function frame(dt: number) {                            // seconds since the last frame
  sim.advance(dt, { iq: 1.2, tauExt: 0 });              // or { pilot, ref: [q, w, a] }
  const s: State = sim.get();                           // q, w, iq, vq, Tw, Th, tau_out, i_bus, p_loss, encoder readings ...
}
sim.set('tc_out', 0.3);                                 // change friction, payload, play, stiffness while it runs
sim.free();                                             // wasm memory is not garbage collected
```

`State` has the 16 signals of the C ABI (`docs/ARCHITECTURE.md`), SI units, degC. `sim.get().q` turns the arm, `qm` the rotor.

## A controller on it

```ts
const pilot = core.createPilot('swingup', plantJson, policyJson);         // policy_swingup.json from the build, or trainer weights
const pilot2 = core.createPilot('swingup', plantJson, { gains: learnJson.tasks.swingup.classic_gains_raw });  // the classical one
sim.advance(dt, { pilot });
```

The pilot sees what the firmware sees (encoder counts, delay, its own speed and temperature estimates) and runs the firmware's
current limit. For `track` pass `ref: [angle, speed, acceleration]`; swing-up aims at pi by itself. Give swing-up the payload it was
made for: `payload_kg` in `learn.json` (a mass the motor cannot simply lift).

## Training in a tab

```ts
import { startTraining } from './core/train';
const run = await startTraining({ task: 'swingup', plant: plantJson, envs: 1024, seed: 1 }, {
  onIteration(i) {   // after every round of play and learning, about five times a second
    // i.angles[step * i.envs + joint]: output angle of every joint for the i.horizon steps just played (i.rateHz steps per second).
    // Play them back at i.rateHz while the next round is computed and thousands of arms move smoothly. i.targets: where each should be.
    // i.stats: iter, samples, reward, good (share of episodes that ended well, with exploration noise), kl, lr, log_std ...
  },
  onExam(e) { },     // every 10 iterations: success, rms_median, rms_worst on 256 fixed joints, without noise, and the weights
  onError(msg) { },
}, { core });        // passing the loaded core saves a second download
run.pause(); run.resume(); run.stop();
run.best();          // PolicyFile in the build's format, or null
```

`envs` is rounded up to a multiple of 64. 1024 is a good size for a tab: more joints learn more steadily but update the picture less often.

To run the trainer yourself (in your own worker, never on the main thread):

```ts
const tr = core.createTrainer({ task: 'track', plant, envs: 1024, seed: 1, hyper: { lr: 1e-3 } });
const s = tr.step(50);      // works about 50 ms, returns Stats & { finished }: iterations completed in this call
tr.angles();                // Float32Array [step * envs + joint], a copy you may transfer
tr.exportPolicy();          // PolicyFile
```

## Exams

`core.evaluate({ task, plant, ctrl, episodes: 256, seed: 7, fine: false })` returns `success`, `rms_median`, `rms_p95`, `rms_worst` and `scores`,
one number per episode: `success rms_err max_err settle_s rms_iq max_iq mean_abs_diq max_w tw_max tw_est_err reward grav_nm tc_nm play_rad kt load_loss`
(the last five describe the joint that was drawn). Equal seeds give every controller the same joints and trajectories.
`fine: true` uses f64 and 20 us steps instead of f32 and 250 us. 256 swing-up episodes take about 0.2 s, 4 s with `fine`.

What counts as success. Swing-up: within 0.2 rad of upright and slower than 1 rad/s for the whole last second. Tracking: never more than 0.3 rad
from the target after the first half second, and within 50 mrad for the whole last second. The tracking exam is half sine waves and half single
smooth moves, and most episodes are pushed from outside (0.1 to 0.6 Nm). `core.kinds({ task, plant, episodes, seed })` says which was which:
`{ move, move_rad, push_nm, push_s }` per episode, in the order of `evaluate` with the same number and seed.

## Types worth knowing

```ts
type Controller = PolicyFile | Float32Array /* weights */ | { gains: number[] } /* 8, classical */;
interface PolicyFile { task; rate_hz; obs: { name; scale }[]; layers: { W: number[][]; b: number[] }[]; W_layout: 'out_in'; activation: 'tanh'; action: 'iq_ref'; action_scale; metrics?; curve? }
interface Stats { iter; samples; reward; good; episodes; kl; lr; log_std; loss_pi; loss_v }   // all numbers
```

A policy is `y = W3 tanh(W2 tanh(W1 x + b1) + b2) + b3`, `x_i = obs_i * scale_i`, `iq_ref = clip(y, -1, 1) * action_scale`, held until the next policy step.

## Measured (2026-12-23, Ryzen AI 9 HX 370, machine shared with other builds)

| | Decisions per second, playing and learning | Physics substeps per second | Load average |
|---|---|---|---|
| Native, 8 threads, AVX-512, 4096 joints | 0.5 to 3 million | 22 to 120 million | 80 down to 19 |
| Native, same, physics and policy only (an exam) | 6 million | 240 million | 83 |
| WebAssembly SIMD, 1 thread, Node 22, 1024 joints | 130 000 to 200 000 | 5 to 8 million | 56 down to 29 |

- Swing-up reaches 95 % on fixed test joints after 9 to 13 million decisions: 3 to 10 s natively at load 20 to 50, 28 s at load 80. In headless
  Chrome (load 20) a tab reached 98 % of 256 test joints 21 s after training started; under Node at load 50 it took 39 s.
- The live joint runs 500 to 600 times faster than real time, 0.04 ms per 60 Hz frame.
- Native and WebAssembly give the same policy bit for bit from the same seed (`tests/test_core.py`), whatever the number of threads.

Check it on your machine: `node core/bench-wasm.mjs --train swingup --budget 60`.

## Rebuilding

`core/build-wasm.sh` needs the Rust target `wasm32-unknown-unknown`; it uses `wasm-opt` if it finds one. Runs in every browser with
WebAssembly SIMD (Chrome 91, Firefox 89, Safari 16.4 and later).
