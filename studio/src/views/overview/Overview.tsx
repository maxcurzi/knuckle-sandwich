/** The whole joint: pulled apart along its axis, with the stack of layers pointing at it, next to what was asked for and what came out. */
import { useCallback, useEffect, useRef, useState } from "react";
import {
  achieved, bands, clock, Commentable, ConfidenceMark, go, JointStage, LAYERS, MarginBars, num, plural, release, select, StatusMark, unitText, useArtifact, useDesign, useEntity,
  useStore, useThreads, weakest, withUnit, type DesignPoint, type JointScene, type Layout, type LayerId, type Manifest,
} from "../../kit";
import "./overview.css";

export function Overview() {
  const { manifest: m, info, variant } = useDesign();
  const [stage, setStage] = useState<JointScene | null>(null);
  const ready = useCallback((s: JointScene) => { setStage(s); return () => setStage(null); }, []);
  if (!m || !info) return null;
  return (
    <div className="ov k-scrollbar">
      <div className="ov-stage">
        <JointStage explode="auto" intro onReady={ready} padding={[0.03, 0.15]} label={`${info.title}, pulled apart along its axis`}>{stage && <Leaders stage={stage} />}</JointStage>
      </div>
      <div className="ov-text k-scrollbar">
        <header className="ov-head">
          <h1 className="k-h1">{info.title}</h1>
          <Commentable entity="req:brief" as="p" className="k-lead ov-brief">{m.intent.brief}</Commentable>
        </header>
        <Plate m={m} title={variant?.title || m.title} created={variant?.created || m.created} />
        <Before m={m} />
        <section className="k-section">
          <header><h2 className="k-h2">Asked for, and got</h2></header>
          <MarginBars rows={achieved(m).map((r) => ({ id: r.check?.id ?? r.id, label: r.label, wanted: `${r.sense === "max" ? "at most" : "at least"} ${withUnit(r.wanted, r.unit)}`, got: r.got == null ? "not known" : withUnit(r.got, r.unit), margin: r.margin, status: r.status }))} />
        </section>
        <Weak m={m} />
      </div>
    </div>
  );
}

/** What stands between this version and a joint on the bench. */
function Before({ m }: { m: Manifest }) {
  const r = release(m);
  const flags = useThreads().filter((t) => t.status !== "resolved" && t.messages.at(-1)?.kind === "flag");
  const todo = [...r.fails, ...r.unknowns];
  if (!todo.length && !r.broken.length && !flags.length) return null;
  return (
    <section className="k-section">
      <header><h2 className="k-h2">Before you build it</h2></header>
      <ul className="todo">
        {r.broken.map((b) => <li key={b.name}><StatusMark status="fail" bare /><div><b>The step “{b.name}” did not finish</b><p>{b.error}</p></div></li>)}
        {todo.map((c) => <Commentable as="li" look="row" key={c.id} entity={c.id}><StatusMark status={c.status} bare /><div><b>{c.title}</b><p>{c.status === "fail" ? <>{withUnit(c.value, c.unit)}, and the limit is {withUnit(c.limit, c.unit)}. {c.method}</> : c.method}</p></div></Commentable>)}
        {flags.filter((t) => !todo.some((c) => c.entities.includes(t.entity))).map((t) => <Commentable as="li" look="row" key={t.id} entity={t.entity}><StatusMark status="unknown" bare /><FlagText entity={t.entity} text={t.messages.at(-1)!.text} /></Commentable>)}
      </ul>
    </section>
  );
}
function FlagText({ entity, text }: { entity: string; text: string }) { const e = useEntity(entity); return <div><b>{e.title}</b><p>{text}</p></div>; }

/** The rating plate every motor carries, riveted on. */
function Plate({ m, title, created }: { m: Manifest; title: string; created: string }) {
  const size = useArtifact<DesignPoint>("sizing.json").data;
  const got = Object.fromEntries(achieved(m).map((a) => [a.key, a]));
  const ids = new Set(m.entities.map((e) => e.id));
  const cell = (label: string, v: string | null, unit: string, id: string, wide = false) => v != null && ({ label, v, unit, id, wide });
  const n = (k: string) => (got[k]?.got == null ? null : num(got[k].got!)), of = (k: string) => got[k]?.check?.id ?? `req:${k}`;
  const cells = [
    cell("Peak torque", n("torque_peak_nm"), "Nm", of("torque_peak_nm")), cell("Continuous torque", n("torque_cont_nm"), "Nm", of("torque_cont_nm")), cell("Speed under load", n("speed_min_rad_s"), "rad/s", of("speed_min_rad_s")),
    cell("Diameter × length", n("od_max_mm") && n("length_max_mm") ? `${n("od_max_mm")} × ${n("length_max_mm")}` : null, "mm", of("length_max_mm")), cell("Mass", n("mass_max_g"), "g", of("mass_max_g")), cell("Supply", num(m.intent.requirements.bus_v), "V", "req:bus_v"),
    cell("Gearbox", size ? `${num(size.ratio)} : 1` : null, size?.reducer_type ?? "", "param:reducer.ratio"), cell("Printing", m.metrics.print_h == null ? null : num(m.metrics.print_h), "h", ids.has("check:print.time") ? "check:print.time" : "param:print.layer_mm"),
    cell("Parts", n("bom_max_gbp") && `£${n("bom_max_gbp")}`, "", of("bom_max_gbp")),
  ].filter((c) => !!c);
  return (
    <div className="plate">
      <i /><i /><i /><i />
      <div className="plate-top"><b>{title}</b><span>{m.variant}{created ? `, ${clock(created)}` : ""}</span></div>
      <dl>{cells.map((c) => <Commentable key={c.label} entity={c.id} className="plate-c"><dt>{c.label}</dt><dd><b>{c.v}</b> {unitText(c.unit)}</dd></Commentable>)}</dl>
    </div>
  );
}

/** Estimates ranked by how much of the design leans on them: measure these first. */
function Weak({ m }: { m: Manifest }) {
  const w = weakest(m, 6);
  if (!w.length) return null;
  return (
    <section className="k-section">
      <header><h2 className="k-h2">Guesses that carry the most</h2></header>
      <p className="k-note" style={{ maxWidth: "56ch" }}>Nobody has measured these yet. They are ranked by how much of the design leans on them, so the first one is the first to put on the bench.</p>
      <ul className="weak">{w.map(({ e, reach, checks }) => (
        <Commentable as="li" look="row" key={e.id} entity={e.id}>
          <span><b>{e.title}</b><ConfidenceMark confidence={e.confidence} /></span>
          <span className="weak-v">{withUnit(e.value, e.unit)}</span>
          <button className="k-link weak-n" onClick={() => { select(e.id); useStore.setState({ panel: "knock" }); }}>{plural(reach, "thing leans", "things lean")} on it{checks > 0 && `, ${plural(checks, "check")}`}</button>
        </Commentable>
      ))}</ul>
    </section>
  );
}

/** Lines from each slab of the stack to its layer on the 3D joint. Drawn after every frame, straight into the SVG. On small screens: labels on the joint. */
function Leaders({ stage }: { stage: JointScene }) {
  const svg = useRef<SVGSVGElement>(null);
  const layout = useArtifact<Layout>("layout.json").data;
  const { manifest } = useDesign();
  const size = useArtifact<DesignPoint>("sizing.json").data;
  const [wide, setWide] = useState(() => matchMedia("(min-width: 861px)").matches);
  useEffect(() => { const q = matchMedia("(min-width: 861px)"), f = () => setWide(q.matches); q.addEventListener("change", f); return () => q.removeEventListener("change", f); }, []);
  const labels = useRef(new Map<LayerId, HTMLAnchorElement>());
  const have = bands(layout).filter((b) => b.mm != null || b.layer === "load").map((b) => b.layer);
  useEffect(() => {
    let over: string | null = null, busy = false;
    const draw = () => {
      const s = svg.current;
      if (!s) return;
      const box = s.getBoundingClientRect();
      if (!wide) {
        // spread the labels so they never sit on top of each other
        const L = have.map((id) => ({ id, p: stage.layerEdge(id, "right"), el: labels.current.get(id) })).filter((l) => l.p && l.el);
        let y = 2;
        for (const l of L) { const top = Math.max(y, Math.min(box.height - 30, l.p!.y - 12)); l.el!.style.transform = `translate(0, ${top}px)`; y = top + 27; const line = s.querySelector<SVGPathElement>(`[data-l="${l.id}"]`); const x1 = box.width - l.el!.offsetWidth - 14; line?.setAttribute("d", `M${x1} ${top + 12}L${l.p!.x + 4} ${l.p!.y}`); }
        return;
      }
      for (const id of have) {
        const line = s.querySelector<SVGPathElement>(`[data-l="${id}"]`), dot = s.querySelector<SVGCircleElement>(`[data-d="${id}"]`);
        const slab = document.querySelector<HTMLElement>(`.rail [data-slab="${id}"]`), p = stage.layerEdge(id, "left");
        if (!line || !dot) continue;
        const shown = !!slab && !!p;
        (line.parentNode as SVGElement).style.display = shown ? "" : "none";
        if (!shown) continue;
        const r = slab.getBoundingClientRect(), y0 = r.top + r.height / 2 - box.top, k = Math.max(26, p.x * 0.34);
        line.setAttribute("d", `M0 ${y0.toFixed(1)}H${(k * 0.45).toFixed(1)}L${k.toFixed(1)} ${p.y.toFixed(1)}H${(p.x - 7).toFixed(1)}`);
        dot.setAttribute("cx", (p.x - 5).toFixed(1)); dot.setAttribute("cy", p.y.toFixed(1));
      }
    };
    // pointing at a slab lights up its parts, and the other way round
    const off = useStore.subscribe((st) => {
      if (busy || st.hover === over) return;
      busy = true; over = st.hover;
      const id = over?.startsWith("layer:") ? (over.slice(6) as LayerId) : over ? stage.nodes.get(over)?.layer ?? null : null;
      svg.current?.querySelectorAll<SVGElement>("[data-g]").forEach((g) => g.classList.toggle("on", g.dataset.g === id));
      if (over?.startsWith("layer:")) { const mine = new Set(stage.partsIn(id!)); stage.setTint((x) => (mine.has(x) ? "hover" : "none")); }
      busy = false;
    });
    stage.onDraw.add(draw); draw();
    const ro = new ResizeObserver(draw); if (svg.current) ro.observe(svg.current); const rail = document.querySelector(".rail"); if (rail) ro.observe(rail);
    return () => { stage.onDraw.delete(draw); off(); ro.disconnect(); };
  }, [stage, have.join(), wide]);
  const fact: Partial<Record<LayerId, string>> = {
    reducer: size ? `${num(size.ratio)} : 1` : "", motor: size ? `${num(size.i_cont_a)} A` : "", cap: manifest?.metrics.print_h ? `${num(manifest.metrics.print_h)} h` : "", output: manifest?.metrics.torque_peak_nm ? `${num(manifest.metrics.torque_peak_nm)} Nm` : "",
  };
  return (
    <>
      <svg className="leaders" ref={svg} aria-hidden="true">{have.map((id) => <g key={id} data-g={id}><path data-l={id} />{wide && <circle data-d={id} r="4" />}</g>)}</svg>
      {!wide && <div className="leader-labels">{LAYERS.filter((l) => have.includes(l.id)).map((l) => <a key={l.id} ref={(el) => { if (el) labels.current.set(l.id, el); else labels.current.delete(l.id); }} href="#" onClick={(e) => { e.preventDefault(); go({ view: l.id }); }}><b>{l.word}</b>{fact[l.id] && <span>{fact[l.id]}</span>}</a>)}</div>}
    </>
  );
}
