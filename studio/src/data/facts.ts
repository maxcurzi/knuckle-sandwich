/** Three real numbers per layer: for its poster, its page head and its empty state. Whatever the pipeline did not say is simply left out. */
import type { Fact } from "./kinds/types";
import { KIND, layersOf, type LayerId } from "./layers";
import type { DesignPoint, Manifest } from "./types";

export type { Fact } from "./kinds/types";
export const layerFacts = (layer: LayerId, m: Manifest | undefined, size?: DesignPoint): Fact[] => (m ? KIND.facts(layer, m, size, layersOf).slice(0, 3) : []);
/** True for every design so far, and said on every screen. */
export const NOT_REAL_YET = "Worked out, not measured. Nothing has run on real hardware yet.";
