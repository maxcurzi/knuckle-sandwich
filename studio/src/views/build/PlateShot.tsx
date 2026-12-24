/** The slicer's picture of a plate, run through a photocopier: white paper falls away, the rest becomes ink in the skin's own colour. */
import { useEffect, useRef, useState } from "react";
import { calm, readToken, useLookKey } from "../../kit";

export function PlateShot({ src, label }: { src: string; label: string }) {
  const box = useRef<HTMLDivElement>(null), look = useLookKey(), [mask, setMask] = useState(""), [bad, setBad] = useState(false);
  useEffect(() => {
    let gone = false, url = "";
    const im = new Image(); im.onerror = () => setBad(true);
    im.onload = () => {
      const el = box.current; if (gone || !el) return;
      const w = Math.round(el.clientWidth * Math.min(2, devicePixelRatio || 1)), h = Math.round(w * 0.62), c = document.createElement("canvas"); c.width = w; c.height = h;
      const g = c.getContext("2d", { willReadFrequently: true })!, k = Math.max(w / im.width, h / im.height); g.fillStyle = "#fff"; g.fillRect(0, 0, w, h); g.drawImage(im, (w - im.width * k) / 2, (h - im.height * k) / 2, im.width * k, im.height * k);
      const d = g.getImageData(0, 0, w, h), p = d.data, lum = (t: number[]) => t[0] * 0.3 + t[1] * 0.59 + t[2] * 0.11, night = lum(readToken("var(--ink)")) > lum(readToken("var(--sheet)")), smooth = calm(), pitch = (3.4 * w) / el.clientWidth, a = Math.PI / 4, cs = Math.cos(a), sn = Math.sin(a), T = (2 * Math.PI) / pitch;
      for (let y = 0, i = 0; y < h; y++) for (let x = 0; x < w; x++, i += 4) {
        const l = (p[i] * 0.3 + p[i + 1] * 0.59 + p[i + 2] * 0.11) / 255, blank = p[i] > 249 && p[i + 1] > 249 && p[i + 2] > 249;
        // how much ink: dark on light paper, light on dark paper
        const ink = blank ? 0 : night ? Math.min(1, l * 0.95) : Math.min(1, (1 - l) * 1.35);
        const dot = 0.5 + 0.25 * (Math.cos((x * cs + y * sn) * T) + Math.cos((y * cs - x * sn) * T));
        p[i] = p[i + 1] = p[i + 2] = 0; p[i + 3] = 255 * (smooth || ink < 0.02 || ink > 0.97 ? ink : Math.max(0, Math.min(1, (ink - dot) * pitch * 0.9 + 0.5)));
      }
      g.putImageData(d, 0, 0);
      c.toBlob((b) => { if (b && !gone) { url = URL.createObjectURL(b); setMask(`url(${url})`); } });
    };
    im.src = src;
    return () => { gone = true; if (url) URL.revokeObjectURL(url); };
  }, [src, look]);
  if (bad) return null;
  return <div className="bu-shot" ref={box} role="img" aria-label={label}><i style={{ maskImage: mask || undefined, WebkitMaskImage: mask || undefined, visibility: mask ? undefined : "hidden" }} /></div>;
}
