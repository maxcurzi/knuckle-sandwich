/** The design program itself: its files with line numbers and light colours. Whatever it names is a link to the thing it makes. */
import { memo, useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { calm, entityIndex, fileUrl, plural, select, TalkMark, useDesign, useEntity, useSelected, type Manifest } from "../../kit";
import { Files } from "../_open/Files";
import { isText, read, type Bit, type Named } from "./code";
import "../_open/open.css";
import "./pg.css";

function useTexts(m: Manifest | undefined, paths: string[]) {
  const [got, set] = useState<Record<string, string>>({}), key = `${m?.design}/${m?.variant}/${paths.join()}`, last = useRef("");
  useEffect(() => {
    if (!m) return; let gone = false; if (last.current !== key) { last.current = key; set({}); }
    for (const p of paths) fetch(fileUrl(m, p)).then(async (r) => { if (!r.ok || (r.headers.get("content-type") ?? "").includes("text/html")) throw 0; return r.text(); }).catch(() => "\u0000").then((t) => { if (!gone) set((o) => ({ ...o, [p]: t })); });
    return () => { gone = true; };
  }, [key]);
  return got;
}
const short = (p: string) => p.replace(/^program\//, "");

export default function View() {
  const { manifest: m } = useDesign(), sel = useSelected();
  const { files, other } = useMemo(() => {
    const all = [...new Set(Object.values(m?.files ?? {}))], prog = all.filter((f) => f.startsWith("program/") && isText(f)), rank = (f: string) => (f === "program/design.py" ? 0 : f.split("/").length);
    const own = (m?.entities ?? []).filter((e) => e.id.startsWith("file:")).map((e) => e.id.slice(5)).filter((f) => all.includes(f) && !f.startsWith("program/"));
    return { files: [...prog.sort((a, b) => rank(a) - rank(b) || a.localeCompare(b)), ...own.filter(isText)], other: own.filter((f) => !isText(f)) };
  }, [m]);
  const texts = useTexts(m, files), [pick, setPick] = useState(""), file = files.includes(pick) ? pick : files[0];
  const [wrap, setWrap] = useState(() => matchMedia("(max-width: 700px)").matches), [said, say] = useState("");
  const ix = m ? entityIndex(m) : undefined, talk = useEntity(`file:${file ?? ""}`), box = useRef<HTMLDivElement>(null);
  const cut = useMemo(() => Object.fromEntries(files.filter((f) => texts[f] != null && texts[f] !== "\u0000").map((f) => [f, read(texts[f].replace(/\r/g, "").replace(/\n+$/, ""), f, (id) => !!ix && (ix.byId.has(id) || ix.checkById.has(id)))])), [texts, files, ix]);
  // opened with something selected: go to the file and the line that makes it, once
  const went = useRef(false), jump = (line: number, soft = true) => box.current?.querySelector(`[data-l="${line}"]`)?.scrollIntoView({ block: "center", behavior: soft && !calm() ? "smooth" : "auto" });
  useEffect(() => { if (went.current || !files.length || files.some((f) => texts[f] == null)) return; went.current = true; if (!sel) return; for (const f of files) { const at = cut[f]?.made.find((x) => x.id === sel); if (at) { setPick(f); requestAnimationFrame(() => requestAnimationFrame(() => jump(at.line, false))); return; } } }, [cut, texts]);
  if (!m) return null;
  if (!files.length) return <div className="page"><div className="k-empty"><b>The program is not with this build.</b><p className="k-prose">An open design is a Python program, <code>design.py</code>. A new build copies it here.</p></div></div>;
  const doc = file ? cut[file] : undefined, text = file ? texts[file] : undefined, lines = Object.entries(cut).filter(([f]) => f.startsWith("program/")).reduce((a, [, c]) => a + c.lines.length, 0), progs = files.filter((f) => f.startsWith("program/")).length;
  const name = (id: string) => ix?.byId.get(id)?.title ?? id;
  return (
    <div className="page pg">
      <p className="k-lead">This program is the design{lines > 0 && <>: {plural(lines, "line")} in {plural(progs, "file")}</>}. Every number, part and check in the studio comes out of it.</p>
      <section className="k-section">
        <div className="pg-top"><div className="k-seg" role="group" aria-label="Files">{files.map((f) => <button key={f} aria-pressed={f === file} onClick={() => setPick(f)}>{short(f)}</button>)}</div>
          <div className="pg-do"><button className="k-btn small" aria-pressed={wrap} onClick={() => setWrap(!wrap)}>Wrap lines</button>
            <button className="k-btn small" disabled={!doc} onClick={() => navigator.clipboard.writeText(text!).then(() => say("Copied"), () => say("The browser did not allow copying"))} onBlur={() => say("")}>{said || "Copy"}</button>
            <a className="k-btn small" href={fileUrl(m, file)} download={file.split("/").pop()}>Download</a>
            <button className="k-btn small" onClick={() => talk.select()}>Talk about it <TalkMark count={talk.open} /></button></div></div>
        {text === "\u0000" ? <p className="k-note">The file could not be loaded.</p> : !doc ? <p className="k-note">Loading…</p> : (
          <div className="pg-body" data-list={doc.made.length > 3 || undefined}>
            {doc.made.length > 3 && <Contents made={doc.made} name={name} sel={sel} to={jump} />}
            <div className="pg-code" ref={box} data-wrap={wrap || undefined} role="region" aria-label={`The program ${short(file)}`} tabIndex={0} style={{ "--d": String(doc.lines.length).length } as CSSProperties}>
              <Code lines={doc.lines} name={name} sel={sel && doc.made.some((x) => x.id === sel) ? sel : null} at={doc.made.find((x) => x.id === sel)?.line ?? 0} /></div>
          </div>)}
      </section>
      {other.length > 0 && <section className="k-section"><header><h2 className="k-h2">Other files of the design</h2></header><Files m={m} files={other.map((f) => [f, f])} /></section>}
    </div>
  );
}

const Code = memo(function Code({ lines, name, sel, at }: { lines: Bit[][]; name: (id: string) => string; sel: string | null; at: number }) {
  return <ol>{lines.map((l, i) => <li key={i} data-l={i + 1} data-at={at === i + 1 || undefined}><code>{l.map((b, k) => (b.id ? <button key={k} className="pg-id" data-on={b.id === sel || undefined} title={name(b.id)} onClick={() => select(b.id)}>{b.t}</button> : b.s ? <span key={k} className={`pg-${b.s}`}>{b.t}</span> : b.t))}{!l.length && "\u200b"}</code></li>)}</ol>;
}, (a, b) => a.lines === b.lines && a.sel === b.sel);

const SORTS: [string, string][] = [["req", "Asked for"], ["group", "Subsystems"], ["param", "Numbers to turn"], ["num", "Results"], ["check", "Checks"], ["part", "Parts"], ["plot", "Charts"], ["hazard", "Dangers"], ["assume", "Assumptions"], ["block", "Blocks"], ["file", "Files"]];
function Contents({ made, name, sel, to }: { made: Named[]; name: (id: string) => string; sel: string | null; to: (l: number) => void }) {
  const [wide] = useState(() => matchMedia("(min-width: 1000px)").matches);
  return (
    <details className="pg-list" open={wide || undefined}><summary>What it names <span className="k-note">{made.length}</span></summary>
      <div className="k-scrollbar">{SORTS.map(([k, w]) => { const own = made.filter((x) => x.id.startsWith(`${k}:`)); return own.length > 0 && <section key={k}><h3 className="k-note">{w}</h3><ul>{own.map((x) => <li key={x.id}><button aria-current={x.id === sel || undefined} onClick={() => to(x.line)}><span>{name(x.id)}</span><i>{x.line}</i></button></li>)}</ul></section>; })}</div></details>
  );
}
