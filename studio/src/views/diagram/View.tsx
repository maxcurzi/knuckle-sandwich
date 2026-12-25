/** The design as subsystems, the blocks inside them, and what flows between them. The drawing makes itself, for any width: see layout.ts. */
import { useMemo, useState, type CSSProperties } from "react";
import { Commentable, DataTable, entityIndex, LayerFails, limitText, plural, StatusIcon, useCommentable, useHovered, useSelected, useSize, withUnit, StatusMark, type Block, type Check, type Group, type Link, type Manifest } from "../../kit";
import { touched, useHere } from "../_open/data";
import { lines, useInk, width } from "../_open/ink";
import { Sign, Stroke, CARRIES, type Carries } from "./carries";
import { layout, type Box, type Drawing, type GroupIn, type WireOut } from "./layout";
import "./dg.css";

/** The number on an arrow: what the program wrote there, or else the value of the number behind it. */
function textOf(l: Link, m: Manifest): string {
  if (l.label) return l.label;
  const e = l.entity ? entityIndex(m).byId.get(l.entity) : undefined;
  return e?.value != null ? withUnit(e.value, e.unit) : "";
}
interface Cell { id: string; group?: Group; block?: Block; title: string[]; does: string[]; stands: string[] }
const T = 19, D = 16.5, H = 21, L = 15, TOP = 9;

export default function View() {
  const { manifest: m, key } = useHere(), [table, setTable] = useState(false), [box, w] = useSize<HTMLDivElement>();
  if (!m) return null;
  const nothing = !m.groups.length && !m.blocks.length, kinds = [...new Set(m.links.map((l) => l.carries))].sort((a, b) => Object.keys(CARRIES).indexOf(a) - Object.keys(CARRIES).indexOf(b));
  const fails = m.checks.filter((c) => c.status === "fail"), names = entityIndex(m).byId, name = (id: string) => names.get(id)?.title ?? id;
  return (
    <div className="page dg">
      {nothing ? <div className="k-empty"><b>There is no diagram yet.</b><p className="k-prose">The design program has not said what its subsystems are. <code>d.group</code>, <code>d.block</code> and <code>d.link</code> do that.</p></div> : <>
        <section className="k-section" aria-label="Block diagram"><header><h2 className="k-h2">How it hangs together</h2>{m.links.length > 0 && <button className="fig-btn" aria-pressed={table} onClick={() => setTable(!table)}>{table ? "Drawing" : "Table"}</button>}</header>
          {kinds.length > 0 && !table && <ul className="dg-legend" aria-label="What the lines carry">{kinds.map((k) => <li key={k}><svg viewBox="0 0 62 16" width="62" height="16" aria-hidden="true"><Stroke of={k} d="M0 8H40" /><Sign of={k} x={46} y={0} s={16} /></svg>{CARRIES[k].word}</li>)}</ul>}
          {table ? <DataTable data={{ head: [{ label: "From" }, { label: "To" }, { label: "Carries" }, { label: "How much" }], rows: m.links.map((l) => [name(l.a), name(l.b), CARRIES[l.carries].word, textOf(l, m)]) }} />
            : <div className="dg-box k-scroll" ref={box}>{w > 0 && <Chart m={m} w={w} here={key} />}</div>}
          {!m.links.length && <p className="k-note">The program names no arrows between these: <code>d.link</code> adds them.</p>}
        </section>
        {fails.length > 0 && !table && <Fails checks={fails} m={m} />}</>}
      {nothing && <LayerFails layer="cap" />}
    </div>
  );
}

/** The failing checks as a list: pointing at one leaves only what it touches standing in the drawing. */
function Fails({ checks, m }: { checks: Check[]; m: Manifest }) {
  const parts = (c: Check) => { const t = touched(c), n = m.blocks.filter((b) => stands(b).some((x) => t.has(x))).map((b) => b.title); return n.length ? n : m.groups.filter((g) => t.has(`group:${g.key}`)).map((g) => g.title); };
  return (
    <section className="k-section"><header><h2 className="k-h2">{checks.length === 1 ? "The check that fails" : `The ${checks.length} checks that fail`}</h2><span className="k-note">Point at one to see what it touches.</span></header>
      <ul className="dg-fails">{checks.map((c) => <Commentable as="li" look="row" key={c.id} entity={c.id}><StatusMark status="fail" bare /><span><b>{c.title}</b><span className="k-note">{c.value == null ? "" : `${withUnit(c.value, c.unit)}, ${limitText(c)}`}</span></span><span className="k-note dg-where">{parts(c).join(", ")}</span></Commentable>)}</ul>
    </section>
  );
}

const stands = (b: Block) => [b.id, ...b.entities];
function Chart({ m, w, here }: { m: Manifest; w: number; here: string }) {
  const ink = useInk(), wide = Math.floor(w / 8) * 8 - 4;
  const { cells, draw, texts } = useMemo(() => {
    const cells = new Map<string, Cell>(), links = new Map(m.links.map((l) => [l.id, l])), texts = new Map<string, string[]>();
    const loose = m.blocks.filter((b) => !m.groups.some((g) => g.key === b.group));
    const groups: GroupIn[] = [...m.groups.map((g) => ({ key: g.key, cells: [`group:${g.key}`, ...m.blocks.filter((b) => b.group === g.key).map((b) => b.id)] })), ...loose.map((b) => ({ key: b.id, cells: [b.id], bare: true }))];
    m.groups.forEach((g) => cells.set(`group:${g.key}`, { id: `group:${g.key}`, group: g, title: [], does: [], stands: [`group:${g.key}`] }));
    m.blocks.forEach((b) => cells.set(b.id, { id: b.id, block: b, title: [], does: [], stands: stands(b) }));
    const alone = new Set(groups.filter((g) => g.cells.length === 1 && !g.bare).map((g) => g.cells[0]));
    // the words are broken into lines for the width that the layout asks about last, which is the one it draws
    const words = (id: string, cw: number) => { const c = cells.get(id)!, room = cw - 24 - 22; return c.group ? { title: lines("dg-h", c.group.title, room, 3), does: alone.has(id) ? lines("dg-d", c.group.does, cw - 24, 4) : [] } : { title: lines("dg-t", c.block!.title, room, 3), does: lines("dg-d", c.block!.does, cw - 24, 3) }; };
    const label = (id: string, max: number) => (textOf(links.get(id)!, m) ? lines("dg-l", textOf(links.get(id)!, m), max - 21, 3) : []);
    const heights = new Map<string, number>(), sizes = new Map<string, [number, number]>();
    const draw = layout(wide, groups, m.links, {
      cell: (id, cw) => { const k = `${id} ${cw}`; let h = heights.get(k); if (h == null) { const x = words(id, cw), g = !!cells.get(id)!.group; h = 2 * TOP + x.title.length * (g ? H : T) + (x.does.length ? 3 + (g ? 8 : 0) + x.does.length * D + (g ? 5 : 0) : 0); heights.set(k, h); } return h; },
      label: (id, max) => { const k = `${id} ${max}`; let s = sizes.get(k); if (!s) { const x = label(id, max); s = [21 + Math.max(0, ...x.map((t) => width("dg-l", t))), Math.max(16, x.length * L)]; sizes.set(k, s); } return s; },
    });
    if (draw) { const max = draw.cols === 1 ? 98 : 130; draw.cells.forEach((b, id) => Object.assign(cells.get(id)!, words(id, b.w))); draw.wires.forEach((x) => { let t = label(x.id, max); while (t.some((s) => width("dg-l", s) + 21 > x.label.w + 0.5)) t = lines("dg-l", t.join(" "), x.label.w - 21, 9); texts.set(x.id, t); }); }
    return { cells, draw, texts };
  }, [m, wide, ink]);
  const hover = useHovered(), sel = useSelected();
  const look = useMemo(() => {
    const id = hover && !hover.startsWith("layer:") ? hover : sel, c = id ? entityIndex(m).checkById.get(id) : undefined;
    return { asked: c ? touched(c) : null };
  }, [m, hover, sel]);
  const bad = useMemo(() => { const f = m.checks.filter((c) => c.status === "fail").map((c) => ({ c, t: touched(c) })); return (ids: string[]) => f.filter((x) => ids.some((i) => x.t.has(i))).map((x) => x.c); }, [m]);
  if (!draw) return null;
  const sheet: Drawing = draw, links = new Map(m.links.map((l) => [l.id, l])), dim = (ids: string[]) => !!look.asked && !ids.some((i) => look.asked!.has(i));
  return (
    <svg className="dg-svg" width={Math.ceil(sheet.w) + 4} height={Math.ceil(sheet.h) + 4} viewBox={`-2 -2 ${Math.ceil(sheet.w) + 4} ${Math.ceil(sheet.h) + 4}`} role="group" aria-label={`Block diagram: ${plural(m.groups.length, "subsystem")}, ${plural(m.blocks.length, "block")}, ${plural(m.links.length, "arrow")}`}>
      {m.groups.map((g) => { const b = sheet.groups.get(g.key), c = cells.get(`group:${g.key}`)!; return b && <Frame key={g.key} c={c} b={b} head={sheet.cells.get(c.id)!} here={g.key === here} bad={bad(c.stands)} dim={dim([c.id, ...m.blocks.filter((x) => x.group === g.key).flatMap(stands)])} />; })}
      {m.blocks.map((x) => { const b = sheet.cells.get(x.id), c = cells.get(x.id)!; return b && <Cellbox key={x.id} c={c} b={b} bad={bad(c.stands)} dim={dim(c.stands)} />; })}
      {sheet.wires.map((x) => { const l = links.get(x.id)!, ids = [l.id, ...(l.entity ? [l.entity] : [])]; return <Arrow key={x.id} l={l} x={x} text={texts.get(x.id) ?? []} says={`${textOf(l, m)}`} from={entityIndex(m).byId.get(l.a)?.title ?? l.a} to={entityIndex(m).byId.get(l.b)?.title ?? l.b} bad={bad(ids)} dim={dim(ids)} />; })}
    </svg>
  );
}

/** On a box: what fails here in its top corner, and how many people talk about it on its lower edge, where no words are. */
function Corner({ x, y, b, bad, open }: { x: number; y: number; b: Box; bad: Check[]; open: number }) {
  const n = bad.length;
  return <>
    {n > 0 && <g transform={`translate(${x - (n > 1 ? 34 : 20)} ${y})`} className="dg-fail"><title>{`Fails: ${bad.map((c) => c.title).join(", ")}`}</title><rect width={n > 1 ? 34 : 20} height="20" /><g transform="translate(4 4)" className="dg-x"><StatusIcon status="fail" size={12} /></g>{n > 1 && <text x="20" y="14.500">{n}</text>}</g>}
    {open > 0 && <g transform={`translate(${b.x + b.w - 30} ${b.y + b.h - 9})`} className="dg-talk"><rect width="20" height="18" /><text x="10" y="13" textAnchor="middle">{open}</text></g>}
  </>;
}
const flags = (bad: Check[], dim: boolean) => ({ "data-bad": bad.length > 0 || undefined, "data-dim": dim || undefined });
function Frame({ c, b, head, here, bad, dim }: { c: Cell; b: Box; head: Box; here: boolean; bad: Check[]; dim: boolean }) {
  const { e, props } = useCommentable(c.id), bar = c.does.length ? TOP * 2 + c.title.length * H - 1 : head.h, y0 = (bar - c.title.length * H) / 2;
  return (
    <g {...props} {...flags(bad, dim)} className="dg-g" data-here={here || undefined} role="button" aria-label={`Subsystem ${c.group!.title}. ${c.group!.does}${bad.length ? ` Fails: ${bad.map((x) => x.title).join(", ")}.` : ""}`}>
      <rect className="dg-frame" x={b.x} y={b.y} width={b.w} height={b.h} /><rect className="dg-bar" x={b.x} y={b.y} width={b.w} height={bar} />
      {c.title.map((t, i) => <text key={i} className="dg-h" x={b.x + 12} y={b.y + y0 + i * H + 16}>{t}</text>)}
      {c.does.map((t, i) => <text key={i} className="dg-d" x={b.x + 12} y={b.y + bar + 8 + i * D + 12}>{t}</text>)}
      <Corner x={b.x + b.w - 7} y={b.y + Math.max(5, (Math.min(bar, 40) - 20) / 2)} b={b} bad={bad} open={e.open} />
    </g>
  );
}
function Cellbox({ c, b, bad, dim }: { c: Cell; b: Box; bad: Check[]; dim: boolean }) {
  const { e, props } = useCommentable(c.id), tall = 2 * TOP + c.title.length * T + (c.does.length ? 3 + c.does.length * D : 0), y = b.y + Math.min(10, Math.max(0, (b.h - tall) / 2)) + TOP;
  return (
    <g {...props} {...flags(bad, dim)} className="dg-b" role="button" aria-label={`${c.block!.title}. ${c.block!.does}${bad.length ? ` Fails: ${bad.map((x) => x.title).join(", ")}.` : ""}`}>
      <rect className="dg-cell" x={b.x} y={b.y} width={b.w} height={b.h} />
      {c.title.map((t, i) => <text key={i} className="dg-t" x={b.x + 12} y={y + i * T + 14}>{t}</text>)}
      {c.does.map((t, i) => <text key={i} className="dg-d" x={b.x + 12} y={y + c.title.length * T + 3 + i * D + 12}>{t}</text>)}
      <Corner x={b.x + b.w - 6} y={b.y + 6} b={b} bad={bad} open={e.open} />
    </g>
  );
}

/** Level and upright pieces with the corners cut off, up to where the head of the arrow begins. */
function path(pts: [number, number][], short: number): { d: string; tip: [number, number]; turn: number } {
  const p = pts.filter((q, i) => !i || Math.abs(q[0] - pts[i - 1][0]) + Math.abs(q[1] - pts[i - 1][1]) > 0.5), tip = p.at(-1)!, last = p.at(-2) ?? tip, dx = Math.sign(tip[0] - last[0]), dy = Math.sign(tip[1] - last[1]);
  const q = [...p.slice(0, -1), [tip[0] - dx * short, tip[1] - dy * short] as [number, number]], cut = 7; let d = `M${q[0][0]} ${q[0][1]}`;
  for (let i = 1; i < q.length - 1; i++) { const [a, b, c] = [q[i - 1], q[i], q[i + 1]], la = Math.hypot(b[0] - a[0], b[1] - a[1]), lc = Math.hypot(c[0] - b[0], c[1] - b[1]), k = Math.min(cut, la / 2, lc / 2); d += `L${b[0] - ((b[0] - a[0]) / la) * k} ${b[1] - ((b[1] - a[1]) / la) * k}L${b[0] + ((c[0] - b[0]) / lc) * k} ${b[1] + ((c[1] - b[1]) / lc) * k}`; }
  return { d: `${d}L${q.at(-1)![0]} ${q.at(-1)![1]}`, tip, turn: (Math.atan2(dy, dx) * 180) / Math.PI };
}
/** The middle of the longest straight piece: where a mark on the line is in nobody's way. */
function middle(pts: [number, number][]): [number, number] { let best: [number, number] = pts[0], far = -1; for (let i = 1; i < pts.length; i++) { const [a, b] = [pts[i - 1], pts[i]], d = Math.abs(a[0] - b[0]) + Math.abs(a[1] - b[1]); if (d > far) { far = d; best = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]; } } return best; }
function Arrow({ l, x, text, says, from, to, bad, dim }: { l: Link; x: WireOut; text: string[]; says: string; from: string; to: string; bad: Check[]; dim: boolean }) {
  const { e, props } = useCommentable(l.id), k: Carries = l.carries, { d, tip, turn } = useMemo(() => path(x.pts, 9), [x]), b = x.label, y = b.y + (b.h - text.length * L) / 2, mid = useMemo(() => middle(x.pts), [x]);
  return (
    <g {...props} {...flags(bad, dim)} className="dg-l1" role="button" aria-label={`${CARRIES[k].word} from ${from} to ${to}${says ? `: ${says}` : ""}${bad.length ? `. Fails: ${bad.map((c) => c.title).join(", ")}` : ""}`} style={{ "--w": `${CARRIES[k].w}px` } as CSSProperties}>
      <title>{`${CARRIES[k].word}: ${from} to ${to}`}</title>
      <path d={d} className="dg-under" strokeWidth={CARRIES[k].w + 6} /><path d={d} className="dg-hit" /><Stroke of={k} d={d} />
      <path d="M0 0-13-7.500V7.500z" className="dg-tip" transform={`translate(${tip[0]} ${tip[1]}) rotate(${turn})`} />
      <rect className="dg-paper" x={b.x - 4} y={b.y - 2} width={b.w + 9} height={b.h + 4} />
      <Sign of={k} x={b.x} y={b.y + (text.length > 1 ? 1 : (b.h - 15) / 2)} />
      {text.map((t, i) => <text key={i} className="dg-l" x={b.x + 21} y={y + i * L + 11.5}>{t}</text>)}
      {e.open > 0 && <g className="dg-talk" transform={`translate(${mid[0] - 9} ${mid[1] - 8.5})`}><rect width="18" height="17" /><text x="9" y="12.500" textAnchor="middle">{e.open}</text></g>}
    </g>
  );
}
