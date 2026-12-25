/** The carrier as a flat drawing, one face at a time, seen the way you would hold it. Drawn here from electronics.json (and placement.json for the outlines). */
import { memo, type ReactNode } from "react";
import { EntityLink, hoverEntity, select, useCommentable, useSelected, type Electronics, type Layout } from "../../kit";
import { KIND_COLOR, padLabel, type Index, type Lit, type PlacedModule, type Placement } from "./model";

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

const outline = (m: PlacedModule | null, pins: Record<string, [number, number]> | undefined) => (m?.body?.length ? m.body : hull(Object.values(pins ?? {})));
/** Without an outline or a single pin nobody knows where the board sits: it is left out of the drawing. */
const drawn = (m: PlacedModule | undefined, pins: object | undefined) => !!m?.body?.length || Object.keys(pins ?? {}).length > 0;
function ModuleBox({ m, face, pins, lit, mx }: { m: PlacedModule | null; face: Face; pins: Record<string, [number, number]>; lit: boolean; mx: { id: string; side: string } }) {
  const { props } = useCommentable(mx.id), pts = outline(m, pins).map(([x, y]) => `${(flipX(face) * x).toFixed(2)},${(-y).toFixed(2)}`).join(" ");
  return <g {...props} className="el-mod" data-lit={lit || undefined} data-side={mx.side === face ? "here" : "other"}><polygon points={pts} /></g>;
}
/** The reference is always there; the plain name joins it where the board is wide enough. Drawn last, so no wire runs through it. */
function ModuleName({ m, face, pins, name }: { m: PlacedModule | null; face: Face; pins: Record<string, [number, number]>; name: string }) {
  const b = outline(m, pins), xs = b.map((p) => p[0]), ys = b.map((p) => p[1]), w = Math.max(...xs) - Math.min(...xs), h = Math.max(...ys) - Math.min(...ys), cx = flipX(face) * ((Math.max(...xs) + Math.min(...xs)) / 2), cy = -(Math.max(...ys) + Math.min(...ys)) / 2;
  // room for the rows of pins at both ends; on a small part the name stands above it
  const long = name.length * 1.12 < w - 5 && h > 8, small = Math.min(w, h) < 6.5;
  return <g className="el-name">{m?.ref && <text x={cx} y={small ? cy - h / 2 - 0.9 : cy + (long ? -0.4 : 1.2)} className="r">{m.ref}</text>}{(long || !m?.ref) && <text x={cx} y={cy + (m?.ref ? 2.5 : 0.8)}>{name}</text>}</g>;
}

export interface FaceProps { face: Face; ix: Index; layout: Layout | undefined; placement: Placement | undefined; lit: Lit; onlyWires?: Set<string>; view?: string; /** only wires and pins light up, the boards stay as they are */ calm?: boolean; children?: ReactNode }
export function BoardFace({ face, ix, layout, placement, lit, onlyWires, view, calm, children }: FaceProps) {
  const el: Electronics = ix.el, R = layout?.board_radius_mm ?? placement?.radius ?? 41, sx = flipX(face), pad = 3;
  const place = new Map(placement?.modules.map((m) => [m.id, m])), here = el.wires.filter((w) => w.side === face), sel = useSelected(), litNet = lit.net;
  const poly = (w: (typeof el.wires)[number]) => w.path.map(([x, y], i) => `${i ? "L" : "M"}${(sx * x).toFixed(2)} ${(-y).toFixed(2)}`).join("");
  const litModules = new Set<string>(litNet ? ix.modulesOfNet.get(litNet) ?? [] : lit.module ? [lit.module] : []);
  return (
    <svg className="el-board" viewBox={view ?? `${-R - pad} ${-R - pad} ${2 * (R + pad)} ${2 * (R + pad)}`} role="group" aria-label={`The ${face} face of the circuit carrier`}>
      <circle cx="0" cy="0" r={R} className="edge" />
      {(layout?.board_keepouts ?? placement?.screws ?? []).map((k, i) => <circle key={i} cx={sx * k.x} cy={-k.y} r={k.r} className="screw" />)}
      {el.modules.filter((m) => drawn(place.get(m.id), m.pins)).map((m) => <ModuleBox key={m.id} m={place.get(m.id) ?? null} face={face} pins={m.pins as Record<string, [number, number]>} lit={!calm && litModules.has(m.id)} mx={{ id: m.id, side: m.side }} />)}
      {here.map((w) => {
        const n = ix.net.get(w.net); if (onlyWires && !onlyWires.has(w.id)) return null;
        return <WireLine key={w.id} id={w.id} d={poly(w)} color={KIND_COLOR[n?.kind ?? "signal"]} width={n?.wire_mm ?? 0.5} state={litNet ? (w.net === litNet || w.id === lit.wire ? "lit" : "dim") : "plain"} />;
      })}
      {el.modules.filter((m) => m.side === face && drawn(place.get(m.id), m.pins)).map((m) => <ModuleName key={m.id} m={place.get(m.id) ?? null} face={face} pins={m.pins as Record<string, [number, number]>} name={place.get(m.id)?.title ?? m.id.slice(7)} />)}
      {el.modules.map((m) => Object.entries(m.pins ?? {}).map(([p, [x, y]]) => {
        const key = `${m.id.slice(7)}.${p}`, net = ix.netOfPin.get(key); if (!net) return null;
        return <Pin key={key} id={`pin:${key}`} x={sx * x} y={-y} on={litNet === net || (litModules.has(m.id) && !litNet)} here={m.side === face} label={padLabel(placement, m.id.slice(7), p)} kind={ix.net.get(net)?.kind ?? "signal"} selected={sel === `pin:${key}`} />;
      }))}
      {children}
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
export function BoardCard({ face, ...p }: Omit<FaceProps, "view" | "children" | "onlyWires">) {
  return (
    <figure className="el-face">
      <figcaption><b>{face === "front" ? "Motor side (front)" : "Cap side (rear)"}</b><span className="k-note">{face === "front" ? "As you see it with the front up." : "As you see it with the carrier turned over: left and right are swapped."}</span></figcaption>
      <BoardFace face={face} {...p} />
    </figure>
  );
}
/** What the short names on the drawings stand for. */
export function Refs({ placement }: { placement: Placement | undefined }) {
  if (!placement) return null;
  return <ul className="el-refs">{placement.modules.map((m) => <li key={m.id}><b>{m.ref}</b><EntityLink id={m.id}>{m.title}</EntityLink><span className="k-note">{m.side === "front" ? "motor side" : ""}</span></li>)}</ul>;
}
