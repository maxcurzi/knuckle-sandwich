"""wires.glb (one node per wire id, bare tinned copper lying in its channel) and modules.glb (recognisable simple models, one node per
module id). Units are millimetres, z is the joint axis, coordinates are joint coordinates (no node transforms)."""
from __future__ import annotations
import math
import numpy as np
import trimesh
from trimesh.visual.material import PBRMaterial

from .parts import to_board

COPPER_TINNED = PBRMaterial(name="tinned copper", baseColorFactor=[0.80, 0.80, 0.82, 1.0], metallicFactor=1.0, roughnessFactor=0.28)
SOLDER = PBRMaterial(name="solder", baseColorFactor=[0.62, 0.62, 0.64, 1.0], metallicFactor=0.9, roughnessFactor=0.4)


def _cyl(p0, p1, r, sections=14):
    p0 = np.asarray(p0, float); p1 = np.asarray(p1, float)
    if np.linalg.norm(p1 - p0) < 1e-6:
        return None
    return trimesh.creation.cylinder(radius=r, segment=[p0, p1], sections=sections)


def wire_mesh(w, z_rear, z_front, chan_d, holes_xy):
    """tube along the wire path, resting on the channel floor"""
    r = w["w"] / 2
    d = 1.1 if w["w"] > 0.6 else 0.8
    z = (z_rear + d - r) if w["side"] == "rear" else (z_front - d + r)
    pts = [(x, y, z) for x, y in w["path"]]
    parts = []
    for a, b in zip(pts, pts[1:]):
        c = _cyl(a, b, r)
        if c is not None:
            parts.append(c)
    for q in pts[1:-1]:
        s = trimesh.creation.icosphere(subdivisions=1, radius=r); s.apply_translation(q); parts.append(s)
    # the ends: a short bend down into the pocket (solder tail) and, at a through-hole, the run through the carrier
    for node, q in ((w["a"], pts[0]), (w["b"], pts[-1])):
        if node.startswith("H"):
            z_other = (z_front - (1.1 if w["w"] > 0.6 else 0.8) + r) if w["side"] == "rear" else (z_rear + (1.1 if w["w"] > 0.6 else 0.8) - r)
            c = _cyl(q, (q[0], q[1], z_other), r)
            if c is not None:
                parts.append(c)
        else:
            s = trimesh.creation.icosphere(subdivisions=1, radius=r * 1.25); s.apply_translation(q); parts.append(s)
    m = trimesh.util.concatenate(parts)
    m.visual = trimesh.visual.TextureVisuals(material=COPPER_TINNED)
    return m


def wires_scene(pl, z_rear, z_front):
    sc = trimesh.Scene()
    for w in pl["wires"]:
        m = wire_mesh(w, z_rear, z_front, None, None)
        sc.add_geometry(m, node_name=w["id"], geom_name=w["id"])
    return sc


# ---------------------------------------------------------------------------------------------- modules
def _box(c, size, color):
    m = trimesh.creation.box(extents=size); m.apply_translation(c); m.visual.face_colors = color; return m


def _cylm(c, r, h, axis, color, sections=24):
    m = trimesh.creation.cylinder(radius=r, height=h, sections=sections)
    if axis == "x":
        m.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, [0, 1, 0]))
    elif axis == "y":
        m.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2, [1, 0, 0]))
    m.apply_translation(c); m.visual.face_colors = color; return m


def local_model(r, P):
    """module geometry in its own frame: origin at the module origin, z = 0 at the PCB underside, +z towards the component side"""
    key = r["key"]
    w, l, h = r["size"]
    t = r["pcb_t"]
    parts = []
    ox, oy = P.body_off
    BLUE = [38, 90, 170, 255]; DARK = [25, 28, 36, 255]; SILVER = [190, 190, 195, 255]; YEL = [235, 190, 40, 255]; BLACK = [20, 20, 22, 255]; GREEN = [30, 120, 70, 255]
    if r["role"] == "mcu":
        parts += [_box((ox, oy, t / 2), (w, l, t), [30, 80, 150, 255])]
        parts += [_box((0, 8.9, t + 1.6), (8.9, 7.3, 3.2), SILVER)]
        parts += [_box((ox, -1.0, t + 0.9), (13.0, 12.0, 1.8), [60, 60, 66, 255])]
        parts += [_box((-5.4, -9.4, t + 0.6), (4.0, 2.0, 1.2), BLACK)]
    elif r["role"] == "driver":
        parts += [_box((ox, oy, t / 2), (w, l, t), [18, 30, 70, 255])]
        parts += [_box((0.5, 1.0, t + 0.6), (5.0, 5.0, 1.2), BLACK)]
        parts += [_cylm((-5.5, -4.5, t + 2.5), 2.5, 5.0 - t, "z", [160, 160, 168, 255])]
        for px, py in ((-9.97, 2.03), (-9.97, -2.97)):
            parts += [_box((px + 1.2, py, t + 2.0), (5.5, 4.2, 4.0), [30, 120, 70, 255])]
        parts += [_box((-0.5, 8.4, t + 1.2), (14.5, 2.4, 2.4), BLACK)]
    elif r["role"] == "motor_encoder":
        parts += [_box((ox, oy, t / 2), (w, l, t), [235, 190, 40, 255])]
        parts += [_box((0, 0, t + 0.45), (3.0, 3.0, 0.9), BLACK)]
        parts += [_box((0, 8.4, t + 1.2), (7.4, 2.4, 2.4), BLACK)]
        parts += [_box((0, -8.4, t + 1.2), (10.0, 2.4, 2.4), BLACK)]
    elif r["role"] == "can":
        parts += [_box((ox, oy, t / 2), (w, l, t), [28, 28, 34, 255])]
        parts += [_box((0, 1.0, t + 0.8), (5.0, 4.0, 1.6), BLACK)]
        parts += [_box((0, -7.6, t + 1.2), (18.0, 2.4, 2.4), BLACK)]
    elif r["role"] == "buck":
        parts += [_box((ox, oy, t / 2), (w, l, t), [30, 60, 45, 255])]
        parts += [_box((0, 1.0, t + 1.2), (5.2, 5.2, 2.4), [40, 40, 44, 255])]
    elif r["role"] == "bulk_cap":
        parts += [_cylm((0, oy, h / 2), w / 2, l, "y", [30, 80, 180, 255], sections=40)]
        parts += [_cylm((0, oy - l / 2 + 0.3, h / 2), w / 2 - 0.4, 0.6, "y", SILVER, sections=40)]
        parts += [_box((-w / 2 + 0.5, oy, h / 2), (0.6, l - 1.0, 5.0), [220, 220, 225, 255])]          # the negative stripe
    elif r["role"] == "tvs":
        parts += [_cylm((0.4, 0, 1.9), 1.8, w - 1.4, "x", BLACK)]
        parts += [_cylm((-3.2, 0, 1.9), 1.82, 0.9, "x", SILVER)]
    elif r["role"] == "schottky":
        parts += [_cylm((0, 0, 1.4), 1.35, w - 1.0, "x", BLACK)]
        parts += [_cylm((2.0, 0, 1.4), 1.37, 0.7, "x", SILVER)]
    elif r["role"] == "power_in":
        parts += [_box((0, 0, h / 2), (w, l, h), YEL)]
        parts += [_box((0, 0, h - 0.4), (w - 2.0, l - 1.6, 0.8), [30, 30, 34, 255])]
    elif r["role"] == "can_out":
        parts += [_box((0, 0, h / 2), (w, l, h), [50, 110, 190, 255])]
        for px in (-1.27, 1.27):
            parts += [_cylm((px, 0, h - 0.2), 1.0, 0.4, "z", SILVER)]
    elif r["role"] in ("motor_pads", "harness"):
        pass
    else:
        parts += [_box((ox, oy, h / 2), (w, l, h), [120, 120, 130, 255])]
    return parts


def modules_scene(pl, P_by_key, z_rear, z_front):
    sc = trimesh.Scene()
    T = z_front - z_rear
    for r in pl["modules"]:
        P = P_by_key[r["key"]]
        parts = local_model(r, P)
        # pins: from the module PCB underside through the carrier and out of the far face
        pin_len = r["standoff"] + T + 0.5
        for p in r["pads"]:
            q = P.pins[p["pin"]]
            if r["bodyless"]:
                continue
            c = trimesh.creation.cylinder(radius=0.32, segment=[(q[0], q[1], 0.0), (q[0], q[1], -pin_len)], sections=8)
            c.visual.face_colors = [205, 190, 120, 255]
            parts.append(c)
        if r["bodyless"]:
            # solder blobs on the pads and the motor leads
            for p in r["pads"]:
                q = P.pins[p["pin"]]
                col = {"U": [230, 190, 40, 255], "V": [40, 150, 70, 255], "W": [50, 90, 200, 255]}.get(p["pin"], [200, 200, 205, 255])
                if r["role"] == "motor_pads":
                    c = trimesh.creation.cylinder(radius=0.9, segment=[(q[0], q[1], 0.0), (q[0], q[1], 14.0)], sections=14); c.visual.face_colors = col; parts.append(c)
                else:
                    c = trimesh.creation.cylinder(radius=0.3, segment=[(q[0], q[1], 0.0), (q[0], q[1], 8.0)], sections=8); c.visual.face_colors = [60, 60, 66, 255]; parts.append(c)
                s = trimesh.creation.icosphere(subdivisions=1, radius=0.9); s.apply_translation((q[0], q[1], 0.2)); s.visual.face_colors = [200, 200, 205, 255]; parts.append(s)
        m = trimesh.util.concatenate(parts)
        # local -> joint
        th = math.radians(r["theta"])
        if r["side"] == "rear":
            Ry = np.diag([-1.0, 1.0, -1.0, 1.0])                      # 180 deg about y
            Rz = trimesh.transformations.rotation_matrix(-th, [0, 0, 1])
            zc = z_rear - r["standoff"]
        else:
            Ry = np.eye(4)
            Rz = trimesh.transformations.rotation_matrix(th, [0, 0, 1])
            zc = z_front + r["standoff"]
        M = trimesh.transformations.translation_matrix([r["x"], r["y"], zc]) @ Rz @ Ry
        m.apply_transform(M)
        sc.add_geometry(m, node_name=r["id"], geom_name=r["id"])
    return sc
