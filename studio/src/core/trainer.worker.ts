// Runs the trainer off the main thread. Started by startTraining in train.ts.
import { loadCore, type Core, type Stats, type Trainer, type TrainerOptions } from './index';

export type ToWorker = { type: 'start'; module: WebAssembly.Module; options: TrainerOptions; examEvery: number } | { type: 'pause' | 'resume' | 'stop' };
export type FromWorker =
  | { type: 'iteration'; stats: Stats; seconds: number; stepsPerSecond: number; angles: Float32Array; targets: Float32Array; envs: number; horizon: number; rateHz: number }
  | { type: 'exam'; iter: number; samples: number; success: number; rms_median: number; rms_worst: number; weights: Float32Array }
  | { type: 'error'; message: string };

const post = (m: FromWorker, move: Transferable[] = []) => (self as unknown as { postMessage(m: FromWorker, t: Transferable[]): void }).postMessage(m, move);
let core: Core, trainer: Trainer | null = null, options: TrainerOptions, every = 10, running = false, seconds = 0;

function loop() {
  if (!trainer || !running) return;
  const t0 = performance.now();
  const s = trainer.step(60);
  seconds += (performance.now() - t0) / 1000;
  if (s.finished) {
    const { finished: _, ...stats } = s, angles = trainer.angles(), targets = trainer.targets();
    post({ type: 'iteration', stats, seconds, stepsPerSecond: stats.samples / seconds, angles, targets, envs: trainer.envs, horizon: trainer.horizon, rateHz: trainer.rateHz }, [angles.buffer, targets.buffer]);
    if (stats.iter % every === 0 || stats.iter === 1) {
      const weights = trainer.weights();
      const e = core.evaluate({ task: options.task, plant: options.plant, ctrl: weights, episodes: 256, seed: 4242 });
      post({ type: 'exam', iter: stats.iter, samples: stats.samples, success: e.success, rms_median: e.rms_median, rms_worst: e.rms_worst, weights }, [weights.buffer]);
    }
  }
  setTimeout(loop, 0); // let pause and stop messages in
}

self.onmessage = async (ev: MessageEvent<ToWorker>) => {
  const m = ev.data;
  try {
    if (m.type === 'start') {
      core = await loadCore(m.module);
      options = m.options; every = m.examEvery; seconds = 0;
      trainer = core.createTrainer(options);
      running = true; loop();
    } else if (m.type === 'resume') { if (!running) { running = true; loop(); } } else { running = false; if (m.type === 'stop') { trainer?.free(); trainer = null; self.close(); } }
  } catch (e) { post({ type: 'error', message: e instanceof Error ? e.message : String(e) }); }
};
