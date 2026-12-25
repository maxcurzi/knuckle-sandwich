/** The top of a layer's page: its word, its part, three numbers, and a shout that means nothing. Scrolls away, so the instruments get the room. */
import { useSize } from "../charts/core";
import { layerFacts } from "../data/facts";
import { bands, KIND, type Layer } from "../data/layers";
import { shout } from "../skins/types";
import { useArtifact, useDesign } from "../data/store";
import type { DesignPoint, Layout } from "../data/types";
import { Commentable } from "../pair/Commentable";
import { usePaper } from "../skins/Plate";
import { useLook } from "../skins/look";
import { Word } from "../skins/Word";
import { LayerArt } from "../stage/LayerArt";
import { sayBand, useLitLayers } from "./Stack";

export function LayerHead({ layer: L }: { layer: Layer }) {
  const { manifest } = useDesign(), size = useArtifact<DesignPoint>("sizing.json").data, layout = useArtifact<Layout>("layout.json").data, lit = useLitLayers()[L.id];
  const { rail, lettering, words } = useLook((s) => s.skin), [ref, w, h] = useSize<HTMLDivElement>(), paper = usePaper<HTMLElement>("head", 7), s = rail.slab[L.id];
  const facts = layerFacts(L.id, manifest, size), size_ = sayBand(bands(layout).find((b) => b.layer === L.id)), face = lettering.poster?.[L.id] ?? lettering.layer[L.id];
  const warp = rail.warp ? ([[0, h * 0.1], [w, 0], [w, h], [0, h * 0.9]] as const) : undefined;
  return (
    <header className="head pp pp-head" ref={paper} data-layer={L.id} style={{ ["--stock" as string]: s.fill, ["--on-stock" as string]: s.ink }}>
      <h1 className="sr-only">{L.word}</h1>
      <div className="head-word" ref={ref}><Word text={L.word} face={face} w={w} h={h} quad={warp} ghost={s.ghost} off={[5, 4]} /></div>
      <div className="head-say">
        <p className="head-does">{L.does}</p>
        <p className="head-thing">{L.thing}{size_ && `, ${size_}`}</p>
        {facts.length > 0 && <ul className="head-facts" data-columns={KIND.columns}>{facts.map((f) => <li key={f.label}>{f.id ? <Commentable as="span" look="inline" entity={f.id}><b>{f.v}</b> {f.unit}</Commentable> : <span><b>{f.v}</b> {f.unit}</span>}<small>{f.label}</small></li>)}</ul>}
      </div>
      <span className="hand" aria-hidden="true">{shout(words)[L.id]}</span>
      <LayerArt layer={L.id} tone={lit ?? "none"} className="head-art" />
    </header>
  );
}

/** The same top for a tool that belongs to no layer. */
export function ToolHead({ title, lead }: { title: string; lead: string }) {
  const face = useLook((s) => s.skin.lettering.brand), [ref, w, h] = useSize<HTMLDivElement>(), paper = usePaper<HTMLElement>("head", 9);
  return (
    <header className="head head-tool pp pp-head" ref={paper} style={{ ["--stock" as string]: "var(--slab-ink)", ["--on-stock" as string]: "var(--on-slab-ink)" }}>
      <h1 className="sr-only">{title}</h1>
      <div className="head-word" ref={ref}><Word text={title} face={face} w={w} h={h} /></div>
      <div className="head-say"><p className="head-does">{lead}</p></div>
    </header>
  );
}
