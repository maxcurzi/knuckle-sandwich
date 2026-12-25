/** The address bar holds the whole view: #/design/variant/view/at?sel=entity&vs=variant. Links can be sent and reloaded.
 *  `at` is a place inside a view (a symptom, a step); most views have none. */
import { useSyncExternalStore } from "react";

export interface Route { design?: string; variant?: string; view: string; at?: string; sel?: string; vs?: string }
const parse = (hash: string): Route => {
  const [path = "", query = ""] = hash.replace(/^#\/?/, "").split("?");
  const [design, variant, view, at] = path.split("/").map((s) => decodeURIComponent(s));
  const q = new URLSearchParams(query);
  return { design: design || undefined, variant: variant || undefined, view: view || "overview", at: at || undefined, sel: q.get("sel") ?? undefined, vs: q.get("vs") ?? undefined };
};
let current = parse(location.hash);
const subs = new Set<() => void>();
window.addEventListener("hashchange", () => { current = parse(location.hash); subs.forEach((f) => f()); });

export const getRoute = () => current;
export const subscribeRoute = (f: () => void) => { subs.add(f); return () => { subs.delete(f); }; };
export const useRoute = () => useSyncExternalStore(subscribeRoute, getRoute);

export function routeHref(patch: Partial<Route>): string {
  // another view starts at its beginning
  const r = { ...current, ...(patch.view && patch.view !== current.view ? { at: undefined } : null), ...patch };
  const q = new URLSearchParams();
  if (r.sel) q.set("sel", r.sel);
  if (r.vs) q.set("vs", r.vs);
  const qs = q.toString().replace(/%3A/g, ":");
  return `#/${[r.design ?? "", r.variant ?? "", r.view, ...(r.at ? [r.at] : [])].map(encodeURIComponent).join("/")}${qs ? `?${qs}` : ""}`;
}
/** Selection changes replace the history entry; moving between views and variants adds one. */
export function go(patch: Partial<Route>, replace = false) {
  const href = routeHref(patch);
  if (href === location.hash) return;
  if (replace) {
    history.replaceState(null, "", href);
    current = parse(href);
    subs.forEach((f) => f());
  } else location.hash = href;
}
