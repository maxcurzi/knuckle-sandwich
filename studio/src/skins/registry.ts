/** Skins plug in by existing: skins/<name>/skin.ts with a default export made by defineSkin(). A skin.css next to it is picked up as well. */
import type { Skin, Vars } from "./types";

const found = import.meta.glob<{ default?: Skin }>("./*/skin.ts", { eager: true });
import.meta.glob("./*/skin.css", { eager: true });
export const SKINS: Skin[] = Object.values(found).flatMap((m) => (m.default ? [m.default] : [])).sort((a, b) => a.order - b.order);
export const skinById = (id: string) => SKINS.find((s) => s.id === id);

const css = (v: Vars | undefined) => Object.entries(v ?? {}).map(([k, x]) => `${k}:${x}`).join(";");
/** All tokens of all skins as one style sheet: light, dark by system, dark by choice, and the quiet versions. */
export function tokenSheet(): string {
  const out: string[] = [];
  for (const s of SKINS) {
    const me = `:root[data-skin="${s.id}"]`, q = `${me}[data-quiet]`;
    out.push(`${me}{color-scheme:light;${css(s.vars)};${css(s.color.light)}}`);
    out.push(`@media (prefers-color-scheme:dark){${me}:not([data-theme="light"]){color-scheme:dark;${css(s.color.dark)}}}`);
    out.push(`${me}[data-theme="dark"]{color-scheme:dark;${css(s.color.dark)}}`);
    if (!s.quiet) continue;
    out.push(`${q}{${css(s.quiet.vars)};${css(s.quiet.light)}}`);
    out.push(`@media (prefers-color-scheme:dark){${q}:not([data-theme="light"]){${css(s.quiet.dark)}}}`);
    out.push(`${q}[data-theme="dark"]{${css(s.quiet.dark)}}`);
  }
  return out.join("\n");
}
