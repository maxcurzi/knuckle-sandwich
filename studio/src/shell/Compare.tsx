/** Side by side: what a change buys and what it costs, over every headline number and every check. */
import { value } from "../data/format";
import { KIND } from "../data/layers";
import { go } from "../data/route";
import { useDesign, useManifest, useMode, useStore } from "../data/store";
import type { Manifest } from "../data/types";
import { checkChanges, ChecksTable, metricChanges, MetricsTable } from "../pair/BeforeAfter";
import { StatusMark } from "../pair/bits";
import { entityIndex, nameOf } from "../pair/entity";
import { VariantActions } from "../pair/Threads";

function changedInputs(a: Manifest, b: Manifest) {
  const flat = (m: Manifest): Record<string, unknown> => ({ ...Object.fromEntries(Object.entries(m.intent.requirements).map(([k, v]) => [`req:${k}`, v])), ...m.intent.params });
  const A = flat(a), B = flat(b), ia = entityIndex(a), ib = entityIndex(b);
  return [...new Set([...Object.keys(A), ...Object.keys(B)])].filter((k) => JSON.stringify(A[k] ?? ia.byId.get(k)?.value) !== JSON.stringify(B[k] ?? ib.byId.get(k)?.value))
    .map((k) => ({ id: k, title: ib.byId.get(k)?.title ?? ia.byId.get(k)?.title ?? nameOf(k), from: A[k] ?? ia.byId.get(k)?.value, to: B[k] ?? ib.byId.get(k)?.value, unit: ib.byId.get(k)?.unit }));
}

export function Compare({ vs }: { vs: string }) {
  const { info, manifest: b, variant, head } = useDesign();
  const a = useManifest(vs);
  const mode = useMode();
  const err = useStore((s) => s.manifestError[`${info?.design}/${vs}`]);
  const close = () => go({ vs: undefined });
  if (!info || !variant) return null;
  const va = info.variants.find((v) => v.id === vs);
  const canDecide = variant.id !== head && !["accepted", "rejected", "previous", "building", "failed"].includes(variant.status);
  if (!a || !b) return <section className="sheet"><button className="k-btn small" onClick={close}>Back to the {KIND.noun}</button><p>{err || "Loading both versions…"}</p></section>;
  const cs = checkChanges(a, b), ms = metricChanges(a, b), inputs = changedInputs(a, b);
  const fixed = cs.filter((c) => c.a?.status === "fail" && c.b?.status !== "fail"), broke = cs.filter((c) => c.b?.status === "fail" && c.a?.status !== "fail");
  const good = ms.filter((m) => m.verdict === "good" && !m.key.startsWith("checks_")).length, bad = ms.filter((m) => m.verdict === "bad" && !m.key.startsWith("checks_")).length, other = ms.filter((m) => m.verdict === "").length;
  return (
    <section className="sheet k-scrollbar" aria-label={`Comparison of ${va?.title ?? vs} with ${variant.title}`}>
      <div className="sheet-in">
        <header className="cmp-head">
          <div><span className="k-id">{vs}{vs === head ? ", current" : ""}</span><p className="cmp-name was">{va?.title ?? vs}</p></div>
          <svg viewBox="0 0 60 24" width="60" height="24" aria-label="becomes"><path d="M0 12H52M42 3l12 9-12 9" fill="none" stroke="currentColor" strokeWidth="5" /></svg>
          <div><span className="k-id">{variant.id}{variant.id === head ? ", current" : ""}</span><h1 className="cmp-name">{variant.title}</h1></div>
          <button className="k-btn small cmp-close" onClick={close}>Close</button>
        </header>
        <div className="cmp-sum">
          {fixed.map((c) => <p key={c.id}><StatusMark status={c.b?.status ?? "unknown"} bare /> <span><b>{c.b?.title ?? c.a?.title}</b> no longer fails</span></p>)}
          {broke.map((c) => <p key={c.id}><StatusMark status="fail" bare /> <span><b>{c.b!.title}</b> now fails</span></p>)}
          <p><span><b>{good}</b> {good === 1 ? "number" : "numbers"} better, <b>{bad}</b> worse{other > 0 && <>, <b>{other}</b> just different</>}, {ms.filter((m) => m.verdict === "flat").length} unchanged</span></p>
        </div>
        {inputs.length > 0 && <div className="cmp-in"><h2 className="k-h3">What was changed</h2><ul>{inputs.map((i) => <li key={i.id}><b>{i.title}</b> from {value(i.from)} to <b>{value(i.to)}</b>{i.unit ? ` ${i.unit}` : ""}</li>)}</ul></div>}
        {canDecide && <VariantActions variant={variant.id} disabled={mode !== "live"} />}
        <div className="cmp-tables">
          <div className="k-section"><header><h2 className="k-h2">Headline numbers</h2></header><MetricsTable a={a} b={b} aName={vs} bName={variant.id} /></div>
          <div className="k-section"><header><h2 className="k-h2">Checks</h2></header><ChecksTable a={a} b={b} aName={vs} bName={variant.id} /></div>
        </div>
      </div>
    </section>
  );
}
