/** The nine links as bars, the fullest first. A tap opens the row and sends the camera there. */
import { useEffect, useLayoutEffect, useRef } from "react";
import { calm, Commentable, EntityLink, num, pct, seriesColor, StatusMark, withUnit, type RobotData } from "../../kit";
import { linkOf, statusOf, WAYS, type DialId, type DialSpec, type edges, type LinkId, type Load, type Way3 } from "./chain";

export type Moved = ReturnType<typeof edges>;
const END = 1.5, WAY_BY: Partial<Record<DialId, Way3>> = { spindle: "twist", lift: "pull", release: "push" };
/** which of the three ways run through a link: asked of the sums, not written down */
export const waysOf = (id: LinkId, moved: Moved) => (["spindle", "lift", "release"] as const).filter((d) => moved[d].moves.includes(id)).map((d) => WAY_BY[d]!);
export const roomSay = (share: number) => (share > 1 ? (share >= 2 ? `${num(share)} times its limit` : `${pct(share - 1)} over`) : `${pct(1 - share)} room`);

export function Links({ D, rows, design, open, moved, specs, onOpen }: { D: RobotData; rows: Load[]; design: Record<LinkId, number>; open: LinkId | undefined; moved: Moved; specs: DialSpec[]; onOpen: (id: LinkId | undefined) => void }) {
  const list = useRef<HTMLUListElement>(null), was = useRef(new Map<string, number>()), sorted = [...rows].sort((a, b) => b.share - a.share), order = sorted.map((r) => r.id).join();
  // a row that overtakes another one slides there, so the eye can follow it
  useLayoutEffect(() => {
    const now = new Map<string, number>();
    for (const el of list.current!.children as unknown as HTMLElement[]) { const id = el.dataset.id!, y = el.offsetTop, y0 = was.current.get(id); now.set(id, y); if (y0 != null && Math.abs(y0 - y) > 2 && !calm()) el.animate([{ transform: `translateY(${y0 - y}px)` }, { transform: "none" }], { duration: 280, easing: "cubic-bezier(.2,.8,.2,1)" }); }
    was.current = now;
  }, [order, open]);
  // an opened row must be readable: scroll it up as far as needed, but never under the picture that stays on top on a phone
  const born = useRef(true);
  useEffect(() => {
    if (born.current) { born.current = false; return; }
    // two frames later: when the row that was open above closes, the browser first shifts the page by itself
    let f = requestAnimationFrame(() => { f = requestAnimationFrame(() => {
      const ul = list.current, row = open && ul?.querySelector<HTMLElement>(`[data-id="${open}"]`), view = ul?.closest(".view"), pin = ul?.closest(".fo-main")?.querySelector(".fo-pin");
      if (!ul || !row || !view || !pin) return;
      // the row's place in the list, not on the screen: it may still be sliding there
      const v = view.getBoundingClientRect(), u = ul.getBoundingClientRect(), q = pin.getBoundingClientRect(), top = u.top + row.offsetTop - (row.offsetParent === ul ? 0 : ul.offsetTop);
      const roof = v.top + (q.right > u.left && q.left < u.right ? q.height : 0) + 4, dy = top < roof ? top - roof : Math.min(top + row.offsetHeight + 12 - v.bottom, top - roof);
      if (top < roof || dy > 0) view.scrollBy({ top: dy, behavior: calm() ? "auto" : "smooth" });
    }); });
    return () => cancelAnimationFrame(f);
  }, [open]);
  return (
    <ul className="fo-links" ref={list}>{sorted.map((r) => {
      const L = linkOf(r.id)!, st = statusOf(r.share), on = open === r.id, w = Math.min(1, r.share / END) * 100;
      return (
        <li key={r.id} data-id={r.id} className={`fo-link ${st}`} data-open={on || undefined}>
          <Commentable look="row" entity={L.check} className="fo-row">
            <button className="fo-hit" aria-expanded={on} onClick={() => onOpen(on ? undefined : (r.id as LinkId))}>
              <StatusMark status={st} bare />
              <span className="fo-name"><b>{L.name}</b><span className="k-note">{L.does}</span></span>
              <span className="fo-fill k-num">{Math.round(r.share * 100)}%<small>full</small></span>
              <span className="fo-track" aria-hidden="true"><i className="fo-bar" style={{ width: `${w}%` }} data-cut={r.share > END || undefined} /><i className="fo-was" style={{ left: `${Math.min(1, design[r.id as LinkId] / END) * 100}%` }} /><i className="fo-lim" style={{ left: `${100 / END}%` }} /></span>
              <span className="fo-nums k-num"><span><b>{withUnit(r.value, r.unit)}</b> of at most {withUnit(r.limit, r.unit)}</span><span className="fo-room">{roomSay(r.share)}</span></span>
            </button>
          </Commentable>
          {on && <div className="fo-tell">
            <p>{L.tell(D)}</p>
            <p><b>If it is too much:</b> {L.gives.charAt(0).toLowerCase() + L.gives.slice(1)}</p>
            <ul className="fo-moves">{specs.filter((s) => moved[s.id].moves.includes(r.id as LinkId)).map((s) => { const at = moved[s.id].each[r.id as LinkId]; return <li key={s.id}><span>{s.name}</span><b className="k-num">{at == null ? (r.share > 1 ? "cannot save it alone" : "never fills it alone") : `full at ${s.id === "safety" ? `${num(at)}×` : withUnit(at, s.unit)}`}</b></li>; })}</ul>
            <p className="k-note">On the robot: {L.parts.map((p, i) => <span key={p}>{i > 0 && ", "}<EntityLink id={p} /></span>)}. {waysOf(r.id as LinkId, moved).map((x) => <span className="fo-key" key={x} style={{ ["--way" as string]: seriesColor(WAYS[x].slot) }}>{WAYS[x].name}</span>)}</p>
          </div>}
        </li>
      );
    })}</ul>
  );
}
