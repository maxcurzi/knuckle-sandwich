/** Checks as people read them: what is asked, what came out, how much room is left, on one scale. Yes-or-no checks follow as a short list,
 *  plain facts are left out. How each one was worked out is one press away, here and in the talk panel. */
import { useState } from "react";
import type { Check } from "../data/types";
import { isOver, sortChecks } from "../data/types";
import { layersOf, type LayerId } from "../data/layers";
import { useDesign } from "../data/store";
import { withUnit } from "../data/format";
import { MarginBars, type MarginRow } from "../charts/Bars";
import { Commentable } from "./Commentable";
import { ConfidenceMark, Explain, limitText, room, StatusMark } from "./bits";

/** Nothing found, or exactly the number that was wanted: there is no margin to draw. */
const yesNo = (c: Check) => c.status === "pass" && c.value != null && (c.value === 0 || c.value === c.limit);
const tight = (c: Check) => (c.margin == null ? "a pass" : c.margin > 9.995 ? "plenty to spare" : `at least ${Math.round(c.margin * 100)}% to spare`);
export function CheckMargins({ checks, empty = "No checks here yet.", methods = true, first = 8 }: { checks: Check[]; empty?: string; methods?: boolean; /** how many passing rows to show before "show all" */ first?: number }) {
  const [open, setOpen] = useState(false);
  const all = sortChecks(checks).filter((c) => c.sense !== "info" || c.status !== "pass"), plain = all.filter(yesNo), rows = all.filter((c) => !yesNo(c));
  if (!all.length) return empty ? <p className="k-note">{empty}</p> : null;
  const loud = rows.filter((c) => c.status !== "pass").length, cut = open || rows.length <= loud + first + 2 ? rows : rows.slice(0, loud + first);
  const line = (c: Check): MarginRow => ({ id: c.id, label: c.title, wanted: limitText(c), got: c.value == null ? "not known" : withUnit(c.value, c.unit), margin: c.sense === "info" ? null : c.margin, room: room(c)?.text, status: c.status,
    note: c.confidence === "estimate" || c.confidence === "unknown" ? <ConfidenceMark confidence={c.confidence} /> : undefined });
  return (
    <div className="cm">
      {cut.length > 0 && <MarginBars rows={cut.map(line)} />}
      {cut.length < rows.length && <button className="k-btn small cm-more" onClick={() => setOpen(true)}>Show {rows.length - cut.length} more, all with {tight(rows[cut.length])}</button>}
      {plain.length > 0 && <ul className="cm-plain">{plain.map((c) => <Commentable as="li" look="row" key={c.id} entity={c.id}><StatusMark status="pass" bare /><span>{c.title}{c.value === 0 && <span className="k-note"> ({withUnit(0, c.unit)})</span>}</span></Commentable>)}</ul>}
      {methods && <details className="cm-how"><summary>How these were worked out</summary><dl>{all.map((c) => <div key={c.id}><dt>{c.title}</dt><dd><Explain c={c} /></dd></div>)}</dl></details>}
    </div>
  );
}

/** What fails on this layer, or is past its own limit, first thing on the page. A check that concerns several layers shows on all of them. Neither: nothing to see. */
export function LayerFails({ layer }: { layer: LayerId }) {
  const { manifest } = useDesign(), fails = (manifest?.checks ?? []).filter((c) => (c.status === "fail" || isOver(c)) && layersOf(c).includes(layer) && c.id !== "check:pack.release");
  return fails.length ? <section aria-label="What fails here or is over its limit"><CheckMargins checks={fails} methods={false} /></section> : null;
}
