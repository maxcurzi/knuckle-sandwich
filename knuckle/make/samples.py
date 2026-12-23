"""Representative STEP parts, built from the sizing only, used until mechanics/parts/*.step exist and in the tests.

They are NOT the real parts: stages that fall back on them say so in their output (`geometry: "representative"`).
Built with gmsh's OpenCASCADE kernel (fast to import, STEP out) rather than build123d.
"""
from __future__ import annotations
import math
import numpy as np
from . import gears


class _Occ:
    def __enter__(self):
        import gmsh
        from . import GMSH_LOCK
        GMSH_LOCK.acquire()
        self.g = gmsh
        gmsh.initialize(interruptible=False)
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("sample")
        return gmsh.model.occ

    def __exit__(self, *a):
        self.g.finalize()
        from . import GMSH_LOCK
        GMSH_LOCK.release()


def _write(occ, tags, path):
    occ.synchronize()
    import gmsh
    keep = [(3, t) for t in tags]
    for _, t in gmsh.model.getEntities(3):
        if (3, t) not in keep:
            occ.remove([(3, t)], recursive=False)
    occ.synchronize()
    gmsh.write(str(path))


def _cyl(occ, x, y, z0, z1, r):
    return occ.addCylinder(x, y, z0, 0, 0, z1 - z0, r)


def _cut(occ, a, bs):
    out, _ = occ.cut([(3, a)], [(3, b) for b in bs])
    return out[0][1]


def _fuse(occ, a, bs):
    out, _ = occ.fuse([(3, a)], [(3, b) for b in bs])
    return out[0][1]


def gear_step(path, z=12, m=1.0, pa=25.0, face=13.0, bore=4.0, hub_od=0.0, hub_h=0.0, thin=0.0):
    """Spur gear (teeth from z = 0 to face) with a straight bore; optional hub below the teeth (a sun with its flange)."""
    pts, _ = gears.involute_outline(z, m, pa, thin=thin)
    with _Occ() as occ:
        p = [occ.addPoint(x, y, 0) for x, y in pts]
        lines = [occ.addLine(p[i], p[(i + 1) % len(p)]) for i in range(len(p))]
        s = occ.addPlaneSurface([occ.addCurveLoop(lines)])
        ext = occ.extrude([(2, s)], 0, 0, face)
        body = [t for d, t in ext if d == 3][0]
        if hub_od > 0:
            body = _fuse(occ, body, [_cyl(occ, 0, 0, -hub_h, 0.0, hub_od / 2)])
        if bore > 0:
            body = _cut(occ, body, [_cyl(occ, 0, 0, -hub_h - 1, face + 1, bore / 2)])
        _write(occ, [body], path)


def carrier_step(path, rc=21.0, n_pins=3, pin_d=5.0, plate_od=76.0, plate_t=6.0, hub_od=0.0, bolt_r=31.0, n_bolts=6, bolt_d=3.4, center_d=14.0, posts=False, keep_bolt_r=False):
    """Output plate / planet carrier: pin bores on rc with bosses (or integral printed posts of the pin diameter), an arm bolt circle, a central clearance hole."""
    if not keep_bolt_r:
        bolt_r = max(bolt_r, rc + pin_d / 2 + 2.0 + 4.5)         # bolt holes clear of the pin bosses whatever the pin circle is
    plate_od = max(plate_od, 2 * (max(bolt_r, rc + pin_d / 2 + 2.0) + 5.0))
    with _Occ() as occ:
        body = _cyl(occ, 0, 0, 0, plate_t, plate_od / 2)
        angs = [2 * math.pi * k / n_pins + math.pi / 2 for k in range(n_pins)]
        if posts:
            body = _fuse(occ, body, [_cyl(occ, rc * math.cos(a), rc * math.sin(a), plate_t - 0.5, plate_t + 9.0, pin_d / 2) for a in angs])
            cuts = []
        else:
            body = _fuse(occ, body, [_cyl(occ, rc * math.cos(a), rc * math.sin(a), plate_t, plate_t + 3.0, pin_d / 2 + 2.0) for a in angs])
            cuts = [_cyl(occ, rc * math.cos(a), rc * math.sin(a), -1, plate_t + 4, pin_d / 2) for a in angs]
        cuts += [_cyl(occ, bolt_r * math.cos(2 * math.pi * (k + 0.5) / n_bolts), bolt_r * math.sin(2 * math.pi * (k + 0.5) / n_bolts), -1, plate_t + 4, bolt_d / 2) for k in range(n_bolts)]
        cuts.append(_cyl(occ, 0, 0, -1, plate_t + 4, center_d / 2))
        body = _cut(occ, body, cuts)
        _write(occ, [body], path)


def thermal_steps(folder, od=90.0, length=96.0, wall=3.0, cap=2.5, mount_z=(29.0, 33.0), motor_od=56.0, motor_z=(33.0, 60.9), vents=8):
    """Housing tube with rear cap, motor mount plate (vented) and a motor body: three STEP files that touch each other."""
    import pathlib
    folder = pathlib.Path(folder)
    ring_r = (motor_od / 2 + (od / 2 - wall)) / 2
    with _Occ() as occ:
        t = _cut(occ, _cyl(occ, 0, 0, 0, length, od / 2), [_cyl(occ, 0, 0, cap, length + 1, od / 2 - wall)])
        _write(occ, [t], folder / "housing.step")
    with _Occ() as occ:
        pl = _cyl(occ, 0, 0, mount_z[0], mount_z[1], od / 2 - wall)
        cuts = [_cyl(occ, 0, 0, mount_z[0] - 1, mount_z[1] + 1, 8.0)]
        cuts += [_cyl(occ, ring_r * math.cos(2 * math.pi * k / vents), ring_r * math.sin(2 * math.pi * k / vents), mount_z[0] - 1, mount_z[1] + 1, 4.0) for k in range(vents)]
        _write(occ, [_cut(occ, pl, cuts)], folder / "mount.step")
    with _Occ() as occ:
        _write(occ, [_cyl(occ, 0, 0, motor_z[0], motor_z[1], motor_od / 2)], folder / "motor.step")


# ---------------------------------------------------------------- thermal bodies that mechanics does not draw as one piece
def motor_lump(path, r_base: float, z0: float, z_bell0: float, r_bell: float, z1: float):
    """Lumped motor for the thermal model: the stator base (r_base, from the mount face z0 to the bell) and the bell cylinder (r_bell, to z1), one solid."""
    with _Occ() as occ:
        a = _cyl(occ, 0, 0, z0, z_bell0 + 0.5, r_base)
        b = _cyl(occ, 0, 0, z_bell0, z1, r_bell)
        _write(occ, [_fuse(occ, a, [b])], path)


def ring_from_mount(mount_step, path, z0: float, z1: float, r_big: float = 80.0):
    """REPRESENTATIVE aluminium heat ring for the case where mechanics has not drawn one: the slab z0..z1 of the plastic mount, with all its holes and
    openings, becomes the ring.  The thermal model lists it BEFORE the plastic parts, so it owns that volume and the mount keeps the rest."""
    with _Occ() as occ:
        vol = [t for d, t in occ.importShapes(str(mount_step), highestDimOnly=True) if d == 3]
        occ.synchronize()
        slab = _cyl(occ, 0, 0, z0, z1, r_big)
        out, _ = occ.intersect([(3, vol[0])], [(3, slab)])
        occ.synchronize()
        _write(occ, [t for d, t in out if d == 3], path)
