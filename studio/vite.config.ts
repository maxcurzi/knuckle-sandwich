/** Relative base, so the same build works at /, under /knuckle/ and from any static host.
 *
 *  Data: the studio reads data/index.json next to index.html. While developing and when building, that folder is
 *    1. $KNUCKLE_DATA                      if set
 *    2. ../build                           if the pipeline has published something (it has an index.json)
 *    3. fixture/data                       otherwise: example data, and the studio says so on every screen
 *  `npm run build` copies the folder of 1 or 3 into dist/data. It never copies 2: the server mounts ../build at data/ itself, and a stale copy
 *  would only confuse. For a static export with real data run KNUCKLE_DATA=../build npm run build.  KNUCKLE_DATA=none builds without data.
 */
import { createReadStream, cpSync, existsSync, statSync } from "node:fs";
import { dirname, extname, join, normalize, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

const here = dirname(fileURLToPath(import.meta.url));
const real = resolve(here, "../build");
const env = process.env.KNUCKLE_DATA;
const DATA = env === "none" ? null : env ? resolve(env) : existsSync(join(real, "index.json")) ? real : join(here, "fixture/data");
const MIME: Record<string, string> = { ".json": "application/json", ".glb": "model/gltf-binary", ".svg": "image/svg+xml", ".zip": "application/zip", ".csv": "text/csv", ".png": "image/png" };

function data(): Plugin {
  let out = "dist";
  return {
    name: "knuckle-data",
    configResolved(c) { out = resolve(c.root, c.build.outDir); },
    configureServer(s) {
      s.config.logger.info(`  data: ${DATA ?? "none"}`);
      s.middlewares.use((req, res, next) => {
        const m = /^\/data\/([^?]*)/.exec(req.url ?? "");
        if (!m || !DATA) return next();
        const f = normalize(join(DATA, decodeURIComponent(m[1])));
        if (!f.startsWith(DATA) || !existsSync(f) || !statSync(f).isFile()) { res.statusCode = 404; res.end(); return; }
        res.setHeader("content-type", MIME[extname(f)] ?? "application/octet-stream");
        res.setHeader("cache-control", "no-cache");
        createReadStream(f).pipe(res);
      });
    },
    closeBundle() {
      if (!DATA || !existsSync(DATA) || (DATA === real && !env)) return;
      cpSync(DATA, join(out, "data"), { recursive: true });
      this.info?.(`copied data from ${DATA}`);
    },
  };
}

export default defineConfig({
  base: "./",
  plugins: [react(), data()],
  server: { proxy: process.env.KNUCKLE_API ? { "/api": { target: process.env.KNUCKLE_API, changeOrigin: true } } : undefined },
  build: { outDir: "dist", emptyOutDir: true, target: "es2022", sourcemap: false, chunkSizeWarningLimit: 1200, rollupOptions: { output: { manualChunks: (id: string) => (id.includes("node_modules/three") ? "three" : undefined) } } },
  worker: { format: "es" },
});
