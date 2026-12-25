"""Stage `firmware`: a complete PlatformIO project for the XIAO ESP32-S3 joint controller, compiled for real, plus software-in-the-loop evidence.

Writes firmware.zip (project: shared C core, SimpleFOC glue, CAN, USB protocol, unit tests, README, PROTOCOL), firmware.json, checks.json, entities.json
and sil/ (the generated headers the host tests used, so the virtual joint and the studio tools can rebuild the same core).
"""
from __future__ import annotations
import hashlib
import json
import math
from pathlib import Path
import numpy as np
from .. import graph
from knuckle.engine import ROOT
from ..ctrl import design as D, fwgen, fwtests, headers, model, policy as P, runs, sil as S
from knuckle.schema import Check, Entity
from .control import mk_check, PLANT_ID

RAM_LIMIT_PCT, FLASH_LIMIT_PCT = 60.0, 60.0


def _gcd_coprime(a: int, b: int) -> bool:
    return math.gcd(a, b) == 1


@graph.stage("firmware", deps=("plant", "control", "learn", "electronics", "layout"), uses=("requirements", "params:reducer.", "params:firmware."),
             files=("knuckle/recipes/joint/ctrl/*.py", "knuckle/recipes/joint/ctrl/standin/*.c", "firmware/core/*", "firmware/host/*", "firmware/template/**/*",
                    "library/modules.json", "core/src/*.rs"), version="1")
def firmware(ctx):
    req = ctx.intent.requirements
    vals, rand, raw = model.load_values(ctx.path("plant/plant.json"))
    N = vals["ratio"]
    gains_h = ctx.path("control/ctrl_gains.h").read_text()
    ctl = ctx.load("control/control.json")
    layout = ctx.load("layout/layout.json")
    elec = ctx.load("electronics/electronics.json")
    mods = json.loads((ROOT / "library" / "modules.json").read_text())
    xiao = mods["xiao-esp32s3"]["gpio"]
    notes: list[str] = []

    # ---------------------------------------------------------------- hardware facts
    oe = layout.get("output_encoder") or {}
    pin_ratio = float(oe.get("ratio", 0))
    if pin_ratio <= 0:
        raise ValueError("layout.json has no output_encoder.ratio: the absolute position needs the pinion gear ratio")
    if abs(pin_ratio - round(pin_ratio)) > 1e-6 or abs(N - round(N)) > 1e-6:
        raise ValueError(f"absolute position needs integer ratios (motor {N}, pinion {pin_ratio}): output turns must map to whole encoder turns")
    Ri, Ni = int(round(pin_ratio)), int(round(N))
    coprime = _gcd_coprime(Ri, Ni)
    spacing = 2 * math.pi / (Ri * Ni)                      # smallest distance between wrong and right candidate pairs (output rad)
    reducer = str(ctx.param("reducer.type", "planetary"))
    motor_sign = 1 if reducer == "planetary" else -1
    pin_sign = int(ctx.param("firmware.pin_sign", -1))
    node = int(ctx.param("firmware.node_id", 1))
    pins, pin_notes = fwgen.resolve_pins(elec.get("pin_map", {}), xiao)
    notes += pin_notes
    pin_problems = fwgen.check_pins(pins)

    c = ctl["gains"]
    cur = dict(kp=c["cur_kp"]["value"], ki=c["cur_ki"]["value"])
    gains_hash = hashlib.sha256(gains_h.encode()).hexdigest()[:12]
    plant_hash = ctl["design"]["plant_hash"]
    can_on = bool(req.can_bus)
    # the numbers the handshake quotes come from the generated header itself
    cdef = dict(I_PEAK=c["i_peak"]["value"], I_CONT=c["i_cont"]["value"], WMAX_OUT=c["w_max"]["value"], TW_MAX=vals["T_w_max"], TH_MAX=vals["T_h_max"],
                CMD_TIMEOUT_MS=250.0)

    # ---------------------------------------------------------------- policies
    pol_files = sorted(ctx.inputs["learn"].glob("policy_*.json")) if "learn" in ctx.inputs else []
    policies = [headers.load_policy(p) for p in pol_files]
    if not policies:
        notes.append("no policy_*.json from the learn stage: the firmware contains the classical controller only")

    build_id = hashlib.sha256((gains_hash + plant_hash + str([p["task"] for p in policies])).encode()).hexdigest()[:12]
    hello = fwgen.make_hello(ctx.intent.name, node, build_id, vals, cdef, pin_ratio,
                             dict(enabled=can_on, node=node, bitrate=500000, rx=[0x01, 0x02], tx=[0x10, 0x11], tx_hz=100),
                             [p["task"] for p in policies], fwgen.param_table_from_c(gains_h))
    hello_s = fwgen.hello_json(hello)
    if len(hello_s) > 2048:
        raise ValueError(f"handshake JSON is {len(hello_s)} bytes, the frame limit is 2048")

    gen = {
        "include/ctrl_gains.h": gains_h,
        "include/kn_hw.h": headers.hw_h(pin_ratio, node, fwgen.FW_VERSION, motor_sign=motor_sign, pin_sign=pin_sign),
        "include/kn_pins.h": fwgen.pins_h(pins, vals, c, cur, node, can_on, 500000),
        "include/kn_hello.h": "/* GENERATED. Do not edit. */\n#pragma once\nstatic const char KN_HELLO_JSON[] = " + fwgen.c_string(hello_s) + ";\n",
        "lib/knuckle_core/kn_policy_data.c": headers.policy_c(policies),
    }
    files = fwgen.project_files(gen)
    fwgen.write_zip(files, ctx.out / "firmware.zip")

    # ---------------------------------------------------------------- host build of the same core, and its tests
    sil_dir = ctx.out / "sil"
    sil_dir.mkdir()
    (sil_dir / "ctrl_gains.h").write_text(gains_h)
    (sil_dir / "kn_hw.h").write_text(gen["include/kn_hw.h"])
    (sil_dir / "kn_policy_data.c").write_text(gen["lib/knuckle_core/kn_policy_data.c"])
    (sil_dir / "hello.json").write_text(hello_s)
    lib = S.build_host_lib(sil_dir)
    ctx.log("absolute position over a full turn")
    absr = fwtests.abs_full_turn(lib, N * 1.0, pin_ratio)
    ctx.log("safety scenarios")
    safety = fwtests.safety_scenarios(sil_dir, vals)
    ctx.log("protocol self-test")
    link = fwtests.link_selftest(sil_dir, vals)
    ctx.log("closed loop with the shipped headers")
    log = runs.standard_episode(sil_dir, vals)
    smoke = runs.episode_metrics(log)
    pol_res = fwtests.policy_match(sil_dir, policies) if policies else None
    st_size, link_size = __import__("ctypes").c_int(), __import__("ctypes").c_int()
    lib.sil_frame_sizes.argtypes = [__import__("ctypes").POINTER(__import__("ctypes").c_int)] * 2
    lib.sil_frame_sizes(st_size, link_size)

    # ---------------------------------------------------------------- the real build
    try:
        bld = fwgen.build_firmware(files, ctx.log)
    except Exception as e:                       # PlatformIO missing or the network down: report it as a failed check, keep everything else
        bld = dict(ok=False, error=f"{type(e).__name__}: {e}", seconds=0.0, log_tail="")
    ram_pct = 100.0 * bld["ram_bytes"] / bld["ram_total"] if bld.get("ram_total") else None
    flash_pct = 100.0 * bld["flash_bytes"] / bld["flash_total"] if bld.get("flash_total") else None

    # ---------------------------------------------------------------- checks
    n_pass = sum(1 for s in safety if s["ok"])
    ents_fw = ["block:fw.core", "block:fw.safety"]
    nt = bld.get("native_tests") or {}
    checks = [
        mk_check("check:firmware.build", "control", "Firmware compiles for the XIAO ESP32-S3 (pio run)", float(bool(bld["ok"])), 1.0, "bool", "min",
                 f"PlatformIO {bld.get('platform', '')}; {bld.get('error', '')}".strip(), confidence="measured", entities=ents_fw, evidence="firmware.json#build"),
        mk_check("check:firmware.ram", "control", "RAM used by the firmware", ram_pct, RAM_LIMIT_PCT, "%", "max",
                 "static RAM reported by the linker, share of the ESP32-S3's 320 KB data RAM; leaves room for Wi-Fi-free runtime heap and stacks", confidence="measured",
                 entities=ents_fw, evidence="firmware.json#build"),
        mk_check("check:firmware.flash", "control", "Flash used by the firmware", flash_pct, FLASH_LIMIT_PCT, "%", "max",
                 "application size reported by the linker against the default app partition", confidence="measured", entities=ents_fw, evidence="firmware.json#build"),
        mk_check("check:firmware.native_tests", "control", "Unit tests of the shared C core pass (pio test -e native)", None if not nt else float(bool(nt.get("ok"))), 1.0, "bool", "min",
                 "four Unity tests: absolute position over a turn, frame round trip, boot is disarmed, overcurrent latches", confidence="measured", entities=ents_fw),
        mk_check("check:firmware.abs_position", "control", "Absolute output angle resolved at every angle of a full turn", float(absr["failures"]), 0.0, "angles", "max",
                 f"{absr['angles']} angles with the reducer deflection up to {absr['deflection_rad']:.2f} rad between the encoders; ratios {Ni} and {Ri} must be coprime",
                 confidence="calculated", entities=["block:fw.abs_pos", PLANT_ID("ratio"), PLANT_ID("enc_motor_bits"), PLANT_ID("enc_out_bits")], evidence="firmware.json#sil.abs_full_turn"),
        mk_check("check:firmware.abs_margin", "control", "Gap between the right and the next best vernier candidate", absr["min_gap_rad"], 0.06, "rad", "min",
                 "smallest runner-up distance over a full turn; must exceed the acceptance radius", confidence="calculated", entities=["block:fw.abs_pos"],
                 evidence="firmware.json#sil.abs_full_turn"),
        mk_check("check:firmware.abs_error", "control", "Absolute angle error of the vernier", absr["worst_error_rad"], 2e-3, "rad", "max",
                 "worst difference between the resolved and the true output angle (single precision)", entities=["block:fw.abs_pos"], evidence="firmware.json#sil.abs_full_turn"),
        mk_check("check:firmware.ratios_coprime", "control", "Motor and pinion ratios are coprime", float(coprime), 1.0, "bool", "min",
                 f"gcd({Ni}, {Ri}) = {math.gcd(Ni, Ri)}; coprime ratios make (pinion angle, motor angle) unique over one output turn",
                 entities=["block:fw.abs_pos", PLANT_ID("ratio")]),
        mk_check("check:firmware.safety", "control", "Injected faults are caught and latched", n_pass / len(safety), 1.0, "fraction", "min",
                 f"{len(safety)} scenarios against the physics core: encoder loss, frozen or slipped encoder, over-current, driver fault, bus voltage, stale command, "
                 "ambient over the housing limit, blocked arm, disarmed at boot, clear-fault handshake", entities=["block:fw.safety"], evidence="firmware.json#sil.safety"),
        mk_check("check:firmware.telemetry_rate", "control", "Telemetry rate the link delivers", link["telemetry_hz"], 200.0, "Hz", "min",
                 "frames received in a 2 s software-in-the-loop run at the 500 Hz setting; 250 Hz is the default, 1 kHz the maximum", entities=["block:fw.protocol"], evidence="firmware.json#sil.link"),
        mk_check("check:firmware.protocol", "control", "Handshake, commands, range check and corrupted-frame rejection work through the C link", float(all(
            [link["hello"], link["arm"], link["move"], link["out_of_range_rejected"], link["corrupted_frame_ignored"]])), 1.0, "bool", "min",
                 "C protocol layer driven by the Python codec", entities=["block:fw.protocol"], evidence="firmware.json#sil.link"),
        mk_check("check:firmware.closed_loop", "control", "Shipped headers: 0.8 rad move settles and holds", abs(smoke["err_rest1_rad"]), 5e-3, "rad", "max",
                 "same standard episode as the control stage, rebuilt from the headers in this firmware", entities=ents_fw, evidence="firmware.json#sil.closed_loop"),
        mk_check("check:firmware.pins", "electrical", "Pin assignment is valid for the ESP32-S3 and the driver", float(len(pin_problems)), 0.0, "problems", "max",
                 "; ".join(pin_problems) or "no duplicates, current-sense pins on ADC1, CAN not on the UART0 TX pin", entities=["module:driver"], evidence="firmware.json#pins"),
        mk_check("check:firmware.handshake_size", "control", "Handshake JSON fits the frame", float(len(hello_s)), 2048.0, "bytes", "max", "length of the JSON the joint sends for HELLO",
                 entities=["block:fw.protocol"]),
    ]
    if pol_res:
        worst = max(p["worst_abs_diff_a"] for p in pol_res["policies"])
        checks.append(mk_check("check:firmware.policy_match", "learning", "C policy inference equals the reference network", worst, 1e-4, "A", "max",
                               "largest difference over 400 random observations per policy, single precision against double", entities=["block:fw.policy"], evidence="firmware.json#sil.policy"))
    # honest, non-failing notes about what has not been proven
    warn = lambda id, title, text, ents: Check(id=id, domain="control", title=title, value=None, limit=None, unit="", sense="info", status="warn", method=text,
                                               confidence="estimate", entities=ents)
    checks.append(warn("check:firmware.not_on_hardware", "Never run on a board", "compiled and tested on the host against the physics core; SimpleFOC's current sense, MT6701 "
                       "frame decoding, TWAI and the AS5600 reads are untested on real hardware", ents_fw))
    checks.append(warn("check:firmware.vbus_unmonitored", "Bus voltage is not measured", "all eleven XIAO pins are in use (research check): bus limits are enforced only if the host sends "
                       "the supply voltage in HEARTBEAT; without that, only the driver's own under/over-voltage protection (about 34 V) is left", ["module:driver"]))

    # ---------------------------------------------------------------- entities
    E = []
    E.append(Entity(id="block:fw.core", title="Control core (C)", domain="control", note="estimator, cascade, limits, thermal model, policy, identification: the same C on the board and in the simulator",
                    confidence="calculated", depends_on=["block:ctrl.vel_loop", "block:ctrl.pos_loop", "block:ctrl.observer", "block:ctrl.limits"]))
    E.append(Entity(id="block:fw.safety", title="Safety state machine", domain="control", confidence="calculated",
                    note="disarmed at boot; latches over-current, over-temperature, encoder faults, stall, stale command, bus voltage; clear needs the cause gone",
                    depends_on=[PLANT_ID("i_peak"), PLANT_ID("T_w_max"), PLANT_ID("T_h_max")]))
    E.append(Entity(id="block:fw.abs_pos", title="Absolute position from pinion and motor encoder", domain="control", confidence="calculated", value=absr["min_gap_rad"], unit="rad",
                    note=f"motor {Ni} turns and pinion {Ri} turns per output turn; unique over a full turn", depends_on=[PLANT_ID("ratio"), "block:ctrl.abs_pos"]))
    E.append(Entity(id="block:fw.protocol", title="USB and CAN protocol", domain="control", confidence="calculated", note="COBS frames with CRC16, JSON handshake, 60 byte telemetry at 250 Hz by default",
                    depends_on=["block:fw.core"]))
    if policies:
        E.append(Entity(id="block:fw.policy", title="Learned policy in C", domain="control", confidence="calculated", depends_on=["block:fw.core"]))
    for role, gpio in pins.items():
        E.append(Entity(id=f"pin:fw.{role}", title=f"{role.replace('_', ' ').title()} pin", domain="electrical", value=gpio, unit="GPIO", confidence="estimate", depends_on=["module:driver"],
                        note="from electronics.json pin_map" if not any(role in n for n in pin_notes) else "default: not in the pin map"))
    E.append(Entity(id="file:firmware.zip", title="Firmware project (PlatformIO)", domain="control", confidence="calculated", depends_on=["block:fw.core", "block:fw.protocol", "param:ctrl.vel_kp"]))
    for ck in checks:
        E.append(Entity(id=ck.id, title=ck.title, domain=ck.domain, value=ck.value, unit=ck.unit, confidence=ck.confidence, depends_on=list(ck.entities)))

    out = dict(
        build=bld, sil=dict(abs_full_turn=absr, safety=safety, link=link, closed_loop=smoke, policy=pol_res, physics_library=log.get("lib_kind")),
        protocol=dict(version=1, handshake=hello, handshake_bytes=len(hello_s), telemetry_default_hz=250, telemetry_max_hz=1000, doc="PROTOCOL.md inside the zip"),
        pins=pins, pin_problems=pin_problems, hardware=dict(pin_ratio=pin_ratio, motor_ratio=N, reducer=reducer, motor_sign=motor_sign, pin_sign=pin_sign, node=node, can=can_on),
        policies=[p["task"] for p in policies], build_id=build_id, gains_hash=gains_hash,
        state_bytes=dict(kn_t=st_size.value, kn_link_t=link_size.value),
        files={k: len(v) for k, v in sorted(files.items())}, notes=notes + [
            "pin sign and reducer direction default to external-mesh pinion (-1) and planetary (+1); a wrong sign shows up as the vernier not resolving at boot",
            "MT6701 status bits are not used for validity (only the CRC): their bit order was not verified against hardware",
            "bus voltage cannot be measured on this pin map (no ADC pin left)"])
    ctx.dump("firmware.json", headers.clean(out))
    ctx.dump("checks.json", [ck.model_dump(mode="json") for ck in checks])
    ctx.dump("entities.json", [e.model_dump(mode="json") for e in E])
    ctx.log(f"firmware: {sum(c.status == 'pass' for c in checks)} of {len(checks)} checks pass; RAM {ram_pct and round(ram_pct, 1)} %, flash {flash_pct and round(flash_pct, 1)} %")
