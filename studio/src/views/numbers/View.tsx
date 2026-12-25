/** One subsystem in numbers: what it has to do and how much room is left, what can be turned and what that moves, what came out, and what was taken for granted. */
import { useMemo, useState, type CSSProperties } from "react";
import { CheckMargins, Commentable, ConfidenceMark, EntityLink, isOver, limitText, num, pct, plural, roomText, sortChecks, StatusMark, unitText, withUnit, type Check, type Entity, type Manifest } from "../../kit";
import { useHere, useMoves, useNumbers, type KnockOn, type Numbers, type Param } from "../_open/data";
import { after, movesOf, shift, turnOf, verdict, ways } from "../_open/moves";
import "../_open/open.css";
import "./nu.css";

const LEVER = 4;
export default function View() {
  const { manifest: m, group, mine, loose, checks } = useHere(), n = useNumbers(), k = useMoves(), [dir, setDir] = useState<1 | -1>(1);
  const params = useMemo(() => Object.entries(n?.params ?? {}), [n]);
  if (!m) return null;
  const own = params.filter(([, p]) => mine(p)), rest = params.filter(([, p]) => loose(p)), of = (kind: string, f: (e: Entity) => boolean) => m.entities.filter((e) => e.id.startsWith(`${kind}:`) && f(e));
  const got = of("num", mine), gotRest = of("num", loose), taken = of("assume", mine), takenRest = of("assume", loose), files = m.entities.filter((e) => e.id.startsWith("file:") && mine(e));
  const judged = sortChecks(checks).filter((c) => c.value != null && c.limit != null && c.sense !== "info" && Object.keys(k?.moves[c.id] ?? {}).some((x) => x.startsWith("param:"))), bad = judged.filter((c) => c.status === "fail" || isOver(c)), levers = bad.length ? bad.slice(0, LEVER) : judged.slice(0, 1);
  const tried = (c: Check) => Object.keys(k?.moves[c.id] ?? {}).some((x) => x.startsWith("param:")), still = k ? sortChecks(checks).filter((c) => c.status === "fail" && !tried(c)) : [];
  const turns = !!k && own.some(([, p]) => turnOf(p, 1));
  const nothing = !checks.length && !own.length && !got.length && !taken.length;
  const turn = <div className="k-seg" role="group" aria-label="Which way to turn">{([1, -1] as const).map((d) => <button key={d} aria-pressed={dir === d} onClick={() => setDir(d)}>{d > 0 ? "A tenth more" : "A tenth less"}</button>)}</div>;
  return (
    <div className="page nu">
      {nothing && <div className="k-empty"><b>{group?.title || "This part"} has no numbers of its own.</b><p className="k-prose">The program files a number, a check or a result here with <code>group="{group?.key}"</code>.</p></div>}
      {checks.length > 0 && <section className="k-section"><header><h2 className="k-h2">What it has to do</h2></header><CheckMargins checks={checks} /></section>}
      {levers.length > 0 && <section className="k-section"><header><h2 className="k-h2">{bad.length ? "What would fix it" : "What the tightest check hangs on"}</h2><Rough /></header>
        <div className="nu-levers">{levers.map((c) => <Lever key={c.id} c={c} m={m} k={k} n={n} />)}</div></section>}
      {still.length > 0 && <p className="k-note nu-still">What would move {still.map((c, i) => <span key={c.id}>{i > 0 && (i === still.length - 1 ? " and " : ", ")}<EntityLink id={c.id}>{low(c.title)}</EntityLink></span>)} was not tried: only the slow part of a build works {still.length === 1 ? "it" : "them"} out.</p>}
      {own.length > 0 && <section className="k-section"><header><h2 className="k-h2">What you can turn</h2>{turns && turn}</header>{turns && <Rough />}
        <ul className="nu-params">{own.map(([key, p]) => <Knob key={key} id={key} p={p} m={m} k={k} dir={dir} />)}</ul></section>}
      {got.length > 0 && <section className="k-section"><header><h2 className="k-h2">What comes out</h2></header><Results rows={got} /></section>}
      {taken.length > 0 && <section className="k-section"><header><h2 className="k-h2">Taken for granted</h2></header><Taken rows={taken} /></section>}
      {files.length > 0 && <section className="k-section"><header><h2 className="k-h2">Its files</h2></header><ul className="nu-files">{files.map((e) => <Commentable as="li" look="row" key={e.id} entity={e.id}><b>{e.title}</b><span className="k-id">{e.id.slice(5)}</span></Commentable>)}</ul></section>}
      {(rest.length > 0 || gotRest.length > 0 || takenRest.length > 0) && <details className="op-rest" open={nothing || undefined}><summary>What belongs to the whole design <span className="k-note">{[rest.length && plural(rest.length, "thing to turn", "things to turn"), gotRest.length && plural(gotRest.length, "result"), takenRest.length && plural(takenRest.length, "assumption")].filter(Boolean).join(", ")}</span></summary>
        <div className="nu-restin">{rest.length > 0 && <ul className="nu-params">{rest.map(([key, p]) => <Knob key={key} id={key} p={p} m={m} k={k} dir={dir} />)}</ul>}
          {gotRest.length > 0 && <Results rows={gotRest} />}{takenRest.length > 0 && <Taken rows={takenRest} />}</div></details>}
    </div>
  );
}

const Rough = () => <span className="k-note">Worked out here in the browser. A rough guide: only a new build knows.</span>;

/** One check, and how far each number alone would have to go. */
function Lever({ c, m, k, n }: { c: Check; m: Manifest; k?: KnockOn; n?: Numbers }) {
  const rows = ways(m, k, n, c), top = Math.max(...rows.map((r) => Math.abs(r.e)), 1e-9), fails = c.status === "fail" || isOver(c);
  if (!rows.length) return null;
  return (
    <div className="nu-lever">
      <Commentable entity={c.id} className="nu-lhead"><StatusMark status={c.status} bare /><span><b>{c.title}</b><span className="k-note">{withUnit(c.value, c.unit)}, {limitText(c)}: {roomText(c)}</span></span></Commentable>
      <ul>{rows.map((r) => { const blind = !!r.p.options?.length || typeof r.p.value !== "number" || !r.p.value, more = r.e > 0; return (
        <Commentable as="li" look="row" key={r.key} entity={`param:${r.key}`} className="nu-way">
          <span className="nu-wname">{r.p.title}</span>
          <span className="nu-pull" title={blind ? "another choice moves it" : `1% more ${more ? "raises" : "lowers"} it by ${num(Math.abs(r.e))}%`} aria-hidden="true"><i data-down={!more || undefined} style={{ width: `${Math.max(3, blind ? 100 : (Math.abs(r.e) / top) * 100)}%` }} data-blind={blind || undefined} /></span>
          <span className="nu-goal">{blind ? <>another choice moves it</> : !fails ? <>1% more: <b>{pct(Math.abs(r.e) / 100)} {more ? "more" : "less"}</b></> : r.to == null ? <span className="k-note">cannot do it alone</span>
            : <><b>{withUnit(r.p.value, r.p.unit)} to {withUnit(r.to, r.p.unit)}</b> would do it{r.range === "outside" && <em>outside its range, {spanOf(r.p)}</em>}{r.breaks.length > 0 && <em>but then this fails: {names(r.breaks)}</em>}{r.worse.length > 0 && <em>but this gets worse: {names(r.worse)}</em>}</>}</span>
        </Commentable>); })}</ul>
    </div>
  );
}
const names = (cs: Check[]) => cs.map((x) => low(x.title)).join(", ");
const spanOf = (p: Param) => (p.lo != null && p.hi != null ? `${num(p.lo)} to ${withUnit(p.hi, p.unit)}` : p.lo != null ? `from ${withUnit(p.lo, p.unit)}` : p.hi != null ? `up to ${withUnit(p.hi, p.unit)}` : "");

/** One number that can be turned: where it stands in its range, and what a tenth more or less moves. */
function Knob({ id, p, m, k, dir }: { id: string; p: Param; m: Manifest; k?: KnockOn; dir: 1 | -1 }) {
  const t = turnOf(p, dir), moves = useMemo(() => movesOf(m, k, id, p), [m, k, id, p]), [all, setAll] = useState(false);
  const v = typeof p.value === "number" ? p.value : null, from = typeof p.start === "number" ? p.start : null, span = p.lo != null && p.hi != null && p.hi > p.lo ? p.hi - p.lo : 0, at = (x: number) => `${Math.max(0, Math.min(1, (x - p.lo!) / span)) * 100}%`;
  const shown = all ? moves : moves.slice(0, 7), skipped = k?.skipped.includes(`param:${id}`);
  return (
    <Commentable as="li" entity={`param:${id}`} className="nu-knob">
      <div className="nu-khead"><h3 className="k-h3">{p.title || id}</h3>{p.confidence && <ConfidenceMark confidence={p.confidence as never} source={p.source} />}</div>
      <p className="nu-val">{v != null ? <>{num(v)}<small>{unitText(p.unit)}</small></> : String(p.value)}</p>
      {p.options?.length ? <ul className="nu-opts" aria-label="Choices">{p.options.map((o) => <li key={String(o)} aria-current={o === p.value || undefined}>{typeof o === "number" ? withUnit(o, p.unit) : o}</li>)}</ul>
        : span > 0 && v != null && <div className="nu-range" style={{ "--at": at(v) } as CSSProperties}><span className="nu-track">{from != null && from !== v && <i className="was" style={{ left: at(from) }} title={`it was ${withUnit(from, p.unit)} at first`} />}{t && <i className="to" style={dir > 0 ? { left: at(v), right: `calc(100% - ${at(t.to)})` } : { left: at(t.to), right: `calc(100% - ${at(v)})` }} />}<i className="now" /></span><span className="k-num">{num(p.lo!)}</span><span className="k-num">{withUnit(p.hi!, p.unit)}</span></div>}
      {p.note && <p className="k-note">{p.note}</p>}
      {moves.length > 0 ? <div className="nu-moves">
        <p className="nu-if">{t ? <><b>{t.words.charAt(0).toUpperCase() + t.words.slice(1)}</b>, {withUnit(t.to, p.unit)}{t.outside && <span className="k-note"> (outside its range)</span>}:</> : <b>{p.options?.length ? "Another choice moves:" : "It moves:"}</b>}</p>
        <ul>{shown.map((x) => { const w = t && !x.blind && x.value != null ? after(x.value, x.e, t.r) : null, say = w != null && x.check ? verdict(x.check, w) : ""; return (
          <li key={x.id}>{w != null && <b className="k-num">{shift(x.value!, w, x.unit)}</b>}<span><EntityLink id={x.id}>{low(x.title)}</EntityLink>{say && <em className={say.endsWith("pass") ? "ok" : "no"}>{say}</em>}</span></li>); })}</ul>
        {moves.length > shown.length && <button className="k-link k-note" onClick={() => setAll(true)}>{moves.length - shown.length} more</button>}
      </div> : k && <p className="k-note">{skipped ? "There was no time to try what it moves." : "No result moves with it."}</p>}
    </Commentable>
  );
}
/** A title in the middle of a sentence. Words like LED and USB-C stay as they are. */
const low = (s: string) => (/^[A-Z][a-z]/.test(s) || /^[A-Z] /.test(s) ? s.charAt(0).toLowerCase() + s.slice(1) : s);

function Results({ rows }: { rows: Entity[] }) {
  return <ul className="nu-got">{rows.map((e) => <Commentable as="li" look="row" key={e.id} entity={e.id}><span className="nu-gt"><b>{e.title}</b>{e.note && <span className="k-note">{e.note.charAt(0).toUpperCase() + e.note.slice(1)}</span>}</span><span className="nu-gv">{withUnit(e.value, e.unit)}</span><span className="nu-gc"><ConfidenceMark confidence={e.confidence} source={e.source} /></span></Commentable>)}</ul>;
}
function Taken({ rows }: { rows: Entity[] }) {
  return <ul className="nu-taken">{rows.map((e) => <Commentable as="li" look="row" key={e.id} entity={e.id}><span>{e.title}</span>{e.value != null && <b className="k-num">{withUnit(e.value, e.unit)}</b>}</Commentable>)}</ul>;
}
