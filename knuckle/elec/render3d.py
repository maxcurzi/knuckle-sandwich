"""A tiny software renderer (numpy z-buffer, orthographic, Lambert plus a little gloss) so the carrier with its wires and modules can be
looked at without any GL. Used for the stage's preview images, not for anything the studio needs."""
from __future__ import annotations
import numpy as np


def _cam(eye_dir, up=(0.0, 1.0, 0.0)):
    e = np.asarray(eye_dir, float); e /= np.linalg.norm(e)
    r = np.cross(up, e)
    if np.linalg.norm(r) < 1e-6:
        r = np.array([1.0, 0.0, 0.0])
    r /= np.linalg.norm(r)
    u = np.cross(e, r)
    return r, u, e


def render(meshes, eye_dir, out_png, size=(1500, 1500), scale=None, centre=(0, 0, 21.5), bg=(244, 239, 230), light=(0.35, 0.55, 0.75)):
    """meshes: list of (trimesh.Trimesh, colour) where colour is (r,g,b) 0..255, or None to use the mesh's own face colours; plus gloss"""
    from PIL import Image
    W, H = size
    r, u, e = _cam(eye_dir)
    L = np.asarray(light, float); L /= np.linalg.norm(L)
    Lc = L[0] * r + L[1] * u + L[2] * e                                # light fixed relative to the camera
    P, C, G = [], [], []
    for m, col, gloss in meshes:
        tri = m.triangles
        if len(tri) == 0:
            continue
        n = m.face_normals
        fc = None
        if col is None:
            fc = np.asarray(m.visual.face_colors[:, :3], float)
        else:
            fc = np.tile(np.asarray(col, float), (len(tri), 1))
        P.append(tri); C.append(np.hstack([fc, n])); G.append(np.full(len(tri), gloss))
    tri = np.concatenate(P); CN = np.concatenate(C); gl = np.concatenate(G)
    cen = np.asarray(centre, float)
    q = tri - cen
    X = q @ r; Y = q @ u; Z = q @ e
    s = scale or (min(W, H) * 0.47 / 44.0)
    sx = X * s + W / 2; sy = H / 2 - Y * s
    normals = CN[:, 3:]
    nz = normals @ e
    lam = np.clip(normals @ Lc, 0, 1)
    refl = 2 * (normals @ Lc)[:, None] * normals - Lc
    spec = np.clip(refl @ e, 0, 1) ** 24
    shade = 0.34 + 0.66 * lam
    img = np.empty((H, W, 3), float); img[:] = np.asarray(bg, float)
    zb = np.full((H, W), -1e9)
    col = CN[:, :3]
    # draw order does not matter with a z-buffer; skip back faces
    for i in range(len(tri)):
        if nz[i] < -1e-3:
            continue
        x0, x1, x2 = sx[i]; y0, y1, y2 = sy[i]
        minx = int(max(0, np.floor(min(x0, x1, x2)))); maxx = int(min(W - 1, np.ceil(max(x0, x1, x2))))
        miny = int(max(0, np.floor(min(y0, y1, y2)))); maxy = int(min(H - 1, np.ceil(max(y0, y1, y2))))
        if maxx < minx or maxy < miny:
            continue
        den = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        if abs(den) < 1e-9:
            continue
        gx, gy = np.meshgrid(np.arange(minx, maxx + 1) + 0.5, np.arange(miny, maxy + 1) + 0.5)
        a = ((y1 - y2) * (gx - x2) + (x2 - x1) * (gy - y2)) / den
        b = ((y2 - y0) * (gx - x2) + (x0 - x2) * (gy - y2)) / den
        c = 1 - a - b
        inside = (a >= -1e-6) & (b >= -1e-6) & (c >= -1e-6)
        if not inside.any():
            continue
        z = a * Z[i, 0] + b * Z[i, 1] + c * Z[i, 2]
        sub = zb[miny:maxy + 1, minx:maxx + 1]
        upd = inside & (z > sub)
        if not upd.any():
            continue
        sub[upd] = z[upd]
        pix = np.clip(col[i] * shade[i] + 255.0 * gl[i] * spec[i], 0, 255)
        img[miny:maxy + 1, minx:maxx + 1][upd] = pix
    Image.fromarray(img.astype(np.uint8)).save(out_png)
    return out_png


def previews(out_dir, centre_z=21.5, size=(1500, 1500), tilt_deg=28.0):
    """preview_front.png and preview_rear.png from carrier.glb, wires.glb and modules.glb in `out_dir`"""
    import math
    from pathlib import Path
    import trimesh
    out_dir = Path(out_dir)
    def meshes(name, col, gloss):
        sc = trimesh.load(str(out_dir / name), force="scene")
        res = []
        for g in sc.dump():
            res.append((g, col, gloss))
        return res
    carrier = meshes("carrier.glb", (236, 226, 200), 0.05)
    wires = meshes("wires.glb", (205, 207, 212), 0.9)
    mods = meshes("modules.glb", None, 0.25)
    paths = []
    for name, sgn in (("front", 1.0), ("rear", -1.0)):
        t = math.radians(tilt_deg)
        eye = (0.0, -math.sin(t), sgn * math.cos(t))
        paths.append(render(carrier + wires + mods, eye, str(out_dir / f"preview_{name}.png"), size=size, centre=(0, 0, centre_z)))
    return paths
