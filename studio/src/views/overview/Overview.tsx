/** The whole thing, lying on the page: a joint cut into its layers, anything else in one piece until somebody takes it apart. Around it: what was asked for, what came out, and what stands between it and the bench. */
import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import {
  achieved, clock, given, routeHref, viewAt, Commentable, ConfidenceMark, go, JointName, JointStage, KIND, LAYERS, layersNamed, limitText, MarginBars, num, Plain, Plate, plural, release, room, roomText, select, StatusMark, troubled, useArtifact, useDesign, useEntity,
  useManifest, useStore, useThreads, weakest, withUnit, type Check, type DesignPoint, type JointScene, type LayerId, type Manifest, type MarginRow,
} from "../../kit";
import { scribble } from "../../skins/engine/paper";
import { useLook } from "../../skins/look";
import { RoundsNow } from "../../shell/Rounds";
import { useLayerStatus, worstOf } from "../../shell/Stack";
import { verdict } from "../../shell/Band";
import "./overview.css";

export function Overview() {
  const { manifest: m, info, variant } = useDesign();
  const [stage, setStage] = useState<JointScene | null>(null), hero = useLook((s) => s.skin.hero);
  const ready = useCallback((s: JointScene) => { setStage(s); return () => setStage(null); }, []);
  // a design that opens in one piece: its problems shine through it, each at the part it is about, and a tap takes it apart
  const small = useSmall(), whole = !!KIND.stage.whole, [apart, setApart] = useState(false), [spot, setSpot] = useState<string[] | null>(null);
  const trouble = useMemo(() => (whole && m ? troubled(m) : null), [whole, m]), glow = useMemo(() => trouble && new Map([...trouble].flatMap(([id, cs]) => alike(id, m!).map((x): [string, number] => [x, Math.max(...cs.map(heat))]))), [trouble]);
  const onApart = useCallback((a: boolean) => { setApart(a); setSpot(null); }, []);
  const before = useManifest(variant?.parent && variant.id === info?.head ? variant.parent : undefined);
  if (!m || !info) return null;
  const rel = release(m), v = verdict(rel) as Omit<ReturnType<typeof verdict>, "tone"> & { tone: "fail" | "warn" | "pass" | "idle" }, waiting = info.variants.filter((x) => x.id !== info.head && x.status === "proposed"), worst = rel.fails[0], ask = rel.over[0] ?? rel.unknowns[0];
  const proposal = waiting.length > 0 && <><b>{plural(waiting.length, "proposal")} waiting</b><span>{waiting[0].title}</span></>, look = () => { const t = waiting[0]; go({ variant: t.id, vs: t.parent || info.head }); };
  return (
    <div className="ov k-scrollbar">
      <section className={`ov-hero hero-${hero.stamp}`} aria-label={info.title}>
        <h1 className="sr-only">{info.title}</h1>
        <div className="ov-stage" style={{ ["--hero-turn" as string]: `${hero.turn}deg` } as CSSProperties}>
          <JointStage hero rig whole={whole} glow={glow ?? undefined} onApart={onApart} explode={KIND.stage.hero ?? hero.explode} intro onReady={ready} padding={whole && !apart && !small ? [hero.pad[0] - 0.05, 0.19, hero.shift + 0.1] : [hero.pad[0], hero.pad[1], hero.shift]} controls={["explode", "section", "xray", "spin"]} label={whole ? info.title : `${info.title}, cut into its layers`}>
            {stage && (!whole || apart) && <Marks stage={stage} fail={whole ? undefined : worst} />}
            {stage && trouble && !apart && <Spots stage={stage} trouble={trouble} on={spot} onPick={setSpot} />}
          </JointStage>
        </div>
        <JointName name={info.title} className="ov-name" />
        {v.tone !== "idle" && (hero.stamp !== "pass" || v.tone === "pass") && <Stamp tone={v.tone} say={v.word} strip={hero.stamp === "strip"} />}
        {spot && trouble ? <Trouble ids={spot} trouble={trouble} onClose={() => setSpot(null)} /> : worst ? <Shout c={worst} more={rel.fails.length - 1} /> : v.tone === "warn" && ask && <Shout c={ask} more={rel.over.length + rel.unknowns.length - 1} />}
        {proposal && <button className="ov-wait" onClick={look}><Plate as="span" role="talk" seed="wait" hold={false}>{proposal}</Plate></button>}
      </section>
      <div className="ov-text">
        <RoundsNow />
        <Plate role="note" as="article" className="ov-brief" seed="brief"><Commentable entity="req:brief" as="p">{m.intent.brief}</Commentable><Given m={m} /></Plate>
        {/* where the joint is small, nothing may lie on it: the proposal waits here instead */}
        {proposal && <button className="ov-wait-row" onClick={look}><Plate as="span" role="talk" seed="wait2" hold={false}>{proposal}</Plate></button>}
        <Plate as="section" seed="asked" className="ov-sheet ov-asked" hold={false}>
          <header className="ov-h"><h2 className="k-h2">Asked for, and got</h2><p className="k-note">{variant?.title && variant.title !== info.title ? `${variant.title}. ` : ""}Calculated, nothing measured yet</p></header>
          <MarginBars rows={rows(m, before)} />
          <Assumed m={m} />
        </Plate>
        <Before m={m} />
        <Weak m={m} />
        <Facts m={m} created={variant?.created || m.created} />
      </div>
    </div>
  );
}

function useSmall() {
  const [small, set] = useState(() => matchMedia("(max-width: 860px)").matches);
  useEffect(() => { const q = matchMedia("(max-width: 860px)"), f = () => set(q.matches); q.addEventListener("change", f); return () => q.removeEventListener("change", f); }, []);
  return small;
}

/** How brightly a failing check glows: a near miss faintly, one that is off by half its limit or more in full. */
const heat = (c: Check) => 0.5 + 0.5 * Math.min(1, Math.abs(c.margin ?? 1) / 0.5);
/** One of several alike, such as the first of four fins, stands for all of them. */
const alike = (id: string, m: Manifest) => { const stem = id.match(/^(.*_)\d+$/)?.[1]; return stem ? m.entities.map((e) => e.id).filter((x) => x.startsWith(stem) && /^\d+$/.test(x.slice(stem.length))) : [id]; };
/** The first of four fins speaks for "Steel fins". */
function useNames() {
  const m = useDesign().manifest!, title = new Map(m.entities.map((e) => [e.id, e.title]));
  return (id: string) => { const t = title.get(id) ?? id.slice(id.indexOf(":") + 1); return alike(id, m).length > 1 ? t.replace(/ \d+$/, "s") : t; };
}
/** The places that glow, as buttons that ride on the model. Places closer together than a fingertip share one. */
function Spots({ stage, trouble, on, onPick }: { stage: JointScene; trouble: Map<string, Check[]>; on: string[] | null; onPick: (ids: string[] | null) => void }) {
  const [groups, setGroups] = useState<string[][]>([]), els = useRef(new Map<string, HTMLButtonElement>()), names = useNames();
  useEffect(() => {
    let last = "";
    const place = () => {
      const at: { ids: string[]; x: number; y: number }[] = [];
      for (const id of trouble.keys()) {
        const b = stage.partBox(id); if (!b) continue;
        const x = (b.x0 + b.x1) / 2, y = (b.y0 + b.y1) / 2, near = at.find((g) => Math.hypot(g.x - x, g.y - y) < 46);
        if (near) { near.x = (near.x * near.ids.length + x) / (near.ids.length + 1); near.y = (near.y * near.ids.length + y) / (near.ids.length + 1); near.ids.push(id); } else at.push({ ids: [id], x, y });
      }
      const key = at.map((g) => g.ids.join()).join(";");
      if (key !== last) { last = key; setGroups(at.map((g) => g.ids)); }
      for (const g of at) { const el = els.current.get(g.ids.join()); if (el) el.style.transform = `translate(${Math.round(g.x)}px, ${Math.round(g.y)}px) translate(-50%, -50%)`; }
    };
    stage.onDraw.add(place); place(); stage.invalidate();
    return () => { stage.onDraw.delete(place); };
  }, [stage, trouble, groups]);
  return <>{groups.map((ids) => {
    const n = ids.reduce((a, id) => a + trouble.get(id)!.length, 0), k = ids.join(), open = on?.join() === k;
    return <button key={k} ref={(el) => { if (el) els.current.set(k, el); else els.current.delete(k); }} className="ov-spot" aria-pressed={open} onClick={() => onPick(open ? null : ids)} aria-label={`${plural(n, "problem")} at ${ids.map(names).join(", ")}`}><span>{n}</span></button>;
  })}</>;
}
/** What is wrong at one of the glowing places. Each line opens the check it is about. */
function Trouble({ ids, trouble, onClose }: { ids: string[]; trouble: Map<string, Check[]>; onClose: () => void }) {
  const names = useNames();
  return (
    <Plate as="section" className="ov-trouble" seed="trouble" hold={false} aria-live="polite">
      <button className="ov-trouble-x" onClick={onClose} aria-label="Close">×</button>
      <div className="ov-trouble-in k-scrollbar">{ids.map((id) => (
        <div key={id}>
          <h2 className="k-h2">{names(id)}</h2>
          <ul>{trouble.get(id)!.map((c) => <li key={c.id}><button onClick={() => select(c.id)}><StatusMark status={c.status} bare /><span><b>{c.title}</b>{c.value != null && c.limit != null && <span>{withUnit(c.value, c.unit)}, {limitText(c)}</span>}</span></button></li>)}</ul>
        </div>
      ))}</div>
    </Plate>
  );
}

/** Failing checks first, whatever they are about, then the requirements in the order they were asked. */
function rows(m: Manifest, before?: Manifest): MarginRow[] {
  const old = before ? new Map(achieved(before).map((a) => [a.key, a])) : null, asked = achieved(m), named = new Set(asked.map((a) => a.check?.id));
  const fails: MarginRow[] = release(m).fails.filter((c) => !named.has(c.id)).slice(0, 4).map((c) => ({ id: c.id, label: c.title, wanted: limitText(c), got: withUnit(c.value, c.unit), margin: c.margin, room: room(c)?.text, status: c.status }));
  return [...fails, ...asked.map((r): MarginRow => {
    const o = old?.get(r.key), was = o?.got != null && r.got != null && num(o.got) !== num(r.got) ? withUnit(o.got, r.unit) : undefined;
    return { id: r.check?.id ?? r.id, label: r.label, wanted: `${r.sense === "max" ? "at most" : "at least"} ${withUnit(r.wanted, r.unit)}`, got: r.got == null ? "not known" : withUnit(r.got, r.unit), margin: r.margin, room: room({ value: r.got, limit: r.wanted, sense: r.sense, unit: r.unit, margin: r.margin })?.text, status: r.status, was, note: r.check?.confidence === "estimate" || r.assumed ? <span className="ov-row-note">{r.assumed && <em>Not in the brief</em>}{r.check?.confidence === "estimate" && <ConfidenceMark confidence="estimate" />}</span> : undefined };
  })];
}

/** What the brief states as a fact, so that there is nothing to compare: four jars, a 12 V supply. */
function Given({ m }: { m: Manifest }) {
  const g = given(m);
  return !g.length ? null : <ul className="ov-given" aria-label="Given">{g.map((a) => <Commentable as="li" look="inline" key={a.key} entity={`req:${a.key}`}>{a.label || a.key} <b>{withUnit(a.wanted, a.unit)}</b></Commentable>)}</ul>;
}
/** The brief never says everything. What Knuckle filled in for itself has to be seen, because the engineer may want something else. */
function Assumed({ m }: { m: Manifest }) {
  const a = m.asks.filter((x) => x.assumed);
  if (!a.length) return null;
  return (
    <details className="todo-more ov-assumed"><summary>{a.length === 1 ? "One of these is not in the brief" : `${plural(a.length, "of these", "of these")} are not in the brief`}. Knuckle assumed {a.length === 1 ? "it" : "them"}</summary>
      <ul className="todo">{a.map((x) => <Commentable as="li" look="row" key={x.key} entity={`req:${x.key}`}><i /><div><b>{x.label || x.key}, {x.sense === "max" ? "at most " : x.sense === "min" ? "at least " : ""}{withUnit(x.wanted, x.unit)}</b>{x.note && <p>{x.note}</p>}</div></Commentable>)}</ul>
    </details>
  );
}

/** The one result that decides, as loud as it gets. */
function Shout({ c, more }: { c: Check; more: number }) {
  const known = c.value != null && c.limit != null;
  // a sign that belongs to the figure stays with it; a word such as Nm goes on the small line
  const whole = known ? withUnit(c.value, c.unit) : "", sign = whole.match(/[°%]$/)?.[0] ?? "", unit = whole.replace(/^[−\d.,×⁰-⁹⁻]+\s?/, "").replace(/^[°%]$/, "");
  const small = [unit, c.sense !== "info" && limitText(c)].filter(Boolean).join(", ");
  return (
    <button className="ov-shout" onClick={() => select(c.id)} aria-label={`${c.title}. Talk about it`}>
      <Plate as="span" role="shout" tone={c.status} seed="shout" hold={false}>
        <span className="ov-shout-t"><StatusMark status={c.status} bare /><span>{c.title}</span></span>
        {known && <><b>{num(c.value!)}{sign}</b><span className="ov-shout-l">{small}</span></>}
        {more > 0 && <span className="ov-shout-m">and {more} more</span>}
      </Plate>
    </button>
  );
}
/** The verdict once more, for show. The one that counts is at the top of the screen, in plain words. */
function Stamp({ tone, say, strip }: { tone: "pass" | "warn" | "fail"; say: string; strip: boolean }) {
  const w = useLook((s) => s.skin.words.stamp[tone]);
  return strip ? <Plate role="shout" tone={tone} className="ov-strip" seed="strip" hold={false} aria-hidden="true" cut={{ edges: "ctct", lean: [0, 0, 0, 0, 0, 0, 0, 0] }}><b>{w}</b><span>{say}</span></Plate> : <span className={`ov-stamp tone-${tone}`} aria-hidden="true">{w}</span>;
}

/** What stands between this version and a thing on the bench. */
function Before({ m }: { m: Manifest }) {
  const r = release(m), flags = useThreads().filter((t) => t.status !== "resolved" && t.messages.at(-1)?.kind === "flag"), todo = [...r.fails, ...r.over, ...r.unknowns];
  if (!todo.length && !r.broken.length && !flags.length && !r.warns.length) return null;
  return (
    <Plate as="section" seed="before" className="ov-sheet" hold={false}>
      <header className="ov-h"><h2 className="k-h2">Before you build it</h2></header>
      <ul className="todo">
        {r.broken.map((b) => <li key={b.name}><StatusMark status="fail" bare /><div><b>The step “{b.name}” did not finish</b><p>{b.error}</p></div></li>)}
        {todo.map((c) => <Todo key={c.id} c={c} loud={c.status !== "unknown"} />)}
        {flags.filter((t) => !todo.some((c) => c.entities.includes(t.entity))).map((t) => <Commentable as="li" look="row" key={t.id} entity={t.entity}><StatusMark status="unknown" bare /><FlagText entity={t.entity} text={t.messages.at(-1)!.text} /></Commentable>)}
      </ul>
      {r.warns.length > 0 && <details className="todo-more"><summary>{todo.length ? `${plural(r.warns.length, "more warning")} worth reading` : `${plural(r.warns.length, "warning")} worth reading`}, all within limits</summary><ul className="todo">{r.warns.map((c) => <Todo key={c.id} c={c} />)}</ul></details>}
    </Plate>
  );
}
/** `loud`: the number is on the wrong side of its limit, so it comes before the words. */
const Todo = ({ c, loud }: { c: Check; loud?: boolean }) => <Commentable as="li" look="row" entity={c.id}><StatusMark status={c.status} bare /><div><b>{c.title}</b>{loud && c.value != null && c.limit != null && <p className="todo-n">{withUnit(c.value, c.unit)}, {limitText(c)}: {roomText(c)}</p>}<p><Plain c={c} /></p></div></Commentable>;
function FlagText({ entity, text }: { entity: string; text: string }) { const e = useEntity(entity); return <div><b>{e.title}</b><p>{text}</p></div>; }

/** What the table above does not say. */
function Facts({ m, created }: { m: Manifest; created: string }) {
  const size = useArtifact<DesignPoint>("sizing.json").data;
  const f: [string, string, string][] = [...KIND.short(m, size), ["Version", m.variant, `design:${m.design}`]];
  return <Plate as="section" role="card" seed="facts" className="ov-facts" hold={false}><h2 className="sr-only">In short</h2><dl>{f.map(([k, v, id]) => <Commentable key={k} entity={id} look="row" className="ov-fact"><dt>{k}</dt><dd>{v}</dd></Commentable>)}</dl>{created && <p className="k-note">Built {clock(created)}</p>}<Behind m={m} /></Plate>;
}
/** How much of it rests on engineering tools, and how much on the formulas in the design itself. */
function Behind({ m }: { m: Manifest }) {
  const runs = m.entities.filter((e) => e.id.startsWith("run:"));
  if (m.kind !== "open" || !m.checks.length) return null;
  const by = new Set(runs.map((e) => e.note.split(",")[0].trim()).filter(Boolean)), on = m.checks.filter((c) => c.evidence.startsWith("run:")).length;
  return (
    <p className="ov-behind">{!runs.length ? "No engineering tool was used. Every number comes from the formulas in the design itself." : <><b>{plural(runs.length, "run")} of engineering tools</b> stand{runs.length === 1 ? "s" : ""} behind it: {[...by].join(", ")}. {on ? `${plural(on, "check")} ${on === 1 ? "rests" : "rest"} on ${runs.length === 1 ? "it" : "them"}, the others on formulas in the design` : "No check names one of them as its evidence"}. <a className="k-link" href={routeHref({ view: viewAt("evidence"), vs: undefined })}>What the tools said</a></>}</p>
  );
}

/** Estimates ranked by how much of the design leans on them: measure these first. */
function Weak({ m }: { m: Manifest }) {
  const w = weakest(m, 5);
  if (!w.length) return null;
  return (
    <Plate as="section" seed="weak" className="ov-sheet" hold={false}>
      <header className="ov-h"><h2 className="k-h2">Guesses that carry the most</h2></header>
      <p className="k-note" style={{ maxWidth: "56ch" }}>Nobody has measured these yet. They are ranked by how much of the design leans on them, so start measuring at the top.</p>
      <ul className="weak">{w.map(({ e, reach, checks }) => (
        <Commentable as="li" look="row" key={e.id} entity={e.id}>
          <span className="weak-t"><b>{e.title}</b><ConfidenceMark confidence={e.confidence} source={e.source} /></span>
          <span className={`weak-v ${typeof e.value === "string" ? "word" : ""}`}>{withUnit(e.value, e.unit)}</span>
          <button className="k-link weak-n" onClick={() => { select(e.id); useStore.setState({ panel: "knock" }); }}>{plural(reach, "thing leans", "things lean")} on it{checks > 0 && `, ${plural(checks, "check")}`}</button>
        </Commentable>
      ))}</ul>
    </Plate>
  );
}

/** Drawn over the live model after every frame: the marker ring around what fails, and on a small screen a tag on every slice. */
function Marks({ stage, fail }: { stage: JointScene; fail?: Check }) {
  const ring = useRef<SVGPathElement>(null), tags = useRef(new Map<LayerId, HTMLAnchorElement>()), st = useLayerStatus(), lit = useLook((s) => s.skin.hero.lit), small = useSmall();
  const part = fail?.entities.find((e) => e.startsWith("part:") || e.startsWith("module:")), on = fail ? layersNamed(fail)[0] ?? null : null;
  useEffect(() => {
    let last = "";
    const draw = () => {
      if (ring.current) {
        const n = part ? stage.nodes.get(part) : undefined, b = part || on ? stage.layerBox(n?.slice ?? on!) : null;
        // the ring goes round the part where it can be seen, round its layer where it is hidden inside
        let r = b && { cx: (b.x0 + b.x1) / 2, cy: b.y0 + (b.y1 - b.y0) * 0.6, rx: (b.x1 - b.x0) / 2 + 14, ry: (b.y1 - b.y0) * 0.42 };
        if (n && lit === "part" && stage.explode > 0.2) { const c = stage.project([0, 0, n.box.max.z], n.id), e = stage.project([n.box.max.x, 0, n.box.max.z], n.id), R = Math.max(30, Math.hypot(e.x - c.x, e.y - c.y) * 1.5); r = { cx: c.x, cy: c.y, rx: R, ry: R * 0.62 }; }
        const k = r ? [r.cx, r.cy, r.rx, r.ry].map((v) => Math.round(v / 2) * 2).join() : "";
        if (k !== last) { last = k; if (r) ring.current.setAttribute("d", scribble(r.cx, r.cy, r.rx, r.ry, 5)); else ring.current.removeAttribute("d"); }
      }
      if (tags.current.size) {
        const { clientWidth: w, clientHeight: h } = stage.canvas, at = LAYERS.flatMap((l) => {
          const el = tags.current.get(l.id), b = stage.layerBox(l.id); if (el) el.style.visibility = b ? "" : "hidden";
          return el && b ? [{ el, b, y: Math.min(h - 54, l.id === "load" && KIND.id !== "open" ? b.y1 - 46 : (b.y0 + b.y1) / 2 - 20) }] : [];
        });
        // from the top down as they lie on the screen, each at its slice or right below the tag before; what lies to the left has its tag on the left, where it covers nothing
        const x0 = Math.min(...at.map((t) => t.b.x0)), x1 = Math.max(...at.map((t) => t.b.x1)), free = { left: 112, right: 112 };
        for (const { el, b, y } of at.sort((p, q) => p.y - q.y)) {
          const side = (b.x0 + b.x1) / 2 < x0 + (x1 - x0) / 3 ? "left" : "right", top = Math.max(free[side], y); free[side] = top + 46;
          el.style.transform = `translate(${side === "left" ? Math.max(4, b.x0 + 10 - el.offsetWidth) : Math.min(w - el.offsetWidth - 4, b.x1 - 10)}px, ${top}px)`;
        }
      }
    };
    stage.onDraw.add(draw); draw();
    return () => { stage.onDraw.delete(draw); };
  }, [stage, part, on, small, lit]);
  return (
    <>
      <svg className="ov-ring" aria-hidden="true"><path ref={ring} /></svg>
      {small && <nav className="ov-tags" aria-label="Layers">{LAYERS.map((l) => { const w = worstOf(st[l.id]); return <a key={l.id} ref={(el) => { if (el) tags.current.set(l.id, el); else tags.current.delete(l.id); }} href="#" onClick={(e) => { e.preventDefault(); go({ view: l.id }); }}>{w && <StatusMark status={w[0]} bare />}{l.word}</a>; })}</nav>}
    </>
  );
}
