"""What lies on every print plate: outlines seen from above, for the studio's Build page.

    uv run python robots/dentist/cad/plates.py [SLICER.jsonl]        reads print/plate-*.3mf, writes plates.json

SLICER.jsonl holds one line per plate from a trial run of the slicer (plate, time, grams, support). Without it the numbers of the last run stay.
"""
import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import numpy as np
from shapely import Polygon, simplify, union_all

HERE = Path(__file__).resolve().parent
NS = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
FILAMENT = {"petg": "PETG", "pa6-cf": "PA6-CF", "tpu": "TPU 95A"}


def outlines(file):
    root = ET.fromstring(zipfile.ZipFile(file).read("3D/3dmodel.model"))
    out = []
    objects = {o.get("id"): o for o in root.iter(NS + "object")}
    for item in root.iter(NS + "item"):
        o = objects[item.get("objectid")]
        v = np.array([[float(p.get(k)) for k in "xyz"] for p in o.iter(NS + "vertex")])
        t = np.array([[int(p.get(k)) for k in ("v1", "v2", "v3")] for p in o.iter(NS + "triangle")])
        m = np.array([float(x) for x in (item.get("transform") or "1 0 0 0 1 0 0 0 1 0 0 0").split()]).reshape(4, 3)
        v = v @ m[:3] + m[3]
        flat = v[t][:, :, :2]
        a, b = flat[:, 1] - flat[:, 0], flat[:, 2] - flat[:, 0]
        area = a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]
        shape = simplify(union_all([Polygon(f).buffer(0.02) for f in flat[area > 0.02]]).buffer(-0.02), 0.25)
        rings = [r for g in getattr(shape, "geoms", [shape]) for r in [g.exterior, *g.interiors] if Polygon(r).area > 6]
        out.append(dict(name=o.get("name"), tall=round(float(np.ptp(v[:, 2])), 1), rings=[np.round(np.array(r.coords)[:-1], 1).reshape(-1).tolist() for r in rings]))
    return out


def main():
    old = {p["file"]: p for p in json.loads((HERE / "plates.json").read_text())["plates"]} if (HERE / "plates.json").exists() else {}
    sliced = {r["plate"]: r for r in map(json.loads, Path(sys.argv[1]).read_text().splitlines())} if len(sys.argv) > 1 else {}
    plates = []
    for f in sorted((HERE / "print").glob("plate-*.3mf")):
        kind = next(v for k, v in FILAMENT.items() if f"-{k}-" in f.stem)
        r = sliced.get(f.stem)
        if r:
            h, m, s = (int(re.search(rf"(\d+){u}", r["time"])[1]) if re.search(rf"\d+{u}", r["time"]) else 0 for u in "hms")
            facts = dict(hours=round(h + m / 60 + s / 3600, 2), grams=round(r["grams"]), support_g=round(r["support"] * r["grams"]) if r["support"] < 1 else round(r["support"]), tall=r["top"], edge_mm=r["edge_mm"])
        else:
            facts = {k: old[f.name][k] for k in ("hours", "grams", "support_g", "tall", "edge_mm")}
        plates.append(dict(file=f.name, filament=kind, **facts, parts=outlines(f)))
    # the X1C: 256 mm square, and a corner at the front left where the filament cutter reaches in
    (HERE / "plates.json").write_text(json.dumps(dict(bed=[256, 256], no_print=[18, 28], plates=plates), separators=(",", ":")) + "\n")
    print(len(plates), "plates", round(sum(p["hours"] for p in plates), 1), "h", sum(p["grams"] for p in plates), "g", (HERE / "plates.json").stat().st_size, "bytes")


if __name__ == "__main__":
    main()
