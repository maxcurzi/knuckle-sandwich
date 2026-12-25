"""Turn a built studio into a folder that any plain web page host can serve, also one that takes only text, fonts and pictures.

    npm run build && python3 scripts/page.py dist ../build/page --title "Knuckle One" --about "What the page shows, in two to four sentences."

What changes: 3D models travel as JSON (src/stage/glb.ts reads both), file names lose their hash so that an update replaces files instead of piling them up,
and WebAssembly and source maps stay behind. Prints the list of files as JSON.
"""
from __future__ import annotations

import argparse
import base64
import html
import json
import re
import shutil
import sys
from pathlib import Path


def models_as_json(out: Path) -> None:
    for glb in out.rglob("*.glb"):
        as_json = glb.with_name(glb.name + ".json")
        as_json.write_text(json.dumps({"glb": base64.b64encode(glb.read_bytes()).decode()}))
        for manifest in (p / "manifest.json" for p in glb.parents if (p / "manifest.json").is_file()):
            m = json.loads(manifest.read_text())
            rel = str(glb.relative_to(manifest.parent))
            m["files"] = {k: (v + ".json" if v == rel else v) for k, v in m["files"].items()}
            manifest.write_text(json.dumps(m, separators=(",", ":")))
        glb.unlink()


def short_names(out: Path) -> None:
    assets, names = out / "assets", {}
    for kind in ("js", "css", "woff2"):
        for i, f in enumerate(sorted(assets.glob(f"*.{kind}")), 1):
            names[f.name] = f"{i}.{kind}"
    for f in [*assets.glob("*.js"), *assets.glob("*.css"), out / "index.html"]:
        text = f.read_text()
        for old, new in names.items():
            text = text.replace(old, new)
        f.write_text(text)
    for old, new in names.items():
        (assets / old).rename(assets / new)


def head(out: Path, title: str, about: str) -> None:
    page = out / "index.html"
    text = page.read_text().replace("<!doctype html>", "<!DOCTYPE html>").replace(", viewport-fit=cover", "")
    text = re.sub(r'<meta name="description"[^>]*>\s*', "", text)
    words = f'<title>{html.escape(title)}</title>\n    <meta name="claude:search" content="{html.escape(about)}">'
    page.write_text(re.sub(r"<title>.*?</title>", lambda _: words, text))


def main() -> None:
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("site", type=Path)
    a.add_argument("out", type=Path)
    a.add_argument("--title", required=True)
    a.add_argument("--about", required=True, help="under 600 characters")
    o = a.parse_args()
    if len(o.about) >= 600:
        a.error(f"--about has {len(o.about)} characters, 599 at most")
    if o.out.exists() and any(o.out.iterdir()) and not (o.out / "index.html").is_file():
        a.error(f"{o.out} holds something else than a page")
    shutil.rmtree(o.out, ignore_errors=True)
    shutil.copytree(o.site, o.out, ignore=shutil.ignore_patterns("*.wasm", "*.map"))
    head(o.out, o.title, o.about)
    models_as_json(o.out)
    short_names(o.out)
    files = sorted(f for f in o.out.rglob("*") if f.is_file())
    print(len(files), "files,", sum(f.stat().st_size for f in files) // 1000, "kB", file=sys.stderr)
    print(json.dumps([{"as": str(f.relative_to(o.out)), "path": str(f.resolve())} for f in files]))


if __name__ == "__main__":
    main()
