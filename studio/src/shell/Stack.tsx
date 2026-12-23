/** The sandwich as navigation. Every slab is one layer of the joint; its height follows the layer's real thickness and the word is set to fill it. */
import { useEffect, useMemo, useState, type CSSProperties } from "react";
import { bands, LAYERS, layerOf, type Layer, type LayerId } from "../data/layers";
import type { Layout, Status } from "../data/types";
import { useArtifact, useDesign, useStore } from "../data/store";
import { num } from "../data/format";
import { routeHref } from "../data/route";
import { StatusIcon } from "../pair/bits";
import { useKnockOn } from "../pair/entity";
import { useSize } from "../charts/core";

// ------------------------------------------------------------------ type fitting: measure each word once, then it is arithmetic
interface Metrics { cap: number; w: Record<string, [number, number, number]> }
let metrics: Metrics | null = null;
async function measureWords(words: string[]): Promise<Metrics> {
  if (metrics) return metrics;
  await document.fonts.load("900 100px Anybody", "GEARS").catch(() => []);
  const box = document.createElement("span");
  box.style.cssText = "position:absolute;visibility:hidden;white-space:nowrap;font:900 100px/1 Anybody,sans-serif;letter-spacing:0";
  document.body.append(box);
  const w: Metrics["w"] = {};
  for (const word of words) { box.textContent = word; w[word] = [50, 100, 150].map((s) => { box.style.fontStretch = `${s}%`; return box.getBoundingClientRect().width / 100; }) as [number, number, number]; }
  box.remove();
  const ctx = document.createElement("canvas").getContext("2d")!;
  ctx.font = "900 200px Anybody, sans-serif";
  metrics = { cap: ctx.measureText("H").actualBoundingBoxAscent / 200 || 0.72, w };
  return metrics;
}
/** Size, width axis and, for the tallest slabs, a plain stretch like type pulled on a photocopier: the word fills W x H. */
function fit(m: Metrics, word: string, W: number, H: number) {
  const [a, b, c] = m.w[word];
  let size = H / m.cap;
  if (a * size > W) size = W / a;
  const t = W / size;
  const stretch = t <= b ? 50 + (50 * (t - a)) / Math.max(1e-6, b - a) : t <= c ? 100 + (50 * (t - b)) / Math.max(1e-6, c - b) : 150;
  const s = Math.max(50, Math.min(150, stretch));
  const w = (s <= 100 ? a + ((b - a) * (s - 50)) / 50 : b + ((c - b) * (s - 100)) / 50) * size;
  const cap = size * m.cap;
  return { size, stretch: s, squeeze: Math.min(1.75, W / w), pull: Math.min(2.4, Math.max(1, H / cap)), cap };
}
export function FitWord({ word, W, H }: { word: string; W: number; H: number }) {
  const [m, setM] = useState(metrics);
  useEffect(() => { if (!m) void measureWords([...LAYERS.map((l) => l.word.toUpperCase()), "KNUCKLE", "SANDWICH"]).then(setM); }, []);
  if (W < 8 || H < 6) return null;
  const f = m ? fit(m, word, W, H) : null;
  return (
    <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} aria-hidden="true" className="fitword">
      {f && <text fontSize={f.size} style={{ fontStretch: `${f.stretch}%` }} transform={`translate(0 ${(H / 2 + (f.cap * f.pull) / 2).toFixed(2)}) scale(${f.squeeze.toFixed(4)} ${f.pull.toFixed(4)})`}>{word}</text>}
    </svg>
  );
}

export function useLayerStatus() {
  const { manifest } = useDesign();
  const knock = useKnockOn();
  return useMemo(() => {
    const out = {} as Record<LayerId, { fail: number; warn: number; unknown: number; moves: number }>;
    for (const l of LAYERS) out[l.id] = { fail: 0, warn: 0, unknown: 0, moves: 0 };
    if (manifest) {
      for (const c of manifest.checks) if (c.status !== "pass") out[layerOf(c)][c.status]++;
      if (knock.size) { const dom = new Map(manifest.entities.map((e) => [e.id, e])); for (const id of knock.keys()) { const e = dom.get(id); if (e) out[layerOf(e)].moves++; } }
    }
    return out;
  }, [manifest, knock]);
}

function Slab({ layer, h, w, mm, on, compact, onPick }: { layer: Layer; h: number; w: number; mm: number | null; on: boolean; compact: boolean; onPick?: () => void }) {
  const st = useLayerStatus()[layer.id];
  const hot = useStore((s) => s.hover === `layer:${layer.id}`);
  const mark: [Status, number] | null = st.fail ? ["fail", st.fail] : st.unknown ? ["unknown", st.unknown] : st.warn ? ["warn", st.warn] : null;
  const cap = compact ? 0 : 19, pad = compact ? 6 : 9;
  return (
    <a className={`slab t-${layer.tone}`} href={routeHref({ view: layer.id, vs: undefined })} data-slab={layer.id} aria-current={on ? "page" : undefined} data-hot={hot || undefined} style={{ height: h } as CSSProperties}
      aria-label={`${layer.word}: ${layer.does}${st.fail ? `. ${st.fail} failing` : ""}`} title={compact ? `${layer.word}: ${layer.thing}` : undefined} onClick={onPick}
      onMouseEnter={() => useStore.setState({ hover: `layer:${layer.id}` })} onMouseLeave={() => useStore.setState({ hover: null })}>
      {/* in a thin slab the word makes room for the status mark, in a tall one the mark sits above it */}
      <FitWord word={layer.word.toUpperCase()} W={w - pad * 2 - (mark && !compact && h < 100 ? 20 : 0)} H={h - cap - (compact ? 14 : 15)} />
      {!compact && <span className="slab-cap"><span>{layer.thing}</span>{mm != null && <span>{num(mm)} mm</span>}</span>}
      {mark && <span className={`slab-mark ${mark[0]}`}><StatusIcon status={mark[0]} size={11} />{mark[1] > 1 && mark[1]}</span>}
      {st.moves > 0 && <span className="slab-moves">{st.moves}{!compact && (st.moves === 1 ? " moves" : " move")}</span>}
    </a>
  );
}

/** `active` is the layer on screen, or null on the overview. */
export function Stack({ active, onPick }: { active: LayerId | null; onPick?: () => void }) {
  const layout = useArtifact<Layout>("layout.json");
  const [ref, w, h] = useSize<HTMLDivElement>();
  const B = useMemo(() => bands(layout.data), [layout.data]);
  const compact = w > 0 && w < 150;
  const heights = useMemo(() => {
    const gap = 3, min = compact ? 40 : Math.min(52, (h - gap * 6) / 7), free = Math.max(0, h - gap * (LAYERS.length - 1) - min * LAYERS.length), sum = B.reduce((a, b) => a + (b.mm ?? 0), 0);
    return B.map((b) => min + (sum ? ((b.mm ?? 0) / sum) * free : free / B.length));
  }, [B, h, compact]);
  return (
    <nav className="stack" ref={ref} aria-label="Layers of the joint, output side first">
      {w > 0 && LAYERS.map((l, i) => <Slab key={l.id} layer={l} h={heights[i]} w={w} mm={B[i].mm} on={active === l.id} compact={compact} onPick={onPick} />)}
    </nav>
  );
}

export function Wordmark({ w, small }: { w: number; small?: boolean }) {
  const h = small ? 13 : 17;
  return <span className={`wordmark ${small ? "small" : ""}`}><FitWord word="KNUCKLE" W={w} H={h} /><i /><FitWord word="SANDWICH" W={w} H={h} /></span>;
}
