/** The control design as a block diagram with the live values on its wires. Blocks, links and equations come from control.json; the wires are
 *  routed here, so a changed design draws itself. */
import { useEffect, useMemo, useRef } from "react";
import { Commentable, ConfidenceMark, useCommentable, useEntity, useSelected, withUnit, type ControlData } from "../../kit";
import type { Twin } from "./twin";
import { useRig } from "./twin";
import type { Frame } from "./twin.worker";

type Block = ControlData["blocks"][number];
type Link = ControlData["links"][number];
const W = 140, H = 60, G = 10;

// ------------------------------------------------------------------ wires: cheapest way on a grid, few bends, never through a block
interface Wire { link: Link; pts: [number, number][]; at: [number, number]; /** baseline of the value, below the wire when another one runs just above */ dy: number }
export function route(blocks: Block[], links: Link[]) {
  const x0 = Math.min(...blocks.map((b) => b.x)) - 50, y0 = Math.min(...blocks.map((b) => b.y)) - 40, nx = Math.ceil((Math.max(...blocks.map((b) => b.x)) + W + 50 - x0) / G) + 1, ny = Math.ceil((Math.max(...blocks.map((b) => b.y)) + H + 60 - y0) / G) + 1;
  const wall = new Uint8Array(nx * ny), used = new Uint8Array(nx * ny); // used: 1 = a horizontal wire, 2 = a vertical one
  for (const b of blocks) for (let i = Math.ceil((b.x - x0) / G); i <= (b.x + W - x0) / G; i++) for (let j = Math.ceil((b.y - y0) / G); j <= (b.y + H - y0) / G; j++) wall[j * nx + i] = 1;
  const D = [[1, 0], [0, 1], [-1, 0], [0, -1]] as const, by = new Map(blocks.map((b) => [b.id, b]));
  const ports = (b: Block, out: boolean) => {
    const p: { i: number; j: number; d: number; cost: number }[] = [], ix = (x: number) => Math.round((x - x0) / G), iy = (y: number) => Math.round((y - y0) / G);
    // signals leave on the right and arrive on the left where they can
    for (const k of [2, 3, 4]) { const c = Math.abs(k - 3) * 3; p.push({ i: ix(b.x + W), j: iy(b.y + k * G), d: 0, cost: (out ? 0 : 14) + c }, { i: ix(b.x), j: iy(b.y + k * G), d: 2, cost: (out ? 14 : 0) + c }); }
    for (const k of [3, 5, 7, 9, 11]) { const c = 6 + Math.abs(k - 7); p.push({ i: ix(b.x + k * G), j: iy(b.y), d: 3, cost: c }, { i: ix(b.x + k * G), j: iy(b.y + H), d: 1, cost: c }); }
    return p;
  };
  const wires: Wire[] = [];
  // short hops first: they are the backbone the others have to go around
  const far = (l: Link) => { const a = by.get(l.from), b = by.get(l.to); return a && b ? Math.abs(a.x - b.x) + Math.abs(a.y - b.y) : 0; };
  for (const link of links.filter((l) => by.has(l.from) && by.has(l.to)).sort((a, b) => far(a) - far(b))) {
    const best = new Float32Array(nx * ny * 4).fill(Infinity), prev = new Int32Array(nx * ny * 4).fill(-1), heap: [number, number][] = [];
    const push = (c: number, s: number) => { heap.push([c, s]); let i = heap.length - 1; while (i) { const p = (i - 1) >> 1; if (heap[p][0] <= heap[i][0]) break; [heap[p], heap[i]] = [heap[i], heap[p]]; i = p; } };
    const pop = () => { const top = heap[0], end = heap.pop()!; if (heap.length) { heap[0] = end; let i = 0; for (;;) { let m = i; for (const c of [2 * i + 1, 2 * i + 2]) if (c < heap.length && heap[c][0] < heap[m][0]) m = c; if (m === i) break; [heap[m], heap[i]] = [heap[i], heap[m]]; i = m; } } return top; };
    const goal = new Map(ports(by.get(link.to)!, false).filter((p) => !used[p.j * nx + p.i]).map((p) => [(p.j * nx + p.i) * 4 + ((p.d + 2) % 4), p.cost]));
    for (const p of ports(by.get(link.from)!, true)) if (!used[p.j * nx + p.i]) { const s = (p.j * nx + p.i) * 4 + p.d; best[s] = p.cost; push(p.cost, s); }
    let end = -1, endCost = Infinity;
    while (heap.length) {
      const [c, s] = pop(); if (c > best[s] || c >= endCost) continue;
      const d = s & 3, k = s >> 2, i = k % nx, j = (k - i) / nx;
      if (goal.has(s)) { const t = c + goal.get(s)!; if (t < endCost) { endCost = t; end = s; } continue; }
      for (let e = 0; e < 4; e++) {
        if (e === (d + 2) % 4) continue;
        const a = i + D[e][0], b = j + D[e][1]; if (a < 0 || b < 0 || a >= nx || b >= ny) continue;
        const q = b * nx + a, t = q * 4 + e; if (wall[q] && !goal.has(t)) continue;
        const flat = e % 2 === 0, u = used[q], cost = c + 1 + (e === d ? 0 : 9) + (u ? ((u & 1 && flat) || (u & 2 && !flat) ? 60 : 7) : 0);
        if (cost < best[t]) { best[t] = cost; prev[t] = s; push(cost, t); }
      }
    }
    if (end < 0) continue;
    const cells: [number, number, number][] = [];
    for (let s = end; s >= 0; s = prev[s]) { const k = s >> 2; cells.unshift([k % nx, Math.floor(k / nx), s & 3]); }
    cells.forEach(([i, j], n) => { const o = n ? cells[n] : cells[1] ?? cells[0]; used[j * nx + i] |= o[0] !== (cells[n - 1] ?? o)[0] || n === 0 ? 1 : 2; });
    const pts: [number, number][] = [];
    cells.forEach(([i, j], n) => { const p = cells[n - 1], q = cells[n + 1]; if (!p || !q || (p[0] !== q[0] && p[1] !== q[1])) pts.push([x0 + i * G, y0 + j * G]); });
    // the value sits on the longest level piece
    let at = pts[0], len = -1;
    for (let n = 1; n < pts.length; n++) { const l = Math.abs(pts[n][0] - pts[n - 1][0]); if (pts[n][1] === pts[n - 1][1] && l > len) { len = l; at = [(pts[n][0] + pts[n - 1][0]) / 2, pts[n][1]]; } }
    if (len < 24) { at = [(pts[0][0] + pts[1][0]) / 2 + 24, (pts[0][1] + pts[1][1]) / 2 + 9]; }
    wires.push({ link, pts, at, dy: -5 });
  }
  for (const w of wires) { const i = Math.round((w.at[0] - x0) / G), j = Math.round((w.at[1] - y0) / G); if (j > 0 && used[(j - 1) * nx + i] & 1) w.dy = 15; }
  return { wires, box: [x0, y0, (nx - 1) * G, (ny - 1) * G] as const };
}

/** What each wire carries right now. NaN where nothing flows because something else is driving. */
const LIVE: Record<string, (f: Frame, kt: number) => number> = {
  "signal:th_ref": (f) => f.inner?.th_ref ?? NaN, "signal:w_cmd": (f) => f.inner?.w_cmd ?? NaN, "signal:i_ff": (f) => f.inner?.i_ff ?? NaN, "signal:iq_unsat": (f) => f.inner?.iq_unsat ?? NaN, "signal:iq_ref": (f) => f.inner?.iq_ref ?? NaN,
  "signal:q_hat": (f) => f.inner?.q_hat ?? NaN, "signal:wm_hat": (f) => f.inner?.wm_hat ?? NaN, "signal:derate": (f) => f.inner?.limit ?? NaN,
  "signal:vq": (f) => f.state[6], "signal:tau_m": (f, kt) => kt * f.state[5], "signal:tau_t": (f) => f.state[9], "signal:q": (f) => f.state[13], "signal:qm": (f) => f.state[12], "signal:iq": (f) => f.state[5],
};
const UNITS: Record<string, string> = { "signal:th_ref": "rad", "signal:w_cmd": "rad/s", "signal:i_ff": "A", "signal:iq_unsat": "A", "signal:iq_ref": "A", "signal:q_hat": "rad", "signal:wm_hat": "rad/s", "signal:derate": "A", "signal:vq": "V", "signal:tau_m": "Nm", "signal:tau_t": "Nm", "signal:q": "rad", "signal:qm": "rad", "signal:iq": "A" };
const short = (v: number) => (!Number.isFinite(v) ? "" : (Math.abs(v) >= 100 ? v.toFixed(0) : Math.abs(v) >= 10 ? v.toFixed(1) : v.toFixed(2)).replace(/^-(0\.?0*)$/, "$1").replace("-", "−"));

export function Diagram({ data, twin }: { data: ControlData; twin: Twin }) {
  const { wires, box } = useMemo(() => route(data.blocks, data.links), [data]);
  const svg = useRef<SVGSVGElement>(null), sel = useSelected(), who = useRig((s) => s.who);
  const picked = data.blocks.find((b) => b.id === sel) ?? data.blocks.find((b) => b.id === "block:ctrl.vel_loop") ?? data.blocks[0];
  useEffect(() => {
    const kt = twin.plant.params.Kt.value;
    let next = 0;
    const put = (f: Frame) => {
      const now = performance.now(); if (now < next || !svg.current) return; next = now + 90;
      for (const el of svg.current.querySelectorAll<SVGTextElement>("[data-sig]")) { const t = short(LIVE[el.dataset.sig!]?.(f, kt) ?? NaN); if (el.textContent !== t) el.textContent = t; }
      const i = f.inner, over = !!i && Math.abs(i.iq_unsat) > i.limit + 1e-6;
      svg.current.querySelector('[data-block="block:ctrl.limits"]')?.classList.toggle("busy", over);
      svg.current.querySelector('[data-block="block:ctrl.pos_loop"]')?.classList.toggle("rest", !!i?.hold);
    };
    twin.on.add(put);
    return () => { twin.on.delete(put); };
  }, [twin, wires]);
  return (
    <div className="mo-diagram">
      <div className="k-scroll k-scrollbar mo-dia-scroll">
        <svg ref={svg} viewBox={box.join(" ")} className="mo-dia" role="group" aria-label="Block diagram of the controller. Click a block or a wire to talk about it.">
          <defs>
            <marker id="mo-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0 10 5 0 10z" fill="var(--ink)" /></marker>
            <pattern id="mo-hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><path d="M0 0V6" stroke="var(--ink)" strokeWidth="1.6" /></pattern>
          </defs>
          {wires.map((w) => <WireLine key={`${w.link.from}${w.link.to}${w.link.signal}`} w={w} />)}
          {data.blocks.map((b) => <BlockBox key={b.id} b={b} on={b.id === picked?.id} />)}
        </svg>
      </div>
      <p className="k-note">{who === "cascade" ? "The numbers on the wires are what the live joint above carries at this moment, in the units of the design. Hatched limits block: the current is being cut off." : "The cascade is not driving, so its own wires are empty. Motor, gears and load still show live values."}</p>
      {picked && <BlockSheet b={picked} />}
    </div>
  );
}
function WireLine({ w }: { w: Wire }) {
  const { e, props } = useCommentable(w.link.signal), d = w.pts.map((p, i) => `${i ? "L" : "M"}${p[0]} ${p[1]}`).join("");
  return (
    <g {...props} className="mo-wire" role="button" aria-label={`Signal: ${e.title}`}>
      <title>{`${e.title}${UNITS[w.link.signal] ? `, ${UNITS[w.link.signal]}` : ""}`}</title>
      <path className="hit" d={d} /><path className="ln" d={d} markerEnd="url(#mo-arrow)" />
      <text x={w.at[0]} y={w.at[1] + w.dy} textAnchor="middle" data-sig={w.link.signal} />
    </g>
  );
}
/** Two lines at most, broken where it reads best. */
function lines(t: string, n = 19): string[] {
  if (t.length <= n) return [t];
  const words = t.split(" "); let best = [t], gap = Infinity;
  for (let i = 1; i < words.length; i++) { const a = words.slice(0, i).join(" "), b = words.slice(i).join(" "), g = Math.max(a.length, b.length); if (g < gap) { gap = g; best = [a, b]; } }
  return best;
}
function BlockBox({ b, on }: { b: Block; on: boolean }) {
  const { e, props } = useCommentable(b.id), t = lines(b.title), plant = b.id.startsWith("block:plant");
  return (
    <g {...props} data-block={b.id} className={`mo-block ${plant ? "plant" : ""}`} data-on={on || undefined} role="button" aria-label={`${b.title}, ${b.kind}`} transform={`translate(${b.x} ${b.y})`}>
      <rect width={W} height={H} />
      <rect className="hatch" x={0} y={H - 9} width={W} height={9} fill="url(#mo-hatch)" />
      {t.map((l, i) => <text key={i} className="t" x={10} y={(t.length > 1 ? 20 : 25) + i * 15}>{l}</text>)}
      <text className="k" x={10} y={t.length > 1 ? 51 : 44}>{b.kind === e.title.toLowerCase() ? "" : b.kind}</text>
      {e.open > 0 && <g><rect className="n" x={W - 20} y={0} width={20} height={18} /><text x={W - 10} y={13} textAnchor="middle" className="nt">{e.open}</text></g>}
    </g>
  );
}
function BlockSheet({ b }: { b: Block }) {
  return (
    <div className="mo-sheet">
      <Commentable entity={b.id} className="mo-eq"><h3 className="k-h3">{b.title}</h3>{b.equation.split(/\s;\s+|,\s\s+/).map((l) => <code key={l}>{l}</code>)}</Commentable>
      <ul className="mo-facts">{b.entities.map((id) => <Fact key={id} id={id} />)}</ul>
    </div>
  );
}
function Fact({ id }: { id: string }) {
  const e = useEntity(id);
  return (
    <Commentable as="li" look="row" entity={id}>
      <span>{e.title}</span><b className="k-num">{e.entity?.value != null ? withUnit(e.entity.value, e.entity.unit === "1" ? "" : e.entity.unit) : e.entity?.unit ? `in ${e.entity.unit}` : "–"}</b>
      {e.entity && id.startsWith("param:") && <span className="k-note">{e.entity.note} <ConfidenceMark confidence={e.entity.confidence} bare /></span>}
    </Commentable>
  );
}
