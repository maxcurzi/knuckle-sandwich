// Does the browser compute what the build computed?   node studio/src/views/motion/check.mjs build/<design>/<variant> [--exam]
//   1. the cascade (law.ts) against the firmware's compiled C, tick by tick: the C runs on four joints (a move, a shove, a move back), then the
//      browser's law gets the inputs the C got and has to ask for the same current. Needs the pipeline's Python and a C compiler, else skipped
//      Then the recorded move of control.json, each on its own. That one is blunt: a joint that sticks and slips takes another path when one
//      encoder count flips, so the C run only has to lie as near as the browser's own runs do when their current is nudged by 0.001 A
//   2. the margins (loop.ts) against python-control
//   3. with --exam: the build's exam of 2048 joints again in WebAssembly (one to four minutes)
// Exit code 1 when something is further off than it should be.
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";
import { spawnSync } from "node:child_process";
import { pathToFileURL } from "node:url";

const here = import.meta.dirname, src = resolve(here, "../..");
const { rolldown } = await import(pathToFileURL(createRequire(join(src, "../package.json")).resolve("rolldown")).href);
const load = async (f) => { const b = await rolldown({ input: join(src, f), logLevel: "silent" }); return import("data:text/javascript;base64," + Buffer.from((await b.generate({ format: "esm" })).output[0].code).toString("base64")); };
// the files of the version itself first: deeper down lie copies that belong to single stages
const dir = resolve(process.argv[2] ?? "."), find = (name, d = dir) => { if (existsSync(join(d, name))) return join(d, name); for (const e of readdirSync(d)) { const p = join(d, e); if (e === name) return p; if (statSync(p).isDirectory()) { const f = find(name, p); if (f) return f; } } return null; };
const text = (n) => { const f = find(n); if (!f) throw new Error(`${n} not found below ${dir}`); return readFileSync(f, "utf8"); }, json = (n) => JSON.parse(text(n));
const [{ loadCore }, L, P] = [await load("core/index.ts"), await load("views/motion/law.ts"), await load("views/motion/loop.ts")];
const core = await loadCore(readFileSync(join(src, "core/knuckle_core.wasm"))), plant = json("plant.json"), control = json("control.json"), fw = L.readHeader(text("ctrl_gains.h"));
let bad = 0; const say = (ok, t) => { if (!ok) bad++; console.log(`${ok ? "ok  " : "FAIL"} ${t}`); };

// 1. same inputs, same current
const PY = `
import json, sys
from pathlib import Path
from knuckle.recipes.joint.ctrl import runs, model
v, rand, _ = model.load_values(Path(sys.argv[1]))
at = lambda i, *ks: {k: v[k] * (rand[k] or (1, 1))[i] for k in ks}
out = {}
for n, over in (("data sheet", {}), ("worn", at(1, "tc_out", "ts_out", "backlash")), ("heavy", at(1, "payload_m")), ("slippery and loose", {**at(0, "tc_out", "ts_out"), **at(1, "backlash")})):
    lg = runs.standard_episode(Path(sys.argv[2]), {**v, **over})
    out[n] = {"over": over, **{k: [float(x) for x in lg[k]] for k in ("qm_meas", "q_meas", "iq", "iq_ref")}}
print("@@" + json.dumps(out))
`;
const sil = ["control/sil", "sil"].map((d) => join(dir, d)).find((d) => existsSync(join(d, "ctrl_gains.h"))), root = resolve(src, "../..");
const py = sil && spawnSync("uv", ["run", "--no-sync", "python", "-c", PY, find("plant.json"), sil], { cwd: root, env: { ...process.env, PYTHONPATH: root }, encoding: "utf8", maxBuffer: 1 << 28 }), told = py?.stdout?.split("@@")[1];
if (!told) console.log(`skip cascade tick by tick: ${sil ? ((t) => t.find((l) => /error/i.test(l)) ?? t.at(-1))((py.stderr || String(py.error)).trim().split("\n")).trim() : "this version has no control/sil folder"}`);
else {
  const twin = L.readHeader(readFileSync(join(sil, "ctrl_gains.h"), "utf8"));
  let worst = 0, where = "", ticks = 0;
  for (const [n, r] of Object.entries(JSON.parse(told))) {
    const c = new L.Cascade(twin), rest = core.createSim(plant, r.over); rest.reset(0, 0, 1);
    for (let i = 0; i < 60; i++) { c.heat.step(rest.get().iq); rest.step(0); }
    rest.free(); c.arm(r.qm_meas[0], r.q_meas[0]);
    r.iq_ref.forEach((want, i) => { if (i === 200) c.go(0.8); if (i === 4000) c.go(0.2); const d = Math.abs(c.tick(r.qm_meas[i], r.q_meas[i], r.iq[i]) - want); ticks++; if (d > worst) { worst = d; where = `${n}, ${i} ms`; } });
  }
  say(worst < 0.002, `cascade tick by tick with the firmware's own inputs: currents at most ${worst.toFixed(4)} A apart in ${ticks} ticks (${where})`);
}
// the run behind plot:step.position starts after 60 ms at rest, moves to 0.8 rad at 0.2 s
const rec = control.steps.find((s) => s.id === "plot:step.position"), out = rec.series.find((s) => s.name === "output angle").y;
const run = (over, amp = 0, seed = 0) => {
  let z = seed * 7919 + 1; const shake = () => ((z = (z * 48271) % 2147483647) / 2147483647) * 2 - 1;
  const sim = core.createSim(plant, over), c = new L.Cascade(fw); sim.reset(0, 0, 1);
  for (let i = 0; i < 60; i++) { c.heat.step(sim.get().iq); sim.step(0); }
  let s = sim.get(); c.arm(s.qm_meas, s.q_meas); const q = [];
  for (let i = 0; i < 2500; i++) { if (i === 200) c.go(0.8); s = sim.get(); q.push(s.q); sim.step(c.tick(s.qm_meas, s.q_meas, s.iq) + (amp ? amp * shake() : 0)); }
  sim.free(); return rec.t.map((t) => q[Math.round(t * 1000)]);
};
const far = (a, b) => Math.max(...a.map((v, i) => Math.abs(v - b[i]))) * 1e3;
// builds before the control stage passed the encoder wobble on were run without it
const [name, over, apart] = [["with encoder wobble", {}], ["without encoder wobble", { enc_motor_err: 0, enc_out_err: 0 }]].map(([n, o]) => [n, o, far(run(o), out)]).sort((a, b) => a[2] - b[2])[0];
const base = run(over), self = Array.from({ length: 40 }, (_, k) => far(run(over, 1e-3, k + 1), base)), reach = Math.max(1.6, ...self);
say(apart <= reach, `the recorded move, each on its own: at most ${apart.toFixed(2)} mrad apart over ${rec.t.at(-1)} s (${name}); 40 nudged browser runs part by ${Math.min(...self).toFixed(2)} to ${Math.max(...self).toFixed(2)}`);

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
