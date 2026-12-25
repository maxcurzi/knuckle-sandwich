/** Small shared marks: status, confidence, margin, rich text, links to elements. */
import { Fragment, type ReactNode } from "react";
import { beyond, CONFIDENCE_LABEL, STATUS_LABEL, type Check, type Confidence, type Status } from "../data/types";
import { num, pct, withUnit } from "../data/format";
import { hoverEntity, useEntity } from "./entity";

const PATH: Record<Status, string> = {
  pass: "M2.5 7.5 5.5 10.5 11.5 3.5", fail: "M3 3 11 11M11 3 3 11", warn: "M7 1.2V8.2M7 10.4V13", unknown: "M4.2 5C4.2 2.900 5.300 2.200 7 2.200S9.800 3 9.800 4.800C9.800 6.700 7 6.700 7 9M7 10.600V13",
};
export function StatusIcon({ status, size = 14 }: { status: Status; size?: number }) {
  return <svg viewBox="0 0 14 14" width={size} height={size} aria-hidden="true"><path d={PATH[status]} fill="none" stroke="currentColor" strokeWidth={status === "warn" ? 2.8 : 2.4} strokeLinecap={status === "warn" || status === "unknown" ? "butt" : "square"} /></svg>;
}
/** Square mark plus word. The word can be replaced ("2 fail") but not removed for sighted readers unless `bare`. */
export function StatusMark({ status, label, bare }: { status: Status; label?: ReactNode; bare?: boolean }) {
  return (
    <span className={`k-stat ${status}`} role={bare ? "img" : undefined} aria-label={bare ? STATUS_LABEL[status] : undefined} title={bare ? STATUS_LABEL[status] : undefined}>
      <i><StatusIcon status={status} size={12} /></i>
      {!bare && (label ?? STATUS_LABEL[status])}
    </span>
  );
}

const CONF: Record<Confidence, ReactNode> = {
  datasheet: <path d="M1 1h9v9H1z" fill="currentColor" />,
  measured: <path d="M5.5 0 11 5.5 5.5 11 0 5.5z" fill="currentColor" />,
  vendor: <path d="M5.5 1 11 10H0z" fill="currentColor" />,
  calculated: <path d="M0 3h11M0 8h11" stroke="currentColor" strokeWidth="2" />,
  estimate: <path d="M.5 7C2 3 4 3 5.5 5.5S9 8 10.500 4" fill="none" stroke="currentColor" strokeWidth="2.200" />,
  unknown: <path d="M1 1h9v9H1z" fill="none" stroke="currentColor" strokeWidth="1.5" strokeDasharray="2 1.600" />,
};
/** A figure from the parts library that is "measured" was measured by somebody else, on their part. Nothing here has run on our own hardware, so the word alone would mislead. */
export const byOthers = (confidence: Confidence | null | undefined, source?: string | null) => confidence === "measured" && /library\//.test(source ?? "");
/** Where a number comes from. Estimates and unknowns are set in stronger type on purpose. Pass the source, so a measurement says whose it is. */
export function ConfidenceMark({ confidence, source, bare }: { confidence: Confidence | null | undefined; source?: string | null; bare?: boolean }) {
  if (!confidence) return null;
  const label = byOthers(confidence, source) ? "measured by others" : CONFIDENCE_LABEL[confidence];
  return (
    <span className={`k-conf ${confidence}`} title={bare ? label : undefined} role={bare ? "img" : undefined} aria-label={bare ? label : undefined}>
      <svg viewBox="0 0 11 11" aria-hidden="true">{CONF[confidence]}</svg>{!bare && label}
    </span>
  );
}

/** The limit with its direction. A bare "limit 9.6" does not say which side is safe, so nothing in the studio writes that. */
export const limitText = (c: Pick<Check, "limit" | "sense" | "unit">): string => (c.limit == null || c.sense === "info" ? "" : `${c.sense === "min" ? "at least" : "at most"} ${withUnit(c.limit, c.unit)}`);

type Judged = Pick<Check, "value" | "limit" | "sense" | "unit" | "margin">;
/** Room before the limit. Shares of the limit, except for temperatures: 144 °C is not "79% more" than 80 °C, it is 64 °C more. `over` is true on the wrong side of the limit. */
export function room(c: Judged): { text: string; over: boolean } | null {
  if (c.value == null || c.limit == null || c.sense === "info") return c.margin == null ? null : { text: pct(Math.abs(c.margin)), over: c.margin < 0 };
  const over = beyond(c), d = Math.abs(c.limit - c.value);
  if (/^(C|degC)$/.test(c.unit)) return { text: withUnit(d >= 1 ? Math.round(d) : d, c.unit), over };
  const share = c.limit ? d / Math.abs(c.limit) : c.margin == null ? null : Math.abs(c.margin);
  return share == null ? { text: `${num(d)} ${c.unit}`.trim(), over } : { text: share > 9.995 ? "more than 10 times" : pct(share), over };
}
/** The same in words that cannot be misread: "64 °C over the limit", "12% to spare", "8% short". */
export function roomText(c: Judged): string {
  const r = room(c);
  return !r ? "no limit set" : r.over ? `${r.text} ${c.sense === "min" ? "short" : "over the limit"}` : `${r.text} to spare`;
}

const HOW = /\s*How it was worked out:\s*/;
/** The pipeline writes two things into one text: what it means for you, and how it was worked out. They are read by different people. */
export function explain(method: string): { plain: string; how: string } {
  const [a, ...b] = method.split(HOW);
  return b.length ? { plain: a.trim(), how: b.join(" ").trim() } : { plain: "", how: a.trim() };
}
/** What a check asks of you, in one or two plain sentences. */
export const Plain = ({ c }: { c: Pick<Check, "method"> }) => { const { plain, how } = explain(c.method); return <>{inline(plain || how)}</>; };
/** What a check means, in plain words, with the working one press away. A check that passes needs no words; its working is all there is. */
export function Explain({ c }: { c: Pick<Check, "method" | "status" | "confidence" | "evidence"> }) {
  const { plain, how } = explain(c.method), open = !plain && c.status !== "pass";
  return (
    <>
      {(plain || open) && <span className="ex-plain">{inline(plain || how)}</span>}
      {!open && how && <details className="ex-how"><summary>How it was worked out</summary>{inline(how)}</details>}
      {" "}<ConfidenceMark confidence={c.confidence} source={c.evidence} />
    </>
  );
}

const ID = /\b(?:req|param|part|module|net|wire|pin|block|signal|plot|check|step):[A-Za-z0-9_][\w.\-]*\w|\b(?:req|param|part|module|net|wire|pin|block|signal|plot|check|step):\w/;
/** Link to an element by id; shows its plain title. */
export function EntityLink({ id, children }: { id: string; children?: ReactNode }) {
  const e = useEntity(id);
  return <button type="button" className="k-link" title={id} onClick={(ev) => { ev.stopPropagation(); e.select(); }} onMouseEnter={() => hoverEntity(id)} onMouseLeave={() => hoverEntity(null)}>{children ?? (e.entity ? e.title : id)}</button>;
}

function inline(s: string, k = 0): ReactNode[] {
  const re = new RegExp(`(\`[^\`]+\`)|(\\*\\*[^*]+\\*\\*)|(\\*[^*\\s][^*]*\\*)|(\\[[^\\]]+\\]\\([^)\\s]+\\))|(${ID.source})`, "g");
  const out: ReactNode[] = [];
  let at = 0;
  for (const m of s.matchAll(re)) {
    if (m.index > at) out.push(s.slice(at, m.index));
    const t = m[0], key = `${k}-${m.index}`;
    if (m[1]) {
      const c = t.slice(1, -1);
      out.push(new RegExp(`^(?:${ID.source})$`).test(c) ? <EntityLink key={key} id={c} /> : <code key={key}>{c}</code>);
    } else if (m[2]) out.push(<b key={key}>{inline(t.slice(2, -2), k + 1)}</b>);
    else if (m[3]) out.push(<em key={key}>{inline(t.slice(1, -1), k + 1)}</em>);
    else if (m[4]) {
      const [, label, href] = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(t)!;
      out.push(ID.test(href) ? <EntityLink key={key} id={href}>{label}</EntityLink>
        : /^https?:\/\//.test(href) ? <a key={key} className="k-link" href={href} target="_blank" rel="noreferrer noopener">{label}</a> : label);
    } else out.push(<EntityLink key={key} id={t} />);
    at = m.index + t.length;
  }
  if (at < s.length) out.push(s.slice(at));
  return out;
}
/** A small, safe subset of Markdown: paragraphs, lists, bold, italics, code, web links. Entity ids turn into links by themselves. */
export function RichText({ text }: { text: string }) {
  const blocks: ReactNode[] = [];
  const chunks = text.replace(/\r/g, "").split(/(```[\s\S]*?(?:```|$))/);
  chunks.forEach((c, i) => {
    if (c.startsWith("```")) { blocks.push(<pre key={i}><code>{c.replace(/^```[^\n]*\n?/, "").replace(/```$/, "").trimEnd()}</code></pre>); return; }
    c.split(/\n{2,}/).forEach((para, j) => {
      const lines = para.split("\n").filter((l) => l.trim());
      if (!lines.length) return;
      let run: { kind: "ul" | "ol" | "p"; items: string[] } | null = null;
      const flush = () => {
        if (!run) return;
        const key = `${i}-${j}-${blocks.length}`, r = run;
        blocks.push(r.kind === "p" ? <p key={key}>{inline(r.items.join(" "))}</p>
          : r.kind === "ul" ? <ul key={key}>{r.items.map((x, n) => <li key={n}>{inline(x)}</li>)}</ul>
          : <ol key={key}>{r.items.map((x, n) => <li key={n}>{inline(x)}</li>)}</ol>);
        run = null;
      };
      for (const l of lines) {
        const ul = /^\s*[-*•]\s+(.*)/.exec(l), ol = /^\s*\d+[.)]\s+(.*)/.exec(l), h = /^#{1,4}\s+(.*)/.exec(l);
        const kind = ul ? "ul" : ol ? "ol" : "p";
        const body = ul?.[1] ?? ol?.[1] ?? (h ? `**${h[1]}**` : l.trim());
        if (run && (run as { kind: string }).kind !== kind) flush();
        if (!run) run = { kind, items: [] };
        run.items.push(body);
        if (h) flush();
      }
      flush();
    });
  });
  return <div className="msg-text">{blocks.map((b, i) => <Fragment key={i}>{b}</Fragment>)}</div>;
}
