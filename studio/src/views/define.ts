/** What a view is. Kept apart from the registry so that views can import it without going round in a circle. */
import type { ComponentType } from "react";
import type { KindId, LayerId } from "../data/layers";

export interface ViewDef {
  /** address and key, e.g. "electronics"; use the folder name */
  id: string;
  /** what the tab says: one or two plain words */
  title: string;
  /** the slab of the sandwich this view opens from; null for the overview only */
  layer: LayerId | null;
  /** the kind of design it is for: a joint (default), a robot, or both */
  kind?: KindId | "any";
  /** tabs of one layer are sorted by this, lowest first (default 10) */
  order?: number;
  /** artefacts the view cannot do without; the shell says "not built yet" instead of opening an empty view */
  needs?: string[];
  /** a plain component, or React.lazy(() => import("./View")) for anything heavy */
  component: ComponentType;
  /** views without a layer: one sentence under the big title. Without it there is no page head */
  lead?: string;
  /** true: the view gets the whole area and scrolls by itself (3D, canvas). Default: a padded, scrolling page */
  fill?: boolean;
}
export const defineView = (v: ViewDef) => v;
