/** The sandwich: up to seven layers, each one opens a discipline or a part of the machine. What they are called and what lies in them is the kind's business, see kinds/. */
import { joint } from "./kinds/joint";
import { open } from "./kinds/open";
import { robot } from "./kinds/robot";
import type { Band, Filed, Kind, KindId, Layer, LayerId } from "./kinds/types";
import type { Check, Layout, Manifest } from "./types";

export type { Band, Kind, KindId, Layer, LayerId } from "./kinds/types";
/** Every place a slab can have, from the top down. A joint and a robot fill all seven, an open design as many as it has groups, and the last one. */
export const PLACES: LayerId[] = joint.layers.map((l) => l.id);
/** The kind of the design on screen, and its layers. There is one design on screen at a time, so these follow the address; the store sets them before
 *  anything is drawn. Read them while drawing, never at the top of a file: words, number and meaning of the slabs differ from design to design. */
export let KIND: Kind = joint;
export let LAYERS: Layer[] = joint.layers;
/** An open design has its layers in its manifest: call this again when that has arrived. */
export function setKind(id: string | undefined, m?: Manifest) { KIND = id === "robot" ? robot : id === "open" ? open(m) : joint; LAYERS = KIND.layers; }
/** What a design of this kind is called in a list. */
export const calledOf = (id: string | undefined) => (id === "robot" ? robot : id === "open" ? open() : joint).called;
export const isKind = (id: string | undefined): KindId => (id === "robot" || id === "open" ? id : "joint");
/** Put right an address that this design does not have. The registry knows how; it says so here, because the store cannot ask it without going round in a circle. */
export let mend = (view: string): string => view;
export const mendWith = (f: typeof mend) => { mend = f; };
export const layerById = (id: string) => LAYERS.find((l) => l.id === id);

/** Layer of a part by its id; null when the id says nothing (then its height in the stack decides). */
export const layerOfPart = (id: string): LayerId | null => (KIND.file ? KIND.file({ id, domain: "" }) : KIND.parts.find(([r]) => r.test(id))?.[1] ?? null);
/** The bench rig is printed and modelled too, but it is not part of the design. */
export const isRig = (id: string) => KIND.rig?.test(id) ?? false;

/** Which layer a thing belongs to. */
export function layerOf(x: Filed): LayerId {
  return KIND.file?.(x) ?? (x.id.startsWith("part:") ? layerOfPart(x.id) : null) ?? KIND.rules.find(([r]) => r.test(x.id))?.[1] ?? LAYERS.find((l) => l.domains.includes(x.domain))?.id ?? KIND.rest;
}
/** How much of the stack every layer takes. */
export const bands = (l: Layout | undefined): Band[] => KIND.bands(l);

const NAMED = /^(part|module|net|wire|param):/;
/** Layers of the parts and numbers a check names, without the layer it is filed under. Empty when it names nothing physical. */
export const layersNamed = (c: Pick<Check, "domain" | "entities"> & { group?: string }): LayerId[] => {
  // an open design files a check with the group it is about, so its numbers may come from anywhere and only the parts it names count besides
  const s = new Set(KIND.file ? [...(c.group ? [KIND.file({ id: "", domain: "", group: c.group })] : []), ...c.entities.filter((id) => id.startsWith("part:")).map(layerOfPart)] : c.entities.filter((id) => NAMED.test(id)).map((id) => layerOf({ id, domain: c.domain })));
  return LAYERS.map((l) => l.id).filter((l) => s.has(l));
};

/** Every layer a check speaks about: the one it is filed under and the layers of the parts and numbers it names. A tooth that is too weak shows on Strength and on Gears. */
const seen = new WeakMap<object, { kind: Kind; layers: LayerId[] }>();
export function layersOf(c: Pick<Check, "id" | "domain" | "entities"> & { group?: string }): LayerId[] {
  let l = seen.get(c);
  if (l?.kind !== KIND) {
    const out = new Set<LayerId>([layerOf(c), ...layersNamed(c)]);
    seen.set(c, (l = { kind: KIND, layers: LAYERS.map((x) => x.id).filter((x) => out.has(x)) }));
  }
  return l!.layers;
}
