/** The bottom edge: what the pipeline is doing, and the prompt that is always at hand. */
import { useEffect, useRef, useState } from "react";
import { api } from "../data/api";
import { duration, plural } from "../data/format";
import { go } from "../data/route";
import { act, loadIndex, startJob, useDesign, useRounds, useStore, useTalk, type Job, type StageRun } from "../data/store";
import type { Manifest } from "../data/types";
import { useEntity, useSelected } from "../pair/entity";
import { askAgent } from "../pair/Threads";
import { NOT_REAL_YET } from "../data/facts";
import { KIND } from "../data/layers";
import { RoundsBar, useDoing } from "./Rounds";
import { rank, stepName, useClock } from "./steps";

function runsOf(m: Manifest): StageRun[] {
  return m.stages.map((s) => ({ stage: s.name, state: !s.ok ? (s.key ? "failed" : "skipped") : s.cached ? "cached" : "done", seconds: s.seconds, error: s.error }));
}

export function BuildStrip() {
  const { manifest } = useDesign();
  const job = useStore((s) => (s.lastJob ? s.jobs[s.lastJob] : null));
  const mode = useTalk(), linkUp = useStore((s) => s.linkUp), rounds = useRounds(), doing = useDoing();
  const [open, setOpen] = useState(false);
  const live = job && (job.state === "running" || (job.endedAt && Date.now() - job.endedAt < 60_000));
  useClock(job?.state === "running");
  const runs = [...(live && job.stages.length ? job.stages : manifest ? runsOf(manifest) : [])].sort((a, b) => rank(a.stage) - rank(b.stage));
  const fresh = runs.filter((r) => r.state === "done"), kept = runs.filter((r) => r.state === "cached").length, bad = runs.filter((r) => r.state === "failed");
  const sec = fresh.reduce((a, r) => a + (r.seconds ?? 0), 0);
  const now = runs.filter((r) => r.state === "running");
  const say = live && job.state === "running"
    ? `${rounds.busy && rounds.job === job && (rounds.list.length > 0 || rounds.effort) ? doing : now.length ? now.map((r) => stepName(r.stage)).join(", ") : job.what.slice(0, 60)}, ${duration((Date.now() - job.startedAt) / 1000)}`
    : bad.length ? `${plural(bad.length, "step")} failed` : fresh.length ? `Built in ${duration(sec)} of work${kept ? `, ${plural(kept, "step")} reused` : ""}` : kept ? "Nothing had to be rebuilt" : KIND.noSteps;
  return (
    <div className={`strip ${open ? "open" : ""}`}>
      <button className="strip-bar" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="strip-say" data-live={live && job.state === "running" ? true : undefined}>{say}</span>
        <span className="strip-steps" aria-hidden="true">{runs.map((r) => {
          const t = r.state === "running" && r.startedAt ? (Date.now() - r.startedAt) / 1000 : r.seconds ?? 0;
          return <span key={r.stage} className={`stp ${r.state}`} style={{ flexGrow: 1 + Math.log2(1 + t) }} title={`${stepName(r.stage)}: ${r.state === "cached" ? "reused" : r.state}, ${duration(t)}`}><em>{stepName(r.stage)}</em></span>;
        })}</span>
        <span className="strip-real">{NOT_REAL_YET}</span>
        <span className="strip-link">{mode === "live" ? (linkUp ? "Live" : "Reconnecting") : mode === "checking" ? "" : "Read-only"}</span>
      </button>
      {open && (
        <div className="strip-more k-scrollbar">
          {rounds.list.length > 0 && <div><p className="k-note">How far every round was from passing. Lower is closer.</p><RoundsBar list={rounds.list} busy={rounds.busy} most={40} /></div>}
          <table className="k-table"><thead><tr><th>Step</th><th>Result</th><th className="n">Time</th></tr></thead>
            <tbody>{runs.map((r) => <tr key={r.stage}><td><b>{stepName(r.stage)}</b></td><td>{r.state === "cached" ? "Reused, nothing it depends on changed" : r.state === "done" ? "Worked out again" : r.state === "running" ? "Running" : r.state === "skipped" ? `Skipped${r.error ? `, ${r.error}` : ""}` : <span className="failed">{r.error || "Failed"}</span>}</td><td className="n">{r.seconds != null ? duration(r.seconds) : ""}</td></tr>)}</tbody></table>
          {job && job.lines.length > 0 && <JobLog job={job} />}
        </div>
      )}
    </div>
  );
}
function JobLog({ job }: { job: Job }) {
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollTo(0, 1e6); }, [job.lines.length]);
  return <div className="joblog k-scrollbar" ref={end} role="log">{job.lines.map((l, i) => <p key={i}><b>{l.from === "knuckle" ? "Knuckle" : stepName(l.from)}</b> {l.text}</p>)}</div>;
}

const ANYTHING = "Describe anything you want to build: what it has to do, how big, how strong, what it may cost";
export function PromptBar() {
  const { design, variantId } = useDesign();
  const mode = useTalk(), health = useStore((s) => s.health), kept = !!KIND.readOnly.always;
  const sel = useSelected();
  const e = useEntity(sel ?? "");
  // "New" is always there. On a joint it orders another joint, the fixed way that joints are made, unless somebody takes that away; everywhere else it is any design at all
  const what = useStore((s) => s.prompt), setWhat = (prompt: "talk" | "new") => useStore.setState({ prompt }), empty = useStore((s) => !s.index?.length), [asKind, setAsKind] = useState(true), recipe = asKind && !empty ? KIND.recipe : undefined;
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [about, setAbout] = useState(true);
  const box = useRef<HTMLTextAreaElement>(null);
  const off = mode !== "live" || ((what === "new" || !kept) && health != null && !health.agent);
  const hint = mode === "read-only" ? KIND.readOnly.say : mode === "live" && off ? health?.agent_note || "The server runs without an agent, so nobody would answer here." : what === "new" ? (recipe && KIND.order) || ANYTHING : kept ? `Say something about ${sel && about ? e.title.toLowerCase() : `the ${KIND.noun}`}` : sel && about ? `Ask about ${e.title.toLowerCase()}, or ask for a change` : "Ask for a change, a study or an explanation";
  useEffect(() => { setAbout(true); }, [sel]);
  useEffect(() => { setAsKind(true); }, [design]);
  useEffect(() => { if (what === "new") box.current?.focus(); }, [what]);
  useEffect(() => {
    const f = (ev: KeyboardEvent) => { if (ev.key === "/" && !(ev.target as Element).closest("input,textarea,select,[contenteditable]")) { ev.preventDefault(); box.current?.focus(); } };
    addEventListener("keydown", f);
    return () => removeEventListener("keydown", f);
  }, []);
  useEffect(() => {
    const b = box.current;
    if (!b) return;
    // a disabled or empty box still has to show its whole hint
    const size = () => { b.style.height = "0"; const t = b.value; if (!t) b.value = b.placeholder; b.style.height = `${Math.min(140, b.scrollHeight)}px`; if (!t) b.value = ""; };
    size();
    let w = b.clientWidth;
    const ro = new ResizeObserver(() => { if (b.clientWidth !== w) { w = b.clientWidth; size(); } });
    ro.observe(b);
    void document.fonts.ready.then(size);
    return () => ro.disconnect();
  }, [text, what, hint]);
  const send = async () => {
    const t = text.trim();
    if (!t || busy) return;
    setBusy(true);
    let ok = false;
    if (what === "talk") ok = await askAgent(design, t, about && sel ? sel : undefined, variantId);
    else {
      const r = await act(() => api.newDesign(t, recipe));
      if (r) { ok = true; if (r.job) startJob(r.job, t, r.design); await loadIndex(); go({ design: r.design, variant: undefined, view: "overview", sel: undefined, vs: undefined }); setWhat("talk"); }
    }
    if (ok) setText("");
    setBusy(false);
  };
  return (
    <form className="prompt" data-shut={mode === "live" || KIND.readOnly.phone ? undefined : ""} onSubmit={(ev) => { ev.preventDefault(); void send(); }}>
      <i className="prompt-paper" aria-hidden="true" />
      <div className="prompt-mode" role="group" aria-label="What to do">
        <button type="button" aria-pressed={what === "talk"} onClick={() => { setWhat("talk"); box.current?.focus(); }}>Talk</button>
        <button type="button" aria-pressed={what === "new"} onClick={() => { setWhat("new"); box.current?.focus(); }}>New {recipe ? KIND.noun : "design"}</button>
      </div>
      <div className="prompt-box">
        {what === "talk" && sel && about && <span className="prompt-about">{e.title}<button type="button" aria-label="Ask about the whole thing instead" onClick={() => setAbout(false)}>×</button></span>}
        {what === "new" && recipe && <span className="prompt-about">A robot joint<button type="button" aria-label="Design something else instead of a joint" onClick={() => { setAsKind(false); box.current?.focus(); }}>×</button></span>}
        <textarea ref={box} rows={1} value={text} disabled={off} aria-label={what === "new" ? `Describe the new ${recipe ? KIND.noun : "design"}` : kept ? `Comment on the ${KIND.noun}` : "Talk to Knuckle"} placeholder={hint}
          onChange={(ev) => setText(ev.target.value)} onKeyDown={(ev) => { if (ev.key === "Enter" && !ev.shiftKey && !ev.nativeEvent.isComposing) { ev.preventDefault(); void send(); } if (ev.key === "Escape") ev.currentTarget.blur(); }} />
      </div>
      <button className="prompt-go" disabled={off || busy || !text.trim()}>{busy ? "Sending" : what === "new" ? "Design it" : "Send"}</button>
    </form>
  );
}
