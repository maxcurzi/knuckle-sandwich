/** The whole joint, cut into its layers and lying on the page: what was asked for, what came out, and what stands between it and the bench. */
import { useCallback, useEffect, useRef, useState, type CSSProperties } from "react";
import {
  achieved, clock, Commentable, ConfidenceMark, go, JointName, JointStage, KIND, LAYERS, layersNamed, limitText, MarginBars, num, Plain, Plate, plural, release, room, roomText, select, StatusMark, useArtifact, useDesign, useEntity,
  useManifest, useStore, useThreads, weakest, withUnit, type Check, type DesignPoint, type JointScene, type LayerId, type Manifest, type MarginRow,
} from "../../kit";
import { scribble } from "../../skins/engine/paper";
import { useLook } from "../../skins/look";
import { useLayerStatus, worstOf } from "../../shell/Stack";
import { verdict } from "../../shell/Band";
import "./overview.css";

export function Overview() {
  const { manifest: m, info, variant } = useDesign();
  const [stage, setStage] = useState<JointScene | null>(null), hero = useLook((s) => s.skin.hero);
  const ready = useCallback((s: JointScene) => { setStage(s); return () => setStage(null); }, []);
  const before = useManifest(variant?.parent && variant.id === info?.head ? variant.parent : undefined);
  if (!m || !info) return null;
  const rel = release(m), v = verdict(rel) as Omit<ReturnType<typeof verdict>, "tone"> & { tone: "fail" | "warn" | "pass" | "idle" }, waiting = info.variants.filter((x) => x.id !== info.head && x.status === "proposed"), worst = rel.fails[0], ask = rel.over[0] ?? rel.unknowns[0];
  const proposal = waiting.length > 0 && <><b>{plural(waiting.length, "proposal")} waiting</b><span>{waiting[0].title}</span></>, look = () => { const t = waiting[0]; go({ variant: t.id, vs: t.parent || info.head }); };
  return (
    <div className="ov k-scrollbar">
      <section className={`ov-hero hero-${hero.stamp}`} aria-label={info.title}>
        <h1 className="sr-only">{info.title}</h1>
        <div className="ov-stage" style={{ ["--hero-turn" as string]: `${hero.turn}deg` } as CSSProperties}>
          <JointStage hero rig explode={KIND.stage.hero ?? hero.explode} intro onReady={ready} padding={[hero.pad[0], hero.pad[1], hero.shift]} controls={["explode", "section", "xray", "spin"]} label={`${info.title}, cut into its layers`}>
            {stage && <Marks stage={stage} fail={worst} />}
          </JointStage>
        </div>
        <JointName name={info.title} className="ov-name" />
        {v.tone !== "idle" && (hero.stamp !== "pass" || v.tone === "pass") && <Stamp tone={v.tone} say={v.word} strip={hero.stamp === "strip"} />}
        {worst ? <Shout c={worst} more={rel.fails.length - 1} /> : v.tone === "warn" && ask && <Shout c={ask} more={rel.over.length + rel.unknowns.length - 1} />}
        {proposal && <button className="ov-wait" onClick={look}><Plate as="span" role="talk" seed="wait" hold={false}>{proposal}</Plate></button>}
      </section>
      <div className="ov-text">
        <Plate role="note" as="article" className="ov-brief" seed="brief"><Commentable entity="req:brief" as="p">{m.intent.brief}</Commentable></Plate>
        {/* where the joint is small, nothing may lie on it: the proposal waits here instead */}
        {proposal && <button className="ov-wait-row" onClick={look}><Plate as="span" role="talk" seed="wait2" hold={false}>{proposal}</Plate></button>}
        <Plate as="section" seed="asked" className="ov-sheet ov-asked" hold={false}>
          <header className="ov-h"><h2 className="k-h2">Asked for, and got</h2><p className="k-note">{variant?.title && variant.title !== info.title ? `${variant.title}. ` : ""}Worked out, not measured</p></header>
          <MarginBars rows={rows(m, before)} />
        </Plate>
        <Before m={m} />
        <Weak m={m} />
        <Facts m={m} created={variant?.created || m.created} />
      </div>
    </div>
  );
}

/** Failing checks first, whatever they are about, then the requirements in the order they were asked. */
function rows(m: Manifest, before?: Manifest): MarginRow[] {
  const old = before ? new Map(achieved(before).map((a) => [a.key, a])) : null, asked = achieved(m), named = new Set(asked.map((a) => a.check?.id));
  const fails: MarginRow[] = release(m).fails.filter((c) => !named.has(c.id)).slice(0, 4).map((c) => ({ id: c.id, label: c.title, wanted: limitText(c), got: withUnit(c.value, c.unit), margin: c.margin, room: room(c)?.text, status: c.status }));
  return [...fails, ...asked.map((r): MarginRow => {
    const o = old?.get(r.key), was = o?.got != null && r.got != null && num(o.got) !== num(r.got) ? withUnit(o.got, r.unit) : undefined;
    return { id: r.check?.id ?? r.id, label: r.label, wanted: `${r.sense === "max" ? "at most" : "at least"} ${withUnit(r.wanted, r.unit)}`, got: r.got == null ? "not known" : withUnit(r.got, r.unit), margin: r.margin, room: room({ value: r.got, limit: r.wanted, sense: r.sense, unit: r.unit, margin: r.margin })?.text, status: r.status, was, note: r.check?.confidence === "estimate" ? <ConfidenceMark confidence="estimate" /> : undefined };
  })];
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

/** What stands between this version and a joint on the bench. */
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
  return <Plate as="section" role="card" seed="facts" className="ov-facts" hold={false}><h2 className="sr-only">In short</h2><dl>{f.map(([k, v, id]) => <Commentable key={k} entity={id} look="row" className="ov-fact"><dt>{k}</dt><dd>{v}</dd></Commentable>)}</dl>{created && <p className="k-note">Built {clock(created)}</p>}</Plate>;
}

/** Estimates ranked by how much of the design leans on them: measure these first. */
function Weak({ m }: { m: Manifest }) {
  const w = weakest(m, 5);
  if (!w.length) return null;
  return (
    <Plate as="section" seed="weak" className="ov-sheet" hold={false}>
      <header className="ov-h"><h2 className="k-h2">Guesses that carry the most</h2></header>
      <p className="k-note" style={{ maxWidth: "56ch" }}>Nobody has measured these yet. They are ranked by how much of the design leans on them, so the first one is the first to put on the bench.</p>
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

/** Drawn over the live joint after every frame: the marker ring around what fails, and on a small screen a tag on every slice. */
function Marks({ stage, fail }: { stage: JointScene; fail?: Check }) {
  const ring = useRef<SVGPathElement>(null), tags = useRef(new Map<LayerId, HTMLAnchorElement>()), st = useLayerStatus(), lit = useLook((s) => s.skin.hero.lit), [small, setSmall] = useState(() => matchMedia("(max-width: 860px)").matches);
  useEffect(() => { const q = matchMedia("(max-width: 860px)"), f = () => setSmall(q.matches); q.addEventListener("change", f); return () => q.removeEventListener("change", f); }, []);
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
          return el && b ? [{ el, b, y: Math.min(h - 54, l.id === "load" ? b.y1 - 46 : (b.y0 + b.y1) / 2 - 20) }] : [];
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
