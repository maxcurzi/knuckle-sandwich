/** Which skin, theme and volume this viewer chose. Kept in the browser, applied to <html>, readable from anywhere without a re-mount. */
import { create } from "zustand";
import { SKINS, skinById, tokenSheet } from "./registry";
import type { InkLook, Skin } from "./types";
import { makeTextures } from "./engine/textures";

export type Theme = "light" | "dark";
interface Look { skin: Skin; theme: Theme; quiet: boolean }
const store = { get(k: string) { try { return localStorage.getItem(k); } catch { return null; } }, set(k: string, v: string | null) { try { if (v == null) localStorage.removeItem(k); else localStorage.setItem(k, v); } catch { /* private window */ } } };
const system = matchMedia("(prefers-color-scheme: dark)");
const sys = (): Theme => (system.matches ? "dark" : "light");
const chosen = (): Theme | null => { const t = document.documentElement.dataset.theme; return t === "dark" || t === "light" ? t : null; };

export const useLook = create<Look>(() => ({ skin: skinById(document.documentElement.dataset.skin ?? "") ?? SKINS[0], theme: chosen() ?? sys(), quiet: "quiet" in document.documentElement.dataset }));
const get = useLook.getState;

function apply(p: Partial<Look>) {
  const next = { ...get(), ...p }, h = document.documentElement.dataset;
  h.skin = next.skin.id;
  if (next.quiet) h.quiet = ""; else delete h.quiet;
  makeTextures(next.skin);
  useLook.setState(p);
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", getComputedStyle(document.documentElement).getPropertyValue("--ground").trim());
}
export function setSkin(id: string) { const s = skinById(id); if (!s) return; store.set("ks-skin", s.id === SKINS[0].id ? null : s.id); apply({ skin: s }); }
export function setQuiet(on: boolean) { store.set("ks-quiet", on ? "1" : null); apply({ quiet: on }); }
export function setTheme(t: Theme) {
  const keep = t === sys() ? null : t;
  if (keep) document.documentElement.dataset.theme = keep; else delete document.documentElement.dataset.theme;
  store.set("ks-theme", keep); apply({ theme: t });
}
export function bootLook() {
  const el = document.createElement("style"); el.id = "skin-tokens"; el.textContent = tokenSheet();
  document.head.prepend(el);
  apply({});
  system.addEventListener("change", () => { if (!chosen()) apply({ theme: sys() }); });
}
export const inkOf = (l: Look): InkLook => l.skin.ink[l.theme];
export const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
/** No theatre: either the viewer asked the system for less motion, or the studio for quiet. */
export const calm = () => reduced() || get().quiet;

/** Changes whenever the colours on screen change. Only good for one thing: as a dependency of an effect that reads tokens for a canvas or a shader. */
export const useLookKey = () => useLook((s) => `${s.skin.order}${s.theme}${s.quiet}`);
/** A colour token as the screen shows it, 0..1 per channel (display values), whatever way it is written. */
export function readToken(value: string): [number, number, number] {
  const probe = document.createElement("i"), c = document.createElement("canvas"); probe.style.color = value; document.body.append(probe);
  const g = c.getContext("2d", { willReadFrequently: true })!; c.width = c.height = 1; g.fillStyle = getComputedStyle(probe).color; probe.remove(); g.fillRect(0, 0, 1, 1);
  const d = g.getImageData(0, 0, 1, 1).data; return [d[0] / 255, d[1] / 255, d[2] / 255];
}
