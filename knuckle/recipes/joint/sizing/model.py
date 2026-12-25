"""The sizing model: reducer tables, material-independent and material-dependent evaluation. Everything works on numpy arrays.

Conventions (docs/ARCHITECTURE.md): phase-amplitude currents, Kt in Nm/A amplitude, copper loss 1.5 R i^2, back-EMF (2/3) Kt w,
voltage limit v_bus/sqrt(3). Lengths mm, stresses MPa, torques Nm, temperatures degC.

Every constant that is not in library/*.json comes from `lib.K`, with its source there.
"""
from __future__ import annotations
from dataclasses import dataclass, field
import numpy as np
from .lib import K, Lib
from . import stack
from .gears import (lewis_y, alpha_t, undercut_min_teeth, contact_ratio_external, hertz_estar, cycloid_rho_min)
from knuckle.schema import JointRequirements

PL_REASONS = ["assembly (teeth must divide among the planets)", "planets collide", "tooth undercut", "contact ratio below 1.1",
              "teeth too fine to print", "face width too wide for the module", "no planet bearing fits",
              "no standard steel pin fits this face width", "herringbone half faces too narrow (spur only where they cannot fit)",
              "herringbone is the default: spur gears only where the face is too narrow"]
CY_REASONS = ["ring lobes overlap", "cusp or undercut of the disc", "eccentric bearing too big for the eccentricity",
              "disc wall to the pin holes", "disc wall to the eccentric bearing", "pin holes too close together", "no pin bearing"]
# requirement-type constraints (soft in the sense that the nearest design is reported when they cannot all be met)
REQS = ["torque_peak_nm", "torque_cont_nm", "speed_min_rad_s", "od_max_mm", "length_max_mm", "mass_max_g", "backlash_max_deg", "bom_max_gbp"]
REQ_SHORT = ["peak torque", "continuous torque", "speed at load", "outer diameter", "length", "mass", "backlash", "parts cost"]
CAP_LABELS_PL = ["driver peak current", "motor current limit", "bus voltage", "winding heating at peak", "driver heating over the peak",
                 "sun tooth bending", "planet tooth bending", "ring tooth bending", "sun-planet contact stress", "planet-ring contact stress",
                 "planet pin bending", "planet bearing static load", "-"]
CAP_LABELS_CY = ["driver peak current", "motor current limit", "bus voltage", "winding heating at peak", "driver heating over the peak", "-", "-", "-",
                 "-", "disc lobe contact stress", "output pin bending", "eccentric bearing static load", "pin roller bearing static load"]
CONT_LABELS = ["driver current", "motor copper-loss limit", "winding temperature", "driver temperature", "housing temperature",
               "motor mount temperature", "motor current limit", "sun tooth bending (continuous)", "planet tooth bending (continuous)", "ring tooth bending (continuous)",
               "sun-planet contact stress (continuous)", "planet-ring contact stress (continuous)", "bearing life"]


def sel(a, idx):
    return np.asarray(a)[idx]


def qroot(a2, a1, c):
    """Largest non-negative root of a2 x^2 + a1 x + c = 0 where c <= 0 means feasible at x = 0. Zero if c > 0."""
    a2 = np.maximum(a2, 1e-30)
    disc = np.maximum(a1 * a1 - 4 * a2 * c, 0.0)
    x = (-a1 + np.sqrt(disc)) / (2 * a2)
    return np.where(c > 0, 0.0, np.maximum(x, 0.0))


@dataclass
class Env:
    req: JointRequirements
    lib: Lib
    mot: dict
    motor_ids: list
    drv: dict
    driver_ids: list
    mcu_id: str
    mat: dict
    mat_ids: list
    board: list
    out_bearings: list          # library ids, ascending bore
    planet_bearings: list
    roller_bearings: list
    ecc_bearings: list
    t_grav: float
    t_cont: float
    t_peak: float
    r_mount: float = 13.0
    r_wh_scale: float = 1.0
    window_violated: bool = False
    hx_locked: bool = False
    gear_idx: list = field(default_factory=list)       # materials the library allows for gears (gear_ok) or the engineer locked
    house_idx: list = field(default_factory=list)      # materials allowed for the housing and motor mount (motor_mount_ok) or locked
    _stack: dict = field(default_factory=dict)

    # ------------------------------------------------------------------ construction
    @staticmethod
    def make(req: JointRequirements, lib: Lib, fixed: dict | None = None) -> "Env":
        """`fixed` holds locks and params by short name: motor, driver, mcu, thermal.r_wh_scale (1.0 plain plastic mount)."""
        fixed = fixed or {}
        mids = list(lib.motor_ids)
        if fixed.get("motor") is not None:
            if fixed["motor"] in lib.excluded_motors:
                raise ValueError(f"motor {fixed['motor']} cannot be used: {lib.excluded_motors[fixed['motor']]}")
            if fixed["motor"] not in mids:
                raise ValueError(f"unknown motor {fixed['motor']!r}; library has {list(lib.raw_motors)}")
            mids = [fixed["motor"]]
        dids = list(lib.driver_ids)
        if fixed.get("driver") is not None:
            if fixed["driver"] not in dids:
                raise ValueError(f"unknown driver {fixed['driver']!r}; library has {dids}")
            dids = [fixed["driver"]]
        mcu = fixed.get("mcu") or lib.mcu_ids[0]
        mots = lib.motor_arrays()
        sel_m = [lib.motor_ids.index(m) for m in mids]
        mot = {k: v[sel_m] for k, v in mots.items()}
        drvs = lib.driver_arrays()
        sel_d = [lib.driver_ids.index(d) for d in dids]
        drv = {k: v[sel_d] for k, v in drvs.items()}
        mat = lib.mat_arrays()
        board = [lib.board_geometry(req.can_bus, req.output_encoder, d, mcu) for d in dids]
        bear = lib.raw_bearings
        by_bore = lambda ids: sorted(ids, key=lambda b: (bear[b]["id"], bear[b]["od"]))
        out_b = by_bore([b for b, v in bear.items() if v["od"] >= 35])
        planet_b = by_bore([b for b, v in bear.items() if 3 <= v["id"] <= 10 and v["od"] <= 19 and v["w"] <= 6])
        roller_b = by_bore([b for b, v in bear.items() if 3 <= v["id"] <= 5 and 8 <= v["od"] <= 13])
        ecc_b = by_bore([b for b, v in bear.items() if 10 <= v["id"] <= 25 and v["od"] <= 37])
        if fixed.get("bearing.planet") in planet_b:
            planet_b = [fixed["bearing.planet"]]
        if fixed.get("bearing.output") in out_b:
            out_b = [fixed["bearing.output"]]
        t_grav = 9.81 * (req.payload_kg * req.arm_length_m + 0.3 * req.arm_length_m * req.arm_length_m / 2.0)
        gi = [i for i, m in enumerate(lib.mat_ids) if mat["gear_ok"][i]]
        hi = [i for i, m in enumerate(lib.mat_ids) if mat["mount_ok"][i]]
        for key, lst in (("material.gears", gi), ("material.housing", hi)):
            v = fixed.get(key)
            if v is not None:
                if v not in lib.mat_ids:
                    raise ValueError(f"unknown material {v!r}; library has {lib.mat_ids}")
                if lib.mat_ids.index(v) not in lst:
                    lst.append(lib.mat_ids.index(v))           # a lock wins; a check then fails loudly (check:material.*)
        env = Env(req, lib, mot, mids, drv, dids, mcu, mat, lib.mat_ids, board, out_b, planet_b, roller_b, ecc_b,
                  t_grav, max(req.torque_cont_nm, t_grav), req.torque_peak_nm,
                  float(lib.thermal.get("r_mount_k_w", K.r_mount_default_k_w)), float(fixed.get("thermal.r_wh_scale", 1.0)),
                  hx_locked=fixed.get("reducer.helix_deg") is not None, gear_idx=gi, house_idx=hi)
        env.lib_fixed = dict(fixed)
        return env

    def stack_consts(self, kind: str) -> dict:
        """Baseline constants of the axial stack per (motor, output bearing), from spec.solve (cached)."""
        if kind in self._stack:
            return self._stack[kind]
        M, B = len(self.motor_ids), len(self.out_bearings)
        keys = ("g0", "brg0")
        tab = {k: np.full((M, B), np.nan) for k in keys}
        common = {}
        for i, m in enumerate(self.motor_ids):
            for j, b in enumerate(self.out_bearings):
                try:
                    bl = stack.baseline(m, b, kind)
                except Exception:
                    continue
                for k in keys:
                    tab[k][i, j] = bl[k]
                common = bl
        tab.update(gap=common.get("gap", 0.4), shim=common.get("shim", 0.4), chain=common.get("chain", 13.1), tr=common.get("tr", 4.0),
                   tf0=common.get("tf0", 4.5), face_plate=common.get("face_plate", 4.6))
        self._stack[kind] = tab
        return tab

    # material tables, (G, H) with g = gear material, h = housing (ring) material
    def mat_tables(self):
        if not hasattr(self, "_mt"):
            m = self.mat
            Est_pair = hertz_estar(m["E"][:, None], m["E"][None, :])
            ac_pair = np.minimum(m["ac"][:, None], m["ac"][None, :])
            Est_gg = hertz_estar(m["E"], m["E"])
            self._mt = dict(HS_pair=ac_pair**2 / Est_pair, HS_gg=m["ac"] ** 2 / Est_gg, HS_gg_pk=m["acp"] ** 2 / Est_gg)
        return self._mt

    @property
    def G(self):
        return len(self.mat_ids)

    def combos(self):
        """All (motor, driver) pairs allowed by the bus voltage window. Returns cm, cd, dead_voltage (count of pairs removed)."""
        M, D = len(self.motor_ids), len(self.driver_ids)
        cm, cd = np.meshgrid(np.arange(M), np.arange(D), indexing="ij")
        cm, cd = cm.ravel(), cd.ravel()
        ok = (self.drv["vmin"][cd] <= self.req.bus_v) & (self.req.bus_v <= self.drv["vmax"][cd])
        if not ok.any():
            self.window_violated = True          # no driver takes this voltage: keep them all so the nearest design can still be named
            return cm, cd, 0
        return cm[ok], cd[ok], int((~ok).sum())


# ====================================================================== reducer tables
def _floor_half(x):
    return np.floor(x * 2.0) / 2.0


def planetary_table(env: Env, P: dict) -> dict:
    """P: arrays zs zp n mod pa hx face. Adds geometry, rule flags and per-Nm stress coefficients. Clearance is derived."""
    zs, zp, n = (np.asarray(P[k], float) for k in ("zs", "zp", "n"))
    mod, pa, hx, face = (np.asarray(P[k], float) for k in ("mod", "pa", "hx", "face"))
    zr = zs + 2 * zp
    at = alpha_t(pa, hx)
    mn = mod * np.cos(np.radians(hx))
    rs, rp, rr = zs * mod / 2, zp * mod / 2, zr * mod / 2
    rc = rs + rp
    ratio = 1 + zr / zs
    eta, tc = K.eta_planetary, K.tc_planetary_nm
    fails = []
    fails.append((zs + zr) % n != 0)
    fails.append(2 * rc * np.sin(np.pi / n) - 2 * (rp + mn) < K.tip_gap_min_mm)
    zmin = np.ceil(undercut_min_teeth(pa, hx) - 1e-9)
    fails.append((zs < zmin) | (zp < zmin))
    eps = contact_ratio_external(zs, zp, mod, pa, hx)
    fails.append(eps < K.contact_ratio_min)
    fails.append(np.pi * mn / 2 < K.min_tooth_pitch_thickness_mm)
    fails.append(face / mn > K.face_over_module_max)
    # planet bearing: cheapest that fits and whose steel pin holds Tp, else the widest bore that fits (its pin then caps the torque)
    bear = env.lib.raw_bearings
    root_d_p = 2 * (rp - 1.25 * mod)                              # mech/spec.py: 1.5 mm of plastic under the planet teeth
    Ft1 = 1000.0 / (ratio * eta) / (n * rs)                     # tangential force per planet per Nm transmitted, N
    L_pin = face + 2.5
    M1 = (2 * Ft1) * L_pin / 4.0                                 # N mm per Nm
    best_price = np.full(zs.shape, np.inf); best_bore = np.zeros(zs.shape); best_idx = np.full(zs.shape, -1)
    fit_any = np.zeros(zs.shape, bool)
    t_ref = max(env.t_peak, 0.05) + tc
    pin_ok_stress = 0.6 * K.steel_pin_allow_mpa
    cand_price = np.full(zs.shape, np.inf); cand_idx = np.full(zs.shape, -1); cand_bore = np.zeros(zs.shape)
    gap = 0.4                                                    # mech/spec.py fit.running_gap_mm
    pin_fit = np.zeros(zs.shape, bool)
    for bi, bid in enumerate(env.planet_bearings):
        b = bear[bid]
        fit = (root_d_p - b["od"]) >= 2 * K.planet_wall_min_mm
        sig = 32 * M1 * t_ref / (np.pi * b["id"] ** 3)
        okp = fit & (sig <= pin_ok_stress)
        better = okp & ((2 * b["price_gbp"] < best_price) | ((2 * b["price_gbp"] == best_price) & (b["id"] > best_bore)))
        best_price = np.where(better, 2 * b["price_gbp"], best_price); best_bore = np.where(better, b["id"], best_bore)
        best_idx = np.where(better, bi, best_idx)
        fit_any |= fit
        wider = fit & (b["id"] > cand_bore)
        cand_bore = np.where(wider, b["id"], cand_bore); cand_idx = np.where(wider, bi, cand_idx)
    pb_idx = np.where(best_idx >= 0, best_idx, cand_idx).astype(int)
    fails.append(~fit_any)
    pb_id = np.array([bear[b]["id"] for b in env.planet_bearings] + [1.0], float)[pb_idx]
    # steel pins come in stock lengths only: spec.solve needs one between face + 5.5 and face + 7.3 mm
    fails.append(~stack.pin_window_ok(pb_id, face + 2 * gap + 2.5 + 2.2, face + 2 * gap + 2.5 + 4.0))
    # herringbone is the default: it needs a half face of at least 3 mm or 0.35 axial pitches; a spur gear is only drawn where it cannot fit
    px = np.pi * mod * np.cos(np.radians(K.herringbone_deg)) / np.tan(np.radians(K.herringbone_deg))
    herr_ok = face / 2 >= np.maximum(K.herringbone_half_min_mm, K.herringbone_axial_pitches * px)
    hx_locked = env.hx_locked
    fails.append((hx > 0) & ~herr_ok)
    fails.append((hx == 0) & herr_ok & (not hx_locked))
    F = np.stack(fails, 0)
    ok = ~F.any(0)
    reason = np.where(ok, 0, 1 + np.argmax(F, 0))
    # ---- stress coefficients per Nm of transmitted output torque
    Ys, Yp = lewis_y(zs, pa, hx), lewis_y(zp, pa, hx)
    Yr = lewis_y(np.full_like(zs, 1e4), pa, 0.0)
    kb = lambda Y: K.k_gamma * Ft1 / (face * mn * Y)
    rho_s, rho_p, rho_r = rs * np.sin(at), rp * np.sin(at), rr * np.sin(at)
    rho_sp = 1.0 / (1.0 / rho_s + 1.0 / rho_p)
    rho_pr = 1.0 / np.maximum(1.0 / rho_p - 1.0 / rho_r, 1e-9)
    f_sp = K.k_gamma * Ft1 / (face * np.cos(at)) / (np.pi * rho_sp)
    f_pr = K.k_gamma * Ft1 / (face * np.cos(at)) / (np.pi * rho_pr)
    pb_od = np.array([bear[b]["od"] for b in env.planet_bearings] + [1.0], float)[pb_idx]
    pb_price = np.array([bear[b]["price_gbp"] for b in env.planet_bearings] + [0.0], float)[pb_idx]
    pb_mass = np.array([bear[b]["mass_g"] for b in env.planet_bearings] + [0.0], float)[pb_idx]
    pb_c = np.array([bear[b].get("c_n", 0.0) for b in env.planet_bearings] + [0.0], float)[pb_idx] * K.bearing_derate
    pb_c0 = np.array([bear[b].get("c0_n", 0.0) for b in env.planet_bearings] + [0.0], float)[pb_idx] * K.bearing_derate
    pin1 = 32 * M1 / (np.pi * pb_id**3)
    # ---- backlash (j = 4c per mesh; carrier free angle = (j_sp + j_pr)/(2 rc)); c derived from the requirement
    lim = np.radians(env.req.backlash_max_deg)
    c = np.clip(np.round(0.6 * lim * rc / 4.0 / 0.005) * 0.005, 0.04, 0.12)
    backlash = np.degrees(4 * c / rc)
    # ---- size: housing radius from the ring root circle, as mech/spec.py
    r_in = rr + 1.25 * mod
    od_red = 2 * stack.housing_radius(r_in, env.req.od_max_mm)
    # ---- volumes, mm3 (calibrated to mechanics.json of the real build)
    v_sun = np.pi * rs**2 * face * 0.9 + K.sun_flange_mm3
    v_pl = n * (np.pi * rp**2 * face * 0.9 - np.pi * (pb_od / 2) ** 2 * face * 0.8)
    r_car = rc + pb_od / 2 + 2.0
    v_car = np.pi * r_car**2 * K.carrier_eff_mm
    v_ringband = np.pi * ((r_in + K.ring_body_mm) ** 2 - (rr - mod) ** 2) * (face + K.ring_extra_mm) * 0.9
    steel_g = n * np.pi / 4 * pb_id**2 * (face + 5.0) * K.steel_density_g_cm3 * 1e-3
    Z = np.zeros(zs.shape)
    T = dict(kind="planetary", n=len(zs), ok=ok, reason=reason, zs=zs, zp=zp, zr=zr, nn=n, mod=mod, pa=pa, hx=hx, face=face, face_eff=face, c=c,
             ratio=ratio, eta=np.full(zs.shape, eta), tc=np.full(zs.shape, tc), od_red=od_red, backlash=backlash,
             stiff=np.full(zs.shape, K.k_planetary_nm_rad), kbS=kb(Ys), kbP=kb(Yp) / K.idler_factor, kbR=kb(Yr), fH1=f_sp, fH2=f_pr,
             pin1=pin1, v_gear=v_sun + v_pl + v_car + K.sensor_gears_cm3 * 1e3, v_ring=v_ringband, steel_g=steel_g, pb_idx=pb_idx,
             sun_root_d=2 * (rs - 1.25 * mn), rc=rc, eps=eps, Ft1=Ft1, pin_R=rc, r_in=r_in,
             brg_price=2 * n * pb_price, brg_mass=2 * n * pb_mass, n_brg=2 * n, tip_gap=2 * rc * np.sin(np.pi / n) - 2 * (rp + mn),
             tooth_hz=Z, Y_s=Ys, Y_p=Yp, rho_sp=rho_sp, rho_pr=rho_pr, pin_d=pb_id,
             brg_c=pb_c, brg_c0=pb_c0, brg_load1=2 * Ft1, brg_rev=zr / zp, herr_ok=herr_ok)
    return T


def cycloid_table(env: Env, P: dict) -> dict:
    """P: arrays R N Rr E t n_pins roller ecc (roller and ecc are indices into env.roller_bearings / env.ecc_bearings)."""
    R, N, Rr, E, t = (np.asarray(P[k], float) for k in ("R", "N", "Rr", "E", "t"))
    npin = np.asarray(P["n_pins"], float)
    ri, ei = np.asarray(P["roller"], int), np.asarray(P["ecc"], int)
    nd = 2.0
    bear = env.lib.raw_bearings
    r_od = np.array([bear[b]["od"] for b in env.roller_bearings], float)[ri]
    r_id = np.array([bear[b]["id"] for b in env.roller_bearings], float)[ri]
    e_od = np.array([bear[b]["od"] for b in env.ecc_bearings], float)[ei]
    e_id = np.array([bear[b]["id"] for b in env.ecc_bearings], float)[ei]
    ratio = N - 1
    rho = cycloid_rho_min(R, N, E)
    hole_r = (r_od + 2 * E + K.hole_clear_mm) / 2
    root = R - Rr - E
    pin_Rmax = root - K.disc_wall_min_mm - hole_r
    pin_R = _floor_half(pin_Rmax)
    fails = []
    fails.append(2 * R * np.sin(np.pi / N) - 2 * Rr < 2.0)
    fails.append((rho < K.undercut_margin * Rr) | (E * N / R >= 1.0))
    fails.append(e_id / 2 < E + 2.0)
    fails.append(pin_Rmax < 0)
    fails.append(pin_R - hole_r - e_od / 2 < K.disc_wall_min_mm)
    fails.append(2 * pin_R * np.sin(np.pi / npin) - 2 * hole_r < K.disc_wall_min_mm)
    fails.append(r_id < 3)
    F = np.stack(fails, 0)
    ok = ~F.any(0)
    reason = np.where(ok, 0, 1 + np.argmax(F, 0))
    eta, tc = K.eta_cycloidal, K.tc_cycloidal_nm
    # ---- stress coefficients per Nm of transmitted torque
    F1 = 4.0 * 1000.0 / nd / (N * E * (N - 1))                    # max lobe force per disc per Nm, N (checks.json: 28 N at 3 Nm)
    rho_eq = 1.0 / (1.0 / Rr + 1.0 / np.maximum(rho - Rr, 1e-6))
    f_lobe = K.k_sharing_cyc * F1 / t / (np.pi * rho_eq)
    n_eff = np.maximum(K.pin_n_eff_min, npin / 4.0)
    F_pin1 = 1000.0 / (nd * np.maximum(pin_R, 1e-6) * n_eff)
    gap_r = 1.5
    lever = sum(gap_r + t * (i + 0.5) + 0.5 * i for i in range(int(nd)))
    M1 = F_pin1 * lever
    pin1 = 32 * M1 / (np.pi * r_id**3)
    lim = np.radians(env.req.backlash_max_deg)
    den = 2.0 / (E * (N - 1)) + 2.0 / np.maximum(pin_R, 1e-6)
    c = np.clip(np.round(0.6 * lim / den / 0.005) * 0.005, 0.04, 0.12)
    backlash = np.degrees(c * den)
    r_in = R + 0.1                                                   # mech/spec.py: ring root of a cycloid ring
    od_red = 2 * stack.housing_radius(r_in, env.req.od_max_mm)
    face_eff = nd * t + 0.5                                          # two discs and the 0.5 mm gap between them
    area_disc = np.pi * (R - Rr) ** 2 - npin * np.pi * hole_r**2 - np.pi * (e_od / 2) ** 2
    v_disc = nd * t * np.maximum(area_disc, 0) * 0.97
    v_car = np.pi * (pin_R + 5) ** 2 * 7.0 * K.fill_carrier + np.pi * 12.5**2 * 6.0 * 0.8 + K.sensor_gears_cm3 * 1e3
    v_band = np.pi * ((R + Rr) ** 2 - (R - Rr + 2 * E) ** 2) * (nd * t + 0.5) * 0.9
    steel_g = npin * np.pi / 4 * r_id**2 * (nd * t + 10.0) * K.steel_density_g_cm3 * 1e-3
    r_price = np.array([bear[b]["price_gbp"] for b in env.roller_bearings])[ri]
    e_price = np.array([bear[b]["price_gbp"] for b in env.ecc_bearings])[ei]
    r_mass = np.array([bear[b]["mass_g"] for b in env.roller_bearings])[ri]
    e_mass = np.array([bear[b]["mass_g"] for b in env.ecc_bearings])[ei]
    Z = np.zeros(R.shape)
    e_c = np.array([bear[b].get("c_n", 0.0) for b in env.ecc_bearings])[ei] * K.bearing_derate
    e_c0 = np.array([bear[b].get("c0_n", 0.0) for b in env.ecc_bearings])[ei] * K.bearing_derate
    r_c = np.array([bear[b].get("c_n", 0.0) for b in env.roller_bearings])[ri] * K.bearing_derate
    r_c0 = np.array([bear[b].get("c0_n", 0.0) for b in env.roller_bearings])[ri] * K.bearing_derate
    F_roll1 = 1000.0 / (nd * np.maximum(pin_R, 1e-6) * np.maximum(K.pin_n_eff_min, npin / 4.0))
    return dict(kind="cycloidal", n=len(R), ok=ok, reason=reason, R=R, N=N, Rr=Rr, E=E, t=t, nn=npin, roller=ri, ecc=ei, c=c, ratio=ratio,
                face_eff=face_eff, r_in=r_in, brg_c=e_c, brg_c0=e_c0, brg_load1=1000.0 / (nd * E * (N - 1)), brg_rev=N - 1.0,
                roll_c=r_c, roll_c0=r_c0, roll_load1=F_roll1,
                eta=np.full(R.shape, eta), tc=np.full(R.shape, tc), od_red=od_red, backlash=backlash,
                stiff=np.full(R.shape, K.k_cycloidal_nm_rad), kbS=Z, kbP=Z, kbR=Z, fH1=Z, fH2=f_lobe, pin1=pin1,
                v_gear=v_disc + v_car, v_ring=v_band, steel_g=steel_g, pin_R=pin_R, hole_r=hole_r, rho=rho, root=root,
                brg_price=npin * nd * r_price + nd * e_price, brg_mass=npin * nd * r_mass + nd * e_mass,
                n_brg=npin * nd + nd, pin_d=r_id, F_ecc1=1000.0 / (nd * E * (N - 1)), F_lobe1=F1,
                wall_root=root - (pin_R + hole_r), wall_seat=pin_R - hole_r - e_od / 2, hole_gap=2 * pin_R * np.sin(np.pi / npin) - 2 * hole_r,
                K_ratio=E * N / R, rho_eq=rho_eq, e_od=e_od, e_id=e_id, r_od=r_od)


# ====================================================================== material-independent evaluation
def driver_thermal():
    """(R_ja real, R_ba, tau) of the driver chip on its board. TI's 25.7 K/W is for its own test board; ours is worse (estimate)."""
    r_ja = K.drv_theta_ja_k_w * K.drv_real_board_factor
    r_ba = r_ja - K.drv_rjb_k_w
    return r_ja, r_ba, K.drv_board_c_j_k * r_ba


def mi_eval(env: Env, T: dict, vi: np.ndarray, cm: np.ndarray, cd: np.ndarray) -> dict:
    """Rows are (variant vi, motor cm, driver cd) triplets. Returns per-row arrays that do not depend on the print materials."""
    req, mot, drv = env.req, env.mot, env.drv
    g = lambda k: T[k][vi]
    N, eta, tc = g("ratio"), g("eta"), g("tc")
    Kt, R0, L, pp = mot["Kt"][cm], mot["R"][cm], mot["L"][cm], mot["pp"][cm]
    mmass = mot["mass"][cm]
    kind = T["kind"]
    # ---- geometry and size
    bs = [env.board[i] for i in range(len(env.driver_ids))]
    od_elec = np.array([b["od_elec"] for b in bs])[cd]
    od_motor = mot["od"][cm] + 2 * K.motor_wall_mm
    od0 = np.maximum.reduce([g("od_red"), od_elec, od_motor])
    ob = env.out_bearings
    bore = np.array([env.lib.raw_bearings[b]["id"] for b in ob], float)
    need = K.out_bearing_bore_over_od * od0
    ob_idx = np.minimum(np.searchsorted(bore, need - 1e-9, side="left"), len(ob) - 1)
    ob_od = np.array([env.lib.raw_bearings[b]["od"] for b in ob], float)[ob_idx]
    ob_id = bore[ob_idx]
    ob_w = np.array([env.lib.raw_bearings[b]["w"] for b in ob], float)[ob_idx]
    od = np.maximum(od0, ob_od + 2 * K.out_bearing_wall_mm)
    od_src = np.argmax(np.stack([g("od_red"), od_elec + 1e-6, od_motor, ob_od + 2 * K.out_bearing_wall_mm], 0), 0)
    # ---- axial stack: the rules of mech/spec.py, constants from spec.solve on a baseline design
    sc = env.stack_consts(kind)
    g0 = sc["g0"][cm, ob_idx]
    brg0 = sc["brg0"][cm, ob_idx]
    face = g("face_eff"); pin_R = g("pin_R"); pin_d = g("pin_d")
    r_pf = np.maximum(ob_od / 2 + 0.2, pin_R + pin_d / 2 + 1.5)
    if kind == "planetary":
        blind = np.zeros(len(vi), bool)
        tf, cone_support = stack.front_plate(r_pf, pin_R, pin_d, ob_id / 2, 2.6, sc["tf0"])
        pin_ok = np.ones(len(vi), bool)                        # checked in the table
    else:
        blind = pin_R - pin_d / 2 > ob_id / 2 + (ob_od - ob_id) * 0.15
        tf_c = max(sc["tf0"], 5.0)
        tf, cone_support = stack.front_plate(r_pf, pin_R, pin_d, ob_id / 2, np.where(blind, 4.1, 3.6), tf_c)
        lo = face + 2 * sc["gap"] + 5.0
        hi = face + 2 * sc["gap"] + sc["tr"] - np.where(blind, 1.2, 0.05) + np.where(blind, 4.0, tf_c - 0.25)
        pin_ok = stack.pin_window_ok(pin_d, lo, hi)
    bcs = dict(g0=g0, brg0=brg0, gap=sc["gap"], shim=sc["shim"], chain=sc["chain"], face_plate=sc["face_plate"])
    length = stack.length_of(bcs, face, tf, ob_w)
    span = stack.span_of(bcs, face, tf)
    geom_ok = pin_ok & np.isfinite(g0)
    # ---- sun / eccentric flange: sun root diameter must leave a wall around the motor stub
    if kind == "planetary":
        sun_ok = (g("sun_root_d") - mot["stub_d"][cm]) / 2 >= K.sun_wall_min_mm
    else:
        sun_ok = np.ones(len(vi), bool)
    geom_ok = geom_ok & sun_ok
    # ---- electrical, amplitude convention
    vlim = req.bus_v / np.sqrt(3.0)
    Rfet = drv["rds"][cd] / 2 * K.drv_rds_hot_factor
    Rh = R0 * (1 + K.alpha_cu * (K.tw_ref_c - 25.0))
    Rt = Rh + Rfet
    ke = 2.0 / 3.0 * Kt
    Tc, Tp = env.t_cont, env.t_peak
    i_c = (Tc + tc) / (eta * N * Kt)
    i_p = (Tp + tc) / (eta * N * Kt)
    w_out = req.speed_min_rad_s
    wm = N * w_out
    # speed that the bus can still deliver at the required continuous current
    a = ke**2 + (pp * L * i_c) ** 2
    b = Rt * i_c * ke
    cc = (Rt * i_c) ** 2 - vlim**2
    w_m_max = np.where(cc >= 0, 0.0, (-b + np.sqrt(np.maximum(b * b - a * cc, 0))) / a)
    speed_cont = w_m_max / N
    v_at_req = np.sqrt((Rt * i_c + ke * wm) ** 2 + (pp * wm * L * i_c) ** 2)
    # ---- thermal path
    A = (np.pi * od * length + np.pi / 2 * od**2) / 1e6
    R_ha = 1.0 / (K.h_conv_w_m2k * K.shell_area_factor * A) + (K.wall_mm / 1000.0) / (K.wall_k_w_mk_ref * A)
    R_wh = env.r_mount * env.r_wh_scale * K.r_wh_ref_area_mm2 / mot["area"][cm]
    C_w = K.c_w_j_k_per_g * mmass
    k_sw = 3 * 0.5 * req.bus_v * (2 / np.pi) * K.drv_edge_s * K.drv_fsw_hz
    a2 = 1.5 * Rh + 1.5 * Rfet
    a1 = k_sw + (1 - eta) * Kt * N * w_out
    a0 = K.drv_quiescent_w + tc * w_out
    amb = req.ambient_c
    r_ja, r_ba, tau_d = driver_thermal()
    # winding limit, driver limit, vendor copper limit
    i_w = qroot(R_ha * a2 + R_wh * 1.5 * Rh, R_ha * a1, R_ha * a0 - (K.tw_max_c - amb))
    p_drv_a2, p_drv_a1, p_drv_a0 = 1.5 * Rfet, k_sw, K.drv_quiescent_w
    i_dt = qroot(R_ha * a2 + r_ja * p_drv_a2, R_ha * a1 + r_ja * p_drv_a1, R_ha * a0 + r_ja * p_drv_a0 - (K.drv_tj_max_c - amb))
    i_pc = np.sqrt(mot["pcont"][cm] / (1.5 * Rh))
    i_dc = drv["irms"][cd] * np.sqrt(2.0)
    i_mot = mot["imax"][cm]
    # ---- required operating point temperatures
    P_cu = 1.5 * Rh * i_c**2
    P_drv = p_drv_a2 * i_c**2 + p_drv_a1 * i_c + p_drv_a0
    P_gear = (1 - eta) * Kt * i_c * N * w_out + tc * w_out
    P_tot = P_cu + P_drv + P_gear
    T_h = amb + R_ha * P_tot
    T_w = T_h + R_wh * P_cu
    T_d = T_h + r_ja * P_drv
    P_out = Tc * w_out
    eff_sys = P_out / (P_out + P_tot)
    # peak: adiabatic winding rise on top of the continuous state
    P_pk = 1.5 * Rh * np.minimum(i_p, drv["ipk"][cd]) ** 2
    T_w_pk = T_w + np.maximum(P_pk - P_cu, 0) * req.torque_peak_s / C_w
    # driver over the peak time: junction -> board (3 K/W) -> air, the board copper has a time constant of tens of seconds, so for a few
    # seconds most of the extra loss only has to cross the junction-to-board resistance. Starts from the continuous state.
    z_th = K.drv_rjb_k_w + r_ba * (1.0 - np.exp(-req.torque_peak_s / tau_d))
    i_pk_use = np.minimum(i_p, np.minimum(drv["ipk"][cd], K.adc_peak_a))
    P_drv_pk = p_drv_a2 * i_pk_use**2 + p_drv_a1 * i_pk_use + p_drv_a0
    T_d_pk = T_d + np.maximum(P_drv_pk - P_drv, 0) * z_th
    p_allow = P_drv + np.maximum(K.drv_tj_max_c - T_d, 0) / z_th
    i_dpk = qroot(p_drv_a2, p_drv_a1, p_drv_a0 - p_allow)
    i_dpk = np.where(T_d > K.drv_tj_max_c, 0.0, i_dpk)
    # peak current capability
    T_w0 = np.minimum(T_w, K.tw_max_c - 10.0)       # a continuous shortfall is reported by the continuous check, not here
    i_wpk = np.sqrt(np.maximum((K.tw_max_c - T_w0) * C_w / max(req.torque_peak_s, 1e-3) + P_cu, 0) / (1.5 * Rh))
    caps_i = np.stack([np.minimum(drv["ipk"][cd], K.adc_peak_a), i_mot, vlim / Rt, i_wpk, i_dpk], 0)   # amps behind CAP_LABELS 0..4
    caps_T = eta * N * Kt * caps_i - tc                                   # output torque each limit allows (peak)
    # ---- bearings: static at the peak, life at the continuous torque (loads are per Nm transmitted)
    inf = np.inf
    with np.errstate(divide="ignore", invalid="ignore"):
        if kind == "planetary":
            b1_load = g("brg_load1")
            b1_c0, b1_c = g("brg_c0"), g("brg_c")
            b2_load, b2_c0, b2_c = np.zeros(len(vi)), np.zeros(len(vi)), np.zeros(len(vi))
            rev1, rev2 = g("brg_rev"), np.ones(len(vi))
        else:
            b1_load, b1_c0, b1_c = g("brg_load1"), g("brg_c0"), g("brg_c")
            b2_load, b2_c0, b2_c = g("roll_load1"), g("roll_c0"), g("roll_c")
            rev1, rev2 = g("brg_rev"), g("brg_rev")
        st = lambda load, c0: np.where((load > 0) & (c0 > 0), c0 / K.bearing_static_s0_min / load, inf)
        # L10 (revolutions) = (C/P)^3 * 1e6 >= L_min * revolutions per output turn  ->  P <= C / (rev * L_min/1e6)^(1/3)
        life = lambda load, c, rev: np.where((load > 0) & (c > 0), c / (np.maximum(rev, 1.0) * K.bearing_life_min_rev / 1e6) ** (1.0 / 3.0) / load, inf)
        bear_static = np.stack([st(b1_load, b1_c0), st(b2_load, b2_c0)], 0) - tc
        bear_life = np.minimum(life(b1_load, b1_c, rev1), life(b2_load, b2_c, rev2)) - tc
    # ---- mass and cost that do not depend on materials
    elec_mass = np.array([b["mass_g"] for b in bs])[cd]
    house_v = K.house_cal * (np.pi / 4 * (od**2 - (od - 2 * 3.5) ** 2) * length * K.fill_shell
                             + np.pi / 4 * (od - 7.0) ** 2 * (K.rear_cap_mm + K.mount_mm + K.out_flange_extra_mm) * K.fill_plate)
    carrier_v = np.pi / 4 * np.array([b["d_board"] for b in bs])[cd] ** 2 * K.board_mm * K.fill_carrier
    ob_price = np.array([env.lib.raw_bearings[b]["price_gbp"] for b in ob])[ob_idx]
    ob_mass = np.array([env.lib.raw_bearings[b]["mass_g"] for b in ob])[ob_idx]
    hw = env.lib.raw_hardware
    mod = env.lib.raw_modules
    p6 = env.lib.raw_bearings["6800-2RS"]
    enc_out = [k for k, v in mod.items() if v.get("role") == "output_encoder"][:1]
    other_price = np.array([b["other_price"] for b in bs])[cd]
    standoff = hw.get("standoffs", {}).get("M3x10-MF", {})
    price_fixed = (mot["price"][cm] + drv["price"][cd] + env.lib.raw_modules[env.mcu_id]["price_gbp"] + other_price
                   + (mod[enc_out[0]]["price_gbp"] if (req.output_encoder and enc_out) else 0.0)
                   + K.magnets_n * hw["magnet"]["price_gbp"]
                   + K.screws_n * hw["screws"]["price_gbp_each"] * 1.2 + K.inserts_n * hw["inserts"]["price_gbp_each"] * 1.2
                   + K.dowels_n * hw["dowels"]["3x20"]["price_gbp"] + K.standoffs_n * standoff.get("price_gbp", 0.2)
                   + K.out_bearing_count * ob_price + p6["price_gbp"] + g("brg_price") + g("steel_g") * 0.02)
    carrier_mat = env.lib.raw_materials["PETG"]          # the circuit carrier is never carbon-fibre; PETG numbers stand in for the weight
    carrier_g = carrier_v * carrier_mat["density"] * 1e-3
    price_fixed = price_fixed + carrier_g * carrier_mat["price_gbp_kg"] * 1e-3 * K.waste_factor
    mass_fixed = (mmass + elec_mass + g("brg_mass") + K.out_bearing_count * ob_mass + p6["mass_g"] + g("steel_g") + K.fixings_mass_g + carrier_g
                  + (K.sensor_misc_mass_g if req.output_encoder else 0.0))
    risk = np.maximum.reduce([mot["risk"][cm], drv["risk"][cd], np.array([b["risk"] for b in bs])[cd],
                              np.full(len(vi), 0.4 if req.output_encoder else 0.0)])
    unc = 0.5 * mot["unc"][cm] + 0.5
    return dict(vi=vi, cm=cm, cd=cd, N=N, eta=eta, tc=tc, Kt=Kt, Rh=Rh, Rt=Rt, od=od, length=length, od_elec=od_elec, span=span, tf=tf, cone_support=cone_support,
                ob_idx=ob_idx, ob_od=ob_od, ob_w=ob_w, sun_ok=geom_ok, od_src=od_src, backlash=g("backlash"),
                i_c=i_c, i_p=i_p, speed_cont=speed_cont, v_at_req=v_at_req, vlim=np.full(len(vi), vlim),
                R_ha=R_ha, R_wh=R_wh, C_w=C_w, a2=a2, a1=a1, a0=a0, i_w=i_w, i_dt=i_dt, i_pc=i_pc, i_dc=i_dc, i_mot=i_mot,
                P_cu=P_cu, P_drv=P_drv, P_gear=P_gear, P_tot=P_tot, T_h=T_h, T_w=T_w, T_d=T_d, T_d_pk=T_d_pk, T_w_pk=T_w_pk, i_wpk=i_wpk, i_dpk=i_dpk,
                P_drv_pk=P_drv_pk, z_th=np.full(len(vi), z_th) if np.ndim(z_th) == 0 else z_th,
                caps_i=caps_i, caps_T=caps_T, bear_static=bear_static, bear_life=bear_life, house_v=house_v,
                price_fixed=price_fixed, mass_fixed=mass_fixed, carrier_g=carrier_g, risk=risk, unc=unc, amb=np.full(len(vi), amb), eff_sys=eff_sys,
                kbS=g("kbS"), kbP=g("kbP"), kbR=g("kbR"), fH1=g("fH1"), fH2=g("fH2"), pin1=g("pin1"),
                v_gear=g("v_gear"), v_ring=g("v_ring"))


# ====================================================================== material-dependent evaluation
@dataclass
class MatSel:
    """Per-row material scalars. Exact for index arrays; `best` gives an upper bound over all materials (for pruning).
    *_c are the continuous allowables, *_p the short-peak ones (library/materials.json _gear_basis)."""
    ab_c: np.ndarray; ab_p: np.ndarray; HS_c: np.ndarray; HS_p: np.ndarray; tmax_h: np.ndarray
    rho_g: np.ndarray; rho_h: np.ndarray; pr_g: np.ndarray; pr_h: np.ndarray


def matsel_exact(env: Env, gi, hi) -> MatSel:
    m, t = env.mat, env.mat_tables()
    return MatSel(m["ab"][gi], m["abp"][gi], t["HS_gg"][gi], t["HS_gg_pk"][gi], m["tmax"][hi], m["rho"][gi], m["rho"][hi], m["price"][gi], m["price"][hi])


def matsel_bound(env: Env, n: int) -> MatSel:
    """Best strength and best heat limit of any usable material, lightest and cheapest for mass and cost: a bound no real choice beats."""
    m, t = env.mat, env.mat_tables()
    gs, hs = env.gear_idx, env.house_idx
    f = lambda x: np.full(n, x)
    return MatSel(f(m["ab"][gs].max()), f(m["abp"][gs].max()), f(t["HS_gg"][gs].max()), f(t["HS_gg_pk"][gs].max()), f(m["tmax"][hs].max()),
                  f(m["rho"][gs].min()), f(m["rho"][hs].min()), f(m["price"][gs].min()), f(m["price"][hs].min()))


def mat_eval(env: Env, M: dict, ms: MatSel, kind: str) -> dict:
    """Peak and continuous capability, mass, cost, requirement violations. Works on any selection of material scalars.
    Peak torque is judged against the peak allowables, continuous torque against the continuous ones (_gear_basis); no 1.8 factor."""
    req = env.req
    inf = np.inf
    with np.errstate(divide="ignore", invalid="ignore"):
        cT = lambda allow, coef: np.where(coef > 0, allow / coef, inf)
        pin_cap = cT(K.steel_pin_allow_mpa, M["pin1"])
        gear_pk = np.stack([cT(ms.ab_p, M["kbS"]), cT(ms.ab_p, M["kbP"]), cT(ms.ab_p, M["kbR"]), cT(ms.HS_p, M["fH1"]), cT(ms.HS_p, M["fH2"]), pin_cap], 0)
        gear_ct = np.stack([cT(ms.ab_c, M["kbS"]), cT(ms.ab_c, M["kbP"]), cT(ms.ab_c, M["kbR"]), cT(ms.HS_c, M["fH1"]), cT(ms.HS_c, M["fH2"])], 0)
    gear_out = gear_pk - M["tc"]
    caps = np.concatenate([M["caps_T"], gear_out, M["bear_static"]], 0)                 # (5 + 6 + 2, n)
    T_pk = np.maximum(caps.min(0), 0.0)
    lim_pk = caps.argmin(0)
    # ---- continuous: housing temperature limit depends on the housing material
    q = (ms.tmax_h - M["amb"]) / M["R_ha"]
    i_h = qroot(M["a2"], M["a1"], M["a0"] - q)
    # the motor mount touches the stator, which sits part-way between housing and winding temperature (estimate from the FE run in docs/reports/make.json)
    i_m = qroot(M["R_ha"] * M["a2"] + K.mount_face_frac * M["R_wh"] * 1.5 * M["Rh"], M["R_ha"] * M["a1"], M["R_ha"] * M["a0"] - (ms.tmax_h - M["amb"]))
    ci = np.stack([M["i_dc"], M["i_pc"], M["i_w"], M["i_dt"], i_h, i_m, M["i_mot"]], 0)
    i_cap = ci.min(0)
    cont_T = M["eta"] * M["N"] * M["Kt"] * ci - M["tc"]
    cont_all = np.concatenate([cont_T, gear_ct - M["tc"], M["bear_life"][None]], 0)       # (7 + 5 + 1, n)
    lim_c = cont_all.argmin(0)
    T_c = np.maximum(cont_all.min(0), 0.0)
    T_c = np.minimum(T_c, T_pk)
    g_gear, g_house = (M["v_gear"] + M["v_ring"]) * ms.rho_g, M["house_v"] * ms.rho_h
    mass = M["mass_fixed"] + g_gear + g_house
    fil_g = g_gear + g_house + M["carrier_g"]
    bom = M["price_fixed"] + (g_gear * ms.pr_g + g_house * ms.pr_h) * K.waste_factor
    viol = np.stack([
        np.maximum(0.0, 1 - T_pk / req.torque_peak_nm),
        np.maximum(0.0, 1 - T_c / env.t_cont),
        np.maximum(0.0, 1 - M["speed_cont"] / req.speed_min_rad_s),
        np.maximum(0.0, M["od"] / req.od_max_mm - 1),
        np.maximum(0.0, M["length"] / req.length_max_mm - 1),
        np.maximum(0.0, mass / req.mass_max_g - 1),
        np.maximum(0.0, M["backlash"] / req.backlash_max_deg - 1),
        np.maximum(0.0, bom / req.bom_max_gbp - 1)], 1)
    with np.errstate(divide="ignore", invalid="ignore"):
        ct_pk = np.minimum(cT(ms.HS_p, M["fH1"]), cT(ms.HS_p, M["fH2"])) - M["tc"]
        ct_ct = np.minimum(cT(ms.HS_c, M["fH1"]), cT(ms.HS_c, M["fH2"])) - M["tc"]
    return dict(T_pk=T_pk, T_c=T_c, lim_pk=lim_pk, lim_c=lim_c, i_cap=i_cap, mass=mass, bom=bom, fil_g=fil_g, viol=viol, i_h=i_h, ct_pk=ct_pk, ct_ct=ct_ct)


DEFAULT_WEIGHTS = dict(cost=0.16, mass=0.11, length=0.12, od=0.12, backlash=0.08, margin=0.18, risk=0.10, unc=0.05, eff=0.08)


def score_of(M, X, w):
    """Transparent score, lower is better. Terms are all normalised to the requirement they are measured against."""
    req = X["req"]
    margins = np.stack([X["T_pk"] / req.torque_peak_nm - 1, X["T_c"] / X["t_cont"] - 1, M["speed_cont"] / req.speed_min_rad_s - 1,
                        (X["tmax_h"] - M["T_h"]) / (X["tmax_h"] - M["amb"]), (110.0 - M["T_w_pk"]) / (110.0 - M["amb"]),
                        (K.drv_tj_max_c - M["T_d"]) / (K.drv_tj_max_c - M["amb"]),
                        (K.drv_tj_max_c - M["T_d_pk"]) / (K.drv_tj_max_c - M["amb"]),
                        (X["tmax_h"] - (M["T_h"] + K.mount_face_frac * (M["T_w"] - M["T_h"]))) / (X["tmax_h"] - M["amb"]),
                        # contact stress grows with the square root of torque: a 5 % stress margin needs 10 % more torque capacity
                        np.sqrt(np.minimum(X["ct_pk"] / req.torque_peak_nm, 50.0).clip(0)) - 1, np.sqrt(np.minimum(X["ct_ct"] / X["t_cont"], 50.0).clip(0)) - 1], 0)
    margin = np.clip(margins.min(0), -1, 1)
    terms = dict(cost=X["bom"] / req.bom_max_gbp, mass=X["mass"] / req.mass_max_g, length=M["length"] / req.length_max_mm,
                 od=M["od"] / req.od_max_mm, backlash=M["backlash"] / req.backlash_max_deg,
                 margin=1 - np.clip(margin / 0.3, 0, 1), risk=M["risk"], unc=M["unc"], eff=1 - M["eff_sys"])
    s = sum(w[k] * terms[k] for k in w)
    return s, margin, terms
