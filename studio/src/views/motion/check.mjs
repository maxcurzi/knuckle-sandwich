// Does the browser compute what the build computed?   node studio/src/views/motion/check.mjs build/<design>/<variant> [--exam]
//   1. the cascade (law.ts) against the firmware's compiled C: same move, same shove, control.json holds the C run
//   2. the margins (loop.ts) against python-control
//   3. with --exam: the build's exam of 2048 joints again in WebAssembly (one to four minutes)
// Exit code 1 when something is further off than it should be.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const here = import.meta.dirname, src = resolve(here, "../..");
const { rolldown } = await import(pathToFileURL(createRequire(join(src, "../package.json")).resolve("rolldown")).href);
const load = async (f) => { const b = await rolldown({ input: join(src, f), logLevel: "silent" }); return import("data:text/javascript;base64," + Buffer.from((await b.generate({ format: "esm" })).output[0].code).toString("base64")); };
const dir = resolve(process.argv[2] ?? "."), find = (name, d = dir) => { for (const e of readdirSync(d)) { const p = join(d, e); if (e === name) return p; if (statSync(p).isDirectory()) { const f = find(name, p); if (f) return f; } } return null; };
const text = (n) => { const f = find(n); if (!f) throw new Error(`${n} not found below ${dir}`); return readFileSync(f, "utf8"); }, json = (n) => JSON.parse(text(n));
const [{ loadCore }, L, P] = [await load("core/index.ts"), await load("views/motion/law.ts"), await load("views/motion/loop.ts")];
const core = await loadCore(readFileSync(join(src, "core/knuckle_core.wasm"))), plant = json("plant.json"), control = json("control.json"), fw = L.readHeader(text("ctrl_gains.h"));
let bad = 0; const say = (ok, t) => { if (!ok) bad++; console.log(`${ok ? "ok  " : "FAIL"} ${t}`); };

// 1. the run behind plot:step.position starts after 60 ms at rest, moves to 0.8 rad at 0.2 s
const rec = control.steps.find((s) => s.id === "plot:step.position"), out = rec.series.find((s) => s.name === "output angle").y;
const runs = [["without encoder wobble", { enc_motor_err: 0, enc_out_err: 0 }], ["with encoder wobble", {}]].map(([name, over]) => {
  const sim = core.createSim(plant, over), c = new L.Cascade(fw); sim.reset(0, 0, 1);
  for (let i = 0; i < 60; i++) { c.heat.step(sim.get().iq); sim.step(0); }
  let s = sim.get(); c.arm(s.qm_meas, s.q_meas); const q = [];
  for (let i = 0; i < 2500; i++) { if (i === 200) c.go(0.8); s = sim.get(); q.push(s.q); sim.step(c.tick(s.qm_meas, s.q_meas, s.iq)); }
  return [name, Math.max(...rec.t.map((t, i) => Math.abs(q[Math.round(t * 1000)] - out[i]))) * 1e3];
}).sort((a, b) => a[1] - b[1]);
say(runs[0][1] < 1.6, `cascade against the firmware C: at most ${runs[0][1].toFixed(2)} mrad apart over ${rec.t.at(-1)} s (${runs[0][0]}; ${runs[1][0]}: ${runs[1][1].toFixed(2)})`);

// 2.
const pick = (k) => Object.fromEntries(Object.entries(plant.params).map(([n, v]) => [n, v[k]]));
const a = new P.LoopModel(fw, pick("value"), pick("rand")).solve(L.designedGains(fw)), n = control.margins.nominal, w = control.margins.worst_cascade;
for (const [name, mine, theirs, tol] of [["phase margin", a.nominal.pm, n.pm_deg, 0.1], ["gain margin up", a.nominal.gm_up, n.gm_up_db, 0.05], ["gain margin down", a.nominal.gm_low, n.gm_low_db, 0.05], ["sensitivity peak", a.nominal.ms, n.ms, 0.01], ["worst phase margin", a.worst.pm, w.pm, 0.1], ["worst gain margin up", a.worst.gm_up, w.gm_up, 0.05], ["worst sensitivity peak", a.worst.ms, w.ms, 0.01]])
  say(Math.abs(mine - theirs) < tol, `${name}: ${mine.toFixed(3)} here, ${theirs.toFixed(3)} in the build`);

// 3.
if (process.argv.includes("--exam")) {
  const learn = json("learn.json");
  for (const [task, r] of Object.entries(learn.tasks)) for (const who of ["policy", "classic"]) {
    const e = core.evaluate({ task, plant, ctrl: who === "policy" ? json(`policy_${task}.json`) : { gains: r.classic_gains_raw }, episodes: r.exam.exam_episodes, seed: 99, fine: true }), b = r.exam[who];
    say(Math.abs(e.success - b.success) < 1.5 / r.exam.exam_episodes && Math.abs(e.rms_median / b.rms_median - 1) < 0.01, `exam ${task}, ${who}: ${(e.success * 100).toFixed(2)}% here, ${(b.success * 100).toFixed(2)}% in the build; median ${(e.rms_median * 1e3).toFixed(3)} and ${(b.rms_median * 1e3).toFixed(3)} mrad`);
  }
}
process.exit(bad ? 1 : 0);
