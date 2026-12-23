"""Steady thermal model of the motor, its mount and the housing, on the real parts.

Geometry: the STEP files of the printed parts (and the aluminium heat ring when there is one) are fused into one conformal tet mesh together with a
LUMPED motor body (a stator-base cylinder and a bell cylinder, uniform heat, k = 15 W/mK: its inside is not modelled).
Heat leaves through
  * the outer skin (natural convection plus radiation, one coefficient h_out),
  * every inner face towards a lumped cavity-air node (h_in), and that node exchanges air with the room through the side vents (stack effect, G_vent).
Honest limits (all repeated in stress.json and docs/reports/thermal_table.md):
  * touching faces are fused: no contact resistance at the printed or screwed joints;
  * the front end of the housing is left adiabatic (it joins the gear stack, which is not modelled): slightly pessimistic;
  * only the copper loss of the motor is a source (no friction, iron, driver or MCU heat);
  * the film coefficients and the vent flow are ESTIMATES with a wide spread: see FILM_SETS.

The model is LINEAR in the heat and the sinks, so only two CalculiX runs are needed per set of film coefficients: `a` (1 W in the motor, every sink at 0 K)
and `b` (no heat, cavity air at 1 K).  The cavity temperature then follows from one scalar energy balance, including the vent flow (which grows with the
square root of the air temperature rise).  Every power, material scale or vent state afterwards costs nothing.
"""
from __future__ import annotations
import math, time
from dataclasses import dataclass, field
import numpy as np
from . import fea

K_ALU = 167.0            # W/mK, 6082-T6 / 6061-T6 (range 150 to 200 for the common alloys)
K_MOTOR = 15.0           # W/mK, lumped motor body: it is nearly isothermal, so the exact value hardly matters
RHO_CP_AIR = 1.18 * 1007.0   # J/m3K at 25 C

# Film coefficient sets (W/m2K; they include radiation).  Spread comes from: textbook correlations for natural convection on a vertical
# cylinder 5 to 8 (dT 15 to 40 K, L 0.1 m) plus radiation 5 to 6 (emissivity 0.85 to 0.95, view factor below 1 in concave places); inside the closed
# bay the natural convection is weak and the radiation between facing plastic surfaces dominates (4 to 10).  The vent discharge coefficient of an
# opening with flow in both directions is 0.3 to 0.7 (measured values in the building-ventilation literature).
FILM_SETS = {
    "low":     dict(h_out=7.0,  h_in=5.0,  cd=0.3),
    "nominal": dict(h_out=10.0, h_in=8.0,  cd=0.6),
    "high":    dict(h_out=13.0, h_in=11.0, cd=0.7),
}
UNCERTAINTY_TEXT = ("h_out 10 W/m2K (7 to 13) is natural convection plus radiation on the outer skin; h_in 8 W/m2K (5 to 11) is the same inside the closed bay, "
                    "where radiation between plastic surfaces carries most of it; the vent discharge coefficient is 0.6 (0.3 to 0.7). The resulting temperature rise "
                    "is uncertain by about +50 % / -20 % (low set / high set). They are textbook estimates, not measurements of this joint.")


@dataclass
class Vent:
    """Side slots of the housing: area_mm2 in total, n slots of height_mm, each width_mm wide.  Flow in both directions through each slot (stack effect)."""
    area_mm2: float
    height_mm: float
    width_mm: float = 5.0
    source: str = ""

    def conductance(self, theta_k: float, t_amb_c: float, cd: float) -> float:
        """W/K of the exchange between the cavity air (theta kelvin above the room) and the room."""
        if self.area_mm2 <= 0 or theta_k <= 1e-9:
            return 0.0
        n = self.area_mm2 / (self.height_mm * self.width_mm)
        # one tall opening, air in at the bottom and out at the top (neutral plane at mid height): Q = (Cd w / 3) sqrt(g H^3 dT / T) per slot
        q = n * (cd * self.width_mm * 1e-3 / 3.0) * math.sqrt(9.81 * (self.height_mm * 1e-3) ** 3 * theta_k / (t_amb_c + 273.15))
        return RHO_CP_AIR * q


@dataclass
class Model:
    mesh: fea.Mesh
    names: list
    roles: list
    k: list
    outer: np.ndarray          # tri6 of the outer skin
    inner: np.ndarray          # tri6 facing the cavity air
    adiabatic: np.ndarray      # tri6 left without film
    area_outer_mm2: float
    area_inner_mm2: float
    t_mesh: float = 0.0
    note: dict = field(default_factory=dict)


def _tri_area(nodes, tris):
    p = nodes[tris[:, :3]]
    return 0.5 * np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1)


def build(steps: list, names: list, roles: list, k_w_mk: list, h_mesh: float = 6.0, threads: int = fea.THREADS, front_adiabatic_z: float | None = None) -> Model:
    """steps: STEP files (several are fused conformally); roles: 'motor' | 'plastic' | 'metal' per file; k_w_mk per file.
    front_adiabatic_z: faces on the plane z >= this at radius > 30 mm have no film (the joint to the gear stack)."""
    mesh, last = None, None
    # gmsh sometimes cannot tetrahedralise a fused set of real parts ("PLC error"); another surface mesher or a finer size often can.  Every try runs in its own process.
    tries = ((h_mesh, min(1.2, h_mesh / 4), 6, True), (h_mesh, min(1.2, h_mesh / 4), 6, False), (h_mesh, 0.7, 5, True), (h_mesh, 1.0, 1, True), (h_mesh * 0.75, 0.5, 6, True), (h_mesh * 0.75, 0.5, 5, False), (h_mesh * 0.6, 0.35, 6, True))
    for hm, hmin, a2, fp in tries:
        try:
            mesh = fea.mesh_solids_isolated(steps, hm, hole_r_max=0.0, refine=1.0, threads=threads, algo3d=1, h_min=hmin, linear_midnodes=True, detect_cylinders=False, size_from_points=fp, algo2d=a2)
            break
        except Exception as e:
            last = e
            if "share nodes" not in str(e) and "PLC" not in str(e) and "mesh" not in str(e).lower():
                raise
    if mesh is None:
        raise last
    surf = mesh.surf6
    surf = surf[fea.free_faces(mesh, surf)]                    # internal faces between fused bodies carry no film
    c = mesh.nodes[surf[:, :3]].mean(axis=1)
    rr = np.hypot(c[:, 0], c[:, 1])
    # skin of the housing: the largest radius among the non-motor bodies
    non = [i for i, r in enumerate(roles) if r != "motor"]
    ids = np.unique(np.concatenate([mesh.tets10[mesh.body_elems[i]].ravel() for i in non]))
    rmax = float(np.hypot(mesh.nodes[ids, 0], mesh.nodes[ids, 1]).max())
    zmin = float(mesh.nodes[ids, 2].min())
    zmax = float(mesh.nodes[ids, 2].max())
    outer = (rr >= 0.985 * rmax) | (c[:, 2] <= zmin + 0.05)
    adia = np.zeros(len(surf), bool)
    if front_adiabatic_z is not None:
        adia = (c[:, 2] >= front_adiabatic_z - 0.05) & (rr > 30.0)
    else:
        adia = (c[:, 2] >= zmax - 0.05) & (rr > 30.0)
    outer &= ~adia
    inner = ~outer & ~adia
    return Model(mesh, list(names), list(roles), list(k_w_mk), surf[outer], surf[inner], surf[adia],
                 float(_tri_area(mesh.nodes, surf[outer]).sum()), float(_tri_area(mesh.nodes, surf[inner]).sum()), t_mesh=mesh.t_mesh,
                 note=dict(rmax_mm=round(rmax, 2), zmin_mm=round(zmin, 2), zmax_mm=round(zmax, 2), nodes=len(mesh.nodes), tets=len(mesh.tets10)))


def _run(model: Model, job: str, heat_w: float, h_out: float, h_in: float, t_cav: float, k_scale: dict | None = None):
    """One CalculiX run: heat_w in the motor, outer sink 0, cavity sink t_cav (relative kelvin).  Returns nodal temperature rise (K)."""
    mesh = model.mesh
    vol_motor = sum(mesh.volume(mesh.body_elems[i]) for i, r in enumerate(model.roles) if r == "motor")
    bodies = []
    for i, r in enumerate(model.roles):
        ids = mesh.body_elems[i]
        k = model.k[i] * (k_scale or {}).get(model.names[i], 1.0)
        bodies.append((ids, k, heat_w / vol_motor if r == "motor" else 0.0))
    fea.thermal_inp(job + ".inp", mesh, bodies, [(model.outer, h_out, 0.0), (model.inner, h_in, t_cav)])
    t = fea.run_ccx(job)
    T = fea.read_frd(job + ".frd", len(mesh.nodes))
    T = T["NDTEMP"][:, 0] if "NDTEMP" in T else list(T.values())[0][:, 0]
    return T, t


def _film_heat(model: Model, T, which: str, h: float, sink: float):
    """W flowing from the solid into the film on the outer or inner faces (T in kelvin above ambient, h in W/m2K)."""
    tris = model.outer if which == "outer" else model.inner
    a = _tri_area(model.mesh.nodes, tris)
    tm = T[tris[:, :3]].mean(axis=1)
    return float((h * 1e-6) * (a * (tm - sink)).sum())


@dataclass
class Basis:
    """The two linear responses for one set of film coefficients."""
    films: dict
    a: np.ndarray            # K per W
    b: np.ndarray            # K per K of cavity air
    qa_in: float             # W into the cavity air per W of motor loss (cavity air at ambient)
    gc: float                # W/K from the cavity air into the walls (film conductance inside, with the solid responding)
    seconds: float = 0.0


def solve_basis(model: Model, job: str, films: dict, k_scale: dict | None = None) -> Basis:
    t0 = time.time()
    Ta, _ = _run(model, job + "_a", 1.0, films["h_out"], films["h_in"], 0.0, k_scale)
    Tb, _ = _run(model, job + "_b", 0.0, films["h_out"], films["h_in"], 1.0, k_scale)
    qa = _film_heat(model, Ta, "inner", films["h_in"], 0.0)
    qb = _film_heat(model, Tb, "inner", films["h_in"], 1.0)      # negative: the walls warm the air less than the air at 1 K would
    return Basis(films, Ta, Tb, qa, -qb, time.time() - t0)


def combine(model: Model, basis: Basis, power_w: float, t_amb_c: float, vent: Vent | None):
    """Temperatures for one motor loss.  Solves  qa P = theta (Gc + G_vent(theta))  for the cavity air rise theta, then superposes a and b."""
    qa, gc, cd = basis.qa_in * power_w, basis.gc, basis.films.get("cd", 0.6)
    theta = qa / gc if gc > 0 else 0.0
    for _ in range(60):
        g = vent.conductance(theta, t_amb_c, cd) if vent else 0.0
        new = qa / (gc + g)
        if abs(new - theta) < 1e-6:
            theta = new
            break
        theta = 0.5 * (theta + new)
    g = vent.conductance(theta, t_amb_c, cd) if vent else 0.0
    rise = power_w * basis.a + theta * basis.b
    mesh = model.mesh
    out = dict(T=t_amb_c + rise, rise=rise, theta_cavity_k=float(theta), t_cavity_c=float(t_amb_c + theta), g_vent_w_per_k=float(g),
               g_cavity_wall_w_per_k=float(gc), per_body=[])
    for i, role in enumerate(model.roles):
        nodes = np.unique(mesh.tets10[mesh.body_elems[i]])
        v = rise[nodes]
        out["per_body"].append(dict(name=model.names[i], role=role, t_max=float(t_amb_c + np.nanmax(v)), t_mean=float(t_amb_c + np.nanmean(v)), t_min=float(t_amb_c + np.nanmin(v))))
    mi = model.roles.index("motor")
    out["t_motor_c"] = out["per_body"][mi]["t_mean"]
    out["r_case_ambient_k_per_w"] = float((out["t_motor_c"] - t_amb_c) / power_w) if power_w else 0.0
    # energy balance: heat to the room through the skin and the vents must equal the motor loss
    q_skin = _film_heat(model, rise, "outer", basis.films["h_out"], 0.0)
    q_vent = g * theta
    out["energy_balance"] = dict(power_w=power_w, skin_w=q_skin, vents_w=q_vent, closure=float((q_skin + q_vent) / power_w) if power_w else 1.0)
    return out


def winding_rise(power_w: float, r_wc_k_per_w: float) -> float:
    return power_w * r_wc_k_per_w


# ====================================================================================== the real parts
def _material_k(mats: dict, name: str) -> tuple[float, float]:
    from . import mech
    m = mats[mech.material_key(name)]
    return float(m["k_w_mk"]), float(m["t_max_c"])


def vent_from_housing(housing_stl, vent_area_mm2: float, width_mm: float = 5.0) -> Vent:
    """Height of the slots, measured on the real housing: the floors (facing up) and ceilings (facing down) of the slots are the biggest horizontal
    faces inside the wall band, away from the two ends of the housing."""
    import trimesh
    m = trimesh.load(str(housing_stl), force="mesh")
    ro = float(np.hypot(m.vertices[:, 0], m.vertices[:, 1]).max())
    z0, z1 = float(m.bounds[0][2]), float(m.bounds[1][2])
    c = m.triangles_center
    rr = np.hypot(c[:, 0], c[:, 1])
    band = (rr > ro - 3.3) & (rr < ro - 0.15) & (c[:, 2] > z0 + 1.5) & (c[:, 2] < z1 - 1.5) & (m.area_faces > 0.05)
    up = band & (m.face_normals[:, 2] > 0.95)
    dn = band & (m.face_normals[:, 2] < -0.95)
    h = 0.0
    if up.any() and dn.any():
        def level(sel):
            z = np.round(c[sel, 2], 1)
            tot = {}
            for zz, a in zip(z, m.area_faces[sel]):
                tot[zz] = tot.get(zz, 0.0) + a
            return max(tot, key=tot.get)
        h = float(abs(level(dn) - level(up)))
    return Vent(vent_area_mm2, max(h, 1.0), width_mm, source="area from mechanics.json vent_area_mm2, slot height %.1f mm measured on housing.stl, slot width %.1f mm (housing.vent_mm)" % (h, width_mm))


def real_scene(mech_dir, parts, sz: dict, layout: dict | None, motor_lib: dict, mats: dict, work, ring: str = "auto", material: str | None = None,
               mech_json: dict | None = None, h_mesh: float = 6.0):
    """Collect STEP files and conductivities for the thermal model.  ring: 'auto' (the real heat ring when mechanics drew one, otherwise none),
    'none' (the motor bolts to the plastic mount; a drawn ring is left out), 'synthetic' (a representative 2 mm ring replacing the top 2 mm of the
    plastic mount and of the housing foot).  material: library key that replaces the material of every printed part."""
    from pathlib import Path
    import trimesh
    from . import samples, mech
    mech_dir, work = Path(mech_dir), Path(work)
    work.mkdir(parents=True, exist_ok=True)

    def step_of(p):
        rel = p.files.get("step", "") if p else ""
        q = mech_dir / rel if rel else None
        return q if q is not None and q.exists() else None

    def find(pid):
        return next((p for p in parts if p.id == pid), None)
    housing, mount, cap, hring = find("part:housing"), find("part:mount"), find("part:rear_cap"), find("part:heat_ring")
    if not (step_of(housing) and step_of(mount)):
        raise FileNotFoundError("mechanics has no STEP for part:housing and part:mount")
    mname = lambda p, fb: material or (p.material if p and p.material else fb)
    fallback = sz.get("material_housing", "PETG")
    steps, names, roles, ks, info = [], [], [], [], {}
    z_motor0 = float(layout["z"]["motor"][0]) if layout else 29.0
    use_ring = (ring == "auto" and hring is not None and step_of(hring)) or ring == "synthetic"
    mount_step = step_of(mount)
    ring_step = None
    if ring == "synthetic":
        samples.ring_from_mount(mount_step, work / "ring_synth.step", z_motor0 - 2.0, z_motor0)
        ring_step = work / "ring_synth.step"
        info["ring"] = "representative: the top 2 mm of the drawn plastic mount (with all its openings) are aluminium (167 W/mK) instead; mechanics has not drawn a ring"
    elif use_ring:
        ring_step = step_of(hring)
        info["ring"] = "real part:heat_ring from mechanics"
    else:
        info["ring"] = "none: the motor bolts to the plastic mount" if hring is None else \
            "none: the drawn heat ring is LEFT OUT although mechanics drew the open-frame mount for it (no plate under the motor): a study case only"
    k_h, t_h = _material_k(mats, mname(housing, fallback))
    k_m, t_m = _material_k(mats, mname(mount, fallback))
    if ring_step is not None:                               # first: where parts overlap, the first one listed owns the volume
        steps.append(ring_step); names.append("heat_ring"); roles.append("metal"); ks.append(K_ALU)
    steps += [step_of(housing), mount_step]; names += ["housing", "mount"]; roles += ["plastic", "plastic"]; ks += [k_h, k_m]
    info["materials"] = {"housing": mname(housing, fallback), "mount": mname(mount, fallback)}
    info["t_max_c"] = {"housing": t_h, "mount": t_m}
    if cap is not None and step_of(cap):
        k_c, t_c = _material_k(mats, mname(cap, fallback))
        steps.append(step_of(cap)); names.append("rear_cap"); roles.append("plastic"); ks.append(k_c)
        info["materials"]["rear_cap"] = mname(cap, fallback); info["t_max_c"]["rear_cap"] = t_c
    # the lumped motor: stator base up to the bell, then the bell cylinder; heights from the real bell and the layout
    bell = find("part:motor_bell")
    mech_lib = motor_lib["mech"]
    zb0, zb1 = z_motor0 + 7.3, z_motor0 + float(mech_lib["body_h_mm"])
    if bell is not None and bell.files.get("stl") and (mech_dir / bell.files["stl"]).exists():
        b = trimesh.load(str(mech_dir / bell.files["stl"]), force="mesh").bounds
        zb0, zb1 = float(b[0][2]), float(b[1][2])
    (work).mkdir(parents=True, exist_ok=True)
    samples.motor_lump(work / "motor_lump.step", float(mech_lib.get("stator_base_od_mm", 37.0)) / 2, z_motor0, zb0, float(mech_lib["od_mm"]) / 2, zb1)
    steps.append(work / "motor_lump.step"); names.append("motor"); roles.append("motor"); ks.append(K_MOTOR)
    info["motor_lump"] = dict(base_r_mm=float(mech_lib.get("stator_base_od_mm", 37.0)) / 2, z_base_mm=z_motor0, z_bell_mm=[round(zb0, 2), round(zb1, 2)], bell_r_mm=float(mech_lib["od_mm"]) / 2)
    vent_area = float((mech_json or {}).get("vent_area_mm2", 0.0) or 0.0)
    vent = vent_from_housing(mech_dir / housing.files["stl"], vent_area) if vent_area > 0 and housing.files.get("stl") else None
    return dict(steps=steps, names=names, roles=roles, k=ks, vent=vent, info=info)
