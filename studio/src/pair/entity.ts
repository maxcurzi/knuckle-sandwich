/** Everything about one element a person can point at: its value, its checks, its talk, and what it leans on. */
import { useCallback, useMemo } from "react";
import { getRoute, go, useRoute } from "../data/route";
import { NO_ANCHOR, useDesign, useStore, useThreads } from "../data/store";
import { STATUS_ORDER } from "../data/types";
import type { Anchor, Check, Entity, Lock, Manifest, Status, Thread } from "../data/types";
import { KIND, layerOf, type LayerId } from "../data/layers";

export interface EntityIndex {
  byId: Map<string, Entity>;
  /** entity id -> ids that depend on it directly */
  down: Map<string, string[]>;
  /** entity id -> checks that are about it */
  checks: Map<string, Check[]>;
  checkById: Map<string, Check>;
}
const cache = new WeakMap<Manifest, EntityIndex>();
export function entityIndex(m: Manifest): EntityIndex {
  const hit = cache.get(m);
  if (hit) return hit;
  const byId = new Map(m.entities.map((e) => [e.id, e]));
  const down = new Map<string, string[]>(), checks = new Map<string, Check[]>(), checkById = new Map(m.checks.map((c) => [c.id, c]));
  const push = <T,>(map: Map<string, T[]>, k: string, v: T) => { const a = map.get(k); if (!a) map.set(k, [v]); else if (!a.includes(v)) a.push(v); };
  for (const e of m.entities) for (const d of e.depends_on) if (d !== e.id) push(down, d, e.id);
  for (const c of m.checks) {
    // a check may be missing from entities.json; it still belongs in the knock-on walk
    if (!byId.has(c.id)) byId.set(c.id, { id: c.id, title: c.title, domain: c.domain, value: c.value, unit: c.unit, note: c.method, confidence: c.confidence, source: c.evidence, depends_on: c.entities });
    for (const id of c.entities) { push(checks, id, c); push(down, id, c.id); }
  }
  const idx = { byId, down, checks, checkById };
  cache.set(m, idx);
  return idx;
}

/** Breadth-first walk. Returns id -> number of steps from the start; the start itself is not in the map. */
export function walk(idx: EntityIndex, from: string, dir: "up" | "down", limit = Infinity): Map<string, number> {
  const seen = new Map<string, number>([[from, 0]]);
  let front = [from], depth = 0;
  while (front.length && depth < limit) {
    depth++;
    const next: string[] = [];
    for (const id of front)
      for (const n of (dir === "down" ? idx.down.get(id) : idx.byId.get(id)?.depends_on) ?? [])
        if (!seen.has(n) && idx.byId.has(n)) { seen.set(n, depth); next.push(n); }
    front = next;
  }
  seen.delete(from);
  return seen;
}

const WORD: Record<string, string> = { req: "Requirement", param: "Parameter", part: "Part", module: "Board", net: "Net", wire: "Wire", pin: "Pin", block: "Block", signal: "Signal", plot: "Plot", check: "Check", step: "Step", file: "File", design: "Design" };
export const kindOf = (id: string) => WORD[id.split(":")[0]] ?? "Element";
export const nameOf = (id: string) => { const s = id.slice(id.indexOf(":") + 1).replace(/[._]/g, " "); return s.charAt(0).toUpperCase() + s.slice(1); };
export const worst = (cs: { status: Status }[]): Status | null => cs.reduce<Status | null>((a, c) => (a == null || STATUS_ORDER[c.status] < STATUS_ORDER[a] ? c.status : a), null);

export interface UseEntity {
  id: string; title: string; kind: string; layer: LayerId | null;
  /** undefined when the pipeline has not described this id (the element still works: it can be selected and commented) */
  entity: Entity | undefined;
  check: Check | undefined; checks: Check[]; status: Status | null;
  threads: Thread[]; open: number;
  lock: Lock | undefined;
  selected: boolean; hovered: boolean;
  /** steps away from the selected element, while the knock-on view is open */
  affected: number | undefined;
  select: (anchor?: Partial<Anchor>) => void; hover: (on: boolean) => void;
  dependsOn: string[]; usedBy: string[];
}

/** Point at an element (or at nothing, with undefined). Opens the talk panel. */
export function select(id: string | undefined, anchor?: Partial<Anchor>) {
  const { panel } = useStore.getState();
  useStore.setState({ anchor: { ...NO_ANCHOR, ...anchor }, panel: id ? (panel === "knock" ? "knock" : "talk") : null });
  go({ sel: id }, true);
}
export function hoverEntity(id: string | null) { if (useStore.getState().hover !== id) useStore.setState({ hover: id }); }
export const useSelected = () => useRoute().sel ?? null;
export const useHovered = () => useStore((s) => s.hover);

const EMPTY = new Map<string, number>();
const NONE: never[] = [];
/** ids that move when the selected element moves (only while the knock-on panel is open, or always with force) */
export function useKnockOn(force = false): Map<string, number> {
  const { manifest } = useDesign();
  const sel = useSelected();
  const on = useStore((s) => s.panel === "knock") || force;
  return useMemo(() => (manifest && sel && on ? knockOf(manifest, sel) : EMPTY), [manifest, sel, on]);
}
let lastKnock: { m: Manifest; id: string; map: Map<string, number> } | null = null;
function knockOf(m: Manifest, id: string) {
  if (lastKnock?.m !== m || lastKnock.id !== id) lastKnock = { m, id, map: walk(entityIndex(m), id, "down") };
  return lastKnock.map;
}

export function useEntity(id: string): UseEntity {
  const { manifest, design } = useDesign();
  const locks = useStore((s) => s.locks[design]);
  const threads = useThreads();
  const sel = useSelected();
  const hovered = useStore((s) => s.hover === id);
  const knock = useKnockOn();
  const idx = manifest ? entityIndex(manifest) : null;
  const entity = idx?.byId.get(id);
  const check = idx?.checkById.get(id);
  const checks = idx?.checks.get(id) ?? NONE;
  const mine = useMemo(() => threads.filter((t) => t.entity === id), [threads, id]);
  const doSelect = useCallback((a?: Partial<Anchor>) => select(id, a), [id]);
  const doHover = useCallback((on: boolean) => { if (on) hoverEntity(id); else if (useStore.getState().hover === id) hoverEntity(null); }, [id]);
  return {
    id, entity, title: entity?.title || check?.title || (id.startsWith("design:") ? `The whole ${KIND.noun}` : nameOf(id)), kind: kindOf(id), layer: entity || check ? layerOf((entity ?? check)!) : null,
    check, checks, status: check ? check.status : worst(checks), threads: mine, open: mine.filter((t) => t.status !== "resolved").length,
    lock: (locks ?? manifest?.intent.locks)?.find((l) => l.target === id), selected: sel === id, hovered, affected: knock.get(id),
    select: doSelect, hover: doHover, dependsOn: entity?.depends_on ?? NONE, usedBy: idx?.down.get(id) ?? NONE,
  };
}
export const isSelected = (id: string) => getRoute().sel === id;
