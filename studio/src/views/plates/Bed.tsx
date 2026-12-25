/** A print plate seen from above, to scale: once as a small picture, once large with every part to press. */
import { memo, type KeyboardEvent } from "react";
import { hoverEntity, plural, useDesign, entityIndex, useHovered, type Plates } from "../../kit";
import type { Piece, Sheet } from "./parts";

type Bedding = Pick<Plates, "bed" | "no_print">;
const Corner = ({ b, id, step }: { b: Bedding; id: string; step: number }) => {
  const [w, h] = b.no_print, H = b.bed[1];
  return <><defs><pattern id={id} width={step} height={step} patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><path d={`M0 0V${step}`} className="pl-hatchline" strokeWidth={step * 0.42} /></pattern></defs><path d={`M0 ${H - h}H${w}V${H}H0Z`} fill={`url(#${id})`} className="pl-corner" /></>;
};

export const Thumb = memo(function Thumb({ s, b }: { s: Sheet; b: Bedding }) {
  return (
    <svg viewBox={`-3 -3 ${b.bed[0] + 6} ${b.bed[1] + 6}`} aria-hidden="true" className="pl-thumb">
      <rect width={b.bed[0]} height={b.bed[1]} className="pl-bedpaper" />
      <Corner b={b} id={`pl-c${s.n}`} step={9} />
      {s.pieces.map((p) => <path key={p.key} d={p.path} fillRule="evenodd" className="pl-toner" />)}
    </svg>
  );
});

/** What a finger meant: the part under it, or the nearest one within reach. Some parts are only a few millimetres wide. */
function nearest(pieces: Piece[], x: number, y: number, reach: number): Piece | null {
  let best: Piece | null = null, d0 = reach;
  for (const p of pieces) {
    if (x < p.box.x0 - reach || x > p.box.x1 + reach || y < p.box.y0 - reach || y > p.box.y1 + reach) continue;
    for (const r of p.rings) for (let j = 0; j < r.length; j += 2) {
      const k = (j + 2) % r.length, ax = r[j], ay = r[j + 1], ux = r[k] - ax, uy = r[k + 1] - ay, t = Math.max(0, Math.min(1, ((x - ax) * ux + (y - ay) * uy) / (ux * ux + uy * uy || 1))), d = Math.hypot(ax + ux * t - x, ay + uy * t - y);
      if (d < d0) { d0 = d; best = p; }
    }
  }
  // the empty middle of a ring still means the ring
  return best ?? pieces.find((p) => p.rings.some((r) => inside(r, x, y))) ?? null;
}
function inside(r: ArrayLike<number>, x: number, y: number): boolean {
  let on = false;
  for (let j = 0, k = r.length - 2; j < r.length; k = j, j += 2) if (r[j + 1] > y !== r[k + 1] > y && x < ((r[k] - r[j]) * (y - r[j + 1])) / (r[k + 1] - r[j + 1]) + r[j]) on = !on;
  return on;
}

export function useTitle() {
  const { manifest } = useDesign();
  return (p: Piece) => (p.id && manifest && entityIndex(manifest).byId.get(p.id)?.title) || p.name;
}

export function Bed({ s, b, picked, onPick, waits }: { s: Sheet; b: Bedding; picked: Piece | null; onPick: (p: Piece | null) => void; /** still to be measured */ waits: boolean }) {
  const [W, H] = b.bed, title = useTitle(), hover = useHovered(), step = W / 8;
  const say = picked && picked.plate === s.n ? picked : s.pieces.find((p) => p.id && p.id === hover) ?? null;
  const lines = Array.from({ length: 7 }, (_, i) => `M${(i + 1) * step} 0V${H}M0 ${(i + 1) * step}H${W}`).join("");
  return (
    <div className="pl-bed" data-entity={`plot:plates.bed`}>
      <svg viewBox={`-1 -1 ${W + 2} ${H + 2}`} role="group" aria-label={`Plate ${s.n} seen from above, ${plural(s.pieces.length, "part")}. The front of the printer is at the bottom.`}
        onClick={(e) => {
          const hit = (e.target as Element).closest<SVGGElement>("[data-i]");
          if (hit) { const p = s.pieces[Number(hit.dataset.i)]; return onPick(p === picked ? null : p); }
          const m = (e.currentTarget as SVGSVGElement).getScreenCTM(); if (!m) return;
          const q = new DOMPoint(e.clientX, e.clientY).matrixTransform(m.inverse()), reach = 22 / m.a;
          onPick(nearest(s.pieces, q.x, H - q.y, reach));
        }}>
        <defs><pattern id="pl-wait" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(-45)"><path d="M0 0V7" className="pl-hatchline" strokeWidth="3.6" /></pattern></defs>
        <rect width={W} height={H} className="pl-bedpaper" /><path d={lines} className="pl-grid" /><Corner b={b} id="pl-cbig" step={5} />
        {s.pieces.map((p) => {
          const on = picked === p, wait = waits && !!p.holds;
          return (
            <g key={p.key} data-i={p.i} data-entity={p.id ?? undefined} data-on={on || undefined} data-near={(!on && !!p.id && p.id === hover) || undefined} data-wait={wait || undefined} className="pl-piece" role="button" tabIndex={0} aria-pressed={on} aria-label={`${title(p)}${wait ? ", measure first" : ""}`}
              onKeyDown={(e: KeyboardEvent) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onPick(on ? null : p); } }}
              onPointerEnter={(e) => { if (e.pointerType === "mouse") hoverEntity(p.id); }} onPointerLeave={(e) => { if (e.pointerType === "mouse") hoverEntity(null); }}>
              <path d={p.path} fillRule="evenodd" className="pl-toner" style={wait && !on ? { fill: "url(#pl-wait)" } : undefined} />
            </g>);
        })}
      </svg>
      {say && <Name p={say} b={b} text={title(say)} />}
    </div>
  );
}

/** The name stands above its part, or below it when there is no room, and never leaves the plate. */
function Name({ p, b, text }: { p: Piece; b: Bedding; text: string }) {
  const [W, H] = b.bed, x = (p.box.x0 + p.box.x1) / 2 / W, high = p.box.y1 / H > 0.86, big = high && p.box.y0 / H < 0.14, y = big ? 0.5 : high ? 1 - p.box.y0 / H : 1 - p.box.y1 / H;
  return <span className="pl-name" role="status" style={{ left: `${x * 100}%`, top: `${y * 100}%`, transform: `translate(${-Math.round(x * 100)}%, ${big ? "-50%" : high ? "7px" : "calc(-100% - 7px)"})` }}>{text}</span>;
}
