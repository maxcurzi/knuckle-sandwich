/** Several classes of simulated joints learning side by side, each in its own worker with its own luck. Nothing here is a recording. */
import { create } from "zustand";
import type { PlantFile, PolicyFile, Task } from "../../core";
import { startTraining, type ExamResult, type Iteration, type Training } from "../../core/train";
import { sharedCore } from "../motion/twin";

export type Level = "easy" | "printed" | "rough";
/** How different the joints are from each other. "printed" is what plant.json allows for, and what the build trains and examines on. */
export function levelPlant(p: PlantFile, level: Level): PlantFile {
  if (level === "printed") return p;
  const wide = (r: [number, number]): [number, number] => [Math.max(0.05, 1 - (1 - r[0]) * 1.4), 1 + (r[1] - 1) * 1.8];
  return { params: Object.fromEntries(Object.entries(p.params).map(([k, v]) => [k, { ...v, rand: level === "easy" || !v.rand ? null : k === "eta" ? v.rand : wide(v.rand) }])) };
}

export interface Class {
  id: number; seed: number; envs: number; horizon: number; rateHz: number;
  run: Training | null;
  /** rounds waiting to be shown, oldest first */ film: { angles: Float32Array; targets: Float32Array }[];
  /** learning curves */ exams: ExamResult[]; reward: { samples: number; seconds: number; reward: number }[];
  samples: number; seconds: number; speed: number;
}
export type Phase = "idle" | "starting" | "running" | "paused" | "failed";
/** What the panels show. Changes a few times a second; the picture reads the classes directly. */
interface Board { phase: Phase; task: Task; level: Level; seed: number; classes: number; envs: number; tick: number; error: string; stopped: boolean; /** it waited while somebody was on another page */ back: boolean }

/** How much this computer can take without the page feeling it: one worker per class, half the threads stay free. */
function size() {
  const n = navigator.hardwareConcurrency || 4, small = matchMedia("(max-width: 700px)").matches;
  return { classes: small ? Math.max(1, Math.min(2, Math.floor(n / 4))) : Math.max(1, Math.min(4, Math.floor(n / 3))), envs: small ? 512 : 1024 };
}
export const useSchool = create<Board>(() => ({ phase: "idle", task: "swingup", level: "printed", seed: 1, ...size(), tick: 0, error: "", stopped: false, back: false }));
const set = useSchool.setState, get = useSchool.getState;

export class School {
  classes: Class[] = [];
  private round = 0; private dirty = false; private timer = 0;
  constructor(readonly plant: PlantFile) { this.timer = window.setInterval(() => { if (this.dirty) { this.dirty = false; set((s) => ({ tick: s.tick + 1 })); } }, 350); }
  async start() {
    this.end();
    const mine = ++this.round, { task, level, seed, classes, envs } = get(), plant = levelPlant(this.plant, level);
    set({ phase: "starting", error: "", stopped: false, back: false });
    try {
      const core = await sharedCore();
      const made = Array.from({ length: classes }, (_, id): Class => ({ id, seed: seed + id, envs, horizon: 0, rateHz: 100, run: null, film: [], exams: [], reward: [], samples: 0, seconds: 0, speed: 0 }));
      if (mine !== this.round) return;
      this.classes = made;
      await Promise.all(made.map(async (c) => {
        const run = await startTraining({ task, plant, envs, seed: c.seed }, {
          onIteration: (i: Iteration) => {
            if (mine !== this.round) return;
            c.envs = i.envs; c.horizon = i.horizon; c.rateHz = i.rateHz; c.samples = i.stats.samples; c.seconds = i.seconds; c.speed = i.stepsPerSecond;
            c.film.push({ angles: i.angles, targets: i.targets }); if (c.film.length > 5) c.film.splice(0, c.film.length - 5);
            c.reward.push({ samples: i.stats.samples, seconds: i.seconds, reward: i.stats.reward });
            this.dirty = true; if (get().phase === "starting") set({ phase: "running" });
          },
          onExam: (e) => { if (mine === this.round) { c.exams.push(e); this.dirty = true; } },
          onError: (m) => { if (mine === this.round) { this.end(); set({ phase: "failed", error: m }); } },
        }, { core });
        if (mine !== this.round) run.stop(); else { c.run = run; if (get().phase === "paused") run.pause(); }
      }));
    } catch (e) { if (mine === this.round) { this.end(); set({ phase: "failed", error: e instanceof Error ? e.message : String(e) }); } }
  }
  pause(on: boolean) { for (const c of this.classes) if (on) c.run?.pause(); else c.run?.resume(); if (["running", "paused"].includes(get().phase)) set({ phase: on ? "paused" : "running" }); }
  private end() { this.round++; for (const c of this.classes) c.run?.stop(); this.classes = []; }
  /** The class with the best exam so far. */
  best(): { cls: Class; exam: ExamResult; policy: PolicyFile } | null {
    let top: { cls: Class; exam: ExamResult } | null = null;
    for (const cls of this.classes) for (const exam of cls.exams) if (!top || exam.success > top.exam.success || (exam.success === top.exam.success && exam.rms_median < top.exam.rms_median)) top = { cls, exam };
    const policy = top?.cls.run?.best();
    return top && policy ? { ...top, policy } : null;
  }
  close() { this.end(); clearInterval(this.timer); set({ phase: "idle", back: false }); }
}

/** One school at a time, and it outlives the page: a visit to Control must not throw away half a minute of learning. It waits while nobody looks. */
let kept: { school: School; running: boolean } | null = null;
export function enter(plant: PlantFile): { school: School; fresh: boolean } {
  if (kept?.school.plant === plant && get().phase !== "failed" && kept.school.classes.length) {
    const { school, running } = kept; kept = null;
    if (running) school.pause(false);
    set({ back: true });
    return { school, fresh: false };
  }
  kept?.school.close(); kept = null;
  return { school: new School(plant), fresh: true };
}
export function leave(school: School) {
  const p = get().phase;
  if (p === "idle" || p === "failed" || (p === "starting" && !school.classes.some((c) => c.samples))) { school.close(); return; }
  if (p !== "paused") school.pause(true);
  kept = { school, running: p !== "paused" };
}
