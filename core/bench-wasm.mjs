// Speed of the trainer and the live simulator in WebAssembly, and proof that it computes what the native library computes.
//   node core/bench-wasm.mjs --train swingup --budget 90 [--envs 1024] [--seed 1]     learning curve, as a browser tab would see it
//   node core/bench-wasm.mjs [--seconds 4] [--plant fixtures/plant.json] [--parity 2] [--envs 1024]
// Prints one JSON line. `digest` is a hash of the policy weights after --parity iterations (compared in tests/test_core.py).
import { readFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import { loadavg } from 'node:os';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { stripTypeScriptTypes, createRequire } from 'node:module';

// The wrapper is TypeScript. Strip the types with whatever is there: Node itself, or the studio's bundler.
async function wrapper() {
  const url = new URL('../studio/src/core/index.ts', import.meta.url), src = await readFile(url, 'utf8');
  let js;
  try { js = stripTypeScriptTypes(src); } catch {
    const lib = createRequire(new URL('../studio/package.json', import.meta.url)).resolve('rolldown');
    const { rolldown } = await import(pathToFileURL(lib).href);
    const bundle = await rolldown({ input: fileURLToPath(url), logLevel: 'silent' });
    js = (await bundle.generate({ format: 'esm' })).output[0].code;
  }
  return import('data:text/javascript;base64,' + Buffer.from(js).toString('base64'));
}
const { loadCore } = await wrapper();

const arg = (n, d) => { const i = process.argv.indexOf('--' + n); return i < 0 ? d : process.argv[i + 1]; };
const root = new URL('..', import.meta.url);
const core = await loadCore(await readFile(new URL('studio/src/core/knuckle_core.wasm', root)));
const plant = JSON.parse(await readFile(new URL(arg('plant', 'fixtures/plant.json'), root), 'utf8'));
const seconds = +arg('seconds', 4), parity = +arg('parity', 0), envs = +arg('envs', 1024), out = {};

if (arg('train')) {
  const task = arg('train'), tr = core.createTrainer({ task, plant, envs, seed: +arg('seed', 1) });
  for (let busy = 0, n = 1; busy < +arg('budget', 90); n++) {
    const t0 = performance.now(), s = tr.iterate();
    busy += (performance.now() - t0) / 1000;
    if (n % Math.max(1, Math.round((8 * 4096) / envs)) === 0) {
      const e = core.evaluate({ task, plant, ctrl: tr.weights(), episodes: 256, seed: 4242 });
      console.log(JSON.stringify({ seconds: +busy.toFixed(1), samples: s.samples, steps_per_s: Math.round(s.samples / busy), success: e.success, rms_median: +e.rms_median.toFixed(4), load: +loadavg()[0].toFixed(0) }));
    }
  }
  process.exit(0);
}
if (parity) {
  for (const task of ['swingup', 'track']) {
    const tr = core.createTrainer({ task, plant, envs: 256, seed: 5 });
    for (let i = 0; i < parity; i++) tr.iterate();
    out[task] = { digest: createHash('sha256').update(new Uint8Array(tr.weights().buffer)).digest('hex'), ...tr.stats() };
    tr.free();
  }
  const s = core.createSim(plant);
  s.reset(0.3, 0, 0);
  for (let i = 0; i < 1000; i++) s.step(2.5 * Math.sin(2 * Math.PI * 1.3 * i * 1e-3));
  out.sim_q = s.get().q;
}
if (seconds > 0) {
  const tr = core.createTrainer({ task: 'swingup', plant, envs, seed: 1 });
  const t0 = performance.now();
  let s;
  do { s = tr.step(100); } while (performance.now() - t0 < seconds * 1000);
  const dt = (performance.now() - t0) / 1000;
  // samples count whole rollouts; good enough over seconds
  out.train_steps_per_s = Math.round(s.samples / dt);
  out.physics_steps_per_s = Math.round((s.samples * 40) / dt);
  out.envs = tr.envs;
  const sim = core.createSim(plant), t1 = performance.now();
  for (let i = 0; i < 20000; i++) sim.step(1);
  out.live_times_real_time = Math.round(20 / ((performance.now() - t1) / 1000));
  const w = tr.weights(), t2 = performance.now();
  core.evaluate({ task: 'swingup', plant, ctrl: w, episodes: 256 });
  out.exam_256_s = +((performance.now() - t2) / 1000).toFixed(2);
  const t3 = performance.now();
  core.evaluate({ task: 'swingup', plant, ctrl: w, episodes: 256, fine: true });
  out.exam_256_fine_s = +((performance.now() - t3) / 1000).toFixed(2);
  out.load = +loadavg()[0].toFixed(1);
  out.runtime = `Node ${process.version}, one thread, SIMD`;
}
console.log(JSON.stringify(out));
