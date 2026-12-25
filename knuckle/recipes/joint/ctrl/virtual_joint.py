"""VIRTUAL JOINT: speaks the joint's USB protocol with no hardware, so the studio and host tools can be developed and tested.

It is the firmware's own control core (firmware/core, plain C, compiled for the host) closed around the physics core
(libknuckle_core.so, or the stand-in plant if that is missing). The handshake says `"virtual": true` and names the simulator; the
joint name carries a "(virtual)" suffix. Nothing here is a real joint: hardware-only messages (ALIGN, SAVE) are acknowledged and do nothing.

    python -m knuckle.recipes.joint.ctrl.virtual_joint --plant fixtures/plant.json --pty          # prints /dev/pts/N, open it like a serial port
    python -m knuckle.recipes.joint.ctrl.virtual_joint --plant fixtures/plant.json --tcp 7700     # same protocol over a TCP socket
    python -m knuckle.recipes.joint.ctrl.virtual_joint --sil-dir .../firmware/sil --tcp 7700      # use the headers of a built firmware stage

Extra messages, virtual joint only: 0xF0 INJECT (code u8, a f64, b f64; codes as sil.INJECT), 0xF1 EXT_TORQUE (f32 Nm, held),
0xF2 RESET (q f32): put the arm at q at rest and re-boot the controller.
"""
from __future__ import annotations
import argparse
import ctypes
import json
import os
import selectors
import socket
import struct
import sys
import time
from pathlib import Path
from . import proto, sil as S, model, design, headers, simlib

INJECT_MSG, EXT_TORQUE_MSG, RESET_MSG = 0xF0, 0xF1, 0xF2
ROOT = Path(__file__).resolve().parents[4]


def headers_for(plant_path: str | Path) -> Path:
    """Design the controller for a plant.json (about 10 s the first time, cached by content afterwards) and return the include dir."""
    vals, rand, raw = model.load_values(plant_path)
    import hashlib
    h = hashlib.sha256(json.dumps(vals, sort_keys=True).encode())
    for f in ("design.py", "headers.py", "model.py"):                 # the design code is part of the key: a changed design must not hit an old cache
        h.update((Path(__file__).with_name(f)).read_bytes())
    key = h.hexdigest()[:12]
    d = simlib.CACHE / f"virtual-{key}"
    if not (d / "ctrl_gains.h").exists():
        mods = json.loads((ROOT / "library" / "modules.json").read_text())["simplefoc-mini-v23"]
        built = design.build(vals, rand, {}, dict(i_hard=float(mods["i_peak_a"]), vbus_ovp=34.0))
        tmp = d.with_suffix(".tmp")
        headers.emit(tmp, built, [], pin_ratio=3.0)
        tmp.rename(d)
    return d


class VirtualJoint:
    """Deterministic core: feed bytes in, advance time, collect bytes out. The servers below only add real-time pacing and a transport."""

    def __init__(self, vals: dict[str, float], sil_dir: str | Path, hello_json: str | None = None, q0: float = 0.0):
        self.vals = vals
        self._hello_src = hello_json
        self.sil_dir = Path(sil_dir)
        self.j = S.Sil(self.sil_dir, vals, q0=q0)
        self.lib_kind = self.j.lib_kind
        base = {}
        hp = self.sil_dir / "hello.json"
        if hello_json:
            base = json.loads(hello_json)
        elif hp.exists():
            base = json.loads(hp.read_text())
        if not base:                                    # no firmware stage output: build the handshake from the headers
            from . import fwgen
            g = (self.sil_dir / "ctrl_gains.h").read_text()
            num = lambda n: float(__import__("re").search(rf"#define KN_{n} ([-+0-9.eE]+)f", g).group(1))
            hw = (self.sil_dir / "kn_hw.h").read_text()
            pin_ratio = float(__import__("re").search(r"KN_PIN_RATIO ([-+0-9.eE]+)f", hw).group(1))
            base = fwgen.make_hello("joint", 1, "virtual", vals, dict(I_PEAK=num("I_PEAK"), I_CONT=num("I_CONT"), WMAX_OUT=num("WMAX_OUT"), TW_MAX=num("TW_MAX"),
                                                                      TH_MAX=num("TH_MAX"), CMD_TIMEOUT_MS=num("CMD_TIMEOUT_MS")), pin_ratio,
                                    dict(enabled=True, node=1, bitrate=500000, rx=[1, 2], tx=[16, 17], tx_hz=100), [], fwgen.param_table_from_c(g))
        base.update(proto=proto.PROTO_VERSION, virtual=True, simulator=self.lib_kind, fw=str(base.get("fw", "0")) + "-virtual",
                    joint=str(base.get("joint", "joint")) + " (virtual)")
        self.hello = json.dumps(base, separators=(",", ":"))
        self.parser = proto.Parser()
        self.out = ctypes.create_string_buffer(16384)
        self.seq = 0
        self.tau_ext = 0.0
        self.steps = 0

    def _env(self):
        pass

    def _reply(self, t, payload=b""):
        self.seq = (self.seq + 1) & 0xFF
        return proto.build_frame(t, self.seq, payload)

    def feed(self, data: bytes) -> bytes:
        """Bytes from the host; returns the answers."""
        resp = b""
        for fr in self.parser.feed(data):
            if fr.type in (proto.ALIGN, proto.SAVE):
                resp += self._reply(proto.ACK, bytes([fr.type]))                      # nothing to align or store in a simulator
            elif fr.type == proto.REBOOT:
                resp += self._reply(proto.ACK, bytes([fr.type]))
                self.j.cmd("DISARM")
            elif fr.type == INJECT_MSG and len(fr.payload) == 17:
                code, a, b = struct.unpack("<Bdd", fr.payload)
                self.j.lib.sil_cmd(self.j.h, code, a, b, 0.0, 0.0)
                resp += self._reply(proto.ACK, bytes([fr.type]))
            elif fr.type == EXT_TORQUE_MSG and len(fr.payload) == 4:
                self.tau_ext = struct.unpack("<f", fr.payload)[0]
                self.j.lib.sil_set_env(self.j.h, self.tau_ext, 1, 1, 0, 0.0, 0)
                resp += self._reply(proto.ACK, bytes([fr.type]))
            elif fr.type == RESET_MSG and len(fr.payload) == 4:
                q = struct.unpack("<f", fr.payload)[0]
                self.__init__(self.vals, self.sil_dir, self._hello_src, q0=q)              # re-boot controller and plant
                resp += self._reply(proto.ACK, bytes([fr.type]))
            else:
                f = proto.build_frame(fr.type, fr.seq, fr.payload)
                n = self.j.lib.sil_rx(self.j.h, f, len(f), self.out, ctypes.sizeof(self.out), self.hello.encode())
                resp += self.out.raw[:n]
        return resp

    def advance(self, n: int = 1) -> bytes:
        """Run n control periods (1 ms each); returns the telemetry and event frames they produced."""
        out = b""
        for _ in range(n):
            self.j.lib.sil_run_n(self.j.h, 1)
            m = self.j.lib.sil_link_tick(self.j.h, self.out, ctypes.sizeof(self.out))
            if m:
                out += self.out.raw[:m]
        self.steps += n
        return out

    @property
    def time_s(self) -> float:
        return self.steps * self.j.dt

    def truth(self) -> dict:
        """What the simulator knows and the joint does not (for test assertions and for the studio's 'truth' overlay)."""
        s = self.j.sim.get()
        return dict(zip(simlib.GET_NAMES, s.tolist()))


# ------------------------------------------------------------------------------------------------ servers
def serve_pty(vj: VirtualJoint, realtime=True):
    master, slave = os.openpty()
    import tty
    tty.setraw(master)
    print(f"virtual joint on {os.ttyname(slave)} (simulator: {vj.lib_kind})", file=sys.stderr, flush=True)
    _loop(vj, lambda: _rd(master), lambda b: os.write(master, b), realtime)


def _rd(fd):
    try:
        return os.read(fd, 4096)
    except (BlockingIOError, OSError):
        return b""


def serve_tcp(vj: VirtualJoint, port: int, realtime=True, host="127.0.0.1"):
    srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, port)); srv.listen(1)
    print(f"virtual joint on tcp {host}:{port} (simulator: {vj.lib_kind})", file=sys.stderr, flush=True)
    while True:
        c, _ = srv.accept(); c.setblocking(False)
        def rd():
            try:
                b = c.recv(4096)
                if not b:
                    raise ConnectionError
                return b
            except BlockingIOError:
                return b""
        def wr(b):
            try:
                c.sendall(b)
            except BlockingIOError:
                pass                                                               # drop telemetry for a slow client
        try:
            _loop(vj, rd, wr, realtime)
        except (ConnectionError, BrokenPipeError, OSError):
            c.close()


def _loop(vj: VirtualJoint, read, write, realtime):
    t0 = time.perf_counter(); done = 0
    while True:
        data = read()
        if data:
            r = vj.feed(data)
            if r:
                write(r)
        due = int((time.perf_counter() - t0) / vj.j.dt) - done if realtime else 20
        due = max(0, min(due, 50))
        if due:
            tl = vj.advance(due); done += due
            if tl:
                write(tl)
        else:
            time.sleep(0.0005)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--plant", default=str(ROOT / "fixtures" / "plant.json"))
    ap.add_argument("--sil-dir", help="include dir of a built control/firmware stage (ctrl_gains.h, kn_hw.h, kn_policy_data.c); default: design from --plant")
    ap.add_argument("--pty", action="store_true"); ap.add_argument("--tcp", type=int)
    ap.add_argument("--payload", type=float, help="payload mass in kg, overriding plant.json")
    a = ap.parse_args(argv)
    vals, _, _ = model.load_values(a.plant)
    if a.payload is not None:
        vals["payload_m"] = a.payload
    inc = Path(a.sil_dir) if a.sil_dir else headers_for(a.plant)
    vj = VirtualJoint(vals, inc)
    print("VIRTUAL JOINT: a simulation, not hardware", file=sys.stderr)
    if a.tcp:
        serve_tcp(vj, a.tcp)
    else:
        serve_pty(vj)


if __name__ == "__main__":
    main()
