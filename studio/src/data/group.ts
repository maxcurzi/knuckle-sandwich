/** The group of an open design that the page on screen is about. The registry wraps a view with layer "groups" once for every slab and says here which one it is. */
import { createContext, useContext, useMemo } from "react";
import { KIND, layerById, layerOf, LAYERS, layersOf, type Layer, type LayerId } from "./layers";
import { useDesign } from "./store";
import { sortChecks, type Block, type Check, type Entity, type Group, type Link, type Manifest, type Part } from "./types";

export const GroupSlab = createContext<LayerId | null>(null);
export interface GroupHere extends Group {
  /** the slab it lies on */
  layer: Layer;
  /** is this about the group? Takes an id ("part:frame", "num:torque_nm"), or a check, a part, an entity, a block. A check counts when it is filed here or names a part of the group */
  has(x: string | { id: string; domain?: string; group?: string; entities?: string[] }): boolean;
  /** what fails or is unknown first */
  checks: Check[];
  parts: Part[];
  blocks: Block[];
  /** links with at least one end in this group */
  links: Link[];
  /** the numbers, choices and assumptions of the group */
  numbers: Entity[];
}
function groupHere(m: Manifest, slab: LayerId): GroupHere | null {
  const layer = layerById(slab), g = KIND.groupOf?.(slab);
  if (!layer || !g) return null;
  const entity = new Map(m.entities.map((e) => [e.id, e])), check = new Map(m.checks.map((c) => [c.id, c]));
  const has: GroupHere["has"] = (x) => {
    const t = typeof x === "string" ? check.get(x) ?? entity.get(x) ?? { id: x } : x, c = check.get(t.id);
    if (c) return layersOf(c).includes(slab);
    return layerOf({ id: t.id, domain: t.domain ?? "", group: t.group }) === slab;
  };
  const blocks = m.blocks.filter(has), ends = new Set([`group:${g.key}`, ...blocks.map((b) => b.id)]);
  return { ...g, layer, has, checks: sortChecks(m.checks.filter(has)), parts: m.parts.filter(has), blocks, links: m.links.filter((l) => ends.has(l.a) || ends.has(l.b)), numbers: m.entities.filter((e) => /^(num|param|assume):/.test(e.id) && has(e)) };
}
/** The group on screen, or null on a page that is about the whole design (Build, the overview, a tool) and for a joint or a robot. */
export function useGroup(): GroupHere | null {
  const slab = useContext(GroupSlab), { manifest } = useDesign();
  return useMemo(() => (slab && manifest ? groupHere(manifest, slab) : null), [slab, manifest]);
}
/** The address of a page that stands on every group's slab: go({ view: viewAt("charts", "drive") }). Without a group the shell opens the first one that has it. */
export const viewAt = (id: string, group?: string): string => { const l = group ? LAYERS.find((x) => x.group === group) : undefined; return l ? `${l.id}.${id}` : id; };
