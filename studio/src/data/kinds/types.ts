/** What a design is: one joint, a whole robot, or anything at all. The skins, the moves and the addresses are the same for every kind. What a slab is
 *  called, which parts lie in it and which three numbers it shows is in the file of the kind; an open design says it in its own manifest, one slab for each
 *  of its groups and "Build" below them. What else a new kind needs is listed in studio/VIEWS.md. */
import type { Stuff } from "../../stage/materials";
import type { Check, DesignPoint, Group, Layout, Manifest } from "../types";

export type KindId = "joint" | "robot" | "open";
/** The seven places in the stack from top to bottom. The names come from the first kind, the joint; for another kind they are only places, and an open design
 *  with fewer groups leaves some of them out. "cap" is always the last one and always Build. */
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
  /** open designs: the Group.key this slab stands for; "" on Build */
  group?: string;
}
export interface Fact { v: string; unit: string; label: string; id?: string }
/** How tall a slab is, and what its caption says about it: millimetres for a joint, grams for a robot. */
export interface Band { layer: LayerId; mm: number | null; z0: number; z1: number; /** size on the slab, when it is not a thickness */ size?: number; unit?: string }
export interface Kind {
  id: KindId;
  /** "the joint", "the robot" */
  noun: string;
  layers: Layer[];
  /** open designs: the manifest the slabs were made from. The other kinds have the same slabs for every design */
  design?: Manifest;
  /** open designs: the group behind a slab; undefined for Build */
  groupOf?(layer: LayerId): Group | undefined;
  /** says at once where a thing lies, before the rules below; null when it does not know */
  file?(x: Filed): LayerId | null;
  /** which layer a part lies in, by its id; the first match wins */
  parts: [RegExp, LayerId][];
  /** printed and modelled too, but not part of the design: the bench rig */
  rig: RegExp | null;
  /** what is not told by the part list and the domain: by id */
  rules: [RegExp, LayerId][];
  /** where a thing goes that nothing else claims */
  rest: LayerId;
  /** what a part looks like in 3D, before the general rules */
  stuff?: [RegExp, Stuff][];
  bands(l: Layout | undefined): Band[];
  /** heights are nearly the same when the slabs are few: how much of the free height follows the size (0 to 1, default 1) */
  even?: number;
  facts(layer: LayerId, m: Manifest, size: DesignPoint | undefined, layersOf: (c: Pick<Check, "id" | "domain" | "entities">) => LayerId[]): Fact[];
  /** on a phone the three numbers stand side by side in columns; only for values that are all short */
  columns?: true;
  /** the short list on the overview: label, value, element */
  short(m: Manifest, size: DesignPoint | undefined): [string, string, string][];
  /** 3D: how far a cut may move from the axis (mm), how far apart the overview pulls the model, whether it carries an arm */
  stage: { cut: number; hero?: number | "auto"; arm: boolean; /** the overview shows it in one piece first, its problems glow through the shell, and a tap takes it apart */ whole?: true };
  /** said in the prompt bar when nobody can answer, and whether a phone keeps the bar just to say it. `always`: the server can neither
   *  answer for this kind nor build it, so its designs are read-only even while it runs. It does keep the comments on them, and `always` is what the
   *  comment box says about that */
  readOnly: { say: string; phone: boolean; always?: string };
  /** the recipe that makes one more of this kind, and the hint in the prompt bar for ordering it. Without them the bar offers any design at all, which is always possible */
  recipe?: string; order?: string;
  /** what one is called in the list of designs */
  called: string;
  /** said in the bottom strip when the manifest lists no steps of a pipeline */
  noSteps: string;
  /** which of a skin's shouts belong to it: `words` in skins/types.ts */
  shouts: "layer" | "robot" | "open";
}
export type Filed = { id: string; domain: string; group?: string };
