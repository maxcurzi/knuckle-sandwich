/** What moves if this moves. A list for the panel and a map for the big sheet, both walked from depends_on. */
import { useMemo, useState } from "react";
import { plural, withUnit } from "../data/format";
import { useDesign } from "../data/store";
import type { Manifest } from "../data/types";
import { StatusMark } from "./bits";
import { entityIndex, hoverEntity, kindOf, select, walk, type EntityIndex } from "./entity";

const KIND_WORD: Record<string, [string, string]> = { Part: ["part", "parts"], Check: ["check", "checks"], Parameter: ["number", "numbers"], Wire: ["wire", "wires"], Net: ["net", "nets"], Plot: ["plot", "plots"], Block: ["block", "blocks"], Board: ["board", "boards"], Requirement: ["requirement", "requirements"], Step: ["assembly step", "assembly steps"], File: ["file", "files"], Signal: ["signal", "signals"], Pin: ["pin", "pins"], Element: ["other", "others"] };

function tally(ids: Iterable<string>) {
  const n = new Map<string, number>();
  for (const id of ids) n.set(kindOf(id), (n.get(kindOf(id)) ?? 0) + 1);
  return [...n].sort((a, b) => b[1] - a[1]);
}

function Row({ id, idx, via }: { id: string; idx: EntityIndex; via?: string }) {
  const e = idx.byId.get(id)!;
  const c = idx.checkById.get(id);
  return (
    <button className="ko-row" onClick={() => select(id)} onMouseEnter={() => hoverEntity(id)} onMouseLeave={() => hoverEntity(null)}>
      <span>{c && <><StatusMark status={c.status} bare /> </>}{e.title}</span>
      <span className="v">{e.value == null ? "" : withUnit(e.value, e.unit)}</span>
      {via && <span className="via">through {via}</span>}
    </button>
  );
}

export function KnockOnList({ id, onMap }: { id: string; onMap: () => void }) {
  const { manifest } = useDesign();
  const idx = manifest ? entityIndex(manifest) : null;
  const down = useMemo(() => (idx ? walk(idx, id, "down") : new Map<string, number>()), [idx, id]);
  const up = idx?.byId.get(id)?.depends_on.filter((d) => idx.byId.has(d)) ?? [];
  if (!idx?.byId.has(id)) return <p className="k-note">The pipeline has not recorded what this leans on.</p>;
  const depths = [...new Set(down.values())].sort((a, b) => a - b);
  const viaOf = (x: string, d: number) => (d < 2 ? undefined : idx.byId.get(idx.byId.get(x)!.depends_on.find((p) => down.get(p) === d - 1) ?? "")?.title);
  return (
    <div className="ko">
      {down.size ? <>
        <div className="ko-tally" aria-label={`${down.size} elements depend on this`}>{tally(down.keys()).slice(0, 5).map(([k, n]) => <span key={k}><b>{n}</b>{KIND_WORD[k][n === 1 ? 0 : 1]}</span>)}</div>
        <p className="k-note">Change this and all of the above has to be worked out again. The affected parts are marked in pink on the joint and in the stack.</p>
        <button className="k-btn small" style={{ justifySelf: "start" }} onClick={onMap}>Open the map</button>
      </> : <p className="k-note">Nothing else leans on this. You can change it freely.</p>}
      {depths.map((d) => (
        <div className="ko-group" key={d}>
          <h4>{d === 1 ? "Moves directly" : `${d} steps away`}</h4>
          {[...down].filter(([, n]) => n === d).map(([x]) => <Row key={x} id={x} idx={idx} via={viaOf(x, d)} />)}
        </div>
      ))}
      {up.length > 0 && <div className="ko-group"><h4>Set by</h4>{up.map((x) => <Row key={x} id={x} idx={idx} />)}</div>}
    </div>
  );
}

// ------------------------------------------------------------------ the map
const W = 178, H = 46, GAPX = 74, GAPY = 9, TOP = 30;
interface Node { id: string; depth: number; x: number; y: number }
function arrange(idx: EntityIndex, id: string) {
  const down = walk(idx, id, "down"), up = walk(idx, id, "up", 2);
  const depth = new Map<string, number>([[id, 0]]);
  for (const [k, d] of up) if (!down.has(k)) depth.set(k, -d);
  for (const [k, d] of down) depth.set(k, d);
  const cols = new Map<number, string[]>();
  for (const [k, d] of depth) cols.set(d, [...(cols.get(d) ?? []), k]);
  const order = [...cols.keys()].sort((a, b) => a - b);
  const edges: [string, string][] = [];
  for (const k of depth.keys()) for (const p of idx.byId.get(k)!.depends_on) if (depth.has(p) && depth.get(p)! < depth.get(k)!) edges.push([p, k]);
  // a few sweeps of the usual barycentre rule keep the lines from crossing too much
  const pos = new Map<string, number>();
  for (const c of order) cols.get(c)!.forEach((k, i) => pos.set(k, i));
  for (let s = 0; s < 6; s++)
    for (const c of s % 2 ? [...order].reverse() : order) {
      const col = cols.get(c)!;
      const bary = new Map(col.map((k) => { const nb = edges.flatMap(([a, b]) => (a === k ? [pos.get(b)!] : b === k ? [pos.get(a)!] : [])); return [k, nb.length ? nb.reduce((x, y) => x + y, 0) / nb.length : pos.get(k)!]; }));
      col.sort((a, b) => bary.get(a)! - bary.get(b)!);
      col.forEach((k, i) => pos.set(k, i));
    }
  const tall = Math.max(...order.map((c) => cols.get(c)!.length));
  const nodes = new Map<string, Node>();
  order.forEach((c, i) => {
    const col = cols.get(c)!, off = ((tall - col.length) * (H + GAPY)) / 2;
    col.forEach((k, j) => nodes.set(k, { id: k, depth: c, x: i * (W + GAPX), y: TOP + off + j * (H + GAPY) }));
  });
  return { nodes, edges, order, width: order.length * (W + GAPX) - GAPX, height: TOP + tall * (H + GAPY) };
}

export function KnockOnMap({ id, manifest }: { id: string; manifest: Manifest }) {
  const idx = entityIndex(manifest);
  const g = useMemo(() => arrange(idx, id), [idx, id]);
  const [over, setOver] = useState<string | null>(null);
  const near = useMemo(() => {
    if (!over) return null;
    const s = new Set([over]);
    for (const dir of ["up", "down"] as const) for (const k of walk(idx, over, dir).keys()) s.add(k);
    return s;
  }, [idx, over]);
  const count = g.nodes.size - 1;
  return (
    <div className="komap" style={{ width: g.width, height: g.height }} role="group" aria-label={`Map of ${plural(count, "element")} linked to this one`}>
      <svg width={g.width} height={g.height} aria-hidden="true">
        {g.edges.map(([a, b]) => {
          const p = g.nodes.get(a)!, q = g.nodes.get(b)!, x0 = p.x + W, y0 = p.y + H / 2, x1 = q.x, y1 = q.y + H / 2, m = Math.min(60, (x1 - x0) / 2);
          const on = over ? a === over || b === over : a === id || b === id;
          return <path key={`${a}>${b}`} className={on ? "on" : over ? "off" : undefined} d={`M${x0} ${y0}C${x0 + m} ${y0} ${x1 - m} ${y1} ${x1} ${y1}`} />;
        })}
      </svg>
      {g.order.map((c, i) => <span key={c} className="col" style={{ left: i * (W + GAPX) }}>{c < 0 ? (c === -1 ? "Set by" : "Before that") : c === 0 ? "This" : c === 1 ? "Moves directly" : `${c} steps away`}</span>)}
      {[...g.nodes.values()].map((n) => {
        const e = idx.byId.get(n.id)!, c = idx.checkById.get(n.id);
        return (
          <button key={n.id} style={{ left: n.x, top: n.y, width: W, height: H }} title={n.id}
            className={`node ${n.id === id ? "me" : ""} ${c?.status === "fail" || c?.status === "warn" ? c.status : ""} ${near && !near.has(n.id) ? "dim" : ""}`}
            onClick={() => select(n.id)} onMouseEnter={() => { setOver(n.id); hoverEntity(n.id); }} onMouseLeave={() => { setOver(null); hoverEntity(null); }}>
            <span>{e.title}</span>
            {e.value != null && <small>{withUnit(e.value, e.unit)}{c && c.status !== "pass" ? `, ${c.status === "fail" ? "fails" : c.status === "warn" ? "close" : "not known"}` : ""}</small>}
          </button>
        );
      })}
    </div>
  );
}

/** The numbers we are least sure of, ranked by how much leans on them. */
export function weakest(m: Manifest, n = 5) {
  const idx = entityIndex(m);
  return m.entities.filter((e) => !e.id.startsWith("check:") && (e.confidence === "estimate" || e.confidence === "unknown"))
    .map((e) => { const d = [...walk(idx, e.id, "down").keys()]; return { e, reach: d.length, checks: d.filter((x) => x.startsWith("check:")).length }; })
    .sort((a, b) => b.reach - a.reach).slice(0, n);
}
