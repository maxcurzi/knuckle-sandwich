/** What a view is. Kept apart from the registry so that views can import it without going round in a circle. */
import type { ComponentType } from "react";
import type { KindId, LayerId } from "../data/layers";
import type { Group, Manifest } from "../data/types";

export interface ViewDef {
  /** address and key, e.g. "electronics"; use the folder name */
  id: string;
  /** what the tab says: one or two plain words */
  title: string;
  /** the slab of the sandwich this view opens from; null for the overview only. "groups" is for open designs: the view stands on the slab of every group and
   *  asks useGroup() which one it is on */
  layer: LayerId | "groups" | null;
  /** the kind of design it is for: a joint (default), a robot, an open design, or all of them */
  kind?: KindId | "any";
  /** tabs of one layer are sorted by this, lowest first (default 10) */
  order?: number;
  /** artefacts the view cannot do without; the shell says "not built yet" instead of opening an empty view */
  needs?: string[];
  /** false: no tab, because this design (or this group of it) has nothing to show there. `group` is null for a view that is not on a group's slab */
  when?: (m: Manifest, group: Group | null) => boolean;
  /** a plain component, or React.lazy(() => import("./View")) for anything heavy */
  component: ComponentType;
  /** views without a layer: one sentence under the big title. Without it there is no page head */
  lead?: string;
  /** true: the view gets the whole area and scrolls by itself (3D, canvas). Default: a padded, scrolling page */
  fill?: boolean;
}
/** A view as the shell opens it: one with layer "groups" is there once for every group, under the address "<slab>.<id>". */
export type OpenView = Omit<ViewDef, "layer"> & { layer: LayerId | null };
export const defineView = (v: ViewDef) => v;
