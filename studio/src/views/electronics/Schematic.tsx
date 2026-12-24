/** A bus-style schematic generated from the netlist: modules across the top, one horizontal line per net, a drop wherever a pin joins it.
 *  It is drawn here from electronics.json, so it always matches the wires. The stage's own drawing of the same netlist is offered next to it. */
import { useMemo } from "react";
import { hoverEntity, select, useHovered, useSelected, type Electronics } from "../../kit";
import { KIND_COLOR, type Index, type Lit } from "./model";

const KIND_ORDER: Record<string, number> = { power: 0, ground: 1, phase: 2, signal: 3 };
const PIN_W = 22, MOD_GAP = 14, ROW = 20, TOP = 100, LEFT = 12, NAMES = 88;

const clip = (t: string, w: number) => { const n = Math.max(4, Math.floor(w / 6.4)); return t.length <= n ? t : `${t.slice(0, n - 1)}…`; };

export function Schematic({ ix, lit, title, refOf, pinOf }: { ix: Index; lit: Lit; title: (id: string) => string; refOf: (id: string) => string; pinOf: (id: string, pin: string) => string }) {
  const el: Electronics = ix.el;
  const hover = useHovered(), sel = useSelected();
  const g = useMemo(() => {
    const used = new Map<string, string[]>();                       // module id -> pin names that are on a net
    for (const n of el.nets) for (const p of n.pins) { const [m, pin] = [`module:${p.split(".")[0]}`, p.split(".")[1]]; const a = used.get(m) ?? []; if (!a.includes(pin)) a.push(pin); used.set(m, a); }
    // modules in order of how many nets they share with the one before: keeps neighbours together
    const left = el.modules.map((m) => m.id).filter((id) => used.has(id));
    const order: string[] = [];
    const start = left.sort((a, b) => (used.get(b)!.length - used.get(a)!.length))[0];
    if (start) { order.push(start); left.splice(left.indexOf(start), 1); }
    while (left.length) {
      const last = order[order.length - 1], nl = new Set(ix.netsOfModule.get(last));
      left.sort((a, b) => [...(ix.netsOfModule.get(b) ?? [])].filter((n) => nl.has(n)).length - [...(ix.netsOfModule.get(a) ?? [])].filter((n) => nl.has(n)).length);
      order.push(left.shift()!);
    }
    const boxes: { id: string; x: number; w: number; pins: Map<string, number> }[] = [];
    let x = LEFT;
    for (const id of order) {
      const pins = [...used.get(id)!].sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
      const w = Math.max(64, pins.length * PIN_W + 10);
      boxes.push({ id, x, w, pins: new Map(pins.map((p, i) => [p, x + 8 + PIN_W / 2 + i * PIN_W])) });
      x += w + MOD_GAP;
    }
    const nets = [...el.nets].sort((a, b) => KIND_ORDER[a.kind] - KIND_ORDER[b.kind] || a.id.localeCompare(b.id, undefined, { numeric: true }));
    const rows = new Map(nets.map((n, i) => [n.id, TOP + 14 + i * ROW]));
    return { boxes, nets, rows, width: x + 12, height: TOP + 14 + nets.length * ROW + 14 };
  }, [el]);
  const mx = (m: string, pin: string) => g.boxes.find((b) => b.id === m)?.pins.get(pin);
  /** a net may name a pin of a board the file does not list */
  const spots = (pins: string[]) => pins.map((p) => ({ p, x: mx(`module:${p.split(".")[0]}`, p.split(".")[1]) })).filter((q): q is { p: string; x: number } => q.x != null);
  const litMods = new Set(lit.net ? ix.modulesOfNet.get(lit.net) ?? [] : lit.module ? [lit.module] : []);
  const litNets = new Set(lit.net ? [lit.net] : lit.module ? ix.netsOfModule.get(lit.module) ?? [] : []);
  const any = litNets.size > 0 || litMods.size > 0;
  const on = (id: string) => hover === id || sel === id;
  const state = (id: string) => (litNets.has(id) ? "lit" : any ? "dim" : "plain");
  return (
    <div className="k-scroll el-sch-wrap">
      {/* the names stay put while the drawing scrolls */}
      <svg className="el-sch el-sch-names" width={NAMES} height={g.height} aria-hidden="true">{g.nets.map((n) => { const y = g.rows.get(n.id)!; return <g key={n.id} className="el-sch-net" data-state={state(n.id)} data-selected={on(n.id) || undefined} onMouseEnter={() => hoverEntity(n.id)} onMouseLeave={() => hoverEntity(null)} onClick={() => select(n.id)}><rect className="hit" x={0} y={y - ROW / 2} width={NAMES} height={ROW} /><text x={NAMES - 8} y={y + 4} textAnchor="end" className="nm">{n.id.slice(4)}</text></g>; })}</svg>
      <svg className="el-sch" width={g.width} height={g.height} role="img" aria-label="Schematic generated from the netlist: modules across the top, one line per net">
        {g.nets.map((n) => {
          const at = spots(n.pins), xs = at.map((q) => q.x), y = g.rows.get(n.id)!;
          const c = KIND_COLOR[n.kind];
          return (
            <g key={n.id} className="el-sch-net" data-state={state(n.id)} data-selected={on(n.id) || undefined} onMouseEnter={() => hoverEntity(n.id)} onMouseLeave={() => hoverEntity(null)} onClick={() => select(n.id)}>
              <rect className="hit" x={0} y={y - ROW / 2} width={g.width} height={ROW} />
              {xs.length > 1 && <line x1={Math.min(...xs)} x2={Math.max(...xs)} y1={y} y2={y} stroke={c} strokeWidth={n.wire_mm > 0.6 ? 3.2 : 2} />}
              {at.map(({ p, x }) => { return <g key={p}><line x1={x} x2={x} y1={TOP} y2={y} stroke={c} strokeWidth="1.2" /><circle cx={x} cy={y} r="3.2" fill={c} /></g>; })}
            </g>
          );
        })}
        {g.boxes.map((b) => (
          <g key={b.id} className="el-sch-mod" data-lit={litMods.has(b.id) || undefined} data-selected={on(b.id) || undefined} onMouseEnter={() => hoverEntity(b.id)} onMouseLeave={() => hoverEntity(null)} onClick={() => select(b.id)}>
            <rect x={b.x} y={10} width={b.w} height={TOP - 10} />
            <text x={b.x + b.w / 2} y={27} textAnchor="middle" className="t"><title>{title(b.id)}</title>{refOf(b.id) || clip(title(b.id), b.w)}</text>
            {refOf(b.id) && title(b.id).length * 6.1 < b.w && <text x={b.x + b.w / 2} y={43} textAnchor="middle" className="s">{title(b.id)}</text>}
            {[...b.pins].map(([pin, x]) => (
              <g key={pin}><text transform={`translate(${x + 3.5} ${TOP - 5}) rotate(-90)`} className="p">{pinOf(b.id, pin)}</text></g>
            ))}
          </g>
        ))}
      </svg>
    </div>
  );
}
