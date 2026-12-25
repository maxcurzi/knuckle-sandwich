/** Bench mode: the whole screen for one thing to do, in letters as big as the screen allows. Made for a phone that leans against the vice, a metre away,
 *  with hands that are full: two buttons, the screen stays awake, and it can read aloud. No tilt, no texture. Knows nothing about guides or wires. */
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { StatusMark } from "../pair/bits";
import "./bench.css";

export interface BenchPage {
  key: string;
  /** what kind of line this is: "Do 2 of 6" */
  say: string;
  /** one thought. Set as large as it fits, and read aloud */
  text: string;
  /** a number that matters more than the words, on top of them: "84.9 mm" */
  figure?: { value: string; unit?: string };
  tone?: "warn";
  /** small print below, for when somebody walks up to it */
  note?: ReactNode;
}
export interface BenchProps {
  /** where in the job we are: "Step 4 of 34" and its name */
  where: ReactNode; title: string;
  page: BenchPage;
  /** share of the whole job that is done, 0..1 */
  done: number;
  onNext: () => void; onBack: () => void; onClose: () => void;
  next: string; canBack: boolean;
  /** the picture: a 3D stage or a drawing that fills its box */
  children?: ReactNode;
}

/** The largest size at which the text fits its box, between two sizes. */
function Fit({ text, min, max }: { text: string; min: number; max: number }) {
  const box = useRef<HTMLDivElement>(null), p = useRef<HTMLParagraphElement>(null);
  useLayoutEffect(() => {
    const b = box.current!, el = p.current!;
    const fit = () => {
      let lo = min, hi = max;
      const ok = (s: number) => { el.style.fontSize = `${s}px`; return el.offsetHeight <= b.clientHeight && el.scrollWidth <= b.clientWidth + 1; };
      if (ok(hi)) return;
      while (hi - lo > 1) { const m = (lo + hi) / 2; if (ok(m)) lo = m; else hi = m; }
      ok(lo);
    };
    fit();
    const ro = new ResizeObserver(fit); ro.observe(b);
    let gone = false; void document.fonts?.ready.then(() => { if (!gone) fit(); });
    return () => { gone = true; ro.disconnect(); };
  }, [text, min, max]);
  return <div className="bm-fit" ref={box}><p ref={p}>{text}</p></div>;
}

type Lock = { release: () => Promise<void> };
export function Bench({ where, title, page, done, onNext, onBack, onClose, next, canBack, children }: BenchProps) {
  const root = useRef<HTMLDivElement>(null), go = useRef<HTMLButtonElement>(null), [awake, setAwake] = useState(false), [aloud, setAloud] = useState(false);
  const voice = typeof speechSynthesis !== "undefined";
  const leave = useCallback(() => { if (document.fullscreenElement) void document.exitFullscreen().catch(() => {}); onClose(); }, [onClose]);
  // the page behind is out of reach, the focus starts on the big button and goes back where it came from
  useEffect(() => {
    const app = document.getElementById("root"), from = document.activeElement as HTMLElement | null;
    if (app) app.inert = true;
    go.current?.focus({ preventScroll: true });
    if (matchMedia("(hover: none)").matches) void root.current?.requestFullscreen?.().catch(() => {});
    return () => { if (app) app.inert = false; from?.focus?.({ preventScroll: true }); };
  }, []);
  useEffect(() => {
    const wl = (navigator as unknown as { wakeLock?: { request: (t: string) => Promise<Lock> } }).wakeLock;
    let held: Lock | null = null, gone = false;
    const take = () => { if (document.visibilityState === "visible") wl?.request("screen").then((l) => { if (gone) void l.release(); else { held = l; setAwake(true); } }).catch(() => setAwake(false)); };
    take(); document.addEventListener("visibilitychange", take);
    return () => { gone = true; document.removeEventListener("visibilitychange", take); void held?.release().catch(() => {}); };
  }, []);
  const act = useRef({ onNext, onBack, leave }); act.current = { onNext, onBack, leave };
  useEffect(() => {
    const f = (e: KeyboardEvent) => { if (e.key === "ArrowRight") act.current.onNext(); else if (e.key === "ArrowLeft") act.current.onBack(); else if (e.key === "Escape") act.current.leave(); else return; e.preventDefault(); e.stopImmediatePropagation(); };
    window.addEventListener("keydown", f, true); return () => window.removeEventListener("keydown", f, true);
  }, []);
  useEffect(() => {
    if (!aloud || !voice) return;
    const u = new SpeechSynthesisUtterance([page.tone === "warn" ? "Careful." : "", page.figure ? `${page.figure.value} ${page.figure.unit ?? ""}.` : "", page.text].join(" ").replace(/\bmm\b/g, "millimetres"));
    u.lang = "en-GB"; u.rate = 0.95; speechSynthesis.cancel(); speechSynthesis.speak(u);
    return () => speechSynthesis.cancel();
  }, [aloud, voice, page.key]);
  // a swipe turns the page, as far as the thumb is concerned
  const at = useRef<[number, number] | null>(null);
  return createPortal(
    <div className="bm" ref={root} role="dialog" aria-modal="true" aria-label={`Bench mode: ${title}`} data-art={children ? "" : undefined} data-tone={page.tone}>
      <header className="bm-top">
        <div className="bm-bar" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(done * 100)} aria-label="Done so far"><i style={{ width: `${done * 100}%` }} /></div>
        <div className="bm-where"><b>{where}</b><span>{title}</span></div>
        {voice && <button className="k-btn" aria-pressed={aloud} onClick={() => setAloud((v) => !v)} title="Read every line aloud">{aloud ? "Aloud" : "Read aloud"}</button>}
        <button className="k-btn" onClick={leave} title={awake ? "The screen stays on while you are here" : undefined}>Leave</button>
      </header>
      {children && <div className="bm-art">{children}</div>}
      <main className="bm-main" aria-live="polite"
        onPointerDown={(e) => { at.current = e.pointerType === "touch" ? [e.clientX, e.clientY] : null; }}
        onPointerUp={(e) => { const a = at.current; at.current = null; if (!a) return; const dx = e.clientX - a[0]; if (Math.abs(dx) > 60 && Math.abs(dx) > 2 * Math.abs(e.clientY - a[1])) (dx < 0 ? onNext : onBack)(); }}>
        <p className="bm-say">{page.tone === "warn" ? <StatusMark status="warn" label={page.say} /> : page.say}</p>
        {page.figure && <p className="bm-fig">{page.figure.value}{page.figure.unit && <small> {page.figure.unit}</small>}</p>}
        <Fit text={page.text} min={24} max={page.figure ? 40 : 84} />
        {page.note && <div className="bm-note">{page.note}</div>}
      </main>
      <nav className="bm-nav"><button className="k-btn" onClick={onBack} disabled={!canBack}>Back</button><button className="k-btn solid" ref={go} onClick={onNext}>{next}</button></nav>
    </div>, document.body);
}

/** One instruction as pages of one thought each: whole sentences, put together while they stay short enough to be set large. */
export function thoughts(text: string, longest = 105): string[] {
  const out: string[] = [];
  for (const s of text.split(/(?<=[.!?])\s+(?=[A-Z0-9])/)) { const last = out.at(-1); if (last != null && last.length + s.length < longest) out[out.length - 1] = `${last} ${s}`; else out.push(s); }
  return out;
}
