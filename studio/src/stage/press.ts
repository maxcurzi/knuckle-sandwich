/** The printing press: one picture per layer, cut out of the real model in the current skin. Made once in the background, in a scene nobody sees,
 *  and used by the page heads, the finishing moves, the phone menu and the empty states. Works for any design, because it only knows layers. */
import { useEffect, useMemo } from "react";
import { create } from "zustand";
import { KIND, layerById, type LayerId } from "../data/layers";
import { fileUrl, hasFile, useArtifact, useDesign } from "../data/store";
import type { Layout, Part } from "../data/types";
import { inkOf, useLook } from "../skins/look";
import { whenStill } from "../skins/engine/stillness";
import type { Tint } from "./materials";
import { JointScene } from "./JointScene";

export interface Art { url: string; w: number; h: number }
const useArtStore = create<Record<string, Art | null>>(() => ({}));
const W = 620, H = 520;
/** where to stand: gears from above, boards from the side they are on */
const VIEW: Record<LayerId, [number, number, number]> = { load: [0.5, -1, 0.62], output: [0.62, -1, 0.6], reducer: [0.42, -0.8, 0.95], motor: [0.75, -1, 0.36], board: [0.35, -0.85, 0.95], bay: [0.5, -0.9, -0.85], cap: [0.65, -1, -0.75] };

/** the slabs of an open design are not places in a stack, so there is nothing to look at from below */
const ANY: [number, number, number] = [0.72, -1, 0.55];
interface Order { free: boolean; url: string; wires: string; parts: Part[]; layout?: Layout; arm: { length_mm: number; payload_kg: number } | null }
/** a job carries everything it was ordered with: by the time it is printed, another version or skin may be on screen */
interface Job { key: string; layer: LayerId; tone: Tint; o: Order; look: ReturnType<typeof useLook.getState> }
let queue: Job[] = [], scene: JointScene | null = null, loaded = "", running = false, close = 0;
const idle = () => new Promise<void>((ok) => { whenStill(() => (typeof requestIdleCallback === "function" ? requestIdleCallback(() => ok(), { timeout: 900 }) : setTimeout(ok, 120))); });

/** Keep the pictures of the version on screen in every look; of older versions only the latest few. */
function forget(current: string) {
  const old = Object.entries(useArtStore.getState()).filter(([k]) => k.split("|")[0] !== current);
  if (old.length <= 28) return;
  const drop = old.slice(0, old.length - 28);
  for (const [, a] of drop) if (a) URL.revokeObjectURL(a.url);
  useArtStore.setState(Object.fromEntries(Object.entries(useArtStore.getState()).filter(([k]) => !drop.some(([d]) => d === k))), true);
}

async function run() {
  if (running) return;
  running = true; clearTimeout(close);
  try {
    while (queue.length) {
      await idle();
      const job = queue.shift();
      if (!job) break;
      const { o, look } = job;
      if (useArtStore.getState()[job.key]) continue;
      if (!scene) { scene = new JointScene(); scene.setRatio(1.5); scene.resize(W, H); loaded = ""; }
      scene.setLook(inkOf(look), look.theme, look.quiet); scene.setCut(true);
      if (loaded !== o.url) {
        for (const n of [...new Set([...scene.nodes.values()].map((x) => x.model))]) scene.dropModel(n);
        await scene.setModel(o.url, o.parts, o.layout, { name: "a", rig: true, free: o.free });
        if (o.wires) await scene.setModel(o.wires, o.parts, o.layout, { name: "w", follow: "part:carrier" }).catch(() => {});
        if (!o.free && ![...scene.nodes.keys()].some((k) => k.startsWith("part:test_arm"))) scene.setLoad(o.arm);
        loaded = o.url;
      }
      scene.setTint((id) => (job.tone !== "none" && (scene!.nodes.get(id)?.slice === job.layer && (!o.free || job.layer !== "cap")) ? job.tone : "none"));
      const b = await scene.portrait(job.layer, o.free ? ANY : VIEW[job.layer], W, H);
      const url = b ? URL.createObjectURL(b) : "";
      if (url) { const i = new Image(); i.src = url; await i.decode().catch(() => {}); }
      useArtStore.setState({ [job.key]: url ? { url, w: W, h: H } : null });
      forget(job.key.split("|")[0]);
    }
  } catch (e) { console.warn("no cut-outs:", e); queue = []; }
  running = false;
  // give the graphics memory back when nothing was ordered for a while
  close = window.setTimeout(() => { scene?.dispose(); scene = null; loaded = ""; }, 6000);
}

/** Pictures of these layers of the design on screen, as far as they have been printed. `want` goes first. */
export function useArt(layers: LayerId[], tones?: Partial<Record<LayerId, Tint>>, want?: LayerId | null): Partial<Record<LayerId, Art>> {
  const { manifest: m } = useDesign(), look = useLook(), store = useArtStore();
  const asm = useArtifact<{ parts: Part[] }>("assembly.json"), layout = useArtifact<Layout>("layout.json");
  const url = m && hasFile(m, "assembly.glb") ? fileUrl(m, "assembly.glb") : "", base = `${url}|${look.skin.id}|${look.theme}|${look.quiet ? "q" : ""}`;
  const key = (l: LayerId) => `${base}|${l}|${tones?.[l] ?? "none"}`, sum = JSON.stringify(tones ?? 0);
  useEffect(() => {
    if (!url || !m || asm.loading || layout.loading) return;
    const r = m.intent.requirements, all = layers.filter((l) => layerById(l)).sort((a, b) => Number(b === want) - Number(a === want));
    const free = m.kind === "open", o: Order = { free, url, wires: hasFile(m, "wires.glb") ? fileUrl(m, "wires.glb") : "", parts: free ? m.parts : asm.data?.parts ?? [], layout: layout.data, arm: KIND.stage.arm ? { length_mm: r.arm_length_m * 1000, payload_kg: r.payload_kg } : null };
    const start = setTimeout(() => {
      queue = [...all.map((l) => ({ key: key(l), layer: l, tone: tones?.[l] ?? ("none" as Tint), o, look })).filter((j) => useArtStore.getState()[j.key] === undefined), ...queue.filter((q) => q.key.startsWith(base))];
      queue = queue.filter((q, i) => queue.findIndex((x) => x.key === q.key) === i);
      if (queue.length) void run();
    }, want ? 250 : 1200);
    return () => clearTimeout(start);
  }, [base, sum, want, layers, asm.loading, layout.loading]);
  return useMemo(() => Object.fromEntries(layers.flatMap((l) => { const a = store[key(l)]; return a ? [[l, a]] : []; })), [store, base, sum, layers]);
}
