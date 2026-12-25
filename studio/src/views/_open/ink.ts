/** Words in a drawing: how wide they are, and where a line ends. Measured with the fonts of the page, so a drawing knows its size before it is drawn. */
import { useEffect, useState } from "react";
import { useLookKey } from "../../kit";

const known = new Map<string, number>();
let box: HTMLElement | null = null;
function measure(cls: string, words: string[]) {
  const miss = [...new Set(words)].filter((w) => !known.has(`${cls}|${w}`)); if (!miss.length) return;
  if (!box) { box = document.createElement("div"); box.setAttribute("aria-hidden", "true"); box.style.cssText = "position:absolute;left:-9999px;top:0;visibility:hidden;white-space:pre;contain:layout style"; document.body.append(box); }
  const spans = miss.map((w) => { const s = document.createElement("span"); s.className = cls; s.style.display = "inline-block"; s.textContent = w; return s; });
  box.replaceChildren(...spans); spans.forEach((s, i) => known.set(`${cls}|${miss[i]}`, s.getBoundingClientRect().width)); box.replaceChildren();
}
export const width = (cls: string, text: string) => { measure(cls, [text]); return known.get(`${cls}|${text}`)!; };
/** The text in lines no wider than `max`; what does not fit into `most` lines ends in dots. */
export function lines(cls: string, text: string, max: number, most = 9): string[] {
  const words = text.trim().split(/\s+/).filter(Boolean); if (!words.length) return [];
  measure(cls, words); const gap = width(cls, "n n") - 2 * width(cls, "n"), out: string[] = []; let at = 0;
  for (let w of words) {
    let l = width(cls, w);
    if (out.length && at + gap + l <= max) { out[out.length - 1] += ` ${w}`; at += gap + l; continue; }
    // one word that is wider than the box: cut it
    while (l > max && w.length > 4) { const n = Math.max(3, Math.floor((w.length * max) / l) - 1); out.push(`${w.slice(0, n)}-`); w = w.slice(n); l = width(cls, w); }
    out.push(w); at = l;
  }
  if (out.length <= most) return out;
  let last = out[most - 1]; while (last.length > 3 && width(cls, `${last}…`) > max) last = last.slice(0, -1).trimEnd();
  return [...out.slice(0, most - 1), `${last}…`];
}
/** Changes when the fonts have arrived or the skin has changed: whatever was measured before is wrong now. */
export function useInk(): string {
  const look = useLookKey(), [ready, set] = useState(document.fonts?.status === "loaded" ? 1 : 0);
  useEffect(() => { let gone = false; void document.fonts?.ready.then(() => { if (!gone) { known.clear(); set((n) => n + 1); } }); return () => { gone = true; }; }, [look]);
  return `${look}.${ready}`;
}
