/** What has to be made: printed, cut or by hand, with the settings that matter and the files for the machine. */
import { Commentable, EntityLink, fileUrl, hasFile, hours, num, plural, StatusMark, withUnit, type Manifest } from "../../kit";
import { Copied } from "./Copied";
import { kindOfFile } from "../_open/Files";
import type { Cut, MadePart, Making, Plates } from "./types";

const WAYS: [MadePart["kind"], string][] = [["printed", "Print"], ["cut", "Cut"], ["made", "Make by hand"]];
export function Made({ parts, m, printer }: { parts: MadePart[]; m: Manifest; printer?: Making["printer"] }) {
  return <div className="mk-ways">{WAYS.map(([k, w]) => { const own = parts.filter((p) => p.kind === k), g = own.reduce((a, p) => a + p.grams * p.qty, 0); return own.length > 0 && (
    <section key={k} className="mk-way"><header><h3 className="mk-h">{w}</h3><p className="k-note">{[`${plural(own.reduce((a, p) => a + p.qty, 0), "piece")}, ${withUnit(g, "g")}`, k === "printed" && printer?.name && `for a ${printer.name}${printer.layer_mm ? ` with ${num(printer.layer_mm)} mm layers` : ""}`].filter(Boolean).join(", ")}</p></header>
      <ul className="mk-parts">{own.map((p) => <Part key={p.part} p={p} m={m} />)}</ul></section>); })}</div>;
}
const SIDE: [string, number[]][] = [["as it stands in the model", [0, 0, 1]], ["upside down", [0, 0, -1]], ["with its back up", [0, 1, 0]], ["with its front up", [0, -1, 0]], ["with its right side up", [1, 0, 0]], ["with its left side up", [-1, 0, 0]]];
/** Print settings as people say them. What nobody has a word for stays as the program wrote it. */
export function settings(s: Record<string, unknown>): string[] {
  const out: string[] = [];
  for (const [k, v] of Object.entries(s)) {
    if (v == null) continue;
    if (k === "up" && Array.isArray(v)) { const n = Math.hypot(...(v as number[])) || 1; out.unshift(`printed ${SIDE.find(([, a]) => a.every((x, i) => Math.abs(x - Number(v[i]) / n) < 0.02))?.[0] ?? "at a slant, as turned in the file"}`); }
    else if (k === "walls") out.push(plural(Number(v), "wall"));
    else if (k === "infill" && typeof v === "number") out.push(`${num(v <= 1 ? v * 100 : v)}% infill`);
    else if (k === "supports" || k === "support") out.push(v === false ? "no supports" : v === true ? "with supports" : `supports: ${v}`);
    else if (k === "layer_mm") out.push(`${num(Number(v))} mm layers`);
    else if (k === "brim_mm") out.push(`${num(Number(v))} mm brim`);
    else if (k === "brim") out.push(v === false ? "no brim" : v === true ? "with a brim" : `brim ${v}`);
    else out.push(`${k.replace(/_/g, " ")} ${Array.isArray(v) ? v.join(", ") : typeof v === "boolean" ? (v ? "yes" : "no") : v}`);
  }
  return out;
}
function Part({ p, m }: { p: MadePart; m: Manifest }) {
  const say = settings(p.settings ?? {}), files = Object.entries(p.files ?? {}).filter(([, f]) => hasFile(m, f)), flat = p.sheet_mm != null;
  return (
    <Commentable as="li" entity={p.part} className="mk-part">
      <div className="mk-ptop"><b>{p.title}</b><span className="mk-n">{p.qty > 1 && <>{p.qty}<small>×</small></>}</span></div>
      <p>{p.material}{flat ? <>, sheet of {num(p.sheet_mm!)} mm</> : null}</p>
      <dl><div><dt>Size</dt><dd>{p.size_mm.map((x) => num(x)).join(" × ")} mm</dd></div><div><dt>{p.qty > 1 ? "Each" : "Weight"}</dt><dd>{withUnit(p.grams, "g")}</dd></div></dl>
      {say.length > 0 && <p className="mk-set">{say.join(", ").replace(/^./, (x) => x.toUpperCase())}.</p>}
      {p.note && <p className="k-note">{p.note}</p>}
      {files.length > 0 ? <p className="mk-dl">{files.map(([k, f]) => <a key={f} className="k-btn small" href={fileUrl(m, f)} download={f.split("/").pop()} title={kindOfFile(f)}>{k.toUpperCase()}</a>)}</p> : <p className="k-note">There is no file for it: the program has not drawn its shape.</p>}
    </Commentable>
  );
}

/** Printer plates, already laid out. Fields that a build does not know are left out. */
export function OnPlates({ doc, m }: { doc: Plates; m: Manifest }) {
  return (
    <section className="mk-way"><header><h3 className="mk-h">{plural(doc.plates.length, "plate")} for the printer</h3><p className="k-note">{[doc.totals?.time_text || (doc.totals?.seconds && hours(doc.totals.seconds)), doc.slicer && `sliced with ${doc.slicer}`].filter(Boolean).join(", ")}</p></header>
      {doc.warnings?.map((w, i) => <p key={i} className="op-mind"><StatusMark status="warn" bare /><span>{w}</span></p>)}
      <ul className="mk-plates">{doc.plates.map((p, i) => { const f = p.project || p.file, facts = [p.material, p.time_text || (p.seconds ? hours(p.seconds) : ""), p.grams ? withUnit(p.grams, "g") : ""].filter(Boolean); return (
        <li key={i}><Shot m={m} src={p.thumbnail} name={p.name || `Plate ${i + 1}`} /><div className="mk-ptop"><b>{p.name || `Plate ${i + 1}`}</b></div><p>{facts.join(", ")}</p>
          {p.slicer_warning && <p className="op-mind"><StatusMark status="warn" bare /><span>{p.slicer_warning}</span></p>}
          {p.parts?.length ? <On list={p.parts} /> : null}{f && hasFile(m, f) && <p className="mk-dl"><a className="k-btn small" href={fileUrl(m, f)} download={f.split("/").pop()}>{f.split(".").pop()!.toUpperCase()}</a></p>}</li>); })}</ul></section>
  );
}
/** Stock sheets with the parts laid out on them. */
export function OnSheets({ doc, m }: { doc: Cut; m: Manifest }) {
  const mind = [...(doc.warnings ?? []), ...(doc.parts ?? []).flatMap((p) => (p.notes ?? []).map((n) => `${p.title}: ${n}`))];
  return (
    <section className="mk-way"><header><h3 className="mk-h">{plural(doc.sheets.length, "sheet")} to cut from</h3>{doc.stock && <p className="k-note">Sheet sizes: {doc.stock}</p>}</header>
      {mind.map((w, i) => <p key={i} className="op-mind"><StatusMark status="warn" bare /><span>{w}</span></p>)}
      <ul className="mk-plates">{doc.sheets.map((s) => <li key={s.index}><Shot m={m} src={s.thumbnail} name={s.name} /><div className="mk-ptop"><b>{s.name}</b></div><p>{s.size_mm.map((x) => num(x)).join(" × ")} mm{s.used_pct ? `, ${num(s.used_pct)}% of it used` : ""}{s.cut_length_mm ? `, ${withUnit(s.cut_length_mm / 1000, "m")} of cutting` : ""}</p><On list={s.parts} />{hasFile(m, s.file) && <p className="mk-dl"><a className="k-btn small" href={fileUrl(m, s.file)} download={s.file.split("/").pop()}>DXF</a></p>}</li>)}</ul>
      {(doc.how || doc.note) && <p className="k-note">{[doc.how, doc.note].filter(Boolean).join(" ")}</p>}</section>
  );
}
const Shot = ({ m, src, name }: { m: Manifest; src?: string; name: string }) => (src && hasFile(m, src) ? <Copied src={fileUrl(m, src)} label={name} /> : null);
const On = ({ list }: { list: { part: string; label: string }[] }) => <p className="k-note">On it: {list.map((x, i) => <span key={i}>{i > 0 && ", "}<EntityLink id={x.part}>{x.label}</EntityLink></span>)}</p>;
