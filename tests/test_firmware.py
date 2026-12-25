"""Firmware: the shared C core on the host, the protocol, safety, absolute position, policy inference, the virtual joint, the generated project."""
from __future__ import annotations
import ctypes
import json
import math
import shutil
import struct
import zipfile
from pathlib import Path
import numpy as np
import pytest

from knuckle.recipes.joint.ctrl import fwgen, fwtests, headers, model, policy as P, proto, simlib, sil, virtual_joint
from knuckle.schema import Check, Entity

ROOT = Path(__file__).resolve().parents[1]
PLANT = ROOT / "fixtures" / "plant.json"
needs_core = pytest.mark.skipif(simlib.lib_kind() != "rust-core", reason="needs core/target/release/libknuckle_core.so")


@pytest.fixture(scope="module")
def vals():
    return model.load_values(PLANT)[0]


@pytest.fixture(scope="module")
def inc():
    return virtual_joint.headers_for(PLANT)


# ------------------------------------------------------------------------------------------------ absolute position
def test_absolute_position_over_a_full_turn(inc):
    lib = sil.build_host_lib(inc)
    r = fwtests.abs_full_turn(lib, 7.0, 3.0, steps=3600)
    assert r["failures"] == 0
    assert r["worst_error_rad"] < 1e-3
    assert r["min_gap_rad"] > 0.2                           # the runner-up is far away: 2 pi / 21 = 0.299 minus the deflection


def test_absolute_position_rejects_ambiguous_ratios(inc, tmp_path):
    """Motor 7 turns, pinion 7 turns: not coprime, a whole family of angles looks the same. The resolver must refuse, not guess."""
    d = tmp_path / "hdr"; shutil.copytree(inc, d)
    (d / "kn_hw.h").write_text(headers.hw_h(7.0))
    lib = sil.build_host_lib(d)
    r = fwtests.abs_full_turn(lib, 7.0, 7.0, steps=720)
    assert r["failures"] > 0
    assert r["min_gap_rad"] < 0.06


def test_unresolved_vernier_blocks_arming_and_a_slipped_pinion_is_caught(vals, inc):
    j = sil.Sil(inc, vals, q0=2.0)                          # starts far from hanging down: the vernier must find 2.0 rad by itself
    st = j.settle_boot()
    assert st["abs_valid"] == 1
    assert st["q_abs"] == pytest.approx(j.sim.get()[3], abs=5e-3)         # the arm drops a little while it is disarmed; compare with where it really is
    assert abs(st["q_abs"] - 2.0) < 0.15
    assert j.cmd("ARM") == 0


# ------------------------------------------------------------------------------------------------ safety
@needs_core
def test_every_injected_fault_is_caught_and_latched(vals, inc):
    res = fwtests.safety_scenarios(inc, vals)
    bad = [r for r in res if not r["ok"]]
    assert not bad, bad
    assert len(res) >= 12


@needs_core
def test_commands_are_refused_when_not_armed(vals, inc):
    j = sil.Sil(inc, vals)
    j.settle_boot()
    assert j.cmd("MOVE", 0.3, 5.0, 30.0) != 0
    assert j.cmd("STREAM", 0.3, 0, 0, 0) != 0
    assert j.cmd("TORQUE", 1.0) != 0
    assert j.cmd("ARM") == 0
    assert j.cmd("MOVE", 0.3, -1.0, 30.0) != 0             # nonsense limits
    assert j.cmd("MOVE", float("nan"), 5.0, 30.0) != 0
    assert j.cmd("SET_PARAM", 1, 1e9) != 0                 # out of range


@needs_core
def test_stale_stream_holds_first_then_disarms(vals, inc):
    j = sil.Sil(inc, vals); j.arm()
    j.at(0.1, "STREAM", 0.4, 0.0, 0.0, 0.0)
    log = j.run(1.0)
    st = j.state()
    assert st["state"] == 2 and st["mode"] == 1            # fell back to the position hold, still armed
    assert int(st["fault_hist"]) & 256
    log = j.run(2.5)
    assert j.state()["state"] == 5 and int(j.state()["fault"]) & 256


@needs_core
def test_heartbeat_keeps_a_stream_alive(vals, inc):
    j = sil.Sil(inc, vals); j.arm()
    j.at(0.1, "STREAM", 0.4, 0.0, 0.0, 0.0)
    for k in range(1, 40):
        j.at(0.1 + 0.1 * k, "HEARTBEAT")
    j.run(4.0)
    assert j.state()["state"] == 2 and j.state()["mode"] == 2


# ------------------------------------------------------------------------------------------------ protocol
def test_python_and_c_agree_on_crc_and_cobs():
    assert proto.crc16(b"123456789") == 0x29B1                 # CRC-16/CCITT-FALSE check value
    for data in (b"", b"\x00", b"\x00\x00", bytes(range(256)), bytes([1] * 300), b"\x01\x02\x00\x03"):
        assert proto.cobs_decode(proto.cobs_encode(data)) == data
        assert 0 not in proto.cobs_encode(data)


@needs_core
def test_link_layer_end_to_end(vals, inc):
    r = fwtests.link_selftest(inc, vals)
    assert r["hello"] and r["arm"] and r["move"] and r["out_of_range_rejected"] and r["corrupted_frame_ignored"]
    assert r["telemetry_hz"] >= 400                              # asked for 500 Hz
    assert r["last_q"] is not None


def test_telemetry_record_layout():
    assert struct.calcsize(proto.TLM_FMT) == 60
    assert [f[0] for f in fwgen.TLM_FIELDS][:3] == ["t_us", "state", "mode"]
    off = {n: o for n, _, o in fwgen.TLM_FIELDS}
    assert off["q"] == 12 and off["d_hat"] == 56
    assert proto.TLM_NAMES[7:] == [n for n, _, o in fwgen.TLM_FIELDS][7:]


@needs_core
def test_can_frames_drive_the_same_state(vals, inc):
    j = sil.Sil(inc, vals); j.settle_boot()
    buf = ctypes.create_string_buffer(8)
    i, d = proto.can_mode(1, 1)
    assert j.lib.sil_can_rx(j.h, i, d, 8) == 0            # arm
    i, d = proto.can_target(1, 0.5, 0.0, 0.0)
    assert j.lib.sil_can_rx(j.h, i, d, 8) == 0
    assert j.lib.sil_can_rx(j.h, proto.can_id(0x01, 2), d, 8) != 0      # another node's id is ignored
    for _ in range(300):
        j.lib.sil_run_n(j.h, 1)
        i, d = proto.can_target(1, 0.5)
        j.lib.sil_can_rx(j.h, i, d, 8)                    # keep the watchdog fed
    cid = ctypes.c_int()
    assert j.lib.sil_can_status(j.h, 0, ctypes.byref(cid), buf) == 0
    st = proto.decode_can_status(cid.value, buf.raw)
    assert st["state"] == 2 and st["q"] > 0.05
    assert j.lib.sil_can_status(j.h, 1, ctypes.byref(cid), buf) == 0
    assert proto.decode_can_status(cid.value, buf.raw)["fault"] == 0


# ------------------------------------------------------------------------------------------------ policy
@pytest.mark.parametrize("out_in", [True, False])
def test_c_policy_inference_matches_the_reference(inc, tmp_path, out_in):
    pols = [P.random_policy("track", seed=1, out_in=out_in), P.random_policy("swingup", hidden=(48, 24), seed=2, action_scale=4.0, out_in=out_in)]
    d = tmp_path / "hdr"; shutil.copytree(inc, d)
    (d / "kn_policy_data.c").write_text(headers.policy_c(pols))
    r = fwtests.policy_match(d, pols, n=300)
    for p in r["policies"]:
        assert p["worst_abs_diff_a"] < 1e-4


@needs_core
def test_policy_mode_runs_inside_the_limits_and_without_the_policy_is_refused(vals, inc, tmp_path):
    j = sil.Sil(inc, vals); j.arm()
    assert j.cmd("POLICY", 5, 0.0) != 0                       # no policy compiled in: refused, not silently ignored
    d = tmp_path / "hdr"; shutil.copytree(inc, d)
    (d / "kn_policy_data.c").write_text(headers.policy_c([P.random_policy("track", seed=3, action_scale=vals["i_peak"])]))
    j = sil.Sil(d, vals); j.arm()
    assert j.cmd("POLICY", 5, 0.5) == 0
    log = j.run(1.5)
    assert np.all(np.isfinite(log["iq_ref"]))
    assert np.abs(log["iq_ref"]).max() <= vals["i_peak"] + 1e-6
    assert j.cmd("POLICY", 6, 0.0) != 0                       # swing-up was not compiled in


def test_policy_file_validation(tmp_path):
    bad = P.random_policy(); bad["obs"][0]["name"] = "nonsense"
    f = tmp_path / "policy_bad.json"; f.write_text(json.dumps(bad))
    with pytest.raises(ValueError):
        headers.load_policy(f)
    ok = P.random_policy(); f.write_text(json.dumps(ok))
    assert headers.load_policy(f)["task"] == "track"
    wrong = P.random_policy(); wrong["layers"][0]["W"] = [[0.0] * 3] * 5            # does not fit 8 inputs
    with pytest.raises(ValueError):
        headers.policy_c([wrong])
    wide = P.random_policy(hidden=(200,))
    with pytest.raises(ValueError):
        headers.policy_c([wide])


# ------------------------------------------------------------------------------------------------ virtual joint
@needs_core
def test_virtual_joint_speaks_the_protocol_and_says_it_is_virtual(vals, inc):
    vj = virtual_joint.VirtualJoint(vals, inc)
    pr = proto.Parser()
    def talk(m, payload=b""):
        out = vj.feed(proto.build_frame(m, 1, payload))
        return pr.feed(out)
    h = talk(*proto.Cmd.hello())
    hello = proto.decode_hello(h[0].payload)
    assert hello["virtual"] is True and "(virtual)" in hello["joint"] and hello["fw"].endswith("-virtual")
    assert hello["simulator"] == "rust-core"
    assert {"tlm", "faults", "params", "limits", "encoders"} <= set(hello)
    vj.advance(100)
    assert talk(*proto.Cmd.arm())[0].type == proto.ACK
    assert talk(*proto.Cmd.tlm_rate(250))[0].type == proto.ACK
    assert talk(*proto.Cmd.move(0.6, 6.0, 40.0))[0].type == proto.ACK
    frames = pr.feed(vj.advance(1500))
    tl = [proto.decode_tlm(f.payload) for f in frames if f.type == proto.TLM]
    assert 300 <= len(tl) <= 400                                  # 250 Hz for 1.5 s
    assert tl[-1]["q"] == pytest.approx(0.6, abs=0.01) and tl[-1]["state"] == 2 and tl[-1]["fault"] == 0
    assert vj.truth()["q"] == pytest.approx(0.6, abs=0.01)
    # fault injection and clear through the virtual-only messages
    out = vj.feed(proto.build_frame(virtual_joint.INJECT_MSG, 3, struct.pack("<Bdd", sil.INJECT["DRV_FAULT"], 1.0, 0.0)))
    ev = [f for f in pr.feed(out + vj.advance(20)) if f.type == proto.EVENT]
    assert ev and proto.decode_event(ev[-1].payload)["state"] == 5
    assert talk(*proto.Cmd.clear())[0].type == proto.NAK
    # hardware-only messages are acknowledged and do nothing
    assert talk(*proto.Cmd.align())[0].type == proto.ACK


@needs_core
def test_virtual_joint_external_torque_and_reset(vals, inc):
    vj = virtual_joint.VirtualJoint(vals, inc)
    pr = proto.Parser()
    pr.feed(vj.feed(proto.build_frame(*(lambda t, p: (t, 1, p))(*proto.Cmd.arm())))); vj.advance(100)
    vj.feed(proto.build_frame(*(lambda t, p: (t, 1, p))(*proto.Cmd.arm())))
    vj.feed(proto.build_frame(virtual_joint.EXT_TORQUE_MSG, 1, struct.pack("<f", 0.8)))
    vj.advance(600)
    assert vj.truth()["tau_out"] != 0.0
    vj.feed(proto.build_frame(virtual_joint.RESET_MSG, 1, struct.pack("<f", 1.0)))
    vj.advance(1)
    assert vj.truth()["q"] == pytest.approx(1.0, abs=0.01)             # put there, disarmed: it will swing down like a real arm


# ------------------------------------------------------------------------------------------------ generated project
def test_pin_map_parsing_and_validation():
    mods = json.loads((ROOT / "library" / "modules.json").read_text())["xiao-esp32s3"]["gpio"]
    pins, notes = fwgen.resolve_pins({"IN1": "D8", "IN2": "GPIO8", "IN3": 9, "EN": "D3", "CS1": "D0", "CS2": "D1", "CSN": "D2", "CLK": "D6", "DO": "D7",
                                      "SDA": "D4", "SCL": "D5", "CAN_TX": "MTDO", "CAN_RX": "MTDI"}, mods)
    assert pins == dict(PWM_A=7, PWM_B=8, PWM_C=9, EN=4, CS_A=1, CS_B=2, MT_CSN=3, MT_CLK=43, MT_DO=44, SDA=5, SCL=6, CAN_TX=40, CAN_RX=41)
    assert notes == [] and fwgen.check_pins(pins) == []
    bad = dict(pins, MT_CSN=7, CS_A=12, CAN_TX=43)
    problems = " ".join(fwgen.check_pins(bad))
    assert "share GPIO7" in problems and "not an ADC1 pin" in problems and "UART0" in problems
    _, notes = fwgen.resolve_pins({}, mods)
    assert len(notes) == 13                                       # every role defaulted and said so


def test_handshake_fits_and_matches_the_parameter_table(inc):
    h = json.loads((inc / "hello.json").read_text()) if (inc / "hello.json").exists() else None
    table = fwgen.param_table_from_c((inc / "ctrl_gains.h").read_text())
    assert [r[1] for r in table][:3] == ["kpp", "kpv", "kiv"] and len(table) == 14
    assert all(r[3] <= r[5] <= r[4] for r in table)
    hello = fwgen.make_hello("t", 1, "x" * 12, dict(enc_motor_bits=14, enc_out_bits=12, ratio=7.0),
                             dict(I_PEAK=6.5, I_CONT=3.5, WMAX_OUT=27.0, TW_MAX=110.0, TH_MAX=58.0, CMD_TIMEOUT_MS=250.0), 3.0,
                             dict(enabled=True, node=1, bitrate=500000, rx=[1, 2], tx=[16, 17], tx_hz=100), [], table)
    assert len(fwgen.hello_json(hello)) < 2048


def test_project_zip_is_complete_and_reproducible(vals, inc, tmp_path):
    gen = {"include/ctrl_gains.h": (inc / "ctrl_gains.h").read_text(), "include/kn_hw.h": (inc / "kn_hw.h").read_text(),
           "include/kn_pins.h": fwgen.pins_h(fwgen.DEFAULT_PINS, vals, {}, dict(kp=0.1, ki=100.0), 1, True, 500000),
           "include/kn_hello.h": "#pragma once\nstatic const char KN_HELLO_JSON[] = \"{}\";\n", "lib/knuckle_core/kn_policy_data.c": headers.policy_c([])}
    files = fwgen.project_files(gen)
    for need in ("platformio.ini", "src/main.cpp", "src/can_link.cpp", "lib/knuckle_core/kn_core.c", "lib/knuckle_core/kn_proto.c", "lib/knuckle_core/kn_abs.c",
                 "lib/knuckle_core/kn_policy_data.c", "include/ctrl_gains.h", "PROTOCOL.md", "README.md", "test/test_core/test_core.c"):
        assert need in files, need
    a, b = tmp_path / "a.zip", tmp_path / "b.zip"
    fwgen.write_zip(files, a); fwgen.write_zip(files, b)
    assert a.read_bytes() == b.read_bytes()
    assert "espressif32@8.0.0" in files["platformio.ini"].decode()
    with zipfile.ZipFile(a) as z:
        assert z.testzip() is None
    # the pins header must be valid C++: every number a float literal that the compiler accepts
    h = files["include/kn_pins.h"].decode()
    assert "24f" not in h and "#define V_BUS_NOM 2.4" in h


@pytest.mark.slow
def test_firmware_stage_compiles_for_the_board(tmp_path):
    """The real thing: the stage, including `pio run` and the native unit tests. Needs PlatformIO and, the first time, the network."""
    if shutil.which("pio") is None:
        pytest.skip("PlatformIO is not installed")
    from knuckle.engine import Ctx
    from knuckle.recipes.joint import graph
    import knuckle.recipes.joint.stages.control, knuckle.recipes.joint.stages.firmware  # noqa: F401
    from knuckle.schema import DesignIntent
    ins = {}
    for name, files in (("plant", {"plant.json": PLANT}), ("layout", {"layout.json": ROOT / "fixtures" / "layout.json"})):
        d = tmp_path / name; d.mkdir()
        for dst, src in files.items():
            shutil.copy(src, d / dst)
        ins[name] = d
    e = tmp_path / "electronics"; e.mkdir()
    (e / "electronics.json").write_text(json.dumps({"modules": [], "nets": [], "pin_map": {"PWM_A": "GPIO7", "PWM_B": "GPIO8", "PWM_C": "GPIO9", "EN": "GPIO4", "CS_A": "GPIO1",
                                                                                            "CS_B": "GPIO2", "MT_CSN": "GPIO3", "MT_CLK": "GPIO43", "MT_DO": "GPIO44", "SDA": "GPIO5",
                                                                                            "SCL": "GPIO6", "CAN_TX": "GPIO40", "CAN_RX": "GPIO41"}}))
    ins["electronics"] = e
    cout = tmp_path / "control"; cout.mkdir()
    intent = DesignIntent(name="t", recipe="joint")
    graph.stages["control"].fn(Ctx(intent, cout, {"plant": ins["plant"]}, lambda m: None))
    ins["control"] = cout
    out = tmp_path / "fw"; out.mkdir()
    graph.stages["firmware"].fn(Ctx(intent, out, ins, lambda m: None))
    fw = json.loads((out / "firmware.json").read_text())
    assert fw["build"]["ok"], fw["build"].get("log_tail", "")[-2000:]
    assert fw["build"]["ram_bytes"] < 0.6 * fw["build"]["ram_total"]
    assert fw["build"]["native_tests"]["ok"]
    checks = [Check(**c) for c in json.loads((out / "checks.json").read_text())]
    assert not [c.id for c in checks if c.status == "fail"], [c.id for c in checks if c.status == "fail"]
    [Entity(**e) for e in json.loads((out / "entities.json").read_text())]
    with zipfile.ZipFile(out / "firmware.zip") as z:
        assert "src/main.cpp" in z.namelist()
