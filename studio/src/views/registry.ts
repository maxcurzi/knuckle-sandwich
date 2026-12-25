/** Views plug in by existing: a folder studio/src/views/<name>/ with an index.tsx that default-exports defineView({...}). See studio/VIEWS.md. */
import { KIND, type LayerId } from "../data/layers";
import type { ViewDef } from "./define";
export type { ViewDef } from "./define";

const found = import.meta.glob<{ default?: ViewDef }>("./*/index.tsx", { eager: true });
export const VIEWS: ViewDef[] = [];
for (const [path, m] of Object.entries(found)) {
  const folder = path.split("/")[1];
  if (folder.startsWith("_")) continue;
  if (!m.default?.component) { console.warn(`views/${folder}/index.tsx has no default export made with defineView()`); continue; }
  VIEWS.push(m.default);
}
VIEWS.sort((a, b) => (a.order ?? 10) - (b.order ?? 10) || a.id.localeCompare(b.id));
const fits = (v: ViewDef) => v.kind === "any" || (v.kind ?? "joint") === KIND.id;
export const viewsOf = (layer: LayerId) => VIEWS.filter((v) => v.layer === layer && fits(v));
export const viewById = (id: string) => VIEWS.find((v) => v.id === id && fits(v));
/** Views belong to one kind of design, layers and the overview to all. An address that names a view of another kind leads to its layer. */
export const viewHere = (view: string): string => { const v = VIEWS.find((x) => x.id === view); return !v || fits(v) ? view : v.layer ?? "overview"; };
