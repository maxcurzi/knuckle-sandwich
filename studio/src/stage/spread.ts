/** How far and which way every part goes when a design does not say it. The biggest part of a group stays, the others leave it the short way, straight along an axis,
 *  until there is air around each. Then the groups do the same as a whole. The result reads like a drawing in a manual, whatever the thing is. */
import { Box3, Vector3 } from "three";

export interface Loose { id: string; box: Box3; group: string }
const AXES = [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]].map((a) => new Vector3(a[0], a[1], a[2]));
const volume = (b: Box3) => { const s = b.getSize(new Vector3()); return Math.max(s.x, 1e-3) * Math.max(s.y, 1e-3) * Math.max(s.z, 1e-3); };

/** Moves for boxes that may lie in each other, so that none touches another. */
function settle(boxes: Box3[], gap: number): Vector3[] {
  const out = boxes.map(() => new Vector3()), order = boxes.map((_, i) => i).sort((a, b) => volume(boxes[b]) - volume(boxes[a])), placed: Box3[] = [];
  const middle = boxes[order[0]].getCenter(new Vector3());
  for (const i of order) {
    const b = boxes[i], away = b.getCenter(new Vector3()).sub(middle), far = away.length();
    let best = Infinity, move = new Vector3();
    for (const d of placed.length ? AXES : []) {
      // straight on until nothing is in the way any more
      let t = 0;
      for (let turn = 0; turn < 60; turn++) {
        let need = 0;
        for (const p of placed) {
          const x = b.clone().translate(d.clone().multiplyScalar(t)).expandByScalar(gap);
          if (x.max.x <= p.min.x || x.min.x >= p.max.x || x.max.y <= p.min.y || x.min.y >= p.max.y || x.max.z <= p.min.z || x.min.z >= p.max.z) continue;
          need = Math.max(need, d.x > 0 ? p.max.x - x.min.x : d.x < 0 ? x.max.x - p.min.x : d.y > 0 ? p.max.y - x.min.y : d.y < 0 ? x.max.y - p.min.y : d.z > 0 ? p.max.z - x.min.z : x.max.z - p.min.z);
        }
        if (need <= 0) break;
        t += need + 1e-3;
      }
      // the side it already sits on is the natural way out; down is where the table is
      const along = far > 1e-6 ? d.dot(away) / far : 0, cost = (t + gap * 0.2) * (1 + 0.55 * (1 - along)) * (d.z < 0 ? 1.15 : 1);
      if (cost < best) { best = cost; move = d.clone().multiplyScalar(t); }
    }
    out[i] = move; placed.push(b.clone().translate(move));
  }
  return out;
}

export function spread(items: Loose[]): Map<string, Vector3> {
  const out = new Map<string, Vector3>(), all = items.reduce((a, x) => a.union(x.box), new Box3());
  if (items.length < 2) return out;
  const s = all.getSize(new Vector3()), gap = Math.max(s.x, s.y, s.z) * 0.07, names = [...new Set(items.map((x) => x.group))];
  const groups = names.map((g) => {
    const mine = items.filter((x) => x.group === g), moves = settle(mine.map((x) => x.box), gap), box = new Box3();
    mine.forEach((x, i) => { out.set(x.id, moves[i]); box.union(x.box.clone().translate(moves[i])); });
    return { mine, box };
  });
  settle(groups.map((g) => g.box), gap * 1.6).forEach((m, i) => groups[i].mine.forEach((x) => out.get(x.id)!.add(m)));
  return out;
}
