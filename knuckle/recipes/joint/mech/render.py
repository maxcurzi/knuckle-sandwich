"""Pictures of the joint with Blender (Cycles on the CPU): assembled, exploded, section. Not part of the build; run it on a finished mechanics folder.

    uv run python -m knuckle.recipes.joint.mech.render <mechanics folder> [out folder] [--size 1400x1000] [--samples 40]
"""
from __future__ import annotations
import json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def shot(glb, out, view, explode=None, section=None, hide=(), size=(1400, 1000), samples=40, threads=6, over=2, **k):
    """One picture. Drawn `over` times larger and scaled down: smooth edges and less noise without a denoiser."""
    exe = shutil.which("blender")
    if not exe:
        raise RuntimeError("blender is not installed")
    job = dict(glb=str(Path(glb).resolve()), out=str(Path(out).resolve()), view=view, explode=explode or {}, section=section, hide=list(hide), size=[size[0] * over, size[1] * over], samples=samples, threads=threads, **k)
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(job, f)
    try:
        r = subprocess.run([exe, "-b", "--factory-startup", "-P", str(HERE / "render_blender.py"), "--", f.name], capture_output=True, text=True, timeout=900)
        if r.returncode or not Path(out).exists():
            raise RuntimeError("blender failed: " + (r.stderr or r.stdout)[-800:])
    finally:
        os.unlink(f.name)
    if over > 1:
        from PIL import Image
        with Image.open(out) as im:
            small = im.convert("RGB").resize(tuple(size), Image.LANCZOS)
        small.save(out)
    return out


RIG = ("part:test_arm", "part:payload", "part:screws_arm", "part:screws_payload", "part:inserts_payload", "part:bench_stand", "part:screws_stand")
PAPER = "#6E8C93"
# lines: draw the 0.2 mm layer lines. Off where a pixel is wider than a layer, or they turn into noise.
SHOTS = {
    "assembly": dict(view=dict(az=-52, el=17, lens=110, pad=1.10, fstop=4.0), hide=RIG, sweep=PAPER),
    "rear": dict(view=dict(az=40, el=26, lens=110, pad=1.14, up=(0, 0, -1)), hide=RIG, sweep=PAPER),
    "section": dict(view=dict(az=-45, el=14, lens=110, pad=1.10), section="quarter", hide=RIG, sweep=PAPER, fill=5.0),
    "exploded": dict(view=dict(az=-62, el=12, lens=120, pad=1.02, up=(1, 0, 0), drop=0.12), hide=RIG, wide=True, explode=True, sweep=PAPER, lines=False),
    "rig": dict(view=dict(az=-52, el=12, lens=85, pad=1.12, up=(0, 1, 0)), sweep=PAPER, lines=False, table=True),
}


def bounds(stl):
    """(lowest, highest) corner of a binary STL."""
    import numpy as np
    d = np.fromfile(stl, np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]), offset=84)["v"].reshape(-1, 3)
    return d.min(0), d.max(0)


def main(argv):
    pos = [a for i, a in enumerate(argv) if not a.startswith("--") and not (i and argv[i - 1].startswith("--"))]
    opt = {argv[i][2:]: argv[i + 1] for i in range(len(argv) - 1) if argv[i].startswith("--")}
    folder = Path(pos[0]); out = Path(pos[1]) if len(pos) > 1 else folder / "renders"
    out.mkdir(parents=True, exist_ok=True)
    size = tuple(int(x) for x in opt.get("size", "1400x1000").split("x")); smp = int(opt.get("samples", 64))
    parts = {p["id"]: p for p in json.loads((folder / "assembly.json").read_text())["parts"]}; ex = {k: p["explode"] for k, p in parts.items()}
    for name in opt.get("shots", ",".join(SHOTS)).split(","):
        s = dict(SHOTS[name]); wide = s.pop("wide", False)
        if s.pop("explode", False):
            s["explode"] = ex
        if s.pop("table", False):
            stand = parts["part:bench_stand"]; b = bounds(folder / stand["files"]["stl"]); s["table"] = dict(y=float(b[0][1]), z=float(b[1][2]))
        print(shot(folder / "assembly.glb", out / f"{name}.png", size=(size[0] * 2, int(size[1] * 0.62)) if wide else size, samples=smp, **s))


if __name__ == "__main__":
    main(sys.argv[1:])
