/** The same two hours on other lawns: one dot per simulated outing, and each lawn's story in its own numbers. */
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { calm, Commentable, Figure, hours, linear, num, plural, routeHref, Share, useArtifact, useRobot, useSize, withUnit, type Lawn, type Outing, type Pulls } from "../../kit";
import { ACTS, median, MINUTES, type Act } from "./tape";

type Key = "pulled" | "after_retry" | "seen_m2" | "battery_wh" | "left_lying";
/** null: this outing says nothing about it */
const METRICS: { id: Key; name: string; title: string; unit: string; entity: string; get: (r: Outing) => number | null }[] = [
  { id: "pulled", name: "Weeds out", title: "Weeds pulled per outing", unit: "", entity: "param:mission.weeds", get: (r) => r.pulled },
  { id: "after_retry", name: "Share of tried weeds", title: "Out after a second try, of all weeds it went for", unit: "%", entity: "param:mission.after_retry", get: (r) => (r.tried ? r.after_retry * 100 : null) },
  { id: "seen_m2", name: "Lawn seen", title: "Lawn the camera looked at", unit: "m²", entity: "param:mission.area", get: (r) => r.seen_m2 },
  { id: "battery_wh", name: "Battery used", title: "Taken out of the battery", unit: "Wh", entity: "param:battery.wh", get: (r) => r.battery_wh },
  { id: "left_lying", name: "Left lying", title: "Pulled weeds still on the grass at the end", unit: "", entity: "check:mission.dropped", get: (r) => r.left_lying },
];
/** pulled weeds still on the grass at the end, all outings together; null when it was not counted in every one of them */
export const leftLying = (runs: Outing[]) => runs.reduce<number | null>((a, r) => (a == null || r.left_lying == null ? null : a + r.left_lying), 0);
export const sameRuns = (a: Outing[], b: Outing[]) => a !== b && JSON.stringify(a) === JSON.stringify(b);
const mid = (runs: Outing[], f: (r: Outing) => number) => median(runs.map(f)), away = (r: Outing) => Object.values(r.minutes).reduce((a, b) => a + b, 0), whole = (x: number) => num(Math.round(x)), tenth = (x: number) => num(Math.round(x * 10) / 10), avg = (runs: Outing[], f: (r: Outing) => number) => runs.reduce((a, r) => a + f(r), 0) / runs.length;

type Place = Lawn["scenarios"][number];
/** How firm the soil was, when that is part of the story */
function soil(at: Place, base: Place): string {
  const kpa = withUnit(at.soil_kpa, "kPa"), rule = `in these outings every spot firmer than ${withUnit(at.holds_up_to_kpa, "kPa")} counts as given up.`;
  if (at === base) return `The soil is ${kpa} on average, as a day or two after rain.`;
  if (at.soil_kpa === base.soil_kpa) return "";
  if (at.soil_kpa < base.soil_kpa) return `The soil is ${kpa} on average, softer than in the design's own case.`;
  if (at.soil_kpa > at.holds_up_to_kpa * (1 + 2 * at.soil_spread)) return `The soil is ${kpa} on average. I${rule.slice(1)}`;
  return `${at.name.includes(kpa) ? `${kpa} is the average` : `The soil is firmer as well, ${kpa} on average`}. It differs from weed to weed, and ${rule}`;
}
/** The firmest soil up to which the robot kept its place in every simulated pull on this slope, whichever way it pointed. The outings know nothing of these pulls: they go by one number. */
function firmest(P: Pulls, slope: number, yaw: number): number | null {
  let far: number | null = null;
  for (const s of [...P.soil].sort((a, b) => a - b)) { if (P.runs.some((r) => r.soil === s && r.slope === slope && r.bump === 0 && (r.outcome !== "holds" || (r.yaw_deg ?? 0) > yaw))) break; far = s; }
  return far;
}
/** Where the rule of the outings comes from, and what it leaves out. */
function Rule({ most }: { most: number }) {
  const { D } = useRobot(), { data: P } = useArtifact<Pulls>("pulls-wet.json"), pull = D?.params.pull;
  const [flat, steep, next] = useMemo(() => { if (!P || !pull) return []; const s = firmest(P, pull.max_slope_deg, pull.yaw_limit); return [firmest(P, 0, pull.yaw_limit), s, P.soil.find((v) => s != null && v > s)]; }, [P, pull]), fits = steep != null && steep <= most && (next == null || most < next);
  return <p className="k-prose">In all these outings, soil firmer than {withUnit(most, "kPa")} counts as given up. {flat != null && flat > most && <>That is one simple rule for every spot. {fits && <>It fits the worst direction on a slope of {withUnit(pull.max_slope_deg, "deg")}. </>}On level, wet ground the <a className="k-link" href={routeHref({ view: "pull", sel: undefined })}>simulated pulls</a> held up to {withUnit(flat, "kPa")}. On slippery grass they held less.</>}</p>;
}
/** What happened there, from its numbers alone. `base` is the first scenario, the design as it stands. */
function story({ runs }: Place, { runs: base }: Place): string[] {
  const p = mid(runs, (r) => r.pulled), p0 = mid(base, (r) => r.pulled), time = hours(avg(runs, away) * 60), firm = mid(runs, (r) => r.too_firm), home = runs.filter((r) => r.docked).length, lost = runs.length - home;
  const end = lost ? `${home} of ${runs.length} outings end on the dock. The other ${lost === 1 ? "one does" : `${lost} do`} not get there without help.` : `All ${runs.length} outings end on the dock.`;
  if (runs === base) { const tried = mid(runs, (r) => r.tried); return [`The robot goes for ${tenth(tried)} weeds, gets ${tenth(p)} of them out and looks at ${withUnit(mid(runs, (r) => r.seen_m2), "m²")} of lawn. These are the middle values of ${runs.length} outings${tried % 1 || p % 1 ? ", which is why there are half weeds" : ""}.`, end]; }
  if (sameRuns(runs, base)) return ["Exactly the same outings as with a new battery, weed for weed: the two hours are over before the battery is empty.", end];
  if (Math.max(...runs.map((r) => r.pulled)) === 0) return [`It pulls none. It tries ${plural(Math.round(mid(runs, (r) => r.pulls)), "time")}${runs.every((r) => r.too_firm === r.pulls) ? ", finds the soil too firm every time" : ""} and does not force it. Then it gives up and drives home, after ${time} on average.`, end];
  const out: string[] = [], share = (q: Outing[]) => median(q.filter((r) => r.tried).map((r) => r.after_retry * 100)), a = share(runs), a0 = share(base), wait = avg(runs, (r) => r.minutes.waiting ?? 0), ratio = avg(runs, away) / avg(base, away);
  out.push(p === p0 ? `${tenth(p)} weeds come out, as many as in the design's own case.` : `${tenth(p)} weeds come out instead of ${tenth(p0)}.`);
  if (wait > 10) out.push(`It stands still for ${withUnit(Math.round(wait), "min")} on average, because it does not know well enough where it is.`);
  if (ratio > 1.25) out.push(`It stays out for ${time} on one battery.`);
  else if (ratio < 0.75 && wait <= 10) out.push(`The soil stops the screw ${plural(Math.round(firm), "time")}, and it goes home early, after ${time} on average.`);
  const early = ratio < 0.75 && wait <= 10 ? 0 : runs.filter((r) => away(r) < 0.75 * avg(base, away)).length;
  if (early) out.push(`${early} of ${runs.length} outings are over long before the two hours.`);
  if (a < a0 - 8) out.push(`Only ${whole(a)}% of the weeds it goes for come out, against ${whole(a0)}%.`); else if (a > a0 + 2) out.push(`${whole(a)}% of the weeds it goes for come out, against ${whole(a0)}%.`);
  return [out.join(" "), end];
}

/** Dots that do not hide each other. Whole numbers far apart become little blocks, everything else a swarm. */
function swarm(xs: number[], r: number, H: number, unit: number): [number, number][] {
  const d = 2 * r + 1, rows = Math.max(1, Math.floor(H / d));
  if (unit > 42) { const seen = new Map<number, number>(); return xs.map((x) => { const i = seen.get(x) ?? 0, n = xs.filter((q) => q === x).length, tall = Math.max(rows, Math.ceil(n / Math.max(1, Math.floor((0.8 * unit) / d)))), cols = Math.ceil(n / tall), here = Math.min(tall, n - Math.floor(i / tall) * tall); seen.set(x, i + 1); return [x + (Math.floor(i / tall) - (x < unit / 2 ? 0 : (cols - 1) / 2)) * d, H / 2 + ((i % tall) - (here - 1) / 2) * Math.min(d, H / tall)]; }); }
  const done: [number, number][] = [];
  for (const x of xs) {
    let best: [number, number] = [x, H / 2], room = -1;
    for (let i = 0; i < rows * 4; i++) { const y = H / 2 + (i % 2 ? 1 : -1) * Math.ceil(i / 2) * (d / 4); if (y < r || y > H - r) continue; const free = Math.min(d, ...done.map((q) => Math.hypot(q[0] - x, q[1] - y))); if (free > room + 0.01) { room = free; best = [x, y]; } if (room >= d) break; }
    done.push(best);
  }
  return done;
}

export function Lawns({ lawn }: { lawn: Lawn }) {
  const base = lawn.scenarios[0], [key, setKey] = useState<Key>("pulled"), [open, setOpen] = useState(base.name), M = METRICS.find((m) => m.id === key)!, list = useRef<HTMLUListElement>(null), [plot, w] = useSize<HTMLDivElement>();
  const rows = useMemo(() => lawn.scenarios.map((s) => { const v = s.runs.flatMap((r) => { const x = M.get(r); return x == null ? [] : [x]; }).sort((a, b) => a - b); return { ...s, v, mid: median(v) }; }), [lawn, M]);
  const order = useMemo(() => rows.map((_, i) => i).sort((a, b) => (rows[b].mid || 0) - (rows[a].mid || 0) || a - b), [rows]), top = Math.max(1, ...rows.flatMap((r) => r.v)), R = 4, H = 40;
  const sx = linear(0, M.unit === "%" ? 100 : top, R + 1, Math.max(60, w - R - 3), Math.max(3, Math.floor(w / 80)), M.id === "pulled" || M.id === "seen_m2"), m0 = sx(rows[0].mid);
  // rows glide to their new place
  const tops = useRef(new Map<string, number>());
  useLayoutEffect(() => { list.current?.querySelectorAll<HTMLElement>("li[data-n]").forEach((li) => { const y = li.offsetTop, old = tops.current.get(li.dataset.n!); if (old != null && old !== y && !calm()) li.animate([{ transform: `translateY(${old - y}px)` }, { transform: "none" }], { duration: 380, easing: "cubic-bezier(.2,.8,.2,1)" }); tops.current.set(li.dataset.n!, y); }); }, [order, open, w]);
  const at = lawn.scenarios.find((s) => s.name === open) ?? base, same = lawn.scenarios.filter((s) => sameRuns(s.runs, base.runs)), none = lawn.scenarios.filter((s) => s.runs.every((r) => r.pulled === 0)), acts = useMemo(() => { const m: Partial<Record<Act, number>> = {}; for (const r of at.runs) for (const [k, v] of Object.entries(r.minutes)) { const a = MINUTES[k] ?? "other"; m[a] = (m[a] ?? 0) + v / at.runs.length; } return m; }, [at]);
  const say = story(at, base), about = soil(at, base), home = at.runs.filter((r) => r.docked).length;
  return (
    <section className="k-section" id="lw-lawns">
      <header><h2 className="k-h2">The same two hours on other lawns</h2></header>
      {(none.length > 0 || same.length > 0) && <p className="k-lead">{none.length > 0 && <>{none.map((s) => s.name).join(" and ")}: it pulls nothing at all. </>}{same.length > 0 && <>{same.map((s) => s.name).join(" and ")}: nothing changes.</>}</p>}
      <div className="k-seg lw-what" role="group" aria-label="What to compare">{METRICS.filter((m) => base.runs.some((r) => m.get(r) != null)).map((m) => <button key={m.id} aria-pressed={key === m.id} onClick={() => setKey(m.id)}>{m.name}</button>)}</div>
      <Figure entity="plot:lawn.outings" title={M.title} sub={<>One dot is one simulated outing, the pin marks the middle one. The dashed line is the design as it stands. Tap a lawn for its story.</>}
        table={() => ({ head: [{ label: "Lawn" }, { label: "Outings" }, { label: "Lowest", unit: M.unit }, { label: "Middle", unit: M.unit }, { label: "Highest", unit: M.unit }, { label: "Home by itself" }], rows: order.map((i) => { const r = rows[i]; return [r.name, r.runs.length, r.v[0] ?? null, Number.isNaN(r.mid) ? null : r.mid, r.v.at(-1) ?? null, r.runs.filter((q) => q.docked).length]; }) })}>
        <ul className="lw-lawns" ref={list}>
          <li className="lw-axis" aria-hidden="true"><div className="lw-row"><span /><div className="lw-plot"><svg width={w} height={20}>{w > 0 && sx.ticks.map((t) => <text key={t} x={sx(t)} y={14} textAnchor="middle">{num(t)}</text>)}</svg></div><span className="lw-mid">{M.unit || "middle"}</span></div></li>
          {rows.map((r, i) => { const pts = swarm(r.v.map(sx), R, H, M.id === "left_lying" ? sx(1) - sx(0) : 0), on = r.name === at.name; return (
            <li key={r.name} data-n={r.name} data-on={on || undefined} style={{ order: order.indexOf(i) * 2 + 1 }}>
              <button className="lw-row" aria-pressed={on} onClick={() => setOpen(r.name)} aria-label={`${r.name}: middle ${Number.isNaN(r.mid) ? "unknown" : withUnit(r.mid, M.unit)}, ${r.runs.length} outings`}>
                <span className="lw-name">{r.name}</span>
                <div className="lw-plot" ref={i ? undefined : plot}>{w > 0 && <svg width={w} height={H + 6} aria-hidden="true">
                  {sx.ticks.map((t) => <line key={t} className="g" x1={sx(t)} x2={sx(t)} y1={6} y2={H + 6} />)}{i > 0 && <line x1={m0} x2={m0} y1={6} y2={H + 6} stroke="var(--ink-2)" strokeDasharray="3 4" />}
                  {!Number.isNaN(r.mid) && <path className="lw-tick" d={`M-5 0H5L1 7V${H + 6}H-1V7z`} style={{ transform: `translateX(${sx(r.mid)}px)` }} />}
                  {pts.map(([x, y], k) => <circle key={k} className="lw-dot" r={R} style={{ transform: `translate(${x}px, ${y + 6}px)` }} />)}
                </svg>}</div>
                <b className="lw-mid">{Number.isNaN(r.mid) ? "–" : withUnit(r.mid, M.unit === "%" ? "%" : "")}</b>
              </button>
            </li>); })}
          <li className="lw-story" style={{ order: order.indexOf(lawn.scenarios.indexOf(at)) * 2 + 2 }} aria-live="polite">
            <h3 className="k-h3">{at.name}</h3>
            <p className="lw-tale">{about} {say[0]}</p>
            <div className="lw-homes" role="img" aria-label={`${home} of ${at.runs.length} outings ended on the dock`}>{at.runs.map((r, i) => <i key={i} data-home={r.docked || undefined} />)}</div>
            <p>{say[1]}</p>
            <h4 className="k-h3">Minutes, on average</h4>
            <Share label={`Minutes by activity: ${at.name}`} unit="min" parts={ACTS.map((a) => ({ name: a.name, value: Math.round((acts[a.id] ?? 0) * 10) / 10, slot: a.slot }))} />
          </li>
        </ul>
      </Figure>
      <Rule most={base.holds_up_to_kpa} />
      <p className="k-note">The middle of the {base.runs.length} outings as designed is <Commentable as="span" look="inline" entity={M.entity}>{withUnit(rows[0].mid, M.unit)}</Commentable>. Every outing has its own lawn, its own weeds and its own bad luck. kPa says how firm the soil is: the more, the firmer.</p>
    </section>
  );
}
