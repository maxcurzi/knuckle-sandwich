/** Drives the studio like a person would, against a stand-in for the server (same API, no agent, no pipeline). Exits 1 if anything is off.
 *
 *  node scripts/smoke.mjs [screenshotDir]      needs the fixture build: npm run smoke does both
 */
import { createReadStream, existsSync, mkdirSync, readFileSync, statSync } from "node:fs";
import { createServer } from "node:http";
import { dirname, extname, join, normalize, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { launch } from "./shots.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const DIST = resolve(process.env.DIST ?? join(here, "../../.cache/studio-fixture"));
const OUT = process.argv[2] ? resolve(process.argv[2]) : null;
if (OUT) mkdirSync(OUT, { recursive: true });
const MIME = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".glb": "model/gltf-binary" };

// ------------------------------------------------------------------ stand-in server
const threads = JSON.parse(readFileSync(join(DIST, "data/knuckle-one/threads.json"), "utf8")), aboutRobot = [];
const index = JSON.parse(readFileSync(join(DIST, "data/index.json"), "utf8"));
const calls = [], streams = new Set();
const send = (e) => { for (const r of streams) r.write(`data: ${JSON.stringify({ design: "knuckle-one", ...e })}\n\n`); };
let live = true;
const srv = createServer((q, r) => {
  const u = decodeURIComponent((q.url ?? "").split("?")[0]).replace(/^\/knuckle\//, "");
  const json = (o, code = 200) => { r.writeHead(code, { "content-type": "application/json" }); r.end(JSON.stringify(o)); };
  if (u.startsWith("api/")) {
    if (!live) { r.statusCode = 404; return r.end(); }
    if (u === "api/health") return json({ agent: true, version: "test" });
    if (u === "api/events") { r.writeHead(200, { "content-type": "text/event-stream", "cache-control": "no-cache" }); r.write("retry: 3000\n\n"); streams.add(r); q.on("close", () => streams.delete(r)); return; }
    let body = "";
    q.on("data", (c) => { body += c; }); q.on("end", () => {
      const b = body ? JSON.parse(body) : null;
      calls.push({ method: q.method, path: u, body: b });
      const now = () => new Date().toISOString();
      if (q.method === "POST" && u === "api/designs/mower/threads") { const t = { id: `t${100 + calls.length}`, entity: b.entity, anchor: { point: null, plot: null, ...b.anchor }, variant: b.variant, status: "open", messages: [{ author: "engineer", ts: now(), text: b.text, kind: "comment", ref: "" }] }; aboutRobot.push(t); return json(t); }
      if (q.method === "POST" && u.endsWith("/threads")) { const t = { id: `t${100 + calls.length}`, entity: b.entity, anchor: { point: null, plot: null, ...b.anchor }, variant: b.variant, status: "working", messages: [{ author: "engineer", ts: now(), text: b.text, kind: "comment", ref: "" }] }; threads.push(t); return json(t); }
      if (u.endsWith("/ask")) { const t = { id: "t999", entity: b.entity || "design:knuckle-one", anchor: { point: null, plot: null }, variant: b.variant, status: "working", messages: [{ author: "engineer", ts: now(), text: b.text, kind: "comment", ref: "" }] }; threads.push(t); return json({ job: "j1", thread: "t999" }); }
      if (u === "api/designs") { index.push({ design: "elbow", title: "elbow", head: "head0001", brief: b.brief, draft: true, variants: [{ id: "head0001", title: "", parent: "", created: "", status: "accepted", built: false }] }); return json({ design: "elbow", job: "j3" }); }
      if (u.endsWith("/build")) return json({ job: "j2", variant: "v2" });
      if (u.endsWith("/reject")) return json({ error: "this version is still being built" }, 409);
      return json({});
    });
    return;
  }
  if (u === "data/knuckle-one/threads.json") return json(threads);
  if (u === "data/mower/threads.json") return json(aboutRobot);
  if (u === "data/index.json") return json(index);
  // the fixture holds only joints, so a robot is made of one of them: its numbers, without its files
  if (u === "data/mower/v1/manifest.json") return json({ ...JSON.parse(readFileSync(join(DIST, "data/knuckle-one/v1/manifest.json"), "utf8")), design: "mower", kind: "robot", files: {} });
  // and one with its files: the same joint, called a robot, so that there is something to look at
  if (u === "data/mole/v1/manifest.json") return json({ ...JSON.parse(readFileSync(join(DIST, "data/knuckle-one/v1/manifest.json"), "utf8")), design: "mole", kind: "robot" });
  if (u === "data/mole/threads.json") return json([]);
  const f = normalize(join(DIST, u.replace(/^data\/mole\//, "data/knuckle-one/") || "index.html"));
  if (!f.startsWith(DIST) || !existsSync(f) || !statSync(f).isFile()) { r.statusCode = 404; return r.end(); }
  r.setHeader("content-type", MIME[extname(f)] ?? "application/octet-stream");
  createReadStream(f).pipe(r);
});
await new Promise((ok) => srv.listen(0, "127.0.0.1", ok));
const base = `http://127.0.0.1:${srv.address().port}/knuckle/`;

// ------------------------------------------------------------------ helpers
let failed = 0;
const errors = [];
async function step(name, f) {
  try { await f(); console.log(`ok    ${name}`); }
  catch (e) { failed++; console.log(`FAIL  ${name}\n      ${String(e.message ?? e).split("\n").slice(0, 3).join("\n      ")}`); }
}
const must = (v, why) => { if (!v) throw new Error(why); };
const browser = await launch();
async function open(hash = "", opts = {}) {
  const c = await browser.newContext({ viewport: { width: 1440, height: 900 }, colorScheme: "light", reducedMotion: "reduce", ...opts });
  const p = await c.newPage();
  p.setDefaultTimeout(20000);
  p.on("pageerror", (e) => errors.push(e.message));
  p.on("console", (m) => { if (m.type() === "error" && !/404|409|Failed to load resource/.test(m.text())) errors.push(m.text().slice(0, 300)); });
  await p.goto(base + hash);
  await p.waitForSelector(".verdict-word");
  return p;
}
const shot = async (p, name) => { if (OUT) await p.screenshot({ path: join(OUT, `${name}.png`) }); };
const ready = (p) => p.waitForSelector(".stage-ctl");

// ------------------------------------------------------------------ live server
{
  const p = await open();
  await step("verdict names the failing check", async () => { const t = await p.textContent(".verdict"); must(/Don't build yet/i.test(t) && /Sun tooth/.test(t), t); });
  await step("the band and the checks panel count the same, and a warning is not a pass", async () => {
    const m = JSON.parse(readFileSync(join(DIST, "data/knuckle-one/v1/manifest.json"), "utf8")).checks.filter((c) => c.id !== "check:pack.release"), want = `${m.filter((c) => c.status === "pass").length} of ${m.length}`;
    must((await p.textContent(".verdict-n")).includes(want), `band does not say ${want}`);
    await p.click(".verdict-go"); const t = await p.textContent(".panel-body p"); must(t.includes(want), `panel: ${t.slice(0, 60)}, wanted ${want}`);
    await p.click(".panel-tabs .close");
  });
  await step("the example data say that they are examples", async () => must(/not a real design/.test(await p.textContent(".example")), "no label"));
  await step("3D model loads and a click picks a part", async () => {
    await ready(p);
    const b = await p.locator(".stage canvas").boundingBox();
    let sel = "";
    for (const dy of [0.36, 0.42, 0.5, 0.6]) { await p.mouse.move(b.x + b.width / 2, b.y + b.height * dy); await p.mouse.click(b.x + b.width / 2, b.y + b.height * dy); await p.waitForTimeout(250); sel = new URL(p.url()).hash; if (/sel=(part|module|wire):/.test(sel)) break; }
    must(/sel=(part|module|wire):/.test(sel), `nothing picked: ${sel}`);
    must(await p.locator(".who h2").count(), "panel did not open");
  });
  await step("a comment lands on the point that was clicked", async () => {
    await p.fill(".panel .composer textarea", "Does this need a fillet?");
    await p.click(".panel .composer button.solid");
    await p.waitForSelector(".thread .msg.engineer:has-text('fillet')");
    const c = calls.findLast((x) => x.path.endsWith("/threads"));
    must(c?.body.anchor?.point?.length === 3 && c.body.variant === "v1", JSON.stringify(c));
  });
  await shot(p, "picked");
  await step("knock-on list and map", async () => {
    await p.goto(`${base}#/knuckle-one/v1/overview?sel=param:reducer.face_mm`);
    await p.waitForSelector(".who h2:has-text('Gear width')");
    await p.click(".panel-tabs button:has-text('Knock-on')");
    const n = Number(await p.textContent(".ko-tally b"));
    must(n > 3, `only ${n} parts depend on the gear width`);
    must(await p.locator(".slab-moves").count(), "the stack shows no affected layer");
    await shot(p, "knock");
    await p.click("button:has-text('Open the map')");
    await p.waitForSelector(".komap .node.me");
    must(await p.locator(".komap path").count() > 10, "no lines on the map");
    await shot(p, "map");
    await p.keyboard.press("Escape");
    must(!(await p.locator(".map-sheet").count()), "Escape does not close the map");
  });
  await step("prompt asks about the selection and the answer streams in", async () => {
    await p.keyboard.press("Escape");
    await p.goto(`${base}#/knuckle-one/v1/overview?sel=check:thermal.winding`);
    await p.waitForSelector(".prompt-about");
    await p.locator(".verdict-go").focus();
    await p.keyboard.press("/");
    await p.keyboard.type("Can we run it cooler?");
    await p.keyboard.press("Enter");
    await p.waitForSelector(".thread .msg.engineer:has-text('cooler')");
    const c = calls.findLast((x) => x.path.endsWith("/ask"));
    must(c.body.entity === "check:thermal.winding", JSON.stringify(c));
    send({ type: "job", job: "j1", kind: "agent", thread: "t999", state: "running" });
    send({ type: "agent", job: "j1", thread: "t999", kind: "start" });
    send({ type: "agent", job: "j1", thread: "t999", kind: "tool", name: "run_study" });
    await p.waitForSelector(".working:has-text('run study')");
    send({ type: "agent", job: "j1", thread: "t999", kind: "text", text: "Open the shell a little more, see part:motor_shell" });
    await p.waitForSelector(".msg-text .k-link:has-text('Vented motor shell')");
    const t = threads.find((x) => x.id === "t999"); t.status = "answered"; t.messages.push({ author: "knuckle", ts: new Date().toISOString(), text: "Open the shell a little more.", kind: "explain", ref: "" });
    send({ type: "thread", thread: "t999", what: "message" });
    await p.waitForSelector(".thread .msg-by:has-text('Explains')");
  });
  await step("build strip follows a running build", async () => {
    send({ type: "job", job: "j2", kind: "build", variant: "v2", state: "running" });
    send({ type: "stage", job: "j2", variant: "v2", stage: "size", state: "cached", seconds: 1.3 });
    send({ type: "stage", job: "j2", variant: "v2", stage: "mechanics", state: "running" });
    send({ type: "log", job: "j2", stage: "mechanics", text: "ring gear, front half" });
    await p.waitForSelector(".strip-say[data-live]:has-text('Parts')");
    await p.click(".strip-bar");
    await p.waitForSelector(".joblog:has-text('front half')");
    await shot(p, "building");
    send({ type: "stage", job: "j2", variant: "v2", stage: "mechanics", state: "failed", error: "ring and planet overlap by 0.4 mm3" });
    send({ type: "job", job: "j2", kind: "build", variant: "v2", state: "failed", error: "ring and planet overlap by 0.4 mm3" });
    await p.waitForSelector(".notice.bad-n:has-text('overlap')");
    await p.click(".strip-bar");
  });
  await step("compare, then accept; a refusal is shown in words", async () => {
    await p.goto(`${base}#/knuckle-one/v2/overview?vs=v1`);
    await p.waitForSelector(".cmp-sum:has-text('no longer fails')");
    await p.click(".sheet .acts button:has-text('Accept')");
    await p.waitForTimeout(300);
    must(calls.some((x) => x.path === "api/designs/knuckle-one/variants/v2/accept"), "accept was not sent");
    await p.click(".sheet .acts button:has-text('Reject')");
    await p.waitForSelector(".notice:has-text('still being built')");
  });
  await step("better and worse are words in the comparison, no colour of a check", async () => must(await p.locator(".ba td.bad small:text-is('worse')").count(), "no word for worse"));
  await step("the version menu gives the focus back", async () => {
    await p.goto(`${base}#/knuckle-one/v1/overview`); await p.focus(".vsw-now"); await p.keyboard.press("Enter"); await p.waitForSelector(".vsw-menu"); await p.keyboard.press("Escape");
    must(await p.evaluate(() => document.activeElement?.classList.contains("vsw-now")), "the focus is lost");
  });
  await step("from a joint to a robot in the version menu: a view that the robot does not have leads to its layer, or to the overview", async () => {
    index.push({ design: "mower", title: "Mower", head: "v1", kind: "robot", variants: [{ id: "v1", title: "", parent: "", created: "", status: "accepted" }] });
    for (const [from, to] of [["mechanics", "reducer"], ["broke/stuck", "overview"], ["cap", "cap"]]) {
      await p.goto(`${base}#/knuckle-one/v1/${from}`); await p.reload(); await p.click(".vsw-now"); await p.click(".vsw-pick:has-text('Mower')");
      await p.waitForURL(new RegExp(`#/mower/v1/${to}$`), { timeout: 5000 }).catch(() => must(false, `${from} ends at ${p.url()}`));
      await p.waitForSelector(to === "overview" ? ".ov" : `.head[data-layer=${to}]`);
      must(!(await p.locator("text=There is no view called").count()), `${from}: no such view`);
    }
    // the server cannot answer for a robot: the page must not keep asking it
    must(!calls.some((c) => JSON.stringify(c).includes("mower")), "the page asks the server about the robot");
  });
  await step("a comment on a robot is kept, from the bar and from the panel, it is there after a reload, and nobody is asked to answer", async () => {
    await p.goto(`${base}#/mower/v1/overview`); await p.waitForSelector(".ov");
    await p.fill(".prompt textarea", "Can it be smaller?"); await p.click(".prompt-go");
    await p.waitForSelector(".thread .msg.engineer:has-text('smaller')");
    await p.goto(`${base}#/mower/v1/overview?sel=part:sun`); await p.waitForSelector(".panel .composer textarea");
    must(/Claude reads your comments/.test(await p.textContent(".panel .composer")), "it does not say what happens to a comment");
    await p.fill(".panel .composer textarea", "Too thin?"); await p.click(".panel .composer button.solid");
    await p.waitForSelector(".thread .msg.engineer:has-text('thin')");
    must(!(await p.locator(".working").count()), "it pretends that somebody is working on an answer");
    await p.reload(); await p.waitForSelector(".thread .msg.engineer:has-text('thin')");
    const about = calls.filter((c) => c.path.includes("mower"));
    must(about.length === 2 && about.every((c) => c.path === "api/designs/mower/threads" && c.body.variant === "v1") && about[0].body.entity === "design:mower", JSON.stringify(about));
    must(await p.locator(".lockline button, .panel button:has-text('Lock this value')").evaluateAll((b) => b.every((x) => x.disabled)), "it offers to lock a value of the robot");
    index.pop();
  });
  await step("a robot opens in one piece with its problems glowing: a dot says what is wrong, a tap takes it apart, then a tap on a part selects it", async () => {
    index.push({ design: "mole", title: "Mole", head: "v1", kind: "robot", variants: [{ id: "v1", title: "", parent: "", created: "", status: "accepted" }] });
    const p = await open("#/mole/v1/overview");
    await p.waitForSelector(".ov-spot"); await p.waitForTimeout(800);
    const button = p.locator(".ctl-split"), slider = p.locator(".ctl-pull input"), says = () => button.textContent(), light = () => p.evaluate(() => { const c = document.querySelector(".stage-glow canvas"); return c.getContext("2d").getImageData(0, 0, c.width, c.height).data.reduce((n, v, i) => n + (i % 4 === 3 && v > 20 ? 1 : 0), 0); });
    must((await says()) === "Take it apart" && (await slider.inputValue()) === "0", "it does not open in one piece");
    must((await light()) > 100, "nothing glows");
    await p.locator(".ov-spot").first().click(); await p.locator(".ov-trouble li button").first().waitFor();
    must(!/sel=/.test(p.url()) && (await says()) === "Take it apart", "a dot does more than say what is wrong");
    await p.locator(".ov-trouble li button").first().click(); await p.waitForURL(/sel=check/); await p.keyboard.press("Escape"); await p.click(".ov-trouble-x");
    // somewhere on the model where no dot is
    const free = () => p.evaluate(() => { const c = document.querySelector(".stage-cv canvas").getBoundingClientRect(); const out = []; for (let y = 0.2; y < 0.8; y += 0.05) for (let x = 0.3; x < 0.8; x += 0.05) { const X = c.left + x * c.width, Y = c.top + y * c.height; if (document.elementFromPoint(X, Y)?.closest(".stage-cv")) out.push([X, Y]); } return out; });
    for (const [x, y] of await free()) { await p.mouse.click(x, y); await p.waitForTimeout(60); if ((await says()) !== "Take it apart") break; }
    must((await says()) === "Put it together" && Number(await slider.inputValue()) > 0.2, "a tap does not take it apart");
    must(!/sel=/.test(p.url()), "the tap that takes it apart also selects a part");
    await p.waitForTimeout(1800); must(!(await p.locator(".ov-spot").count()) && !(await light()), "the glow stays when it is apart");
    for (const [x, y] of await free()) { await p.mouse.click(x, y); await p.waitForTimeout(60); if (/sel=/.test(p.url())) break; }
    must(/sel=(part|module)/.test(p.url()) && (await says()) === "Put it together", "apart, a tap on a part does not select it");
    await p.keyboard.press("Escape"); await button.click(); await p.waitForSelector(".ov-spot");
    must((await says()) === "Take it apart", "it does not go together again");
    // on a phone the bar at the bottom covers neither the button nor the end of the list of problems
    await p.setViewportSize({ width: 412, height: 839 }); await p.waitForSelector(".stage-apart"); await p.waitForTimeout(700);
    const box = (q) => p.locator(q).first().evaluate((e) => { const b = e.getBoundingClientRect(); return { top: b.top, bottom: b.bottom }; }), bar = (await box(".prompt")).top;
    must((await box(".stage-apart")).bottom <= bar, "the bar covers the button that takes it apart");
    await p.locator(".ov-spot").first().click(); await p.waitForSelector(".ov-trouble-in");
    await p.locator(".ov-trouble-in").evaluate((e) => { e.querySelector("li").insertAdjacentHTML("afterend", e.querySelector("li").outerHTML.repeat(12)); e.scrollTop = 1e5; });
    const card = await box(".ov-trouble"), end = await p.locator(".ov-trouble li").last().boundingBox();
    must(card.bottom <= bar && end.y + end.height <= card.bottom, "the end of a long list of problems cannot be read");
    await p.context().close(); index.pop();
  });
  await step("keys: 3 opens the gears, 0 goes home, Escape lets go", async () => {
    await p.goto(`${base}#/knuckle-one/v1/overview`);
    await p.waitForSelector(".ov");
    await p.locator(".verdict-go").focus();
    await p.keyboard.press("3"); await p.waitForSelector(".head[data-layer=reducer]");
    await p.keyboard.press("0"); await p.waitForSelector(".ov");
  });
  await step("a click on a plot pins a comment there", async () => {
    await p.goto(`${base}#/knuckle-one/v1/kit`);
    const plot = p.locator("[data-entity='plot:step.velocity'] .plot");
    await plot.scrollIntoViewIfNeeded();
    const b = await plot.boundingBox();
    await p.mouse.move(b.x + b.width * 0.5, b.y + b.height * 0.5); await p.mouse.click(b.x + b.width * 0.5, b.y + b.height * 0.5);
    await p.waitForSelector("[data-entity='plot:step.velocity'] .pin.live");
    must(/sel=plot:step\.velocity/.test(p.url()), p.url());
    await shot(p, "kit");
  });
  await step("cut open, see through and turning gears draw without errors", async () => {
    await p.goto(`${base}#/knuckle-one/v1/overview`);
    await ready(p);
    await p.click(".ctl-row button:has-text('Cut open')"); await p.waitForTimeout(700); await shot(p, "cut");
    await p.click(".ctl-row button:has-text('Turn gears')"); await p.waitForTimeout(700); await p.click(".ctl-row button:has-text('Stop gears')");
    await p.click(".ctl-row button:has-text('See through')"); await p.waitForTimeout(500); await shot(p, "xray");
  });
  await step("a skin changes at once and keeps the page, the selection and the 3D scene", async () => {
    await p.goto(`${base}#/knuckle-one/v1/overview?sel=part:sun`);
    await ready(p);
    await p.evaluate(() => { document.querySelector(".stage canvas").dataset.same = "1"; });
    for (const s of ["Poster", "Zine", "Slash"]) {
      await p.click(".look-box > .foot-btn"); await p.click(`.look-skins button:has-text('${s}')`); await p.keyboard.press("Escape");
      must(await p.evaluate((s) => document.documentElement.dataset.skin === s.toLowerCase(), s), `${s} is not on`);
      must(await p.locator(".stage canvas[data-same]").count() === 1, "the 3D scene was made again");
      must(/sel=part:sun/.test(p.url()) && await p.locator(".who h2").count(), "the selection was lost");
    }
  });
  await step("quiet is remembered and stops the theatre", async () => {
    await p.click(".look-box > .foot-btn"); await p.click(".look-more button:has-text('Quiet')"); await p.keyboard.press("Escape");
    await p.reload(); await p.waitForSelector(".verdict-word");
    must(await p.evaluate(() => "quiet" in document.documentElement.dataset), "forgotten after a reload");
    await p.click(".look-box > .foot-btn"); await p.click(".look-more button:has-text('Quiet')"); await p.keyboard.press("Escape");
  });
  await step("what broke: from a symptom to a swap with its part lit, and a clear page when there is no plan", async () => {
    await p.goto(`${base}#/knuckle-one/v1/broke`);
    await p.click(".br-sym:has-text('clicks under load')");
    await p.waitForSelector(".br-faults [aria-selected=true]:has-text('Sun gear')");
    must(/18 min/.test(await p.textContent(".br-nums")), "no minutes");
    await p.click(".br-faults button:has-text('planet bearing')");
    must(/~planet-bearing/.test(p.url()), p.url());
    await shot(p, "broke");
    await p.goto(`${base}#/knuckle-one/v2/broke`);
    await p.waitForSelector(".k-empty:has-text('no repair plan')");
  });
  await step("every layer has a page, and the failing tooth heads Gears and Strength", async () => {
    for (const v of ["mechanics", "strength"]) {
      await p.goto(`${base}#/knuckle-one/v1/${v}`);
      await p.waitForSelector(".page .mb-row.fail:has-text('at most 9.6 MPa')");
    }
    for (const v of ["electronics", "build"]) { await p.goto(`${base}#/knuckle-one/v1/${v}`); await p.waitForSelector(".page .k-h2"); }
    must(!(await p.locator(".k-empty:has-text('stopped with an error')").count()), "a page crashed");
  });
  await step("data that are missing are unknown, never a pass and never “undefined”", async () => {
    await p.goto(`${base}#/knuckle-one/v1/mechanics`); await p.waitForSelector(".k-empty:has-text('Nobody has looked for collisions') .k-stat.unknown");
    must(!/undefined|NaN/.test(await p.innerText(".main")), "the page says undefined");
  });
  await step("a selected part that sits inside is shown on top of the joint, and the picture says so", async () => {
    await p.goto(`${base}#/knuckle-one/v1/overview?sel=part:sun`); await ready(p); await p.waitForSelector(".stage-inside:not([hidden])");
  });
  await step("virtual joint: a tick and a full second to arm, a new skin changes nothing, Escape disarms", async () => {
    await p.goto(`${base}#/knuckle-one/v1/hardware`);
    await p.click("button:has-text('Use the virtual joint')");
    const word = () => p.textContent(".hw-say b"), arm = p.locator(".hw-arm");
    await p.waitForSelector(".hw-say b:has-text('Disarmed')"); must(await arm.isDisabled(), "it arms without the tick");
    await p.check(".hw-check input"); await arm.scrollIntoViewIfNeeded(); const b = await arm.boundingBox();
    await p.mouse.move(b.x + 40, b.y + 20); await p.mouse.down(); await p.waitForTimeout(300); await p.mouse.up(); await p.waitForTimeout(300);
    must(/Disarmed/.test(await word()), "a short press armed it");
    await p.mouse.down(); await p.waitForSelector(".hw-say b:text-is('Armed')"); await p.mouse.up();
    await p.click(".look-box > .foot-btn"); await p.click(".look-skins button:has-text('Zine')"); await p.click(".look-box > .foot-btn"); await p.waitForTimeout(400);
    must((await word()) === "Armed", "a new skin disarmed it");
    await p.evaluate(() => document.activeElement?.blur()); await p.keyboard.press("Escape"); await p.waitForSelector(".hw-say b:has-text('Disarmed')");
    await p.click(".look-box > .foot-btn"); await p.click(".look-skins button:has-text('Slash')"); await p.keyboard.press("Escape");
  });
  await step("one prompt orders a new joint and the page waits for it", async () => {
    await p.click(".prompt-mode button:has-text('New joint')");
    await p.fill(".prompt textarea", "An elbow for a desk lamp, 1 Nm, silent, 12 V");
    await p.click(".prompt-go");
    await p.waitForSelector(".making .k-lead:has-text('desk lamp')");
    must(/#\/elbow\//.test(p.url()), p.url());
    send({ type: "stage", design: "elbow", job: "j3", stage: "size", state: "running" });
    await p.waitForSelector(".strip-say:has-text('Sizing')");
    await shot(p, "making");
  });
  await p.context().close();
}
// ------------------------------------------------------------------ static files only
live = false;
{
  const p = await open("#/knuckle-one/v1/overview?sel=part:sun", { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  await step("without a server: readable, and it says why it cannot answer", async () => {
    await p.waitForSelector(".panel .composer textarea[disabled]");
    must(await p.locator(".prompt textarea[disabled]").count(), "prompt is not disabled");
    must(/Nothing has run on real hardware yet/.test(await p.textContent(".strip-real")), "it does not say that nothing ran on hardware");
  });
  await step("phone: the example says that it is one", async () => must(await p.isVisible(".example"), "no label"));
  await step("phone: the stack opens as a poster and leads to a layer", async () => {
    await p.click(".panel-tabs .close");
    await p.click(".band-stack"); await p.waitForSelector(".stack-full .slab .word text"); await p.waitForTimeout(300); await shot(p, "stack-phone");
    await p.click(".stack-full [data-slab=board]"); await p.waitForSelector(".head[data-layer=board]");
    must(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "page scrolls sideways");
    must(!(await p.locator("[data-hot]").count()), "the tap left a layer lit");
  });
  await p.context().close();
}
await browser.close(); srv.close(); srv.closeAllConnections?.();
if (errors.length) { failed++; console.log(`FAIL  ${errors.length} browser errors`); [...new Set(errors)].slice(0, 8).forEach((e) => console.log(`      ${e}`)); }
console.log(failed ? `${failed} failed` : "all good");
process.exit(failed ? 1 : 0);
