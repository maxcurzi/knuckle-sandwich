/** The sandwich as navigation. Every slab is one layer of the joint; its height follows the layer's real thickness in the version on screen, and the word is
 *  pulled to fill it. How the slabs are cut, leaned, torn and inked is the skin's `rail` recipe. */
import { useMemo, type CSSProperties } from "react";
import { useSize } from "../charts/core";
import { num } from "../data/format";
import { bands, KIND, LAYERS, layersNamed, layersOf, PLACES, type Band, type Layer, type LayerId } from "../data/layers";
import { routeHref } from "../data/route";
import { useArtifact, useDesign, useStore } from "../data/store";
import { isOver, type Layout, type Status } from "../data/types";
import { StatusIcon } from "../pair/bits";
import { useKnockOn } from "../pair/entity";
import { d, tear, type Pt } from "../skins/engine/paper";
import { hash, rng } from "../skins/engine/seed";
import { useLook } from "../skins/look";
import { Word } from "../skins/Word";
import { useArt, type Art } from "../stage/press";

export interface LayerStatus { fail: number; warn: number; unknown: number; /** how many of the warnings are past their own limit */ over: number; moves: number }
/** How big a layer is, in millimetres or whatever its kind of design counts in. */
const sizeOf = (b: Band) => b.size ?? b.mm ?? 0;
export const sayBand = (b: Band | undefined): string | null => (!b || (b.size ?? b.mm) == null ? null : `${num(sizeOf(b))} ${b.unit ?? "mm"}`);
/** What every layer has to say. A check that concerns two layers shows on both. */
export function useLayerStatus() {
  const { manifest } = useDesign(), knock = useKnockOn();
  return useMemo(() => {
    const out = {} as Record<LayerId, LayerStatus>;
    for (const l of LAYERS) out[l.id] = { fail: 0, warn: 0, unknown: 0, over: 0, moves: 0 };
    if (manifest) {
      for (const c of manifest.checks) if (c.status !== "pass" && c.id !== "check:pack.release") for (const l of layersOf(c)) { out[l][c.status]++; if (isOver(c)) out[l].over++; }
      if (knock.size) { const dom = new Map(manifest.entities.map((e) => [e.id, e])); for (const id of knock.keys()) { const e = dom.get(id); if (e) for (const l of layersOf({ id: e.id, domain: e.domain as never, entities: [] })) out[l].moves++; } }
    }
    return out;
  }, [manifest, knock]);
}
/** Layers with something physical that fails. A bookkeeping check does not colour a part red. */
export function useLitLayers(): Partial<Record<LayerId, "fail">> {
  const { manifest: m } = useDesign();
  return useMemo(() => Object.fromEntries((m?.checks ?? []).filter((c) => c.status === "fail").flatMap((c) => layersNamed(c).map((l) => [l, "fail" as const]))), [m]);
}
/** Everything a layer has to say, worst first. A warning past its own limit goes before an unknown, so it is never the one that is hidden. */
export const marksOf = (s: LayerStatus): [Status, number][] => ([["fail", s.fail], ...(s.over ? [["warn", s.warn], ["unknown", s.unknown]] : [["unknown", s.unknown], ["warn", s.warn]])] as [Status, number][]).filter(([, n]) => n > 0);
export const worstOf = (s: LayerStatus): [Status, number] | null => marksOf(s)[0] ?? null;
const sayOf = (s: LayerStatus) => marksOf(s).map(([k, n]) => (k === "fail" ? `${n} failing` : k === "unknown" ? `${n} not known yet` : `${n} ${n === 1 ? "warning" : "warnings"}${s.over ? `, ${s.over} over the limit` : ""}`)).join(", ");

/** px of stack over which the knife takes its full cut */
const TALL = 730;
interface SlabProps { layer: Layer; i: number; y: number; h: number; w: number; /** height of the whole stack */ all: number; /** what its size is, in words */ mm: string | null; on: boolean; compact: boolean; full: boolean; st: LayerStatus; art?: Art; onPick?: () => void }
function Slab({ layer, i, y, h, w, all, mm, on, compact, full, st, art, onPick }: SlabProps) {
  const { rail: R, lettering } = useLook((s) => s.skin), quiet = useLook((s) => s.quiet), hot = useStore((s) => s.hover === `layer:${layer.id}`);
  const thin = h < (R.caption === "slip" ? 62 : 54), marks = marksOf(st).slice(0, compact || (thin && mm != null && !st.over) ? 1 : 2), tower = marks.length > 1 && h >= 96, mark = marks[0] ?? null, skin = on ? { ...R.slab[layer.id], ...R.open, hatch: false } : R.slab[layer.id], k = quiet ? 0.35 : 1;
  const g = useMemo(() => {
    // a tall window must not cut the lowest slabs so short that their captions no longer fit
    const knife = R.knife * (full ? 0.35 : compact ? 0.22 : Math.min(1, TALL / all)), tilt = Math.min(R.tilt, h * 0.12) * k * (compact ? 0.5 : 1), t = (n: number) => (n % 2 ? -1 : 1) * tilt * (0.7 + 0.3 * rng(hash(`t${n}`))());
    const a = t(i), b = t(i + 1), out = on ? (full ? 6 : R.out) : 0, x0 = w - knife * y + out, x1 = w - knife * (y + h) + out, spike = on && !full && !compact ? R.spike * k : 0;
    const q: Pt[] = [[0, a / 2], [x0, -a / 2], ...(spike ? [[(x0 + x1) / 2 + 1, h * 0.32], [x0 + spike, h * 0.45], [(x0 + x1) / 2, h * 0.62]] as Pt[] : []), [x1, h - b / 2], [0, h + b / 2]];
    const kind = { flat: "k", knife: "k", torn: quiet ? "c" : "t", cut: "c" } as const, n = q.length;
    const s = tear(q, `k${kind[R.right].repeat(n - 3)}k${kind[R.left]}`, rng(i * 13 + 4));
    return { face: d(s.face), core: s.core && d(s.core), xr: Math.min(x0, x1) - out, a, b };
  }, [R, h, w, y, all, on, compact, full, i, k, quiet]);
  // the word gets what the caption, the mark and the knife leave over
  const cap = compact || thin ? 0 : 18, padX = compact ? 7 : 14, ws = marks.map(([, n]) => (n > 1 ? 44 : 30)), mw = !mark || compact ? 0 : 2 + (tower ? Math.max(...ws) : ws.reduce((a, b) => a + b, 0)), W = g.xr - padX * 2 + (R.warp ? 4 : 0) - mw - (thin && !compact && mm != null ? (R.caption === "slip" ? 66 : 50) : 0), H = h - cap - (compact ? 14 : h > 90 ? 20 : 15), top = compact ? 7 : h > 90 ? 9 : 7;
  const quad = R.warp && !compact ? ([[0, g.a * 0.42], [W, -g.a * 0.42], [W, H - g.b * 0.42], [0, H + g.b * 0.42]] as const) : undefined;
  return (
    <a className="slab" href={routeHref({ view: layer.id, vs: undefined, at: undefined })} data-slab={layer.id} aria-current={on ? "page" : undefined} data-hot={hot || undefined} onClick={onPick} title={compact ? `${layer.word}: ${layer.thing}` : undefined}
      style={{ top: y, height: h, width: g.xr, zIndex: on ? 6 : undefined, color: skin.ink, ["--k" as string]: i } as CSSProperties}
      aria-label={`${layer.word}: ${layer.does}${mark ? `. ${sayOf(st)}` : ""}${mm != null ? `. ${mm}` : ""}`}
      // a finger does not hover: a tap would leave the layer lit for good
      onPointerEnter={(e) => { if (e.pointerType === "mouse") useStore.setState({ hover: `layer:${layer.id}` }); }} onPointerLeave={() => useStore.setState({ hover: null })} onFocus={(e) => { if (e.currentTarget.matches(":focus-visible")) useStore.setState({ hover: `layer:${layer.id}` }); }} onBlur={() => useStore.setState({ hover: null })}>
      {R.filling && art && !compact && <span className="slab-tuck" aria-hidden="true"><img className="slab-fill" src={art.url} alt="" draggable={false} style={{ width: w * 0.82, height: (w * 0.82 * art.h) / art.w }} /></span>}
      <span className="slab-in">
        <svg className="slab-paper" width={w} height={h} aria-hidden="true">
          <path className="slab-sh" d={g.core ?? g.face} />
          {g.core && <path d={g.core} style={{ fill: "var(--fibre)" }} />}
          <path className="slab-fa" d={g.face} style={{ fill: skin.fill }} />
          {skin.hatch && !quiet && <path d={g.face} fill="url(#ks-hatch)" />}
        </svg>
        <span className="slab-word" style={{ left: padX, top }}><Word text={layer.word} face={lettering.layer[layer.id]} w={W} h={H} quad={quad} ghost={quiet ? undefined : skin.ghost} off={[2.5, 2.5]} pull={compact ? 6 : undefined} /></span>
        {!compact && (thin ? mm != null && <span className="slab-cap thin" style={{ right: 12 + mw }}>{mm}</span>
          : <span className={`slab-cap ${R.caption}`} style={{ left: padX, width: g.xr - padX * 2, background: skin.hatch ? skin.fill : undefined }}><span>{layer.thing}</span>{mm != null && <span>{mm}</span>}</span>)}
        {mark && <span className="slab-marks" data-tower={tower || undefined} style={compact ? { right: 2, top: 2 } : { right: 12, top: thin ? Math.max(3, (h - 28) / 2) : 8 }}>{marks.map(([s, n]) => <span key={s} className={`slab-mark ${s}`}><StatusIcon status={s} size={compact ? 11 : 15} />{n > 1 && <b>{n}</b>}</span>)}</span>}
        {st.moves > 0 && <span className="slab-moves">{st.moves}{!compact && (st.moves === 1 ? " moves" : " move")}</span>}
      </span>
    </a>
  );
}

/** Where every slab lies. Each gets `min`, and what is left goes by size: all of it for a joint, whose slabs show real thicknesses (`by` 1), a part of it for a
 *  design with a few groups, where one heavy group would press the others flat. A slab without a size gets an average share. */
function heights(B: Band[], h: number, gap: number, min: number, by: number): { y: number; h: number }[] {
  const n = B.length, least = Math.min(min, (h - gap * (n - 1)) / n), free = Math.max(0, h - gap * (n - 1) - least * n), known = B.filter((b) => sizeOf(b) > 0), mean = known.length && by < 1 ? known.reduce((a, b) => a + sizeOf(b), 0) / known.length : 0;
  const share = B.map((b) => sizeOf(b) || mean), sum = share.reduce((a, b) => a + b, 0);
  let y = 0;
  return share.map((x) => { const height = least + free * (sum ? by * (x / sum) + (1 - by) / n : 1 / n), r = { y, h: height }; y += height + gap; return r; });
}

/** `active` is the layer on screen, or null on the overview. `full` is the whole-screen version on a phone. */
export function Stack({ active, onPick, full = false }: { active: LayerId | null; onPick?: () => void; full?: boolean }) {
  const layout = useArtifact<Layout>("layout.json"), [ref, w, h] = useSize<HTMLDivElement>(), R = useLook((s) => s.skin.rail), status = useLayerStatus();
  // the kind is one object for each open design, so the slabs are cut again when another design comes on screen
  const kind = KIND, B = useMemo(() => bands(layout.data), [layout.data, kind]), compact = w > 0 && w < 150;
  const lit = useLitLayers(), arts = useArt(PLACES, lit);
  const at = useMemo(() => heights(B, h, compact ? Math.min(3, R.gap) : R.gap, compact ? 40 : 46, kind.even ?? 1), [B, h, compact, R.gap, kind]);
  return (
    <nav className={`stack ${compact ? "compact" : ""} ${full ? "full" : ""}`} ref={ref} aria-label={`Layers of the ${KIND.noun}, from the top down`}
      onKeyDown={(e) => { if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return; const all = [...e.currentTarget.querySelectorAll<HTMLElement>(".slab")], i = all.indexOf(document.activeElement as HTMLElement); if (i < 0) return; e.preventDefault(); all[(i + (e.key === "ArrowDown" ? 1 : -1) + all.length) % all.length].focus(); }}>
      <svg width="0" height="0" aria-hidden="true" style={{ position: "absolute" }}><defs><pattern id="ks-hatch" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(12)"><path d="M0 0V8" stroke="#10120e" strokeOpacity=".2" strokeWidth="3" /></pattern></defs></svg>
      {w > 0 && h > 200 && LAYERS.map((l, i) => at[i] && <Slab key={l.id} layer={l} i={i} y={at[i].y} h={at[i].h} w={w} all={h} mm={sayBand(B[i])} on={active === l.id} compact={compact} full={full} st={status[l.id]} art={arts[l.id]} onPick={onPick} />)}
    </nav>
  );
}

export function Wordmark({ w, small }: { w: number; small?: boolean }) {
  const h = small ? 13 : 21, face = useLook((s) => s.skin.lettering.brand);
  return <span className={`wordmark ${small ? "small" : ""}`}><Word text="Knuckle" face={face} w={w} h={h} /><i /><Word text="Sandwich" face={face} w={w} h={h} /></span>;
}
