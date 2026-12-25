/** Ten plates: pick one, see it on the bed and in the robot, tick it when it is printed. The 3D picture stands right at the buttons that start its flight. */
import { useEffect, useMemo, useRef, useState } from "react";
import { calm, Commentable, go, hours, hoverEntity, layerById, plural, StatusMark, useEntity, useRoute, useSelected, withUnit, type Plates } from "../../kit";
import { Bed, Thumb, useTitle } from "./Bed";
import { Flight } from "./Flight";
import type { Ticks } from "./keep";
import { contents, listed, NEED, type Piece, type Sheet } from "./parts";

export const time = (h: number) => hours(h * 3600), whole = (h: number) => `${Math.round(h)} h`;
const FOLDER = "robots/dentist/cad/print/";

export function Print({ P, sheets, done, measured, onWhy }: { P: Plates; sheets: Sheet[]; done: Ticks; measured: boolean; onWhy: () => void }) {
  const at = Number(useRoute().at), sel = useSelected(), title = useTitle();
  const s = sheets.find((x) => x.n === at) ?? sheets[0], [pick, setPick] = useState<string | null>(null), picked = s.pieces.find((p) => p.key === pick) ?? null;
  const printed = (x: Sheet) => done.on.has(x.file.file), waits = (x: Sheet) => !measured && x.needs.length > 0;
  const show = (n: number, key: string | null = null) => { setPick(key); go({ at: String(n) }, true); };
  /** a plate that somebody asked for: the flight must be in sight before it starts */
  const sky = useRef<HTMLDivElement>(null), bring = (n: number) => { show(n); sky.current?.scrollIntoView({ block: "nearest", behavior: calm() ? "auto" : "smooth" }); };
  // a part picked in the 3D robot, or anywhere else, brings its plate along
  const find = (id: string) => sheets.flatMap((x) => x.pieces).find((p) => p.id === id);
  useEffect(() => { const p = sel ? find(sel) : undefined; if (p) show(p.plate, p.key); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [sel, sheets]);

  const total = sheets.reduce((a, x) => a + x.file.hours, 0), left = sheets.filter((x) => !printed(x)).reduce((a, x) => a + x.file.hours, 0), next = sheets.filter((x) => !printed(x) && !waits(x)).sort((a, b) => a.n - b.n)[0];
  const longest = [...sheets].sort((a, b) => b.file.hours - a.file.hours)[0], nDone = sheets.filter(printed).length, gone = useMemo(() => sheets.filter((x) => done.on.has(x.file.file)).flatMap((x) => x.pieces.flatMap((p) => p.id ?? [])), [sheets, done.on]);
  const f = s.file;
  return (
    <section className="k-section" id="pl-print">
      <header><h2 className="k-h2">{plural(sheets.length, "plate")}, {whole(total)} of printing</h2></header>
      <article className="pl-one">
        <div className="pl-desk">
          <div className="pl-sky" ref={sky}><Flight s={s} b={P} done={gone} picked={picked} title={title} onPart={(id) => { const p = find(id); if (p) show(p.plate, p.key); }} /></div>
          <div className="pl-picker">
            <p className="k-prose">Pick a plate. Its parts lie on the bed the way they are printed, then fly to their place in the robot.</p>
            <div className="pl-pick" role="group" aria-label="Choose a plate">{sheets.map((x) => (
              <button key={x.n} aria-pressed={x === s} data-done={printed(x) || undefined} onClick={() => bring(x.n)} aria-label={`Plate ${x.n}, ${contents(x)}, ${time(x.file.hours)}${printed(x) ? ", printed" : waits(x) ? ", measure first" : ""}`}>
                <Thumb s={x} b={P} /><span className="pl-num"><b>{x.n}</b><span>{printed(x) ? "done" : whole(x.file.hours)}</span></span>
                {!printed(x) && waits(x) && <span className="pl-flag"><StatusMark status="unknown" bare /></span>}
              </button>))}</div>
            {!measured && <p className="k-note pl-key"><StatusMark status="unknown" bare /> holds a servo or the corkscrew: measure those first.</p>}
          </div>
          <header className="pl-head"><h3 className="k-h1">Plate {s.n}</h3><p>{contents(s)}.</p>
            <button className="k-btn pl-tick" role="checkbox" aria-checked={printed(s)} onClick={() => done.toggle(f.file)}><i aria-hidden="true">{printed(s) && <svg viewBox="0 0 14 14"><path d="M2.5 7.5 5.5 10.5 11.5 3.5" /></svg>}</i>Printed</button>
            {waits(s) && <p className="pl-halt"><StatusMark status="unknown" bare /><span><b>Do not print this one yet.</b> It holds {listed(s.needs.map((n) => NEED[n].say))}. <button className="k-link" onClick={onWhy}>What to measure</button></span></p>}</header>
          <figure className="pl-draw"><Bed s={s} b={P} picked={picked} onPick={(p) => setPick(p?.key ?? null)} waits={!measured} /></figure>
          <Told p={picked} waits={!measured} />
        <div className="pl-below">
          <Commentable entity="param:print.hours" as="div"><dl className="pl-facts">
            <div><dt>Time</dt><dd>{time(f.hours)}</dd></div>
            <div><dt>{f.filament}</dt><dd>{withUnit(f.grams, "g")}</dd></div>
            <div><dt>of that, supports</dt><dd>{f.support_g ? withUnit(f.support_g, "g") : "none"}</dd></div>
            <div><dt>Height</dt><dd>{withUnit(f.tall, "mm")}</dd></div>
          </dl></Commentable>
          <div className="pl-list"><p className="k-note">On this plate, by the names in the robot. {waits(s) ? "The hatched ones have to wait for the measuring." : s.needs.length === 0 ? "Nothing here holds a servo or the corkscrew." : ""}</p>
            <ul>{s.pieces.map((p) => <li key={p.key}><button className="pl-chip" aria-pressed={p === picked} data-wait={(!measured && !!p.holds) || undefined} onClick={() => setPick(p === picked ? null : p.key)} onPointerEnter={(e) => { if (e.pointerType === "mouse") hoverEntity(p.id); }} onPointerLeave={(e) => { if (e.pointerType === "mouse") hoverEntity(null); }}><i aria-hidden="true" />{title(p)}</button></li>)}</ul></div>
          <p className="pl-file"><span className="k-note">The file, in the project's repository</span><span className="pl-path"><span>{FOLDER}</span><wbr /><b>{f.file}</b></span><span className="k-note">Walls, filling and supports of every part are set in it.</span></p>
        </div>
        </div>
      </article>

      <div className="pl-hours" data-entity="plot:plates.hours">
        <p role="status"><b className="k-num">{nDone === 0 ? `${whole(total)} to print` : left > 0 ? `${whole(left)} to go` : "Everything is printed"}</b>{nDone > 0 && left > 0 && <> of {whole(total)}, {plural(nDone, "plate")} done</>}{next && next !== s && <>. Next: <button className="k-link" onClick={() => bring(next.n)}>plate {next.n}</button></>}{!next && left > 0 && ". Every plate that is left waits for a measurement"}{nDone > 0 && <>. <button className="k-link" onClick={() => done.clear()}>Clear the ticks</button></>}</p>
        <div className="pl-line" aria-hidden="true">{sheets.map((x) => <i key={x.n} style={{ flexGrow: x.file.hours }} data-done={printed(x) || undefined} data-now={x === s || undefined}><span>{x.n}</span></i>)}</div>
        <p className="k-note">Each block is a plate, drawn as wide as its printing time. The longest is <button className="k-link" onClick={() => bring(longest.n)}>plate {longest.n}</button> with {whole(longest.file.hours)}: {contents(longest, 2).replace(/^./, (c) => c.toLowerCase())}. The ticks stay in this browser. Times and weights are what a slicer worked out in a trial run. No printer has confirmed them yet.</p>
      </div>
    </section>
  );
}

/** What the picked part is, in one line, to press and talk about. */
function Told({ p, waits }: { p: Piece | null; waits: boolean }) {
  const e = useEntity(p?.id ?? "");
  if (!p) return <p className="pl-told k-note">Tap a part on the plate to see its name and where it goes. Tap one in the robot to find its plate.</p>;
  const where = e.layer && layerById(e.layer)?.thing.toLowerCase();
  return (
    <Commentable entity={p.id ?? "param:print.grams"} className="pl-told" as="div">
      <b>{e.entity ? e.title : p.name}</b>
      <span>{e.entity?.value != null && <>{withUnit(e.entity.value, e.entity.unit)}, </>}{withUnit(p.tall, "mm")} tall on the bed.{where && <> Belongs to: {where}.</>}{e.entity && e.title !== p.name && <> In the file it is called “{p.name}”.</>}</span>
      {p.holds && waits && <span className="pl-mind"><StatusMark status="unknown" label={`Measure ${NEED[p.holds].say} first`} /></span>}
    </Commentable>
  );
}
