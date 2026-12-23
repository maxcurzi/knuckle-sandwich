/** The carrier as a flat drawing, one face at a time, seen the way you would hold it. Drawn here from electronics.json (and placement.json for the outlines). */
import { memo } from "react";
import { hoverEntity, select, useCommentable, useSelected, type Electronics, type Layout } from "../../kit";
import { KIND_COLOR, type Index, type Lit, type PlacedModule, type Placement } from "./model";

export type Face = "front" | "rear";
/** Seen from the front the x axis points right; from the rear it points left. y is up in both. */
export const flipX = (face: Face) => (face === "rear" ? -1 : 1);

function hull(pins: [number, number][]): [number, number][] {
  const xs = pins.map((p) => p[0]), ys = pins.map((p) => p[1]), m = 2.2;
  const [x0, x1, y0, y1] = [Math.min(...xs) - m, Math.max(...xs) + m, Math.min(...ys) - m, Math.max(...ys) + m];
  return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
}

const WireLine = memo(function WireLine({ id, d, color, width, state }: { id: string; d: string; color: string; width: number; state: "lit" | "dim" | "plain" }) {
  const { props } = useCommentable(id);
  return (
    <g {...props} className="el-wire" data-state={state} aria-label={id}>
      <path d={d} className="hit" strokeWidth={Math.max(width, 2.2)} />
      {state === "lit" && <path d={d} className="halo" strokeWidth={width + 2.2} />}
      <path d={d} fill="none" stroke={color} strokeWidth={width} strokeLinecap="round" strokeLinejoin="round" />
    </g>
  );
});

function ModuleBox({ m, face, pins, lit, mx }: { m: PlacedModule | null; face: Face; pins: Record<string, [number, number]>; lit: boolean; mx: { id: string; title: string; side: string } }) {
  const { props } = useCommentable(mx.id);
  const poly = m?.body?.length ? m.body : hull(Object.values(pins));
  const pts = poly.map(([x, y]) => `${(flipX(face) * x).toFixed(2)},${(-y).toFixed(2)}`).join(" ");
  const cx = poly.reduce((a, p) => a + p[0], 0) / poly.length, cy = poly.reduce((a, p) => a + p[1], 0) / poly.length;
  return (
    <g {...props} className="el-mod" data-lit={lit || undefined} data-side={mx.side === face ? "here" : "other"}>
      <polygon points={pts} />
      {mx.side === face && <text x={flipX(face) * cx} y={-cy} textAnchor="middle" dominantBaseline="middle">{mx.title}</text>}
    </g>
  );
}

export function BoardFace({ face, ix, layout, placement, lit, onlyWires }: { face: Face; ix: Index; layout: Layout | undefined; placement: Placement | undefined; lit: Lit; onlyWires?: Set<string> }) {
  const el: Electronics = ix.el, R = layout?.board_radius_mm ?? placement?.radius ?? 41, sx = flipX(face);
  const pad = 4, view = `${-R - pad} ${-R - pad} ${2 * (R + pad)} ${2 * (R + pad)}`;
  const place = new Map(placement?.modules.map((m) => [m.id, m]));
  const here = el.wires.filter((w) => w.side === face);
  const sel = useSelected();
  const litNet = lit.net;
  const poly = (w: (typeof el.wires)[number]) => w.path.map(([x, y], i) => `${i ? "L" : "M"}${(sx * x).toFixed(2)} ${(-y).toFixed(2)}`).join("");
  const litModules = new Set<string>(litNet ? ix.modulesOfNet.get(litNet) ?? [] : lit.module ? [lit.module] : []);
  return (
    <svg className="el-board" viewBox={view} role="img" aria-label={`The ${face} face of the circuit carrier`}>
      <circle cx="0" cy="0" r={R} className="edge" />
      {(layout?.board_keepouts ?? placement?.screws ?? []).map((k, i) => <circle key={i} cx={sx * k.x} cy={-k.y} r={k.r} className="screw" />)}
      {el.modules.map((m) => {
        const pl = place.get(m.id);
        return <ModuleBox key={m.id} m={pl ?? null} face={face} pins={m.pins as Record<string, [number, number]>} lit={litModules.has(m.id)} mx={{ id: m.id, title: pl?.title ?? m.id.slice(7), side: m.side }} />;
      })}
      {here.map((w) => {
        const n = ix.net.get(w.net), color = KIND_COLOR[n?.kind ?? "signal"];
        const state = litNet ? (w.net === litNet || w.id === lit.wire ? "lit" : "dim") : "plain";
        if (onlyWires && !onlyWires.has(w.id)) return null;
        return <WireLine key={w.id} id={w.id} d={poly(w)} color={color} width={n?.wire_mm ?? 0.5} state={state} />;
      })}
      {el.modules.filter((m) => m.side === face || true).map((m) => Object.entries(m.pins).map(([p, [x, y]]) => {
        const net = ix.netOfPin.get(`${m.id.slice(7)}.${p}`);
        if (!net) return null;
        const on = litNet === net, inMod = litModules.has(m.id) && !litNet;
        return <Pin key={`${m.id}.${p}`} id={`pin:${m.id.slice(7)}.${p}`} x={sx * x} y={-y} on={on || inMod} here={m.side === face} label={p} kind={ix.net.get(net)?.kind ?? "signal"} selected={sel === `pin:${m.id.slice(7)}.${p}`} />;
      }))}
    </svg>
  );
}

function Pin({ id, x, y, on, here, label, kind, selected }: { id: string; x: number; y: number; on: boolean; here: boolean; label: string; kind: string; selected: boolean }) {
  return (
    <g className="el-pin" data-on={on || undefined} data-here={here || undefined} data-selected={selected || undefined} onMouseEnter={() => hoverEntity(id)} onMouseLeave={() => hoverEntity(null)} onClick={(e) => { e.stopPropagation(); select(id); }} tabIndex={-1}>
      <circle cx={x} cy={y} r={on ? 1.5 : 1.05} fill={KIND_COLOR[kind]} />
      {on && <text x={x} y={y - 2.2} textAnchor="middle">{label}</text>}
    </g>
  );
}

/** One face with its title, and the net it is lit for. */
export function BoardCard({ face, ...p }: { face: Face; ix: Index; layout: Layout | undefined; placement: Placement | undefined; lit: Lit }) {
  return (
    <figure className="el-face">
      <figcaption><b>{face === "front" ? "Motor side (front)" : "Cap side (rear)"}</b><span className="k-note">{face === "front" ? "Seen from the motor, the way you look at it with the carrier front side up." : "Seen from the rear cap, the way you look at it with the carrier turned over: left and right are swapped."}</span></figcaption>
      <BoardFace face={face} {...p} />
    </figure>
  );
}
