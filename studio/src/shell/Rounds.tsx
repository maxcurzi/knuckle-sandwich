/** While Knuckle works on an open design: which round it is, what it is doing, and how far the rounds before it were from passing. The whole story, round by
 *  round, is a page on Build; this is the short of it, for the overview and for the strip at the bottom. */
import type { CSSProperties } from "react";
import { api } from "../data/api";
import { duration, num, pct, plural } from "../data/format";
import { routeHref } from "../data/route";
import { act, startJob, useDesign, useMode, useRounds, useStore, useThreads } from "../data/store";
import type { Attempt, Effort } from "../data/types";
import { EntityLink, StatusMark } from "../pair/bits";
import { Plate } from "../skins/Plate";
import { stepName, useClock } from "./steps";

const broke = (a: Attempt) => a.score == null || a.fails[0] === "build", passes = (a: Attempt) => !broke(a) && !a.fails.length;
/** what is missing, as a share of the limits, or as a multiple of them when it is far out */
const far = (s: number) => (s >= 2 ? `${num(Number(s.toPrecision(2)))}×` : pct(s));
const said = (a: Attempt) => (broke(a) ? "did not build" : passes(a) ? "passes everything" : `${far(a.score!)} missing, ${plural(a.fails.length, "check")} ${a.fails.length === 1 ? "fails" : "fail"}`);

/** What is happening right now, in a few words. Empty when nobody is at work. */
export function useDoing(): string {
  const { list, effort, job, busy } = useRounds(), t = useThreads().find((x) => x.status === "working"), draft = useStore((s) => (t ? s.drafts[t.id] : undefined));
  if (!busy) return "";
  const now = job!.stages.filter((s) => s.state === "running").map((s) => stepName(s.stage).toLowerCase());
  const what = now.length ? `Building: ${now.join(", ")}` : draft?.doing || (effort?.state === "reviewing" ? "Somebody else goes over it" : "Thinking");
  return list.length || effort ? `Round ${list.length + 1}. ${what}` : what;
}

/** A column for every round, lower the closer it was. The height follows the logarithm, because a score goes from 0.01 to 50. */
export function RoundsBar({ list, busy, most = 24 }: { list: Attempt[]; busy: boolean; most?: number }) {
  const top = Math.max(0.05, ...list.map((a) => a.score ?? 0)), h = (s: number) => Math.max(8, (Math.log10(1 + s / 0.02) / Math.log10(1 + top / 0.02)) * 100), cut = list.slice(-most);
  return (
    <ol className="rounds-bar" aria-label="How far every round was from passing" style={{ ["--n" as string]: cut.length + Number(busy) } as CSSProperties}>
      {cut.map((a) => <li key={a.n} data-state={broke(a) ? "broke" : passes(a) ? "pass" : "fail"} title={`Round ${a.n}: ${said(a)}. ${a.what}`}><i style={{ height: broke(a) ? "100%" : passes(a) ? "8%" : `${h(a.score!)}%` }} /><span>{a.n}</span></li>)}
      {busy && <li data-state="now"><i /><span>{(list.at(-1)?.n ?? 0) + 1}</span></li>}
    </ol>
  );
}

const TITLE: Partial<Record<Effort["state"], string>> = { stopped: "It does not pass yet", impossible: "Knuckle says this cannot be done as asked", declined: "Knuckle did not take this on" };
/** On the overview: while there is work going on, and afterwards only if it did not end well. */
export function RoundsNow() {
  const { design, info } = useDesign(), { list, effort, busy, job } = useRounds(), doing = useDoing(), live = useMode() === "live", last = list.at(-1);
  useClock(busy, 1000);
  const title = busy ? doing : effort ? TITLE[effort.state] : undefined;
  if (info?.kind !== "open" || !title || (busy && !list.length && !effort)) return null;
  const go = async () => { const r = await act(() => api.push(design, "Go on until every check passes.")); if (r?.job) startJob(r.job, "Going on until it holds", design); };
  return (
    <Plate as="section" seed="rounds" className="ov-sheet rounds" hold={false} aria-live="polite">
      <header className="ov-h"><h2 className="k-h2" data-busy={busy || undefined}>{title}</h2><span className="k-note">{[list.length > 0 && plural(list.length, "round"), busy && job ? duration((Date.now() - job.startedAt) / 1000) : effort?.seconds ? duration(effort.seconds) : ""].filter(Boolean).join(", ")}</span></header>
      {!busy && effort?.why && <p className="k-prose">{effort.why.charAt(0).toUpperCase() + effort.why.slice(1)}.</p>}
      {list.length > 0 && <RoundsBar list={list} busy={busy} />}
      {last && <p className="rounds-last"><b>Round {last.n}</b> {said(last)}{last.what && <>. {last.what}</>}</p>}
      {last && !broke(last) && last.fails.length > 0 && <ul className="rounds-fails">{last.fails.slice(0, 4).map((f) => <li key={f}><StatusMark status="fail" bare /><EntityLink id={f} /></li>)}{last.fails.length > 4 && <li className="k-note">and {last.fails.length - 4} more</li>}</ul>}
      <p className="rounds-foot">{list.length > 0 && <a className="k-link" href={routeHref({ view: "attempts", vs: undefined })}>Every round, one by one</a>}{!busy && live && effort?.state === "stopped" && <button className="k-btn small" onClick={() => void go()}>Go on</button>}</p>
    </Plate>
  );
}
