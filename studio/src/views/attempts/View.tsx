/** The stubborn part: every round that was built, how far it was from passing, what it tried and why that was not enough. */
import { useEffect, useMemo, useState, type CSSProperties } from "react";
import { clock, duration, EntityLink, entityIndex, fileUrl, nameOf, num, pct, plural, StatusMark, useDesign, useStore, value, withUnit, type Attempt, type Manifest } from "../../kit";
import { useNumbers, type Numbers } from "../_open/data";
import "../_open/open.css";
import "./at.css";

/** The list lies next to the design's versions and grows while Knuckle works, so it is read again whenever something has been built. */
function useAttempts(m: Manifest | undefined) {
  const [got, set] = useState<{ design: string; list: Attempt[] } | null>(null), beat = useStore((s) => (s.lastJob ? `${s.lastJob}${s.jobs[s.lastJob]?.state}${s.jobs[s.lastJob]?.stages.filter((x) => x.state !== "running").length}` : ""));
  const url = m ? fileUrl(m, "../attempts.json") : "", design = m?.design ?? "";
  useEffect(() => {
    if (!url) return; let gone = false;
    fetch(url, { cache: "no-store" }).then(async (r) => (r.ok && !(r.headers.get("content-type") ?? "").includes("text/html") ? ((await r.json()) as Attempt[]) : [])).catch(() => []).then((list) => { if (!gone) set({ design, list: Array.isArray(list) ? list : [] }); });
    return () => { gone = true; };
  }, [url, design, beat]);
  return got?.design === design ? got.list : null;
}

/** What is missing: as a share of the limits, or as a multiple of them when it is far out. */
const far = (s: number) => (s >= 2 ? `${num(Number(s.toPrecision(2)))}×` : pct(s));
const broke = (a: Attempt) => a.score == null || a.fails[0] === "build", passes = (a: Attempt) => !broke(a) && !a.fails.length;
export default function View() {
  const { manifest: m } = useDesign(), list = useAttempts(m), n = useNumbers(), [few, setFew] = useState(true);
  const at = (k: number) => { setFew(false); requestAnimationFrame(() => document.getElementById(`at-${k}`)?.scrollIntoView({ block: "start" })); };
  if (!m || !list) return <div className="page"><p className="k-note">Loading…</p></div>;
  if (!list.length) return <div className="page"><div className="k-empty"><b>No rounds are written down for this design.</b><p className="k-prose">When Knuckle designs something itself, it builds, reads what fails, changes the design and builds again. Every one of these rounds is listed here, also the ones that went wrong.</p></div></div>;
  const tried = list.reduce((a, x) => a + x.variants_tried, 0), secs = list.reduce((a, x) => a + x.seconds, 0), good = list.filter(passes), best = list.filter((a) => !broke(a)).reduce<Attempt | null>((a, x) => (!a || x.score! < a.score! ? x : a), null), shown = [...list].reverse();
  return (
    <div className="page at">
      <section className="k-section"><header><h2 className="k-h2">{good.length ? (list.length === 1 ? "It passed at the first go" : `It took ${good[0].n} rounds to pass`) : `${plural(list.length, "round")}, and it does not pass yet`}</h2><span className="k-note">{[tried && `${num(tried)} versions tried in searches`, secs && `${duration(secs)} of building`].filter(Boolean).join(", ")}</span></header>
        <Climb list={list} best={best} to={at} />
        <p className="k-note">How far each round was from passing: what is missing, added up over every check that fails, as shares of their limits (3× is three limits' worth). Low is good, and a round without a column passes everything. Press one to read it.</p>
      </section>
      <section className="k-section"><header><h2 className="k-h2">Round by round</h2><span className="k-note">The newest first</span></header>
        <ol className="at-list">{(few ? shown.slice(0, 12) : shown).map((a) => <Round key={a.n} a={a} m={m} n={n} before={[...list].reverse().find((x) => x.n < a.n && !broke(x))} last={list.find((x) => x.n === a.n - 1)} best={best?.n === a.n} />)}</ol>
        {few && shown.length > 12 && <button className="k-btn small" onClick={() => setFew(false)}>Show {shown.length - 12} older rounds</button>}
      </section>
    </div>
  );
}

/** Columns that shrink to nothing as the design gets there. Scores go from 0.01 to 50, so the height follows the logarithm, and passing is zero. */
function Climb({ list, best, to }: { list: Attempt[]; best: Attempt | null; to: (n: number) => void }) {
  const top = Math.max(...list.map((a) => a.score ?? 0), 0.05), h = (s: number) => (Math.log10(1 + s / 0.02) / Math.log10(1 + top / 0.02)) * 100, every = Math.ceil(list.length / 24), big = list.length <= 14;
  return (
    <div className="at-climb k-scroll" role="group" aria-label="How far every round was from passing" style={{ "--n": list.length } as CSSProperties}>
      <ol>{list.map((a, i) => { const s = a.score, state = broke(a) ? "broke" : passes(a) ? "pass" : "fail"; return (
        <li key={a.n} data-state={state} data-kept={a.kept || undefined} data-best={best?.n === a.n || undefined}>
          <button onClick={() => to(a.n)} aria-label={`Round ${a.n}: ${state === "broke" ? "did not build" : state === "pass" ? "passes everything" : `${far(s!)} missing, ${plural(a.fails.length, "check")} failing`}. ${a.what}`} title={a.what}>
            <span className="at-col"><i style={{ height: state === "broke" ? "100%" : `${state === "pass" ? 0 : Math.max(3, h(s!))}%` }}>{(big || best?.n === a.n) && <b>{state === "broke" ? "" : state === "pass" ? <StatusMark status="pass" bare /> : far(s!)}</b>}</i></span>
            <span className="at-n">{i % every === 0 || i === list.length - 1 ? a.n : ""}</span>
          </button></li>); })}</ol>
      <ul className="k-note at-key">{list.some((a) => a.kept) && list.some((a) => !a.kept && !broke(a)) && <><li data-kept><i />kept</li><li><i />dropped again</li></>}{list.some(broke) && <li data-broke><i />did not build</li>}</ul>
    </div>
  );
}

const WHO = { agent: "Knuckle", search: "the search", engineer: "you" } as const;
function Round({ a, m, n, before, last, best }: { a: Attempt; m: Manifest; n?: Numbers; before?: Attempt; last?: Attempt; best: boolean }) {
  const ix = entityIndex(m), title = (id: string) => ix.byId.get(id)?.title ?? nameOf(id), off = broke(a);
  const turned = useMemo(() => (last ? [...new Set([...Object.keys(a.params ?? {}), ...Object.keys(last.params ?? {})])].map((k) => k.replace(/^param:/, "")).filter((k) => pick(a.params, k) !== pick(last.params, k)) : []), [a, last]);
  const moved = useMemo(() => (off || !before ? [] : easier(before, a, m)), [a, before, off, m]);
  return (
    <li id={`at-${a.n}`} className="at-round" data-kept={a.kept || undefined}>
      <span className="at-num" aria-label={`Round ${a.n}`}>{a.n}</span>
      <div className="at-text">
        <h3 className="at-what">{a.what || "Nothing was written down about this round."}</h3>
        <p className="k-note">{[`by ${WHO[a.by] ?? a.by}`, a.ts && clock(a.ts), a.seconds > 0 && `built in ${duration(a.seconds)}`, a.variants_tried > 0 && `after trying ${num(a.variants_tried)} versions`, last && !off && a.program === last.program && "same program, other numbers", a.kept ? "kept" : "dropped again"].filter(Boolean).join(", ")}</p>
        {turned.length > 0 && <p className="at-turned">{turned.slice(0, 8).map((k) => <span key={k}>{n?.params[k] ? <EntityLink id={`param:${k}`}>{n.params[k].title}</EntityLink> : nameOf(`:${k}`)} <b className="k-num">{was(pick(last?.params, k), n?.params[k]?.start)} → {was(pick(a.params, k), n?.params[k]?.start)}</b></span>)}{turned.length > 8 && <span className="k-note">and {turned.length - 8} more</span>}</p>}
        {moved.map((x) => <p key={x.id} className="op-mind"><StatusMark status="warn" bare /><span>A limit got easier: <EntityLink id={x.id}>{title(x.id)}</EntityLink>, {x.words}</span></p>)}
      </div>
      <div className="at-end">
        <p className="at-score">{off ? <StatusMark status="fail" label="Did not build" /> : a.fails.length ? <><b className="k-num">{far(a.score!)}</b> missing{best && <span className="k-note"> the closest so far</span>}</> : <StatusMark status="pass" label="Passes everything" />}</p>
        {!off && a.fails.length > 0 && <ul>{a.fails.map((f) => <li key={f}><StatusMark status="fail" bare /><EntityLink id={f}>{title(f)}</EntityLink></li>)}</ul>}
      </div>
    </li>
  );
}
const pick = (p: Record<string, unknown> | undefined, k: string) => p?.[k] ?? p?.[`param:${k}`];
const was = (v: unknown, start: unknown) => value(v ?? start ?? "as written");
/** A limit that gets easier between two rounds has to be seen. The same rule as the reviewer's, see moved_limits in knuckle/agent/bench.py. */
function easier(old: Attempt, a: Attempt, m: Manifest): { id: string; words: string }[] {
  const out: { id: string; words: string }[] = [];
  for (const [k, v] of Object.entries(old.limits ?? {})) {
    const id = k.startsWith("check:") ? k : `check:${k}`, w = a.limits?.[k], least = a.at_least?.includes(k), u = entityIndex(m).checkById.get(id)?.unit;
    if (w == null) out.push({ id, words: `this check is gone (it asked for ${old.at_least?.includes(k) ? "at least" : "at most"} ${withUnit(v, u)})` });
    else if ((least ? v - w : w - v) > 1e-6 * Math.max(Math.abs(v), 1e-9)) out.push({ id, words: `from ${least ? "at least" : "at most"} ${withUnit(v, u)} to ${withUnit(w, u)}` });
  }
  return out;
}
