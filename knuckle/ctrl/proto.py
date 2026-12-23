"""Host side of the joint protocol (firmware/template/PROTOCOL.md): framing, commands, telemetry decoding.

Used by the virtual joint, the tests and the studio's bridge. The C side is firmware/core/kn_proto.c; the two are tested against each other.
"""
from __future__ import annotations
import json
import struct
from dataclasses import dataclass

PROTO_VERSION = 1
HELLO, ARM, DISARM, CLEAR, MOVE, STREAM, VELOCITY, TORQUE, POLICY, IDLE, HEARTBEAT = 0x01, 0x02, 0x03, 0x04, 0x10, 0x11, 0x12, 0x13, 0x14, 0x15, 0x16
SET_PARAM, GET_PARAM, TLM_CFG, ZERO, IDENT, ALIGN, SAVE, REBOOT = 0x20, 0x21, 0x30, 0x40, 0x41, 0x42, 0x43, 0x44
HELLO_R, ACK, NAK, PARAM_R, TLM, EVENT = 0x81, 0x82, 0x83, 0x84, 0x90, 0x91
NAK_REASONS = {1: "wrong state", 2: "out of range", 3: "fault present", 4: "absolute position not resolved", 5: "unknown", 6: "no such policy"}
MAX_PAYLOAD = 2048
TLM_LEN = 60


def crc16(data: bytes) -> int:
    c = 0xFFFF
    for b in data:
        c ^= b << 8
        for _ in range(8):
            c = ((c << 1) ^ 0x1021) & 0xFFFF if c & 0x8000 else (c << 1) & 0xFFFF
    return c


def cobs_encode(data: bytes) -> bytes:
    out = bytearray([0])
    code_pos, code = 0, 1
    for b in data:
        if b == 0:
            out[code_pos] = code; code = 1; code_pos = len(out); out.append(0)
        else:
            out.append(b); code += 1
            if code == 0xFF:
                out[code_pos] = code; code = 1; code_pos = len(out); out.append(0)
    out[code_pos] = code
    return bytes(out)


def cobs_decode(data: bytes) -> bytes | None:
    out = bytearray()
    i = 0
    while i < len(data):
        code = data[i]; i += 1
        if code == 0:
            return None
        if i + code - 1 > len(data):
            return None
        out += data[i:i + code - 1]; i += code - 1
        if code != 0xFF and i < len(data):
            out.append(0)
    return bytes(out)


def build_frame(mtype: int, seq: int, payload: bytes = b"") -> bytes:
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("payload too long")
    raw = struct.pack("<BBH", mtype, seq & 0xFF, len(payload)) + payload
    raw += struct.pack("<H", crc16(raw))
    return cobs_encode(raw) + b"\x00"


@dataclass
class Frame:
    type: int
    seq: int
    payload: bytes


class Parser:
    """Feed bytes, get frames. Bad frames are counted and dropped."""

    def __init__(self):
        self.buf = bytearray(); self.good = 0; self.bad = 0

    def feed(self, data: bytes) -> list[Frame]:
        out = []
        for b in data:
            if b != 0:
                self.buf.append(b)
                if len(self.buf) > MAX_PAYLOAD + 16:
                    self.buf.clear(); self.bad += 1
                continue
            if self.buf:
                raw = cobs_decode(bytes(self.buf))
                self.buf.clear()
                if raw and len(raw) >= 6:
                    t, s, n = struct.unpack_from("<BBH", raw)
                    if n + 6 == len(raw) and crc16(raw[:-2]) == struct.unpack_from("<H", raw, len(raw) - 2)[0]:
                        out.append(Frame(t, s, raw[4:4 + n])); self.good += 1
                        continue
                self.bad += 1
        return out


class Cmd:
    """Command payload builders."""
    arm = staticmethod(lambda: (ARM, b""))
    disarm = staticmethod(lambda: (DISARM, b""))
    clear = staticmethod(lambda: (CLEAR, b""))
    hello = staticmethod(lambda: (HELLO, b""))
    idle = staticmethod(lambda: (IDLE, b""))
    move = staticmethod(lambda th, vmax, amax: (MOVE, struct.pack("<3f", th, vmax, amax)))
    stream = staticmethod(lambda th, w=0.0, a=0.0, tau_ff=0.0: (STREAM, struct.pack("<4f", th, w, a, tau_ff)))
    velocity = staticmethod(lambda w: (VELOCITY, struct.pack("<f", w)))
    torque = staticmethod(lambda tau: (TORQUE, struct.pack("<f", tau)))
    policy = staticmethod(lambda mode, target: (POLICY, struct.pack("<Bf", mode, target)))
    heartbeat = staticmethod(lambda vbus=None: (HEARTBEAT, b"" if vbus is None else struct.pack("<f", vbus)))
    set_param = staticmethod(lambda pid, v: (SET_PARAM, struct.pack("<Bf", pid, v)))
    get_param = staticmethod(lambda pid: (GET_PARAM, bytes([pid])))
    tlm_rate = staticmethod(lambda hz: (TLM_CFG, struct.pack("<H", hz)))
    zero = staticmethod(lambda: (ZERO, b""))
    ident = staticmethod(lambda: (IDENT, b""))
    align = staticmethod(lambda: (ALIGN, b""))
    save = staticmethod(lambda: (SAVE, b""))


TLM_FMT = "<IBBHHBB12f"
assert struct.calcsize(TLM_FMT) == TLM_LEN
TLM_NAMES = "t_us state mode fault flags limit ident q qm q_hat w_hat wm_hat iq iq_ref th_ref tw th vbus d_hat".split()


def decode_tlm(payload: bytes) -> dict:
    if len(payload) != TLM_LEN:
        raise ValueError(f"telemetry record is {len(payload)} bytes, expected {TLM_LEN}")
    return dict(zip(TLM_NAMES, struct.unpack(TLM_FMT, payload)))


def decode_hello(payload: bytes) -> dict:
    h = json.loads(payload.decode("utf-8"))
    if h.get("proto") != PROTO_VERSION:
        raise ValueError(f"joint speaks protocol {h.get('proto')}, this host speaks {PROTO_VERSION}")
    return h


def decode_event(payload: bytes) -> dict:
    fault, state = struct.unpack("<HB", payload)
    return dict(fault=fault, state=state)


# ---------------------------------------------------------------------------------------------------- CAN
def can_id(func: int, node: int) -> int:
    return (func << 4) | (node & 0xF)


def can_target(node: int, th: float, w: float = 0.0, tau_ff: float = 0.0) -> tuple[int, bytes]:
    c = lambda x: max(-32768, min(32767, int(round(x))))
    return can_id(0x01, node), struct.pack("<fhh", th, c(w * 100.0), c(tau_ff * 1000.0))


def can_mode(node: int, what: int) -> tuple[int, bytes]:
    return can_id(0x02, node), bytes([what]) + bytes(7)


def decode_can_status(can_id_: int, data: bytes) -> dict:
    f = can_id_ >> 4
    if f == 0x10:
        q, w, st, mode = struct.unpack("<fhBB", data)
        return dict(q=q, w=w / 100.0, state=st, mode=mode)
    if f == 0x11:
        iq, tw, th, fault, lim, flags = struct.unpack("<hBBHBB", data)
        return dict(iq=iq / 1000.0, tw=tw, th=th, fault=fault, limit=lim, flags=flags)
    raise ValueError("not a status frame")
