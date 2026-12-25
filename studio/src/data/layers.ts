/** The sandwich: seven layers, each one opens a discipline. What they are called and what lies in them is the kind's business, see kinds/. */
import { joint } from "./kinds/joint";
import { robot } from "./kinds/robot";
import type { Band, Filed, Kind, KindId, Layer, LayerId } from "./kinds/types";
import type { Check, Layout } from "./types";

export type { Band, Kind, KindId, Layer, LayerId } from "./kinds/types";
const KINDS: Record<KindId, Kind> = { joint, robot };
/** The kind of the design on screen, and its layers. There is one design on screen at a time, so these follow the address; the store sets them before
 *  anything is drawn. Read them while drawing, never at the top of a file: only the ids and their order are the same for every kind. */
export let KIND: Kind = joint;
export let LAYERS: Layer[] = joint.layers;
export function setKind(id: string | undefined) { KIND = KINDS[id as KindId] ?? joint; LAYERS = KIND.layers; }
export const layerById = (id: string) => LAYERS.find((l) => l.id === id);

/** Layer of a part by its id; null when the id says nothing (then its height in the stack decides). */
export const layerOfPart = (id: string): LayerId | null => KIND.parts.find(([r]) => r.test(id))?.[1] ?? null;
/** The bench rig is printed and modelled too, but it is not part of the design. */
export const isRig = (id: string) => KIND.rig?.test(id) ?? false;

/** Which layer a thing belongs to. */
export function layerOf(x: Filed): LayerId {
  return (x.id.startsWith("part:") ? layerOfPart(x.id) : null) ?? KIND.rules.find(([r]) => r.test(x.id))?.[1] ?? LAYERS.find((l) => l.domains.includes(x.domain))?.id ?? KIND.rest;
}
/** How much of the stack every layer takes. */
export const bands = (l: Layout | undefined): Band[] => KIND.bands(l);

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
