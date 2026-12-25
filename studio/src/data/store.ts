import { create } from "zustand";
import { useEffect } from "react";
import { api, ApiError, dataUrl, files, type Health } from "./api";
import { getRoute, go, subscribeRoute, useRoute } from "./route";
import { KIND, mend, setKind } from "./layers";
import type { Anchor, Lock } from "./schema";
import { plural } from "./format";
import { tidy } from "./tidy";
import type { Attempt, DesignInfo, Effort, KnEvent, Manifest, Study, Thread } from "./types";

export type Mode = "checking" | "live" | "read-only";
export interface StageRun { stage: string; state: "running" | "done" | "cached" | "failed" | "skipped"; seconds?: number; startedAt?: number; error?: string }
export interface Job { id: string; design?: string; variant?: string; what: string; state: "running" | "done" | "failed"; startedAt: number; endedAt?: number; error?: string; asked?: boolean; stages: StageRun[]; lines: { from: string; text: string }[] }
export interface Focus { entity: string; anchor: Anchor }
export const NO_ANCHOR: Anchor = { point: null, plot: null };

interface State {
  mode: Mode; health: Health | null; linkUp: boolean;
  index: DesignInfo[] | null; indexError: string;
  manifests: Record<string, Manifest | undefined>; manifestError: Record<string, string>;
  threads: Record<string, Thread[] | undefined>;
  studies: Record<string, Study | "missing" | undefined>;
  /** locks as the server has them now; undefined without a server */
  locks: Record<string, Lock[] | undefined>;
  artifacts: Record<string, unknown>;
  /** open designs: every round of the agent's work so far, and how that work stands */
  attempts: Record<string, Attempt[] | undefined>; efforts: Record<string, Effort | undefined>;
  jobs: Record<string, Job>; lastJob: string | null;
  /** answers being written right now, by thread id */
  drafts: Record<string, { text: string; doing: string } | undefined>;
  /** exact spot of the selection; the entity itself lives in the address bar */
  anchor: Anchor;
  hover: string | null;
  panel: "talk" | "knock" | "checks" | null;
  /** what the bar at the bottom is for right now: talking about this design, or ordering a new one */
  prompt: "talk" | "new";
  notice: { text: string; bad: boolean } | null;
}
export const useStore = create<State>(() => ({
  mode: "checking", health: null, linkUp: false, index: null, indexError: "", manifests: {}, manifestError: {}, threads: {}, studies: {}, locks: {}, artifacts: {}, attempts: {}, efforts: {},
  jobs: {}, lastJob: null, drafts: {}, anchor: NO_ANCHOR, hover: null, panel: null, prompt: "talk", notice: null,
}));
const set = useStore.setState, get = useStore.getState;
const key = (d: string, v: string) => `${d}/${v}`;

let noticeTimer = 0;
export function notify(text: string, bad = false) {
  set({ notice: { text, bad } });
  clearTimeout(noticeTimer);
  noticeTimer = window.setTimeout(() => set({ notice: null }), bad ? 9000 : 4500);
}
const why = (e: unknown) => (e instanceof Error ? e.message : String(e));

// ------------------------------------------------------------------ loading
let indexAsked = 0;
export async function loadIndex() {
  const mine = ++indexAsked;
  try {
    const index = await files.index();
    if (mine !== indexAsked) return; // a newer request is on its way or already answered
    set({ index, indexError: "" });
    settleRoute();
  } catch (e) {
    set({ indexError: why(e), index: get().index ?? [] });
  }
}
const inFlight = new Map<string, Promise<void>>();
/** One request at a time per key. A caller that needs news (fresh) while one is under way gets another one right behind it. */
function once(k: string, f: () => Promise<void>, fresh = false): Promise<void> {
  const p = inFlight.get(k);
  if (p && !fresh) return p;
  const n = (p ? p.then(f) : f()).finally(() => { if (inFlight.get(k) === n) inFlight.delete(k); });
  inFlight.set(k, n);
  return n;
}
export function loadManifest(d: string, v: string, fresh = false) {
  const k = key(d, v);
  if (!fresh && get().manifests[k]) return Promise.resolve();
  return once(`m:${k}`, async () => {
    try {
      const m = tidy(await files.manifest(d, v)), r = getRoute();
      // the slabs of an open design come out of its manifest: they have to be there before anything is drawn from it
      const here = r.design === d && r.variant === v;
      if (here) { setKind(kindHere(d) ?? m.kind, m); const view = mend(r.view); if (view !== r.view) go({ view, at: undefined }, true); }
      set((s) => ({ manifests: { ...s.manifests, [k]: m }, manifestError: { ...s.manifestError, [k]: "" } }));
    } catch (e) { set((s) => ({ manifestError: { ...s.manifestError, [k]: why(e) } })); }
  }, fresh);
}
export function loadThreads(d: string, fresh = true) {
  return once(`t:${d}`, async () => {
    try { const t = await files.threads(d); set((s) => ({ threads: { ...s.threads, [d]: t } })); }
    catch (e) { if (e instanceof ApiError && e.status === 404) set((s) => ({ threads: { ...s.threads, [d]: s.threads[d] ?? [] } })); }
  }, fresh);
}
export function loadLocks(d: string) {
  return once(`l:${d}`, async () => { try { const l = await api.locks(d); if (l) set((s) => ({ locks: { ...s.locks, [d]: l } })); } catch { /* the manifest's locks are shown */ } }, true);
}
export function loadStudy(d: string, id: string, fresh = false) {
  const k = key(d, id);
  if (!fresh && get().studies[k]) return Promise.resolve();
  return once(`s:${k}`, async () => {
    try { const st = await files.study(d, id); set((s) => ({ studies: { ...s.studies, [k]: st } })); }
    catch { set((s) => ({ studies: { ...s.studies, [k]: "missing" } })); }
  }, fresh);
}

/** The rounds of an open design. They lie next to its versions, and neither file is there before the first round. */
export function loadRounds(d: string) {
  return once(`r:${d}`, async () => {
    const [a, e] = await Promise.all([files.attempts(d).catch(() => undefined), files.effort(d).catch(() => undefined)]);
    set((s) => ({ attempts: { ...s.attempts, [d]: Array.isArray(a) ? a : s.attempts[d] ?? [] }, efforts: { ...s.efforts, [d]: e ?? s.efforts[d] } }));
  });
}

const kindHere = (design: string) => get().index?.find((x) => x.design === design)?.kind;
/** Fill in the missing parts of the address: first design, its head variant. */
function settleRoute() {
  const { index } = get(), r = getRoute();
  if (!index?.length) return;
  const d = index.find((x) => x.design === r.design) ?? index[0];
  const v = d.variants.find((x) => x.id === r.variant)?.id ?? d.head;
  setKind(d.kind, get().manifests[key(d.design, v)]);
  if (d.design !== r.design || v !== r.variant) go({ design: d.design, variant: v, sel: d.design === r.design ? r.sel : undefined }, true);
}

// ------------------------------------------------------------------ live events
const WHAT: Record<string, string> = { build: "Building", new: "Designing it", agent: "Knuckle is thinking" };
export function takeEvent(e: KnEvent) {
  const s = get();
  if (e.type === "thread") {
    if (e.design) void loadThreads(e.design);
    if (e.thread && e.what === "message") set({ drafts: { ...s.drafts, [e.thread]: undefined } });
    return;
  }
  if (e.type === "study") {
    if (e.state === "running" && e.total) { note(e, `Working out design ${e.done} of ${e.total}`); return; }
    const id = e.study ?? (e.id as string | undefined);
    if (e.design && id) void loadStudy(e.design, id, true);
    return;
  }
  if (e.type === "variant") {
    void loadIndex();
    if (e.design && e.variant && e.status !== "building") void loadManifest(e.design, e.variant, true);
    return;
  }
  if (e.type === "effort") { if (e.design) set({ efforts: { ...s.efforts, [e.design]: { state: e.state as Effort["state"], started: e.started as string | undefined, rounds: e.rounds as number | undefined, seconds: e.seconds, why: e.why as string | undefined } } }); return; }
  if (e.type === "attempt") {
    const a = e.attempt as Attempt | undefined, d = e.design;
    if (!d || !a) return;
    set({ attempts: { ...s.attempts, [d]: [...(s.attempts[d] ?? []).filter((x) => x.n !== a.n), a].sort((x, y) => x.n - y.n) } });
    // it belongs to the work that is under way on this design, whoever started it
    const j = Object.values(s.jobs).findLast((x) => x.design === d && x.state === "running");
    if (j) set({ jobs: { ...s.jobs, [j.id]: { ...j, lines: [...j.lines.slice(-199), { from: `Round ${a.n}`, text: sayRound(a) }] } } });
    return;
  }
  // stage, log, agent and job events all belong to one job; a build started from the command line has no id
  const running = s.lastJob && s.jobs[s.lastJob]?.state === "running" ? s.lastJob : "local";
  const id = e.job || running, old = s.jobs[id];
  const fresh: Job = { id, design: e.design, variant: e.variant, what: "Building", state: "running", startedAt: Date.now(), stages: [], lines: [] };
  // the nameless job is reused: a new run starts when the old one has ended
  const job: Job = old && !(old.state !== "running" && !e.job) ? { ...old } : fresh;
  if (e.variant) job.variant = e.variant;
  if (e.design) job.design = e.design;
  const line = (from: string, text?: string) => { if (text?.trim()) job.lines = [...job.lines.slice(-199), { from, text: text.trim().slice(0, 600) }]; };
  if (e.type === "stage") {
    const name = e.stage ?? "?", state = (e.state ?? "running") as StageRun["state"], prev = job.stages.find((x) => x.stage === name);
    const run: StageRun = { stage: name, state, seconds: e.seconds, error: e.error, startedAt: state === "running" ? Date.now() : prev?.startedAt };
    job.stages = prev ? job.stages.map((x) => (x.stage === name ? run : x)) : [...job.stages, run];
    line(name, e.error);
  } else if (e.type === "log") line(e.stage && e.stage !== "-" ? e.stage : "build", e.text);
  else if (e.type === "agent") {
    if (e.thread) {
      const d = s.drafts[e.thread] ?? { text: "", doing: "" };
      const n = e.kind === "start" ? { text: "", doing: "" } : e.kind === "text" ? { text: d.text + (e.text ?? ""), doing: "" } : e.kind === "tool" ? { text: d.text ? `${d.text.trimEnd()}\n\n` : "", doing: doing(e.name) } : e.kind === "tool_result" ? { ...d, doing: "" } : undefined;
      set({ drafts: { ...s.drafts, [e.thread]: n } });
    }
    if (e.kind === "tool") line("knuckle", doing(e.name)); else if (e.kind === "error") line("knuckle", e.text);
  } else if (e.type === "job") {
    if (e.kind && WHAT[e.kind] && !job.asked) job.what = WHAT[e.kind];
    if (["done", "built", "failed", "superseded", "cancelled"].includes(e.state ?? "")) {
      const first = job.state === "running";
      job.state = e.state === "failed" ? "failed" : "done"; job.endedAt ??= Date.now(); job.error = e.error;
      if (first && e.state === "failed") notify(e.error || "The job stopped with an error. The build strip shows where.", true);
      void loadIndex();
      if (job.design) { void loadThreads(job.design); const v = job.variant || getRoute().variant; if (v) void loadManifest(job.design, v, true); }
    }
  }
  set({ jobs: { ...s.jobs, [id]: job }, lastJob: id });
}
/** Tool names of the agent, in words. Unknown ones are shown as they are. */
const DOING: Record<string, string> = {
  set_asks: "Writing down what was asked for", use_recipe: "Choosing how to go about it", read_program: "Reading the design's program", write_program: "Writing the design's program", edit_program: "Changing the design's program", delete_program_file: "Clearing up the design's program",
  set_params: "Turning the numbers", run_quick: "Working out the numbers", try_code: "Trying something out", search: "Trying many versions", build_draft: "Building it and running every check", look: "Looking at the pictures", list_tools: "Looking for the right tool", tool_help: "Reading how a tool works",
  claim_impossible: "Arguing that this cannot be done", report_findings: "Writing down what it found",
};
const doing = (tool = "") => { const w = tool.replace(/_/g, " "); return DOING[tool] ?? (w ? `Using “${w}”` : ""); };
/** One round in a line: what was tried, and what came of it. */
const sayRound = (a: Attempt) => [a.what.trim().replace(/[.;,]*$/, "."), a.fails[0] === "build" || a.score == null ? "It did not build." : !a.fails.length ? "Everything passes." : `${plural(a.fails.length, "check")} still ${a.fails.length === 1 ? "fails" : "fail"}.`].filter((x) => x && x !== ".").join(" ");
function note(e: KnEvent, text: string) {
  const s = get();
  for (const [t, d] of Object.entries(s.drafts)) if (d && s.threads[e.design ?? ""]?.some((x) => x.id === t && x.status === "working")) set({ drafts: { ...get().drafts, [t]: { ...d, doing: text } } });
}
/** Remember a job this page started, with the words the person typed. */
export function startJob(id: string, asked: string, design?: string, variant?: string) {
  set((s) => ({ jobs: { ...s.jobs, [id]: s.jobs[id] ? { ...s.jobs[id], what: asked, asked: true } : { id, what: asked, asked: true, design, variant, state: "running", startedAt: Date.now(), stages: [], lines: [] } }, lastJob: id }));
}

let booted = false;
export async function boot() {
  if (booted) return;
  booted = true;
  subscribeRoute(settleRoute);
  void loadIndex();
  const health = await api.health();
  set({ health, mode: health ? "live" : "read-only" });
  if (health) {
    // work that began before this page was opened, or on another device
    void api.jobs().then((l) => set((s) => {
      const going = (Array.isArray(l) ? l : []).filter((j) => j.state === "running" && !s.jobs[j.id]).map((j): Job => ({ id: j.id, design: j.design, variant: j.variant || undefined, what: WHAT[j.kind] ?? "Working", state: "running", startedAt: Date.parse(j.started) || Date.now(), stages: [], lines: [] }));
      return going.length ? { jobs: { ...Object.fromEntries(going.map((j) => [j.id, j])), ...s.jobs }, lastJob: s.lastJob ?? going[going.length - 1].id } : {};
    })).catch(() => { /* the next event tells */ });
    let wasDown = false;
    api.events(takeEvent, (up) => {
      set({ linkUp: up });
      if (up && wasDown) { void loadIndex(); const d = getRoute().design; if (d) void loadThreads(d); }
      wasDown = !up;
    });
  }
}

// ------------------------------------------------------------------ hooks
/** The design and variant on screen. `manifest` is undefined while loading. */
export function useDesign() {
  const r = useRoute();
  const index = useStore((s) => s.index);
  const info = index?.find((d) => d.design === r.design);
  const variant = info?.variants.find((v) => v.id === r.variant);
  const k = r.design && r.variant ? key(r.design, r.variant) : "";
  const manifest = useStore((s) => s.manifests[k]);
  const error = useStore((s) => s.manifestError[k]);
  useEffect(() => { if (info && variant) void loadManifest(info.design, variant.id); }, [info?.design, variant?.id]);
  useEffect(() => { if (info && !get().threads[info.design]) void loadThreads(info.design, false); }, [info?.design]);
  const live = useMode() === "live", rounds = info?.kind === "open" && (live || !!info.draft);
  useEffect(() => { if (info && rounds && !get().attempts[info.design]) void loadRounds(info.design); }, [info?.design, rounds]);
  useEffect(() => { if (info && live && !get().locks[info.design]) void loadLocks(info.design); }, [info?.design, live]);
  return { info, variant, manifest, error, design: r.design ?? "", variantId: r.variant ?? "", head: info?.head ?? "" };
}
/** Is somebody at work on this design right now? The rounds so far, how the work stands, and the job if this page has heard of it. */
export function useRounds() {
  const r = useRoute(), d = r.design ?? "", list = useStore((s) => s.attempts[d]) ?? NO_ROUNDS, effort = useStore((s) => s.efforts[d]);
  const job = useStore((s) => Object.values(s.jobs).findLast((j) => j.design === d && j.state === "running"));
  return { list, effort, job, busy: !!job };
}
const NO_ROUNDS: Attempt[] = [];
export function useManifest(variantId: string | undefined) {
  const { design } = useDesign();
  const k = design && variantId ? key(design, variantId) : "";
  const m = useStore((s) => s.manifests[k]);
  useEffect(() => { if (design && variantId) void loadManifest(design, variantId); }, [design, variantId]);
  return m;
}

/** Turn "assembly.glb" or "mechanics/assembly.glb" into a URL. The manifest's own file table wins. */
export function fileUrl(m: Manifest, name: string): string {
  const base = name.split("/").pop()!;
  const rel = m.files[name] ?? m.files[base] ?? Object.values(m.files).find((p) => p === name || p.endsWith(`/${name}`)) ?? name;
  return `${dataUrl(`${m.design}/${m.variant}/${rel}`)}?v=${buildMark(m)}`;
}
/** Changes when any stage was worked out differently, so a rebuilt variant never shows yesterday's files. */
const marks = new WeakMap<Manifest, string>();
function buildMark(m: Manifest): string {
  let k = marks.get(m);
  if (!k) { let h = 5381; for (const c of m.created + m.stages.map((s) => s.key).join()) h = (Math.imul(h, 33) ^ c.charCodeAt(0)) >>> 0; marks.set(m, (k = h.toString(36))); }
  return k;
}
/** Does the manifest list this file? Use it to say "not built yet" instead of asking the server for nothing. */
export const hasFile = (m: Manifest | undefined, name: string) => !!m && (name in m.files || Object.values(m.files).some((p) => p === name || p.endsWith(`/${name}`)));

export interface Artifact<T> { data?: T; error: string; loading: boolean }
const PENDING = { pending: true };
/** Load one JSON artefact of the variant on screen, e.g. useArtifact<ControlData>("control.json"). Cached per variant. */
export function useArtifact<T>(name: string, variantId?: string): Artifact<T> {
  const here = useDesign();
  const other = useManifest(variantId);
  const m = variantId ? other : here.manifest;
  // an open design lists every file it has, so nothing is asked for that cannot be there (a stage asks for the layout of a joint, a page for its charts)
  const none = !!m && m.kind === "open" && !hasFile(m, name), url = m && !none ? fileUrl(m, name) : "";
  const got = useStore((s) => (url ? s.artifacts[url] : undefined));
  useEffect(() => {
    if (!url || get().artifacts[url]) return;
    set((s) => ({ artifacts: { ...s.artifacts, [url]: PENDING } }));
    fetch(url).then(async (r) => {
      if (!r.ok || (r.headers.get("content-type") ?? "").includes("text/html")) throw new Error(`${name} has not been built for this variant.`);
      const data = await r.json();
      set((s) => ({ artifacts: { ...s.artifacts, [url]: { data } } }));
    }).catch((e) => set((s) => ({ artifacts: { ...s.artifacts, [url]: { error: why(e) } } })));
  }, [url]);
  const a = got as { data?: T; error?: string; pending?: boolean } | undefined;
  return { data: a?.data, error: a?.error ?? (none ? `${name} has not been built for this version.` : ""), loading: !none && (!a || !!a.pending) };
}
export const useThreads = (): Thread[] => {
  const { design } = useDesign();
  return useStore((s) => s.threads[design]) ?? NO_THREADS;
};
const NO_THREADS: Thread[] = [];
export function useStudy(id: string) {
  const { design } = useDesign();
  const st = useStore((s) => s.studies[key(design, id)]);
  useEffect(() => { if (design && id) void loadStudy(design, id); }, [design, id]);
  return st;
}
/** Can somebody answer, lock or build here? Not about a design whose kind the server does not know. */
export const useMode = () => useStore((s) => (s.mode === "live" && KIND.readOnly.always ? "read-only" : s.mode));
/** Can a comment be left here? The server keeps comments on every design, also on one that it cannot answer for. */
export const useTalk = () => useStore((s) => s.mode);

// ------------------------------------------------------------------ actions
/** Run a server action and report a failure in words. Returns undefined when it did not work. */
export async function act<T>(f: () => Promise<T>, done?: string): Promise<T | undefined> {
  if (get().mode !== "live") { notify(READ_ONLY, true); return undefined; }
  try { const r = await f(); if (done) notify(done); return r; }
  catch (e) { notify(why(e), true); return undefined; }
}
export const READ_ONLY = "This is a read-only copy. Start the KnuckleSandwich server to comment, build or accept.";
