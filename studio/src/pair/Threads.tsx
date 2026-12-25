/** Conversation: threads, their messages, and the composer. Explanations, studies, proposals and flags each get their own form. */
import { useId, useState } from "react";
import { api } from "../data/api";
import { clock, duration, plural, value, withUnit } from "../data/format";
import { go } from "../data/route";
import { act, loadThreads, NO_ANCHOR, READ_ONLY, startJob, useDesign, useManifest, useMode, useStore, useStudy, useTalk } from "../data/store";
import { KIND } from "../data/layers";
import type { Anchor, Message, Study, Thread } from "../data/types";
import { StudyPlot } from "../charts/StudyPlot";
import { checkChanges, metricChanges, MetricsTable } from "./BeforeAfter";
import { RichText, StatusMark } from "./bits";
import { Plate } from "../skins/Plate";
import { select, useEntity } from "./entity";

const SAYS: Record<Message["kind"], string> = { comment: "", explain: "Explains", study: "Ran a study", proposal: "Proposes a change", flag: "Wants you to check" };

function StudyCard({ id }: { id: string }) {
  const s = useStudy(id);
  if (!s) return <p className="k-note">Loading the study…</p>;
  if (s === "missing") return <p className="k-note">The study file “{id}” is not in this data set.</p>;
  return <StudyView study={s} />;
}
/** A sweep as question, chart, table and conclusion. Also usable on its own inside a view. */
export function StudyView({ study: s }: { study: Study }) {
  return (
    <div className="study">
      <p className="study-q">{s.question || s.title}</p>
      <StudyPlot study={s} />
      <div className="k-scroll"><table className="k-table">
        <thead><tr>{s.columns.map((c) => <th key={c.key} className={typeof s.rows[0]?.[c.key] === "number" ? "n" : undefined}>{c.label}</th>)}</tr></thead>
        <tbody>{s.rows.map((r, i) => (
          <tr key={i} className={i === s.best ? "study-best" : undefined}>
            {s.columns.map((c) => <td key={c.key} className={typeof r[c.key] === "number" ? "n" : undefined}>{typeof r[c.key] === "number" ? withUnit(r[c.key], c.unit) : value(r[c.key])}</td>)}
          </tr>
        ))}</tbody>
      </table></div>
      {s.note && <p className="k-note">{s.note}</p>}
      {(s.evaluated != null || s.seconds != null) && <p className="k-note">{[s.evaluated != null && plural(s.evaluated, "design") + " worked out", s.seconds != null && `in ${duration(s.seconds)}`].filter(Boolean).join(" ")}.</p>}
    </div>
  );
}

function ProposalCard({ variant }: { variant: string }) {
  const { info, head, variantId } = useDesign();
  const v = info?.variants.find((x) => x.id === variant);
  const b = useManifest(variant);
  const a = useManifest(v?.parent || head);
  const mode = useMode();
  if (!v) return <p className="k-note">Variant “{variant}” is not in this data set yet.</p>;
  if (!a || !b) return <p className="k-note">Loading the comparison…</p>;
  const turned = checkChanges(a, b).filter((c) => c.turned && c.b);
  const moved = metricChanges(a, b).filter((c) => c.verdict !== "flat").length;
  const settled = ["accepted", "rejected", "previous"].includes(v.status) || v.id === head;
  return (
    <Plate role="card" className="prop" seed={v.id}>
      <div className="prop-head"><b>{v.title}</b><span className="k-id">{v.id}</span></div>
      {turned.length > 0 && <ul style={{ display: "grid", gap: 6 }}>{turned.map((c) => <li key={c.id} style={{ display: "flex", gap: 8, alignItems: "center", fontSize: 13.5 }}><StatusMark status={c.b!.status} bare /><span>{c.b!.title}: {withUnit(c.a?.value, c.b!.unit)} to <b>{withUnit(c.b!.value, c.b!.unit)}</b></span></li>)}</ul>}
      {moved > 0 && <MetricsTable a={a} b={b} aName={a.variant} bName={b.variant} changedOnly />}
      <div className="acts">
        <button className="k-btn small solid" onClick={() => go({ variant: v.id, vs: v.parent || head })}>Compare side by side</button>
        {variantId !== v.id && <button className="k-btn small" onClick={() => go({ variant: v.id, vs: undefined })}>Look at it</button>}
      </div>
      {!settled && <VariantActions variant={v.id} disabled={mode !== "live"} small />}
      {settled && <p className="k-note">{v.id === head ? "This is the current design." : v.status === "accepted" ? "You accepted this." : v.status === "previous" ? "This was the current design once." : "You rejected this."}</p>}
    </Plate>
  );
}
/** Accept and reject. Only the engineer decides, so these exist nowhere else. */
export function VariantActions({ variant, disabled, small }: { variant: string; disabled?: boolean; small?: boolean }) {
  const { design } = useDesign();
  const [busy, setBusy] = useState("");
  const run = async (what: "accept" | "reject") => {
    setBusy(what);
    await act(() => api[what](design, variant), what === "accept" ? "Accepted. This is now the current design." : "Rejected. The current design stays as it is.");
    setBusy("");
  };
  const cls = small ? "small" : "";
  return (
    <div className="acts">
      <button className={`k-btn pink ${cls}`} disabled={disabled || !!busy} title={disabled ? READ_ONLY : undefined} onClick={() => run("accept")}>{busy === "accept" ? "Accepting…" : "Accept this change"}</button>
      <button className={`k-btn ${cls}`} disabled={disabled || !!busy} title={disabled ? READ_ONLY : undefined} onClick={() => run("reject")}>{busy === "reject" ? "Rejecting…" : "Reject"}</button>
      {disabled && <span className="k-note">{READ_ONLY}</span>}
    </div>
  );
}

/** What you say is a pink note. What Knuckle says stays plain and level on the sheet, because it has numbers in it. */
function MessageView({ m }: { m: Message }) {
  const mine = m.author === "engineer", flag = m.kind === "flag";
  const body = <>
    <div className="msg-by">{flag && <StatusMark status="unknown" bare />}<span>{mine ? "You" : "Knuckle"}</span>{!mine && SAYS[m.kind] && <span className={flag ? "msg-kind" : undefined}>{SAYS[m.kind]}</span>}<time dateTime={m.ts}>{clock(m.ts)}</time></div>
    <RichText text={m.text} />
    {m.kind === "study" && m.ref && <StudyCard id={m.ref} />}
    {m.kind === "proposal" && m.ref && <ProposalCard variant={m.ref} />}
  </>;
  if (mine || flag) return <Plate role={mine ? "talk" : "card"} className={`msg ${m.author} ${m.kind}`} seed={m.ts} hold={false}>{body}</Plate>;
  return <div className={`msg ${m.author} ${m.kind}`}>{body}</div>;
}

const spot = (t: Thread) => t.anchor.point ? "One point on the part" : t.anchor.plot ? "One point on the plot" : "";
export function ThreadView({ thread: t, showEntity }: { thread: Thread; showEntity?: boolean }) {
  const { design } = useDesign();
  const mode = useTalk();
  const e = useEntity(t.entity);
  const [open, setOpen] = useState(false);
  const draft = useStore((s) => (t.status === "working" ? s.drafts[t.id] : undefined));
  const resolve = (status: Thread["status"]) => act(() => api.setThread(design, t.id, status)).then(() => loadThreads(design));
  return (
    <section className="thread" aria-label={`Thread about ${e.title}`}>
      <div className="thread-head">
        {showEntity ? <button className="where" onClick={() => select(t.entity, t.anchor)}>{e.title}</button> : <span>{spot(t) || "Whole element"}</span>}
        <span>{t.status === "resolved" ? "Settled" : t.status === "answered" ? "Answered" : t.status === "working" ? "" : "Open"}</span>
      </div>
      {t.messages.map((m, i) => <MessageView key={i} m={m} />)}
      {draft?.text.trim() && <div className="msg knuckle"><div className="msg-by"><span>Knuckle</span><span>writing</span></div><RichText text={draft.text} /></div>}
      {t.status === "working" && <div className="working" role="status">{draft?.doing || "Knuckle is working on it"}</div>}
      {open
        ? <Composer placeholder="Write back" submit="Send" autoFocus onCancel={() => setOpen(false)} onSend={async (text) => { const r = await act(() => api.reply(design, t.id, text)); void loadThreads(design); if (r !== undefined) setOpen(false); return r !== undefined; }} />
        : mode === "live" && (
          <div style={{ display: "flex", gap: 8 }}>
            <button className="k-btn small" onClick={() => setOpen(true)}>Write back</button>
            {t.status === "resolved" ? <button className="k-btn small" onClick={() => resolve("open")}>Open again</button> : <button className="k-btn small" onClick={() => resolve("resolved")}>Settle</button>}
          </div>
        )}
    </section>
  );
}

interface ComposerProps { placeholder: string; submit: string; note?: string; autoFocus?: boolean; onSend: (text: string) => Promise<boolean>; onCancel?: () => void }
export function Composer({ placeholder, submit, note, autoFocus, onSend, onCancel }: ComposerProps) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const mode = useTalk();
  const id = useId();
  const off = mode !== "live";
  const send = async () => {
    if (!text.trim() || busy) return;
    setBusy(true);
    if (await onSend(text.trim())) setText("");
    setBusy(false);
  };
  return (
    <form className="composer" onSubmit={(e) => { e.preventDefault(); void send(); }}>
      <label htmlFor={id} className="sr-only">{placeholder}</label>
      <textarea id={id} value={text} disabled={off} autoFocus={autoFocus} placeholder={off && mode === "read-only" ? "Read-only copy" : placeholder} onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); void send(); } if (e.key === "Escape") onCancel?.(); }} />
      <div className="composer-foot">
        <span className="k-note">{mode === "read-only" ? READ_ONLY : [note, KIND.readOnly.always].filter(Boolean).join(". ") || "Ctrl + Enter sends"}</span>
        {onCancel && <button type="button" className="k-btn small" onClick={onCancel}>Cancel</button>}
        <button className="k-btn small solid" disabled={off || busy || !text.trim()}>{busy ? "Sending…" : submit}</button>
      </div>
    </form>
  );
}

/** Start a thread on an element. The exact spot comes from the current selection. */
export function NewThread({ entity, anchor }: { entity: string; anchor: Anchor }) {
  const { design, variantId } = useDesign();
  const e = useEntity(entity);
  return (
    <Composer
      placeholder={`Ask or say something about ${e.kind === "Check" ? "this check" : e.title.toLowerCase()}`} submit="Comment"
      note={anchor.point ? "Pinned to the exact point you clicked" : anchor.plot ? "Pinned to the point you clicked on the plot" : undefined}
      onSend={(text) => comment(design, variantId, entity, anchor, text)}
    />
  );
}
async function comment(design: string, variant: string, entity: string, anchor: Anchor, text: string) {
  const t = await act(() => api.addThread(design, { entity, anchor, variant, text }));
  if (t && typeof t === "object") useStore.setState((s) => ({ threads: { ...s.threads, [design]: [...(s.threads[design] ?? []).filter((x) => x.id !== t.id), t] }, anchor: NO_ANCHOR }));
  void loadThreads(design);
  return t !== undefined;
}
/** Talk without a thread (the prompt bar uses this): the agent answers, and where there is none for this kind of design the words are kept as a comment. */
export async function askAgent(design: string, text: string, entity: string | undefined, variant: string) {
  if (KIND.readOnly.always) {
    const ok = await comment(design, variant, entity ?? `design:${design}`, entity ? useStore.getState().anchor : NO_ANCHOR, text);
    if (ok) useStore.setState({ panel: "talk" });
    return ok;
  }
  const r = await act(() => api.ask(design, { text, entity, variant }));
  if (r?.job) { startJob(r.job, text, design, variant); useStore.setState({ panel: "talk" }); void loadThreads(design); }
  return r !== undefined;
}
