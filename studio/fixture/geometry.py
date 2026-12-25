"""Stand-in geometry for the studio fixture: looks like the joint in ARCHITECTURE.md, but it is NOT the design.

The real parts come from knuckle/recipes/joint/stages/mechanics.py. This file only exists so the studio can be built and tested without the pipeline.
"""
from __future__ import annotations
import math
import numpy as np
import manifold3d as mf
import trimesh

SEG = 96


def inv(a):
    return math.tan(a) - a


def involute(z, m=1.0, pa=math.radians(25), add=1.0, ded=1.25, thin=0.0, space=False, n=7):
    """Closed polygon of an external gear, tooth centred on +x. With space=True: the gaps of a ring gear, as a cutter."""
    r = z * m / 2; rb = r * math.cos(pa)
    rt, rr = (r + ded * m, r - add * m) if space else (r + add * m, r - ded * m)
    s = math.pi * m / 2 + (thin if space else -thin)
    h0 = s / (2 * r) + inv(pa)
    rs = np.linspace(max(rb, rr), rt, n)
    a = np.arccos(np.clip(rb / rs, -1, 1)); th = h0 - (np.tan(a) - a)
    pitch = 2 * math.pi / z
    pts = []
    for k in range(z):
        c = k * pitch
        if rb > rr + 1e-9: pts.append((rr, c - th[0]))
        pts += [(q, c - t) for q, t in zip(rs, th)]
        pts += [(q, c + t) for q, t in zip(rs[::-1], th[::-1])]
        if rb > rr + 1e-9: pts.append((rr, c + th[0]))
        pts.append((rr, c + pitch / 2))
    p = np.array(pts)
    return np.c_[p[:, 0] * np.cos(p[:, 1]), p[:, 0] * np.sin(p[:, 1])]


def circle(r, x=0.0, y=0.0, n=SEG):
    t = np.linspace(0, 2 * math.pi, n, endpoint=False)
    return np.c_[x + r * np.cos(t), y + r * np.sin(t)]


def cs(*polys):
    return mf.CrossSection([np.asarray(p, dtype=np.float32) for p in polys])


def cyl(r, z0, z1, x=0.0, y=0.0, n=SEG):
    return mf.Manifold.cylinder(z1 - z0, r, r, n).translate([x, y, z0])


def tube(ro, ri, z0, z1, x=0.0, y=0.0, n=SEG):
    return cyl(ro, z0, z1, x, y, n) - cyl(ri, z0 - 1, z1 + 1, x, y, n)


def box(x0, x1, y0, y1, z0, z1):
    return mf.Manifold.cube([x1 - x0, y1 - y0, z1 - z0]).translate([x0, y0, z0])


def polar(n, r, a0=0.0):
    return [(r * math.cos(a0 + 2 * math.pi * k / n), r * math.sin(a0 + 2 * math.pi * k / n)) for k in range(n)]


def holes(body, pts, r, z0, z1, n=24):
    for x, y in pts:
        body -= cyl(r, z0, z1, x, y, n)
    return body


def herring(section, z, sign, h, z0, m=1.0, helix=math.radians(20), div=6):
    twist = math.degrees(math.tan(helix) * (h / 2) / (z * m / 2)) * sign
    low = mf.Manifold.extrude(section, h / 2, div, -twist).rotate([0, 0, twist])
    return (low + low.mirror([0, 0, 1]).translate([0, 0, h])).translate([0, 0, z0])


def screw(x, y, z0, z1, d=3.0, up=True):
    head = cyl(2.75, z1, z1 + 3, x, y, 28) - cyl(1.45, z1 + 1.2, z1 + 4, x, y, 6)
    if not up:
        head = cyl(2.75, z0 - 3, z0, x, y, 28) - cyl(1.45, z0 - 4, z0 - 1.2, x, y, 6)
    return cyl(d / 2, z0, z1, x, y, 20) + head


def tube_path(points, r, z, n=8):
    """A round wire laid along 2D corner points."""
    out = mf.Manifold()
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        L = math.hypot(x1 - x0, y1 - y0); a = math.degrees(math.atan2(y1 - y0, x1 - x0))
        seg = mf.Manifold.cylinder(L, r, r, n).rotate([0, 90, 0]).rotate([0, 0, a]).translate([x0, y0, z])
        out += seg + mf.Manifold.sphere(r, n).translate([x1, y1, z])
    return out


def to_trimesh(m):
    me = m.to_mesh()
    return trimesh.Trimesh(np.array(me.vert_properties)[:, :3], np.array(me.tri_verts), process=False)


def build(sizing, layout, face=None):
    """Return ({part id: (Manifold, dict)}, wires {id: Manifold})."""
    rd = sizing["reducer"]; Z = layout["z"]; R = layout["od_mm"] / 2
    zs, zp, zr, m = int(rd["zs"]), int(rd["zp"]), int(rd["zr"]), rd["module"]
    f = face or rd["face_mm"]; C = (zs + zp) / 2 * m; N = int(rd["n_planets"]); pa = math.radians(rd["pa_deg"])
    helix = math.radians(rd["helix_deg"]); thin = rd["clearance_mm"]
    dz = f - rd["face_mm"]                                                 # a wider gear face pushes the output up
    P: dict[str, tuple] = {}
    bolts = polar(4, 37.0)

    # rear cap: a cup around the electronics bay, with a USB opening and feet for the carrier
    cap = tube(R, R - 2.4, 0, 29) + cyl(R - 0.1, 0, 2.5)
    for x, y in bolts:
        cap += cyl(4.6, 2.5, 20, x, y, 40)
    cap = holes(cap, bolts, 1.75, -1, 21)
    cap -= box(-6, 6, -R - 2, -R + 6, 9, 16)
    cap -= box(R - 8, R + 2, -7, 7, 23.5, 30)
    for k in range(11):
        a = math.radians(38 + k * 10.4)
        cap -= box(-1.1, 1.1, 0, 60, 5.5, 17).rotate([0, 0, math.degrees(a) - 90]) - cyl(R - 5, 0, 30)
    P["part:rear_cap"] = (cap, dict(name="Rear cap", kind="printed", material="PETG", explode=-78))

    z0, z1 = Z["board"]
    board = holes(cyl(layout["board_radius_mm"], z0, z1), bolts, 4.0, z0 - 1, z1 + 1, 40)
    board -= cyl(2.4, z0 - 1, z1 + 1, 24, 24, 24) + cyl(2.4, z0 - 1, z1 + 1, 29, 18, 24) + cyl(2.4, z0 - 1, z1 + 1, 18, 29, 24)
    wires, seen = {}, []
    for wid, (pts, r, side, _) in WIRES.items():
        w = r * 2 + 0.2; d = r * 2 + 0.3
        zc = z0 + d - r if side == "rear" else z1 - d + r
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            L = math.hypot(bx - ax, by - ay); a = math.degrees(math.atan2(by - ay, bx - ax))
            ch = box(-w / 2, L + w / 2, -w / 2, w / 2, 0, d + 1).rotate([0, 0, a]).translate([ax, ay, z0 - 1 if side == "rear" else z1 - d])
            board -= ch
        wires[wid] = tube_path(pts, r, zc)
    P["part:carrier"] = (board, dict(name="Circuit carrier", kind="printed", material="PETG", explode=-30))

    # modules: a board, a few chips, pin rows
    def module(x, y, w, h, t, chips, zf, side):
        b = box(x - w / 2, x + w / 2, y - h / 2, y + h / 2, 0, t)
        c = mf.Manifold()
        for cx, cy, cw, chh, ct in chips:
            c += box(x + cx - cw / 2, x + cx + cw / 2, y + cy - chh / 2, y + cy + chh / 2, t, t + ct)
        b = b + c
        return (b.mirror([0, 0, 1]) if side == "rear" else b).translate([0, 0, zf])
    P["module:mcu"] = (module(0, -27, 17.8, 21, 1.2, [(0, 3, 12, 11, 2.2), (0, -9, 9, 7, 3.2)], z0 - 1.5, "rear"),
                       dict(name="XIAO ESP32-S3", kind="module", material="fr4", explode=-46))
    P["module:driver"] = (module(-19, 9, 22, 26, 1.4, [(0, 0, 8, 8, 1.4), (-6, 9, 5, 4, 3), (6, 9, 5, 4, 3)], z0 - 1.5, "rear"),
                          dict(name="SimpleFOC Mini driver", kind="module", material="fr4", explode=-46))
    P["module:can"] = (module(18, -8, 11, 18, 1.2, [(0, 2, 5, 5, 1.3)], z0 - 1.5, "rear"),
                       dict(name="CAN transceiver", kind="module", material="fr4", explode=-46))
    P["module:buck"] = (module(14, 17, 17, 11, 1.4, [(3, 0, 7, 7, 4), (-5, 0, 3, 5, 1.5)], z0 - 1.5, "rear"),
                        dict(name="24 V to 5 V converter", kind="module", material="fr4", explode=-46))
    P["module:encoder"] = (module(0, 0, 16, 16, 1.2, [(0, 0, 3, 3, 0.9)], z1 + 0.2, "front"),
                           dict(name="Motor encoder board", kind="module", material="fr4", explode=-21))

    mz0, mz1 = Z["mount"]
    mount = cyl(R, mz0, mz1) - cyl(8, mz0 - 1, mz1 + 1)
    mount = holes(mount, bolts, 1.75, mz0 - 1, mz1 + 1)
    mount = holes(mount, polar(4, 12.5, math.pi / 4) + polar(4, 15), 1.75, mz0 - 1, mz1 + 1)
    for k in range(12):
        a = 15 + 30 * k
        mount -= (box(26, 33, -2.6, 2.6, mz0 - 1, mz1 + 1) + cyl(2.6, mz0 - 1, mz1 + 1, 26, 0, 24) + cyl(2.6, mz0 - 1, mz1 + 1, 33, 0, 24)).rotate([0, 0, a])
    P["part:mount"] = (mount, dict(name="Motor mount plate", kind="printed", material="PETG", explode=-8))

    # motor: stator with teeth, windings, bell with magnets
    s0 = mz1
    stator = cyl(18.5, s0, s0 + 3.4) - cyl(3, s0 - 1, s0 + 5)
    core = tube(13, 5, s0 + 3.4, s0 + 23)
    for k in range(24):
        core += box(12, 23, -0.9, 0.9, s0 + 6.4, s0 + 20.4).rotate([0, 0, 15 * k])
        core += (tube(24.4, 23, s0 + 6.4, s0 + 20.4) ^ box(20, 30, -2.6, 2.6, 0, 200)).rotate([0, 0, 15 * k])
    P["part:motor_stator"] = (stator + core, dict(name="Motor stator", kind="bought", material="steel", explode=6))
    wind = mf.Manifold()
    for k in range(24):
        w = (box(14.2, 22.6, -2.0, 2.0, s0 + 4.9, s0 + 21.9) - box(10, 23, -0.95, 0.95, s0 + 6.3, s0 + 20.5))
        wind += w.rotate([0, 0, 15 * k])
    P["part:motor_windings"] = (wind, dict(name="Motor windings", kind="bought", material="copper", explode=6))
    bz1 = Z["motor"][1]
    bell = tube(28, 26.6, s0 + 4.2, bz1 - 2.2) + (cyl(28, bz1 - 2.2, bz1) - cyl(2, bz1 - 9, bz1 + 1))
    for k in range(9):
        bell -= (box(12.5, 23.5, -3.0, 3.0, bz1 - 5, bz1 + 1) + cyl(3.0, bz1 - 5, bz1 + 1, 23.5, 0, 24)).rotate([0, 0, 40 * k + 20])
    bell += cyl(2, s0 - 1.3, bz1 + 3.5, 0, 0, 32)
    P["part:motor_bell"] = (bell, dict(name="Motor bell", kind="bought", material="steel_dark", role="motor", explode=26))
    mags = mf.Manifold()
    for k in range(28):
        mags += (tube(26.5, 24.9, s0 + 6, s0 + 21) ^ box(20, 30, -2.5, 2.5, 0, 200)).rotate([0, 0, 360 / 28 * k])
    P["part:motor_magnets"] = (mags, dict(name="Rotor magnets", kind="bought", material="magnet", role="motor", explode=26))
    P["part:encoder_magnet"] = (cyl(3, z1 + 3.1, z1 + 5.6, 0, 0, 40), dict(name="Encoder magnet", kind="bought", material="magnet", role="motor", explode=-12))

    # motor shell: posts and a big open window, so heat has a way out
    r0, r1 = Z["reducer"][0], Z["reducer"][1] + dz
    shell = tube(R, R - 3, mz1, r0)
    for k in range(8):
        shell -= box(20, 60, -11, 11, mz1 + 4, r0 - 4).rotate([0, 0, 45 * k + 22.5])
    for x, y in bolts:
        shell += cyl(4.4, mz1, r0, x, y, 40) ^ cyl(R, 0, 200)
    shell = holes(shell, bolts, 1.75, 0, 200)
    P["part:motor_shell"] = (shell, dict(name="Vented motor shell", kind="printed", material="PETG", explode=16))

    # gears
    g0 = r0 + 3.4
    sun = herring(cs(involute(zs, m, pa, thin=thin)), zs, 1, f, g0, m, helix)
    sun += cyl(12.5, r0 - 1.1, r0 + 1.6) + cyl(4.4, r0 + 1.6, g0)
    sun = holes(sun, polar(2, 9.0, math.pi / 2), 1.7, 0, r0 + 5) - cyl(2.05, 0, r0 + 4)
    P["part:sun"] = (sun, dict(name="Sun gear", kind="printed", material="PETG", role="motor", explode=52, gear=True))
    prof = cs(involute(zp, m, pa, thin=thin))
    for k in range(N):
        a = 2 * math.pi * k / N
        phase = a + math.pi - math.pi / zp + a * zs / zp
        g = herring(prof, zp, -1, f, 0, m, helix) - cyl(5.05, -1, f + 1, 0, 0, 48)
        for hx, hy in polar(5, 9.6):
            g -= cyl(2.3, -1, f + 1, hx, hy, 28)
        g = g.rotate([0, 0, math.degrees(phase)]).translate([C * math.cos(a), C * math.sin(a), g0])
        P[f"part:planet_{k+1}"] = (g, dict(name=f"Planet gear {k+1}", kind="printed", material="PETG", role="planet", index=k, explode=70,
                                           radial=(math.cos(a) * 0, 0), gear=True))
        P[f"part:planet_bearing_{k+1}"] = (tube(5, 2.5, g0 + 1, g0 + 5, C * math.cos(a), C * math.sin(a), 40) +
                                           tube(5, 2.5, g0 + f - 5, g0 + f - 1, C * math.cos(a), C * math.sin(a), 40),
                                           dict(name=f"Planet bearings {k+1}", kind="bought", material="steel", role="planet", index=k, explode=86))
    ring = mf.Manifold.extrude(cs(circle(R, n=180)), f + 0.01)
    gaps = herring(cs(involute(zr, m, pa, thin=thin, space=True)), zr, -1, f + 4, 0, m, helix).rotate([0, 0, 180 / zr]).translate([0, 0, -2])
    ring = (ring - gaps).translate([0, 0, g0])
    ring += tube(R, 38.6, r0, g0)
    ring = holes(ring, polar(4, 41.6, math.pi / 4), 1.3, 0, 300)
    P["part:ring"] = (ring, dict(name="Ring gear housing", kind="printed", material="PETG", explode=58, gear=True))

    # output: planet carrier with pins, held by the big bearing
    o0 = r1 + 0.0; oe = Z["output"][1] + dz
    out = cyl(27.5, o0 + 0.4, o0 + 4) + cyl(20, o0 + 4, oe - 2) + cyl(24, oe - 2.5, oe)
    for x, y in polar(N, C):
        out += cyl(2.5, g0 + 0.5, o0 + 1, x, y, 32)
    out = holes(out, polar(6, 14), 1.5, oe - 10, oe + 1) - cyl(7, o0 - 1, oe + 1)
    P["part:output"] = (out, dict(name="Output flange and planet carrier", kind="printed", material="PETG", role="output", explode=112))
    P["part:bearing_output"] = (tube(26, 23.6, o0 + 5, o0 + 12) + tube(22.4, 20, o0 + 5, o0 + 12) + tube(23.7, 22.3, o0 + 6, o0 + 11),
                                dict(name="Output bearing 61808", kind="bought", material="steel", explode=136))
    lid = cyl(R, r1, oe - 3) - cyl(28.4, r1 - 1, o0 + 4.8) - cyl(26, o0 + 4.7, o0 + 12) - cyl(24.6, o0 + 11, oe + 1)
    lobe = cyl(9, r1, oe - 3, 44, 0, 60)
    lid = (lid + lobe) - cyl(5.6, r1 - 1, oe - 5, 44, 0, 48)
    lid = holes(lid, polar(4, 41.6, math.pi / 4), 1.7, 0, 300)
    P["part:front_cap"] = (lid, dict(name="Front cap and encoder lobe", kind="printed", material="PETG", explode=160))
    pin = mf.Manifold.extrude(cs(involute(12, 0.8, math.radians(20))), 4).translate([44, 0, r1 + 1.2]) + cyl(1.6, r1 + 0.2, r1 + 9, 44, 0, 24)
    P["part:encoder_pinion"] = (pin, dict(name="Output encoder pinion", kind="printed", material="PETG", role="encoder_gear", explode=128, gear=True))

    screws = mf.Manifold()
    for x, y in polar(4, 41.6, math.pi / 4):
        screws += screw(x, y, r0 + 2, oe - 3, 2.5)
    P["part:screws_front"] = (screws, dict(name="Front screws, M2.5 x 30", kind="fastener", material="steel_dark", qty=4, explode=196))
    screws = mf.Manifold()
    for x, y in bolts:
        screws += screw(x, y, 3.0, mz1 + 8, up=False)
    P["part:screws_rear"] = (screws, dict(name="Rear screws, M3 x 35", kind="fastener", material="steel_dark", qty=4, explode=-122))
    return P, wires


# id: (corner points in mm seen from the front, wire radius, side, (net, a, b))
WIRES = {
    "wire:W01": ([(-10, 21), (-2, 27), (6, 27), (6, 21)], 0.4, "rear", ("net:VM", "buck.VIN", "driver.VM")),
    "wire:W02": ([(-28, 21), (-28, 27), (-20, 32), (8, 32), (14, 26), (22, 26), (22, 21)], 0.4, "rear", ("net:GND", "buck.GND", "driver.GND")),
    "wire:W03": ([(-28, -2), (-31, -6), (-31, -14), (-20, -20), (-8, -20)], 0.25, "rear", ("net:PWM_A", "mcu.D0", "driver.IN1")),
    "wire:W04": ([(-24, -3), (-26, -8), (-19, -23), (-8, -23)], 0.25, "rear", ("net:PWM_B", "mcu.D1", "driver.IN2")),
    "wire:W05": ([(-20, -3), (-20, -13), (-14, -26), (-8, -26)], 0.25, "rear", ("net:PWM_C", "mcu.D2", "driver.IN3")),
    "wire:W06": ([(-15, -3), (-15, -14), (-12, -29), (-8, -29)], 0.25, "rear", ("net:EN", "mcu.D3", "driver.EN")),
    "wire:W07": ([(8, -20), (11, -17), (13, -15)], 0.25, "rear", ("net:CAN_TX", "mcu.D6", "can.TX")),
    "wire:W08": ([(8, -23), (17, -20), (17, -15)], 0.25, "rear", ("net:CAN_RX", "mcu.D7", "can.RX")),
    "wire:W09": ([(9, 13), (4, 9), (4, -9), (8, -17)], 0.4, "front", ("net:5V", "buck.5V", "mcu.5V")),
    "wire:W10": ([(-5, -7), (-5, -14), (-8, -17)], 0.25, "front", ("net:ENC_CS", "mcu.D8", "encoder.CS")),
    "wire:W11": ([(-2, -7), (-2, -18)], 0.25, "front", ("net:ENC_CLK", "mcu.D9", "encoder.CLK")),
    "wire:W12": ([(1, -7), (1, -18)], 0.25, "front", ("net:ENC_DO", "mcu.D10", "encoder.DO")),
    "wire:W13": ([(-9, 14), (0, 21), (18, 23), (24, 24)], 0.4, "front", ("net:PH_A", "driver.OUT1", "motor.A")),
    "wire:W14": ([(-9, 9), (2, 15), (20, 17), (29, 18)], 0.4, "front", ("net:PH_B", "driver.OUT2", "motor.B")),
    "wire:W15": ([(-9, 18), (-4, 26), (10, 29), (18, 29)], 0.4, "front", ("net:PH_C", "driver.OUT3", "motor.C")),
}


def scene(items):
    """GLB scene in millimetres, z up, one node per id. Colours are only a fallback: the studio paints by material."""
    sc = trimesh.Scene()
    for name, m in items.items():
        sc.add_geometry(to_trimesh(m), node_name=name, geom_name=name)
    return sc
