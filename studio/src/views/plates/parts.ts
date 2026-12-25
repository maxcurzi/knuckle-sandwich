/** Which thing in the slicer's files is which part of the robot, how it lies on the bed, and what has to be measured before it is printed.
 *  plates.json gives only a name per outline. The ids follow the order in which a name turns up on the plates; the turn (x, y, z, w) takes the part from
 *  where assembly.glb draws it to how it lies in the 3MF file, found by laying the two meshes over each other (their outer sizes agree to 0.7 mm). */
import type { Plates } from "../../kit";

export type Need = "screw" | "spindle" | "lift" | "small";
export type Turn = [x: number, y: number, z: number, w: number];
/** bought things that a printed part grips, bolts to or is pressed onto, as the part files in cad/project say */
export const NEED: Record<Need, { say: string; part: string }> = {
  screw: { say: "the corkscrew", part: "part:coil" }, spindle: { say: "the corkscrew servo", part: "part:screw_motor" },
  lift: { say: "a lift servo", part: "part:lift_motors_1" }, small: { say: "a small servo", part: "part:drive_1" },
};
type Put = [id: string, x: number, y: number, z: number, w: number];
const KNOWN: Record<string, { holds?: Need; put: Put[] }> = {
  "Shell": { put: [["shell", .7071, -.7071, 0, 0]] },
  "Deck": { holds: "small", put: [["deck", 0, 0, .7071, .7071]] },
  "Chassis tub": { put: [["tub", 0, 0, .7071, .7071]] },
  "Board wall": { put: [["board_wall", .7071, 0, 0, -.7071]] },
  "Weed bin": { put: [["bin", 0, 0, .7071, .7071]] },
  "Wheel": { holds: "small", put: [["rims_1", .6421, -.2941, .6439, .2942], ["rims_2", -.1257, .696, -.1267, -.6955], ["rims_3", .1258, .6958, -.1252, .6959], ["rims_4", .125, .6961, -.1246, .6959]] },
  "Mast side plate": { put: [["side_l", 0, .7071, 0, -.7071], ["side_r", 0, .7071, 0, .7071]] },
  "Crank servo shim": { holds: "small", put: [["shim", 0, .7071, 0, .7071]] },
  "Battery plug holder": { put: [["plug_holder", 0, 0, .7071, .7071]] },
  "Lift gear cover": { put: [["cover_l", .5, -.5, .5, .5], ["cover_r", .5, -.5, -.5, -.5]] },
  "Face plate": { put: [["face", .7071, 0, 0, .7071]] },
  "Leaves": { put: [["antenna_leaves", .7071, 0, 0, .7071]] },
  "Steering knuckle": { holds: "small", put: [["knuckle_r_1", 0, .7071, 0, -.7071], ["knuckle_l_1", .7071, 0, -.7071, 0], ["knuckle_r_2", .7071, 0, .7071, 0], ["knuckle_l_2", 0, .7071, 0, .7071]] },
  "Antenna adapter": { put: [["antenna_cap", 0, 0, 0, 1]] },
  "Lamp hood": { put: [["pupils_1", .1606, -.6885, .6887, -.1606], ["pupils_2", .5, .5, -.5, -.5]] },
  "Mast top": { holds: "lift", put: [["mast_top", 0, 1, 0, 0]] },
  "Battery case": { put: [["battery_case", .7071, 0, 0, -.7071]] },
  "Battery case lid": { put: [["battery_lid", 0, .7071, 0, .7071]] },
  "Camera housing with arm": { put: [["eye_mount", .7071, 0, 0, -.7071]] },
  "Bin paddle": { put: [["paddle", -.1372, .6941, -.1373, -.6932]] },
  "Rear door": { put: [["rear_door", 0, .7071, 0, -.7071]] },
  "Foot ring": { put: [["foot", 0, 0, 0, 1]] },
  "Cradle cap": { put: [["cap", -.6264, .628, .327, -.326]] },
  "Release disc": { holds: "screw", put: [["disc", -.0121, .887, .4616, -.006]] },
  "Screw shaft with gear": { holds: "screw", put: [["shaft", -.6271, .6275, .3263, -.3264]] },
  "Paddle gear": { put: [["paddle_sector", -.3935, -.5873, -.3936, .5877]] },
  "Screw cradle": { holds: "spindle", put: [["cradle", .3001, .0003, .0008, .9539]] },
  "Lead screw gear, 28 teeth": { put: [["screw_gears_1", 0, 1, 0, 0], ["screw_gears_2", 0, 0, 1, 0]] },
  "Lift motor gear, 28 teeth": { holds: "lift", put: [["motor_gears_1", .7071, .7071, 0, 0], ["motor_gears_2", .7071, .7071, 0, 0]] },
  "Corkscrew motor gear": { holds: "spindle", put: [["motor_gear", -.493, .7374, .3838, -.2567]] },
  "Lead screw foot": { put: [["rod_feet_1", .8242, -.5662, -.0003, -.0005], ["rod_feet_2", .9687, .2484, .0003, 0]] },
  "Tipping guide": { put: [["guide_l", 0, .7071, 0, .7071]] },
  "Lift shoe": { put: [["shoe_l", .7071, -.7071, 0, 0], ["shoe_r", .7071, -.7071, 0, 0]] },
  "Paddle pinion": { holds: "small", put: [["paddle_pinion", -.1829, .6833, -.1832, -.6827]] },
  "Door lever": { put: [["door_lever", 0, .7071, 0, -.7071]] },
  "Foot crank": { holds: "small", put: [["crank", 0, .7071, 0, .7071]] },
  "Upright guide": { put: [["guide_r", 0, .7071, 0, -.7071]] },
  "Tyre": { put: [["tyres_1", .7071, 0, .7071, 0], ["tyres_2", .5793, .403, .584, -.4013], ["tyres_3", .329, .6269, -.3267, .6261], ["tyres_4", .7071, 0, -.7071, 0]] },
  "Antenna root": { put: [["antenna_root", 0, -.0002, .1313, .9913]] },
  "Front bumper": { put: [["bumper", 0, 0, 0, 1]] },
  "Soft mount": { put: [["soft_mounts_1", .5, .5, .5, .5], ["soft_mounts_2", .5, .5, .5, .5], ["soft_mounts_3", .5, -.5, .5, -.5], ["soft_mounts_4", .5, -.5, .5, -.5]] },
  "Pull tongue": { put: [["tongue", 0, .7071, 0, -.7071]] },
  "Ground flap": { put: [["flaps_1", .7071, 0, 0, .7071], ["flaps_2", .7071, 0, 0, .7071], ["flaps_3", .7071, 0, 0, .7071]] },
};

export interface Piece {
  key: string; plate: number; i: number;
  /** the name in the file, and the part of the robot it becomes (null: a name this page does not know) */
  name: string; id: string | null; turn: Turn | null; holds: Need | null;
  tall: number; rings: number[][]; box: { x0: number; y0: number; x1: number; y1: number };
  /** the outline as an SVG path, in mm, with y already turned downwards */
  path: string;
}
export type PlateFile = Plates["plates"][number];
export interface Sheet { n: number; file: PlateFile; pieces: Piece[]; needs: Need[] }

export function sheetsOf(P: Plates): Sheet[] {
  const seen = new Map<string, number>(), H = P.bed[1];
  return P.plates.map((file, k) => {
    const pieces = file.parts.map((p, i): Piece => {
      const nth = seen.get(p.name) ?? 0; seen.set(p.name, nth + 1);
      const known = KNOWN[p.name], put = known?.put[nth], xs = p.rings.flatMap((r) => r.filter((_, j) => j % 2 === 0)), ys = p.rings.flatMap((r) => r.filter((_, j) => j % 2 === 1));
      return {
        key: `${k}.${i}`, plate: k + 1, i, name: p.name, id: put ? `part:${put[0]}` : null, turn: put ? [put[1], put[2], put[3], put[4]] : null, holds: known?.holds ?? null, tall: p.tall, rings: p.rings,
        box: { x0: Math.min(...xs), y0: Math.min(...ys), x1: Math.max(...xs), y1: Math.max(...ys) },
        path: p.rings.map((r) => { let d = ""; for (let j = 0; j < r.length; j += 2) d += `${j ? "L" : "M"}${r[j]} ${Math.round((H - r[j + 1]) * 10) / 10}`; return `${d}Z`; }).join(""),
      };
    });
    return { n: k + 1, file, pieces, needs: [...new Set(pieces.flatMap((q) => q.holds ?? []))] };
  });
}

const low = (s: string) => s.charAt(0).toLowerCase() + s.slice(1);
/** "Tyres" for four of them: "Lead screw gear, 28 teeth" keeps its tail */
const many = (name: string) => { const [head, ...tail] = name.split(","); return [`${head}s`, ...tail].join(","); };
/** "Weed bin, 2 wheels, board wall": the biggest things first, the same name once */
export function contents(s: Sheet, most = 99): string {
  const by = new Map<string, { n: number; a: number }>();
  for (const p of s.pieces) { const a = (p.box.x1 - p.box.x0) * (p.box.y1 - p.box.y0), q = by.get(p.name); if (q) { q.n++; q.a += a; } else by.set(p.name, { n: 1, a }); }
  const all = [...by].sort((a, b) => b[1].a - a[1].a), out = all.slice(0, most).map(([name, { n }]) => (n > 1 ? `${n} ${low(many(name)).split(",")[0]}` : low(name).split(",")[0]));
  const t = all.length > most ? `${out.join(", ")} and more` : listed(out);
  return t.charAt(0).toUpperCase() + t.slice(1);
}
/** plate numbers as people say them: "2 and 4 to 9" */
export function runs(ns: number[]): string {
  const out: number[][] = []; for (const n of [...ns].sort((a, b) => a - b)) { const r = out.at(-1); if (r && r.at(-1) === n - 1) r.push(n); else out.push([n]); }
  return listed(out.flatMap((r): (string | number)[] => (r.length > 2 ? [`${r[0]} to ${r.at(-1)}`] : r)));
}
/** "the corkscrew, the corkscrew servo and a lift servo" */
export const listed = (xs: (string | number)[]) => (xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs.at(-1)}`);
