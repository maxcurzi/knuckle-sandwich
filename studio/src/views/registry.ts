/** Views plug in by existing: a folder studio/src/views/<name>/ with an index.tsx that default-exports defineView({...}). See studio/VIEWS.md. */
import { createElement } from "react";
import { GroupSlab } from "../data/group";
import { KIND, layerById, LAYERS, mendWith, PLACES, type LayerId } from "../data/layers";
import type { OpenView, ViewDef } from "./define";
export type { OpenView, ViewDef } from "./define";

const found = import.meta.glob<{ default?: ViewDef }>("./*/index.tsx", { eager: true });
export const VIEWS: ViewDef[] = [];
for (const [path, m] of Object.entries(found)) {
  const folder = path.split("/")[1];
  if (folder.startsWith("_")) continue;
  if (!m.default?.component) { console.warn(`views/${folder}/index.tsx has no default export made with defineView()`); continue; }
  VIEWS.push(m.default);
}
VIEWS.sort((a, b) => (a.order ?? 10) - (b.order ?? 10) || a.id.localeCompare(b.id));

/** The same view for one slab: its own address, and useGroup() knows where it stands. Made once, or React would start it anew at every drawing. */
const copies = new Map<string, OpenView>();
function onSlab(v: ViewDef, slab: LayerId): OpenView {
  const id = `${slab}.${v.id}`;
  let c = copies.get(id);
  if (!c) { const Page = () => createElement(GroupSlab.Provider, { value: slab }, createElement(v.component)); copies.set(id, (c = { ...v, id, layer: slab, component: Page })); }
  return c;
}
const ofKind = (v: ViewDef) => v.kind === "any" || (v.kind ?? "joint") === KIND.id;
/** Is there anything to show, and a slab to show it on? */
const fits = (v: ViewDef, slab?: LayerId) => ofKind(v) && (!v.when || !KIND.design || v.when(KIND.design, (slab && KIND.groupOf?.(slab)) ?? null));
const slabs = () => LAYERS.filter((l) => KIND.groupOf?.(l.id)).map((l) => l.id);

export const viewsOf = (layer: LayerId): OpenView[] => VIEWS.flatMap((v) => (v.layer === "groups" ? (KIND.groupOf?.(layer) && fits(v, layer) ? [onSlab(v, layer)] : []) : v.layer === layer && fits(v) ? [v as OpenView] : []));
/** By its address: "making", or "output.charts" for a view that stands on the slab of every group. */
export function viewById(id: string): OpenView | undefined {
  const dot = id.indexOf(".");
  if (dot > 0) { const slab = layerById(id.slice(0, dot))?.id, v = slab && KIND.groupOf?.(slab) && VIEWS.find((x) => x.layer === "groups" && x.id === id.slice(dot + 1)); return v && slab && fits(v, slab) ? onSlab(v, slab) : undefined; }
  const v = VIEWS.find((x) => x.id === id && x.layer !== "groups" && fits(x));
  return v && (v.layer == null || layerById(v.layer as LayerId)) ? (v as OpenView) : undefined;
}
/** The first group's slab that has this view. */
const firstOf = (v: ViewDef) => { const s = slabs().find((x) => fits(v, x)); return s ? `${s}.${v.id}` : "overview"; };
/** Views belong to one kind of design, slabs may be missing, the overview is always there. An address that leads nowhere in this design is led to the nearest page that exists. */
export function viewHere(view: string): string {
  // an open design has its slabs in its manifest: until that is here nobody knows whether the address is right
  if (KIND.id === "open" && !KIND.design) return view;
  const [head, rest] = view.split(".", 2), slab = layerById(head);
  if (slab) return rest && rest !== "all" && !viewById(view) ? slab.id : view;
  if (rest && rest !== "all") { const v = VIEWS.find((x) => x.id === rest && x.layer === "groups"); return v && ofKind(v) ? firstOf(v) : "overview"; }
  // a slab this design does not have, or a view that is not for it
  if (rest || PLACES.includes(head as LayerId)) return "overview";
  const v = VIEWS.find((x) => x.id === view);
  if (!v || viewById(view)) return view;
  return v.layer === "groups" ? (ofKind(v) ? firstOf(v) : "overview") : v.layer && layerById(v.layer) ? v.layer : "overview";
}
mendWith(viewHere);
