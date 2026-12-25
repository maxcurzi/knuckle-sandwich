/** Screenshots of the built studio at laptop and phone size in both themes, plus every console error on the way.
 *
 *  node scripts/shots.mjs [outDir] [name=hash ...]     e.g.  node scripts/shots.mjs /var/tmp/shots gears=#/knuckle-one/v1/reducer
 *  Uses the graphics chip through EGL (no display needed); SOFT=1 renders in software where there is none.
 *  Env: ONLY=laptop-light,phone-dark   SKINS=slash,poster,zine (default: slash)   QUIET=1   WAIT=ms   DIST=another build folder   DPR=2
 *  Serves the fixture build (npm run build:fixture) below /knuckle/ on a free port, so the relative base path is tested at the same time.
 */
import { createReadStream, existsSync, mkdirSync, statSync } from "node:fs";
import { createServer } from "node:http";
import { dirname, extname, join, normalize, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const here = dirname(fileURLToPath(import.meta.url));
const DIST = resolve(process.env.DIST ?? join(here, "../../.cache/studio-fixture"));
const MIME = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".glb": "model/gltf-binary" };
export function serve(dir = DIST, prefix = "/knuckle/") {
  const s = createServer((q, r) => {
    const u = decodeURIComponent((q.url ?? "").split("?")[0]);
    if (!u.startsWith(prefix)) { r.statusCode = 404; return r.end(); }
    let f = normalize(join(dir, u.slice(prefix.length) || "index.html"));
    if (!f.startsWith(dir) || !existsSync(f) || !statSync(f).isFile()) { r.statusCode = 404; return r.end("missing"); }
    r.setHeader("content-type", MIME[extname(f)] ?? "application/octet-stream");
    createReadStream(f).pipe(r);
  });
  return new Promise((ok) => s.listen(0, "127.0.0.1", () => ok({ url: `http://127.0.0.1:${s.address().port}${prefix}`, close: () => s.close() })));
}
export const launch = () => chromium.launch({ executablePath: process.env.CHROME ?? "/usr/bin/google-chrome", args: process.env.SOFT ? ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] : ["--use-angle=gl-egl", "--ignore-gpu-blocklist", "--enable-gpu", ...(process.env.CHROME_ARGS?.split(" ") ?? [])] });
export const SIZES = { laptop: { width: 1440, height: 900 }, small: { width: 1280, height: 720 }, phone: { width: 390, height: 844 } };

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const out = resolve(process.argv[2] ?? join(here, "../../.cache/shots"));
  const pages = process.argv.slice(3).map((a) => { const i = a.indexOf("="); return [a.slice(0, i), a.slice(i + 1)]; });
  if (!pages.length) pages.push(["overview", ""], ["gears", "#/knuckle-one/v1/reducer"], ["talk", "#/knuckle-one/v1/overview?sel=param:reducer.face_mm"], ["compare", "#/knuckle-one/v2/overview?vs=v1"]);
  mkdirSync(out, { recursive: true });
  const only = process.env.ONLY?.split(",");
  const srv = await serve(), b = await launch();
  let bad = 0;
  for (const skin of (process.env.SKINS ?? "slash").split(",")) for (const [dev, viewport] of Object.entries(SIZES)) for (const theme of ["light", "dark"]) {
    if (only ? !only.includes(`${dev}-${theme}`) : dev === "small") continue;
    const c = await b.newContext({ viewport, colorScheme: theme, deviceScaleFactor: Number(process.env.DPR ?? 1), hasTouch: dev === "phone", isMobile: dev === "phone" });
    await c.addInitScript(([k, q]) => { try { localStorage.setItem("ks-skin", k); if (q) localStorage.setItem("ks-quiet", "1"); } catch { /* */ } }, [skin, process.env.QUIET ?? ""]);
    for (const [name, hash] of pages) {
      const p = await c.newPage();
      p.on("console", (m) => { if (["error", "warning"].includes(m.type()) && !/GPU stall|swiftshader|api\/health|404/i.test(m.text())) { bad++; console.log(`[${name} ${dev} ${theme}] ${m.type()}: ${m.text().slice(0, 300)}`); } });
      p.on("pageerror", (e) => { bad++; console.log(`[${name} ${dev} ${theme}] ERROR ${e.message}`); });
      await p.goto(srv.url + hash);
      await p.waitForTimeout(Number(process.env.WAIT ?? 2500));
      const over = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
      if (over > 0) { bad++; console.log(`[${skin} ${name} ${dev} ${theme}] page is ${over}px too wide`); }
      await p.screenshot({ path: join(out, `${skin}-${name}-${dev}-${theme}.png`) });
      await p.close();
    }
    await c.close();
  }
  await b.close(); srv.close();
  console.log(bad ? `${bad} problems` : "no console errors", "->", out);
}
