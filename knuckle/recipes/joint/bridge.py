"""Put a joint on Device Connect, Arm's open-source half of the Model Hardware Standard, so any AI agent can find it and use it.

    python -m knuckle.recipes.joint.bridge --joint 127.0.0.1:7700      # virtual joint (python -m knuckle.recipes.joint.ctrl.virtual_joint ... --tcp 7700)
    python -m knuckle.recipes.joint.bridge --joint /dev/ttyACM0        # real joint over USB

Safety, enforced here and again in the joint's own firmware, never left to the agent:
- Loopback only: a private Zenoh router on 127.0.0.1, no announcements on the network.
- A real joint can be armed only by a person typing `arm` in this terminal. Agents may arm a VIRTUAL joint, and may always stop.
- Moves are limited in angle, speed and acceleration, refused if not finite, and torque or current commands are not offered at all.
"""
from __future__ import annotations
import argparse
import asyncio
import logging
import math
import os
import socket
import sys
import time

os.environ.setdefault("DEVICE_CONNECT_DISCOVERY_MODE", "d2d")            # peers on our own router, no registry server needed
from device_connect_edge import DeviceRuntime                            # noqa: E402
from device_connect_edge.drivers import DeviceDriver, emit, rpc          # noqa: E402
from device_connect_edge.types import DeviceIdentity, DeviceStatus       # noqa: E402
from .ctrl import proto                                                  # noqa: E402

ANGLE_DEG, SPEED_DEG_S, ACCEL_DEG_S2 = 150.0, 180.0, 1200.0              # range each way from hanging down; top speed; acceleration
STATES = {0: "starting", 1: "disarmed", 2: "armed", 3: "calibrating", 4: "identifying", 5: "fault"}


class Link:
    """Framed protocol over TCP (virtual joint) or USB serial (real joint)."""

    def __init__(self, where: str):
        self.where, self.parser, self.hello, self.tlm, self.tlm_at, self.fault = where, proto.Parser(), {}, {}, 0.0, 0
        self.waiters: list[tuple[int, asyncio.Future]] = []
        self.on_fault = lambda code: None

    async def open(self):
        if ":" in self.where:
            host, port = self.where.rsplit(":", 1)
            s = socket.create_connection((host, int(port)), timeout=5); s.setblocking(False)
            self._read, self._write, fd = (lambda: s.recv(65536)), s.sendall, s.fileno()
        else:
            import serial
            s = serial.Serial(self.where, 115200, timeout=0)
            self._read, self._write, fd = (lambda: s.read(65536)), s.write, s.fileno()
        self._s = s
        asyncio.get_running_loop().add_reader(fd, self._pump)
        self._write(proto.build_frame(*self._cmd(proto.Cmd.hello())))
        for _ in range(100):
            if self.hello and self.tlm: return
            await asyncio.sleep(0.05)
        raise RuntimeError(f"no answer from a joint at {self.where}")

    @staticmethod
    def _cmd(c):
        return (c[0], 1, c[1] if len(c) > 1 else b"")

    def _pump(self):
        try: data = self._read()
        except BlockingIOError: return
        if not data and ":" in self.where:
            asyncio.get_running_loop().remove_reader(self._s.fileno()); return
        for f in self.parser.feed(data):
            if f.type == proto.TLM: self.tlm, self.tlm_at = proto.decode_tlm(f.payload), time.monotonic()
            elif f.type == proto.HELLO_R: self.hello = proto.decode_hello(f.payload)
            elif f.type in (proto.ACK, proto.NAK):
                for i, (t, fut) in enumerate(self.waiters):
                    if t == f.payload[0]:
                        self.waiters.pop(i)
                        if not fut.done(): fut.set_result(None if f.type == proto.ACK else f.payload[1])
                        break
            fault = self.tlm.get("fault", self.tlm.get("faults", 0)) or 0
            if fault and fault != self.fault: self.on_fault(fault)
            self.fault = fault

    async def send(self, cmd, timeout=1.0):
        """Send one command and wait for the joint's own answer. Raises with the joint's reason if it refuses."""
        t, seq, payload = self._cmd(cmd)
        fut = asyncio.get_running_loop().create_future(); self.waiters.append((t, fut))
        self._write(proto.build_frame(t, seq, payload))
        try: reason = await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            self.waiters = [w for w in self.waiters if w[1] is not fut]
            raise RuntimeError("the joint did not answer")
        if reason is not None:
            raise RuntimeError("the joint refused: " + {1: "wrong state (is it armed?)", 2: "out of range", 3: "a fault is present",
                               4: "absolute position not known yet"}.get(reason, f"reason {reason}"))


class JointDriver(DeviceDriver):
    device_type = "robot_joint"

    def __init__(self, link: Link):
        super().__init__()
        self.link = link
        self.virtual = link.hello.get("virtual") is True

    @property
    def identity(self):
        return DeviceIdentity(device_type="robot_joint", manufacturer="KnuckleSandwich", model=str(self.link.hello.get("joint", "joint")),
                              description="One motorised rotary joint. Angle 0 is the arm hanging down. " +
                                          ("This is a SIMULATED joint, nothing physical moves." if self.virtual else
                                           "This is REAL hardware: a person must arm it at the joint before it can move."))

    @property
    def status(self):
        return DeviceStatus(availability="idle" if self.link.tlm.get("state") == 2 else "busy")

    def _state(self) -> dict:
        t = self.link.tlm
        return dict(simulated=self.virtual, state=STATES.get(t.get("state"), "unknown"), angle_deg=round(math.degrees(t["q"]), 2),
                    speed_deg_s=round(math.degrees(t["w_hat"]), 1), current_a=round(t["iq"], 2), winding_c=round(t["tw"], 1),
                    fault_bits=self.link.fault, reading_age_s=round(time.monotonic() - self.link.tlm_at, 3),
                    limits=dict(angle_deg=[-ANGLE_DEG, ANGLE_DEG], speed_deg_s=SPEED_DEG_S))

    @rpc(labels={"direction": "read"})
    async def get_state(self) -> dict:
        """Read the joint: armed or not, angle, speed, motor current, temperature, faults and the limits it will accept."""
        return self._state()

    @rpc(labels={"direction": "write"})
    async def move_to(self, angle_deg: float, speed_deg_s: float = 60.0) -> dict:
        """Turn the joint to an angle and wait until it settles.

        Args:
            angle_deg: Target angle, -150 to 150. 0 is the arm hanging down.
            speed_deg_s: Top speed on the way, 1 to 180.
        """
        a, v = float(angle_deg), float(speed_deg_s)
        if not (math.isfinite(a) and abs(a) <= ANGLE_DEG): raise ValueError(f"angle must be within {-ANGLE_DEG:g} to {ANGLE_DEG:g} degrees")
        if not (math.isfinite(v) and 1 <= v <= SPEED_DEG_S): raise ValueError(f"speed must be 1 to {SPEED_DEG_S:g} degrees per second")
        if self.link.tlm.get("state") != 2: raise RuntimeError("the joint is not armed" + ("; call arm first" if self.virtual else "; a person has to arm it"))
        t0 = time.monotonic(); start = math.degrees(self.link.tlm["q"])
        await self.link.send(proto.Cmd.move(math.radians(a), math.radians(v), math.radians(ACCEL_DEG_S2)))
        limit, calm = abs(a - start) / v * 1.5 + 3.0, 0
        while time.monotonic() - t0 < limit and calm < 6:
            await asyncio.sleep(0.05); s = self._state()
            if s["state"] != "armed": break
            calm = calm + 1 if abs(s["angle_deg"] - a) < 1.0 and abs(s["speed_deg_s"]) < 2.0 else 0
        s = self._state()
        return dict(arrived=calm >= 6, error_deg=round(s["angle_deg"] - a, 2), seconds=round(time.monotonic() - t0, 2), **s)

    @rpc(labels={"direction": "write"})
    async def stop(self) -> dict:
        """Stop now: cut the motor current and disarm. Always allowed. The arm is then free to swing down."""
        await self.link.send(proto.Cmd.disarm()); await asyncio.sleep(0.05)
        return self._state()

    @rpc(labels={"direction": "write"})
    async def arm(self) -> dict:
        """Switch the motor on and hold the present angle. Works for a simulated joint only; a real one must be armed by a person."""
        if not self.virtual: raise PermissionError("this is real hardware: ask the person at the joint to type 'arm' in the bridge terminal")
        await self.link.send(proto.Cmd.arm()); await asyncio.sleep(0.05)
        return self._state()

    @emit()
    async def fault(self, fault_bits: int):
        """The joint shut itself down. fault_bits is explained in the joint's protocol document."""


def local_router(port: int):
    """A Zenoh router that only this machine can reach."""
    import json, zenoh
    c = zenoh.Config()
    for k, v in (("mode", "router"), ("listen/endpoints", [f"tcp/127.0.0.1:{port}"]), ("connect/endpoints", []),
                 ("scouting/multicast/enabled", False), ("scouting/gossip/enabled", False)):
        c.insert_json5(k, json.dumps(v))
    return zenoh.open(c)


async def console(driver: JointDriver):
    """The person at the joint: arm, stop."""
    loop = asyncio.get_running_loop()
    print("Type 'arm' to let agents move this joint, Enter to stop it.", flush=True)
    while line := await loop.run_in_executor(None, sys.stdin.readline):
        try: await driver.link.send(proto.Cmd.arm() if line.strip().lower() == "arm" else proto.Cmd.disarm()); print(driver._state()["state"], flush=True)
        except Exception as e: print(e, flush=True)


async def main_async(a):
    router = local_router(a.port)                                        # noqa: F841  kept alive
    link = Link(a.joint); await link.open()
    driver = JointDriver(link)
    loop = asyncio.get_running_loop()
    link.on_fault = lambda code: loop.create_task(driver.fault(fault_bits=code))
    print(f"{'SIMULATED' if driver.virtual else 'REAL'} joint {link.hello.get('joint')!r} is on Device Connect as '{a.id}' (this machine only, tcp/127.0.0.1:{a.port})", flush=True)
    jobs = [DeviceRuntime(driver=driver, device_id=a.id, messaging_urls=[f"tcp/127.0.0.1:{a.port}"], allow_insecure=True).run()]
    if sys.stdin.isatty(): jobs.append(console(driver))
    await asyncio.gather(*jobs)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--joint", required=True, help="host:port of a virtual joint, or a serial port")
    p.add_argument("--id", default="knuckle-1"); p.add_argument("--port", type=int, default=7447)
    logging.basicConfig(level=logging.WARNING)
    asyncio.run(main_async(p.parse_args(argv)))


if __name__ == "__main__":
    main()
