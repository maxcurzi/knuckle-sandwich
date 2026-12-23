/** The band across the top: may this joint be built, yes or no, and which version are we looking at. */
import { useEffect, useRef, useState } from "react";
import { clock, plural, withUnit } from "../data/format";
import { release } from "../data/metrics";
import { go } from "../data/route";
import { useDesign, useStore } from "../data/store";
import type { VariantInfo } from "../data/types";
import { StatusIcon } from "../pair/bits";

export function verdict(m: ReturnType<typeof release>) {
  const { fails, unknowns, warns, broken, ok, total } = m;
  if (fails.length || broken.length) return { tone: "fail" as const, word: "Don't build yet", why: fails.length
    ? <><b>{plural(fails.length, "check")} {fails.length === 1 ? "fails" : "fail"}.</b> {fails[0].title}: {withUnit(fails[0].value, fails[0].unit)}, limit {withUnit(fails[0].limit, fails[0].unit)}</>
    : <><b>{plural(broken.length, "step")} did not finish:</b> {broken.map((b) => b.name).join(", ")}</> };
  // the pipeline may release a design with open questions; the band still says that they are open
  if (unknowns.length) return { tone: "warn" as const, word: "Measure first", why: <><b>Nothing fails, {unknowns.length === 1 ? "one thing is" : `${unknowns.length} things are`} still unknown.</b> {unknowns.map((c) => c.title).join(", ")}</> };
  if (!total) return { tone: "warn" as const, word: "Not checked", why: <>The pipeline has not recorded a single check for this version</> };
  if (!ok) return { tone: "warn" as const, word: "Not released", why: <><b>No check fails,</b> but the pipeline has not released this version</> };
  return { tone: "pass" as const, word: "Good to build", why: <><b>All {plural(total, "check")} are within limits.</b>{warns.length > 0 && ` ${plural(warns.length, "is", "are")} close.`}</> };
}

export function StatusBlock() {
  const { manifest, error, info, variant } = useDesign();
  const v = manifest ? verdict(release(manifest)) : null;
  const n = manifest ? release(manifest) : null;
  if (!manifest && (info?.draft || variant?.status === "building" || variant?.built === false)) return <div className="verdict idle"><span className="verdict-word">In the making</span><span className="verdict-why">Nothing has been checked yet</span></div>;
  if (!v || !n) return <div className="verdict idle"><span className="verdict-word">{error ? "No data" : "Loading"}</span><span className="verdict-why">{error}</span></div>;
  return (
    <button className={`verdict ${v.tone}`} onClick={() => useStore.setState({ panel: "checks" })} aria-label="Show every check">
      <span className="verdict-mark"><StatusIcon status={v.tone} size={20} /></span>
      <span className="verdict-word">{v.word}</span>
      <span className="verdict-why">{v.why}</span>
      <span className="verdict-n">{n.total - n.fails.length - n.unknowns.length} of {n.total} pass</span>
    </button>
  );
}

const ST: Record<string, string> = { head: "current", proposed: "waiting for you", accepted: "accepted", previous: "replaced", rejected: "rejected", building: "being built", failed: "did not build" };
export const variantState = (v: VariantInfo, head: string) => (v.id === head ? "current" : ST[v.status] ?? v.status);

export function VariantSwitch() {
  const { info, variant, head } = useDesign();
  const index = useStore((s) => s.index);
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const off = (e: Event) => { if (e instanceof KeyboardEvent ? e.key === "Escape" : !box.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("pointerdown", off); document.addEventListener("keydown", off);
    return () => { document.removeEventListener("pointerdown", off); document.removeEventListener("keydown", off); };
  }, [open]);
  if (!info || !variant) return null;
  // parents before children, children indented
  const depth = (v: VariantInfo, n = 0): number => { const p = info.variants.find((x) => x.id === v.parent); return p && p.id !== v.id && n < 4 ? depth(p, n + 1) : n; };
  const waiting = info.variants.filter((v) => v.id !== head && v.status === "proposed").length;
  return (
    <div className="vsw" ref={box}>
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
          {index && index.length > 1 && <><p className="k-note">Other joints</p><ul>{index.filter((d) => d.design !== info.design).map((d) => <li key={d.design}><button className="vsw-pick" onClick={() => { go({ design: d.design, variant: d.head, vs: undefined, sel: undefined }); setOpen(false); }}><b>{d.title}</b></button></li>)}</ul></>}
        </div>
      )}
    </div>
  );
}
