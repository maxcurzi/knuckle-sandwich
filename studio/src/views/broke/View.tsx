import { useMemo, type ReactNode } from "react";
import { Commentable, EntityLink, go, hours, JointStage, LayerArt, layerById, layerOf, money, num, Plate, plural, routeHref, StatusMark, useArtifact, useDesign, useEntity, useRoute, withUnit, hasFile } from "../../kit";
import { readRepair, type Fault, type Repair, type Symptom } from "./repair";
import "./broke.css";

const CHANCE = { common: "Usually this", possible: "Sometimes this", rare: "Seldom this" } as const, PIPS = { common: 3, possible: 2, rare: 1 } as const;
const minutes = (m: number | null) => (m == null ? "not timed" : m >= 90 ? hours(m * 60) : `${num(m)} min`);
/** The plan names things by id; people read titles. A module of the plan is not an element of the model, so it is not a link. */
function Named({ id, r }: { id: string; r: Repair }) { const m = r.modules.find((x) => x.id === id); return m ? <>{m.title.charAt(0).toLowerCase() + m.title.slice(1)}</> : /^[a-z]+:/.test(id) ? <EntityLink id={id} /> : <>{id}</>; }
const Listed = ({ of }: { of: ReactNode[] }) => <>{of.map((x, i) => <span key={i}>{i > 0 && ", "}{x}</span>)}</>;

export default function Broke() {
  const { manifest: m } = useDesign(), { at } = useRoute(), has = hasFile(m, "repair.json"), file = useArtifact<unknown>("repair.json");
  const r = useMemo(() => (file.data ? readRepair(file.data) : null), [file.data]);
  if (!has || (!r && !file.loading)) return (
    <div className="page br-none"><div className="k-empty"><b>There is no repair plan for this version yet.</b>
      <p className="k-prose">It is written by the step “Guide”, together with the assembly instructions: which parts are likely to fail, how to notice it, and how long each swap takes. {has ? `The file is there but could not be read: ${file.error}` : "This version was built without it."}</p>
      <a className="k-btn small solid" href={routeHref({ view: "cap", at: undefined })}>Go to the assembly guide</a></div></div>
  );
  if (!r) return <div className="page"><p className="k-note">Loading…</p></div>;
  // "~<fault>" alone opens a swap without a symptom: from a part that is worn on purpose, for example
  const [sid, fid] = (at ?? "").split("~"), s = r.symptoms.find((x) => x.id === sid) ?? (fid ? r.symptoms.find((x) => x.likely[0]?.fault === fid) ?? r.symptoms.find((x) => x.likely.some((l) => l.fault === fid)) : undefined);
  return s ? <OneSymptom r={r} s={s} fault={r.faults.find((f) => f.id === fid) ?? r.faults.find((f) => f.id === s.likely[0]?.fault)} /> : <Symptoms r={r} />;
}

function Symptoms({ r }: { r: Repair }) {
  return (
    <div className="page br">
      <section className="br-ask">
        <h2 className="k-h2">What do you notice?</h2>
        {!r.symptoms.length && <p className="k-note">The plan lists no symptoms.</p>}
        <ul className="br-grid">{r.symptoms.map((s) => {
          const f = r.faults.find((x) => x.id === s.likely[0]?.fault);
          return <li key={s.id}><Plate as="button" role="card" hold={false} seed={s.id} className="br-sym" onClick={() => go({ at: s.id })}>
            <b>{s.title}</b><span>{s.notice}</span>
            {s.stop && <span className="br-stop-tag"><StatusMark status="warn" bare />Stop first</span>}
            {f && <LayerArt layer={layerOf({ id: f.part, domain: "" })} className="br-art" />}
          </Plate></li>;
        })}</ul>
      </section>
      {r.fuse && <Plate as="section" role="dark" seed="fuse" className="br-fuse">
        <h2 className="k-h2">This one is meant to break</h2>
        <p><EntityLink id={r.fuse.part} />{r.fuse.breaks != null && <> gives way at about <b>{withUnit(r.fuse.breaks, "Nm")}</b></>}{r.fuse.protects.length > 0 && <>, before {r.fuse.protects.map((p, i) => <span key={p}>{i > 0 && (i === r.fuse!.protects.length - 1 ? " and " : ", ")}<EntityLink id={p} /></span>)} can</>}.</p>
        <p className="br-basis">{r.fuse.why}{r.fuse.basis && ` How we know: ${r.fuse.basis}`}</p>
      </Plate>}
      <div className="br-two">
        {r.modules.length > 0 && <section className="k-section"><header><h2 className="k-h2">Out in one piece</h2></header>
          <div className="k-scroll"><table className="k-table"><thead><tr><th>Module</th><th className="n">Screws</th><th className="n">Time to take out</th></tr></thead><tbody>{r.modules.map((m) => <tr key={m.id}><td><b>{m.title}</b><span className="k-note br-block">{m.connectors.length ? `Unplug: ${m.connectors.join(", ")}` : "Nothing to unplug"}</span></td><td className="n">{m.screws ?? "–"}</td><td className="n">{minutes(m.minutes)}</td></tr>)}</tbody></table></div></section>}
        <section className="k-section"><header><h2 className="k-h2">In your hand</h2></header>
          <dl className="br-kit">
            <div><dt>Tools</dt><dd>{r.totals.tools.join(", ") || "not listed"}</dd></div>
            <div><dt>Screws</dt><dd>{r.totals.screws.length ? <>{plural(r.totals.screws.length, "kind")}: {r.totals.screws.map((s) => `${s.count} × ${s.name}`).join(", ")}</> : "not counted"}</dd></div>
            <div><dt>Glued</dt><dd>{r.totals.glued.length ? <Listed of={r.totals.glued.map((g) => <><Named id={g.what} r={r} />{g.to && <> to <Named id={g.to} r={r} /></>}</>)} /> : "nothing"}</dd></div>
            <div><dt>Soldered</dt><dd>{r.totals.soldered.length ? <Listed of={r.totals.soldered.map((s) => <>{s.where}{s.swaps && <span className="br-with"> (swap it with the <Named id={s.swaps} r={r} />)</span>}</>)} /> : "nothing"}</dd></div>
          </dl></section>
      </div>
      <p className="k-note">No joint has been built yet, so none has broken. The faults are worked out from how the parts are loaded, and the times from the assembly order.</p>
    </div>
  );
}

function OneSymptom({ r, s, fault }: { r: Repair; s: Symptom; fault?: Fault }) {
  return (
    <div className="page br">
      <nav className="br-back"><button className="k-btn small" onClick={() => go({ at: undefined })}>All symptoms</button></nav>
      <header className="br-head"><h2 className="k-h1">{s.title}</h2><p className="k-lead">{s.notice}</p></header>
      {s.stop && <p className="br-stop" role="note"><StatusMark status="warn" label="Stop now" /><span>{s.stop === "Switch it off before you go on." ? s.stop : `${s.stop}`}</span></p>}
      <div className="br-main">
        <div className="br-left">
          <section className="k-section"><header><h3 className="k-h2">Likely faults</h3></header>
            <ul className="br-faults" role="listbox" aria-label="Likely faults">{s.likely.map((l) => {
              const f = r.faults.find((x) => x.id === l.fault), on = f && f.id === fault?.id;
              return f ? <li key={l.fault} role="presentation"><button role="option" aria-selected={!!on} onClick={() => go({ at: `${s.id}~${f.id}` }, true)}>
                <span className="br-pips" aria-hidden="true">{[1, 2, 3].map((n) => <i key={n} className={n <= PIPS[l.chance] ? "on" : ""} />)}</span>
                <span><b>{f.title}</b><small>{CHANCE[l.chance]}{f.sacrificial ? ". Breaks first on purpose" : ""}</small></span><span className="br-min">{minutes(f.swap.minutes)}</span></button></li> : <li key={l.fault} className="k-note">“{l.fault}” is not described in the plan.</li>;
            })}</ul></section>
          {s.tell.length > 0 && <section className="k-section"><header><h3 className="k-h2">How to tell them apart</h3></header><ol className="br-tell">{s.tell.map((t, i) => <li key={i}>{t}</li>)}</ol></section>}
        </div>
        {fault ? <Swap f={fault} key={fault.id} /> : <p className="k-note">The plan names no fault for this symptom.</p>}
      </div>
    </div>
  );
}

/** One fault: where the part sits, how to be sure, and how to change it. */
function Swap({ f }: { f: Fault }) {
  const e = useEntity(f.part), L = layerById(layerOf({ id: f.part, domain: "" })), tones = useMemo(() => (id: string) => (id === f.part ? ("hover" as const) : ("none" as const)), [f.part]), focus = useMemo(() => [f.part], [f.part]);
  const w = f.swap, print = useArtifact<{ plates?: { index: number }[]; coupon?: { plate: number }; spares?: { plates?: number[] } }>("print.json").data, n = f.print?.plate === "" || f.print?.plate == null ? null : Number(f.print.plate);
  // the plate by the name the Build page gives it
  const plate = n == null ? "" : !Number.isFinite(n) ? f.print!.plate : print?.spares?.plates?.includes(n) ? "the plate “Spares”" : print?.coupon?.plate === n ? "the plate “Fit test”" : `plate ${n}`;
  return (
    <section className="br-swap" aria-label={f.title}>
      <div className="br-3d"><JointStage explode={0.2} focus={focus} tones={tones} controls={["explode", "zoom"]} label={`Where ${e.title} sits`} /><Commentable as="span" look="inline" entity={f.part} className="br-where">{e.title}{L && <small>{L.thing}</small>}</Commentable></div>
      <dl className="br-nums">
        <div><dt>Swap</dt><dd><b>{minutes(w.minutes)}</b></dd></div><div><dt>Screws</dt><dd><b>{w.screws ?? "–"}</b></dd></div>
        {f.print && <div><dt>Print again</dt><dd><b>{minutes(f.print.minutes)}</b>{[f.print.grams != null && withUnit(f.print.grams, "g"), f.print.material].filter(Boolean).join(", ")}</dd></div>}
        <div><dt>New part</dt><dd><b>{f.price == null ? "–" : money(f.price)}</b></dd></div>
      </dl>
      <p className="k-note">{[w.basis && `Time: ${w.basis}`, f.spare && `Spares: ${f.spare}`, plate && `Print it from: ${plate}, on the Build page`].filter(Boolean).join(". ")}.</p>
      <section className="k-section"><header><h3 className="k-h2">Why it goes</h3></header><p className="k-prose">{f.why || "The plan does not say."}</p></section>
      {f.confirm.length > 0 && <section className="k-section"><header><h3 className="k-h2">Make sure first</h3></header>{f.confirm.map((c, i) => <p key={i} className="k-prose">{c}</p>)}</section>}
      <section className="k-section"><header><h3 className="k-h2">The swap</h3>{w.tools.length > 0 && <span className="k-note">You need: {w.tools.join(", ")}</span>}</header>
        {w.steps.length ? <ol className="br-steps">{w.steps.map((s, i) => <li key={i}><span>{s.text}</span>{s.step && <EntityLink id={s.step}>assembly step</EntityLink>}</li>)}</ol> : <p className="k-note">The plan lists no steps for this one.</p>}</section>
    </section>
  );
}
