/** Exams away from the page: a controller on many joints it has never met. Same function as the build uses, same seed gives the same joints. */
import { loadCore, type Controller, type Core, type EpisodeKind, type PlantFile, type Task } from "../../core";
export interface ExamAsk { id: number; module: WebAssembly.Module; plant: PlantFile; task: Task; ctrl: Controller; episodes: number; seed: number; fine: boolean }
export interface Sheet { success: number; median: number; p95: number; worst: number; rms: Float32Array; ok: Uint8Array; friction: Float32Array; play: Float32Array; gravity: Float32Array; kinds: EpisodeKind[]; seconds: number }
export type ExamSay = { id: number; sheet: Sheet } | { id: number; error: string };
let core: Core | null = null;
self.onmessage = async (ev: MessageEvent<ExamAsk>) => {
  const m = ev.data, post = (x: ExamSay) => (self as unknown as { postMessage(m: ExamSay): void }).postMessage(x);
  try {
    core ??= await loadCore(m.module);
    const t = performance.now(), e = core.evaluate({ task: m.task, plant: m.plant, ctrl: m.ctrl, episodes: m.episodes, seed: m.seed, fine: m.fine }), s = e.scores;
    post({ id: m.id, sheet: { success: e.success, median: e.rms_median, p95: e.rms_p95, worst: e.rms_worst, rms: Float32Array.from(s.rms_err), ok: Uint8Array.from(s.success), friction: Float32Array.from(s.tc_nm), play: Float32Array.from(s.play_rad), gravity: Float32Array.from(s.grav_nm), kinds: m.task === "track" ? core.kinds({ task: m.task, plant: m.plant, episodes: m.episodes, seed: m.seed }) : [], seconds: (performance.now() - t) / 1000 } });
  } catch (e) { post({ id: m.id, error: e instanceof Error ? e.message : String(e) }); }
};
