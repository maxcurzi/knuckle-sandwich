/** Off the main thread: smooth normals inside faces, hard ones at real edges, and the ink lines of the drawing.
 *  Works from positions only, so it does not matter which tool wrote the GLB. */
export interface PrepIn { id: number; position: Float32Array; index: Uint32Array | null; color: Float32Array | null }
export interface PrepOut { id: number; position: Float32Array; normal: Float32Array; /** one direction per point, whatever the crease: the drawn outline grows along it */ smooth: Float32Array; edges: Float32Array; color: Float32Array | null }

const CREASE = Math.cos((38 * Math.PI) / 180), EDGE = Math.cos((28 * Math.PI) / 180);

export function prepare({ id, position, index, color }: PrepIn): PrepOut {
  const nv = position.length / 3, nt = Math.floor((index ? index.length : nv) / 3);
  // weld by position (1 micrometre grid)
  let cap = 1; while (cap < nv * 2) cap <<= 1;
  const table = new Int32Array(cap).fill(-1), weld = new Uint32Array(nv), rep: number[] = [];
  for (let i = 0; i < nv; i++) {
    const x = Math.round(position[i * 3] * 1000), y = Math.round(position[i * 3 + 1] * 1000), z = Math.round(position[i * 3 + 2] * 1000);
    let h = (Math.imul(x, 73856093) ^ Math.imul(y, 19349663) ^ Math.imul(z, 83492791)) & (cap - 1);
    for (;;) {
      const r = table[h];
      if (r < 0) { table[h] = rep.length; weld[i] = rep.length; rep.push(i); break; }
      const q = rep[r];
      if (Math.round(position[q * 3] * 1000) === x && Math.round(position[q * 3 + 1] * 1000) === y && Math.round(position[q * 3 + 2] * 1000) === z) { weld[i] = r; break; }
      h = (h + 1) & (cap - 1);
    }
  }
  const nw = rep.length, corner = new Uint32Array(nt * 3), fn = new Float32Array(nt * 3), area = new Float32Array(nt);
  const start = new Uint32Array(nw + 1);
  for (let t = 0; t < nt; t++) {
    const a = index ? index[t * 3] : t * 3, b = index ? index[t * 3 + 1] : t * 3 + 1, c = index ? index[t * 3 + 2] : t * 3 + 2;
    corner[t * 3] = a; corner[t * 3 + 1] = b; corner[t * 3 + 2] = c;
    const ax = position[a * 3], ay = position[a * 3 + 1], az = position[a * 3 + 2];
    const ux = position[b * 3] - ax, uy = position[b * 3 + 1] - ay, uz = position[b * 3 + 2] - az, vx = position[c * 3] - ax, vy = position[c * 3 + 1] - ay, vz = position[c * 3 + 2] - az;
    const nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx, l = Math.hypot(nx, ny, nz);
    area[t] = l;
    if (l > 0) { fn[t * 3] = nx / l; fn[t * 3 + 1] = ny / l; fn[t * 3 + 2] = nz / l; }
    start[weld[a] + 1]++; start[weld[b] + 1]++; start[weld[c] + 1]++;
  }
  for (let i = 0; i < nw; i++) start[i + 1] += start[i];
  const fill = start.slice(0, nw), faces = new Uint32Array(nt * 3);
  for (let t = 0; t < nt; t++) for (let k = 0; k < 3; k++) faces[fill[weld[corner[t * 3 + k]]]++] = t;

  const wn = new Float32Array(nw * 3);
  for (let i = 0; i < nw; i++) {
    let x = 0, y = 0, z = 0;
    for (let j = start[i]; j < start[i + 1]; j++) { const f = faces[j]; x += fn[f * 3]; y += fn[f * 3 + 1]; z += fn[f * 3 + 2]; }
    const l = Math.hypot(x, y, z) || 1; wn[i * 3] = x / l; wn[i * 3 + 1] = y / l; wn[i * 3 + 2] = z / l;
  }
  const S = new Float32Array(nt * 9);
  const P = new Float32Array(nt * 9), N = new Float32Array(nt * 9), C = color ? new Float32Array(nt * 9) : null, cs = color ? color.length / nv : 0;
  const E: number[] = [];
  for (let t = 0; t < nt; t++) {
    const fx = fn[t * 3], fy = fn[t * 3 + 1], fz = fn[t * 3 + 2];
    for (let k = 0; k < 3; k++) {
      const v = corner[t * 3 + k], w = weld[v], o = t * 9 + k * 3;
      P[o] = position[v * 3]; P[o + 1] = position[v * 3 + 1]; P[o + 2] = position[v * 3 + 2];
      if (C && color) { C[o] = color[v * cs]; C[o + 1] = color[v * cs + 1]; C[o + 2] = color[v * cs + 2]; }
      let x = 0, y = 0, z = 0;
      for (let j = start[w]; j < start[w + 1]; j++) {
        const f = faces[j], gx = fn[f * 3], gy = fn[f * 3 + 1], gz = fn[f * 3 + 2];
        if (gx * fx + gy * fy + gz * fz >= CREASE) { const a = area[f]; x += gx * a; y += gy * a; z += gz * a; }
      }
      const l = Math.hypot(x, y, z) || 1;
      N[o] = x / l; N[o + 1] = y / l; N[o + 2] = z / l;
      S[o] = wn[w * 3]; S[o + 1] = wn[w * 3 + 1]; S[o + 2] = wn[w * 3 + 2];
      // the edge from this corner to the next: drawn when the two faces meet at an angle, or when it is open
      const v2 = corner[t * 3 + ((k + 1) % 3)], w2 = weld[v2];
      if (w === w2) continue;
      let twin = -1;
      for (let j = start[w]; j < start[w + 1] && twin < 0; j++) {
        const f = faces[j];
        if (f !== t && area[f] > 1e-9 && (weld[corner[f * 3]] === w2 || weld[corner[f * 3 + 1]] === w2 || weld[corner[f * 3 + 2]] === w2)) twin = f;
      }
      if (twin >= 0 && (twin < t || fx * fn[twin * 3] + fy * fn[twin * 3 + 1] + fz * fn[twin * 3 + 2] >= EDGE)) continue;
      if (area[t] > 1e-9) E.push(position[v * 3], position[v * 3 + 1], position[v * 3 + 2], position[v2 * 3], position[v2 * 3 + 1], position[v2 * 3 + 2]);
    }
  }
  return { id, position: P, normal: N, smooth: S, edges: new Float32Array(E), color: C };
}

if (typeof WorkerGlobalScope !== "undefined" && self instanceof WorkerGlobalScope)
  self.onmessage = (e: MessageEvent<PrepIn>) => {
    const r = prepare(e.data);
    (self as unknown as Worker).postMessage(r, [r.position.buffer, r.normal.buffer, r.smooth.buffer, r.edges.buffer, ...(r.color ? [r.color.buffer] : [])]);
  };

declare const WorkerGlobalScope: { new (): unknown; prototype: unknown };
