/** Frames per second of the 3D stage on this machine's graphics chip, with the frame limiter off: gears turning, then cut open and turning.
 *  node scripts/fps.mjs [width] [height] [pixelRatio] */
import { launch, serve } from "./shots.mjs";
process.env.CHROME_ARGS = "--disable-frame-rate-limit --disable-gpu-vsync";
const [w = 1440, h = 900, dpr = 2] = process.argv.slice(2).map(Number);
const srv = await serve(), b = await launch();
const c = await b.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: dpr }), p = await c.newPage();
await p.goto(srv.url);
await p.waitForSelector(".stage-ctl");
await p.waitForTimeout(2500);
const chip = await p.evaluate(() => { const g = document.createElement("canvas").getContext("webgl2"); return g.getParameter(g.getExtension("WEBGL_debug_renderer_info").UNMASKED_RENDERER_WEBGL); });
const run = () => p.evaluate(() => new Promise((ok) => { const g = []; let last = performance.now(), n = 0; const f = (t) => { g.push(t - last); last = t; if (++n < 240) requestAnimationFrame(f); else { g.sort((a, b) => a - b); const cv = document.querySelector(".stage canvas"); ok({ fps: Math.round(1000 / (g.reduce((a, b) => a + b) / g.length)), worst5pct_ms: Math.round(g[Math.floor(g.length * 0.95)] * 10) / 10, canvas: `${cv.width}x${cv.height}` }); } }; requestAnimationFrame(f); }));
console.log(chip);
await p.click("button:has-text('Turn gears')");
console.log("turning          ", JSON.stringify(await run()));
await p.click("button:has-text('Cut open')");
console.log("cut open, turning", JSON.stringify(await run()));
await b.close(); srv.close();
