"""The weed's way from the corkscrew to the bin and out again, as a MuJoCo model.

Robot axes in millimetres: x right, front is -y, z up from the ground, the screw at x = y = 0.
The carriage lifts the screw, and in the last part of the lift a guide pin tips the screw back over the open
bin, as a mine's skip hoist does. A disc that rides on the screw like a nut then pushes the weed out.
MuJoCo works in metres and kilograms.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import asin, atan2, cos, degrees, hypot, pi, sin, sqrt

import numpy as np

MM = 1e-3

COIL_LONG = 85.0  # working depth
DISC_THICK = 4.0


@dataclass
class Weed:
    """One pulled weed: a bendy tapered root with a crown and two-part leaves."""

    root: float = 75.0  # length, mm
    crown_d: float = 12.0
    tip_d: float = 4.0
    stiffness: float = 8.0  # Young's modulus of the root, MPa
    leaves: int = 6
    leaf_long: float = 45.0
    leaf_g: float = 0.8
    density: float = 1.05  # g/cm3, higher when soil clings to the root
    turn: float = 0.0  # degrees, which way the first leaf points
    sit: float = 4.0  # crown this far below the top of the screw, mm

    @property
    def grams(self) -> float:
        n = SEGMENTS
        d = np.linspace(self.crown_d, self.tip_d, n)
        return float(sum(pi / 4 * x * x * self.root / n for x in d) * 1e-3 * self.density + self.leaves * self.leaf_g)


SEGMENTS = 6


@dataclass
class Layout:
    """What the design can change. Lengths in mm."""

    coil_od: float = 40.0
    wire: float = 6.0
    pitch: float = 28.0
    pivot_up: float = 16.2  # the spindle's pivot, this far above the screw's working depth
    pivot_top: float = 181.2  # height of the pivot when the carriage is at the top
    tilt: float = 55.0  # degrees the screw leans back at the top
    lever: float = 14.0  # guide pin to pivot; the last part of the lift tips the screw
    front: float = 25.0  # the bin's inside starts here
    back: float = 113.0
    roof: float = 170.0
    door_top: float = 98.5  # hinge of the back door; the wall above it is fixed
    floor: float = 37.0  # lowest point of the curved floor
    paddle_y: float = 69.0  # the paddle swings about this axis, above the bin
    paddle_z: float = 152.0
    paddle_torque: float = 0.75  # N.m at the paddle's axis, where the firmware stops pushing
    paddle_top: float = 62.5  # the paddle's upper edge, measured from its axis; higher, and the disc would hit it while the screw tips
    disc_force: float = 20.0  # N, where the firmware stops pushing
    screw_torque: float = 1.35  # N.m at the screw while it winds a weed off: its servo's limit then, times the gears
    friction: float = 0.4  # weeds on plastic
    ground_drag: float = 0.8

    @property
    def coil_r(self) -> float:
        return (self.coil_od - self.wire) / 2


def box(name, x, y, z, *, cls="fixed", more="") -> str:
    """A box from its corner ranges, in mm."""
    (x0, x1), (y0, y1), (z0, z1) = x, y, z
    pos = f"{(x0 + x1) / 2 * MM:.6f} {(y0 + y1) / 2 * MM:.6f} {(z0 + z1) / 2 * MM:.6f}"
    size = f"{abs(x1 - x0) / 2 * MM:.6f} {abs(y1 - y0) / 2 * MM:.6f} {abs(z1 - z0) / 2 * MM:.6f}"
    return f'<geom name="{name}" class="{cls}" type="box" pos="{pos}" size="{size}" {more}/>'


def backing(name, x, y, z, *, cls="part") -> str:
    """Extra depth behind a thin wall that only weeds feel, so a hard-pushed root can't slip through between two time steps."""
    return box(f"{name}_backing", x, y, z, cls=cls, more='mass="0" contype="0" conaffinity="4" rgba="0 0 0 0"')


def capsule(p, q, r, *, name="", cls="", more="") -> str:
    ft = " ".join(f"{v * MM:.6f}" for v in (*p, *q))
    n = f'name="{name}" ' if name else ""
    c = f'class="{cls}" ' if cls else ""
    return f'<geom {n}{c}type="capsule" fromto="{ft}" size="{r * MM:.6f}" {more}/>'


def chassis(layout: Layout) -> str:
    L = layout
    g = [
        box("bin_r", (31.6, 33.5), (L.front, L.back), (L.floor, L.roof)),
        box("bin_l", (-33.5, -31.6), (L.front, L.back), (L.floor, L.roof)),
        backing("bin_r", (31.6, 60), (L.front, L.back), (L.floor, L.roof), cls="fixed"),
        backing("bin_l", (-60, -31.6), (L.front, L.back), (L.floor, L.roof), cls="fixed"),
        box("bin_back", (-33, 33), (L.back, L.back + 2), (L.door_top, L.roof)),
        backing("bin_back", (-33, 33), (L.back, L.back + 30), (L.door_top, L.roof), cls="fixed"),
        # Mast side plates, which keep leaves out of the works
        box("mast_r", (55, 59), (-14, 14), (60, 200)),
        box("mast_l", (-59, -55), (-14, 14), (60, 200)),
        box("shell_top", (-60, 60), (-60, 116), (221, 224)),
        box("deck_front", (-37, 37), (-56, -53), (60, 102)),
    ]
    return "\n".join(g)


def coil(layout: Layout) -> str:
    """The screw hangs from a pivot on the carriage. Its body's origin is the pivot; the screw points to -z."""
    L = layout
    per = 14
    long = COIL_LONG + 4
    n = int(round(long / L.pitch * per))
    low = -(L.pivot_up + COIL_LONG)
    pts = []
    for i in range(n + 1):
        a = 2 * pi * i / per  # right-handed: turns anticlockwise going up
        pts.append((L.coil_r * cos(a), L.coil_r * sin(a), low + L.wire / 2 + L.pitch * i / per))
    wires = "\n".join(capsule(pts[i], pts[i + 1], L.wire / 2, cls="steel") for i in range(n))
    return f"""
    <body name="carriage" pos="0 0 {(L.pivot_top - L.lever * sin(L.tilt * pi / 180)) * MM}">
      <joint name="lift" type="slide" axis="0 0 1" armature="1"/>
      <geom type="box" size=".01 .01 .005" pos="0 0 .02" mass="0.1" contype="0" conaffinity="0"/>
      <body name="cradle">
        <joint name="tilt" type="hinge" axis="1 0 0" armature="0.01"/>
        <geom type="box" size=".01 .02 .01" pos="0 -.02 .02" mass="0.1" contype="0" conaffinity="0"/>
        <body name="coil">
          <joint name="spin" type="hinge" axis="0 0 1" armature="0.001"/>
          <geom type="cylinder" size=".006 .008" pos="0 0 .0" contype="0" conaffinity="0" mass="0.09"/>
          {wires}
        </body>
        <body name="disc" pos="0 0 {(-L.pivot_up + DISC_THICK / 2) * MM}">
          <joint name="disc" type="slide" axis="0 0 1" armature="0.05"/>
          <geom name="disc" class="part" type="cylinder" size="{(L.coil_r + L.wire / 2 + 4) * MM} {DISC_THICK / 2 * MM}" mass="0.006"/>
        </body>
      </body>
    </body>"""


def slab(name, p, q, *, wide=30.6, thick=2.0, side=1, cls="part", more="") -> str:
    """A flat plate across the robot whose face runs from p to q (y, z in mm). Its thickness lies on one side of that face."""
    (y0, z0), (y1, z1) = p, q
    long, a = hypot(y1 - y0, z1 - z0), atan2(z1 - z0, y1 - y0)
    y, z = (y0 + y1) / 2 - side * sin(a) * thick / 2, (z0 + z1) / 2 + side * cos(a) * thick / 2
    return (
        f'<geom name="{name}" class="{cls}" type="box" pos="0 {y * MM:.6f} {z * MM:.6f}" euler="{degrees(a):.3f} 0 0" '
        f'size="{wide * MM} {long / 2 * MM:.6f} {thick / 2 * MM:.6f}" {more}/>'
    )


GHOST = 'mass="0" contype="0" conaffinity="4" rgba="0 0 0 0"'  # felt by weeds only, see backing()


def bin_works(layout: Layout) -> str:
    """The bin's curved floor, the paddle that sweeps along it, and the back door that hangs from its top edge."""
    L = layout
    reach = L.paddle_z - L.floor  # radius of the floor

    def at(y):
        return (y, L.paddle_z - sqrt(reach**2 - (y - L.paddle_y) ** 2))

    def under(i):
        """Depth below one floor plate. It reaches under its neighbours, so that a root pressed hard into the floor glides
        on over the joints instead of catching in a gap that the real, smooth floor does not have."""
        (y0, z0), (y1, z1) = at(ys[i]), at(ys[i + 1])
        a, b = (0.6 if i else 0.0), (0.6 if i < 6 else 0.0)
        p, q = (y0 - a * (y1 - y0), z0 - a * (z1 - z0)), (y1 + b * (y1 - y0), z1 + b * (z1 - z0))
        return slab(f"floor{i}_b", p, q, wide=32, thick=40, side=-1, cls="fixed", more=GHOST)

    ys = np.linspace(L.front - 1, L.back, 8)
    floor = "".join(slab(f"floor{i}", at(ys[i]), at(ys[i + 1]), wide=32, side=-1, cls="fixed") + under(i) for i in range(7))
    lean = asin((L.front + 0.5 - L.paddle_y) / reach)
    low, top = ((e * sin(lean), -e * cos(lean)) for e in (reach - 0.8, L.paddle_top))
    tall = L.door_top - at(L.back)[1] + 1
    return f"""
    {floor}
    <body name="paddle" pos="0 {L.paddle_y * MM} {L.paddle_z * MM}">
      <joint name="paddle" type="hinge" axis="1 0 0" armature="0.0005"/>
      {slab("paddle", low, top, side=1, more='mass="0.015"')}
      {slab("paddle_b", low, top, thick=6, side=1, more=GHOST)}
    </body>
    <body name="tailgate" pos="0 {(L.back + 1) * MM} {L.door_top * MM}">
      <joint name="tailgate" type="hinge" axis="1 0 0" range="-3 47" limited="true" damping="0.0002" armature="0.0001"/>
      {box("gate", (-31, 31), (-1, 1), (-tall, 0), cls="part", more='mass="0.020" conaffinity="21"')}
      {backing("gate", (-31, 31), (-1, 25), (-tall, 0))}
    </body>"""


def gap_height(layout: Layout, low: float, angle: float, near: float) -> float:
    """Height of the middle of the gap between two turns of the screw at this angle, closest to `near`."""
    p = layout.pitch
    mid = low + layout.wire / 2 + p * (angle / (2 * pi)) + p / 2
    return mid + p * round((near - mid) / p)


def weed(i: int, w: Weed, layout: Layout) -> str:
    low = layout.pivot_top - layout.lever * sin(layout.tilt * pi / 180) - layout.pivot_up - COIL_LONG
    top = low + COIL_LONG - w.sit - w.crown_d / 4
    seg = w.root / SEGMENTS
    d = np.linspace(w.crown_d, w.tip_d, SEGMENTS)
    rgba = 'rgba=".80 .66 .42 1"'
    dens = w.density * 1000

    def spring(diameter: float, length: float, modulus: float) -> float:
        inertia = pi / 64 * diameter**4  # mm4
        return modulus * inertia / length * 1e-3  # N.m/rad

    inner = ""
    for j in range(SEGMENTS - 1, 0, -1):
        k = spring((d[j] + d[j - 1]) / 2, seg, w.stiffness)
        inner = f"""<body name="w{i}_r{j}" pos="0 0 {-seg * MM}">
          <joint name="w{i}_r{j}" type="ball" stiffness="{k:.6f}" damping="{k * 0.02 + 2e-6:.7f}"/>
          {capsule((0, 0, 0), (0, 0, -seg + d[j] / 4), d[j] / 2, cls="plant", more=f'density="{dens}" {rgba}')}
          {inner}
        </body>"""
    leaves = ""
    for n in range(w.leaves):
        a = 2 * pi * n / w.leaves + w.turn * pi / 180
        z = gap_height(layout, low, a, top - 4) - top
        out = layout.coil_r + 1.0
        k1, k2 = spring(3.0, 14, 5.0), spring(2.4, 25, 5.0)
        ex, ey = cos(a), sin(a)
        # why: the leaves were dragged up through the foot's 48 mm opening, so they trail down beside the screw
        end = (0.3 * w.leaf_long * ex, 0.3 * w.leaf_long * ey, -0.95 * w.leaf_long)
        green = 'rgba=".28 .55 .22 1"'
        leaves += f"""<body name="w{i}_l{n}">
          <joint name="w{i}_l{n}" type="ball" stiffness="{k1:.6f}" damping="{k1 * 0.05 + 2e-6:.7f}"/>
          {capsule((0, 0, 0), (out * ex, out * ey, z), 1.3, cls="plant", more=f'mass="{w.leaf_g * 0.3e-3}" {green}')}
          <body name="w{i}_m{n}" pos="{out * ex * MM} {out * ey * MM} {z * MM}">
            <joint name="w{i}_m{n}" type="ball" stiffness="{k2:.6f}" damping="{k2 * 0.05 + 2e-6:.7f}"/>
            {capsule((0, 0, 0), end, 1.2, cls="plant", more=f'mass="{w.leaf_g * 0.7e-3}" {green}')}
          </body>
        </body>"""
    return f"""
    <body name="w{i}" pos="0 0 {top * MM}">
      <freejoint name="w{i}"/>
      {capsule((0, 0, -d[0] / 4), (0, 0, -seg + d[0] / 4), d[0] / 2, cls="plant", more=f'density="{dens}" {rgba}')}
      {inner}
      {leaves}
    </body>"""


def xml(weeds: list[Weed], layout: Layout) -> str:
    f = layout.friction
    # Leaves of one weed share a crown, so near their roots they may pass through each other
    own = "".join(
        f'<exclude body1="w{i}_l{a}" body2="w{i}_l{b}"/>' for i, w in enumerate(weeds) for a in range(w.leaves) for b in range(a)
    )
    return f"""
<mujoco model="handover">
  <compiler angle="degree" autolimits="true"/>
  <option timestep="0.001" integrator="implicitfast" cone="pyramidal" iterations="30" ls_iterations="20"/>
  <size memory="200M"/>
  <visual><global offwidth="1280" offheight="960"/></visual>
  <asset><texture type="skybox" builtin="flat" rgb1=".95 .96 .94" rgb2=".95 .96 .94" width="8" height="48"/></asset>
  <default>
    <geom solref="0.005 1" solimp="0.9 0.95 0.0005" friction="{f} 0.002 0.0001"/>
    <default class="fixed"><geom contype="1" conaffinity="6" rgba=".35 .42 .37 .35"/></default>
    <default class="part"><geom contype="2" conaffinity="5" rgba=".85 .64 0 .7"/></default>
    <default class="steel"><geom contype="8" conaffinity="4" rgba=".7 .72 .74 1" density="7850" friction="0.35 0.002 0.0001"/></default>
    <default class="plant"><geom contype="4" conaffinity="15"/></default>
  </default>
  <worldbody>
    <light pos="0 -.5 1" dir="0 .4 -1"/><light pos=".6 .1 .5" dir="-1 0 -.6"/>
    <geom name="lawn" class="fixed" type="plane" size="1 1 .1" rgba=".62 .74 .52 1" friction="{layout.ground_drag} 0.005 0.0001" priority="1"/>
    <body name="robot">
      <joint name="drive" type="slide" axis="0 1 0" armature="1"/>
      <geom type="box" size=".01 .01 .01" pos="0 0 .3" mass="2" contype="0" conaffinity="0" rgba="0 0 0 0"/>
      {chassis(layout)}
      {coil(layout)}
      {bin_works(layout)}
    </body>
    {"".join(weed(i, w, layout) for i, w in enumerate(weeds))}
  </worldbody>
  <contact>
    <exclude body1="disc" body2="coil"/>
    {own}
  </contact>
  <actuator>
    <velocity name="spin" joint="spin" kv="0.5" forcerange="-{layout.screw_torque} {layout.screw_torque}"/>
    <position name="disc" joint="disc" kp="20000" kv="200" forcerange="-{layout.disc_force} {layout.disc_force}"/>
    <position name="lift" joint="lift" kp="50000" kv="800"/>
    <position name="tilt" joint="tilt" kp="200" kv="2"/>
    <position name="paddle" joint="paddle" kp="15" kv="0.2" forcerange="-{layout.paddle_torque} {layout.paddle_torque}"/>
    <position name="drive" joint="drive" kp="20000" kv="400"/>
  </actuator>
</mujoco>"""
