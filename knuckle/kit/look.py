"""Pictures of a 3D model without a graphics card: a small z-buffer in numpy. For the agent, which has to see what it drew, and for the covers of the studio.

    shots(glb, folder)  ->  iso.png, front.png, right.png, top.png, apart.png
"""
from __future__ import annotations

import json
import struct
from pathlib import Path

import numpy as np

VIEWS = {"iso": (35, 25), "back": (215, 25), "front": (0, 0), "right": (90, 0), "top": (0, 89.9), "under": (35, -35)}     # azimuth, elevation in degrees; front looks along +y
INK, PAPER = np.array([22, 22, 24]), np.array([244, 241, 232])


def load_glb(path) -> list[tuple[str, np.ndarray, np.ndarray, np.ndarray]]:
    """[(node name, vertices in world mm, faces, linear rgb)] of a GLB written by knuckle.kit.mesh."""
    b = Path(path).read_bytes()
    n = struct.unpack("<I", b[12:16])[0]
    g, bin_ = json.loads(b[20:20 + n]), b[20 + n + 8:]
    kind = {5120: np.int8, 5121: np.uint8, 5123: np.uint16, 5125: np.uint32, 5126: np.float32}

    def arr(i):
        a = g["accessors"][i]
        v, t, w = g["bufferViews"][a["bufferView"]], np.dtype(kind[a["componentType"]]), {"SCALAR": 1, "VEC3": 3}[a["type"]]
        stride, at = v.get("byteStride") or t.itemsize * w, v["byteOffset"] + a.get("byteOffset", 0)
        raw = np.frombuffer(bin_, np.uint8, stride * (a["count"] - 1) + t.itemsize * w, at)
        if stride == t.itemsize * w:
            return raw.view(t).reshape(-1, w)
        return np.lib.stride_tricks.as_strided(raw, (a["count"], stride), (stride, 1))[:, :t.itemsize * w].copy().view(t).reshape(-1, w)
    out = []
    for node in g["nodes"]:
        T = np.array(node.get("matrix", np.eye(4).T.reshape(-1)), float).reshape(4, 4).T
        for p in g["meshes"][node["mesh"]]["primitives"]:
            v = arr(p["attributes"]["POSITION"]).astype(float) @ T[:3, :3].T + T[:3, 3]
            out.append((node["name"], v, arr(p["indices"]).reshape(-1, 3).astype(np.int64), np.array(g["materials"][p["material"]]["pbrMetallicRoughness"]["baseColorFactor"][:3])))
    return out


def _camera(az: float, el: float) -> np.ndarray:
    """Rows: right, up, towards the eye."""
    a, e = np.radians(az), np.radians(el)
    eye = np.array([np.sin(a) * np.cos(e), -np.cos(a) * np.cos(e), np.sin(e)])
    right = np.cross([0, 0, 1.0], eye)
    right /= np.linalg.norm(right)
    return np.array([right, np.cross(eye, right), eye])


def render(items, az: float, el: float, size=(900, 700), over: int = 2, only=None) -> np.ndarray:
    """An orthographic picture (h, w, 3) uint8. Parts keep their colour, edges are drawn where depth, part or direction jumps."""
    W, H = size[0] * over, size[1] * over
    R = _camera(az, el)
    items = [x for x in items if not only or x[0].split(".")[0] in only or x[0] in only]
    if not items:
        raise ValueError("nothing to draw")
    P = [x[1] @ R.T for x in items]
    allp = np.vstack(P)
    lo, hi = allp.min(0), allp.max(0)
    s = min(W * 0.9 / max(hi[0] - lo[0], 1e-6), H * 0.9 / max(hi[1] - lo[1], 1e-6))
    mid = (lo + hi) / 2
    depth = np.full(W * H, -np.inf)
    owner = np.full(W * H, -1, np.int32)
    shade = np.zeros((W * H, 3), np.float32)
    direction = np.zeros((W * H, 3), np.float32)
    sun = np.array([-0.35, 0.55, 0.76]); sun /= np.linalg.norm(sun)
    for k, ((name, _, f, rgb), p) in enumerate(zip(items, P)):
        x, y = (p[:, 0] - mid[0]) * s + W / 2, H / 2 - (p[:, 1] - mid[1]) * s
        tri = np.stack([x[f], y[f], p[:, 2][f]], 2)
        e1, e2 = p[f[:, 1]] - p[f[:, 0]], p[f[:, 2]] - p[f[:, 0]]
        n = np.cross(e1, e2)
        ln = np.linalg.norm(n, axis=1)
        keep = (ln > 0) & (n[:, 2] > 0)
        tri, n = tri[keep], n[keep] / ln[keep][:, None]
        lit = 0.42 + 0.5 * np.clip(n @ sun, 0, 1) + 0.12 * n[:, 2]
        col = np.clip(np.power(np.clip(rgb[None] * lit[:, None], 0, 1), 1 / 2.2), 0, 1)
        lo2 = np.floor(tri[:, :, :2].min(1)).astype(int)
        span = (np.ceil(tri[:, :, :2].max(1)).astype(int) - lo2 + 1).max(1)
        for c in (3, 6, 12, 24, 48, 96, 192, 384, 768, max(W, H) + 4):
            sel = np.flatnonzero((span <= c) & (span > _prev(c)))
            g = np.arange(c)
            gx, gy = np.meshgrid(g, g)
            gx, gy = gx.reshape(-1), gy.reshape(-1)
            chunk = max(1, 3_000_000 // (c * c))
            for q in range(0, len(sel), chunk):
                i = sel[q:q + chunk]
                t = tri[i]
                X, Y = lo2[i, 0][:, None] + gx[None], lo2[i, 1][:, None] + gy[None]
                x0, y0, x1, y1, x2, y2 = (t[:, a, b][:, None] for a in range(3) for b in range(2))
                det = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
                det = np.where(np.abs(det) < 1e-12, 1e-12, det)
                b1 = ((X + 0.5 - x0) * (y2 - y0) - (x2 - x0) * (Y + 0.5 - y0)) / det
                b2 = ((x1 - x0) * (Y + 0.5 - y0) - (X + 0.5 - x0) * (y1 - y0)) / det
                inside = (b1 >= -1e-6) & (b2 >= -1e-6) & (b1 + b2 <= 1 + 1e-6) & (X >= 0) & (X < W) & (Y >= 0) & (Y < H)
                r, cc = np.nonzero(inside)
                if not len(r):
                    continue
                z = t[r, 0, 2] + b1[r, cc] * (t[r, 1, 2] - t[r, 0, 2]) + b2[r, cc] * (t[r, 2, 2] - t[r, 0, 2])
                px = Y[r, cc] * W + X[r, cc]
                o = np.lexsort((z, px))                                                       # the nearest of this batch per pixel is the last of its run
                last = np.r_[px[o][1:] != px[o][:-1], True]
                o = o[last]
                px, z, r = px[o], z[o], r[o]
                win = z > depth[px]
                px, z, r = px[win], z[win], r[win]
                depth[px], owner[px], shade[px], direction[px] = z, k, col[i[r]], n[i[r]]
    d, own, img, nn = depth.reshape(H, W), owner.reshape(H, W), shade.reshape(H, W, 3), direction.reshape(H, W, 3)
    img = np.where(own[..., None] < 0, PAPER / 255.0, img)
    edge = np.zeros((H, W), bool)
    step = 2.2 / s
    for ax in (0, 1):
        a, b = (slice(None, -1), slice(None)) if ax == 0 else (slice(None), slice(None, -1)), (slice(1, None), slice(None)) if ax == 0 else (slice(None), slice(1, None))
        both = (own[a] >= 0) & (own[b] >= 0)
        with np.errstate(invalid="ignore"):
            jump = (own[a] != own[b]) | (both & (np.abs(d[a] - d[b]) > step * 6)) | (both & ((nn[a] * nn[b]).sum(-1) < 0.80))
        edge[a] |= jump
        edge[b] |= jump if over > 2 else False
    img = np.where(edge[..., None], INK / 255.0, img)
    img = img.reshape(size[1], over, size[0], over, 3).mean((1, 3))
    return (img * 255).round().astype(np.uint8)


def _prev(c: int) -> int:
    k = (0, 3, 6, 12, 24, 48, 96, 192, 384, 768)
    return max(x for x in k if x < c)


def apart(items, explode: dict[str, list[float]], amount: float = 1.0):
    return [(n, v + np.array(explode.get(n.split(".")[0], (0, 0, 0)), float) * amount, f, c) for n, v, f, c in items]


def save(img: np.ndarray, path, label: str = "") -> None:
    from PIL import Image, ImageDraw
    im = Image.fromarray(img)
    if label:
        ImageDraw.Draw(im).text((12, 10), label, fill=tuple(int(x) for x in INK))
    im.save(path, optimize=True)


def shots(glb, folder, explode: dict[str, list[float]] | None = None, size=(900, 700)) -> dict[str, str]:
    """The standard pictures of a model. Returns {name: file name}."""
    items, folder, out = load_glb(glb), Path(folder), {}
    folder.mkdir(parents=True, exist_ok=True)
    box = np.vstack([v for _, v, _, _ in items])
    dim = " x ".join(f"{x:.0f}" for x in np.ptp(box, axis=0))
    for name in ("iso", "back", "front", "right", "top"):
        save(render(items, *VIEWS[name], size=size), folder / f"{name}.png", f"{name}   {dim} mm")
        out[name] = f"{name}.png"
    if explode and any(any(v) for v in explode.values()):
        save(render(apart(items, explode), *VIEWS["iso"], size=size), folder / "apart.png", "apart")
        out["apart"] = "apart.png"
    return out


def sheet(folder, names=("iso", "front", "right", "top")) -> bytes:
    """Four pictures on one sheet, as PNG: one look instead of four."""
    import io
    from PIL import Image
    ims = [Image.open(Path(folder) / f"{n}.png") for n in names if (Path(folder) / f"{n}.png").exists()]
    if not ims:
        raise FileNotFoundError("no pictures: the design draws no parts")
    w, h = ims[0].size
    cols = 2 if len(ims) > 1 else 1
    page = Image.new("RGB", (w * cols, h * ((len(ims) + cols - 1) // cols)), tuple(int(x) for x in PAPER))
    for i, im in enumerate(ims):
        page.paste(im, ((i % cols) * w, (i // cols) * h))
    page.thumbnail((1400, 1400))
    b = io.BytesIO()
    page.save(b, "PNG", optimize=True)
    return b.getvalue()
