/** Fitting mode: the wire sheet, one piece of copper at a time. Cut length, every bend with where it sits along the wire, what to test afterwards.
 *  Progress is kept in this browser, per design and variant. Bench mode shows the same thing one bend at a time, in letters for a phone against the vice. */
import { useCallback, useEffect, useMemo, useState } from "react";
import { Bench, Commentable, num, Plate, plural, StatusMark, thoughts, useDesign, type BenchPage, type Layout } from "../../kit";
import { BoardFace, flipX, type Face } from "./Board";
import type { Fit } from "./Carrier3D";
import { KIND_COLOR, KIND_WORD, spot, type Bend, type Index, type Piece, type Placement, type WireSheet } from "./model";

const turnWord = (b: Bend) => {
  // turn_deg is counter-clockwise seen from the front; from the rear the same turn looks clockwise
  const left = (b.turn_deg ?? 0) * (b.face === "rear" ? -1 : 1) > 0;
  return `${Math.round(Math.abs(b.turn_deg ?? 0))}° to the ${left ? "left" : "right"}`;
};
export const phaseOf = (p: Piece, sheet: WireSheet) => sheet.phases.find((x) => x.id === p.phase) ?? sheet.phases.find((x) => x.id === (p.faces.includes("front") ? "A" : "C")) ?? sheet.phases[0];
/** The file lists a hole once from each side; at the bench it is one push. */
const bendsOf = (p: Piece) => p.bends.filter((b, i, a) => !(b.kind && a[i - 1]?.kind && a[i - 1].s_mm === b.s_mm));
const through = (b: Bend) => `through the hole, ${b.face.replace(">", " side to ")} side`;
const MIND = /^(uses both|closest)/i;

function useDone(key: string) {
  const read = () => { try { return new Set<string>(JSON.parse(localStorage.getItem(key) || "[]")); } catch { return new Set<string>(); } };
  const [done, set] = useState<Set<string>>(read);
  useEffect(() => { set(read()); }, [key]);
  const toggle = useCallback((id: string, on?: boolean) => set((prev) => { const n = new Set(prev); if (on ?? !n.has(id)) n.add(id); else n.delete(id); try { localStorage.setItem(key, JSON.stringify([...n])); } catch { /* private window: progress stays on screen only */ } return n; }), [key]);
  const reset = useCallback(() => { set(new Set()); try { localStorage.removeItem(key); } catch { /* ignore */ } }, [key]);
  return { done, toggle, reset };
}

type Leaf = BenchPage & { bend?: number; whole?: boolean };
/** Everything about one piece, one thought per page. */
function pages(p: Piece, i: number, sheet: WireSheet, place: Placement | undefined): Leaf[] {
  const ph = phaseOf(p, sheet), out: Leaf[] = [], at = (n: string) => spot(n, place), bends = bendsOf(p);
  if (i === 0 || phaseOf(sheet.pieces[i - 1], sheet).id !== ph.id) [`${ph.title}. Turn the carrier ${ph.face_up} side up.`, ...thoughts(ph.text)].forEach((t, k) => out.push({ key: `${p.piece}p${k}`, say: `Part ${ph.id}`, text: t, whole: true }));
  out.push({ key: `${p.piece}cut`, say: "Cut the wire", figure: { value: num(p.cut_mm), unit: "mm" }, text: `of the ${p.diameter_mm} mm wire. It becomes ${p.net.replace("net:", "")}.`, whole: true });
  out.push({ key: `${p.piece}from`, say: "Where it goes", text: `From ${at(p.from.node)} to ${at(p.to.node)}.`, whole: true });
  bends.forEach((b, k) => out.push({ key: `${p.piece}b${k}`, say: `Bend ${k + 1} of ${bends.length}`, figure: { value: num(b.s_mm), unit: "mm" }, text: b.kind ? `from the end: go ${through(b)}.` : `from the end: bend ${turnWord(b)}.`, bend: k }));
  p.notes.filter((n) => !MIND.test(n)).forEach((n, k) => out.push({ key: `${p.piece}n${k}`, say: "Careful", text: n, tone: "warn", whole: true }));
  if (p.solder_at.length) out.push({ key: `${p.piece}s`, say: "Solder", text: p.solder_at.map(at).join(", "), whole: true });
  if (p.check_after.beep.length) out.push({ key: `${p.piece}t`, say: "Test: this must beep", text: p.check_after.beep.map((b) => `${at(b[0])} to ${at(b[1])}`).join("; "), whole: true });
  if (p.check_after.no_beep.length) out.push({ key: `${p.piece}q`, say: "Test: this must stay silent", text: p.check_after.no_beep.map((b) => `${at(b[0])} to ${at(b[1])}`).join("; "), whole: true });
  return out;
}

export function Fitting({ sheet, ix, layout, placement, onLit }: { sheet: WireSheet; ix: Index; layout: Layout | undefined; placement: Placement | undefined; onLit: (s: Fit | null) => void }) {
  const { design, variantId } = useDesign();
  const { done, toggle, reset } = useDone(`kn.fit.${design}.${variantId}`);
  const pieces = sheet.pieces, first = Math.max(0, pieces.findIndex((p) => !done.has(p.piece)));
  const [i, setI] = useState(first), [bench, setBench] = useState(false), [leaf, setLeaf] = useState(0);
  const p = pieces[Math.min(i, pieces.length - 1)], phase = phaseOf(p, sheet);
  useEffect(() => { setI(first); /* start where you stopped */ // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [design, variantId]);
  useEffect(() => {
    const now = new Set(p.wire_ids), later = new Set(pieces.slice(i + 1).flatMap((x) => x.wire_ids));
    onLit({ now, later, face: phase.face_up === "rear" ? "rear" : "front", boards: phase.id === "A" ? "none" : phase.id === "B" ? "rear" : "all", path: p.path });
    return () => onLit(null);
  }, [p, i, pieces, onLit, phase]);
  const go = (d: number) => { setI((k) => Math.max(0, Math.min(pieces.length - 1, k + d))); setLeaf(0); };
  useEffect(() => {
    if (bench) return;
    const f = (e: KeyboardEvent) => { if ((e.target as HTMLElement)?.closest("input,textarea,select,[role=tab]")) return; if (e.key === "ArrowRight") go(1); else if (e.key === "ArrowLeft") go(-1); };
    window.addEventListener("keydown", f); return () => window.removeEventListener("keydown", f);
  }, [pieces.length, bench]);
  const at = (n: string) => spot(n, placement), total = pieces.length, nDone = pieces.filter((x) => done.has(x.piece)).length, allDone = nDone === total, last = i === total - 1;
  const faces = p.faces.length ? ([...p.faces].sort((a) => (a === phase.face_up ? -1 : 1)) as Face[]) : ["front" as Face], bends = bendsOf(p);
  const finish = () => { toggle(p.piece, true); if (!last) go(1); };

  const leaves = useMemo(() => pages(p, i, sheet, placement), [p, i, sheet, placement]), L = leaves[Math.min(leaf, leaves.length - 1)], end = leaf >= leaves.length - 1;
  const next = () => { if (!end) setLeaf(leaf + 1); else if (last) { toggle(p.piece, true); setBench(false); } else finish(); };
  const back = () => { if (leaf > 0) setLeaf(leaf - 1); else if (i > 0) { setI(i - 1); setLeaf(pages(pieces[i - 1], i - 1, sheet, placement).length - 1); } };
  const face = L.bend != null ? (bends[L.bend].face.split(">").at(-1) as Face) : faces[0];
  return (
    <div className="el-fit">
      <div className="el-fit-main">
      <div className="el-fit-top">
        <div className="el-fit-bar" role="progressbar" aria-valuemin={0} aria-valuemax={total} aria-valuenow={nDone} aria-label="Wires fitted"><i style={{ width: `${(nDone / total) * 100}%` }} /></div>
        <span className="k-num"><b>Wire {i + 1}</b> of {total}</span><span className="k-note">{allDone ? "All fitted. Run the continuity test below." : `${plural(nDone, "wire")} fitted`}</span>
        <button className="k-btn small solid" onClick={() => { setLeaf(0); setBench(true); }}>Bench mode</button>
      </div>
      <Commentable entity={p.wire_ids[0]} className="el-fit-card" as="div">
        <p className="el-fit-phase"><b>Part {phase.id}.</b> {phase.title}. Carrier <b>{phase.face_up} side up</b>.</p>
        <div className="el-cut">
          <div><span className="k-note">Cut</span><b className="el-cut-n k-num">{num(p.cut_mm)}<small> mm</small></b></div>
          <div><span className="k-note">of the wire</span><b className="el-cut-d k-num">{p.diameter_mm}<small> mm</small></b></div>
          <div><span className="k-note">{KIND_WORD[p.kind]}</span><b className="el-cut-k"><i style={{ background: KIND_COLOR[p.kind] }} aria-hidden="true" />{p.net.replace("net:", "")}</b></div>
        </div>
        <p className="el-fit-line">From <b>{p.from.text}</b> to <b>{p.to.text}</b>.</p>
        {bends.length === 0 ? <p>Straight. No bends.</p> : (
          <table className="k-table el-bends"><thead><tr><th>Bend</th><th className="n">From the {p.from.pin ? "first" : "cut"} end</th><th>Do this</th></tr></thead><tbody>{bends.map((b, k) => (
            <tr key={k}><td><b className="el-bn">{k + 1}</b></td><td className="n"><b>{num(b.s_mm)} mm</b></td><td>{b.kind ? <>go {through(b)}</> : <>bend {turnWord(b)}</>}</td></tr>))}</tbody></table>
        )}
        {p.notes.filter((n) => !MIND.test(n)).map((n, k) => <p key={k} className="el-mind"><StatusMark status="warn" bare /><span>{n}</span></p>)}
        <dl className="el-after">
          {p.solder_at.length > 0 && <div><dt>Solder at</dt><dd>{p.solder_at.map(at).join(", ")}</dd></div>}
          {p.check_after.beep.length > 0 && <div><dt>Must beep</dt><dd>{p.check_after.beep.map((b) => `${at(b[0])} to ${at(b[1])}`).join("; ")}</dd></div>}
          {p.check_after.no_beep.length > 0 && <div><dt>Must stay silent</dt><dd>{p.check_after.no_beep.map((b) => `${at(b[0])} to ${at(b[1])}`).join("; ")}</dd></div>}
        </dl>
        <p className="k-note">{p.notes.filter((n) => MIND.test(n)).join(" ")} The cut length counts {sheet.solder_tail_mm} mm of tail at each soldered end. The copper is bare: keep it off everything it should not touch.</p>
      </Commentable>
      <div className="el-fit-nav">
        <button className="k-btn" onClick={() => go(-1)} disabled={i === 0}>Back</button>
        <button className="k-btn solid" onClick={finish}>{last ? "This one is in" : "It is in. Next wire"}</button>
        <button className="k-btn" onClick={() => go(1)} disabled={last}>Skip</button>
      </div>
      {allDone && sheet.final_continuity && <Continuity c={sheet.final_continuity} at={at} />}
      </div>
      <div className="el-fit-draw">{faces.map((f) => <figure key={f} className="el-face"><figcaption><b>{f === "front" ? "Motor side (front)" : "Cap side (rear)"}</b><span className="k-note">Open dot: start. Solid dot: end.</span></figcaption><FitDrawing face={f} piece={p} ix={ix} layout={layout} placement={placement} /></figure>)}</div>
      <details className="el-order"><summary>The whole sheet in order</summary>
        <ol className="el-sheet">{pieces.map((x, k) => <li key={x.piece}><button aria-current={k === i || undefined} onClick={() => { setI(k); setLeaf(0); }}><b>{k + 1}</b><span>{x.net.replace("net:", "")}</span><span className="k-num">{num(x.cut_mm)} mm</span>{done.has(x.piece) ? <StatusMark status="pass" bare /> : <i />}</button></li>)}</ol>
        <button className="k-btn small" onClick={() => { reset(); setI(0); }} disabled={nDone === 0} title="Forget what you have fitted on this browser">Start again</button>
      </details>
      {bench && <Bench where={`Wire ${i + 1} of ${total}`} title={`Part ${phase.id}, carrier ${phase.face_up} side up`} page={L} done={(i + leaf / leaves.length) / total} onNext={next} onBack={back} onClose={() => setBench(false)} canBack={i > 0 || leaf > 0} next={end ? (last ? "All wires are in" : "It is in. Next wire") : "Next"}>
        <div className="el-bench"><FitDrawing face={face} piece={p} ix={ix} layout={layout} placement={placement} close={!L.whole} hot={L.bend} /></div></Bench>}
    </div>
  );
}

function Continuity({ c, at }: { c: NonNullable<WireSheet["final_continuity"]>; at: (n: string) => string }) {
  return (
    <Plate as="section" role="card" seed="continuity" className="el-cont">
      <h3 className="k-h2">All wires are in. Test them with the meter</h3>
      <p>Multimeter on beep, no power. {plural(c.beep.length, "pair")} of pins must beep, {plural(c.no_beep_pairs_of_nets.length, "pair")} of nets must stay silent.</p>
      <p className="k-note">{c.note}</p>
      <details><summary>These must beep</summary><ul className="el-pairs">{c.beep.map((b, i) => <li key={i}>{at(b[0])} to {at(b[1])}</li>)}</ul></details>
      <details><summary>These must stay silent</summary><ul className="el-pairs">{c.no_beep_pairs_of_nets.map((b, i) => <li key={i}>{b[0]} and {b[1]}</li>)}</ul></details>
    </Plate>
  );
}

/** The board face with only this piece drawn heavy, its bends numbered. `close` goes near enough to read it from a metre away. */
function FitDrawing({ face, piece, ix, layout, placement, close, hot }: { face: Face; piece: Piece; ix: Index; layout: Layout | undefined; placement: Placement | undefined; close?: boolean; hot?: number }) {
  const sx = flipX(face), pts = piece.path.filter((q) => q.face === face).map((q) => [sx * q.x, -q.y] as const), wires = useMemo(() => new Set(ix.el.wires.filter((w) => w.net === piece.net || w.net === `net:${piece.net}`).map((w) => w.id)), [ix, piece]);
  const net = piece.net.startsWith("net:") ? piece.net : `net:${piece.net}`, d = pts.map(([x, y], k) => `${k ? "L" : "M"}${x.toFixed(2)} ${y.toFixed(2)}`).join("");
  const marks = bendsOf(piece).map((b, k) => ({ x: sx * b.x, y: -b.y, n: k + 1, on: b.face.split(">").includes(face), hot: hot === k })).filter((b) => b.on);
  // labels that would cover each other move apart; a thin line leads back to the bend
  const tags = marks.map((m) => ({ ...m, lx: m.x, ly: m.y }));
  for (let r = 0; r < 24; r++) for (let a = 0; a < tags.length; a++) for (let b = a + 1; b < tags.length; b++) {
    const A = tags[a], B = tags[b], dx = B.lx - A.lx, dy = B.ly - A.ly, need = 5.6 - Math.max(Math.abs(dx), Math.abs(dy)); if (need <= 0) continue;
    const len = Math.hypot(dx, dy) || 1, ux = len < 0.1 ? 1 : dx / len, uy = len < 0.1 ? 0 : dy / len; A.lx -= ux * need * 0.55; A.ly -= uy * need * 0.55; B.lx += ux * need * 0.55; B.ly += uy * need * 0.55;
  }
  let view: string | undefined;
  if (close && pts.length) {
    const h = marks.find((m) => m.hot), xs = pts.map((q) => q[0]), ys = pts.map((q) => q[1]), w = Math.max(24, Math.min(44, Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)) + 14));
    const cx = h ? h.x : (Math.max(...xs) + Math.min(...xs)) / 2, cy = h ? h.y : (Math.max(...ys) + Math.min(...ys)) / 2; view = `${cx - w / 2} ${cy - w / 2} ${w} ${w}`;
  }
  const start = piece.path[0]?.face === face ? pts[0] : null, end = piece.path.at(-1)?.face === face ? pts.at(-1) : null;
  return (
    <BoardFace face={face} ix={ix} layout={layout} placement={placement} lit={{ net, module: null, wire: piece.wire_ids[0] }} onlyWires={wires} view={view} calm>
      <g className="el-over" aria-hidden="true">
        {pts.length > 1 && <path d={d} style={{ strokeWidth: Math.max(1.4, piece.diameter_mm * 1.6) }} />}
        {start && <circle cx={start[0]} cy={start[1]} r="2.2" className="a" />}{end && <circle cx={end[0]} cy={end[1]} r="2.2" className="b" />}
        {tags.map((b) => <g key={b.n} data-hot={b.hot || undefined}>{Math.hypot(b.lx - b.x, b.ly - b.y) > 0.6 && <><line x1={b.x} y1={b.y} x2={b.lx} y2={b.ly} /><circle cx={b.x} cy={b.y} r=".8" className="b" /></>}<rect x={b.lx - 2.5} y={b.ly - 2.5} width="5" height="5" /><text x={b.lx} y={b.ly + 1.35} textAnchor="middle">{b.n}</text></g>)}
      </g>
    </BoardFace>
  );
}
