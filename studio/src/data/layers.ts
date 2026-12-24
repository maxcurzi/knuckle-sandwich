/** The sandwich: seven layers from the output side down to the rear cap. Each one opens a discipline. */
import type { Check, Entity, Layout } from "./types";

export type LayerId = "load" | "output" | "reducer" | "motor" | "board" | "bay" | "cap";
export interface Layer {
  id: LayerId;
  /** the big word on the slab */
  word: string;
  /** the physical layer, in plain words */
  thing: string;
  /** what you do here */
  does: string;
  /** bands of Layout.z that make up this layer */
  bands: string[];
  /** Entity.domain values that belong here; the first match wins */
  domains: string[];
  /** how the slab is printed: ink, sheet, paint or hatch */
  tone: "ink" | "sheet" | "deep" | "hatch";
}
export const LAYERS: Layer[] = [
  { id: "load", word: "Swing", thing: "Arm and payload", does: "Move the joint and watch the physics answer", bands: [], domains: ["model"], tone: "deep" },
  { id: "output", word: "Strength", thing: "Output flange and bearing", does: "Where it bends, and how much is left", bands: ["output"], domains: ["mechanical-strength"], tone: "sheet" },
  { id: "reducer", word: "Gears", thing: "Gearbox", does: "Teeth, play, friction and fits", bands: ["reducer"], domains: ["mechanical", "sizing"], tone: "ink" },
  { id: "motor", word: "Control", thing: "Motor", does: "Torque, heat and the loops around them", bands: ["mount", "motor"], domains: ["control", "thermal"], tone: "sheet" },
  { id: "board", word: "Wiring", thing: "Circuit carrier", does: "Modules, channels and every wire", bands: ["bay_front", "board"], domains: ["electrical", "wiring"], tone: "hatch" },
  { id: "bay", word: "Brain", thing: "Electronics bay", does: "Firmware and what it learned", bands: ["bay_rear"], domains: ["firmware", "learning"], tone: "ink" },
  { id: "cap", word: "Build", thing: "Rear cap", does: "Print, buy, solder, put together", bands: ["rear_cap"], domains: ["print", "cost", "build", "assembly", "requirements", "requirement"], tone: "deep" },
];
export const layerById = (id: string) => LAYERS.find((l) => l.id === id);

/** Which layer a thing belongs to. Strength is told apart from gear geometry by its id, since both are "mechanical". */
const PART: [RegExp, LayerId][] = [
  [/^part:(test_arm|payload|bench_stand|screws_(arm|payload|stand)|inserts_payload)/, "load"],
  [/^part:(motor|mount|housing$|magnet_(motor|cup)|encoder_magnet|bearing_rear)/, "motor"],
  [/^part:(output|planet_carrier|pin_plate|hub_cap|front_|face_plate|bearing_(front|output|nose)|preload|sensor_|pinion|encoder_pinion|bearing_pinion|magnet_output)/, "output"],
  [/^part:(sun|planet|ring|disc|eccentric|roller|shaft|nose)/, "reducer"],
  [/^part:carrier/, "board"],
  [/^part:(rear_cap|screw|insert|dowel|nut|washer|standoff)/, "cap"],
];
/** Layer of a part by its id; null when the id says nothing (then its height in the stack decides). */
export const layerOfPart = (id: string): LayerId | null => PART.find(([r]) => r.test(id))?.[1] ?? null;
/** The bench rig is printed and modelled too, but it is not part of the joint. */
export const isRig = (id: string) => PART[0][0].test(id);

export function layerOf(x: Pick<Entity, "id" | "domain"> | Pick<Check, "id" | "domain">): LayerId {
  const p = x.id.startsWith("part:") ? layerOfPart(x.id) : null;
  if (p) return p;
  if (/^check:(stress|strength|stiffness|tilt|bearing|repair\.fuse)/.test(x.id)) return "output";
  if (x.id.startsWith("req:") || /^check:(pack|build|guide|bom|print|cost)\./.test(x.id)) return "cap";
  if (/^(net|wire|pin|module):/.test(x.id)) return x.id === "module:mcu" ? "bay" : "board";
  if (/^(param|check):(motor|driver|i_peak|i_cont|thermal|control|elec\.(current|voltage))/.test(x.id)) return "motor";
  // the housing's plastic belongs to what gets hot in it, the fuse to the flange it sits in
  if (/^param:material\.housing/.test(x.id)) return "motor";
  if (/^param:fuse\./.test(x.id)) return "output";
  if (/^param:(reducer|friction|bearing|material|gears)/.test(x.id)) return "reducer";
  if (/^param:mcu/.test(x.id)) return "bay";
  return LAYERS.find((l) => l.domains.includes(x.domain))?.id ?? "reducer";
}

export interface Band { layer: LayerId; mm: number | null; z0: number; z1: number }
/** Real thickness of every layer from layout.json. The load has none. */
export function bands(l: Layout | undefined): Band[] {
  return LAYERS.map((L) => {
    const zs = L.bands.map((b) => l?.z[b]).filter((z): z is [number, number] => !!z);
    if (!zs.length) return { layer: L.id, mm: null, z0: 0, z1: 0 };
    const z0 = Math.min(...zs.map((z) => z[0])), z1 = Math.max(...zs.map((z) => z[1]));
    return { layer: L.id, mm: z1 - z0, z0, z1 };
  });
}

/** Layers of the parts and numbers a check names, without the layer it is filed under. Empty when it names nothing physical. */
export const layersNamed = (c: Pick<Check, "domain" | "entities">): LayerId[] => { const s = new Set(c.entities.filter((id) => /^(part|module|net|wire|param):/.test(id)).map((id) => layerOf({ id, domain: c.domain }))); return LAYERS.map((l) => l.id).filter((l) => s.has(l)); };

/** Every layer a check speaks about: the one it is filed under and the layers of the parts and numbers it names. A tooth that is too weak shows on Strength and on Gears. */
const seen = new WeakMap<object, LayerId[]>();
export function layersOf(c: Pick<Check, "id" | "domain" | "entities">): LayerId[] {
  let l = seen.get(c);
  if (!l) {
    const out = new Set<LayerId>([layerOf(c)]);
    for (const id of c.entities) if (/^(part|module|net|wire|param):/.test(id)) out.add(layerOf({ id, domain: c.domain }));
    seen.set(c, (l = LAYERS.map((x) => x.id).filter((x) => out.has(x))));
  }
  return l;
}
