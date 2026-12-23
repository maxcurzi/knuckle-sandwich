// Train a policy in a background worker and hear about it.
import { loadCore, toPolicy, type Core, type PolicyFile, type TrainerOptions } from './index';
import type { FromWorker, ToWorker } from './trainer.worker';

export type Iteration = Extract<FromWorker, { type: 'iteration' }>;
export type ExamResult = Extract<FromWorker, { type: 'exam' }>;
export interface Training {
  pause(): void; resume(): void; stop(): void;
  /** Best policy so far by exam success (ties: smaller error), or null before the first exam. */
  best(): PolicyFile | null;
}

/** `onIteration` brings statistics and the angles of all joints (see Trainer.angles), `onExam` a test without exploration noise every
 *  `examEvery` iterations on 256 fixed episodes. */
export async function startTraining(
  options: TrainerOptions,
  on: { onIteration?(i: Iteration): void; onExam?(e: ExamResult): void; onError?(message: string): void },
  { core, examEvery = 10 }: { core?: Core; examEvery?: number } = {},
): Promise<Training> {
  const c = core ?? (await loadCore());
  const info = c.createTrainer({ ...options, envs: 64 }); // only to read the task's rate and scaling
  const { rateHz, actionScale, scale } = info;
  info.free();
  const worker = new Worker(new URL('./trainer.worker.ts', import.meta.url), { type: 'module' });
  let best: ExamResult | null = null;
  worker.onmessage = (ev: MessageEvent<FromWorker>) => {
    const m = ev.data;
    if (m.type === 'iteration') on.onIteration?.(m);
    else if (m.type === 'exam') {
      if (!best || m.success > best.success || (m.success === best.success && m.rms_median < best.rms_median)) best = m;
      on.onExam?.(m);
    } else on.onError?.(m.message);
  };
  worker.onerror = (e) => on.onError?.(e.message || 'the training worker stopped');
  const send = (m: ToWorker) => worker.postMessage(m);
  send({ type: 'start', module: c.module, options, examEvery });
  return {
    pause: () => send({ type: 'pause' }), resume: () => send({ type: 'resume' }), stop: () => send({ type: 'stop' }),
    best: () => best && { ...toPolicy(options.task, best.weights, rateHz, actionScale, scale), metrics: { success: best.success, rms_median_rad: best.rms_median, samples: best.samples, episodes: 256 } },
  };
}
