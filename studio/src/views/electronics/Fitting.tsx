/** Fitting mode: the wire sheet, one piece of copper at a time. Cut length, every bend with where it sits along the wire, what to test afterwards.
 *  Progress is kept in this browser, per design and variant. */
import { useCallback, useEffect, useMemo, useState } from "react";
import { Commentable, num, plural, useDesign, type Electronics, type Layout } from "../../kit";
import { BoardFace, flipX, type Face } from "./Board";
import { KIND_COLOR, KIND_WORD, type Bend, type Index, type Piece, type Placement, type WireSheet } from "./model";

const turnWord = (b: Bend, face: string) => {
  // turn_deg is counter-clockwise seen from the front; from the rear the same turn looks clockwise
  const left = (b.turn_deg ?? 0) * (face === "rear" ? -1 : 1) > 0;
  return `${num(Math.abs(b.turn_deg ?? 0))}° to the ${left ? "left" : "right"}`;
};
export const phaseOf = (p: Piece, sheet: WireSheet) => sheet.phases.find((x) => x.id === (p.faces.includes("front") ? "A" : "C")) ?? sheet.phases[0];

function useDone(key: string) {
  const [done, set] = useState<Set<string>>(() => { try { return new Set(JSON.parse(localStorage.getItem(key) || "[]")); } catch { return new Set(); } });
  useEffect(() => { try { set(new Set(JSON.parse(localStorage.getItem(key) || "[]"))); } catch { set(new Set()); } }, [key]);
  const toggle = useCallback((id: string, on?: boolean) => set((prev) => { const n = new Set(prev); if (on ?? !n.has(id)) n.add(id); else n.delete(id); try { localStorage.setItem(key, JSON.stringify([...n])); } catch { /* private window: progress stays on screen only */ } return n; }), [key]);
  const reset = useCallback(() => { set(new Set()); try { localStorage.removeItem(key); } catch { /* ignore */ } }, [key]);
  return { done, toggle, reset };
}

export function Fitting({ sheet, ix, layout, placement, onLit }: { sheet: WireSheet; ix: Index; layout: Layout | undefined; placement: Placement | undefined; onLit: (s: { now: Set<string>; later: Set<string>; face: "front" | "rear" } | null) => void }) {
  const { design, variantId } = useDesign();
  const { done, toggle, reset } = useDone(`kn.fit.${design}.${variantId}`);
  const pieces = sheet.pieces, first = Math.max(0, pieces.findIndex((p) => !done.has(p.piece)));
  const [i, setI] = useState(first);
  const p = pieces[Math.min(i, pieces.length - 1)];
  useEffect(() => { setI(first === -1 ? 0 : first); /* start where you stopped */ // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [design, variantId]);
  useEffect(() => {
    const now = new Set(p.wire_ids), later = new Set(pieces.slice(i + 1).flatMap((x) => x.wire_ids));
    onLit({ now, later, face: p.faces.includes("rear") && !p.faces.includes("front") ? "rear" : "front" });
    return () => onLit(null);
  }, [p, i, pieces, onLit]);
  const go = (d: number) => setI((k) => Math.max(0, Math.min(pieces.length - 1, k + d)));
  useEffect(() => {
    const f = (e: KeyboardEvent) => { if ((e.target as HTMLElement)?.closest("input,textarea,select")) return; if (e.key === "ArrowRight") go(1); else if (e.key === "ArrowLeft") go(-1); };
    window.addEventListener("keydown", f); return () => window.removeEventListener("keydown", f);
  }, [pieces.length]);
  const net = ix.net.get(p.net), phase = phaseOf(p, sheet);
  const total = pieces.length, nDone = pieces.filter((x) => done.has(x.piece)).length, allDone = nDone === total;
  const faces = p.faces.length ? (p.faces as Face[]) : ["front" as Face];
  const finish = () => { toggle(p.piece, true); if (i < total - 1) go(1); };
  return (
    <div className="el-fit">
      <div className="el-fit-bar" role="progressbar" aria-valuemin={0} aria-valuemax={total} aria-valuenow={nDone} aria-label="Wires fitted"><i style={{ width: `${(nDone / total) * 100}%` }} /></div>
      <div className="el-fit-head">
        <span className="k-num"><b>Wire {i + 1}</b> of {total}</span>
        <span className="k-note">{plural(nDone, "wire")} fitted{allDone ? ". All done: run the continuity test below." : ""}</span>
        <button className="k-btn small" onClick={reset} disabled={nDone === 0} title="Forget what you have fitted on this browser">Start again</button>
      </div>
      <Commentable entity={p.wire_ids[0]} className="el-fit-card" as="div">
        <p className="el-fit-phase"><b>Part {phase.id}.</b> {phase.title}. Carrier <b>{phase.face_up}</b> side up.</p>
        <div className="el-cut">
          <div><span className="k-note">Cut</span><b className="el-cut-n k-num">{num(p.cut_mm)}<small> mm</small></b></div>
          <div><span className="k-note">Wire</span><b className="el-cut-d k-num">{p.diameter_mm}<small> mm</small></b></div>
          <div><span className="k-note">Kind</span><b className="el-cut-k"><i style={{ background: KIND_COLOR[p.kind] }} aria-hidden="true" />{KIND_WORD[p.kind]}</b></div>
        </div>
        <p className="el-fit-line"><b>{net ? p.net.slice(4) : p.net}</b>. From <b>{p.from.text}</b> to <b>{p.to.text}</b>.</p>
        <p className="k-note">The cut length already counts {sheet.solder_tail_mm} mm of tail at each soldered end. Bare tinned copper, so keep it off every neighbour it is not meant to touch.</p>
        <h3 className="k-h3">Bends, measured from the {p.from.pin ? "first" : "cut"} end</h3>
        {p.bends.length === 0 ? <p>Straight. No bends.</p> : (
          <ol className="el-bends">{p.bends.map((b, k) => (
            <li key={k}><span className="el-bn">{k + 1}</span><span><b className="k-num">{num(b.s_mm)} mm</b> from the end: {b.kind ? <>go <b>through the hole</b> at {num(b.x)}, {num(b.y)} ({b.face.replace(">", " to ")})</> : <>bend <b>{turnWord(b, b.face)}</b></>}</span></li>
          ))}</ol>
        )}
        {p.solder_at.length > 0 && <p><b>Solder at:</b> {p.solder_at.join(", ")}.</p>}
        {p.notes.map((n, k) => <p key={k} className="el-warn">{n}</p>)}
        {p.check_after.beep.length > 0 && <p><b>Then test:</b> with the multimeter on beep, {p.check_after.beep.map((b) => `${b[0]} to ${b[1]}`).join("; ")}.</p>}
        {p.check_after.no_beep.length > 0 && <p><b>And these must stay silent:</b> {p.check_after.no_beep.map((b) => `${b[0]} to ${b[1]}`).join("; ")}.</p>}
      </Commentable>
      <div className="el-fit-draw">{faces.map((f) => <FitDrawing key={f} face={f} piece={p} ix={ix} layout={layout} placement={placement} />)}</div>
      <div className="el-fit-nav">
        <button className="k-btn" onClick={() => go(-1)} disabled={i === 0}>Back</button>
        <button className="k-btn solid el-fit-ok" onClick={finish}>{done.has(p.piece) ? "Fitted. Next wire" : i === total - 1 ? "This is fitted" : "Fitted. Next wire"}</button>
        <button className="k-btn" onClick={() => go(1)} disabled={i === total - 1}>Skip</button>
      </div>
      <details className="el-order"><summary>The whole sheet in order</summary>
        <ol className="el-sheet">{pieces.map((x, k) => <li key={x.piece}><button className="k-link" aria-current={k === i} onClick={() => setI(k)}>{x.piece}</button> <span className="k-note">{x.net.slice(4)}, {num(x.cut_mm)} mm {done.has(x.piece) ? ", fitted" : ""}</span></li>)}</ol>
      </details>
      {allDone && sheet.final_continuity && <Continuity c={sheet.final_continuity} />}
    </div>
  );
}

function Continuity({ c }: { c: NonNullable<WireSheet["final_continuity"]> }) {
  return (
    <section className="el-cont">
      <h3 className="k-h3">When every wire is in: continuity</h3>
      <p>Multimeter on beep, no power. {c.beep.length} pin pairs of one net must beep. {c.no_beep_pairs_of_nets.length} pairs of different nets must stay silent.</p>
      <p className="k-note">{c.note}</p>
      <details><summary>Show the pairs that must beep</summary><p className="k-id">{c.beep.map((b) => `${b[0]} - ${b[1]}`).join("; ")}</p></details>
      <details><summary>Show the net pairs that must be silent</summary><p className="k-id">{c.no_beep_pairs_of_nets.map((b) => `${b[0]} - ${b[1]}`).join("; ")}</p></details>
    </section>
  );
}

/** The board face with only this piece drawn heavy, its bends numbered. */
function FitDrawing({ face, piece, ix, layout, placement }: { face: Face; piece: Piece; ix: Index; layout: Layout | undefined; placement: Placement | undefined }) {
  const R = layout?.board_radius_mm ?? placement?.radius ?? 41, sx = flipX(face), pad = 4;
  const pts = piece.path.filter((q) => q.face === face);
  const d = pts.map((q, k) => `${k ? "L" : "M"}${(sx * q.x).toFixed(2)} ${(-q.y).toFixed(2)}`).join("");
  const litNet = ix.net.get(piece.net);
  const marks = useMemo(() => piece.bends.map((b, k) => ({ ...b, n: k + 1 })).filter((b) => b.face.split(">").includes(face) || b.face === face), [piece, face]);
  const el: Electronics = ix.el;
  return (
    <figure className="el-face">
      <figcaption><b>{face === "front" ? "Motor side (front)" : "Cap side (rear)"}</b><span className="k-note">{face === "rear" ? "As you see it with the carrier turned over." : "As you see it with the carrier front side up."}</span></figcaption>
      <div className="el-fit-svg">
        <BoardFace face={face} ix={ix} layout={layout} placement={placement} lit={{ net: piece.net, module: null, wire: piece.wire_ids[0] }} onlyWires={new Set(el.wires.filter((w) => w.net === piece.net).map((w) => w.id))} />
        <svg className="el-over" viewBox={`${-R - pad} ${-R - pad} ${2 * (R + pad)} ${2 * (R + pad)}`} aria-hidden="true">
          {pts.length > 1 && <path d={d} fill="none" stroke="var(--ink)" strokeWidth={Math.max(1.4, (litNet?.wire_mm ?? 0.5) * 1.6)} strokeLinecap="round" strokeLinejoin="round" />}
          {pts.length > 0 && <><circle cx={sx * pts[0].x} cy={-pts[0].y} r="2.6" className="a" /><circle cx={sx * pts[pts.length - 1].x} cy={-pts[pts.length - 1].y} r="2.6" className="b" /></>}
          {marks.map((b) => <g key={b.n}><circle cx={sx * b.x} cy={-b.y} r="3" className="bn" /><text x={sx * b.x} y={-b.y + 1.2} textAnchor="middle">{b.n}</text></g>)}
        </svg>
      </div>
    </figure>
  );
}
