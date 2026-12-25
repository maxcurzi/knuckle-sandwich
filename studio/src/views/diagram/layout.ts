/** Lays out a block diagram: subsystems with their blocks inside, and arrows between them. Nothing here knows about React or the screen.
 *
 *  Subsystems stand in one to four columns, whatever fits the width. A cell is a block, or the head of a subsystem. Every arrow gets a port of its own on the
 *  side of its cell, runs level through the zone where the labels stand, turns in a track of its own between the columns and arrives level. Labels stand on
 *  their arrow in that zone, one per port, so no label can lie on another one or on a line. Neighbours in a column are joined by a short straight arrow.
 *  Which subsystem goes where, and in which order, is tried out; the drawing with few crossings, short ways and little height wins. */

export interface GroupIn { key: string; /** the head first (unless bare), then the blocks */ cells: string[]; /** a block without a subsystem: no frame around it */ bare?: boolean }
export interface WireIn { id: string; a: string; b: string }
export interface Measure { /** height of the words in a cell this wide */ cell(id: string, w: number): number; /** size of a label that may be this wide */ label(id: string, max: number): [w: number, h: number] }
export interface Box { x: number; y: number; w: number; h: number }
export interface WireOut { id: string; pts: [number, number][]; label: Box }
export interface Drawing { w: number; h: number; cols: number; cells: Map<string, Box>; groups: Map<string, Box>; wires: WireOut[]; crossings: number; cost: number }

export const PAD = 10;                                   // from the frame of a subsystem to its blocks
const TRACK = 12, GAP = 30, INNER = 10, LANE = 18, NEAR = 8, EDGE = 7;
const FIT: Record<number, { min: number; max: number; label: number }> = { 1: { min: 132, max: 360, label: 98 }, 2: { min: 168, max: 300, label: 126 }, 3: { min: 168, max: 270, label: 122 }, 4: { min: 168, max: 250, label: 112 } };

interface Plan { cols: number[][]; order: string[][] }
interface Port { w: number; end: 0 | 1; up: number; down: number; key: number; want: number; y: number }
interface Leg { ch: number; y0: number; s0: 0 | 1; y1: number; s1: 0 | 1; w: number; track: number }
const sum = (a: number[]) => a.reduce((x, y) => x + y, 0);

/** Positions as close as possible to the wanted ones, in order, at least `sep` apart and between lo and hi. */
function spread(want: number[], sep: number[], lo = -Infinity, hi = Infinity): number[] {
  const n = want.length, s = [0]; for (let i = 1; i < n; i++) s[i] = s[i - 1] + sep[i - 1];
  const at: [mean: number, count: number][] = [];
  for (let i = 0; i < n; i++) { at.push([want[i] - s[i], 1]); while (at.length > 1 && at.at(-2)![0] > at.at(-1)![0]) { const [m, k] = at.pop()!, l = at.at(-1)!; l[0] = (l[0] * l[1] + m * k) / (l[1] + k); l[1] += k; } }
  const out: number[] = []; for (const [m, k] of at) for (let i = 0; i < k; i++) { const j = out.length; out.push(Math.max(lo, Math.min(hi - s[n - 1], m)) + s[j]); }
  return out;
}

/** Order of the tracks in a channel: fewest crossings, and never two lines on top of each other. */
function tracks(legs: Leg[]): number {
  const bent = legs.filter((l) => l.s0 === l.s1 || Math.abs(l.y0 - l.y1) > 0.5), flat = legs.filter((l) => !bent.includes(l)), n = bent.length;
  const lo = bent.map((l) => Math.min(l.y0, l.y1)), hi = bent.map((l) => Math.max(l.y0, l.y1));
  const ends = bent.map((l) => [[l.y0, l.s0], [l.y1, l.s1]] as const);
  // what it costs when i stands left of j
  const pay = bent.map((_, i) => bent.map((_, j) => {
    if (i === j) return 0; let c = 0;
    for (const [y, s] of ends[i]) if (s === 1) { if (y > lo[j] && y < hi[j]) c++; for (const [z, t] of ends[j]) if (t === 0 && Math.abs(y - z) < NEAR - 1) c += 30; }
    for (const [y, s] of ends[j]) if (s === 0 && y > lo[i] && y < hi[i]) c++;
    return c;
  }));
  let order = bent.map((_, i) => i).sort((i, j) => (lo[i] + hi[i]) - (lo[j] + hi[j]));
  const cost = (o: number[]) => { let c = 0; for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) c += pay[o[i]][o[j]]; return c; };
  let best = cost(order);
  for (let round = 0; round < 6; round++) {
    let better = false;
    for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) if (i !== j) { const o = [...order]; o.splice(j, 0, ...o.splice(i, 1)); const c = cost(o); if (c < best) { best = c; order = o; better = true; } }
    if (!better) break;
  }
  order.forEach((k, at) => { let t = 0; for (let q = 0; q < at; q++) { const o = order[q]; if (lo[k] < hi[o] + 9 && lo[o] < hi[k] + 9) t = Math.max(t, bent[o].track + 1); } bent[k].track = t; });
  for (const f of flat) { f.track = -1; for (let i = 0; i < n; i++) if (f.y0 > lo[i] && f.y0 < hi[i]) best++; }
  return best;
}

function compose(p: Plan, W: number, groups: GroupIn[], wires: WireIn[], M: Measure): Drawing | null {
  const C = p.cols.length, fit = FIT[C], home = new Map<string, number>(), col: number[] = [], pos: number[] = [];
  groups.forEach((_, g) => p.order[g].forEach((c) => home.set(c, g))); p.cols.forEach((gs, c) => gs.forEach((g, i) => { col[g] = c; pos[g] = i; }));
  const lab = wires.map((w) => M.label(w.id, fit.label)), G = wires.map((w) => [home.get(w.a)!, home.get(w.b)!] as const);
  const isHead = (id: string) => { const g = home.get(id)!; return !groups[g].bare && p.order[g][0] === id; };

  /** neighbours in a column: [gap, down?], where a gap is "g<group>:<cell above>" or "c<column>:<subsystem above>" */
  const touch = (w: number): [string, boolean] | null => {
    const [ga, gb] = G[w], { a, b } = wires[w];
    if (ga === gb) { const i = p.order[ga].indexOf(a), j = p.order[ga].indexOf(b); return Math.abs(i - j) === 1 ? [`g${ga}:${Math.min(i, j)}`, j > i] : null; }
    if (col[ga] !== col[gb] || Math.abs(pos[ga] - pos[gb]) !== 1) return null;
    const down = pos[gb] > pos[ga], [above, x, below, y] = down ? [ga, a, gb, b] : [gb, b, ga, a];
    return (isHead(x) || p.order[above].at(-1) === x) && p.order[below][0] === y ? [`c${col[ga]}:${pos[above]}`, down] : null;
  };
  let colW = fit.max, nTrack: number[] = Array(Math.max(1, C - 1)).fill(3), out: Drawing | null = null;
  for (let pass = 0; pass < 4; pass++) {
    // ---- who is a neighbour, who goes around
    const gapOf = new Map<string, { w: number; down: boolean; x: number }[]>(), side: number[] = [];
    const inner = colW - 2 * PAD - 8;
    wires.forEach((_, w) => { const t = touch(w); if (t) { const list = gapOf.get(t[0]) ?? [], x = list.length ? list.at(-1)!.x + lab[list.at(-1)!.w][0] + 30 : 12; if (x + 9 + lab[w][0] <= inner || !list.length) { list.push({ w, down: t[1], x }); gapOf.set(t[0], list); return; } } side.push(w); });
    // ---- the way of the others: a face, channels, lanes through the columns between
    const faces = new Map<string, Port[]>(), legs: Leg[] = [], zone: [number, number][] = nTrack.map(() => [0, 0]);
    const way = side.map((w) => {
      const [ga, gb] = G[w], ca = col[ga], cb = col[gb], fa: 0 | 1 = ca === cb ? (C === 1 || ca < C - 1 ? 0 : 1) : ca < cb ? 0 : 1, fb: 0 | 1 = ca === cb ? fa : ca < cb ? 1 : 0;
      // face 0 is the right side of a column: from there a line enters the channel on its left
      const first = fa === 0 ? ca : ca - 1, last = fb === 0 ? cb : cb - 1, chans: number[] = [], step = Math.sign(last - first) || 1;
      for (let c = first; ; c += step) { chans.push(c); if (c === last) break; }
      zone[first][fa] = Math.max(zone[first][fa], lab[w][0] + 18);
      return { w, fa, fb, chans, lanes: chans.slice(1).map((c, i) => ({ col: step > 0 ? c : chans[i], y: 0, slot: 0 })) };
    });
    zone.forEach((z, c) => { z[0] = Math.max(z[0], 24); z[1] = C === 1 ? 0 : Math.max(z[1], 24); void c; });
    const chanW = zone.map((z, c) => z[0] + z[1] + Math.max(1, nTrack[c]) * TRACK), wide = Math.floor((W - sum(chanW)) / C);
    if (wide < fit.min && C > 1) return null;
    colW = Math.max(fit.min, Math.min(fit.max, wide));
    for (const o of way) for (const end of [0, 1] as const) {
      const cell = end ? wires[o.w].b : wires[o.w].a, f = end ? o.fb : o.fa, k = `${cell}|${f}`, h = lab[o.w][1];
      const q: Port = { w: o.w, end, up: end ? 11 : h + 6, down: 9, key: 0, want: 0, y: 0 };
      faces.set(k, [...(faces.get(k) ?? []), q]);
    }
    // ---- heights
    const need = (cell: string) => Math.max(...[0, 1].map((f) => { const ps = faces.get(`${cell}|${f}`); return ps ? sum(ps.map((q) => q.up + q.down)) + 2 * EDGE - 6 : 0; }));
    const cellH = new Map<string, number>(), rel = new Map<string, number>(), gh: number[] = [];
    const gapH = (key: string, base: number) => { const d = gapOf.get(key); return d ? Math.max(base, Math.max(...d.map((x) => lab[x.w][1])) + 20) : base; };
    groups.forEach((g, i) => {
      let y = 0; const cs = p.order[i];
      cs.forEach((c, k) => { const head = !g.bare && k === 0, h = Math.ceil(Math.max(M.cell(c, head || g.bare ? colW : colW - 2 * PAD), need(c))); cellH.set(c, h); rel.set(c, y); y += h; if (k < cs.length - 1) y += gapH(`g${i}:${k}`, INNER); });
      gh[i] = y + (!g.bare && cs.length > 1 ? PAD : 0);
    });
    // ---- subsystems down their column: first evenly, then towards what they are joined to
    const top: number[] = [], lanesAt = p.cols.map((gs) => Array<number>(gs.length + 1).fill(0));
    const gaps = (c: number) => p.cols[c].map((_, i) => (i ? gapH(`c${c}:${i - 1}`, GAP) + lanesAt[c][i] * LANE : 0));
    const stack = () => p.cols.forEach((gs, c) => { const gp = gaps(c); let y = lanesAt[c][0] * LANE; gs.forEach((g, i) => { y += gp[i]; top[g] = y; y += gh[g]; }); });
    const mid = (cell: string) => top[home.get(cell)!] + rel.get(cell)! + cellH.get(cell)! / 2;
    stack();
    const tall = Math.max(...p.cols.map((gs) => (gs.length ? top[gs.at(-1)!] + gh[gs.at(-1)!] : 0)));
    p.cols.forEach((gs) => { const e = gs.length ? top[gs.at(-1)!] + gh[gs.at(-1)!] : 0; gs.forEach((g) => (top[g] += (tall - e) / 2)); });
    for (const o of way) for (const l of o.lanes) {
      const gs = p.cols[l.col], y = (mid(wires[o.w].a) + mid(wires[o.w].b)) / 2;
      const ys = [top[gs[0]] - 20, ...gs.slice(1).map((g, i) => (top[gs[i]] + gh[gs[i]] + top[g]) / 2), top[gs.at(-1)!] + gh[gs.at(-1)!] + 20];
      l.slot = ys.reduce((b, v, i) => (Math.abs(v - y) < Math.abs(ys[b] - y) ? i : b), 0); lanesAt[l.col][l.slot]++;
    }
    if (C > 1) for (let round = 0; round < 6; round++) p.cols.forEach((gs, c) => {
      const want = gs.map((g) => { const d: number[] = []; side.forEach((w) => { const [ga, gb] = G[w]; if (col[ga] === col[gb]) return; if (ga === g) d.push(mid(wires[w].b) - mid(wires[w].a)); if (gb === g) d.push(mid(wires[w].a) - mid(wires[w].b)); }); d.sort((x, y) => x - y); return top[g] + (d.length ? (d[(d.length - 1) >> 1] + d[d.length >> 1]) / 2 : 0); });
      const gp = gaps(c), y = spread(want, gs.slice(1).map((_, i) => gh[gs[i]] + gp[i + 1])); gs.forEach((g, i) => (top[g] = y[i]));
    });
    const up0 = Math.min(...p.cols.flatMap((gs, c) => (gs.length ? [top[gs[0]] - lanesAt[c][0] * LANE] : []))); groups.forEach((_, g) => (top[g] -= up0));
    // ---- lanes, then ports: as level as their cells allow
    const slots = new Map<string, { o: (typeof way)[number]; l: (typeof way)[number]["lanes"][number] }[]>();
    for (const o of way) for (const l of o.lanes) { const k = `${l.col}:${l.slot}`; slots.set(k, [...(slots.get(k) ?? []), { o, l }]); }
    for (const [k, list] of slots) {
      const [c, s] = k.split(":").map(Number), gs = p.cols[c], lo = s ? top[gs[s - 1]] + gh[gs[s - 1]] + 12 : -Infinity, hi = s < gs.length ? top[gs[s]] - 12 : Infinity;
      list.sort((x, y) => mid(wires[x.o.w].a) + mid(wires[x.o.w].b) - mid(wires[y.o.w].a) - mid(wires[y.o.w].b));
      const d = gapOf.get(`c${c}:${s - 1}`) ? lo - 2 : null; // labels of a straight arrow stand at the bottom of the gap
      const ys = spread(list.map(() => d ?? (Number.isFinite(lo) && Number.isFinite(hi) ? (lo + hi) / 2 : Number.isFinite(lo) ? lo + 6 : hi - 6)), list.slice(1).map(() => LANE - 4), lo, hi); list.forEach((x, i) => (x.l.y = ys[i]));
    }
    const portOf = new Map<string, Port>(); for (const ps of faces.values()) for (const q of ps) portOf.set(`${q.w}.${q.end}`, q);
    const wayOf = new Map(way.map((o) => [o.w, o]));
    const range = (cell: string) => { const t = top[home.get(cell)!] + rel.get(cell)!; return [t, t + cellH.get(cell)!] as const; };
    const seps = (ps: Port[]) => ps.slice(1).map((q, i) => ps[i].down + q.up);
    const settle = (f: number, first: boolean) => { for (const [k, ps] of faces) {
      const cut = k.lastIndexOf("|"); if (Number(k.slice(cut + 1)) !== f) continue;
      const cell = k.slice(0, cut), [t, b] = range(cell);
      for (const q of ps) {
        const o = wayOf.get(q.w)!, other = q.end ? wires[q.w].a : wires[q.w].b, lane = q.end ? o.lanes.at(-1) : o.lanes[0], y = lane ? lane.y : first ? mid(other) : portOf.get(`${q.w}.${1 - q.end}`)!.y;
        if (o.fa === o.fb && o.chans.length === 1) { const d = Math.abs(mid(other) - (t + b) / 2); q.key = mid(other) < (t + b) / 2 ? t - 4000 + d : b + 4000 - d; q.want = mid(other) < (t + b) / 2 ? t : b; } else { q.key = y; q.want = y; }
      }
      ps.sort((x, y) => x.key - y.key || x.w - y.w || x.end - y.end);
      const ys = spread(ps.map((q) => q.want), seps(ps), t + EDGE - 4 + ps[0].up, b - EDGE + 4 - ps.at(-1)!.down); ps.forEach((q, i) => (q.y = Math.round(ys[i])));
    } };
    settle(0, true); settle(1, false); settle(0, false); settle(1, false);
    // two lines from both sides of a channel must not run at the same height: move one a little, if its cell has room
    const free = (q: Port, y: number) => { for (const [k, ps] of faces) { const i = ps.indexOf(q); if (i < 0) continue; const [t, b] = range(k.slice(0, k.lastIndexOf("|"))); return y - q.up >= t + EDGE - 4 && y + q.down <= b - EDGE + 4 && (!i || y - ps[i - 1].y >= ps[i - 1].down + q.up) && (i === ps.length - 1 || ps[i + 1].y - y >= q.down + ps[i + 1].up); } return false; };
    const ends = nTrack.map(() => [[], []] as [{ q?: Port; y: () => number; w: number }[], { q?: Port; y: () => number; w: number }[]]);
    for (const o of way) o.chans.forEach((c, i) => {
      const go = o.fa === o.fb && o.chans.length === 1 ? 0 : o.fa === 0 ? 1 : -1, a = portOf.get(`${o.w}.0`)!, b = portOf.get(`${o.w}.1`)!, s0: 0 | 1 = go === 0 ? o.fa : go > 0 ? 0 : 1, s1: 0 | 1 = go === 0 ? o.fb : go > 0 ? 1 : 0;
      ends[c][s0].push(i ? { y: () => o.lanes[i - 1].y, w: o.w } : { q: a, y: () => a.y, w: o.w }); ends[c][s1].push(i < o.chans.length - 1 ? { y: () => o.lanes[i].y, w: o.w } : { q: b, y: () => b.y, w: o.w });
    });
    for (let round = 0; round < 3; round++) for (const [l, r] of ends) for (const x of l) for (const y of r) {
      const d = y.y() - x.y();
      if (x.w === y.w) { if (Math.abs(d) < 0.5 || Math.abs(d) > 14) continue; if (y.q && free(y.q, x.y())) y.q.y = x.y(); else if (x.q && free(x.q, y.y())) x.q.y = y.y(); continue; }
      if (Math.abs(d) >= NEAR) continue;
      const s = d >= 0 ? 1 : -1;
      for (const [e, base, dir] of [[y, x.y(), s], [x, y.y(), -s], [y, x.y(), -s], [x, y.y(), s]] as const) if (e.q && free(e.q, base + dir * NEAR)) { e.q.y = base + dir * NEAR; break; }
    }
    // ---- tracks
    for (const o of way) o.chans.forEach((c, i) => {
      const go = o.fa === o.fb && o.chans.length === 1 ? 0 : o.fa === 0 ? 1 : -1;
      legs.push({ ch: c, w: o.w, track: 0, y0: i ? o.lanes[i - 1].y : portOf.get(`${o.w}.0`)!.y, y1: i < o.chans.length - 1 ? o.lanes[i].y : portOf.get(`${o.w}.1`)!.y, s0: go === 0 ? o.fa : go > 0 ? 0 : 1, s1: go === 0 ? o.fb : go > 0 ? 1 : 0 });
    });
    let crossings = 0; const used = nTrack.map((_, c) => { const ls = legs.filter((l) => l.ch === c); crossings += tracks(ls); return Math.max(0, ...ls.map((l) => l.track + 1)); });
    const same = used.every((n, c) => n <= nTrack[c]) && pass > 0;
    // ---- across: what is left over widens the channels, so that the drawing fills its sheet
    const cw = zone.map((z, c) => z[0] + z[1] + Math.max(1, used[c]) * TRACK), spare = Math.max(0, W - sum(cw) - C * colW), more = C > 1 ? Math.min(70, spare / (C - 1)) : 0;
    const colX: number[] = [], chX: number[] = []; let x = 0; for (let c = 0; c < C; c++) { colX[c] = x; x += colW; if (c < cw.length) { chX[c] = x; x += cw[c] + (C > 1 ? more : 0); } }
    const total = C === 1 ? colW + cw[0] : colX[C - 1] + colW, height = Math.max(...p.cols.map((gs, c) => (gs.length ? top[gs.at(-1)!] + gh[gs.at(-1)!] + lanesAt[c][gs.length] * LANE : 0)));
    const cells = new Map<string, Box>(), boxes = new Map<string, Box>();
    groups.forEach((g, i) => { boxes.set(g.key, { x: colX[col[i]], y: top[i], w: colW, h: gh[i] }); p.order[i].forEach((c, k) => { const full = g.bare || k === 0; cells.set(c, { x: colX[col[i]] + (full ? 0 : PAD), y: top[i] + rel.get(c)!, w: full ? colW : colW - 2 * PAD, h: cellH.get(c)! }); }); });
    const drawn: WireOut[] = [];
    for (const o of way) {
      const a = cells.get(wires[o.w].a)!, b = cells.get(wires[o.w].b)!, qa = portOf.get(`${o.w}.0`)!, qb = portOf.get(`${o.w}.1`)!, [lw, lh] = lab[o.w], cx = colX[col[G[o.w][0]]];
      const pts: [number, number][] = [[o.fa === 0 ? a.x + a.w : a.x, qa.y]];
      for (const l of legs.filter((l) => l.w === o.w)) { if (l.track < 0) continue; const tx = chX[l.ch] + zone[l.ch][0] + (C > 1 ? more / 2 : 0) + (l.track + 0.5) * TRACK; pts.push([tx, l.y0], [tx, l.y1]); }
      pts.push([o.fb === 0 ? b.x + b.w : b.x, qb.y]);
      drawn.push({ id: wires[o.w].id, pts, label: { x: o.fa === 0 ? cx + colW + 7 : cx - 7 - lw, y: qa.y - 5 - lh, w: lw, h: lh } });
    }
    for (const [k, list] of gapOf) for (const { w, down, x: dx } of list) {
      const a = cells.get(wires[w].a)!, b = cells.get(wires[w].b)!, ga = boxes.get(groups[G[w][0]].key)!, gb = boxes.get(groups[G[w][1]].key)!, own = k[0] === "g", x = ga.x + PAD + dx;
      // the subsystem as a whole gives and takes at its frame, a block at its own edge
      const from = down ? (!own && isHead(wires[w].a) ? ga.y + ga.h : a.y + a.h) : a.y, to = down ? b.y : !own && isHead(wires[w].b) ? gb.y + gb.h : b.y + b.h, [lw, lh] = lab[w];
      const lo = own ? Math.min(from, to) : Math.min(ga.y + ga.h, gb.y + gb.h), hi = Math.max(from, to);
      drawn.push({ id: wires[w].id, pts: [[x, from], [x, to]], label: { x: x + 9, y: own || !lanesAt[Number(k.slice(1).split(":")[0])][Number(k.split(":")[1]) + 1] ? (lo + hi) / 2 - lh / 2 : hi - lh - 8, w: lw, h: lh } });
    }
    const travel = sum(legs.map((l) => Math.abs(l.y0 - l.y1))), back = way.filter((o) => col[G[o.w][0]] > col[G[o.w][1]]).length, turns = way.filter((o) => o.fa === o.fb).length;
    out = { w: total, h: height, cols: C, cells, groups: boxes, wires: drawn, crossings, cost: crossings * 42 + travel * 0.09 + height * 0.42 + sum(way.map((o) => o.lanes.length)) * 26 + back * 22 + (C > 1 ? turns * 14 : 0) + sum(used) * 5 };
    if (same) break;
    nTrack = used.map((n) => Math.max(1, n));
  }
  return out;
}

/** All ways to put n things into a row. */
function* perms(xs: number[]): Generator<number[]> { if (xs.length < 2) { yield xs; return; } for (let i = 0; i < xs.length; i++) for (const r of perms([...xs.slice(0, i), ...xs.slice(i + 1)])) yield [xs[i], ...r]; }

export function layout(W: number, groups: GroupIn[], wires: WireIn[], M: Measure): Drawing | null {
  const n = groups.length; if (!n) return null;
  const home = new Map<string, number>(); groups.forEach((g, i) => g.cells.forEach((c) => home.set(c, i)));
  wires = wires.filter((w) => home.has(w.a) && home.has(w.b) && w.a !== w.b);
  // blocks inside a subsystem: with the flow, from the top
  const order = groups.map((g, i) => {
    const head = g.bare ? [] : g.cells.slice(0, 1), left = g.cells.slice(head.length), own = wires.filter((w) => home.get(w.a) === i && home.get(w.b) === i), out: string[] = [];
    while (left.length) { const k = Math.max(0, left.findIndex((c) => !own.some((w) => w.b === c && left.includes(w.a)))), c = left.splice(k, 1)[0]; out.push(c); let next = c; for (;;) { const w = own.find((w) => w.a === next && left.includes(w.b) && !own.some((v) => v.b === w.b && v.a !== next && left.includes(v.a))); if (!w) break; next = w.b; left.splice(left.indexOf(next), 1); out.push(next); } }
    return [...head, ...out];
  });
  const between = wires.map((w) => [home.get(w.a)!, home.get(w.b)!] as const).filter(([a, b]) => a !== b), size = groups.map((g) => 1 + 0.8 * g.cells.length);
  let best: Drawing | null = null, plan: Plan | null = null;
  const attempt = (p: Plan) => { const d = compose(p, W, groups, wires, M); if (d && (!best || d.cost < best.cost - 0.01)) { best = d; plan = p; return true; } return false; };
  for (let C = Math.min(4, n); C >= 1; C--) {
    if (C > 1 && W < C * FIT[C].min + (C - 1) * 70) continue;
    const rough: [number, number[][]][] = [], ideal = sum(size) / C;
    if (C === 1) {
      const far = (o: number[]) => { const at: number[] = []; o.forEach((g, i) => (at[g] = i)); return sum(between.map(([a, b]) => { const d = at[b] - at[a]; return d === 1 ? 0 : d > 0 ? d : 0.7 - d; })); };
      if (n < 8) for (const o of perms(groups.map((_, i) => i))) rough.push([far(o), [o]]); else rough.push([0, [groups.map((_, i) => i)]]);
    } else for (let k = 0; k < C ** n && k < 20000; k++) {
      const c = groups.map((_, g) => Math.floor(k / C ** g) % C), cols = Array.from({ length: C }, (_, i) => groups.map((_, g) => g).filter((g) => c[g] === i));
      if (cols.some((x) => !x.length)) continue;
      const cost = sum(between.map(([a, b]) => { const d = c[b] - c[a]; return d === 1 ? 0 : d > 1 ? 2.2 * (d - 1) : d === 0 ? 1.3 : 1.8 - 2 * (d + 1); })) + (Math.max(...cols.map((x) => sum(x.map((g) => size[g])))) - ideal) * 0.9;
      rough.push([cost, cols]);
    }
    rough.sort((a, b) => a[0] - b[0]);
    for (const [, cols] of rough.slice(0, C === 1 ? 26 : 12)) {
      if (C === 1) { attempt({ cols, order }); continue; }
      // the order in a column: try it out roughly, by how much the lines would run up and down
      let sets: number[][][] = [[]]; for (const gs of cols) { const all = gs.length < 5 ? [...perms(gs)] : [gs]; sets = sets.flatMap((s) => all.map((o) => [...s, o])).slice(0, 600); }
      const wild = sets.map((s) => { const y: number[] = [], x: number[] = []; s.forEach((gs, i) => { const h = sum(gs.map((g) => size[g])); let t = -h / 2; gs.forEach((g) => { y[g] = t + size[g] / 2; x[g] = i; t += size[g]; }); }); let c = sum(between.map(([a, b]) => Math.abs(y[a] - y[b]))); for (const [a, b] of between) for (const [e, f] of between) if (x[a] === x[e] && x[b] === x[f] && x[a] !== x[b] && (y[a] - y[e]) * (y[b] - y[f]) < 0) c += 1.5; return [c, s] as const; }).sort((a, b) => a[0] - b[0]);
      for (const [, s] of wild.slice(0, 2)) attempt({ cols: s, order });
    }
  }
  // the last touch: swap neighbours while it helps
  for (let round = 0; round < 3 && plan; round++) {
    let better = false; const p: Plan = plan;
    for (let g = 0; g < n; g++) for (let i = groups[g].bare ? 0 : 1; i < p.order[g].length - 1; i++) { const q: Plan = plan!, o = q.order.map((x) => [...x]); [o[g][i], o[g][i + 1]] = [o[g][i + 1], o[g][i]]; better = attempt({ cols: q.cols, order: o }) || better; }
    for (let c = 0; c < p.cols.length; c++) for (let i = 0; i < p.cols[c].length - 1; i++) { const q: Plan = plan!, cs = q.cols.map((x) => [...x]); [cs[c][i], cs[c][i + 1]] = [cs[c][i + 1], cs[c][i]]; better = attempt({ cols: cs, order: q.order }) || better; }
    if (!better) break;
  }
  return best;
}

/** What is wrong with a drawing, in words. Empty when labels, boxes and lines keep clear of each other. Used by the check in scripts and while developing. */
export function faults(d: Drawing): string[] {
  const out: string[] = [], hit = (a: Box, b: Box, m = 0) => a.x < b.x + b.w - m && b.x < a.x + a.w - m && a.y < b.y + b.h - m && b.y < a.y + a.h - m;
  const segs = d.wires.map((w) => w.pts.slice(1).map((q, i) => ({ x: Math.min(q[0], w.pts[i][0]), y: Math.min(q[1], w.pts[i][1]), w: Math.abs(q[0] - w.pts[i][0]), h: Math.abs(q[1] - w.pts[i][1]) })));
  d.wires.forEach((a, i) => {
    for (const [c, b] of d.cells) if (hit(a.label, b, 1)) out.push(`label ${a.id} on ${c}`);
    d.wires.forEach((b, j) => { if (j > i && hit(a.label, b.label, 1)) out.push(`labels ${a.id} and ${b.id}`); if (j !== i) for (const s of segs[j]) if (hit(a.label, s, 0)) out.push(`label ${a.id} on line ${b.id}`); });
    for (const s of segs[i]) for (const [c, b] of d.cells) if (hit({ x: s.x, y: s.y, w: s.w + 0.01, h: s.h + 0.01 }, b, 2)) out.push(`line ${a.id} through ${c}`);
    d.wires.forEach((_, j) => { if (j > i) for (const s of segs[i]) for (const t of segs[j]) { const flat = (q: Box) => q.h < 0.5 && q.w > 1, up = (q: Box) => q.w < 0.5 && q.h > 1; if (flat(s) && flat(t) && Math.abs(s.y - t.y) < 4 && Math.min(s.x + s.w, t.x + t.w) - Math.max(s.x, t.x) > 1) out.push(`lines ${a.id} and ${d.wires[j].id} level`); if (up(s) && up(t) && Math.abs(s.x - t.x) < 4 && Math.min(s.y + s.h, t.y + t.h) - Math.max(s.y, t.y) > 1) out.push(`lines ${a.id} and ${d.wires[j].id} upright`); } });
    if (a.label.x < -0.5 || a.label.x + a.label.w > d.w + 0.5 || a.label.y < -0.5 || a.label.y + a.label.h > d.h + 0.5) out.push(`label ${a.id} off the sheet`);
  });
  return out;
}
