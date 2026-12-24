/** A layer of the joint on screen, photocopied and cut out. Decoration: it says nothing that is not written next to it. */
import { useMemo, type CSSProperties } from "react";
import type { LayerId } from "../data/layers";
import type { Tint } from "./materials";
import { useArt } from "./press";

export function LayerArt({ layer, tone = "none", className = "", style }: { layer: LayerId; tone?: Tint; className?: string; style?: CSSProperties }) {
  const a = useArt(useMemo(() => [layer], [layer]), { [layer]: tone }, layer)[layer];
  return a ? <img className={`art ${className}`} style={style} src={a.url} width={a.w} height={a.h} alt="" draggable={false} /> : null;
}
