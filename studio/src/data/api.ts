/** Static files and the optional server. The base path is wherever index.html lives, so it works at /, at /knuckle/ and from any static host. */
import type { Attempt, DesignInfo, Effort, KnEvent, Manifest, Study, Thread } from "./types";
import type { Anchor, Lock } from "./schema";

const BASE = new URL(".", document.baseURI).href;
export const dataUrl = (path: string) => new URL(`data/${path}`, BASE).href;
export const apiUrl = (path: string) => new URL(`api/${path}`, BASE).href;

export class ApiError extends Error {
  constructor(message: string, readonly status = 0) { super(message); }
}

export async function getJson<T>(path: string): Promise<T> {
  const r = await fetch(dataUrl(path), { cache: "no-cache" });
  if (!r.ok) throw new ApiError(`${path} is not there (${r.status})`, r.status);
  // a static host with a catch-all rule answers with index.html: treat that as missing, not as data
  if ((r.headers.get("content-type") ?? "").includes("text/html")) throw new ApiError(`${path} is not there`, 404);
  return r.json() as Promise<T>;
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  let r: Response;
  try {
    r = await fetch(apiUrl(path), { method, headers: body === undefined ? {} : { "content-type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw new ApiError("The studio cannot reach its server. Check that it is still running.");
  }
  if (!r.ok) {
    let why = `The server answered ${r.status}.`;
    try { const j = await r.json(); why = typeof j?.error === "string" ? j.error : typeof j?.detail === "string" ? j.detail : Array.isArray(j?.detail) ? `The server did not accept this: ${j.detail.map((d: { msg?: string }) => d.msg).filter(Boolean).join("; ")}` : why; } catch { /* no JSON body */ }
    throw new ApiError(why, r.status);
  }
  const text = await r.text();
  return (text ? JSON.parse(text) : null) as T;
}

const q = encodeURIComponent;
export interface Health { agent: boolean; version: string; agent_note?: string }
export const files = {
  index: () => getJson<DesignInfo[]>("index.json"),
  manifest: (d: string, v: string) => getJson<Manifest>(`${q(d)}/${q(v)}/manifest.json`),
  threads: (d: string) => getJson<Thread[]>(`${q(d)}/threads.json`),
  study: (d: string, id: string) => getJson<Study>(`${q(d)}/studies/${q(id)}.json`),
  /** the rounds of the agent's work on an open design, and how far that work is; neither is there before the first round */
  attempts: (d: string) => getJson<Attempt[]>(`${q(d)}/attempts.json`),
  effort: (d: string) => getJson<Effort>(`${q(d)}/effort.json`),
};
export const api = {
  async health(): Promise<Health | null> {
    try {
      const r = await fetch(apiUrl("health"), { cache: "no-store", signal: AbortSignal.timeout(4000) });
      if (!r.ok || !(r.headers.get("content-type") ?? "").includes("json")) return null;
      const h = await r.json();
      return typeof h?.agent === "boolean" ? h : null;
    } catch { return null; }
  },
  /** current locks; a manifest only knows the locks of its own build */
  locks: async (d: string) => (await call<{ locks?: Lock[] }>("GET", `designs/${q(d)}`)).locks,
  /** anything at all, unless a recipe is named: "joint" goes the fixed way of a robot joint */
  newDesign: (brief: string, recipe?: string) => call<{ design: string; job: string }>("POST", "designs", recipe ? { brief, recipe } : { brief }),
  /** back to work: the agent goes on until every check passes or its time is up */
  push: (d: string, text: string) => call<{ design: string; job: string }>("POST", `designs/${q(d)}/push`, { text }),
  ask: (d: string, body: { text: string; thread?: string; entity?: string; variant?: string }) => call<{ job: string; thread?: string }>("POST", `designs/${q(d)}/ask`, body),
  addThread: (d: string, body: { entity: string; anchor: Anchor; variant: string; text: string }) => call<Thread>("POST", `designs/${q(d)}/threads`, body),
  reply: (d: string, id: string, text: string) => call<Thread | null>("POST", `designs/${q(d)}/threads/${q(id)}/messages`, { text }),
  setThread: (d: string, id: string, status: Thread["status"]) => call<Thread | null>("PATCH", `designs/${q(d)}/threads/${q(id)}`, { status }),
  accept: (d: string, v: string) => call<unknown>("POST", `designs/${q(d)}/variants/${q(v)}/accept`),
  reject: (d: string, v: string) => call<unknown>("POST", `designs/${q(d)}/variants/${q(v)}/reject`),
  build: (d: string, changes: Record<string, unknown>) => call<{ job: string; variant: string }>("POST", `designs/${q(d)}/build`, { changes }),
  lock: (d: string, target: string, value: unknown, reason: string) => call<unknown>("POST", `designs/${q(d)}/locks`, { target, value, reason }),
  unlock: (d: string, target: string) => call<unknown>("DELETE", `designs/${q(d)}/locks/${q(target)}`),
  jobs: () => call<{ id: string; kind: string; design: string; variant: string; state: string; started: string }[]>("GET", "jobs"),
  events(on: (e: KnEvent) => void, onState: (up: boolean) => void): () => void {
    const es = new EventSource(apiUrl("events"));
    es.onopen = () => onState(true);
    es.onerror = () => onState(false);
    const take = (m: MessageEvent) => {
      try {
        const e = JSON.parse(m.data);
        if (!e.type && m.type !== "message") e.type = m.type;
        if (e.type) on(e as KnEvent);
      } catch { /* keep-alive or malformed line */ }
    };
    es.onmessage = take;
    for (const t of ["stage", "log", "agent", "thread", "variant", "study", "job", "attempt", "effort"]) es.addEventListener(t, take);
    return () => es.close();
  },
};
