import { useMemo } from "react";
import { CheckMargins, Commentable, EntityLink, StatusMark, ConfidenceMark, LinePlot, TalkMark, num, useCommentable, useDesign, withUnit, type Electronics, type Check } from "../../kit";
import { KIND_COLOR, KIND_WORD, PIN_MAP_ALIAS, pinRef, type ElectricalFile, type Index, type Lit, type Placement, type Plug, type SpiceTrace, type WireSheet } from "./model";

/** Every net: what it carries, how thick the wire is, how long all its copper is. Pointing at a row lights the net everywhere. */
export function NetsTable({ ix, lit, placement }: { ix: Index; lit: Lit; placement: Placement | undefined }) {
  const { manifest } = useDesign();
  const title = (id: string) => manifest?.entities.find((e) => e.id === id)?.title ?? id.slice(4);
  return (
    <div className="k-scroll"><table className="k-table el-nets">
      <thead><tr><th>Net</th><th className="x">Kind</th><th className="n x">Wire</th><th className="n">Current</th><th className="n x">Wires</th><th className="n">Copper</th><th aria-label="Comments" /></tr></thead>
      <tbody>{[...ix.net.values()].map((n) => <NetRow key={n.id} id={n.id} title={title(n.id)} ix={ix} placement={placement} on={lit.net === n.id} />)}</tbody>
    </table></div>
  );
}
function NetRow({ id, title, ix, on, placement }: { id: string; title: string; ix: Index; on: boolean; placement: Placement | undefined }) {
  const { e, props } = useCommentable(id);
  const n = ix.net.get(id)!, ws = ix.wiresOfNet.get(id) ?? [];
  return (
    <tr {...props} data-lit={on || undefined}>
      <td><span className="el-swatch" style={{ background: KIND_COLOR[n.kind] }} aria-hidden="true" /><b style={{ fontWeight: 650 }}>{title}</b><span className="k-note el-refl"> {n.pins.map((p) => pinRef(p, placement)).join(", ")}</span></td>
      <td className="x">{KIND_WORD[n.kind]}</td><td className="n x">{n.wire_mm} mm</td><td className="n">{withUnit(n.current_a, "A")}</td><td className="n x">{ws.length}</td>
      <td className="n">{num(ws.reduce((a, w) => a + w.cut_mm, 0))} mm</td><td className="el-mark"><TalkMark count={e.open} /></td>
    </tr>
  );
}

/** Which XIAO pin does what. GPIO numbers come from the pin map the firmware is built from. */
export function PinPlan({ ix, lit, placement }: { ix: Index; lit: Lit; placement: Placement | undefined }) {
  const el: Electronics = ix.el;
  const rows = useMemo(() => {
    const mcu = el.modules.find((m) => m.id === "module:mcu");
    if (!mcu) return [];
    const inv = new Map<string, string>();                           // net name -> GPIO
    for (const [sig, gpio] of Object.entries(el.pin_map)) inv.set(sig, gpio);
    return Object.keys(mcu.pins).map((pin) => {
      const net = ix.netOfPin.get(`mcu.${pin}`) ?? null, name = net?.slice(4) ?? "";
      const other = net ? ix.net.get(net)!.pins.filter((p) => p !== `mcu.${pin}`) : [];
      const gpio = net ? inv.get(name) ?? inv.get(PIN_MAP_ALIAS[name]) ?? null : null;
      return { pin, net, gpio, other };
    }).sort((a, b) => Number(!a.net) - Number(!b.net) || a.pin.localeCompare(b.pin, undefined, { numeric: true }));
  }, [el, ix]);
  if (!rows.length) return <p className="k-note">This design has no microcontroller module.</p>;
  return (
    <div className="k-scroll"><table className="k-table el-pins">
      <thead><tr><th>XIAO pin</th><th>GPIO</th><th>Net</th><th>Goes to</th><th aria-label="Comments" /></tr></thead>
      <tbody>{rows.map((r) => <PinRow key={r.pin} {...r} other={r.other.map((p) => pinRef(p, placement))} on={!!r.net && lit.net === r.net} />)}</tbody>
    </table></div>
  );
}
function PinRow({ pin, net, gpio, other, on }: { pin: string; net: string | null; gpio: string | null; other: string[]; on: boolean }) {
  const { e, props } = useCommentable(`pin:mcu.${pin}`);
  return (
    <tr {...props} data-lit={on || undefined} className={net ? "" : "el-free"}>
      <td><b style={{ fontWeight: 650 }}>{pin}</b></td><td className="k-num">{gpio ?? ""}</td>
      <td>{net ? net.slice(4) : <span className="k-note">not used</span>}</td><td className="k-note">{other.join(", ")}</td><td className="el-mark"><TalkMark count={e.open} /></td>
    </tr>
  );
}

/** Supply ripple at the driver from the circuit simulation, with the numbers behind it. */
export function Ripple({ trace, electrical, checks }: { trace: SpiceTrace | undefined; electrical: ElectricalFile | undefined; checks: Check[] }) {
  const s = electrical?.spice;
  const series = useMemo(() => (trace ? [{ name: "Voltage at the driver", y: trace.vd }] : []), [trace]);
  return (
    <div className="el-ripple">
      {trace ? (
        <LinePlot entity="plot:elec.bus_ripple" title="Supply voltage at the driver" sub={s ? `${num(s.f_pwm_hz / 1000)} kHz switching, ${num(s.duty * 100)}% duty, ${num(s.pulse_a)} A pulses. Circuit simulation (ngspice).` : "Circuit simulation."}
          x={trace.t_ms} xAxis={{ label: "Time", unit: "ms" }} yAxis={{ label: "Voltage", unit: "V" }} series={series} height={220}
          marks={s ? [{ y: s.v_mean, label: `mean ${num(s.v_mean)} V` }] : []} />
      ) : <div className="k-empty"><b>The ripple trace is not in this build.</b><span className="k-note">The circuit stage writes it when it runs the supply simulation.</span></div>}
      {s && (
        <dl className="el-facts">
          <Commentable entity="check:elec.bus_ripple" look="inline" as="div"><dt>Peak to peak ripple</dt><dd>{withUnit(s.ripple_pp_v, "V")}</dd></Commentable>
          <Commentable entity="check:elec.bus_sag" look="inline" as="div"><dt>Lowest voltage</dt><dd>{withUnit(s.v_min, "V")}</dd></Commentable>
          <Commentable entity="check:elec.cap_ripple_current" look="inline" as="div"><dt>Capacitor ripple current</dt><dd>{withUnit(s.i_cap_rms_a, "A")}</dd></Commentable>
          <Commentable entity="check:elec.tvs_clamp" look="inline" as="div"><dt>Highest voltage (surge clamp)</dt><dd>{withUnit(s.v_tvs_max, "V")}</dd></Commentable>
        </dl>
      )}
      {checks.length > 0 && <CheckMargins checks={checks} methods={false} />}
    </div>
  );
}

/** Where the supply current goes, and what each wire does to it. Voltage drop is current times the wire's resistance, worked out here. */
export function PowerBudget({ ix, electrical, sheet, checks }: { ix: Index; electrical: ElectricalFile | undefined; sheet: WireSheet | undefined; checks: Check[] }) {
  const op = electrical?.operating_point;
  const rails = useMemo(() => {
    const groups: [string, string[]][] = [["24 V supply", ["net:VM"]], ["5 V", ["net:5V_REG", "net:5V"]], ["3.3 V", ["net:3V3"]]];
    return groups.map(([name, ids]) => ({ name, ids, nets: ids.map((i) => ix.net.get(i)).filter((n) => !!n) })).filter((g) => g.nets.length).map((g) => ({ ...g, amps: Math.max(...g.nets.map((n) => n!.current_a)) }));
  }, [ix]);
  const heavy = useMemo(() => [...ix.wire.values()].map((w) => { const n = ix.net.get(w.net); const amp = n?.current_a ?? 0; return { w, amp, drop: (amp * w.r_mohm) / 1000 }; }).sort((a, b) => b.drop - a.drop).slice(0, 6), [ix]);
  return (
    <div className="el-budget">
      {op && (
        <dl className="el-facts">
          <Commentable entity="check:elec.power_24v" look="inline" as="div"><dt>Supply current, continuous</dt><dd>{withUnit(op.i_bus_cont, "A")}<span className="k-note"> {num(op.p_cont_w)} W</span></dd></Commentable>
          <Commentable entity="check:elec.power_24v" look="inline" as="div"><dt>Supply current, peak</dt><dd>{withUnit(op.i_bus_peak, "A")}<span className="k-note"> {num(op.p_peak_w)} W</span></dd></Commentable>
          <Commentable entity="check:elec.driver_peak" look="inline" as="div"><dt>Motor current, peak</dt><dd>{withUnit(op.i_ph_peak_amp, "A")}<span className="k-note"> the driver takes at most {electrical?.driver ? num(electrical.driver.i_peak_limit_a) : "?"} A</span></dd></Commentable>
          <Commentable entity="check:elec.driver_cont" look="inline" as="div"><dt>Motor current, continuous (rms)</dt><dd>{withUnit(op.i_ph_cont_rms, "A")}<span className="k-note"> the driver takes at most {electrical?.driver ? num(electrical.driver.i_cont_rms_limit_a) : "?"} A</span></dd></Commentable>
        </dl>
      )}
      <div className="k-scroll"><table className="k-table">
        <thead><tr><th>Rail</th><th className="n">Largest current</th><th>Carried by</th></tr></thead>
        <tbody>{rails.map((r) => <tr key={r.name}><td><b style={{ fontWeight: 650 }}>{r.name}</b></td><td className="n">{withUnit(r.amps, "A")} <ConfidenceMark confidence="estimate" bare /></td><td className="k-note">{r.nets.map((n) => `${n!.wire_mm} mm wire`).join(", ")}</td></tr>)}</tbody>
      </table></div>
      <h3 className="k-h3">Wires that lose the most voltage</h3>
      <div className="k-scroll"><table className="k-table">
        <thead><tr><th>Wire</th><th>Net</th><th className="n">Current</th><th className="n">Resistance</th><th className="n">Voltage lost</th><th className="n">Temperature rise</th></tr></thead>
        <tbody>{heavy.map(({ w, amp, drop }) => <HeavyRow key={w.id} id={w.id} net={w.net.slice(4)} amp={amp} r={w.r_mohm} drop={drop} rise={w.rise_k} />)}</tbody>
      </table></div>
      <p className="k-note">Current is the net's design current. Voltage lost is current times the wire's resistance, worked out in your browser from those two numbers; temperature rise is the circuit stage's own figure. {sheet ? `Copper to cut: ${num(sheet.totals.cut_mm_total / 1000)} m in ${sheet.totals.pieces} pieces.` : ""}</p>
      {checks.length > 0 && <CheckMargins checks={checks} methods={false} />}
    </div>
  );
}
function HeavyRow({ id, net, amp, r, drop, rise }: { id: string; net: string; amp: number; r: number; drop: number; rise: number }) {
  const { e, props } = useCommentable(id);
  return <tr {...props}><td><b style={{ fontWeight: 650 }}>{id.slice(5)}</b></td><td>{net}</td><td className="n">{num(amp)} A</td><td className="n">{num(r)} mΩ</td><td className="n">{num(drop * 1000)} mV</td><td className="n">{num(rise)} K<span className="el-mark-inline"><TalkMark count={e.open} /></span></td></tr>;
}

/** What unplugs, so that a repair never needs the soldering iron. Which way round, how to get at it, and what is on every pin. */
export function Plugs({ ix, placement, plugs }: { ix: Index; placement: Placement | undefined; plugs: Record<string, Plug> | undefined }) {
  const list = (placement?.modules ?? []).filter((m) => /^J\d/.test(m.ref));
  if (!list.length) return null;
  const spare = Object.values(plugs ?? {}).filter((p) => Array.isArray(p.xy));
  return (
    <ul className="el-plugs">{list.map((m) => {
      const c = spare.map((p) => ({ p, d: Math.hypot(p.xy[0] - m.x, p.xy[1] - m.y) })).sort((a, b) => a.d - b.d)[0], p = c && c.d < 14 ? c.p : null;
      return (
        <Commentable as="li" key={m.id} entity={m.id} className="el-plug">
          <h3 className="k-h3"><b>{m.ref}</b> {m.title}</h3><p className="k-note">{m.name}{p?.i_max_a ? `, at most ${p.i_max_a} A` : ""}</p>
          <dl>{m.pads.map((q) => <div key={q.pin}><dt>{q.label || q.pin}</dt><dd>{q.net ? <EntityLink id={`net:${q.net.replace(/^net:/, "")}`} /> : "free"}</dd></div>)}</dl>
          {p?.mating && <p>{/through/.test(p.mating) ? "Plugs in from outside, through the rear cap." : /cap is off/.test(p.mating) ? "Take the rear cap off first." : p.mating}</p>}
          {(p?.keyed || m.notes?.some((n) => /round/i.test(n))) && <p>{p?.keyed ?? m.notes!.find((n) => /round/i.test(n))}</p>}
          {m.notes?.filter((n) => /^never/i.test(n)).map((n) => <p key={n} className="el-mind"><StatusMark status="warn" bare /><span>{n}</span></p>)}
        </Commentable>
      );
    })}</ul>
  );
}
