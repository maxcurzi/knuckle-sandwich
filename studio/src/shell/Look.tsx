/** How loud, how dark, whose handwriting. Every choice is instant and stays in this browser. */
import { useEffect, useRef, useState } from "react";
import { SKINS } from "../skins/registry";
import { setQuiet, setSkin, setTheme, useLook } from "../skins/look";

export function LookSwitch() {
  const { skin, theme, quiet } = useLook();
  return (
    <div className="look">
      <div className="look-skins" role="radiogroup" aria-label="Skin"
        onKeyDown={(e) => { const i = SKINS.findIndex((s) => s.id === skin.id), n = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0; if (!n) return; const box = e.currentTarget; e.preventDefault(); e.stopPropagation(); setSkin(SKINS[(i + n + SKINS.length) % SKINS.length].id); requestAnimationFrame(() => box.querySelector<HTMLElement>('[aria-checked="true"]')?.focus()); }}>
        {SKINS.map((s) => {
          const c = s.color[theme], f = s.lettering.brand;
          return (
            <button key={s.id} role="radio" aria-checked={s.id === skin.id} tabIndex={s.id === skin.id ? 0 : -1} onClick={() => setSkin(s.id)} style={{ background: c["--ground"], color: c["--on-ground"] }}>
              <span className="look-chip" style={{ background: c["--shard"], color: c["--on-shard"], fontStyle: f.italic ? "italic" : "normal" }}>{s.name}</span>
              <span className="look-bars" aria-hidden="true">{["--sheet", "--pink", "--ink"].map((k) => <i key={k} style={{ background: c[k as `--${string}`] }} />)}</span>
              <small>{s.blurb}</small>
            </button>
          );
        })}
      </div>
      <div className="look-more">
        <button role="switch" aria-checked={theme === "dark"} onClick={() => setTheme(theme === "dark" ? "light" : "dark")}><i aria-hidden="true" />Dark</button>
        <button role="switch" aria-checked={quiet} onClick={() => setQuiet(!quiet)}><i aria-hidden="true" />Quiet<small>calm colours, no texture or movement</small></button>
      </div>
    </div>
  );
}
export function LookButton() {
  const [open, setOpen] = useState(false), box = useRef<HTMLDivElement>(null), name = useLook((s) => s.skin.name);
  useEffect(() => {
    if (!open) return;
    const off = (e: Event) => { if (e instanceof KeyboardEvent ? e.key === "Escape" : !box.current?.contains(e.target as Node)) { setOpen(false); if (e instanceof KeyboardEvent) { e.stopPropagation(); box.current?.querySelector("button")?.focus(); } } };
    document.addEventListener("pointerdown", off); document.addEventListener("keydown", off, true);
    return () => { document.removeEventListener("pointerdown", off); document.removeEventListener("keydown", off, true); };
  }, [open]);
  return (
    <div className="look-box" ref={box}>
      <button className="foot-btn" aria-expanded={open} aria-haspopup="true" onClick={() => setOpen(!open)} title={`Skin: ${name}`}>Look</button>
      {open && <div className="look-pop"><LookSwitch /></div>}
    </div>
  );
}
