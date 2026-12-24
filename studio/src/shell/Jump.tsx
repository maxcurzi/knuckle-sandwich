/** A long page with a table of contents that stays in sight. Give each section an id; the one you are reading is marked. */
import { useEffect, useRef, useState } from "react";
import { calm } from "../skins/look";

export function Jump({ items }: { items: [id: string, label: string][] }) {
  const nav = useRef<HTMLElement>(null), [at, setAt] = useState(""), key = items.map((i) => i[0]).join();
  useEffect(() => {
    const box = nav.current?.closest(".view"); if (!box) return;
    let raf = 0;
    const look = () => { raf = 0; const top = box.getBoundingClientRect().top + 130; let now = ""; for (const [id] of items) { const e = document.getElementById(id); if (e && e.getBoundingClientRect().top < top) now = id; } setAt(now); };
    const on = () => { raf ||= requestAnimationFrame(look); };
    look(); box.addEventListener("scroll", on, { passive: true }); return () => { box.removeEventListener("scroll", on); cancelAnimationFrame(raf); };
  }, [key]);
  // on a phone the row scrolls: keep the marked one in it
  useEffect(() => { const n = nav.current, b = n?.querySelector<HTMLElement>("[aria-current]"); if (n && b) n.scrollLeft = b.offsetLeft - 60; }, [at]);
  return <nav className="jump" ref={nav} aria-label="On this page">{items.map(([id, label]) => <button key={id} aria-current={at === id || undefined} onClick={() => document.getElementById(id)?.scrollIntoView({ behavior: calm() ? "auto" : "smooth", block: "start" })}>{label}</button>)}</nav>;
}
