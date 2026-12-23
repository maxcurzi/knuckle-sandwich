"""Preview pictures of the carrier with its wires and modules (preview_front.png, preview_rear.png) drawn by Blender's Workbench engine:
smooth shading with a crease angle, studio light, cavity shading, soft shadows, anti-aliasing. About a second per picture once Blender is up.
Blender runs as a child process while the stage does other work (`start`, then `finish`). Without Blender the old software renderer (render3d) is used."""
from __future__ import annotations
import json, math, os, shutil, subprocess, tempfile
from pathlib import Path

import numpy as np
import trimesh

HERE = Path(__file__).resolve().parent
CARRIER_RGB = [0.98, 0.90, 0.72]
WIRE_RGB = [0.86, 0.87, 0.90]


def _objects(carrier_mesh, wire_scene, module_scene):
    objs, blob = [], bytearray()

    def add(name, m, rgb, **k):
        v = np.asarray(m.vertices, np.float32); f = np.asarray(m.faces, np.int32)
        if len(f) == 0:
            return
        blob.extend(v.tobytes()); blob.extend(f.tobytes())
        objs.append(dict(name=name, nv=len(v), nf=len(f), rgb=rgb, **k))
    add("carrier", carrier_mesh, CARRIER_RGB, spec=0.12, rough=0.65, crease=30)
    ws = [g for g in wire_scene.geometry.values()]
    if ws:
        add("wires", trimesh.util.concatenate(ws), WIRE_RGB, spec=0.8, rough=0.25, crease=60)
    for i, g in enumerate(module_scene.geometry.values()):
        fc = np.asarray(g.visual.face_colors)
        for col in np.unique(fc, axis=0):
            idx = np.nonzero((fc == col).all(1))[0]
            sub = g.submesh([idx], append=True)
            add(f"mod{i}", sub, [float(c) / 255 for c in col[:3]], spec=0.3, rough=0.5, crease=35)
    return objs, blob


def start(carrier_mesh, wire_scene, module_scene, out: Path, centre_z: float, size=(1400, 1400), scale=104.0, tilt_deg=28.0, threads=4):
    """write the scene and start Blender; returns a handle for `finish`, or None when Blender is not installed"""
    exe = shutil.which("blender")
    if not exe:
        return None
    work = Path(tempfile.mkdtemp(prefix="wb_", dir=os.environ.get("TMPDIR") or None))
    objs, blob = _objects(carrier_mesh, wire_scene, module_scene)
    t = math.radians(tilt_deg)
    job = dict(objects=objs, size=list(size), centre=[0.0, 0.0, centre_z], threads=threads,
               shots=[dict(dir=[0, -math.sin(t), math.cos(t)], out=str(Path(out) / "preview_front.png"), scale=scale),
                      dict(dir=[0, -math.sin(t), -math.cos(t)], out=str(Path(out) / "preview_rear.png"), scale=scale)])
    (work / "job.json").write_text(json.dumps(job)); (work / "scene.bin").write_bytes(bytes(blob))
    p = subprocess.Popen([exe, "-b", "--factory-startup", "-P", str(HERE / "blender_wb.py"), "--", str(work / "job.json"), str(work / "scene.bin")],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return {"proc": p, "work": work, "out": Path(out)}


def finish(h, log=lambda m: None) -> bool:
    if h is None:
        return False
    try:
        text, _ = h["proc"].communicate(timeout=300)
        ok = h["proc"].returncode == 0 and (h["out"] / "preview_front.png").exists() and (h["out"] / "preview_rear.png").exists()
        if not ok:
            log("blender preview failed: " + (text or "")[-300:])
        return ok
    except Exception as e:
        log(f"blender preview failed: {e}")
        h["proc"].kill()
        return False
    finally:
        shutil.rmtree(h["work"], ignore_errors=True)
