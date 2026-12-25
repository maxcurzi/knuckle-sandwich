/** Every pull in the three files, read the way the page reads it: the words must fit the numbers and what happened.
 *    node src/views/pull/words.test.mjs <folder with robot.json, motion.json and pulls-*.json>          (Node 22.18 or later) */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";

const kit = new URL("../../data/robot/motion.ts", import.meta.url).href; // all that act.ts takes from the kit
registerHooks({ resolve: (id, from, next) => (id === "../../kit" ? next(kit, from) : next(id, from)) });
const { jobAct, pullAct, pullOf, pullSays, read, rulesOf, story, trackOf, verdictOnTwist } = await import("./act.ts"), { Motion } = await import(kit);
const json = (f) => JSON.parse(readFileSync(`${process.argv[2]}/${f}`)), rules = rulesOf(json("robot.json")), M = new Motion(json("motion.json")), seen = {}, heard = {}, weight = (rules.mass / 1000) * 9.81, pitch = M.joints.get("release").pitch;
let runs = 0;
for (const grass of ["wet", "slippery", "dry"]) {
  const P = json(`pulls-${grass}.json`);
  for (const run of P.runs) {
    const k = trackOf(P, run, rules), c = { ...run, grass }, t = story(k, rules), at = `${grass}, ${run.soil} kPa, ${run.slope}° ${run.way}, ${run.bump} mm`, h = run.hold_over_twist, out = k.verdict === "out", steep = run.slope > rules.slope; runs++;
    const why = verdictOnTwist(k), turns = k.notice ? k.notice.why === "turned" : run.outcome === "spins"; (seen[why] ??= []).push(h);
    // "enough" only where the pull holds and the number says so; "not enough" only below 1; and who turns is said to turn
    assert.equal(/^That is (enough|plenty)/.test(why), out && !(h < 1), `${at}: ${h} ${why}`);
    assert.equal(/not enough/.test(why), h != null && h < 1 && (out || turns), `${at}: ${h} ${why}`);
    if (!out) assert.equal(/does not decide/.test(why), !turns, `${at}: ${why}`);
    if (/tyres slide/.test(why)) assert.equal(run.outcome, "shifts", at);
    // headline, sentence and verdict tell the same end: the one that the program meets first
    const ends = /turn|swing/i, leans = /lean|tip/i;
    if (!out && !k.slides) for (const s of [t.head, t.what, t.short.split(": ").at(-1)]) assert.ok(turns ? ends.test(s) && !/tips? up|leaned/.test(s) : leans.test(s) || /weight can hold/.test(s), `${at}: the ${turns ? "turning" : "leaning"} ends it, but: ${s}`);
    if (/more firmly/.test(t.what)) assert.ok(h < 1, `${at}: ${h} ${t.what}`);
    if (/Foot and wheels hold (hardly )?more/.test(t.what)) assert.ok(h >= 1, `${at}: ${h} ${t.what}`);
    if (/does not wait/.test(t.then) && run.fails_at_mm >= 1) assert.ok(Math.round(read(k.line.depth, k.notice.at)) < Math.round(run.fails_at_mm), `${at}: stops later than it fails: ${t.then}`);
    if (k.line.depth[k.deepest] < 0) assert.ok(/before the screw touches the ground/.test(t.what), `${at}: ${t.what}`);
    // what is said about the pull on the screw fits the plot above it
    const said = pullSays(k, weight, pitch), top = Math.max(...k.line.pull), deep = k.notice ? read(k.line.depth, k.notice.at) : k.line.depth[k.deepest]; (heard[said.say.replace(/[\d.]+/g, "#")] ??= []).push(top);
    assert.ok(!/undefined|NaN|null/.test(said.say) && /\{n\}/.test(said.say) === (said.n != null), `${at}: ${said.say}`);
    if (/never comes to a real pull/.test(said.say)) { assert.ok(top <= weight, `${at}: ${top} N in the plot: ${said.say}`); assert.ok(deep <= pitch, `${at}: stops ${deep} mm deep: ${said.say}`); }
    if (/before the screw pulls/.test(said.say)) assert.ok(top <= 1, `${at}: ${top} N in the plot: ${said.say}`);
    // no weed is said to come out, and a pull that is broken off never lifts anything
    for (const s of [t.head, t.short, t.what, t.job.head, t.job.short]) { assert.ok(!/weed comes|comes out/.test(s), `${at}: ${s}`); assert.ok(!/undefined|NaN|null/.test(s), `${at}: ${s}`); }
    assert.ok(Math.max(t.short.length, t.job.short.length) <= 92, `${at}: too long for two lines on a phone: ${t.short} | ${t.job.short}`);
    const { before, most } = pullOf(k); assert.equal(before == null, out || k.slides, at); if (before != null) assert.ok(before <= Math.max(0, most) + 0.51, `${at}: ${before} N before the stop, ${most} N in all`);
    // the result is not told before it has happened, and what is played stays within the joints' limits
    const pull = pullAct(M, k, c, rules), job = jobAct(M, k, c, rules);
    assert.ok(pull.decided > 0 && pull.decided <= pull.length && job.decided > 0 && job.decided <= job.length, at);
    for (const act of [pull, job]) {
      assert.ok(act.opens >= act.decided - 1e-6, `${at}: the page opens before it is decided`);
      for (const f of act.flags) assert.ok(f.t >= act.decided - 1e-6, `${at}: the flag "${f.say}" stands at ${f.t} s, decided at ${act.decided} s`);
      for (let s = 0; s < act.decided - 0.06; s += 0.1) assert.ok(!/^Stops|has stopped/.test(act.at(s).say), `${at}: ${s.toFixed(1)} s, decided at ${act.decided} s: ${act.at(s).say}`);
    }
    if (out) assert.ok(Math.abs(pull.at(pull.decided).depth - read(k.line.depth, k.deepest)) < 0.01, at);
    if (runs % 7 === 0) for (const act of [pull, job]) for (let s = 0; s <= act.length; s += 0.2) for (const [id, v] of Object.entries(act.at(s).joints)) { const l = M.joints.get(id).limits; assert.ok(Number.isFinite(v) && (!l || (v > l[0] - 1.6 && v < l[1] + 1e-6)), `${at}, ${act.mode} ${s.toFixed(1)} s: ${id} ${v}`); }
    if (!steep && out) assert.equal(job.at(job.length).weed, "bin", at);
  }
}
for (const [s, h] of Object.entries(seen)) console.log(String(h.length).padStart(5), `${Math.min(...h.filter((x) => x != null)).toFixed(2)} to ${Math.max(...h).toFixed(2)}`.padEnd(14), s);
for (const [s, y] of Object.entries(heard)) console.log(String(y.length).padStart(5), `up to ${Math.max(...y).toFixed(0)} N`.padEnd(14), s);
console.log(`${runs} pulls read, every sentence fits`);
