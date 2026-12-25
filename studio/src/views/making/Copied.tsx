/** A picture of a plate or a sheet, whole and in its own proportions, printed in the skin's ink: white paper falls away, the rest becomes dots. */
import { useEffect, useRef, useState } from "react";
import { calm, readToken, useLookKey } from "../../kit";

export function Copied({ src, label }: { src: string; label: string }) {
  const box = useRef<HTMLDivElement>(null), look = useLookKey(), [got, set] = useState<{ mask: string; ratio: number } | null>(null), [bad, setBad] = useState(false);
  useEffect(() => {
    let gone = false, url = ""; const im = new Image(); im.onerror = () => setBad(true);
    im.onload = () => {
      const el = box.current; if (gone || !el || !im.width) return;
      const css = Math.max(120, el.clientWidth - 20), w = Math.round(css * Math.min(2, devicePixelRatio || 1)), h = Math.round((w * im.height) / im.width), c = document.createElement("canvas"); c.width = w; c.height = h;
      const g = c.getContext("2d", { willReadFrequently: true })!; g.fillStyle = "#fff"; g.fillRect(0, 0, w, h); g.drawImage(im, 0, 0, w, h);
      const d = g.getImageData(0, 0, w, h), p = d.data, lum = (t: number[]) => t[0] * 0.3 + t[1] * 0.59 + t[2] * 0.11, night = lum(readToken("var(--ink)")) > lum(readToken("var(--sheet)")), T = (2 * Math.PI * css) / (3.4 * w), k = (3.4 * w) / css, flat = calm();
      for (let y = 0, i = 0; y < h; y++) for (let x = 0; x < w; x++, i += 4) {
        const l = (p[i] * 0.3 + p[i + 1] * 0.59 + p[i + 2] * 0.11) / 255, ink = l > 0.975 ? 0 : night && l > 0.3 && l < 0.9 ? l * 0.9 : Math.min(1, (1 - l) * 1.3), a = Math.SQRT1_2, dot = 0.5 + 0.25 * (Math.cos((x + y) * a * T) + Math.cos((y - x) * a * T));
        p[i] = p[i + 1] = p[i + 2] = 0; p[i + 3] = 255 * (flat || ink < 0.02 || ink > 0.8 ? ink : Math.max(0, Math.min(1, (ink - dot) * k * 0.9 + 0.5)));
      }
      g.putImageData(d, 0, 0); c.toBlob((b) => { if (b && !gone) { url = URL.createObjectURL(b); set({ mask: `url(${url})`, ratio: im.width / im.height }); } });
    };
    im.src = src; return () => { gone = true; if (url) URL.revokeObjectURL(url); };
  }, [src, look]);
  return bad ? null : <div className="mk-pic" ref={box} role="img" aria-label={label}><i style={got ? { aspectRatio: String(got.ratio), maskImage: got.mask, WebkitMaskImage: got.mask } : { aspectRatio: "1.4", visibility: "hidden" }} /></div>;
}
