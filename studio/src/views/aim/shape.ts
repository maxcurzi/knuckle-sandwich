/** The robot's outline from the side, taken from the 3D model itself: every triangle that faces the reader laid flat, all of them filled as one shape.
 *  Screen axes: x forward from the corkscrew, y down from the turf, mm. */
import { Matrix4, Mesh, Vector3 } from "three";
import { readGlb } from "../../kit";

export type Shapes = Record<string, Path2D>;
/** `groups`: which parts belong to one shape. `move`: where a part goes from where the model has it. Works in small bites, so nothing on the page waits for it. */
export async function shapes(url: string, groups: Record<string, RegExp>, move: (id: string) => Matrix4 | null, gone: () => boolean): Promise<Shapes> {
  const { scene } = await readGlb(url), out: Shapes = {}, todo: [Mesh, string, string][] = [], v = new Vector3(), m = new Matrix4();
  scene.updateMatrixWorld(true);
  scene.traverse((o) => {
    if (!(o instanceof Mesh)) return;
    let id = ""; for (let n: Mesh["parent"] = o; n && !id; n = n.parent) { const s = String(n.userData.name ?? n.name ?? ""); if (s.includes(":")) id = s; }
    const g = Object.keys(groups).find((k) => groups[k].test(id)); if (g) todo.push([o, id, g]); else o.geometry.dispose();
  });
  let since = performance.now();
  for (const [o, id, g] of todo) {
    m.copy(o.matrixWorld); const by = move(id); if (by) m.premultiply(by);
    const pos = o.geometry.getAttribute("position"), ix = o.geometry.index, n = ix ? ix.count : pos.count, xy = new Float32Array(pos.count * 2), p = (out[g] ??= new Path2D());
    for (let i = 0; i < pos.count; i++) { v.fromBufferAttribute(pos, i).applyMatrix4(m); xy[2 * i] = -v.y; xy[2 * i + 1] = -v.z; }
    for (let i = 0; i < n; i += 3) {
      if (i % 600 === 0 && performance.now() - since > 6) { await new Promise((r) => setTimeout(r, 0)); if (gone()) return out; since = performance.now(); }
      const a = 2 * (ix ? ix.getX(i) : i), b = 2 * (ix ? ix.getX(i + 1) : i + 1), c = 2 * (ix ? ix.getX(i + 2) : i + 2), ax = xy[a], ay = xy[a + 1], bx = xy[b], by = xy[b + 1], cx = xy[c], cy = xy[c + 1];
      if ((bx - ax) * (cy - ay) - (cx - ax) * (by - ay) < 0.02) continue; // seen from behind or from the edge: the front of the same part covers it
      p.moveTo(ax, ay); p.lineTo(bx, by); p.lineTo(cx, cy); p.closePath();
    }
    o.geometry.dispose();
  }
  return out;
}
