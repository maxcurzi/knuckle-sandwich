"""Library access and every constant the sizing model uses, each with its source.

All constants that are not in library/*.json live in `K`, with a confidence label, so nothing hides inside a formula.
Units: mm, N, MPa, Nm, kg only where the name says; electrical in SI (ohm, H, V, A).
"""
from __future__ import annotations
import contextlib, copy, json, re, threading
from dataclasses import dataclass, field
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[4]
LIB_DIR = ROOT / "library"


@dataclass(frozen=True)
class Konst:
    # ---- reducer behaviour (ARCHITECTURE.md "Reducer numbers for sizing"; docs/research/checks.json reducer)
    eta_planetary: float = 0.85          # estimate, range 0.70-0.92
    tc_planetary_nm: float = 0.12        # Coulomb at the output, estimate 0.05-0.35
    k_planetary_nm_rad: float = 250.0
    eta_cycloidal: float = 0.82          # estimate 0.65-0.90 (checks.json: T_out = 11 T_m 0.82 - 0.5)
    tc_cycloidal_nm: float = 0.5         # estimate 0.2-1.5
    k_cycloidal_nm_rad: float = 300.0
    wear_backlash_factor: float = 3.0    # checks.json: play roughly triples over life (BHL 0.53 -> 1.65 deg)
    # ---- printed-material mechanics
    poisson: float = 0.35                # assumed for printed thermoplastics
    k_gamma: float = 1.4                 # planetary load-sharing factor (checks.json R3 example)
    idler_factor: float = 0.7            # reversed bending on the planet tooth (AGMA idler factor)
    k_sharing_cyc: float = 2.0           # lobe sharing: 1 ideal, 3 one lobe per disc carries (checks.json); 2 assumed
    lewis_pa_gain_per_deg: float = 0.036 # Lewis Y(pa) = Y20 * (1 + gain*(pa-20)); estimate
    steel_pin_allow_mpa: float = 240.0   # ground steel pin, bending, estimate (143 MPa passes, 340 fails: checks.json)
    pin_n_eff_min: float = 1.5           # pins that really carry (checks.json: 50 N per pin at 3 Nm, 6 pins)
    # ---- geometry rules
    # housing: same rules as knuckle/recipes/joint/mech/spec.py solve(): the six M3 screws pass OUTSIDE the ring teeth, 2.0 mm of plastic each side, 1.55 mm if the limit asks
    screw_wall_mm: float = 2.0
    screw_wall_tight_mm: float = 1.55
    screw_clear_r_mm: float = 1.75       # M3 clearance hole radius (library/hardware.json screws.M3.clear / 2)
    motor_wall_mm: float = 9.0           # housing radius >= motor radius + 9 (mech/spec.py)
    board_radius_min_mm: float = 41.0    # mech/spec.py PARAMS board.radius_mm default: the real carrier is not smaller than this
    housing_wall_mm: float = 2.8         # rear cap wall (PARAMS housing.wall_mm)
    board_edge_mm: float = 1.2
    disc_wall_min_mm: float = 2.0        # disc root to holes, hole to seat (checks.json)
    undercut_margin: float = 1.5         # min convex radius of the pin-centre curve / pin radius, >= 1.5 (checks: 2.8)
    hole_clear_mm: float = 0.2           # roller hole clearance (checks.json: 11.4 mm hole for 8 mm roller + 2E)
    tip_gap_min_mm: float = 0.5          # neighbouring planet tips
    contact_ratio_min: float = 1.1
    sun_wall_min_mm: float = 1.2         # sun root to bore wall
    planet_wall_min_mm: float = 1.5      # planet root to bearing seat
    min_tooth_pitch_thickness_mm: float = 1.2   # three 0.4 mm lines (hardware.json print.min_wall 0.8 -> 1.5x)
    face_over_module_max: float = 16.0
    out_bearing_bore_over_od: float = 0.375     # output bearing rule that reproduces both reference designs
    out_bearing_wall_mm: float = 3.5
    out_bearing_count: int = 2           # two output bearings carry the arm (mechanics report), plus one 6800 on the sensor pinion
    herringbone_deg: float = 20.0        # default helix: quiet and self-centring (concept in docs/ARCHITECTURE.md)
    herringbone_half_min_mm: float = 3.0 # each half of a herringbone needs this much face, or at least 0.35 axial pitches
    herringbone_axial_pitches: float = 0.35
    first_build_gear: str = "PETG"      # first build prefers this gear material
    first_build_housing: str = "ASA"    # and this housing / motor mount / carrier material (PETG is not motor_mount_ok)
    envelope_slack: float = 0.03         # the layout stage warns below 3 % slack on diameter and length, so a chosen design keeps that
    design_margin: float = 0.05          # a chosen design keeps this much margin on every capacity limit
    face_pin_lengths_note: str = "4 mm and 3 mm steel pins come in 18 to 28 mm: only some face widths can be pinned (mech/hardware.py PIN_LENGTHS)"
    # ---- bearings
    bearing_derate: float = 0.7          # budget sealed bearings against catalogue C and C0 (estimate)
    bearing_life_min_rev: float = 1.0e6  # L10 target in revolutions of the ring that turns; a design target, not a measurement
    bearing_static_s0_min: float = 2.0   # C0 / P0 against the short peak (ISO 76 asks 1 to 2 for slow rotation)
    knock_n: float = 10.0                # sideways knock at the arm tip (same assumption as mechanics.json tilting)
    arm_mass_kg: float = 0.30            # arm itself, estimate shared with the gravity torque term
    # ---- axial stack (reproduces fixtures/layout.json to 0.1 mm)
    rear_cap_mm: float = 2.5
    board_mm: float = 3.0
    mount_mm: float = 4.0
    wire_room_mm: float = 1.5
    motor_gap_mm: float = 1.1
    reducer_plates_mm: float = 5.0
    out_flange_extra_mm: float = 9.0
    magnet_gap_mm: float = 0.5
    board_packing: float = 0.40          # module area / board area; calibrated so the default needs a board near 82 mm
    elec_wall_mm: float = 4.0
    # ---- thermal (calibrated against fixtures/plant.json R_ha = 4.5 K/W for OD 90 x 96)
    h_conv_w_m2k: float = 8.0
    shell_area_factor: float = 0.8
    wall_k_w_mk_ref: float = 0.2
    wall_mm: float = 3.0
    r_mount_default_k_w: float = 13.0    # used only if library/motors.json has no _thermal.r_mount_k_w
    r_wh_ref_area_mm2: float = 9834.0    # outer surface of the 56 x 27.9 mm MAD 5010 the CalculiX model was run for
    c_w_j_k_per_g: float = 0.215         # fixtures/plant.json C_w = 35 J/K for 163 g
    mount_face_frac: float = 0.45        # mount face temperature = housing + 0.45 x (winding - housing): FE in docs/reports/make.json gave 66.7 / 54.4 / 81.8 C (estimate)
    tw_max_c: float = 110.0              # fixtures/plant.json T_w_max
    alpha_cu: float = 0.00393
    tw_ref_c: float = 90.0               # winding temperature at which R is evaluated (conservative)
    # ---- driver (DRV8316C; docs/research/checks.json electronics)
    drv_rds_hot_factor: float = 140.0 / 95.0   # 95 mohm at 25 C, 140 mohm typ at 150 C
    drv_theta_ja_k_w: float = 25.7       # TI test board; real board worse (checks.json says so)
    drv_tj_max_c: float = 125.0          # design limit (thermal shutdown is higher)
    drv_fsw_hz: float = 20000.0
    drv_edge_s: float = 0.24e-6          # rise + fall, estimate
    drv_quiescent_w: float = 0.05
    drv_rjb_k_w: float = 3.0             # junction to board through the exposed pad (DRV8316C RGF package; estimate, TI lists RthJC(bot) of a few K/W)
    drv_board_c_j_k: float = 1.5         # heat capacity of the 24 x 25 mm board copper and chip (estimate: 0.7 g FR4 + copper); measure on arrival
    drv_real_board_factor: float = 1.3   # real board is worse than TI's 25.7 K/W test board (checks.json says so; estimate)
    drv_tsd_c: float = 150.0             # thermal shutdown (DRV8316C datasheet, typical); the design limit stays 125
    # ---- mass and cost
    fill_shell: float = 0.85             # 3.5 mm wall is almost all perimeters, estimate
    fill_plate: float = 0.60
    house_cal: float = 1.18              # calibration of the housing volume model to mechanics.json of the real build (see tests)
    ring_body_mm: float = 5.5            # ring halves: radial body outside the root circle (mechanics: 54 g of PC at 84 teeth)
    ring_extra_mm: float = 8.5           # ring halves: axial length beyond the face width
    carrier_eff_mm: float = 9.7          # both planet carrier plates, webs and hub, as a solid slab (mechanics: 32 cm3 at r 32.5)
    sun_flange_mm3: float = 1500.0
    sensor_gears_cm3: float = 4.1        # output sensor gear and pinion
    fill_carrier: float = 0.6
    waste_factor: float = 1.15           # purge, skirt, supports on filament cost
    module_density_g_cm3: float = 1.4    # boards with parts, estimate
    screws_n: int = 38
    inserts_n: int = 40
    dowels_n: int = 2
    standoffs_n: int = 4
    magnets_n: int = 2
    wire_05_m: float = 1.2
    wire_08_m: float = 0.6
    fixings_mass_g: float = 56.0         # screws, dowels, inserts, standoffs (mechanics: 61.9 g with the planet pins, counted apart)
    sensor_misc_mass_g: float = 5.5      # output sensor board, magnets, soft wires (mechanics: 1.4 + 1.1 + 3.7)
    unknown_motor_price_gbp: float = 135.0   # 1.5 x dearest listed motor; flagged 'estimate' wherever used
    steel_density_g_cm3: float = 7.85
    # ---- ADC
    adc_peak_a: float = 8.3              # ESP32-S3 ADC positive side (checks.json electronics), estimate


_K_BASE = Konst()
_tls = threading.local()


class _KProxy:
    """K as every module sees it. `k_override(...)` changes values for the calling thread only (used by sensitivity studies)."""
    def __getattr__(self, name):
        ov = getattr(_tls, "ov", None)
        if ov and name in ov:
            return ov[name]
        return getattr(_K_BASE, name)


K = _KProxy()


@contextlib.contextmanager
def k_override(**kw):
    unknown = [k for k in kw if not hasattr(_K_BASE, k)]
    if unknown:
        raise KeyError(f"unknown constants {unknown}")
    old = getattr(_tls, "ov", None)
    _tls.ov = {**(old or {}), **kw}
    try:
        yield
    finally:
        _tls.ov = old


def _risk_from_note(note: str, price) -> float:
    """Availability risk 0..1 read from the library's own price/stock note. No note and a price: low."""
    n = (note or "").lower()
    r = 0.1
    if price is None or "no uk price" in n or "no price" in n:
        r = max(r, 1.0)
    if "negative" in n or "backorder" in n:
        r = max(r, 0.85)
    if "out of stock" in n:
        r = max(r, 0.8)
    if "unconfirmed" in n or "stock unconfirmed" in n or "does not state" in n:
        r = max(r, 0.5)
    if "expect a wait" in n:
        r = max(r, 0.85)
    if "extra" in n and "shipping" in n:
        r = max(r, 0.3)
    return r


_SHOP_BAD = (".pdf", ".jpg", ".png", "github.com", "ti.com", "community.", "files.seeedstudio", "berkeley", "essay.", "hobbywing.com/en/products",
             "oss.hobbywing", "ueeshop", "store.tmotor.com/images")


def pick_supplier(sources: list[str], note: str = "") -> tuple[str, str]:
    """(supplier text, url). The url is the first source that looks like a shop page; the supplier is named in the price note when it is."""
    url = ""
    for s in sources or []:
        if not any(b in s for b in _SHOP_BAD):
            url = s
            break
    sup = ""
    m = re.search(r"\b(?:USD|GBP|EUR)\s?[\d.]+ at ([A-Z][\w&. -]+?)(?:;|\.|,|$)", note or "") or re.search(r"^([A-Z][\w&. ]+? \(UK\))", note or "")
    if m:
        sup = m.group(1).strip()
    elif url:
        sup = re.sub(r"^https?://(www\.)?", "", url).split("/")[0]
    return sup, url


@dataclass
class Lib:
    raw_motors: dict
    raw_modules: dict
    raw_bearings: dict
    raw_hardware: dict
    raw_materials: dict
    thermal: dict = field(default_factory=dict)
    motor_ids: list = field(default_factory=list)          # searchable (hole pattern known)
    excluded_motors: dict = field(default_factory=dict)    # id -> reason
    driver_ids: list = field(default_factory=list)
    mcu_ids: list = field(default_factory=list)
    mat_ids: list = field(default_factory=list)
    bearing_ids: list = field(default_factory=list)

    @staticmethod
    def load(path: Path | str | None = None) -> "Lib":
        p = Path(path) if path else LIB_DIR
        rd = lambda n: json.loads((p / n).read_text())
        mo, mod, be, hw, ma = rd("motors.json"), rd("modules.json"), rd("bearings.json"), rd("hardware.json"), rd("materials.json")
        L = Lib(
            {k: v for k, v in mo.items() if not k.startswith("_")},
            {k: v for k, v in mod.items() if not k.startswith("_")},
            {k: v for k, v in be.items() if not k.startswith("_")}, hw,
            {k: v for k, v in ma.items() if not k.startswith("_")}, thermal=dict(mo.get("_thermal", {})))
        for k, m in L.raw_motors.items():
            me = m.get("mech", {})
            if not me.get("stator_holes") or not me.get("rotor_holes"):
                L.excluded_motors[k] = "hole pattern not published: parts cannot be generated until it is measured"
            else:
                L.motor_ids.append(k)
        L.driver_ids = [k for k, v in L.raw_modules.items() if v.get("role") == "driver"]
        L.mcu_ids = [k for k, v in L.raw_modules.items() if v.get("role") == "mcu"]
        L.mat_ids = list(L.raw_materials)
        L.bearing_ids = list(L.raw_bearings)
        return L

    # ---- materials as arrays (index = position in mat_ids)
    def mat_arrays(self):
        g = lambda key: np.array([self.raw_materials[m][key] for m in self.mat_ids], float)
        flag = lambda key: np.array([bool(self.raw_materials[m].get(key, False)) for m in self.mat_ids])
        d = dict(rho=g("density") * 1e-3, E=g("E_xy_mpa"), tens=g("tensile_xy_mpa"), tmax=g("t_max_c"), k=g("k_w_mk"),
                 price=g("price_gbp_kg") * 1e-3, ab=g("gear_allow_bending_mpa"), ac=g("contact_allow_mpa"),
                 abp=g("gear_allow_bending_peak_mpa"), acp=g("contact_allow_peak_mpa"),
                 gear_ok=flag("gear_ok"), mount_ok=flag("motor_mount_ok"), carrier_ok=flag("carrier_ok"))
        d["cf"] = np.array([("CF" in m or "GF" in m) for m in self.mat_ids])
        return d                                        # rho in g/mm3? no: g/cm3 * 1e-3 = g/mm3

    def motor_arrays(self):
        ms = [self.raw_motors[m] for m in self.motor_ids]
        f = lambda fn: np.array([fn(m) for m in ms], float)
        price = f(lambda m: m["price_gbp"] if m.get("price_gbp") is not None else K.unknown_motor_price_gbp)
        d = dict(R=f(lambda m: m["R"]), L=f(lambda m: m["L"]), Kt=f(lambda m: m["Kt"]), pp=f(lambda m: m["pole_pairs"]),
                 J=f(lambda m: m["J_rotor"]), mass=f(lambda m: m["mass_g"]), pcont=f(lambda m: m["p_cont_w"]), imax=f(lambda m: m["i_max_a"]),
                 od=f(lambda m: m["mech"]["od_mm"]), body_h=f(lambda m: m["mech"]["body_h_mm"]),
                 stub=f(lambda m: m["mech"]["front_stub_mm"]), stub_d=f(lambda m: m["mech"]["front_stub_d_mm"]),
                 price=price, price_known=f(lambda m: m.get("price_gbp") is not None),
                 risk=f(lambda m: _risk_from_note(m.get("price_note", ""), m.get("price_gbp"))))
        d["area"] = f(lambda m: np.pi * m["mech"]["od_mm"] * m["mech"]["body_h_mm"] + np.pi / 2 * m["mech"]["od_mm"] ** 2)
        d["bcd_min"] = f(lambda m: min(h["bcd_mm"] for h in m["mech"]["rotor_holes"]))
        d["bcd_max"] = f(lambda m: max(h["bcd_mm"] for h in m["mech"]["rotor_holes"]))
        d["unc"] = f(lambda m: sum(1 for k in ("R", "Kt", "L", "J_rotor") if m["confidence"].get(k) in ("estimate", "unknown", None)) / 4.0)
        return d

    def driver_arrays(self):
        ds = [self.raw_modules[m] for m in self.driver_ids]
        f = lambda fn: np.array([fn(m) for m in ds], float)
        return dict(vmin=f(lambda m: m["v_min"]), vmax=f(lambda m: m["v_max"]), irms=f(lambda m: m["i_cont_rms_a"]),
                    ipk=f(lambda m: m["i_peak_a"]), rds=f(lambda m: m["rds_hs_ls_ohm"]), price=f(lambda m: m["price_gbp"]),
                    risk=f(lambda m: _risk_from_note(m.get("price_note", ""), m.get("price_gbp"))))

    def bearing(self, bid):
        return self.raw_bearings[bid]

    def bearing_risk(self, bid):
        return 0.1 if self.raw_bearings[bid].get("confidence") == "vendor" else 0.25

    # ---- electronics area estimate
    def board_modules(self, can_bus: bool, output_encoder: bool, driver_id: str, mcu_id: str):
        """Library ids that sit on the circuit carrier. The output encoder board sits in the housing lobe, not on the carrier."""
        ids = [driver_id, mcu_id]
        for role in ("buck", "bulk_cap", "tvs", "schottky", "power_in"):
            ids += [k for k, v in self.raw_modules.items() if v.get("role") == role][:1]
        if can_bus:
            ids += [k for k, v in self.raw_modules.items() if v.get("role") in ("can", "can_out")]
        enc = [k for k, v in self.raw_modules.items() if v.get("role") == "motor_encoder"][:1]
        return ids, enc

    def board_geometry(self, can_bus: bool, output_encoder: bool, driver_id: str, mcu_id: str):
        rear, front = self.board_modules(can_bus, output_encoder, driver_id, mcu_id)
        mod = self.raw_modules
        area = lambda i: mod[i]["size_mm"][0] * mod[i]["size_mm"][1]
        height = lambda i: min(mod[i]["size_mm"])  if mod[i].get("role") == "bulk_cap" else mod[i]["size_mm"][2]
        a_rear = sum(area(i) for i in rear)
        a_front = sum(area(i) for i in front)
        a = max(a_rear, a_front) / K.board_packing
        d_board = max(2 * np.sqrt(a / np.pi), 2 * K.board_radius_min_mm)
        h_rear = max(height(i) for i in rear)
        h_front = max(height(i) for i in front) if front else 0.0
        mass = sum(mod[i]["size_mm"][0] * mod[i]["size_mm"][1] * mod[i]["size_mm"][2] for i in rear + front) * K.module_density_g_cm3 * 1e-3
        price = sum(mod[i]["price_gbp"] for i in rear + front) - (mod[driver_id]["price_gbp"] + mod[mcu_id]["price_gbp"])
        risk = max([_risk_from_note(mod[i].get("price_note", ""), mod[i].get("price_gbp")) for i in rear + front])
        return dict(rear=rear, front=front, d_board=d_board, od_elec=d_board + 2 * (K.board_edge_mm + K.housing_wall_mm),
                    bay_rear=h_rear + K.wire_room_mm, bay_front=h_front + self.raw_hardware["magnet"]["h"] + K.magnet_gap_mm,
                    mass_g=mass, other_price=price, risk=risk, a_rear=a_rear, a_front=a_front)
