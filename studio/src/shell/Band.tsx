/** The band across the top: may this thing be built, yes or no, and which version are we looking at. */
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { clock, plural, withUnit } from "../data/format";
import { release } from "../data/metrics";
import { go } from "../data/route";
import { calledOf } from "../data/layers";
import { useDesign, useStore, useTalk } from "../data/store";
import type { DesignInfo, VariantInfo } from "../data/types";
import { limitText, StatusIcon } from "../pair/bits";
import { calm } from "../skins/look";
import { usePaper } from "../skins/Plate";

export function verdict(m: ReturnType<typeof release>) {
  const { fails, unknowns, over, warns, broken, ok, total, passed } = m;
  if (fails.length || broken.length) return { tone: "fail" as const, word: "Don't build yet", why: fails.length
    ? <><b>{plural(fails.length, "check")} {fails.length === 1 ? "fails" : "fail"}.</b> {fails[0].title}: {withUnit(fails[0].value, fails[0].unit)}, {limitText(fails[0])}</>
    : <><b>{plural(broken.length, "step")} did not finish:</b> {broken.map((b) => b.name).join(", ")}</> };
  // the pipeline may release a design with open questions, or with a number past its own limit that it only warns about; the band still says so
  const open = unknowns.length === 1 ? "one thing is still unknown" : `${unknowns.length} things are still unknown`, past = over.length === 1 ? "one number is over its own limit" : `${over.length} numbers are over their own limit`;
  if (over.length) return { tone: "warn" as const, word: unknowns.length ? "Measure first" : "Mind the limits", why: <><b>Nothing fails, but {past}{unknowns.length > 0 && <> and {open}</>}.</b> {over.map((c) => `${c.title}: ${withUnit(c.value, c.unit)}, ${limitText(c)}`).join(". ")}</> };
  if (unknowns.length) return { tone: "warn" as const, word: "Measure first", why: <><b>Nothing fails, but {open}.</b> {unknowns.map((c) => c.title).join(", ")}</> };
  if (!total) return { tone: "warn" as const, word: "Not checked", why: <>The pipeline has not recorded a single check for this version</> };
  if (!ok) return { tone: "warn" as const, word: "Not released", why: <><b>No check fails,</b> but the pipeline has not released this version</> };
  return { tone: "pass" as const, word: "Good to build", why: <><b>{warns.length ? `${passed} of ${plural(total, "check")} pass and nothing is over its limit.` : `All ${plural(total, "check")} pass.`}</b>{warns.length > 0 && ` ${plural(warns.length, "warning")} to read before you build.`}</> };
}

/** A verdict that no longer holds is not faded out: it is cut in two and falls off the page. */
function useFall(tone: string, about: string) {
  const ref = useRef<HTMLDivElement>(null), old = useRef<{ tone: string; about: string; copy: HTMLElement } | null>(null);
  useLayoutEffect(() => {
    const el = ref.current; if (!el || !tone) return; // still loading: remember what stood here before
    const was = old.current;
    if (was && was.about === about && was.tone !== tone && !["idle", ""].includes(was.tone) && tone !== "idle" && !calm() && document.visibilityState === "visible") {
      const r = el.getBoundingClientRect();
      [["polygon(-10% -40%,56% -40%,44% 160%,-10% 160%)", -90, -16], ["polygon(56% -40%,110% -40%,110% 160%,44% 160%)", 130, 20]].forEach(([clip, x, turn]) => {
        const half = was.copy.cloneNode(true) as HTMLElement;
        half.setAttribute("aria-hidden", "true"); half.classList.add("falling"); half.style.cssText = `left:${r.left}px;top:${r.top}px;width:${r.width}px;height:${r.height}px;clip-path:${clip}`;
        document.body.append(half);
        half.animate([{ transform: "none" }, { transform: `translate(${Math.sign(x as number) * 12}px,5px) rotate(${Math.sign(turn as number)}deg)`, offset: 0.2, easing: "cubic-bezier(.5,0,.9,.5)" }, { transform: `translate(${x}px,${innerHeight}px) rotate(${turn}deg)` }], { duration: 640, fill: "forwards" }).finished.finally(() => half.remove());
      });
      el.animate([{ transform: "translateX(104%) skewX(-18deg)" }, { transform: "translateX(104%) skewX(-18deg)", offset: 0.22, easing: "cubic-bezier(.1,.9,.2,1)" }, { transform: "none" }], { duration: 460 });
    }
    old.current = { tone, about, copy: el.cloneNode(true) as HTMLElement };
  });
  return ref;
}

export function StatusBlock() {
  const { manifest, error, info, variant, design } = useDesign();
  const n = manifest ? release(manifest) : null, v = n ? verdict(n) : null;
  const making = !manifest && (info?.draft || variant?.status === "building" || variant?.built === false), tone = making ? "idle" : v?.tone ?? "idle";
  const fall = useFall(manifest ? tone : "", design), paper = usePaper<HTMLSpanElement>("blade", 3);
  const word = making ? "In the making" : v?.word ?? (error ? "No data" : "Loading"), why = making ? "Nothing has been checked yet" : v?.why ?? error;
  return (
    <div className={`verdict tone-${tone}`} ref={fall}>
      <span className="verdict-paper pp" ref={paper} aria-hidden="true" />
      <button className="verdict-go" disabled={!v} onClick={() => useStore.setState({ panel: "checks" })}>
        {v && <span className="verdict-mark"><StatusIcon status={v.tone} size={26} /></span>}
        <span className="verdict-word">{word}</span>
        <span className="verdict-why">{why}</span>
        {n && <span className="verdict-n">{n.passed} of {n.total} pass</span>}
      </button>
    </div>
  );
}

const ST: Record<string, string> = { head: "current", proposed: "waiting for you", accepted: "accepted", previous: "replaced", rejected: "rejected", building: "being built", failed: "did not build" };
export const variantState = (v: VariantInfo, head: string) => (v.id === head ? "current" : ST[v.status] ?? v.status);

const last = (d: DesignInfo) => d.variants.reduce((a, v) => (v.created > a ? v.created : a), "");
/** The other designs, whatever they are: what each one is, whether it is still being made, and what it was asked to be. The newest first, and a filter once the list is long. */
function Others({ here, all, mixed, onPick }: { here: string; all: DesignInfo[]; mixed: boolean; onPick: (d: DesignInfo) => void }) {
  const [find, setFind] = useState(""), busy = useStore((s) => Object.values(s.jobs).filter((j) => j.state === "running").map((j) => j.design).join());
  const list = all.filter((d) => d.design !== here), words = find.toLowerCase().split(/\s+/).filter(Boolean), shown = list.filter((d) => words.every((w) => `${d.title} ${d.brief ?? ""} ${calledOf(d.kind)}`.toLowerCase().includes(w))).sort((a, b) => last(b).localeCompare(last(a)));
  return (
    <>
      <p className="k-note">Other designs</p>
      {list.length > 7 && <input className="vsw-find" type="search" value={find} onChange={(e) => setFind(e.target.value)} placeholder={`Find one of ${list.length}`} aria-label="Find a design" />}
      <ul>{shown.map((d) => {
        const making = busy.split(",").includes(d.design) ? "In the making" : d.draft ? "Not finished" : "", brief = d.brief && d.brief !== d.title ? d.brief : "";
        return <li key={d.design}><button className="vsw-pick" onClick={() => onPick(d)}><b>{d.title}</b>{(mixed || making || brief) && <span className="k-note vsw-what">{making && <em>{making}</em>}{mixed && <em>{calledOf(d.kind)}</em>}{brief}</span>}</button></li>;
      })}</ul>
      {!shown.length && <p className="k-note">Nothing here is called that.</p>}
    </>
  );
}

export function VariantSwitch() {
  const { info, variant, head } = useDesign(), mode = useTalk();
  const index = useStore((s) => s.index);
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    // Escape closes only this menu and gives the focus back to its button; without that the next Tab starts at the top of the page
    const off = (e: Event) => { const key = e instanceof KeyboardEvent; if (key ? e.key !== "Escape" : box.current?.contains(e.target as Node)) return; setOpen(false); if (key) { e.stopPropagation(); box.current?.querySelector<HTMLElement>(".vsw-now")?.focus(); } };
    document.addEventListener("pointerdown", off); document.addEventListener("keydown", off, true);
    return () => { document.removeEventListener("pointerdown", off); document.removeEventListener("keydown", off, true); };
  }, [open]);
  if (!info || !variant) return null;
  // parents before children, children indented
  const depth = (v: VariantInfo, n = 0): number => { const p = info.variants.find((x) => x.id === v.parent); return p && p.id !== v.id && n < 4 ? depth(p, n + 1) : n; };
  const waiting = info.variants.filter((v) => v.id !== head && v.status === "proposed").length;
  return (
    <div className="vsw" ref={box}>
      <i className="vsw-paper" aria-hidden="true" />
      <button className="vsw-now" aria-expanded={open} aria-haspopup="true" onClick={() => setOpen(!open)}>
        <span className="vsw-t"><b>{info.title}</b><span>{variant.id}, {variantState(variant, head)}</span></span>
        {waiting > 0 && variant.id === head && <span className="vsw-wait" title={plural(waiting, "proposal waiting", "proposals waiting")}>{waiting}</span>}
        <svg viewBox="0 0 12 8" width="12" height="8" aria-hidden="true"><path d="M1 1.500 6 6.500 11 1.500" fill="none" stroke="currentColor" strokeWidth="2.200" /></svg>
      </button>
      {open && (
        <div className="vsw-menu">
          <p className="k-note">Versions of {info.title}</p>
          <ul>{info.variants.map((v) => (
            <li key={v.id} style={{ paddingLeft: Math.min(4, depth(v)) * 16 }} data-on={v.id === variant.id || undefined}>
              <button className="vsw-pick" onClick={() => { go({ variant: v.id, vs: undefined }); setOpen(false); }}>
                <b>{v.title || v.id}</b><span className="k-note">{v.id}, {variantState(v, head)}{v.created ? `, ${clock(v.created)}` : ""}</span>
              </button>
              {v.id !== variant.id && <button className="k-btn small" onClick={() => { go(v.id === head ? { vs: head } : { variant: v.id, vs: variant.id }); setOpen(false); }}>Compare</button>}
            </li>
          ))}</ul>
          {index && index.length > 1 && <Others here={info.design} all={index} mixed={new Set(index.map((d) => d.kind ?? "joint")).size > 1} onPick={(d) => { go({ design: d.design, variant: d.head, vs: undefined, sel: undefined }); setOpen(false); }} />}
          {mode !== "read-only" && <button className="vsw-pick vsw-new" onClick={() => { setOpen(false); useStore.setState({ prompt: "new" }); }}><b>Start a new design</b><span className="k-note">Describe it in the bar at the bottom</span></button>}
        </div>
      )}
    </div>
  );
}
