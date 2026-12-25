"""Stage `plant`: one parameter set, four simulators, one FMU.

Writes plant.json (schema.Plant, every value with its source, confidence and randomisation range), joint.xml (MuJoCo), Joint.mo
(Modelica), knuckle.fmu (FMI 2.0 co-simulation, Linux and Windows, for Simulink, Dymola, FMPy ...), crosscheck.json (the Rust core
against OpenModelica and MuJoCo on the same physics), checks.json, entities.json.

Any plant value can be set from the design, e.g. `"param:plant.tc_out" = 0.21` once the friction has been measured on the bench.
"""
from __future__ import annotations
import hashlib, json, math, os, re, shutil, subprocess, tempfile, time, zipfile
from pathlib import Path
import numpy as np
from .. import graph
from knuckle.engine import ROOT, CACHE
from knuckle.schema import PLANT_KEYS, Check, Entity, Plant, Sourced
from .. import sim as core

LIB = ROOT / "library"
FMU_REAL_VR, SIG_VR = 100, 10
MODEL_VERSION = "1"

# name: (title a hobbyist understands, unit)
TITLES = {
    "v_bus": ("Supply voltage", "V"), "i_peak": ("Peak motor current", "A"), "i_cont": ("Continuous motor current", "A"),
    "R": ("Winding resistance, one phase at 20 degC", "ohm"), "L": ("Winding inductance, one phase", "H"),
    "Kt": ("Motor torque per ampere", "Nm/A"), "pole_pairs": ("Motor pole pairs", ""), "J_rotor": ("Rotor inertia", "kg m2"),
    "b_rotor": ("Rotor drag that grows with speed", "Nm s/rad"), "tc_rotor": ("Rotor drag (bearings, magnets, iron)", "Nm"),
    "alpha_cu": ("Copper resistance rise with temperature", "1/K"), "ratio": ("Gear ratio", ""),
    "eta": ("Gear efficiency without the constant friction", ""), "tc_out": ("Gear friction at the output while moving", "Nm"),
    "ts_out": ("Gear friction at the output when starting", "Nm"), "vs_stribeck": ("Speed where starting friction fades", "rad/s"),
    "b_out": ("Output drag that grows with speed", "Nm s/rad"), "backlash": ("Play at the output", "rad"),
    "k_out": ("Gear stiffness at the output", "Nm/rad"), "c_out": ("Gear damping at the output", "Nm s/rad"),
    "J_out": ("Inertia of the turning output parts", "kg m2"), "arm_m": ("Arm mass", "kg"), "arm_l": ("Arm length", "m"),
    "arm_J": ("Arm inertia about the joint", "kg m2"), "payload_m": ("Payload at the arm tip", "kg"), "g": ("Gravity", "m/s2"),
    "C_w": ("Heat the winding stores", "J/K"), "R_wh": ("Heat path winding to housing", "K/W"), "C_h": ("Heat the housing stores", "J/K"),
    "R_ha": ("Heat path housing to room", "K/W"), "T_amb": ("Room temperature", "degC"), "T_w_max": ("Hottest allowed winding", "degC"),
    "T_h_max": ("Hottest allowed housing", "degC"), "enc_motor_bits": ("Motor encoder resolution", "bit"),
    "enc_out_bits": ("Output encoder resolution", "bit"), "enc_delay": ("Encoder reading delay", "s"), "dt_ctrl": ("Control period", "s"),
    "i_loop_hz": ("Current loop bandwidth", "Hz"), "w_filter_s": ("Speed estimate filter time", "s"),
    "R_ext": ("Driver and wire resistance, one phase", "ohm"),
    "enc_motor_err": ("Motor encoder's smooth error over a turn", "rad"), "enc_out_err": ("Output encoder's smooth error, at the output", "rad"),
    "enc_out_turns": ("Output sensor turns per output turn", ""),
}
SIGNALS = {
    "t": ("Time", "s"), "qm": ("Motor angle", "rad"), "wm": ("Motor speed", "rad/s"), "q": ("Output angle, 0 = arm hanging down", "rad"),
    "w": ("Output speed", "rad/s"), "iq": ("Motor current (torque-making, amplitude)", "A"), "vq": ("Motor voltage (phase, amplitude)", "V"),
    "Tw": ("Winding temperature", "degC"), "Th": ("Housing temperature", "degC"), "tau_out": ("Torque into the arm", "N.m"),
    "i_bus": ("Supply current", "A"), "p_loss": ("Heat made in the joint", "W"), "qm_meas": ("Motor encoder reading", "rad"),
    "q_meas": ("Output encoder reading", "rad"), "w_est": ("Speed estimate of the firmware", "rad/s"), "tau_grav": ("Gravity torque on the arm", "N.m"),
}


# ------------------------------------------------------------------------------------------------ parameters
def _maybe(ctx, name):
    try:
        p = ctx.path(name)
        return json.loads(p.read_text()) if p.exists() else None
    except KeyError:
        return None


def derive(ctx) -> tuple[dict[str, Sourced], dict[str, list[str]], list[str]]:
    """Every plant value with its source, the upstream entities it depends on, and what had to be assumed."""
    dp, req = ctx.load("size/sizing.json"), ctx.intent.requirements
    mot = json.loads((LIB / "motors.json").read_text())[dp["motor"]]
    mods = json.loads((LIB / "modules.json").read_text())
    mats = json.loads((LIB / "materials.json").read_text())
    drv, el, mech = mods[dp["driver"]], _maybe(ctx, "electronics/electronics.json"), _maybe(ctx, "mechanics/mechanics.json")
    up = {}                                                             # upstream entities, for values and links
    for s in ctx.inputs:
        for e in _maybe(ctx, f"{s}/entities.json") or []:
            up.setdefault(e["id"], e)
    val = lambda eid, d: float(up[eid]["value"]) if eid in up and isinstance(up[eid].get("value"), (int, float)) else d
    src = lambda eid, d: up[eid].get("source") or up[eid].get("note") or d if eid in up else d
    P, dep, notes = {}, {}, []

    def put(k, v, conf, source, rand=None, on=()):
        P[k] = Sourced(value=float(v), unit=TITLES[k][1], confidence=conf, source=source, rand=rand)
        dep[k] = list(on)

    cyc = dp["reducer_type"] == "cycloidal"
    kind = "cycloidal" if cyc else "planetary"
    mc = mot["confidence"]
    lib = "library/motors.json"
    put("v_bus", req.bus_v, "calculated", "requirement", None, ["req:bus_v"])
    put("i_peak", dp["i_peak_a"], "calculated", "sizing: smallest of driver, motor and demand", None, ["param:i_peak_a"])
    put("i_cont", dp["i_cont_a"], "estimate", "sizing: thermal limit", None, ["param:i_cont_a"])
    # electrical: motor phase, and in series with it one driver switch and the printed wire channels
    put("R", mot["R"], mc["R"], lib, (0.9, 1.15), ["param:motor.R", "param:motor"])
    put("L", mot["L"], mc["L"], lib, (0.8, 1.2) if mc["L"] != "measured" else None, ["param:motor.L", "param:motor"])
    put("Kt", mot["Kt"], mc["Kt"], lib, (0.92, 1.05), ["param:motor.Kt", "param:motor"])
    put("pole_pairs", mot["pole_pairs"], "datasheet", lib, None, ["param:motor"])
    put("alpha_cu", 0.00393, "datasheet", "IEC 60028 annealed copper at 20 degC")
    r_sw = drv.get("rds_hs_ls_ohm", 0.0) / 2
    phase = {n["id"] for n in (el or {}).get("nets", []) if n.get("kind") == "phase"}
    wires = [w for w in (el or {}).get("wires", []) if w["net"] in phase]
    r_wire = sum(w["r_mohm"] for w in wires) * 1e-3 / max(1, len(phase))
    if not el:
        notes.append("electronics has not run: wire resistance taken as zero")
    put("R_ext", r_sw + r_wire, "calculated", f"one driver switch {r_sw * 1e3:.1f} mohm (half of the high + low side figure) + printed-channel wire {r_wire * 1e3:.1f} mohm per phase",
        (0.9, 1.5), ["param:driver"] + [w["id"] for w in wires])
    # mechanics
    ine, arm = (mech or {}).get("inertia") or {}, (mech or {}).get("arm") or {}
    moving = lambda *roles: [p["id"] for p in (_maybe(ctx, "mechanics/assembly.json") or {}).get("parts", []) if p["role"] in roles and p["kind"] == "printed" and p["id"] not in (mech or {}).get("test_rig", [])]
    if not ine:
        notes.append("mechanics has not run: inertias of the printed parts are estimates")
    pj = ine.get("rotor_added_kgm2", 0.0)
    put("J_rotor", mot["J_rotor"] + pj, mc["J_rotor"], f"{lib} {mot['J_rotor']:.2e} + printed and bought parts that turn with the motor {pj:.2e}", (0.8, 1.1), ["param:motor.J_rotor", "param:motor"] + moving("motor"))
    put("tc_rotor", 0.012, "estimate", "typical bearing, cogging and iron drag of a 50 mm outrunner (about 0.15 A at no load): measure on arrival", (0.5, 2.0), ["param:motor"])
    put("b_rotor", 2e-5, "estimate", "eddy-current drag, typical size: measure on arrival", None, ["param:motor"])
    put("ratio", dp["ratio"], "calculated", "sizing", None, ["param:reducer.ratio"])
    eta0, eta_r = (0.82, (0.80, 1.10)) if cyc else (0.85, (0.82, 1.08))
    tc0, tc_r = (0.5, (0.4, 3.0)) if cyc else (0.12, (0.4, 2.9))
    arch = "published printed reducers, docs/research/checks.json"
    put("eta", val("param:friction.eta", eta0), "estimate", src("param:friction.eta", arch), eta_r, ["param:friction.eta", "param:reducer.type"])
    tc = val("param:friction.coulomb_nm", tc0)
    put("tc_out", tc, "estimate", src("param:friction.coulomb_nm", arch), tc_r, ["param:friction.coulomb_nm", "param:reducer.type", "param:material.gears"])
    put("ts_out", 1.33 * tc, "estimate", "one third above sliding friction, typical for greased plastic", tc_r, ["param:friction.coulomb_nm", "param:material.gears"])
    put("vs_stribeck", 0.3, "estimate", "typical for greased plastic gears", None, ["param:material.gears"])
    put("b_out", 0.02, "estimate", "grease drag, about one tenth of the Coulomb term at 1 rad/s", None, ["param:reducer.type"])
    if (mech or {}).get("backlash_deg"):
        put("backlash", math.radians(mech["backlash_deg"]), "calculated", "play of the exact tooth outlines, mechanics.json; print tolerance and wear come on top", (0.5, 3.0), ["check:mechanics.backlash", "param:reducer.clearance_mm"])
    else:
        play = dp["predicted"].get("backlash_deg", 0.6 if cyc else 0.5)
        put("backlash", math.radians(play), "estimate", "sizing" if "backlash_deg" in dp["predicted"] else "architecture default", (0.5, 3.0), ["param:reducer.clearance_mm", "check:size.backlash"])
    put("k_out", 300.0 if cyc else 250.0, "estimate", arch, (0.5, 2.0) if cyc else (0.6, 2.0), ["param:reducer.type", "param:material.gears"])
    put("c_out", 0.4, "estimate", "gives the gear train about half of critical damping without an arm", None, ["param:material.gears"])
    if ine.get("output_kgm2"):
        put("J_out", ine["output_kgm2"], "calculated", "shapes and masses of all parts that turn with the output (planets: orbit and spin), mechanics.json", None, moving("output", "planet", "disc"))
    else:
        put("J_out", 2.5e-4, "estimate", "typical printed flange, carrier and planets", None, ["param:reducer.type"])
    arm_l = req.arm_length_m
    if arm.get("mass_kg"):
        # the plant puts the arm's centre at half length: choose the mass that gives the true gravity torque
        put("arm_m", 2 * arm["mass_kg"] * arm["com_m"] / arm_l, "calculated", f"test arm {arm['mass_kg'] * 1e3:.0f} g with its centre at {arm['com_m'] * 1e3:.0f} mm, entered as the mass that gives its true gravity torque at half length", None, ["req:arm_length_m", "part:test_arm"])
        put("arm_J", arm["inertia_kgm2"], "calculated", "shape and mass of the test arm, mechanics.json", None, ["req:arm_length_m", "part:test_arm"])
    else:
        put("arm_m", 0.3 * arm_l, "estimate", "printed bar, 0.3 kg per metre", None, ["req:arm_length_m"])
        put("arm_J", 0.3 * arm_l ** 3 / 3, "estimate", "uniform bar about its end", None, ["req:arm_length_m"])
    put("arm_l", arm_l, "calculated", "requirement", None, ["req:arm_length_m"])
    put("payload_m", req.payload_kg, "calculated", "requirement; the range covers no load to 1.7 times", (0.0, 1.7), ["req:payload_kg"])
    put("g", 9.81, "datasheet", "standard gravity")
    # thermal
    put("C_w", 0.215 * mot["mass_g"], "estimate", "half of the motor mass takes part, mostly copper and iron (0.43 J/gK)", None, ["param:motor"])
    put("R_wh", val("param:thermal.r_winding_housing", 13.0), "estimate", src("param:thermal.r_winding_housing", "13 K/W for a plain 3 mm plastic mount, library/motors.json"), (0.7, 1.4), ["param:thermal.r_winding_housing"])
    hg = ((mech or {}).get("mass_by_kind") or {}).get("printed") or 0.45 * dp["predicted"].get("mass_g", 620)
    put("C_h", max(60.0, 0.45 * hg * 1.2), "estimate", f"{hg:.0f} g of printed parts at 1.2 J/gK, of which about half warms with the motor", None, ["param:material.housing"])
    put("R_ha", val("param:thermal.r_housing_ambient", 4.5), "estimate", src("param:thermal.r_housing_ambient", "free convection and radiation over the shell"), (0.7, 1.4), ["param:thermal.r_housing_ambient"])
    put("T_amb", req.ambient_c, "calculated", "requirement", None, ["req:ambient_c"])
    put("T_w_max", 110.0, "estimate", "below class B insulation and magnet limits", None, ["param:motor"])
    put("T_h_max", mats[dp["material_housing"]]["t_max_c"], "estimate", "long-term limit of the housing plastic under load, library/materials.json", None, ["param:material.housing"])
    # sensors and timing
    enc = lambda role: next((v for k, v in mods.items() if isinstance(v, dict) and v.get("role") == role), {})
    put("enc_motor_bits", enc("motor_encoder").get("bits", 14), "datasheet", "library/modules.json " + enc("motor_encoder").get("name", ""), None, ["module:enc"])
    put("enc_out_bits", enc("output_encoder").get("bits", 12), "datasheet", "library/modules.json; the pinion gearing is not counted as extra resolution because of its own play", None, ["module:oenc"])
    half_deg, pinion = math.radians(0.5), (_maybe(ctx, "layout/layout.json") or {}).get("output_encoder", {}).get("ratio") or 3
    put("enc_motor_err", half_deg, "estimate", "0.5 degrees from an off-centre magnet, about half the usual 1 degree data-sheet limit; amplitude at the motor shaft", (0.0, 2.0), ["module:enc"])
    put("enc_out_err", half_deg / pinion, "estimate", f"0.5 degrees at the pinion, which turns {pinion:g} times as fast as the output", (0.0, 2.0), ["module:oenc"])
    put("enc_out_turns", pinion, "calculated", "layout: gear ratio of the output sensor", None, ["param:encoder.out_ratio", "module:oenc"])
    put("enc_delay", 2e-4, "estimate", "sensor filter plus bus transfer", None, ["param:mcu"])
    put("dt_ctrl", 1e-3, "calculated", "firmware control rate 1 kHz", None, ["param:mcu"])
    put("i_loop_hz", 300.0, "estimate", "SimpleFOC with in-line sensing on this driver; the plant's inner loop reaches the reference with this bandwidth", None, ["param:driver"])
    put("w_filter_s", 2e-3, "calculated", "firmware filter of the motor-encoder speed", None, ["param:mcu"])

    for k in list(P):                                                   # measured on the bench, or tried by the engineer
        v = ctx.param(f"plant.{k}")
        if v is not None:
            old = P[k]
            P[k] = Sourced(value=float(v), unit=old.unit, confidence="measured", source=f"set in the design (was {old.value:.4g}, {old.confidence})",
                           rand=(0.9, 1.1) if old.rand and k not in ("payload_m", "backlash") else old.rand)
    ids = set(up)
    dep = {k: [d for d in v if d in ids or d.startswith("req:")] or [d for d in v][:1] for k, v in dep.items()}
    return P, dep, notes



# ------------------------------------------------------------------------------------------------ MuJoCo
def mjcf(p: dict, od_mm=90.0, length_mm=96.0, title="Knuckle", h=2e-4) -> str:
    """The joint as MuJoCo sees it. Play and spring are one fixed tendon with a dead band between motor and arm.
    `h` time step. MuJoCo's friction is a soft constraint: its time constant is set to the shortest stable value, two steps.
    Any longer and every start and stop leaks a little (0.4 ms instead of 0.04 ms: 1.7 mrad instead of 0.15 mrad after 3 s)."""
    J = p["arm_J"] + p["payload_m"] * p["arm_l"] ** 2
    M = p["arm_m"] + p["payload_m"]
    lc = (0.5 * p["arm_m"] + p["payload_m"]) * p["arm_l"] / max(M, 1e-9)
    Jc = max(J - M * lc * lc, 1e-9)
    half, r, L = p["backlash"] / 2, od_mm / 2e3, length_mm / 1e3
    pr = max(0.012, (p["payload_m"] / 7850 * 3 / (4 * math.pi)) ** (1 / 3))
    f = lambda x: f"{x:.9g}"
    return f"""<mujoco model="{title}">
  <!-- Generated by knuckle/recipes/joint/stages/plant.py from plant.json. Angle 0 = arm hanging down, pi = upright.
       In here: rotor and arm inertia, gravity, gear stiffness with play (tendon dead band), damping, Coulomb friction, torque constant.
       Not in here: starting friction and load-dependent friction (constant frictionloss only), damping that acts only while the
       teeth touch, voltage limit, current loop, temperatures. crosscheck.json was made with the first two updated every step. -->
  <compiler angle="radian"/>
  <option timestep="{f(h)}" integrator="implicitfast" gravity="0 0 -{f(p['g'])}"><flag contact="disable"/></option>
  <visual><global offwidth="1280" offheight="960"/></visual>
  <default>
    <geom contype="0" conaffinity="0"/>
    <joint solreffriction="{f(2 * h)} 1" solimpfriction="0.99 0.9999 0.0001"/>
  </default>
  <asset>
    <texture name="sky" type="skybox" builtin="gradient" rgb1="0.93 0.92 0.88" rgb2="0.75 0.74 0.7" width="256" height="256"/>
    <material name="shell" rgba="0.13 0.13 0.14 1"/><material name="accent" rgba="1 0.38 0.1 1"/><material name="steel" rgba="0.62 0.64 0.67 1" specular="0.8"/>
  </asset>
  <worldbody>
    <light pos="0.4 -0.6 0.8" dir="-0.4 0.6 -0.8"/>
    <camera name="front" pos="0 -0.95 0.02" xyaxes="1 0 0 0 0 1" fovy="35"/>
    <geom name="housing" type="cylinder" size="{f(r)}" fromto="0 0 0  0 {f(L)} 0" material="shell"/>
    <body name="rotor" pos="0 {f(L / 2)} 0">
      <inertial pos="0 0 0" mass="0.05" diaginertia="1e-9 1e-9 1e-9"/>
      <joint name="motor" type="hinge" axis="0 -1 0" armature="{f(p['J_rotor'] - 1e-9)}" damping="{f(p['b_rotor'])}" frictionloss="{f(p['tc_rotor'])}"/>
    </body>
    <body name="arm" pos="0 -0.008 0">
      <inertial pos="0 0 -{f(lc)}" mass="{f(M)}" diaginertia="{f(Jc)} {f(Jc)} {f(Jc)}"/>
      <joint name="output" type="hinge" axis="0 -1 0" armature="{f(p['J_out'])}" damping="{f(p['b_out'])}" frictionloss="{f(p['tc_out'])}"/>
      <geom type="cylinder" size="{f(r * 0.62)}" fromto="0 0.008 0  0 -0.004 0" material="steel" mass="0"/>
      <geom type="capsule" size="0.007" fromto="0 -0.006 0  0 -0.006 -{f(p['arm_l'])}" material="accent" mass="0"/>
      <geom type="sphere" size="{f(pr)}" pos="0 -0.006 -{f(p['arm_l'])}" material="steel" mass="0"/>
    </body>
  </worldbody>
  <tendon>
    <fixed name="gears" stiffness="{f(p['k_out'])}" damping="{f(p['c_out'])}" springlength="-{f(half)} {f(half)}">
      <joint joint="motor" coef="{f(1 / p['ratio'])}"/><joint joint="output" coef="-1"/>
    </fixed>
  </tendon>
  <actuator>
    <!-- control = motor current in amperes (phase amplitude) -->
    <motor name="iq" joint="motor" gear="{f(p['Kt'])}" ctrlrange="-{f(p['i_peak'])} {f(p['i_peak'])}"/>
  </actuator>
  <sensor>
    <jointpos name="q" joint="output"/><jointvel name="w" joint="output"/><jointpos name="qm" joint="motor"/><jointvel name="wm" joint="motor"/>
    <tendonpos name="deflection" tendon="gears"/>
  </sensor>
</mujoco>
"""


def run_mujoco(p: dict, iq: np.ndarray, dt: float, q0: float, tau_ext: np.ndarray, h=2e-5) -> dict[str, np.ndarray]:
    """Mechanics only, driven by the current the Rust core computed. Starting and load friction, and damping only while the
    teeth touch, are written into the model before every step; sticking itself is MuJoCo's own constraint solver."""
    import mujoco
    m = mujoco.MjModel.from_xml_string(mjcf(p, h=h))
    m.opt.tolerance, m.opt.iterations = 1e-12, 50
    d = mujoco.MjData(m)
    d.qpos[:] = [p["ratio"] * q0, q0]
    n = round(dt / h)
    out = np.empty((len(iq) - 1, 4))
    N, k, c, half, tc, ts, vs, load = p["ratio"], p["k_out"], p["c_out"], p["backlash"] / 2, p["tc_out"], p["ts_out"], p["vs_stribeck"], 1 - p["eta"]
    fl, td, step, exp = m.dof_frictionloss, m.tendon_damping, mujoco.mj_step, math.exp
    for j in range(len(iq) - 1):
        d.qfrc_applied[1] = tau_ext[j]
        for s in range(n):
            wm, w = d.qvel
            de, dd = d.qpos[0] / N - d.qpos[1], wm / N - w
            dz = de - half if de > half else de + half if de < -half else 0.0
            t = k * dz + c * dd
            if dz == 0.0:
                t = td[0] = 0.0
            elif t * dz < 0:
                t, td[0] = 0.0, max(0.0, -k * dz / dd)                  # flanks do not pull
            else:
                td[0] = c
            fl[1] = tc + (ts - tc) * exp(-(w / vs) ** 2) + load * abs(t)
            d.ctrl[0] = iq[j] + (iq[j + 1] - iq[j]) * (s + 0.5) / n
            step(m, d)
        out[j] = d.qpos[1], d.qvel[1], d.qpos[0], d.qvel[0]
    return dict(zip(("q", "w", "qm", "wm"), out.T))


# ------------------------------------------------------------------------------------------------ Modelica
def modelica(p: dict, title="Knuckle") -> str:
    t = (ROOT / "core/modelica/Joint.mo").read_text()
    return re.sub(r"@(\w+)@", lambda m: title if m[1] == "title" else repr(float(p[m[1]])), t)


def _omc_env() -> dict | None:
    B = ROOT / ".tools"
    if not (B / "omc/usr/bin/omc").exists():
        return dict(os.environ) if shutil.which("omc") else None
    e, u = dict(os.environ), B / "omc/usr"
    e["LD_LIBRARY_PATH"] = f"{u}/lib/x86_64-linux-gnu/omc:{u}/lib/x86_64-linux-gnu:{u}/lib"
    e["PATH"], e["OPENMODELICAHOME"], e["LIBRARY_PATH"] = f"{u}/bin:{e['PATH']}", str(u), str(B / "linklibs")
    return e


def build_modelica(p: dict, log) -> Path | None:
    """Compile JointTest once per version of the equations; parameters are overridden at run time."""
    env = _omc_env()
    if env is None:
        return None
    ref = {k: 1.0 for k in PLANT_KEYS} | {k: p[k] for k in p}
    text, test = (ROOT / "core/modelica/Joint.mo").read_text(), (ROOT / "core/modelica/JointTest.mo").read_text()
    d = CACHE.parent / "modelica" / hashlib.sha256((text + test).encode()).hexdigest()[:16]
    if (d / "JointTest").exists():
        return d
    tmp = Path(tempfile.mkdtemp(prefix="knuckle-omc-"))
    (tmp / "Joint.mo").write_text(modelica(ref)); (tmp / "JointTest.mo").write_text(test)
    (tmp / "b.mos").write_text('loadFile("Joint.mo"); loadFile("JointTest.mo"); buildModel(JointTest, startTime=0, stopTime=1, numberOfIntervals=1000, tolerance=1e-9, method="dassl", outputFormat="csv"); getErrorString();\n')
    t0 = time.time()
    r = subprocess.run(["omc", "b.mos"], cwd=tmp, env=env, capture_output=True, text=True, timeout=600)
    if not (tmp / "JointTest").exists():
        raise RuntimeError("OpenModelica could not build the model:\n" + (r.stdout + r.stderr)[-2000:])
    log(f"OpenModelica compiled the referee model in {time.time() - t0:.1f} s")
    d.parent.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(d, ignore_errors=True); shutil.move(str(tmp), d)
    return d


def run_modelica(exe: Path, p: dict, sc: dict, t: np.ndarray) -> dict[str, np.ndarray]:
    used = set(re.findall(r"@(\w+)@", (ROOT / "core/modelica/Joint.mo").read_text())) - {"title"}
    ov = {f"j.{k}": repr(float(p[k])) for k in used} | {"j.q0": sc["q0"], "j.voltage_mode": str(sc["voltage"]).lower(), "dt": sc["dt"]}
    ov |= {k: sc.get(k, d) for k, d in dict(amp1=0, f1=1, amp2=0, f2=7, bias=0, step_t=1e9, step_tau=0).items()}
    with tempfile.TemporaryDirectory(prefix="knuckle-omr-") as tmp:
        Path(tmp, "ov.txt").write_text("\n".join(f"{k}={v}" for k, v in ov.items()) + "\n")
        cmd = [str(exe / "JointTest"), "-overrideFile=ov.txt", f"-stopTime={t[-1]}", f"-stepSize={sc['dt']}", "-r=r.csv", f"-inputPath={exe}"]
        r = subprocess.run(cmd, cwd=tmp, env=_omc_env(), capture_output=True, text=True, timeout=300)
        f = Path(tmp, "r.csv")
        if r.returncode or not f.exists():
            raise RuntimeError("OpenModelica run failed: " + (r.stdout + r.stderr)[-800:])
        a = np.genfromtxt(f, delimiter=",", names=True, deletechars="")
    i = np.searchsorted(a["time"], t + 1e-9, side="right") - 1          # events write several rows per instant: take the last
    if a["time"][-1] < t[-1] - 1e-6:
        raise RuntimeError(f"OpenModelica stopped at {a['time'][-1]} s")
    return {k: a[f"j.{k}"][i] for k in ("q", "w", "qm", "wm", "iq", "vq", "Tw", "Th")}


# ------------------------------------------------------------------------------------------------ crosscheck
def scenarios(p: dict) -> list[dict]:
    """Chosen to hit every term: contact and play, sticking and breaking away, voltage limit, falling, heating against a wall."""
    s = 0.6 * p["i_peak"]
    drive = dict(secs=3.0, q0=0.0, voltage=False, dt=1e-3, amp1=s, f1=1.3, amp2=0.35 * s, f2=7.0, step_t=2.0, step_tau=0.4)
    return [
        dict(id="drive", title="Arm moving level: current sweep through play and sticking, then a push from outside", set={"g": 0.0}, **drive),
        dict(id="voltage", title="Voltage input beyond the supply limit", secs=1.5, q0=0.3, voltage=True, dt=1e-3, amp1=0.9 * p["v_bus"], f1=0.9, amp2=2.0, f2=5.0),
        dict(id="fall", title="Arm falls from near upright with the motor off and comes to rest", secs=5.0, q0=2.6, voltage=False, dt=1e-3),
        dict(id="stall", title="Pushing against its own stall for a minute (heating)", secs=60.0, q0=0.0, voltage=False, dt=1e-2, bias=p["i_cont"], set={"payload_m": p["payload_m"] + 30.0}),
        dict(id="tipping", title="The same sweep against gravity, shown but not counted: where the arm crawls over its tipping point, small differences between solvers grow by themselves", judged=False, **drive),
    ]


def rust_run(p: dict, sc: dict, h=None) -> dict[str, np.ndarray]:
    s = core.Sim(p)
    if h:
        s.set_substep(h)
    s.reset(sc["q0"])
    n = round(sc["secs"] / sc["dt"])
    t = np.arange(n) * sc["dt"]
    u = sc.get("bias", 0) + sc.get("amp1", 0) * np.sin(2 * np.pi * sc.get("f1", 1) * t) + sc.get("amp2", 0) * np.sin(2 * np.pi * sc.get("f2", 7) * t)
    te = np.where(t > sc.get("step_t", 1e9) - 0.5 * sc["dt"], sc.get("step_tau", 0.0), 0.0)
    return s.run(**({"vq": u} if sc["voltage"] else {"iq_ref": u}), tau_ext=te, n=n, dt=sc["dt"]) | {"te": te}


UNITS = dict(q="rad", w="rad/s", qm="rad", wm="rad/s", iq="A", vq="V", Tw="K", Th="K")


def _diff(a, b, keys):
    out = {}
    for k in keys:
        e = a[k][: len(b[k])] - b[k]
        out[k] = dict(unit=UNITS[k], rms=float(np.sqrt(np.mean(e ** 2))), max=float(np.abs(e).max()), range=float(np.ptp(b[k])))
    return out


def crosscheck(p: dict, log) -> dict:
    exe, res = None, []
    try:
        exe = build_modelica(p, log)
    except Exception as e:
        log(f"OpenModelica referee not available: {e}")
    for sc in scenarios(p):
        q = {**p, **sc.get("set", {})}
        r = rust_run(q, sc)
        row = dict(id=sc["id"], title=sc["title"], seconds=sc["secs"], judged=sc.get("judged", True), referees={}, series={})
        cut = np.linspace(0, len(r["t"]) - 1, min(400, len(r["t"]))).astype(int)
        keep = ("q", "w", "iq", "Tw", "Th") if sc["id"] == "stall" else ("q", "w", "iq")
        show = lambda s: {k: [round(float(x), 6) for x in s[k][cut[cut < len(s[k])]]] for k in keep if k in s}
        row["series"]["t"] = [round(float(x), 4) for x in r["t"][cut]]
        row["series"]["rust"] = show(r)
        if exe:
            t0 = time.time()
            try:
                o = run_modelica(exe, q, sc, r["t"])
                fine = rust_run(q, sc, 5e-6)
                row["referees"]["openmodelica"] = dict(diff=_diff(r, o, UNITS), diff_quarter_step=_diff(fine, o, ("q",)), run_s=round(time.time() - t0, 2))
                row["series"]["openmodelica"] = show(o)
            except Exception as e:
                row["referees"]["openmodelica"] = dict(error=str(e)[:400])
        if sc["id"] in ("drive", "fall", "tipping"):
            t0 = time.time()
            dt, k = 1e-4, round(sc["dt"] / 1e-4)
            s = core.Sim(q); s.reset(sc["q0"])                          # same run with the current logged ten times as often
            base = rust_run(q, sc)
            u = _inputs(sc)
            f = s.run(iq_ref=np.repeat(u, k), tau_ext=np.repeat(base["te"], k), n=len(u) * k, dt=dt)
            iq = np.r_[0.0, f["iq"]]
            o = run_mujoco(q, iq, dt, sc["q0"], np.repeat(base["te"], k))
            row["referees"]["mujoco"] = dict(diff=_diff(f, o, ("q", "w", "qm", "wm")), run_s=round(time.time() - t0, 2))
            row["series"]["mujoco"] = show({a: b[k - 1::k] for a, b in o.items()})
        res.append(row)
        log(f"crosscheck {sc['id']}: " + ", ".join(f"{n} {d['diff']['q']['rms'] * 1e3:.3f} mrad rms" if "diff" in d else f"{n} failed" for n, d in row["referees"].items()))
    return dict(
        reference_step_s=2e-5, scenarios=res,
        method="Same parameters and inputs in three independent solvers. Rust: fixed 20 us steps, friction as an impulse budget. OpenModelica: variable-step DASSL with events, friction as a "
               "sticking / sliding state machine. MuJoCo: its own tendon dead band and friction constraint.",
        not_compared=["Encoder counts, smooth encoder error, delay and the speed estimate exist only in the Rust core (tests/test_core.py checks them against their definition).",
                      "MuJoCo gets the motor current from the Rust core: winding, current loop, voltage limit and temperatures are checked against OpenModelica only.",
                      "MuJoCo has no starting or load-dependent friction of its own: their size is written into its friction constraint every step, so it checks sticking and contact but cannot check that formula.",
                      "All three share the same equations and the same estimated parameters. If they agree, the maths is solved correctly, but the friction of your print is still unknown."])


def _inputs(sc):
    t = np.arange(round(sc["secs"] / sc["dt"])) * sc["dt"]
    return sc.get("bias", 0) + sc.get("amp1", 0) * np.sin(2 * np.pi * sc.get("f1", 1) * t) + sc.get("amp2", 0) * np.sin(2 * np.pi * sc.get("f2", 7) * t)


# ------------------------------------------------------------------------------------------------ FMU
def windows_dll(log) -> Path | None:
    """Cross-compile the core for Windows if a mingw linker is present. Cached by cargo."""
    if not shutil.which("x86_64-w64-mingw32-gcc") or not shutil.which("cargo"):
        return None
    dll = ROOT / "core/target/x86_64-pc-windows-gnu/release/knuckle_core.dll"
    src = list((ROOT / "core/src").glob("*.rs")) + [ROOT / "core/Cargo.toml"]
    if not dll.exists() or dll.stat().st_mtime < max(f.stat().st_mtime for f in src):
        t0 = time.time()
        r = subprocess.run(["cargo", "build", "--release", "-j", "4", "--lib", "--target", "x86_64-pc-windows-gnu"], cwd=ROOT / "core", capture_output=True, text=True)
        if r.returncode:
            log("Windows build failed: " + r.stderr[-400:]); return None
        dll.touch()
        log(f"Windows library built in {time.time() - t0:.0f} s")
    return dll


def fmu(P: dict[str, Sourced], path: Path, title: str, log) -> dict:
    """FMI 2.0 co-simulation. Inputs iq_ref or vq (choose with `mode`) and tau_ext; outputs are the signals of the plant."""
    from xml.sax.saxutils import quoteattr as qa
    keys = PLANT_KEYS + core.EXTRA_KEYS
    vals = {k: P[k].value for k in keys}
    guid = "{" + hashlib.sha256(json.dumps([MODEL_VERSION, vals]).encode()).hexdigest()[:32] + "}"
    si = {"V": "kg='1' m='2' s='-3' A='-1'", "A": "A='1'", "N.m": "kg='1' m='2' s='-2'", "rad": "rad='1'", "rad/s": "rad='1' s='-1'", "degC": "K='1' offset='273.15'",
          "W": "kg='1' m='2' s='-3'", "s": "s='1'", "ohm": "kg='1' m='2' s='-3' A='-2'", "H": "kg='1' m='2' s='-2' A='-2'", "N.m/A": "kg='1' m='2' s='-2' A='-1'", "kg.m2": "kg='1' m='2'",
          "N.m.s/rad": "kg='1' m='2' s='-1' rad='-1'", "1/K": "K='-1'", "N.m/rad": "kg='1' m='2' s='-2' rad='-1'", "kg": "kg='1'", "m": "m='1'", "m/s2": "m='1' s='-2'",
          "J/K": "kg='1' m='2' s='-2' K='-1'", "K/W": "K='1' kg='-1' m='-2' s='3'", "Hz": "s='-1'", "bit": ""}
    fix = {"Nm": "N.m", "Nm/A": "N.m/A", "kg m2": "kg.m2", "Nm s/rad": "N.m.s/rad", "Nm/rad": "N.m/rad"}
    unit = lambda u: f" unit={qa(fix.get(u, u))}" if u else ""
    V, outs = [], []

    def var(name, vr, attrs, body, desc):
        V.append(f'  <ScalarVariable name={qa(name)} valueReference="{vr}" {attrs} description={qa(desc)}>{body}</ScalarVariable>'); return len(V)
    inp = 'causality="input" variability="continuous"'
    var("iq_ref", 0, inp, f'<Real start="0"{unit("A")}/>', "Motor current reference (phase amplitude), used when mode = 0")
    var("vq", 1, inp, f'<Real start="0"{unit("V")}/>', "Motor voltage (phase amplitude), used when mode = 1")
    var("tau_ext", 2, inp, f'<Real start="0"{unit("Nm")}/>', "Torque on the arm from outside, positive towards +q")
    for i, (k, (d, u)) in enumerate(SIGNALS.items()):
        if k != "t":
            name = "vq_applied" if k == "vq" else k
            outs.append(var(name, SIG_VR + i, 'causality="output" variability="continuous" initial="calculated"', f"<Real{unit(u)}/>", d))
    for i, k in enumerate(keys):
        var(k, FMU_REAL_VR + i, 'causality="parameter" variability="tunable" initial="exact"', f'<Real start="{vals[k]!r}"{unit(TITLES[k][1])}/>', f"{TITLES[k][0]} [{P[k].confidence}]")
    fixed = 'causality="parameter" variability="fixed" initial="exact"'
    var("q0", 200, fixed, f'<Real start="0"{unit("rad")}/>', "Start angle, 0 = hanging down")
    var("w0", 201, fixed, f'<Real start="0"{unit("rad/s")}/>', "Start speed")
    var("mode", 300, 'causality="parameter" variability="tunable" initial="exact"', '<Integer start="0" min="0" max="1"/>', "0: iq_ref drives the inner current loop. 1: vq drives the winding")
    var("seed", 301, fixed, '<Integer start="0"/>', "0: gear centred in its play. Other values draw the start position in the play and the sensor phases")
    units = "\n".join(f"  <Unit name={qa(u)}><BaseUnit {b}/></Unit>" if b else f"  <Unit name={qa(u)}/>" for u, b in si.items())
    un = "".join(f'<Unknown index="{i}"/>' for i in outs)
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<fmiModelDescription fmiVersion="2.0" modelName={qa(title)} guid="{guid}" version="{MODEL_VERSION}" generationTool="KnuckleSandwich"
  description="Printed robot joint: motor, inner current loop, reducer with play and friction, arm, two thermal nodes, encoders. Phase-amplitude convention: torque = Kt iq." numberOfEventIndicators="0">
<CoSimulation modelIdentifier="knuckle" canHandleVariableCommunicationStepSize="true" canGetAndSetFMUstate="true" canBeInstantiatedOnlyOncePerProcess="false"/>
<UnitDefinitions>
{units}
</UnitDefinitions>
<DefaultExperiment startTime="0" stopTime="3" stepSize="0.001"/>
<ModelVariables>
""" + "\n".join(V) + f"""
</ModelVariables>
<ModelStructure><Outputs>{un}</Outputs><InitialUnknowns>{un}</InitialUnknowns></ModelStructure>
</fmiModelDescription>
"""
    dll = windows_dll(log)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        def add(name, data):                                            # fixed dates: same inputs give the same file
            i = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0)); i.compress_type = zipfile.ZIP_DEFLATED; i.external_attr = 0o755 << 16
            z.writestr(i, data)
        add("modelDescription.xml", xml)
        add("resources/plant.txt", f"guid {guid}\n" + "".join(f"{k} {vals[k]!r}\n" for k in keys))
        add("binaries/linux64/knuckle.so", core.build().read_bytes())
        if dll:
            add("binaries/win64/knuckle.dll", dll.read_bytes())
    # validate, then drive it from FMPy and compare with the library called directly
    from fmpy import simulate_fmu
    from fmpy.validation import validate_fmu
    problems = validate_fmu(str(path))
    n = 1500
    t = np.arange(n) * 1e-3
    u = 0.6 * vals["i_peak"] * np.sin(2 * np.pi * 1.7 * t)
    sig = np.array(list(zip(t, u)), dtype=[("time", float), ("iq_ref", float)])
    r = simulate_fmu(str(path), stop_time=n * 1e-3, step_size=1e-3, output_interval=1e-3, input=sig, output=["q", "iq", "Tw"], start_values={"q0": 0.2}, fmi_type="CoSimulation")
    s = core.Sim(vals); s.reset(0.2)
    o = s.run(iq_ref=np.interp(t, t, u))
    m = min(len(r) - 1, n)
    diff = float(np.abs(r["q"][1:m + 1] - o["q"][:m]).max())
    symbols = None
    if dll and shutil.which("x86_64-w64-mingw32-objdump"):
        dump = subprocess.run(["x86_64-w64-mingw32-objdump", "-p", str(dll)], capture_output=True, text=True).stdout
        symbols = len(set(re.findall(r"\bfmi2\w+", dump)))
    return dict(problems=problems, max_angle_diff_rad=diff, win64=bool(dll), win64_fmi_functions=symbols, size_bytes=path.stat().st_size, guid=guid)


# ------------------------------------------------------------------------------------------------ what the joint can do, in simulation
def ability(p: dict) -> dict:
    """Peak torque: load rises until the arm stops at the peak current. Speed: free run against the continuous torque.
    Heating: the two thermal nodes at the continuous torque."""
    q = {**p, "g": 0.0, "payload_m": 0.3}
    s = core.Sim(q); s.reset(0.0, 2.0)
    n = 6000
    load = np.linspace(0, p["Kt"] * p["i_peak"] * p["ratio"] * 1.1, n)
    o = s.run(iq_ref=p["i_peak"], tau_ext=-load, n=n)
    stop = np.argmax(o["w"][500:] <= 0.0) + 500
    peak = float(load[stop])
    return dict(torque_peak_nm=peak)


def no_load_rpm_per_volt(p: dict) -> float:
    s = core.Sim({**p, "tc_rotor": 0, "b_rotor": 0, "tc_out": 0, "ts_out": 0, "b_out": 0, "eta": 1.0, "payload_m": 0, "arm_m": 0})
    s.run(vq=p["v_bus"] / math.sqrt(3), n=4000)
    return s.get().wm * 60 / math.tau / p["v_bus"]


def speed_at(p: dict, load: float) -> float:
    s = core.Sim({**p, "g": 0.0})
    return float(s.run(iq_ref=p["i_peak"], tau_ext=-load, n=4000)["w"][-200:].mean())


def heating(p: dict, torque: float) -> dict:
    """Holding a torque that moves slowly upwards: current from the friction model, then the thermal nodes in closed form steps."""
    i = ((torque + p["tc_out"]) / p["eta"] / p["ratio"] + p["tc_rotor"]) / p["Kt"]
    tw = th = p["T_amb"]; dt, t, hit = 1.0, 0.0, None
    while t < 4 * 3600:
        rw = p["R"] * (1 + p["alpha_cu"] * (tw - 20))
        f = (tw - th) / p["R_wh"]
        tw, th = tw + dt * (1.5 * rw * i * i - f) / p["C_w"], th + dt * (f + 1.5 * p["R_ext"] * i * i - (th - p["T_amb"]) / p["R_ha"]) / p["C_h"]
        t += dt
        if hit is None and (tw > p["T_w_max"] or th > p["T_h_max"]):
            hit = t
        if tw > 400:
            break
    return dict(i_a=i, tw_c=tw, th_c=th, limit_after_s=hit)


def power_gap(p: dict) -> float:
    s = core.Sim(p); s.reset(0.4, seed=3)
    e0 = s.energy(); t = np.arange(4000) * 1e-3
    s.run(iq_ref=0.75 * p["i_peak"] * np.sin(2 * np.pi * 1.7 * t), tau_ext=0.4 * np.sin(5 * t))
    e = s.energy()
    st = sum(e[k] - e0[k] for k in ("kinetic", "height", "spring", "field"))
    return abs(e["elec_in"] + e["external_in"] - e["copper"] - e["friction"] - e["flank_damping"] - st) / (abs(e["elec_in"]) + abs(e["external_in"]))


# ------------------------------------------------------------------------------------------------ the stage
@graph.stage("plant", deps=("size", "layout", "mechanics", "electronics"), uses=("requirements", "params:plant."),
             files=("core/src/*.rs", "core/Cargo.toml", "core/modelica/*.mo", "knuckle/recipes/joint/sim.py", "library/motors.json", "library/modules.json", "library/materials.json"))
def plant_stage(ctx):
    core.build()
    P, dep, notes = derive(ctx)
    for n in notes:
        ctx.log("assumed: " + n)
    ctx.dump("plant.json", Plant(params=P))
    p = {k: v.value for k, v in P.items()}
    title = ctx.intent.title or ctx.intent.name
    lay = _maybe(ctx, "layout/layout.json") or {}
    pred = ctx.load("size/sizing.json")["predicted"]
    (ctx.out / "joint.xml").write_text(mjcf(p, lay.get("od_mm") or pred.get("od_mm", 90), lay.get("length_mm") or pred.get("length_mm", 96), title))
    (ctx.out / "Joint.mo").write_text(modelica(p, title))
    cc = crosscheck(p, ctx.log)
    F = fmu(P, ctx.out / "knuckle.fmu", title, ctx.log)
    cc["fmu"] = F
    ctx.log(f"FMU: {len(F['problems'])} validator problems, Windows library {'included' if F['win64'] else 'missing'}")
    kv, gap, ab, req = no_load_rpm_per_volt(p), power_gap(p), ability(p), ctx.intent.requirements
    w, heat = speed_at(p, req.torque_cont_nm), heating(p, req.torque_cont_nm)
    cc["ability"] = {**ab, "speed_at_cont_torque_rad_s": w, "no_load_rpm_per_v": kv, "power_gap": gap, "heating_at_cont_torque": heat, "assumed": notes}
    ctx.dump("crosscheck.json", cc)

    C = []

    def check(cid, dom, ttl, v, lim, unit, sense, method, conf="calculated", ents=(), ev="crosscheck.json", warn=0.1):
        m = None if lim is None or v is None or sense == "info" else ((lim - v) / abs(lim) if sense == "max" else (v - lim) / abs(lim))
        st = "unknown" if v is None else "pass" if m is None else "fail" if m < 0 else "warn" if m < warn else "pass"
        C.append(Check(id=cid, domain=dom, title=ttl, value=v, limit=lim, unit=unit, sense=sense, status=st, margin=m, method=method, confidence=conf, entities=list(ents), evidence=ev))

    worst = lambda ref: max((d["diff"]["q"]["rms"] for s in cc["scenarios"] if s["judged"] for n, d in s["referees"].items() if n == ref and "diff" in d), default=None)
    complete = lambda ref, n: sum("diff" in s["referees"].get(ref, {}) for s in cc["scenarios"] if s["judged"]) >= n
    lsb = math.tau / 2 ** p["enc_out_bits"] * 1e3
    pid = lambda *k: [f"param:plant.{x}" for x in k]
    mo, mj = worst("openmodelica"), worst("mujoco")
    # every other signal too, relative to how far it moves in that run (or 1 unit if it hardly moves)
    rel = max((d["rms"] / max(d["range"], 1.0) for s in cc["scenarios"] if s["judged"] for x in (s["referees"].get("openmodelica", {}).get("diff") or {}).values() for d in [x]), default=None)
    check("check:model.openmodelica", "model", "Simulation agrees with OpenModelica", mo * 1e3 if mo is not None and complete("openmodelica", 4) else None, lsb, "mrad", "max",
          "Largest rms angle difference over four test runs, against one count of the output encoder. OpenModelica solves the same equations with events and error control. A fifth run over the tipping point is shown but not counted, "
          "because tiny differences grow by themselves there.", ents=pid("tc_out", "backlash", "k_out", "Kt"))
    check("check:model.openmodelica_all", "model", "Currents, voltages, speeds and temperatures agree too", rel * 100 if rel is not None else None, 1.0, "%", "max",
          "Worst rms difference of any signal in any run against OpenModelica, as a share of that signal's range.", ents=pid("R", "R_ext", "Kt", "R_wh"))
    check("check:model.mujoco", "model", "Simulation agrees with MuJoCo", mj * 1e3 if mj is not None else None, lsb, "mrad", "max",
          "Largest rms angle difference over two test runs, mechanics only, against one count of the output encoder. Needs MuJoCo's friction constraint at its stiffest setting.", ents=pid("tc_out", "backlash", "J_out", "payload_m"))
    check("check:model.power", "model", "No energy appears or vanishes", gap * 100, 0.5, "%", "max", "Electrical and outside work in, minus heat and stored energy, over a violent four-second run.", ents=pid("Kt", "R", "tc_out"))
    mot = json.loads((LIB / "motors.json").read_text())[ctx.load("size/sizing.json")["motor"]]
    if mot.get("kv"):
        check("check:model.kv", "model", "No-load speed matches the motor's figure", abs(kv / mot["kv"] - 1) * 100, 2.0, "%", "max",
              f"Simulated {kv:.1f} rpm per volt against {mot['kv']} in library/motors.json. Tests the torque constant and the factor 2/3 in the back-EMF.", ents=pid("Kt", "v_bus"))
    check("check:model.fmu", "model", "FMU passes the FMI validator", float(len(F["problems"])), 0.5, "problems", "max",
          "FMPy validator, then the same run through the FMU and directly: largest angle difference " + f"{F['max_angle_diff_rad']:.1e} rad. "
          + ("The Windows library is included and exports the FMI functions, but it has not been run on Windows." if F["win64"] else "No Windows library: no mingw compiler here."), ev="knuckle.fmu", ents=["file:plant.fmu"])
    if F["max_angle_diff_rad"] > 1e-6:
        C[-1].status = "fail"
    check("check:plant.torque_peak", "mechanical", "Peak torque in simulation", ab["torque_peak_nm"], req.torque_peak_nm, "Nm", "min",
          "Peak current held while the load rises until the arm stops. Friction and gear loss are estimates.", "estimate", ["req:torque_peak_nm"] + pid("i_peak", "Kt", "eta", "tc_out", "ratio"))
    check("check:plant.speed", "mechanical", "Speed while carrying the continuous torque, in simulation", w, req.speed_min_rad_s, "rad/s", "min",
          "Settled speed against the continuous torque at full supply voltage, peak current allowed.", "estimate", ["req:speed_min_rad_s", "req:torque_cont_nm"] + pid("v_bus", "Kt", "ratio", "R"))
    h = heat["limit_after_s"]
    check("check:plant.tw_max_cont", "thermal", "Winding temperature at the continuous torque, in simulation", min(heat["tw_c"], 999.0), p["T_w_max"], "degC", "max",
          f"Two-node thermal model run for up to four hours at {heat['i_a']:.2f} A. " + (f"A temperature limit is reached after {h / 60:.0f} min from cold." if h else f"Housing settles at {heat['th_c']:.0f} degC, limit {p['T_h_max']:.0f}."),
          "estimate", ["req:torque_cont_nm"] + pid("R_wh", "R_ha", "R", "i_cont"))
    ctx.dump("checks.json", [c.model_dump(mode="json") for c in C])

    E = []
    ent = lambda eid, ttl, dom, v=None, u="", note="", conf=None, s="", on=(): E.append(Entity(id=eid, title=ttl, domain=dom, value=v, unit=u, note=note, confidence=conf, source=s, depends_on=list(on)))
    thermal = {"C_w", "R_wh", "C_h", "R_ha", "T_amb", "T_w_max", "T_h_max"}
    elec = {"v_bus", "i_peak", "i_cont", "R", "L", "Kt", "pole_pairs", "alpha_cu", "R_ext", "i_loop_hz", "enc_motor_bits", "enc_out_bits", "enc_delay", "dt_ctrl", "w_filter_s", "enc_motor_err", "enc_out_err", "enc_out_turns"}
    measure = {"tc_rotor", "b_rotor", "tc_out", "ts_out", "eta", "k_out", "backlash", "R_wh", "R_ha"}
    for k, v in P.items():
        r = f" Tried from {v.value * v.rand[0]:.3g} to {v.value * v.rand[1]:.3g} when training and testing controllers." if v.rand else ""
        m = f" Measure it, then set param:plant.{k} in the design." if k in measure and v.confidence == "estimate" else ""
        ent(f"param:plant.{k}", TITLES[k][0], "thermal" if k in thermal else "electrical" if k in elec else "mechanical", v.value, v.unit, (r + m).strip(), v.confidence, v.source, dep[k])
    for k, on in dict(qm=("J_rotor", "Kt"), wm=("Kt", "v_bus", "J_rotor"), w=("k_out", "tc_out", "payload_m"), Tw=("R", "R_wh", "C_w"), Th=("R_ha", "C_h", "R_wh"), tau_out=("Kt", "ratio", "eta", "tc_out"),
                      i_bus=("v_bus", "R", "Kt"), p_loss=("R", "R_ext", "tc_out", "eta"), w_est=("enc_motor_bits", "w_filter_s"), qm_meas=("enc_motor_bits", "enc_motor_err", "enc_delay"),
                      q_meas=("enc_out_bits", "enc_out_err", "enc_delay"), tau_grav=("payload_m", "arm_l", "arm_m")).items():
        ent(f"signal:{k}", SIGNALS[k][0], "model", None, SIGNALS[k][1], "Simulated by the Rust core.", "calculated", "core/src/plant.rs", pid(*on))
    for f, ttl, note in (("joint.xml", "MuJoCo model", "Open with: python -m mujoco.viewer --mjcf=joint.xml"), ("Joint.mo", "Modelica model", "Opens in OpenModelica or Dymola; no library needed."),
                         ("knuckle.fmu", "FMU for Simulink and other tools", "FMI 2.0 co-simulation, 1 ms step. Set mode = 0 for current input, 1 for voltage."),
                         ("crosscheck.json", "Three simulators side by side", "")):
        ent({"joint.xml": "file:plant.mjcf", "Joint.mo": "file:plant.modelica", "knuckle.fmu": "file:plant.fmu", "crosscheck.json": "file:plant.crosscheck"}[f], ttl, "model", f, "", note, "calculated", "knuckle/recipes/joint/stages/plant.py",
            pid("Kt", "ratio", "tc_out", "backlash", "k_out", "payload_m"))
    for c in C:
        ent(c.id, c.title, c.domain, c.value, c.unit, c.method, c.confidence, "crosscheck.json", c.entities)
    ctx.dump("entities.json", [e.model_dump(mode="json") for e in E])
