"""Output flange / planet carrier: 3D static FE (gmsh tets + CalculiX) with layer-direction strength.

Load model (all force-driven, so no stiff supports create false hot spots; three pins of the model only remove rigid-body motion):
  pins    tangential bearing pressure on every planet pin bore: Kg x T / (Np x rc) each, cosine distribution over the loaded half;
  bolts   the same torque taken out through the arm bolt holes, tangential, opposite;
  arm     a side force on the bolts (weight of arm and payload x dynamic factor), and the tilting moment of that side force
          carried as axial forces on the bolt holes (linear in x), reacted as the opposite axial forces on the central seat.
"""
from __future__ import annotations
import math, os, time
import numpy as np
from . import fea


def _merge(cs):
    """A bore split into two faces counts once per face: merge by position and radius."""
    out = []
    for c in cs:
        for o in out:
            if math.hypot(c["cx"] - o[0]["cx"], c["cy"] - o[0]["cy"]) < 0.5 and abs(c["r"] - o[0]["r"]) < 0.3:
                o.append(c); break
        else:
            out.append([c])
    return out


def classify(mesh: fea.Mesh, rc: float, pin_r: float, n_pins: int, features: dict | None = None, planet_axes=None):
    """Pin bores, arm bolt holes, the central seat and (with features) the joint holes between two plates, among the z-axis cylinders.

    features: the entry of mechanics.json `features[part id]` (pin_bore_r_mm, pin_circle_r_mm, n_pins, arm_bolt_bore_r_mm, arm_bolt_circle_r_mm,
    n_arm_bolts, bearing_seat_r_mm).  With it every feature is found by position and radius, and the answer does not depend on how many other
    holes the part has (pin bores sit on the planet axes; any other hole on the same circle is a joint hole to the other plate).
    Without it the old rules apply (arm bolts outside the pin circle: right for the stand-in plate, wrong for a real carrier).
    Returns pins, bolts, seat, joints (joints is empty without features)."""
    r_of = lambda c: math.hypot(c["cx"], c["cy"])
    if features:
        rc = float(features.get("pin_circle_r_mm", rc))
        pin_r = float(features.get("pin_bore_r_mm", pin_r))
        axes = [tuple(a) for a in planet_axes] if planet_axes else [(rc * math.cos(2 * math.pi * k / max(n_pins, 1)), rc * math.sin(2 * math.pi * k / max(n_pins, 1))) for k in range(n_pins)]
        on_axis = lambda c: min(math.hypot(c["cx"] - a[0], c["cy"] - a[1]) for a in axes) < 0.6
        circ = [c for c in mesh.cyl if abs(r_of(c) - rc) < 3.0 and c["arc"] > 2.5 and c["r"] < 2.5]       # the joint screws sit near the pin circle, not exactly on it
        pins = _merge([c for c in circ if on_axis(c) and abs(c["r"] - pin_r) < 0.35])
        joints = _merge([c for c in circ if not on_axis(c)])
        bolts = []
        if features.get("arm_bolt_circle_r_mm"):
            rb, rbr = float(features["arm_bolt_circle_r_mm"]), float(features.get("arm_bolt_bore_r_mm", 2.1))
            bolts = _merge([c for c in mesh.cyl if abs(r_of(c) - rb) < 0.5 and abs(c["r"] - rbr) < 0.3 and c["arc"] > 2.5])
        seat = []
        if features.get("bearing_seat_r_mm"):
            rs = float(features["bearing_seat_r_mm"])
            seat = sorted([c for c in mesh.cyl if r_of(c) < 0.4 and abs(c["r"] - rs) < 0.6 and c["arc"] > 2.5], key=lambda c: -(c["z1"] - c["z0"]))[:1]
        return pins, bolts, seat, joints
    pins = [c for c in mesh.cyl if abs(r_of(c) - rc) < 1.5 and pin_r - 0.45 <= c["r"] <= pin_r + 1.6 and c["arc"] > 2.5]
    pins = _merge(pins)
    rest = [c for c in mesh.cyl if not any(c is p for g in pins for p in g)]
    bolts = _merge([c for c in rest if 1.3 <= c["r"] <= 2.3 and r_of(c) > rc + 2.5 and c["arc"] > 2.5])
    seat = [c for c in rest if r_of(c) < 0.4 and c["r"] >= 4 and c["arc"] > 2.5]
    seat = sorted(seat, key=lambda c: -c["r"])[:1]
    return pins, bolts, seat, []


def _faces(mesh, group):
    return np.vstack([mesh.face_of[c["tag"]] for c in group])


def material_outside(mesh, cent, c) -> bool:
    """True when the material lies outside the cylinder (a bore or hole), False for a post or hub (material inside)."""
    zc, hz = (c["z0"] + c["z1"]) / 2, (c["z1"] - c["z0"]) / 2
    rr = np.hypot(cent[:, 0] - c["cx"], cent[:, 1] - c["cy"])
    sel = (np.abs(cent[:, 2] - zc) < hz) & (np.abs(rr - c["r"]) < 1.3)
    return bool((rr[sel] > c["r"]).sum() >= (rr[sel] < c["r"]).sum())


def _bearing_load(mesh, tris, center, direction, force, bore=True):
    """Cosine bearing pressure between a pin (or bearing) and the cylinder wall, total force on the part = force * direction.
    bore: the part has a hole (the pin pushes the wall outwards on the side the force points to); otherwise the part has a post
    (the bearing ring pushes the post inwards on the side the force comes from)."""
    d = np.asarray(direction, float); d = d / np.linalg.norm(d)
    cx, cy = center
    sgn = 1.0 if bore else -1.0

    def traction(x, n):
        rv = np.array([x[0] - cx, x[1] - cy, 0.0]); nr = np.linalg.norm(rv)
        if nr < 1e-9:
            return np.zeros(3)
        rv /= nr
        c = float(np.dot(rv, sgn * d))
        return sgn * rv * max(c, 0.0)               # cos law over the loaded half
    f, tot = fea.face_loads(mesh.nodes, tris, traction, scale_total=d * force)
    return f, tot


def _uniform_dir_load(mesh, tris, direction, force):
    d = np.asarray(direction, float); d = d / np.linalg.norm(d)
    f, tot = fea.face_loads(mesh.nodes, tris, lambda x, n: d, scale_total=d * force)
    return f


def rigid_pins(mesh: fea.Mesh):
    """Three nodes removing the six rigid-body motions, chosen far apart on the surface."""
    surf = np.unique(mesh.surf6[:, :3])
    P = mesh.nodes[surf]
    a = surf[np.argmin(P[:, 0])]
    b = surf[np.argmax(P[:, 0])]
    pa, pb = mesh.nodes[a], mesh.nodes[b]
    u = (pb - pa) / np.linalg.norm(pb - pa)
    # third node: farthest from the line a-b
    q = P - pa
    dist = np.linalg.norm(q - np.outer(q @ u, u), axis=1)
    c = surf[np.argmax(dist)]
    pc = mesh.nodes[c]
    n = np.cross(u, pc - pa); n /= np.linalg.norm(n)
    # constrain: a: x y z ; b: the two directions perpendicular to u ; c: the direction n
    # CalculiX can only fix global dofs, so use the global axes closest to those directions
    def dofs_perp(v):
        order = np.argsort(-np.abs(v))
        return [int(i) + 1 for i in order[:2]]
    fixed = [([a], 1, 3)]
    ju = int(np.argmax(np.abs(u)))
    bd = [i + 1 for i in range(3) if i != ju]
    for d in bd:
        fixed.append(([b], d, d))
    jn = int(np.argmax(np.abs(n)))
    fixed.append(([c], jn + 1, jn + 1))
    return fixed, (a, b, c)


CRIT_DIST_MM = 1.0


def _critical_distance_average(nodes, field, valid, radius):
    """Mean of `field` over all valid nodes within `radius` mm (a fixed length, so it converges with the mesh).  A sharp CAD corner makes a
    stress singularity whose peak grows without bound as the mesh is refined; failure of a printed part is governed by the stress averaged over a
    small material length (theory of critical distances: about the layer width), which is what this gives."""
    from scipy.spatial import cKDTree
    idx = np.where(valid)[0]
    tree = cKDTree(nodes[idx])
    acc = field[idx].copy(); cnt = np.ones(len(idx))
    pr = tree.query_pairs(radius, output_type="ndarray")
    if len(pr):
        np.add.at(acc, pr[:, 0], field[idx][pr[:, 1]]); np.add.at(cnt, pr[:, 0], 1)
        np.add.at(acc, pr[:, 1], field[idx][pr[:, 0]]); np.add.at(cnt, pr[:, 1], 1)
    out = np.full(len(field), np.nan)
    out[idx] = acc / cnt
    return out


def analyze(step, *, rc, pin_r, n_pins, torque_nm, kgamma, arm_force_n, arm_moment_nmm, material, zdir, h, job,
            threads=fea.THREADS, bolt_r_expected=None, features=None, planet_axes=None, role="single", pin_share=1.0):
    """role 'single': one plate takes the pin loads and passes the torque to the arm bolts (stand-in plate, cycloid output plate).
    role 'front': the front plate of a two-plate carrier: it takes `pin_share` of the pin loads directly, the rest arrives through the joint holes
    (the screws from the rear plate), and it passes the whole torque to the arm bolts.
    role 'rear': the rear plate takes (1 - pin_share) of the pin loads and gives them to the front plate through the joint holes."""
    t0 = time.time()
    try:
        return _analyze(step, rc=rc, pin_r=pin_r, n_pins=n_pins, torque_nm=torque_nm, kgamma=kgamma, arm_force_n=arm_force_n, arm_moment_nmm=arm_moment_nmm, material=material,
                        zdir=zdir, h=h, job=job, threads=threads, features=features, planet_axes=planet_axes, role=role, pin_share=pin_share, linear=False)
    except RuntimeError as e:
        if "no stress results" not in str(e):
            raise
        # a coarse mesh can curve a second-order element inside out (CalculiX: nonpositive jacobian): same mesh with straight mid-edge nodes
        r = _analyze(step, rc=rc, pin_r=pin_r, n_pins=n_pins, torque_nm=torque_nm, kgamma=kgamma, arm_force_n=arm_force_n, arm_moment_nmm=arm_moment_nmm, material=material,
                     zdir=zdir, h=h, job=job + "_lin", threads=threads, features=features, planet_axes=planet_axes, role=role, pin_share=pin_share, linear=True)
        r["t_total"] = time.time() - t0
        return r


def _analyze(step, *, rc, pin_r, n_pins, torque_nm, kgamma, arm_force_n, arm_moment_nmm, material, zdir, h, job, threads, features, planet_axes, role, pin_share, linear):
    t0 = time.time()
    mesh = fea.mesh_solids(step, h, threads=threads, linear_midnodes=linear)
    t_mesh = time.time() - t0
    pins, bolts, seat, joints = classify(mesh, rc, pin_r, n_pins, features, planet_axes)
    need_bolts = role != "rear"
    if len(pins) != n_pins or (need_bolts and len(bolts) < 3) or (role != "single" and not joints):
        raise RuntimeError("carrier features not recognised in %s: found %d pin bores (expected %d, radius %.2f at r=%.2f), %d arm bolt holes, %d joint holes; "
                           "z-axis cylinders seen: %s" % (step, len(pins), n_pins, pin_r, rc, len(bolts), len(joints),
                           [(round(c["r"], 2), round(math.hypot(c["cx"], c["cy"]), 1), round(c["arc"], 1)) for c in mesh.cyl][:25]))
    cent = mesh.nodes[mesh.tets4].mean(axis=1)
    nb = len(bolts)
    rb_mean = float(np.mean([math.hypot(g[0]["cx"], g[0]["cy"]) for g in bolts])) if bolts else 0.0
    T_mm = torque_nm * 1000.0 * kgamma
    loads = {}
    t_pins = T_mm * (pin_share if role == "front" else (1.0 - pin_share) if role == "rear" else 1.0)
    t_join = T_mm * (1.0 - pin_share)
    et_of = lambda c: np.array([-math.sin(math.atan2(c["cy"], c["cx"])), math.cos(math.atan2(c["cy"], c["cx"])), 0.0])
    for g in pins:                                   # each pin: tangential force, direction e_theta of the pin's position
        c = g[0]
        f, _ = _bearing_load(mesh, _faces(mesh, g), (c["cx"], c["cy"]), et_of(c), t_pins / (n_pins * math.hypot(c["cx"], c["cy"])), material_outside(mesh, cent, c))
        loads = fea.merge_loads(loads, f)
    if role != "single":                             # screws between the plates: the front plate receives, the rear plate gives
        sgn = 1.0 if role == "front" else -1.0
        for g in joints:
            c = g[0]
            f, _ = _bearing_load(mesh, _faces(mesh, g), (c["cx"], c["cy"]), sgn * et_of(c), t_join / (len(joints) * math.hypot(c["cx"], c["cy"])), material_outside(mesh, cent, c))
            loads = fea.merge_loads(loads, f)
    for g in bolts if need_bolts else []:            # torque out through the bolts (opposite), plus the arm side force
        c = g[0]
        fb = T_mm / (nb * math.hypot(c["cx"], c["cy"]))
        tang = -et_of(c) * fb + np.array([-1.0, 0, 0]) * arm_force_n / nb
        f, _ = _bearing_load(mesh, _faces(mesh, g), (c["cx"], c["cy"]), tang, float(np.linalg.norm(tang)), material_outside(mesh, cent, c))
        loads = fea.merge_loads(loads, f)
    seat_note = "central seat"
    seat_faces = None
    if role == "rear":
        seat, seat_note = [], "none (rear plate)"
    elif seat:
        seat_faces = mesh.face_of[seat[0]["tag"]]
        f, _ = _bearing_load(mesh, seat_faces, (seat[0]["cx"], seat[0]["cy"]), [1, 0, 0], arm_force_n, material_outside(mesh, cent, seat[0]))
        loads = fea.merge_loads(loads, f)
    else:
        seat_note = "none found: the tilting moment is left out"
    if seat and arm_moment_nmm > 0 and need_bolts:   # tilting moment as axial couples on bolts and on the seat
        xs = np.array([g[0]["cx"] for g in bolts])
        s2 = float((xs ** 2).sum())
        if s2 > 1e-9:
            for g, x in zip(bolts, xs):
                fz = arm_moment_nmm * x / s2
                if abs(fz) > 1e-9:
                    loads = fea.merge_loads(loads, _uniform_dir_load(mesh, _faces(mesh, g), [0, 0, 1], fz))
            # reaction on the seat wall: opposite axial forces, linear in x over the wall
            pts = mesh.nodes[np.unique(seat_faces)]
            wx = pts[:, 0]
            den = float((wx ** 2).sum())
            for n, x in zip(np.unique(seat_faces), wx):
                loads[n] = loads.get(n, 0) + np.array([0, 0, -arm_moment_nmm * x / den])
    fixed, pin3 = rigid_pins(mesh)
    inp = job + ".inp"
    fea.static_inp(inp, mesh, material["E_xy_mpa"], 0.38, fixed, loads)
    t_solve = fea.run_ccx(job, threads)
    res = fea.read_frd(job + ".frd", len(mesh.nodes))
    if "STRESS" not in res:
        raise RuntimeError("CalculiX wrote no stress results (see %s.dat / .sta); mesh h=%.2f mm, %d nodes" % (job, h, len(mesh.nodes)))
    s = res["STRESS"]
    rf = np.nansum(res["FORC"][:, :3], axis=0) if "FORC" in res else None
    applied = np.sum([np.asarray(v, float) for v in loads.values()], axis=0)
    rf_err = float(np.linalg.norm(rf + applied) / max(np.sum(np.linalg.norm(np.asarray(list(loads.values()), float), axis=1)), 1e-9)) if rf is not None else None
    vm = fea.von_mises(s)
    hill = fea.hill_index(np.nan_to_num(s), material["tensile_xy_mpa"], material["tensile_z_mpa"], zdir)
    hill[np.isnan(s).any(axis=1)] = np.nan
    # nodes next to the three rigid-body pins are not physical: leave them out
    near = np.linalg.norm(mesh.nodes[:, None, :] - mesh.nodes[list(pin3)][None, :, :], axis=2).min(axis=1) < 2.5 * h
    valid = ~np.isnan(vm) & ~near
    hill_raw = hill.copy()
    hill = _critical_distance_average(mesh.nodes, hill, valid, CRIT_DIST_MM)
    si = 1.0 / np.sqrt(np.nanmax(hill[valid]))
    sf_iso = material["tensile_xy_mpa"] / float(np.nanmax(vm[valid]))
    where = int(np.nanargmax(np.where(valid, hill, -1)))
    sf_load = np.full(len(vm), np.nan)
    sf_load[valid] = 1.0 / np.sqrt(np.maximum(hill[valid], 1e-12))
    return dict(mesh=mesh, vm=vm, hill=hill, sf_layer=float(si), sf_layer_node=float(1.0 / np.sqrt(np.nanmax(hill_raw[valid]))), sf_iso=float(sf_iso), vm_max=float(np.nanmax(vm[valid])),
                where_xyz=mesh.nodes[where].tolist(), valid=valid, t_mesh=t_mesh, t_solve=t_solve, t_total=time.time() - t0,
                n_nodes=len(mesh.nodes), n_tets=len(mesh.tets10), n_pins=len(pins), n_bolts=nb, n_joints=len(joints), bolt_r=rb_mean, bolt_t=float(min(max(c["z1"] - c["z0"] for c in g) for g in (bolts or joints))), seat=seat_note, linear_midnodes=linear, rf_error=rf_err,
                disp_max=float(np.nanmax(np.linalg.norm(res["DISP"][:, :3], axis=1))), sf_node=sf_load, h=h)
