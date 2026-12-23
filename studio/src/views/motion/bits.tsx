/** Small pieces both views share. */
import { useEffect, useRef, type ReactNode } from "react";
import { clock, Slider, useCommentable, useDesign, useEntity } from "../../kit";

/** Says whether a number is being worked out here and now or came with the build. */
export function Origin({ live, children }: { live?: boolean; children?: ReactNode }) {
  const { manifest } = useDesign();
  return <span className={`mo-origin ${live ? "live" : ""}`}>{live ? "Live in this tab" : `From the build${manifest?.created ? `, ${clock(manifest.created)}` : ""}`}{children && <>. {children}</>}</span>;
}
export function Head({ title, live, children, note }: { title: string; live?: boolean; children?: ReactNode; note?: ReactNode }) {
  return <header><div className="mo-head"><h2 className="k-h2">{title}</h2><Origin live={live}>{note}</Origin></div>{children}</header>;
}
export function Seg<T extends string>({ value, of, onPick, label }: { value: T; of: { id: T; name: string; off?: string }[]; onPick: (v: T) => void; label: string }) {
  return <div className="k-seg" role="group" aria-label={label}>{of.map((o) => <button key={o.id} type="button" aria-pressed={value === o.id} disabled={!!o.off} title={o.off} onClick={() => onPick(o.id)}>{o.name}</button>)}</div>;
}
/** A slider for a thing the pipeline knows: its name talks, its value says how far it is from the data sheet. */
export function Knob({ entity, name, value, min, max, step, show, note, onChange, mark }: { entity: string; name: string; value: number; min: number; max: number; step: number; show: string; note?: ReactNode; onChange: (v: number) => void; mark?: number }) {
  const e = useEntity(entity);
  return (
    <div className="mo-knob" data-entity={entity} data-selected={e.selected || undefined}>
      <button type="button" className="fig-name mo-knob-n" data-selected={e.selected || undefined} onClick={() => e.select()} title={`Talk about ${e.title}`}><b>{name}</b></button>
      <output className="k-num">{show}</output>
      <span className="mo-knob-s">{mark != null && <i style={{ left: `calc(6px + (100% - 12px) * ${(mark - min) / (max - min)})` }} />}<Slider value={value} min={min} max={max} step={step} onChange={onChange} label={name} /></span>
      {note && <span className="k-note">{note}</span>}
    </div>
  );
}
/** Text that changes many times a second, written past React. */
export function Fast({ read, every = 70, className, on }: { read: () => string; every?: number; className?: string; on?: (f: () => void) => () => void }) {
  const el = useRef<HTMLSpanElement>(null), get = useRef(read);
  get.current = read;
  useEffect(() => {
    const put = () => { const t = get.current(); if (el.current && el.current.textContent !== t) el.current.textContent = t; };
    put();
    if (on) return on(put);
    const i = setInterval(put, every);
    return () => clearInterval(i);
  }, [every, on]);
  return <span ref={el} className={className} />;
}
/** A table row that can be talked about. */
export function Row({ entity, className = "", children }: { entity: string; className?: string; children: ReactNode }) {
  const { props } = useCommentable(entity);
  return <tr {...props} className={`mo-tr ${className}`}>{children}</tr>;
}
