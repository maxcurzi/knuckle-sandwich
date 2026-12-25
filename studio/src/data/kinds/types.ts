/** What a design is: one joint, or a whole robot. The seven slabs, the skins, the moves and the addresses are the same for every kind. What a slab is
 *  called, which parts lie in it and which three numbers it shows is in the file of the kind. What else a new kind needs is listed in studio/VIEWS.md. */
import type { Stuff } from "../../stage/materials";
import type { Check, DesignPoint, Entity, Layout, Manifest } from "../types";

export type KindId = "joint" | "robot";
/** The seven slabs from top to bottom. The names come from the first kind, the joint; for another kind they are only places in the stack. */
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
export interface Fact { v: string; unit: string; label: string; id?: string }
/** How tall a slab is, and what its caption says about it: millimetres for a joint, grams for a robot. */
export interface Band { layer: LayerId; mm: number | null; z0: number; z1: number; /** size on the slab, when it is not a thickness */ size?: number; unit?: string }
export interface Kind {
  id: KindId;
  /** "the joint", "the robot" */
  noun: string;
  layers: Layer[];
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
  /** the hint in the prompt bar for ordering a new one; without it the bar has no button for that */
  order?: string;
  /** said in the bottom strip when the manifest lists no steps of a pipeline */
  noSteps: string;
  /** which of a skin's shouts belong to it: `words` in skins/types.ts */
  shouts: "layer" | "robot";
}
export type Filed = Pick<Entity, "id" | "domain"> | Pick<Check, "id" | "domain">;
