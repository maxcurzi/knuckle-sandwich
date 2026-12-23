"""Regenerative braking against the 24 V bus: what happens to the bus voltage when the joint is stopped hard and the supply cannot take the energy back.

The driver (DRV8316) must never see more than 40 V on VM. The first draft's clamp (P6KE33A) already reached 40.25 V at 7 A: no margin, so it protected
nothing. This module
  1. computes the worst stop from the plant's own numbers (rotor inertia, reducer ratio, output inertia, arm, payload up to 1.7 times, motor constants),
  2. integrates the bus (capacitor, clamp, a supply that cannot sink current) through that stop,
  3. compares the clamps one can buy (library/modules.json `_clamp_candidates`) and picks the first that keeps the driver pins under 36 V (10 % under the
     absolute maximum) with energy to spare and a stand-off voltage above the highest supply voltage,
  4. hands the firmware its limits (speed, regeneration power) and the person who builds it the supply advice.

Amplitude convention as everywhere: torque = Kt iq, back-EMF (2/3) Kt w, copper loss 1.5 R i^2. Friction is left out of the energy balance on purpose: with
friction less energy comes back, so the result is an upper bound. Clamp and cable numbers are datasheet values, flagged as such; the clamp is run HOT
(+60 K: its breakdown rises 0.1 %/K) and at the top of its breakdown tolerance, which is the worst case for the driver.
"""
from __future__ import annotations
import json, math, os, subprocess
from pathlib import Path

from .parts import library, ROOT

V_ABS_MAX = 40.0           # DRV8316 absolute maximum on VM
V_TARGET_FRAC = 0.90       # the design target: 10 % under the absolute maximum
ETA_INV = 0.95             # inverter and wiring on the way back to the bus (estimate: the same 0.95 the operating point uses)
SPEED_MARGIN = 1.25        # firmware speed limit = this times the required speed
HOT_K = 60.0               # the clamp runs this much above 25 C in the worst case
C_BULK, C_TOL = 470e-6, 0.8     # bulk capacitor and its tolerance (-20 %)
C_DRV = 10e-6              # ceramic on the driver board (library note)
J_MARGIN = 1.25            # on the whole inertia: the plant's arm and output inertias are estimates
PAYLOAD_RANGE = 1.7        # the plant stage covers 0 to 1.7 times the payload
P_CONT_REGEN_W = 3.0       # what the clamp may dissipate for seconds (a lead-mounted 5 kW part inside plastic, estimate; 8 W on the data sheet at 75 C lead temperature)
PULSE_SAFETY = 4.0         # one stop may use a quarter of the single-pulse energy the data sheet allows for that duration
PPP_SLOPE = 0.5            # pulse power falls with the square root of the duration (conservative reading of the data sheet curves)
STOPS_AVG_W = 1.0          # long-term average dissipation allowed in the clamp: sets "stops per minute"


# ------------------------------------------------------------------------------------------------ plant numbers
def plant_numbers(sizing: dict, req: dict, motor: dict, plant: dict | None = None) -> dict:
    """inertia and constants as the plant stage has them. `plant`: a plant.json dict if one is at hand (checked in the tests)."""
    p = (plant or {}).get("params", {}) if plant else {}
    get = lambda k, d: float(p[k]["value"]) if k in p else d
    L = float(req.get("arm_length_m", 0.2)); pay = float(req.get("payload_kg", 0.3))
    ratio = float(sizing["ratio"])
    J_rotor = get("J_rotor", motor["J_rotor"])
    J_out = get("J_out", 2.5e-4)                              # plant stage default when mechanics.json is not available
    arm_J = get("arm_J", 0.3 * L ** 3 / 3.0)                   # the plant's fallback: a printed bar of 0.3 kg per metre
    J_load = J_out + arm_J + pay * PAYLOAD_RANGE * L ** 2
    J_eq = J_MARGIN * (J_rotor + J_load / ratio ** 2)
    return {"ratio": ratio, "J_rotor": J_rotor, "J_out": J_out, "arm_J": arm_J, "payload_kg": pay, "payload_factor": PAYLOAD_RANGE, "arm_l": L,
            "J_load_out": J_load, "J_eq_motor": J_eq, "J_margin": J_MARGIN, "Kt": get("Kt", motor["Kt"]), "R": get("R", motor["R"]), "kv": motor.get("kv"),
            "source": "plant.json" if plant else "library and the plant stage's own estimates (J_out 2.5e-4, uniform printed arm)"}


# ------------------------------------------------------------------------------------------------ clamps
def clamp_model(c: dict, hot=True) -> dict:
    """voltage of the clamp at a current: V = Vk + Rd I. Vk: top of the breakdown tolerance, raised by the temperature coefficient when hot; Rd from the
    rated point (Vc at Ipp)."""
    vk = c["vbr_max_v"] * (1.0 + (c.get("tc_per_k", 0.001) * HOT_K if hot else 0.0))
    rd = max((c["vc_v"] - c["vbr_max_v"]) / c["ipp_a"], 1e-4)
    return {"vk": vk, "rd": rd}


def clamp_energy_allow_j(c: dict, t_s: float) -> float:
    """single-pulse energy the clamp may take over t_s: pulse power falls with t^-0.5 from the 10/1000 us rating (taken at 1 ms)"""
    p = c["ppp_w_10_1000us"] * (1e-3 / max(t_s, 1e-3)) ** PPP_SLOPE
    return p * t_s


# ------------------------------------------------------------------------------------------------ the stop
def simulate_stop(pn: dict, bus_v0: float, clamp: dict, w0_motor: float, i_brake: float, r_wire: float, c_f: float, hot=True, dt=2e-5, i_load=0.1, p_cap_w=None) -> dict:
    """brake from motor speed w0 with a constant braking current i_brake (amplitude) on a bus whose supply cannot take current back"""
    Kt, R, J = pn["Kt"], pn["R"], pn["J_eq_motor"]
    cm = clamp_model(clamp, hot)
    w, v, t = w0_motor, bus_v0, 0.0
    e_clamp = e_cap = e_cu = 0.0
    i_cl_pk, v_pk, v_dr_pk, p_pk = 0.0, bus_v0, bus_v0, 0.0
    trace = []
    while w > 1e-3 and t < 5.0:
        i = i_brake
        if p_cap_w is not None:                               # firmware power limit: reduce the current until the bus-side power fits
            p_un = ETA_INV * (Kt * i * w - 1.5 * R * i * i)
            if p_un > p_cap_w:
                disc = (Kt * w) ** 2 - 6.0 * R * p_cap_w / ETA_INV
                i = (Kt * w - math.sqrt(max(disc, 0.0))) / (3.0 * R)
        p_bus = max(0.0, ETA_INV * (Kt * i * w - 1.5 * R * i * i))
        i_r = p_bus / max(v, 1.0)
        i_cl = max(0.0, (v - cm["vk"]) / cm["rd"])
        dv = (i_r - i_cl - i_load) / c_f
        v += dv * dt
        w -= Kt * i / J * dt
        e_clamp += v * i_cl * dt; e_cu += 1.5 * R * i * i * dt
        i_cl_pk = max(i_cl_pk, i_cl); v_pk = max(v_pk, v); v_dr_pk = max(v_dr_pk, v + i_cl * r_wire); p_pk = max(p_pk, p_bus)
        if int(t / dt) % 200 == 0:
            trace.append((round(t * 1e3, 3), round(i_r, 3), round(v, 3), round(i_cl, 3)))
        t += dt
    e_kin = 0.5 * J * w0_motor ** 2
    e_cap = 0.5 * c_f * (v_pk ** 2 - bus_v0 ** 2)
    return {"t_stop_s": t, "e_kinetic_j": e_kin, "e_clamp_j": e_clamp, "e_copper_j": e_cu, "e_cap_j": e_cap, "i_clamp_peak_a": i_cl_pk, "v_clamp_peak_v": v_pk,
            "v_driver_peak_v": v_dr_pk, "p_bus_peak_w": p_pk, "trace": trace[:400], "w0_motor": w0_motor, "i_brake_a": i_brake}


def analyse(sizing: dict, req: dict, motor: dict, el_paths: dict | None = None, plant: dict | None = None, candidate: str | None = None) -> dict:
    """the worst regenerative stop, the choice of clamp, the firmware limits and the supply advice, all as numbers"""
    lib = library()
    drv = lib[sizing["driver"]]
    pn = plant_numbers(sizing, req, motor, plant)
    ratio = pn["ratio"]
    v_nom = float(req["bus_v"]); v_max = v_nom * 1.05
    v_abs = drv.get("vm_abs_max_v", V_ABS_MAX); v_tgt = V_TARGET_FRAC * v_abs
    i_pk = float(sizing["i_peak_a"])
    c_f = (C_BULK * C_TOL + C_DRV)
    r_wire = 0.0
    if el_paths:
        r_wire = (el_paths["positive"]["tvs"]["r_mohm"] + el_paths["negative"]["tvs"]["r_mohm"]) / 1000.0
    w_nl = motor["kv"] * v_nom * 2 * math.pi / 60.0            # rad/s motor, no load at the nominal bus
    w_cap_out = min(SPEED_MARGIN * float(req["speed_min_rad_s"]), 0.9 * w_nl / ratio)
    w_cap = w_cap_out * ratio
    cands = lib["_clamp_candidates"]
    rows = []
    for c in cands:
        stop_w = simulate_stop(pn, v_max, c, w_cap, i_pk, r_wire, c_f)
        stop_nl = simulate_stop(pn, v_max, c, w_nl, i_pk, r_wire, c_f)
        e_allow = clamp_energy_allow_j(c, stop_w["t_stop_s"])
        ok_v = stop_w["v_driver_peak_v"] <= v_tgt
        ok_nl = stop_nl["v_driver_peak_v"] <= v_abs - 2.0
        ok_e = stop_w["e_clamp_j"] * PULSE_SAFETY <= e_allow
        ok_vwm = c["vwm_v"] >= v_max
        rows.append({"id": c["id"], "name": c["name"], "package": c["package"], "vwm_v": c["vwm_v"], "standoff_margin_pct": round(100 * (c["vwm_v"] / v_max - 1), 1),
                     "v_driver_peak_firmware_limits_v": round(stop_w["v_driver_peak_v"], 2), "v_driver_peak_unlimited_v": round(stop_nl["v_driver_peak_v"], 2),
                     "e_clamp_j": round(stop_w["e_clamp_j"], 2), "e_allowed_j": round(e_allow, 1), "price_gbp": c.get("price_gbp"),
                     "ok": bool(ok_v and ok_e and ok_vwm), "ok_unlimited": bool(ok_nl), "why_not": [w for w, g in (("peak above target", ok_v), ("too much energy", ok_e), ("stand-off below the supply", ok_vwm)) if not g]})
    pick_id = candidate or next((r["id"] for r in sorted(rows, key=lambda r: (not (r["ok"] and r["ok_unlimited"]), not r["ok"], -r["standoff_margin_pct"] if r["ok"] else 0, r["price_gbp"] or 9)) if r["ok"]), rows[0]["id"])
    clamp = next(c for c in cands if c["id"] == pick_id)
    cm = clamp_model(clamp)
    chosen = next(r for r in rows if r["id"] == pick_id)
    lim = simulate_stop(pn, v_max, clamp, w_cap, i_pk, r_wire, c_f)                   # the worst stop with the firmware limits
    unl = simulate_stop(pn, v_max, clamp, w_nl, i_pk, r_wire, c_f)                    # the same stop with no speed limit at all (a firmware that has crashed)
    old = next((c for c in cands if c["id"] == "p6ke33a"), None)
    old_stop = simulate_stop(pn, v_max, old, w_cap, i_pk, r_wire, c_f) if old else None
    old_unl = simulate_stop(pn, v_max, old, w_nl, i_pk, r_wire, c_f) if old else None
    # highest speed at which the stop still passes every rule (bisection on the speed)
    lo, hi = 0.2 * w_cap, 1.6 * w_nl
    for _ in range(30):
        mid = 0.5 * (lo + hi)
        s = simulate_stop(pn, v_max, clamp, mid, i_pk, r_wire, c_f, dt=5e-5)
        good = s["v_driver_peak_v"] <= v_tgt and s["e_clamp_j"] * PULSE_SAFETY <= clamp_energy_allow_j(clamp, s["t_stop_s"])
        lo, hi = (mid, hi) if good else (lo, mid)
    w_ok_out = lo / ratio
    # without the clamp at all: the capacitor alone
    e_cap_free = 0.5 * (C_BULK * C_TOL + C_DRV) * (clamp["vwm_v"] ** 2 - v_max ** 2)
    c_needed = 2.0 * lim["e_clamp_j"] / (clamp["vbr_min_v"] ** 2 - v_max ** 2)
    stops_per_min = STOPS_AVG_W * 60.0 / max(lim["e_clamp_j"], 1e-6)
    p_peak = lim["p_bus_peak_w"]
    i_chg = p_peak / v_max
    out = {
        "limits": {"driver_abs_max_v": v_abs, "target_v": v_tgt, "driver_ovp_v": [drv.get("ovp_min_v"), drv.get("ovp_typ_v")], "bus_v_nominal": v_nom, "bus_v_max": v_max},
        "plant": {k: (round(v, 7) if isinstance(v, float) else v) for k, v in pn.items()},
        "worst_stop": {"what": f"stop from {w_cap_out:.1f} rad/s at the output ({w_cap:.0f} rad/s at the motor) with the full peak current {i_pk:.2f} A as braking current, supply unable to take current back, clamp hot and at the top of its tolerance, bulk capacitor at -20 %",
                       **{k: (round(v, 4) if isinstance(v, float) else v) for k, v in lim.items() if k != "trace"}, "trace": lim["trace"]},
        "unlimited_stop": {"what": f"the same stop from the no-load speed {w_nl / ratio:.1f} rad/s at the output (firmware speed limit missing)",
                           **{k: (round(v, 4) if isinstance(v, float) else v) for k, v in unl.items() if k != "trace"}},
        "first_draft": ({"what": "P6KE33A of the first draft, same worst stop", "v_driver_peak_v": round(old_stop["v_driver_peak_v"], 2), "unlimited_v": round(old_unl["v_driver_peak_v"], 2),
                         "margin_to_40v_pct": round(100 * (1 - old_stop["v_driver_peak_v"] / v_abs), 1)} if old_stop else None),
        "clamp": {"id": pick_id, "name": clamp["name"], "vwm_v": clamp["vwm_v"], "vk_hot_v": round(cm["vk"], 2), "rd_ohm": round(cm["rd"], 4), "e_allowed_j": round(clamp_energy_allow_j(clamp, lim["t_stop_s"]), 1),
                  "standoff_margin_pct": chosen["standoff_margin_pct"], "stops_per_minute": round(stops_per_min, 1), "price_gbp": clamp.get("price_gbp")},
        "candidates": rows,
        "firmware": {
            "speed_limit_out_rad_s": round(w_cap_out, 2), "speed_limit_motor_rad_s": round(w_cap, 1), "speed_limit_highest_passing_out_rad_s": round(w_ok_out, 2),
            "i_brake_limit_a": round(i_pk, 3), "regen_power_cont_limit_w": P_CONT_REGEN_W,
            "regen_power_formula": "P_bus = 0.95 * (Kt*iq*w - 1.5*R*iq^2) with iq and w of opposite sign (braking, w = motor speed). Averaged over 1 s it must stay under regen_power_cont_limit_w unless the supply is a battery.",
            "i_brake_at_power_limit": "iq_max(w) = (Kt*w - sqrt((Kt*w)^2 - 6*R*P/0.95)) / (3*R), taken as the lower of this and i_brake_limit_a; if the root is imaginary use i_brake_limit_a",
            "rules": ["Clip the speed command to speed_limit_out_rad_s (output side).",
                      "A stop may use the full peak braking current from that speed: the worst stop below stays under the voltage target.",
                      "While the shaft is braked (torque against speed) for more than 1 s, keep the bus-side power average under regen_power_cont_limit_w: slow the movement down instead (a lowered load).",
                      "The SimpleFOC Mini cannot read the bus voltage, so all of this is feed-forward: there is no bus-voltage feedback to rely on."]},
        "supply_advice": {
            "battery": f"A 6S Li-ion or LiPo pack takes the regenerated current back: the worst stop returns up to {p_peak:.0f} W for {lim['t_stop_s'] * 1e3:.0f} ms = {i_chg:.1f} A, below 1C for a pack of {math.ceil(i_chg):d} Ah or more. Keep the full-charge voltage at or below {clamp['vwm_v']:.0f} V (6S = 25.2 V).",
            "bench_supply": f"A bench supply cannot take current back: the clamp then dissipates {lim['e_clamp_j']:.1f} J per hard stop ({stops_per_min:.0f} stops per minute at {STOPS_AVG_W:.0f} W average). Set the supply to 24 V (never above {clamp['vwm_v']:.0f} V) and keep the firmware speed limit.",
            "capacitor_only": f"Absorbing the {lim['e_clamp_j']:.1f} J in capacitance alone would need {c_needed * 1000:.0f} mF at the clamp's breakdown: the clamp does it, not the capacitor.",
            "if_stops_are_frequent": "add a brake chopper (a 10 ohm 25 W resistor switched at 29 V by a comparator) between the XT30 and the driver: not designed here, not needed for single hard stops."},
        "numbers": {"j_eq_motor_kgm2": round(pn["J_eq_motor"], 7), "w_noload_out_rad_s": round(w_nl / ratio, 2), "e_cap_before_clamp_j": round(e_cap_free, 3)},
    }
    return out


def spice_regen(sg: dict, el_paths: dict, work: Path, log=lambda m: None) -> dict:
    """the same worst stop in ngspice: current injected at the driver's VM pin from the integrated stop, 470 uF with its ESR, the clamp as a diode with its
    breakdown and dynamic resistance, the carrier's wires between them, a supply that cannot sink (a diode in series). Independent of the Python integration."""
    c = next(x for x in library()["_clamp_candidates"] if x["id"] == sg["clamp"]["id"])
    cm = clamp_model(c, hot=True)
    tr = sg["worst_stop"]["trace"]
    if not tr:
        return {"ok": False, "error": "no trace"}
    t_end = sg["worst_stop"]["t_stop_s"] * 1.4 + 0.02
    pts = " ".join(f"{t / 1e3:.6f} {i:.5f}" for t, i, _, _ in tr) + f" {sg['worst_stop']['t_stop_s']:.6f} 0 {t_end:.6f} 0"
    p, n = el_paths["positive"], el_paths["negative"]
    v0 = sg["limits"]["bus_v_max"]
    net = f"""* knuckle regenerative stop
Vsup s0 0 DC {v0}
Dsup s0 s1 DID
.model DID D(IS=1e-12 RS=0.02)
Rsup s1 s2 0.05
Rxt s2 xp 0.012
Rpx xp vd {p['xt30']['r_mohm'] / 1000:.6g}
Rnx 0 gd {n['xt30']['r_mohm'] / 1000:.6g}
Rpc vd cpa {p['cap']['r_mohm'] / 1000:.6g}
Rnc gd cna {n['cap']['r_mohm'] / 1000:.6g}
Ccap cmid cna {C_BULK * C_TOL} IC={v0}
Rcesr cpa cmid 0.06
Rpt vd tpa {p['tvs']['r_mohm'] / 1000:.6g}
Rnt gd tna {n['tvs']['r_mohm'] / 1000:.6g}
Dtvs tna tpa TVS
.model TVS D(BV={cm['vk']:.4f} IBV=1m RS={cm['rd']:.5f} IS=1e-14 CJO=1n)
Cdrv vd gd {C_DRV} IC={v0}
Ibk vd gd DC 0.1
Ireg gd vd PWL({pts})
.tran 50u {t_end:.5f} uic
.options reltol=1e-3 abstol=1e-9 method=gear
.control
run
wrdata {work / 'regen_out.txt'} v(vd,gd) v(tpa,tna)
.endc
.end
"""
    work.mkdir(parents=True, exist_ok=True)
    (work / "regen.cir").write_text(net)
    try:
        r = subprocess.run(["ngspice", "-b", "-o", str(work / "regen.log"), str(work / "regen.cir")], capture_output=True, text=True, timeout=120)
    except Exception as e:
        return {"ok": False, "error": str(e)}
    f = work / "regen_out.txt"
    if not f.exists() or f.stat().st_size < 100:
        return {"ok": False, "error": (r.stderr or r.stdout)[-200:]}
    rows = []
    for line in f.read_text().splitlines():
        try:
            rows.append([float(x) for x in line.split()])
        except ValueError:
            continue
    if not rows:
        return {"ok": False, "error": "no rows"}
    vmax = max(r[1] for r in rows)
    vt = max(r[3] for r in rows)
    return {"ok": True, "v_driver_peak_v": round(vmax, 3), "v_clamp_peak_v": round(vt, 3), "samples": len(rows)}


def checks(sg: dict, sp: dict | None, chk) -> list[dict]:
    """Check objects for the electronics stage"""
    lim, ws, cl, fw = sg["limits"], sg["worst_stop"], sg["clamp"], sg["firmware"]
    pl = sg["plant"]
    cks = []
    sp_txt = f" ngspice (carrier wires, supply diode, ESR) gives {sp['v_driver_peak_v']:.1f} V at the driver pins." if sp and sp.get("ok") else ""
    cks.append(chk("check:elec.surge_peak", "Bus voltage at the driver pins in the worst regenerative stop", ws["v_driver_peak_v"], lim["target_v"], "V", "max",
                   f"{ws['what']}. Rotor {pl['J_rotor']:.2g} + load {pl['J_load_out']:.3g} kg m2 / {pl['ratio']:.0f}^2, margin {pl['J_margin']}: {sg['numbers']['j_eq_motor_kgm2']:.3g} kg m2 at the motor, "
                   f"{ws['e_kinetic_j']:.2f} J of motion, {ws['t_stop_s'] * 1e3:.0f} ms to stop, {ws['p_bus_peak_w']:.0f} W peak into the bus, {ws['i_clamp_peak_a']:.1f} A in the {cl['name']} "
                   f"(breakdown {cl['vk_hot_v']} V hot, {cl['rd_ohm'] * 1000:.0f} mohm). Limit: {lim['target_v']:.0f} V = 90 % of the driver's absolute maximum {lim['driver_abs_max_v']:.0f} V; "
                   f"the driver trips its own overvoltage cut-off at {lim['driver_ovp_v'][0]} to 36 V, which is harmless." + sp_txt + " The first draft's P6KE33A would reach "
                   + (f"{sg['first_draft']['v_driver_peak_v']} V in this stop." if sg.get("first_draft") else "n/a."), "calculated", ["module:tvs", "module:driver", "module:cap", "req:bus_v"], "electrical.json", warn_at=0.05))
    cks.append(chk("check:elec.surge_unlimited", "Same stop with no firmware speed limit (a crashed controller): voltage at the driver pins", sg["unlimited_stop"]["v_driver_peak_v"], lim["driver_abs_max_v"] - 2.0, "V", "max",
                   f"{sg['unlimited_stop']['what']}: {sg['unlimited_stop']['e_kinetic_j']:.1f} J, {sg['unlimited_stop']['t_stop_s'] * 1e3:.0f} ms, {sg['unlimited_stop']['i_clamp_peak_a']:.1f} A in the clamp. "
                   f"Limit: 2 V under the absolute maximum. The clamp alone must save the driver.", "calculated", ["module:tvs", "module:driver"], "electrical.json", warn_at=0.02))
    cks.append(chk("check:elec.surge_energy", "Clamp energy in the worst stop against what the part allows (with a safety factor 4)", ws["e_clamp_j"] * PULSE_SAFETY, cl["e_allowed_j"], "J", "max",
                   f"{ws['e_clamp_j']:.2f} J in {ws['t_stop_s'] * 1e3:.0f} ms times {PULSE_SAFETY:.0f}, against the single-pulse energy of the {cl['name']} for that duration "
                   f"({cl['e_allowed_j']} J: its 10/1000 us rating falling with the square root of the duration). {cl['stops_per_minute']:.0f} such stops per minute keep the average dissipation under {STOPS_AVG_W:.0f} W.",
                   "estimate", ["module:tvs"], "electrical.json"))
    cks.append(chk("check:elec.clamp_standoff", "Clamp stand-off voltage against the highest supply voltage", cl["vwm_v"], lim["bus_v_max"], "V", "min",
                   f"{cl['name']} does not conduct up to {cl['vwm_v']} V; the supply is {lim['bus_v_nominal']:.0f} V +5 % = {lim['bus_v_max']:.1f} V (a full 6S pack is 25.2 V). Margin {cl['standoff_margin_pct']} %: "
                   f"do not set a bench supply above {cl['vwm_v']:.0f} V.", "datasheet", ["module:tvs", "req:bus_v"], "", warn_at=0.02))
    cks.append(chk("check:elec.regen_speed_limit", "Firmware speed limit handed over for regenerative stops", fw["speed_limit_out_rad_s"], None, "rad/s", "info",
                   f"electrical.json surge.firmware: speed limit {fw['speed_limit_out_rad_s']} rad/s at the output (1.25 x the required {fw['speed_limit_out_rad_s'] / SPEED_MARGIN:.0f}); the stop stays under the voltage target up to "
                   f"{fw['speed_limit_highest_passing_out_rad_s']} rad/s; braking current limit {fw['i_brake_limit_a']} A; continuous regeneration under {fw['regen_power_cont_limit_w']} W. Supply advice: "
                   f"{sg['supply_advice']['battery']}", "calculated", ["module:tvs", "module:mcu"], "electrical.json"))
    return cks
