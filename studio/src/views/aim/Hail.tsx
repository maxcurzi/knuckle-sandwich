/** The big picture: throw a few hundred crowns at the corkscrew and see which ones it takes. */
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { calm, Figure, num, useLookKey, withUnit, type RobotData, type RobotModel } from "../../kit";
import { deal, Field, landAll, type Fate, type Landing } from "./field";
import type { Setting } from "./sums";

const N = 300;
export const FATES: Record<Fate, { name: string; short?: string; say: string }> = {
  out: { name: "come out", short: "out", say: "It comes out with its root." }, broken: { name: "root breaks", say: "The coil has it, but the root breaks." }, missed: { name: "not caught", say: "The coil does not have it. It stays in the lawn." },
};
export function Mark({ fate, size = 16 }: { fate: Fate; size?: number }) {
  return <svg className={`aim-mark ${fate}`} viewBox="0 0 16 16" width={size} height={size} aria-hidden="true">{fate === "missed" ? <path d="M4 4 12 12M12 4 4 12" /> : <circle cx="8" cy="8" r={fate === "out" ? 5.5 : 4.5} />}</svg>;
}

/** The picture with its counts stays in sight for as long as anything on the page changes it: beside the controls on a wide page, above them on a phone.
 *  `children` is what stands there: the words, the sliders, the results. The two buttons that throw come first, right at the picture. */
export function Hail({ R, D, set, children }: { R: RobotModel; D: RobotData; set: Setting; children: ReactNode }) {
  // the canvas goes away while the table is shown and comes back as a new one: `cv` is the one on the page, or null
  const [[w, h], setSize] = useState<[number, number]>([0, 0]), pin = useRef<HTMLDivElement>(null), [cv, setCv] = useState<HTMLCanvasElement | null>(null), field = useRef<Field | null>(null), count = useRef<HTMLUListElement>(null);
  const [seed, setSeed] = useState(1), [second, setSecond] = useState(false), [picked, setPicked] = useState<Landing | null>(null), look = useLookKey(), first = useRef(true), was = useRef("");
  const wire: number = D.params.screw.wire_d, own = D.crown.own_share, holds = D.crown.root_holds, [lo, hi] = D.crown.radius_mm;
  const crowns = useMemo(() => deal(seed, N, D.crown.radius_mm), [seed, D]), { firsts, lands } = useMemo(() => landAll(crowns, { ...set, wire }, second, own, holds, R), [crowns, set, wire, second, own, holds, R]), left = firsts.filter((l) => l.fate !== "out").length;

  useEffect(() => {
    if (!cv) return;
    const f = (field.current = new Field(cv, R, own, holds));
    f.tell = (c) => count.current?.querySelectorAll("b").forEach((b, i) => { b.textContent = String([c.out, c.broken, c.missed][i]); });
    const io = new IntersectionObserver((e) => { const on = e[e.length - 1].isIntersecting; f.visible(on); if (on && first.current) { first.current = false; f.throwAll(); } }, { threshold: 0.35 });
    io.observe(cv);
    const hide = () => f.visible(!document.hidden); document.addEventListener("visibilitychange", hide);
    return () => { io.disconnect(); document.removeEventListener("visibilitychange", hide); f.dispose(); field.current = null; };
  }, [cv, R, own, holds]);
  useEffect(() => { field.current?.resize(w, h); }, [w, h, cv, R]);
  // the style sheet says how large the picture is. On a phone its heading scrolls away and only the picture stays: --above is what stands over it
  useEffect(() => {
    const p = pin.current, box = cv?.parentElement; if (!p || !box) return;
    const ro = new ResizeObserver(() => {
      p.style.setProperty("--above", `${Math.round(box.getBoundingClientRect().top - p.getBoundingClientRect().top)}px`);
      setSize((s) => (s[0] === box.clientWidth && s[1] === box.clientHeight ? s : [box.clientWidth, box.clientHeight]));
    });
    ro.observe(box); ro.observe(p); return () => ro.disconnect();
  }, [cv]);
  useEffect(() => { field.current?.theme(); }, [look, cv]);
  // new crowns, or a second look at the ones that were left: thrown at once
  useEffect(() => { setPicked(null); const f = field.current; if (!f) return; f.crowns = crowns; f.second = second; f.pick(null); f.setLook({ ...set, wire }); if (!first.current) f.throwAll(); }, [crowns, second, R, cv]);
  // a slider: the same crowns move with it at once, and when it rests they are thrown again
  useEffect(() => {
    const f = field.current, id = `${set.error}/${set.bore}/${set.rule}`, same = !was.current || was.current === id; was.current = id; if (same || !f) return;
    if (f.running) f.finish();
    f.pick(null); setPicked(null); f.setLook({ ...set, wire });
    if (calm()) return;
    const t = setTimeout(() => f.throwAll(), 420); return () => clearTimeout(t);
  }, [set.error, set.bore, set.rule, wire]);

  const table = () => ({ head: [{ label: "Crown" }, { label: "Off the middle", unit: "mm" }, { label: "Width of the crown", unit: "mm" }, { label: "What becomes of it" }], rows: lands.map((l, i) => [String(i + 1), Number(l.off.toFixed(1)), Number((2 * l.r).toFixed(1)), FATES[l.fate].name]) });
  const inner = set.bore / 2, where = (l: Landing) => (l.off + l.r <= inner ? "It lies wholly inside the coil." : l.off <= inner ? "The wire cuts into it, but its middle is inside." : l.off - l.r < inner ? "Its middle is not inside, only its edge is." : "It lies clear of the opening.");
  const close = () => { field.current?.pick(null); setPicked(null); };
  return (
    <div className="aim-main">
      <div className="aim-hail" ref={pin} data-flat={!cv || undefined}><Figure entity="plot:aim.landings" title={`${N} crowns against one corkscrew, seen from above`} sub={`The crown is the top of the root, ${num(2 * lo)} to ${num(2 * hi)} mm wide. Tap a mark to read what became of it.`} table={table}>
        <div className="aim-field">
          <canvas ref={setCv} role="img" aria-label={`The opening of the corkscrew, ${set.bore} mm wide, and ${N} dandelion crowns that landed in it or beside it with an aiming error of ${num(set.error)} mm. The table says where each one lies.`}
            onClick={(e) => { const f = field.current, b = e.currentTarget.getBoundingClientRect(); if (!f) return; if (f.running) return f.finish(); const i = f.at(e.clientX - b.left, e.clientY - b.top), same = i != null && i === f.picked; f.pick(same ? null : i); setPicked(same || i == null ? null : f.landing(i)!); }} />
        </div>
        <ul className="aim-key k-num" ref={count}>{(["out", "broken", "missed"] as Fate[]).map((f) => <li key={f}><Mark fate={f} /><span><b />{" "}{FATES[f].short ?? FATES[f].name}</span></li>)}</ul>
        {picked && <div className="aim-say"><p aria-live="polite"><b>This one is {withUnit(Number((2 * picked.r).toFixed(1)), "mm")} across and lies {withUnit(Number(picked.off.toFixed(1)), "mm")} off the middle.</b> {where(picked)} {picked.grip > 0 && picked.grip < 1 && `The rule gives the coil ${Math.round(picked.grip * 100)} chances in 100 to hold it. `}{FATES[picked.fate].say}</p><button className="k-btn small" onClick={close}>Close</button></div>}
      </Figure></div>
      <div className="aim-by">
        <div className="aim-throw"><button className="k-btn solid" onClick={() => { first.current = false; setSecond(false); setSeed(seed + 1); }}>Throw again</button>
          <button className="k-btn" aria-pressed={second} onClick={() => setSecond(!second)}>{second ? "Back to the first try" : `Try the other ${left} once more`}</button></div>
        {children}
      </div>
    </div>
  );
}
