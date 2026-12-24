/** How smooth is it on this machine's graphics chip? Prints numbers, judges nothing.
 *  node scripts/fps.mjs [width] [height] [pixelRatio]      env: SKINS=slash,poster,zine  DIST=build folder  VIEW=motor
 *  1. first visit: time to the first picture of the joint, and the long tasks on the way
 *  2. gears turning on the overview (sliced), then cut open; with the frame limiter off, so numbers above 60 are headroom
 *  3. page changes with the limiter on: every frame gap over 20 ms counts as dropped frames */
import { launch, serve } from "./shots.mjs";
const [w = 1440, h = 900, dpr = 1] = process.argv.slice(2).map(Number), VIEW = process.env.VIEW ?? "motor";
const srv = await serve();
const gaps = (p, ms) => p.evaluate((ms) => new Promise((ok) => { const g = [], t0 = performance.now(); let last = t0; const f = (t) => { g.push(t - last); last = t; if (t - t0 < ms) requestAnimationFrame(f); else { g.shift(); g.sort((a, b) => a - b); const sum = g.reduce((a, b) => a + b, 0); ok({ fps: Math.round((1000 * g.length) / sum), median_ms: +g[g.length >> 1].toFixed(1), p95_ms: +g[Math.floor(g.length * 0.95)].toFixed(1), worst_ms: Math.round(g.at(-1)), over20: g.filter((x) => x > 20).length, frames: g.length }); } }; requestAnimationFrame(f); }), ms);
const open = async (b, skin) => {
  const c = await b.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: dpr });
  await c.addInitScript((k) => { localStorage.setItem("ks-skin", k); window.__long = []; new PerformanceObserver((l) => l.getEntries().forEach((e) => window.__long.push([Math.round(e.startTime), Math.round(e.duration)]))).observe({ entryTypes: ["longtask"] }); }, skin);
  const p = await c.newPage(); await p.goto(srv.url); await p.waitForSelector(".stage-ctl", { timeout: 60000 });
  return p;
};
const free = "--disable-frame-rate-limit --disable-gpu-vsync";
for (const skin of (process.env.SKINS ?? "slash").split(",")) {
  delete process.env.CHROME_ARGS;
  let b = await launch(), p = await open(b, skin);
  console.log(`\n${skin}, ${w}x${h}@${dpr}`);
  console.log("joint on screen after", await p.evaluate(() => Math.round(performance.now())), "ms");
  await p.waitForTimeout(7000);
  console.log("long tasks [start, ms]", JSON.stringify(await p.evaluate(() => window.__long)));
  for (const [to, tag] of [[VIEW, "first visit "], ["overview", "back home   "], [VIEW, "second visit"], ["reducer", "other, first"], [VIEW, "third visit "]]) {
    await p.evaluate(() => { window.__long.length = 0; });
    const m = gaps(p, 1300); await p.evaluate((v) => { const s = location.hash.split("?")[0].split("/"); s[3] = v; location.hash = s.slice(0, 4).join("/"); }, to);
    console.log(tag, JSON.stringify(await m), "long", JSON.stringify(await p.evaluate(() => window.__long.map((x) => x[1])))); await p.waitForTimeout(1800);
  }
  await b.close();
  process.env.CHROME_ARGS = free; b = await launch(); p = await open(b, skin); await p.waitForTimeout(6000);
  await p.click("button:has-text('Turn gears')"); console.log("turning, sliced   ", JSON.stringify(await gaps(p, 3000)));
  await p.click("button:has-text('Cut open')"); await p.waitForTimeout(500); console.log("turning, cut open ", JSON.stringify(await gaps(p, 3000)));
  await b.close();
}
srv.close();
