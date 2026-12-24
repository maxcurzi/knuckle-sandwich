import { createElement, type CSSProperties, type KeyboardEvent, type MouseEvent, type PointerEvent, type ReactNode } from "react";
import type { Anchor } from "../data/types";
import { useEntity } from "./entity";
import "./pair.css";

type Tag = "div" | "span" | "li" | "section" | "figure" | "article" | "p" | "dd" | "td" | "h2" | "h3";
interface Props {
  /** entity id, e.g. "part:sun" */
  entity: string;
  /** exact spot: a 3D point in mm (joint coordinates) or data coordinates on a plot */
  anchor?: Partial<Anchor>;
  as?: Tag;
  className?: string; style?: CSSProperties; title?: string;
  /** "inline" underlines a number in a sentence; "row" suits list rows; "block" (default) suits anything bigger */
  look?: "block" | "row" | "inline";
  children?: ReactNode;
}
const INTERACTIVE = "a,button,input,select,textarea,label,summary,[data-own-click]";

/** Handlers and state for elements Commentable cannot wrap: table rows, SVG groups, canvas marks. Add <TalkMark> yourself. */
export function useCommentable(entity: string, anchor?: Partial<Anchor>) {
  const e = useEntity(entity);
  return {
    e,
    props: {
      "data-entity": entity,
      "data-selected": e.selected || undefined,
      "data-hovered": e.hovered || undefined,
      "data-affected": e.affected != null || undefined,
      tabIndex: 0,
      onClick: (ev: MouseEvent) => {
        const hit = (ev.target as Element).closest(INTERACTIVE);
        if (hit && ev.currentTarget.contains(hit) && hit !== ev.currentTarget) return;
        ev.stopPropagation();
        e.select(anchor);
      },
      onKeyDown: (ev: KeyboardEvent) => { if ((ev.key === "Enter" || ev.key === " ") && ev.target === ev.currentTarget) { ev.preventDefault(); e.select(anchor); } },
      // only a mouse can point without pressing; a finger would leave the element lit
      onPointerEnter: (ev: PointerEvent) => { if (ev.pointerType === "mouse") e.hover(true); }, onPointerLeave: () => e.hover(false),
    },
  };
}

/** Wrap anything a person may want to point at. Click or Enter selects it and opens the talk panel on it. */
export function Commentable({ entity, anchor, as = "div", className = "", style, title, look = "block", children }: Props) {
  const { e, props } = useCommentable(entity, anchor);
  return createElement(as, { ...props, className: `c9 c9-${look} ${className}`, style, title }, children, <TalkMark key="_talk" count={e.open} />);
}

/** The little pink tab that says "you can talk about this", with the number of open threads. */
export function TalkMark({ count, always = false }: { count: number; always?: boolean }) {
  return (
    <span className="c9-mark" data-has={count > 0 || undefined} data-always={always || undefined} aria-label={count > 0 ? `${count} open` : undefined} aria-hidden={count > 0 ? undefined : true}>
      {count > 0 ? count : <svg viewBox="0 0 12 12" width="10" height="10"><path d="M1 1h10v7H6L3 11V8H1z" fill="currentColor" /></svg>}
    </span>
  );
}
