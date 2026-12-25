"""Software-in-the-loop tests of the firmware core, shared by the firmware stage and the pytest files.
Everything here runs the firmware's own C (firmware/core) compiled for the host."""
from __future__ import annotations
import ctypes
import json
import math
import numpy as np
from . import sil as S, proto, policy as P, runs
from .sil import Sil


def abs_full_turn(lib, n_ratio_motor: float, n_ratio_pin: float, steps=7200, deflections=(-0.03, 0.0, 0.03)) -> dict:
    """Resolve the absolute output angle from (pinion, motor) single-turn readings over a full output turn, with the reducer
    deflection (output angle units) between the two encoders. Counts angles that fail, the worst error and the smallest runner-up gap."""
    q = ctypes.c_double(); j = ctypes.c_int(); r = ctypes.c_double(); g = ctypes.c_double()
    bad, worst, min_gap, n = 0, 0.0, 1e9, 0
    for i in range(steps):
        qt = -math.pi + 2 * math.pi * i / steps
        for d in deflections:
            th_m = math.fmod((qt + d) * n_ratio_motor, 2 * math.pi) % (2 * math.pi)
            th_p = math.fmod(qt * n_ratio_pin, 2 * math.pi) % (2 * math.pi)
            ok = lib.sil_abs_resolve(th_m, th_p, ctypes.byref(q), ctypes.byref(j), ctypes.byref(r), ctypes.byref(g))
            e = abs((q.value - qt + math.pi) % (2 * math.pi) - math.pi)
            n += 1
            if not ok or e > 2e-3:
                bad += 1
            worst = max(worst, e); min_gap = min(min_gap, g.value)
    return dict(angles=n, failures=bad, worst_error_rad=worst, min_gap_rad=min_gap, deflection_rad=max(abs(d) for d in deflections))


FAULT_BIT = {n: 1 << i for i, n in enumerate(S.FAULTS)}


def _fresh(inc, vals, **kw):
    j = Sil(inc, vals, **kw)
    return j


def safety_scenarios(inc, vals) -> list[dict]:
    """Inject each fault the safety state machine claims to handle and check the reaction: latched fault, state FAULT, zero current."""
    out = []

    def run(name, expect, setup, seconds, armed=True, move=None):
        j = _fresh(inc, vals)
        pre = setup(j) if setup else None
        if pre == "pre-boot":
            pass
        if armed:
            j.settle_boot()
            e = j.cmd("ARM")
            if e:
                out.append(dict(name=name, expect=expect, ok=False, detail=f"could not arm: {e}")); return
        if move:
            move(j)
        log = j.run(seconds)
        st = j.state()
        fb = FAULT_BIT[expect]
        ok = bool(int(st["fault"]) & fb) and int(st["state"]) == 5 and abs(log["iq_ref"][-1]) < 1e-9
        out.append(dict(name=name, expect=expect, ok=ok, fault=int(st["fault"]), faults=S.fault_names(int(st["fault"])), state=S.STATE_NAMES[int(st["state"])],
                        iq_ref_at_end=float(log["iq_ref"][-1])))

    run("motor encoder invalid for 20 ms", "motor_encoder", lambda j: j.at(0.3, "M_OK", 0), 0.6)
    run("pinion encoder invalid for 20 ms", "output_encoder", lambda j: j.at(0.3, "P_OK", 0), 0.6)
    run("pinion reading frozen while moving", "encoder_mismatch", lambda j: (j.at(0.3, "MOVE", 1.0, 6.0, 40.0), j.at(0.35, "FREEZE_P", 1)), 2.0)
    run("pinion slips by 0.5 rad", "abs_unresolved", lambda j: j.at(0.3, "SLIP_P", 0.5), 1.5)
    run("motor encoder jumps by 0.7 rad (motor turns)", "encoder_mismatch", lambda j: j.at(0.3, "SLIP_M", 0.7), 1.0)
    run("current sensor reads +20 A", "overcurrent", lambda j: j.at(0.3, "IQ_BIAS", 20.0), 0.5)
    run("driver reports a fault", "driver", lambda j: j.at(0.3, "DRV_FAULT", 1), 0.5)
    run("bus voltage collapses to 10 V", "vbus_low", lambda j: j.at(0.3, "VBUS", 1, 10.0), 0.6)
    run("bus voltage rises to 33 V", "vbus_high", lambda j: j.at(0.3, "VBUS", 1, 33.0), 0.6)
    run("stream command goes silent", "stale_command", lambda j: j.at(0.2, "STREAM", 0.3, 0.0, 0.0, 0.0), 3.0)
    run("ambient above the housing limit", "housing_overtemp", lambda j: j.cmd("SET_PARAM", 8, min(100.0, vals["T_h_max"] + 3.0)), 0.5, armed=False)
    run("both encoders frozen, target far away (a jam looks the same)", "stall", lambda j: (j.at(0.3, "MOVE", 2.0, 6.0, 40.0), j.at(0.31, "FREEZE_M", 1), j.at(0.31, "FREEZE_P", 1)), 6.0)
    # not a fault: arming is refused until the vernier resolved, and the joint is disarmed at boot
    j = _fresh(inc, vals)
    e_early = j.cmd("ARM")
    log = j.run(0.01)
    boot = j.state()
    out.append(dict(name="disarmed at boot, ARM refused before the vernier resolves", expect="none", ok=(e_early != 0 and int(boot["state"]) in (0, 1) and abs(log["iq_ref"]).max() == 0.0),
                    state=S.STATE_NAMES[int(boot["state"])], arm_error=e_early))
    # a fault needs CLEAR, and CLEAR is refused while the cause persists
    j = _fresh(inc, vals); j.settle_boot(); j.cmd("ARM")
    j.at(0.1, "DRV_FAULT", 1); j.run(0.3)
    refused = j.cmd("CLEAR") != 0
    j.cmd("DRV_FAULT", 0); j.run(0.05)
    cleared = j.cmd("CLEAR") == 0
    j.run(0.05)                                            # the vernier must have been good for a while before arming is allowed
    rearm = j.cmd("ARM") == 0
    out.append(dict(name="fault latches; CLEAR refused while the cause persists; works after", expect="none", ok=bool(refused and cleared and rearm),
                    refused_while_present=refused, cleared=cleared, rearmed=rearm))
    return out


def link_selftest(inc, vals) -> dict:
    """HELLO, a MOVE and telemetry through the C link layer, decoded with the Python codec."""
    j = Sil(inc, vals)
    hello = (j_json := getattr(j, "hello_json", None)) or "{}"
    buf = ctypes.create_string_buffer(8192)
    j.settle_boot()
    cap = ctypes.sizeof(buf)
    pr = proto.Parser()
    def talk(mtype, payload=b"", hello_json="{}"):
        f = proto.build_frame(mtype, 1, payload)
        n = j.lib.sil_rx(j.h, f, len(f), buf, cap, hello_json.encode())
        return pr.feed(buf.raw[:n])
    r = talk(*proto.Cmd.hello(), hello_json='{"proto":1,"selftest":true}')
    h_ok = bool(r) and r[0].type == proto.HELLO_R and proto.decode_hello(r[0].payload)["selftest"]
    r = talk(*proto.Cmd.arm())
    arm_ok = bool(r) and r[0].type == proto.ACK
    r = talk(*proto.Cmd.move(0.4, 6.0, 40.0))
    move_ok = bool(r) and r[0].type == proto.ACK
    r = talk(*proto.Cmd.set_param(0, 9999.0))
    range_nak = bool(r) and r[0].type == proto.NAK and r[0].payload[1] == 2
    r = talk(*proto.Cmd.tlm_rate(500))
    n_tlm = 0
    for _ in range(2000):
        j.lib.sil_run_n(j.h, 1)
        n = j.lib.sil_link_tick(j.h, buf, cap)
        for fr in pr.feed(buf.raw[:n]):
            if fr.type == proto.TLM:
                d = proto.decode_tlm(fr.payload); n_tlm += 1
    # garbage and a corrupted frame must be dropped, not executed
    f = bytearray(proto.build_frame(proto.DISARM, 2)); f[2] ^= 0x55
    n = j.lib.sil_rx(j.h, bytes(f), len(f), buf, cap, b"{}")
    still_armed = int(j.state()["state"]) == 2
    return dict(hello=h_ok, arm=arm_ok, move=move_ok, out_of_range_rejected=range_nak, telemetry_frames_in_2s=n_tlm,
                telemetry_hz=n_tlm / 2.0, corrupted_frame_ignored=bool(still_armed and n == 0), last_q=d["q"] if n_tlm else None)


def policy_match(inc, policies: list[dict], n=400, seed=0) -> dict:
    """The C inference against the numpy reference on random observations, per policy."""
    lib = S.build_host_lib(inc)
    rng = np.random.default_rng(seed)
    out = []
    assert lib.sil_n_policies() == len(policies), (lib.sil_n_policies(), len(policies))
    for idx, pol in enumerate(policies):
        worst = 0.0
        for _ in range(n):
            obs = dict(cos_q=rng.uniform(-1, 1), sin_q=rng.uniform(-1, 1), w=rng.normal(0, 5), q_err=rng.uniform(-3.1, 3.1), w_ref=rng.normal(0, 3),
                       iq_prev=rng.uniform(-6.5, 6.5), tw_norm=rng.uniform(0, 1), qm_lag=rng.normal(0, 0.02))
            vec = (ctypes.c_double * 8)(*[obs[k] for k in P.OBS_NAMES])
            c = lib.sil_policy_eval(idx, vec)
            ref = P.forward(pol, obs)
            worst = max(worst, abs(c - ref))
        out.append(dict(task=pol["task"], worst_abs_diff_a=worst, samples=n, action_scale=pol["action_scale"]))
    return dict(policies=out)
