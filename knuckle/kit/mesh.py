"""Triangle meshes: tessellation of OCC solids, smooth normals that keep sharp edges, and a small GLB writer (one node per part)."""
from __future__ import annotations
import json, math, struct
import numpy as np


def tessellate(solid, tol, ang):
    """(vertices float64 Nx3, faces int32 Mx3), welded."""
    s = solid.copy() if hasattr(solid, "copy") else solid
    from build123d.topology.shape_core import BRepTools                # drop any earlier, coarser triangulation
    BRepTools.Clean_s(s.wrapped)
    v, f = s.tessellate(tol, ang)
    v = np.array([(p.X, p.Y, p.Z) for p in v]); f = np.array(f, np.int64)
    return weld(v, f)


def weld(v, f, eps=1e-5):
    q = np.round(v / eps).astype(np.int64)
    _, idx, inv = np.unique(q, axis=0, return_index=True, return_inverse=True)
    v2, f2 = v[idx], inv.reshape(-1)[f]
    ok = (f2[:, 0] != f2[:, 1]) & (f2[:, 1] != f2[:, 2]) & (f2[:, 0] != f2[:, 2])
    return v2, f2[ok]


def split_normals(v, f, angle_deg=32.0):
    """Area-weighted normals, split where neighbouring triangles differ by more than angle_deg. Returns (pos, normal, faces)."""
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    n = np.cross(b - a, c - a); area = np.linalg.norm(n, axis=1); area[area == 0] = 1e-30
    un = n / area[:, None]
    nf = len(f); corner_v = f.reshape(-1); corner_f = np.repeat(np.arange(nf), 3)
    order = np.argsort(corner_v, kind="stable")
    cv, cf = corner_v[order], corner_f[order]
    start = np.r_[0, np.flatnonzero(np.diff(cv)) + 1]; cnt = np.diff(np.r_[start, len(cv)])
    cosl = math.cos(math.radians(angle_deg))
    acc = np.zeros((len(cv), 3)); lab = np.zeros(len(cv), np.int64)
    # vertices grouped by valence, so each group is one vectorised block
    for k in np.unique(cnt):
        s = start[cnt == k]; ix = s[:, None] + np.arange(k)
        U = un[cf[ix]]; A = area[cf[ix]]
        for lo in range(0, len(s), 4096):
            u, w, i = U[lo:lo + 4096], A[lo:lo + 4096], ix[lo:lo + 4096]
            near = np.einsum("vik,vjk->vij", u, u) > cosl
            m = np.einsum("vij,vj,vjk->vik", near.astype(float), w, u)
            m /= np.maximum(np.linalg.norm(m, axis=2, keepdims=True), 1e-30)
            acc[i.reshape(-1)] = m.reshape(-1, 3)
    # merge corners of one vertex that ended up with the same normal
    key = np.c_[cv, np.round(acc * 400).astype(np.int64)]
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    lab[order] = inv.reshape(-1)
    return v[cv[first]], acc[first], lab.reshape(-1, 3)


def light(v, f, tol):
    """(pos, normal, faces) of a mesh simplified by at most tol mm."""
    import manifold3d as m3
    q = m3.Manifold(m3.Mesh64(vert_properties=np.ascontiguousarray(v), tri_verts=np.ascontiguousarray(f).astype(np.uint64))).simplify(tol).to_mesh64()
    return split_normals(np.array(q.vert_properties)[:, :3], np.array(q.tri_verts).astype(np.int64))


PALETTE = {
    # key: (sRGB hex, metallic, roughness)
    "bread": ("#E8D9B5", 0.0, 0.62), "lettuce": ("#7FA83C", 0.0, 0.55), "patty": ("#2A2A2E", 0.0, 0.55), "cheese": ("#F5B21A", 0.0, 0.50), "cheese2": ("#F7C548", 0.0, 0.50),
    "tomato": ("#D4452E", 0.0, 0.52), "accent": ("#F4F1E8", 0.0, 0.50), "planet": ("#3E7CB1", 0.0, 0.48), "metal_print": ("#8C9098", 0.0, 0.50),
    "steel": ("#C9CCD1", 0.95, 0.28), "steel_rot": ("#A9ADB4", 0.95, 0.32), "screw": ("#4A4C52", 0.9, 0.35), "brass": ("#D2A84C", 0.95, 0.30), "copper": ("#C8723A", 0.85, 0.35),
    "magnet": ("#D9DCE2", 1.0, 0.18), "aluminium": ("#DDE0E4", 1.0, 0.30), "motor_dark": ("#34363C", 0.75, 0.38), "wire": ("#B3231F", 0.0, 0.45), "chip": ("#17181A", 0.0, 0.40), "connector": ("#EFEDE6", 0.0, 0.5),
    "capacitor": ("#23324A", 0.1, 0.35), "xt30": ("#F0C62B", 0.0, 0.45), "terminal": ("#3C8F4E", 0.0, 0.45), "carrier": ("#F6F3EA", 0.0, 0.6),
    "pcb_red": ("#A3212B", 0.1, 0.45), "pcb_black": ("#1C1D20", 0.1, 0.45), "pcb_blue": ("#1E4E8C", 0.1, 0.45), "pcb_green": ("#1F6B43", 0.1, 0.45), "pcb_yellow": ("#D9B21C", 0.1, 0.45),
}


def paint(key):
    """(name, sRGB hex, metallic, roughness) of a palette key, or of a colour written as "#rrggbb" or "#rrggbb/metal"."""
    if key in PALETTE:
        return (key, *PALETTE[key])
    return (key, key[:7], 0.9, 0.35) if key.endswith("/metal") else (key, key, 0.0, 0.55)


def linear(hexcol):
    c = np.array([int(hexcol[i:i + 2], 16) for i in (1, 3, 5)]) / 255.0
    return [round(float(x), 5) for x in np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)]


def write_glb(path, nodes, meshes, extras=None):
    """nodes: [(name, mesh key, 4x4 row-major list, extras)]; meshes: {key: [(pos, normal, faces, colour key)]}. Coordinates are assembly mm, z up."""
    blob = bytearray(); views, acc, jm, mats, midx = [], [], [], [], {}

    def add(arr, target, comp, typ, minmax=False, **k):
        while len(blob) % 4: blob.append(0)
        b = arr.tobytes(); views.append(dict(buffer=0, byteOffset=len(blob), byteLength=len(b), target=target, **({"byteStride": 4} if k else {}))); blob.extend(b)
        a = dict(bufferView=len(views) - 1, componentType=comp, count=len(arr) if typ != "SCALAR" else arr.size, type=typ, **k)
        if minmax: a.update(min=arr.min(0).tolist(), max=arr.max(0).tolist())
        acc.append(a); return len(acc) - 1
    index = {}
    for key, prims in meshes.items():
        ps = []
        for pos, nor, fac, col in prims:
            if col not in midx:
                _, hx, me, ro = paint(col); midx[col] = len(mats)
                mats.append(dict(name=col, pbrMetallicRoughness=dict(baseColorFactor=linear(hx) + [1.0], metallicFactor=me, roughnessFactor=ro)))
            ix = fac.reshape(-1).astype(np.uint16 if len(pos) < 65535 else np.uint32)
            nb = np.zeros((len(nor), 4), np.int8); nb[:, :3] = np.round(np.clip(nor, -1, 1) * 127)          # one byte per axis is plenty for shading
            ps.append(dict(attributes=dict(POSITION=add(pos.astype(np.float32), 34962, 5126, "VEC3", True), NORMAL=add(nb, 34962, 5120, "VEC3", normalized=True)),
                           indices=add(ix, 34963, 5123 if ix.dtype == np.uint16 else 5125, "SCALAR"), material=midx[col]))
        index[key] = len(jm); jm.append(dict(name=key, primitives=ps))
    jn = []
    for name, key, T, ex in nodes:
        n = dict(name=name, mesh=index[key], extras=ex or {})
        T = np.array(T, float).reshape(4, 4)
        if not np.allclose(T, np.eye(4)):
            n["matrix"] = [float(x) for x in T.T.reshape(-1)]
        jn.append(n)
    g = dict(asset=dict(version="2.0", generator="KnuckleSandwich"), extensionsUsed=["KHR_mesh_quantization"], extensionsRequired=["KHR_mesh_quantization"], scene=0, scenes=[dict(nodes=list(range(len(jn))), extras=extras or {})], nodes=jn, meshes=jm, materials=mats,
             accessors=acc, bufferViews=views, buffers=[dict(byteLength=len(blob))])
    j = json.dumps(g, separators=(",", ":")).encode(); j += b" " * (-len(j) % 4); blob += b"\0" * (-len(blob) % 4)
    with open(path, "wb") as f:
        f.write(struct.pack("<4sII", b"glTF", 2, 28 + len(j) + len(blob))); f.write(struct.pack("<I4s", len(j), b"JSON")); f.write(j)
        f.write(struct.pack("<I4s", len(blob), b"BIN\0")); f.write(blob)


def write_stl(path, v, f):
    t = v[f].astype(np.float32); n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]); l = np.linalg.norm(n, axis=1, keepdims=True); n = n / np.where(l == 0, 1, l)
    d = np.zeros(len(f), np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])); d["n"], d["v"] = n, t
    with open(path, "wb") as h:
        h.write(b"KnuckleSandwich, mm".ljust(80, b" ")); h.write(struct.pack("<I", len(f))); h.write(d.tobytes())


def mass_props(v, f):
    """(volume, area, centroid, inertia tensor about the origin for unit density), from the surface integral of tetrahedra."""
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    cr = np.cross(b, c); d = np.einsum("ij,ij->i", a, cr); vol = d.sum() / 6
    area = np.linalg.norm(np.cross(b - a, c - a), axis=1).sum() / 2
    cen = (d[:, None] * (a + b + c)).sum(0) / 24 / vol
    S = np.zeros((3, 3))
    for p in (a, b, c):
        S += np.einsum("i,ij,ik->jk", d, p, p)
    s = a + b + c; S += np.einsum("i,ij,ik->jk", d, s, s); S /= 120
    return float(vol), float(area), cen, np.trace(S) * np.eye(3) - S
