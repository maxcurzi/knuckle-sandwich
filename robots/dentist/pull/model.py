"""One weed pull of the dandelion robot, in MuJoCo.

The robot is a free body with four wheels, a sliding mast with a foot ring, a carriage and a corkscrew. The wheels
are real MuJoCo contacts. The turf under the foot ring and the soil around the coil are force laws written here,
because MuJoCo has no soil. All design numbers come from ../params.toml. Every number that is NOT in that file is in
ASSUMED below, with the reason. SI units inside (m, kg, N, N.m, s); turned back into mm at the edges.

Axes: x right, front is -y, z up along the ground normal, origin on the ground under the screw. A slope is made by
tilting gravity. The screw is right-handed: it turns clockwise from above, so the soil turns the robot
counter-clockwise (positive yaw).
"""
import tomllib
from dataclasses import dataclass, replace
from pathlib import Path

import mujoco
import numpy as np

P = tomllib.loads((Path(__file__).parent.parent / "params.toml").read_text())
G = 9.81

ASSUMED = dict(
    # masses in kg and centres in m, added up from the 3D model (../cad/bodies.json); the chassis takes the rest of target_mass
    m_wheel=0.103,        # printed wheel and tyre 83 g, drive servo 20 g
    m_mast=0.380,         # two lift servos, two lead screws, foot, plates, bridge and gears
    m_carriage=0.171,     # screw servo 74.5 g, cradle, nuts, bearings
    com_z=0.125, com_y=-0.017,   # everything that sits on the chassis, wiring included
    tyre_k=4000.0,        # N/m per wheel: soft printed tyre plus the turf under it
    link_k=40000.0,       # N/m: stiffness of the locked foot crank and printed parts
    hold=0.147,           # N.m per wheel the drive servos hold with (their rated torque)
    # soil around the coil
    slip_peak=0.003,      # m of slip at which the soil reaches its peak shear strength
    slip_soft=0.010,      # m of further slip after which it is fully remoulded
    residual=0.50,        # strength left after remoulding (0.35 to 0.7 is plausible for a loam)
    steel_friction=17.0,  # degrees, soil on steel, for the extra twist that comes with the screw's own pull
    side_np=3.0,          # sideways bearing factor of the coil in soil (2 at the surface, 9 deep down)
    # foot ring on turf
    fin_nc=9.0,           # end bearing factor of a fin pushed into soil
    fin_adhesion=0.5,     # share of the shear strength that sticks to the fin's sides
    fin_np=2.0,           # LOW estimate: sideways resistance of a short wall at the surface, 2 x shear strength
    fin_dead=0.002,       # LOW estimate: the top 2 mm of each fin stands in loose thatch and holds nothing
    fin_slip=0.0015,      # m of sideways movement to reach full resistance
    mat_k=0.4,            # turf mat stiffness: shear strength x this, per mm of sinking (20 kPa sinks 2.5 mm if moist)
    # drives
    pack_v=10.8,          # 3 cells in series, nominal; the 12 V servos run straight from the pack
    screw_mu=0.20,        # friction of a slightly dirty T8 lead screw in a plastic nut
    gear_eff=0.95,        # the spur pair between servo and screw
)
A = ASSUMED

# geometry in metres
D_OUT, D_IN, WIRE, PITCH, DEPTH = (P["screw"][k] / 1000 for k in ("outside_d", "inside_d", "wire_d", "pitch", "depth"))
FIN = P["foot"]["fin_length"] / 1000
R_COIL = (D_OUT + D_IN) / 4                       # mean radius of the coil
LEAD_ANGLE = np.arctan(PITCH / (2 * np.pi * R_COIL))
PULL_TO_TWIST = R_COIL * np.tan(LEAD_ANGLE + np.radians(A["steel_friction"]))   # extra N.m of twist per N of pull
WX, WY, WR, WW = (P["wheel"][k] / 1000 for k in ("x", "y", "d", "width"))
WR /= 2                                           # radius
R_WHEEL = np.hypot(WX, WY)                        # lever arm of a wheel about the screw axis
AXIS_ANGLE = np.degrees(np.arctan2(WX, WY))       # steering needed to point a wheel at the screw
WEIGHT = P["body"]["target_mass"] / 1000 * G
RAISE = P["foot"]["raise"] / 1000
GEAR = P["screw"]["gear"]
SCREW_LIMIT = P["screw"]["spindle_limit"] * GEAR * A["gear_eff"]   # N.m at the screw when the servo is at its firmware limit
FREE = (P["lift"]["stroke_on_mast"] - P["screw"]["depth"]) / 1000   # tip above the foot face when parked


def foot_area():
    """Flat area of the foot ring in m2: a rectangle with rounded corners less the round opening."""
    f = P["foot"]
    return (f["across"] * (f["front"] + f["rear"]) - (4 - np.pi) * f["corner"] ** 2 - np.pi / 4 * f["inside_d"] ** 2) * 1e-6


def soil(name_or_kpa):
    """One soil: a named case, or any shear strength in kPa, interpolated between the three cases."""
    s = P["soil"]
    kpa = s["shear_kpa"][s["names"].index(name_or_kpa)] if isinstance(name_or_kpa, str) else float(name_or_kpa)
    keys = ("twist_in", "start_push", "self_pull_max", "dead_lift")
    return dict(cu=kpa * 1000, **{k: float(np.interp(kpa, s["shear_kpa"], s[k])) for k in keys})


@dataclass(frozen=True)
class Case:
    soil: object = "moist"
    slope: float = 0.0          # degrees
    heading: str = "up"         # the robot faces up, down or across the slope
    mu: float = 0.35            # wheels and foot face on grass
    wheels: str = "pointed"     # pointed at the screw, straight, or straight_free (drive servos let go)
    lag: float = P["pull"]["lag"]   # after the first turn the feed is this share slower than the pitch
    shear_turns: float = 0.0    # turns without feed at full depth
    bump: float = 0.0           # mm, ground under the foot and screw higher (+) or lower (-) than under the wheels
    foot_follows: bool = False  # True: the crank stops where the foot meets that ground and locks there
    root: float = 0.0           # N at which the taproot below the coil snaps, after 5 mm of lift
    grip_at_once: bool = False  # True: the coil pulls itself down from the first millimetre, even inside the first turn
    link: float | None = None   # None: rigid locked crank. A number: spring in series, pressing the foot with this many N
    fin_count: int = P["foot"]["fins"]
    fin_height: float = P["foot"]["fin_height"]    # mm
    fin_thick: float = P["foot"]["fin_thick"]
    area_mm2: float = 0.0       # flat area of the foot, 0: as drawn
    mass_g: float = P["body"]["target_mass"]
    residual: float = A["residual"]
    slip_scale: float = 1.0     # stretches slip_peak and slip_soft, to test how much they matter
    fin_np: float = A["fin_np"]
    fin_dead: float = A["fin_dead"]
    start_push: float | None = None   # N, overrides the soil's figure (a sharper tip)
    dt: float = 0.001           # s, time step
    stop_early: bool = False    # end after the slow lift, to save time in the sweeps
    first_lag: float = 0.0      # feed slower than the pitch during the first turn too
    stop_at: float = P["pull"]["to"]   # mm, how far below the foot face the coil is fed
    snug: float = P["pull"]["snug"]   # turns without feed right after the first turn, to pull the foot down early
    full: bool = False          # also play the way down and back up, for the time table


def gravity(c):
    s, k = np.sin(np.radians(c.slope)) * G, np.cos(np.radians(c.slope)) * G
    return {"up": (0, s, -k), "down": (0, -s, -k), "across": (s, 0, -k)}[c.heading]


def build(c):
    m_screw = P["screw"]["mass"] / 1000
    m_ch = c.mass_g / 1000 - 4 * A["m_wheel"] - A["m_mast"] - A["m_carriage"] - m_screw
    w, l, h = P["body"]["width"] / 1000, P["body"]["length"] / 1000, 0.15
    box = [m_ch / 12 * v for v in (l * l + h * h, w * w + h * h, w * w + l * l)]
    wheels = ""
    for i, (sx, sy) in enumerate([(-1, -1), (1, -1), (-1, 1), (1, 1)]):
        angle = -sx * sy * AXIS_ANGLE if c.wheels == "pointed" else 0.0
        hold = 0.005 if c.wheels == "straight_free" else A["hold"]
        wheels += f"""
        <body name="wheel{i}" pos="{sx * WX} {sy * WY} {WR}" euler="0 0 {angle}">
          <joint name="tyre{i}" type="slide" axis="0 0 1" stiffness="{A['tyre_k']}" damping="15"/>
          <joint name="roll{i}" axis="1 0 0" damping="0.0005" frictionloss="{hold}" armature="0.0002"/>
          <geom name="wheel{i}" type="cylinder" size="{WR} {WW / 2}" euler="0 90 0" mass="{A['m_wheel']}"
                friction="{c.mu} 0 0" contype="1" conaffinity="0" condim="3"/>
        </body>"""
    gx, gy, gz = gravity(c)
    return mujoco.MjModel.from_xml_string(f"""
    <mujoco><compiler angle="degree"/>
      <option timestep="{c.dt}" integrator="implicitfast" cone="elliptic" impratio="20" noslip_iterations="3"
              gravity="{gx} {gy} {gz}"/>
      <worldbody>
        <geom name="ground" type="plane" size="1 1 .1" friction="{c.mu} 0 0" contype="0" conaffinity="1"/>
        <body name="chassis"><freejoint/>
          <inertial pos="0 {A['com_y']} {A['com_z']}" mass="{m_ch}" diaginertia="{box[0]} {box[1]} {box[2]}"/>{wheels}
          <body name="mast"><joint name="mast" type="slide" axis="0 0 1" damping="60"/>
            <inertial pos="0 -0.007 0.107" mass="{A['m_mast']}" diaginertia="0.0013 0.0010 0.0008"/>
            <body name="carriage"><joint name="carriage" type="slide" axis="0 0 1" damping="60"/>
              <inertial pos="0 -0.018 0.135" mass="{A['m_carriage']}" diaginertia="0.0001 0.0001 0.0001"/>
              <body name="screw"><joint name="screw" axis="0 0 1" damping="0.002" armature="0.0005"/>
                <inertial pos="0 0 0.05" mass="{m_screw}" diaginertia="0.00008 0.00008 0.00001"/>
              </body></body></body></body>
      </worldbody>
      <actuator>
        <position name="lift" joint="carriage" kp="80000" kv="300"/>
        <position name="spindle" joint="screw" kp="60" kv="0.6" forcelimited="true"
                  forcerange="{-SCREW_LIMIT} {SCREW_LIMIT}"/>
      </actuator>
    </mujoco>""")


def cross(a, b):
    """Row-wise cross product; np.cross is slow for small arrays."""
    ax, ay, az = a[..., 0], a[..., 1], a[..., 2]
    bx, by, bz = b[..., 0], b[..., 1], b[..., 2]
    out = np.empty(np.broadcast(a, b).shape)
    out[..., 0], out[..., 1], out[..., 2] = ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx
    return out


class Coil:
    """Soil around the coil: thin slices, each an elastic-plastic spring that softens once it has slipped."""

    def __init__(self, c, s):
        self.s, self.residual = s, c.residual
        self.slip_peak, self.slip_soft = A["slip_peak"] * c.slip_scale, A["slip_soft"] * c.slip_scale
        self.push = s["start_push"] if c.start_push is None else c.start_push
        self.grip_at_once = c.grip_at_once
        self.n = 34
        self.peak = s["self_pull_max"] / self.n
        self.u, self.slip = np.zeros(self.n), np.zeros(self.n)  # stretch and total plastic slip
        self.wind, self.base = 0.0, s["dead_lift"] - s["self_pull_max"]
        self.deepest, self.side, self.xy0, self.plug_load = 0.0, np.zeros(2), None, 0.0

    def step(self, depth, d_depth, d_turn, xy):
        """depth of the tip; d_turn in rad (screwing in is positive). Returns pull down, twist, sideways force."""
        if depth <= 0:
            self.wind, self.side, self.xy0, self.plug_load = 0.0, np.zeros(2), None, 0.0
            return 0.0, 0.0, np.zeros(2)
        self.deepest = max(self.deepest, depth)
        reach = min(depth / DEPTH, 1) * self.n
        k = int(np.ceil(reach))                   # slices the coil has reached, the last one only partly
        # the wire climbs through the soil by what the screw should have advanced minus what it did
        climb = PITCH * d_turn / (2 * np.pi) - d_depth
        u, slip = self.u[:k], self.slip[:k]       # views: changing them changes the state
        self.u[k:] = 0.0
        u += climb
        ratio = 1 - (1 - self.residual) * np.minimum(slip / self.slip_soft, 1)
        over = np.maximum(np.abs(u) - self.slip_peak * ratio, 0)
        u -= np.sign(u) * over
        slip += over
        strength = ratio.sum() / k                # 1 fresh, `residual` when fully remoulded
        pull = self.peak * (u.sum() - (k - reach) * u[-1]) / self.slip_peak
        # start_push is the net push of the first turn, so the coil gets no credit for pulling itself down before a full
        # turn is in the soil: the pull fades in over the same stretch in which the push fades out
        if not self.grip_at_once:
            pull *= np.interp(self.deepest, [PITCH, PITCH + WIRE], [0, 1])
        # the first turn has to be pushed: rises over one wire thickness, gone soon after one pitch
        fresh = self.deepest - depth < 0.001
        tip = self.push * np.interp(depth, [0, WIRE, PITCH, PITCH + WIRE], [0, 1, 1, 0]) if fresh else 0.0
        # twist: the tip cuts at the coil's radius, the wire rubs along its length, the pull adds its share. The rubbing
        # does not fade when the plug shears: twist_in already belongs to soil that the wire has worked through
        t_tip = self.push * R_COIL * min(depth / WIRE, 1) if fresh else 0.0
        t_wall = (self.s["twist_in"] - self.s["start_push"] * R_COIL) * depth / DEPTH
        solid = self.s["cu"] * np.pi * D_OUT**2 / 2 * depth * strength + t_tip   # soil turning as a plug
        cut = t_tip + t_wall + abs(pull) * PULL_TO_TWIST
        self.plug_load = cut / max(solid, 1e-9)   # at 1 the soil inside the coil starts to turn with it
        cap = min(cut, solid)
        self.wind = min(0.05, max(-0.05, self.wind + d_turn))
        # sideways: a short peg in soil
        if self.xy0 is None:
            self.xy0 = xy.copy()
        limit = A["side_np"] * self.s["cu"] * D_OUT * depth
        off = xy - self.xy0
        far = np.hypot(*off)
        if far > 0.002:
            self.xy0 = xy - off * 0.002 / far
            off = xy - self.xy0
        side = -limit * off / 0.002
        return pull - tip, cap * self.wind / 0.05, side


class Foot:
    """Turf under the foot ring: one station per fin. The fins sink first, then the flat face lands."""

    def __init__(self, c, s):
        n, r, thick = c.fin_count, P["foot"]["fin_radius"] / 1000, c.fin_thick / 1000
        a = (np.arange(n) + 0.5) * 2 * np.pi / n
        self.n, self.r, self.mu, self.cu = n, r, c.mu, s["cu"]
        self.at = np.c_[r * np.cos(a), r * np.sin(a), np.zeros(n)]
        self.h_max = c.fin_height / 1000
        self.area = c.area_mm2 * 1e-6 or foot_area()
        self.tip = A["fin_nc"] * s["cu"] * P["foot"]["fin_wide"] / 1000 * thick
        self.skin = A["fin_adhesion"] * s["cu"] * 2 * (FIN + thick)     # N per m of depth
        self.side = c.fin_np * s["cu"] * FIN                            # N per m of depth
        self.stick = A["fin_adhesion"] * s["cu"] * FIN * thick
        self.dead = c.fin_dead
        self.k_face = A["mat_k"] * s["cu"] * 1000 * self.area / n
        self.k_fin = 60000.0
        ri = P["foot"]["inside_d"] / 2000
        ro = np.sqrt(self.area / np.pi + ri**2)
        self.arm = 2 / 3 * (ro**3 - ri**3) / (ro**2 - ri**2) / r   # friction of a flat ring of the same area
        self.bump = c.bump / 1000
        self.k_rim = A["mat_k"] * s["cu"]            # kPa per m of sinking of the flat face
        self.r_rim = P["foot"]["across"] / 2000
        self.set = np.zeros(n)          # how deep each fin has been pushed for good
        self.xy0 = np.full((n, 2), np.nan)
        self.f, self.capacity, self.depth = np.zeros((n, 3)), 0.0, 0.0

    def step(self, pos, vel):
        """pos, vel of the stations on the face plane, world frame. Returns the force on each station."""
        sink = self.bump - pos[:, 2]
        h = np.minimum(np.maximum(sink + self.h_max, 0), self.h_max)
        need = self.tip * np.minimum(h / max(self.dead, 1e-4), 1) + self.skin * h     # the loose thatch gives way first
        fin = self.k_fin * (h - self.set)
        yielding = (fin > need) & (sink < 0)
        self.set = np.where(yielding, h - need / self.k_fin, self.set)
        fin = np.minimum(np.maximum(np.where(sink >= 0, need, fin), 0), need)
        face = self.k_face * np.maximum(sink, 0)
        touching = (fin + face) > 0
        up = np.maximum(fin + face - 25.0 * vel[:, 2] * touching, 0)
        grip = self.side * np.maximum(np.minimum(h, self.set + 1e-4) - self.dead, 0)
        grip += np.minimum(self.mu * fin, self.stick)          # drag under the fin's tip
        limit = grip + self.mu * face * self.arm
        start = np.isnan(self.xy0[:, 0]) | (h <= 0)
        self.xy0[start] = pos[start, :2]
        off = pos[:, :2] - self.xy0
        far = np.sqrt(off[:, 0] ** 2 + off[:, 1] ** 2)
        over = far > A["fin_slip"]
        if over.any():
            self.xy0[over] = pos[over, :2] - off[over] * (A["fin_slip"] / far[over])[:, None]
            off = pos[:, :2] - self.xy0
        self.f[:, :2] = -off * (limit / A["fin_slip"])[:, None] - 4.0 * vel[:, :2] * (h > 0)[:, None]
        self.f[:, 2] = up
        self.capacity = limit.sum() * self.r
        self.depth = h.mean()
        return self.f


def lift_servo_torque(force):
    """Torque per lift servo (N.m) to raise the carriage against a force shared by both lead screws."""
    d2, lead = 0.0070, P["lift"]["lead"] / 1000
    lam, phi = np.arctan(lead / (np.pi * d2)), np.arctan(A["screw_mu"] / np.cos(np.radians(15)))
    return abs(force) / 2 * d2 / 2 * np.tan(lam + phi)


def servo(kind, torque):
    """Straight-line servo model at pack voltage: (highest speed in rad/s, amps) at a torque in N.m at the servo."""
    s = P["servos"][kind]
    v = A["pack_v"] if s["volts"] > 6 else s["volts"]
    k = v / s["volts"]
    x = np.clip(np.abs(torque) / s["stall"], 0, 1)
    return s["no_load_rpm"] * 2 * np.pi / 60 * np.maximum(0.0, k - x), s["no_load_a"] + (s["stall_a"] - s["no_load_a"]) * x


# ------------------------------------------------------------------------------------------------- the sequence
SPEED = dict(first=0.30, screw=0.36)                           # screw turns per second
TRAVEL, SLOW_LIFT, FAST_LIFT = 0.011, 0.005, 0.011             # carriage m/s


def phases(c, proud=0.0):
    """Name, seconds, carriage end position (m below the top of its straight travel), screw turns per second, foot.

    proud: how far the foot face stands above the ground on fins that did not sink in; the stroke loses that much."""
    full = FREE + c.stop_at / 1000
    touch, turn1 = FREE + proud - 0.001, FREE + proud + PITCH * (1 - c.first_lag)
    first = (turn1 - touch) / (PITCH * SPEED["first"] * (1 - c.first_lag))
    out = []
    rest = (full - turn1) / (PITCH * SPEED["screw"] * (1 - c.lag))
    out.append(("Foot down", 0.8, 0.0, 0.0, "down"))
    out.append(("Lower the coil to the turf", touch / TRAVEL if c.full else 0.8, touch, 0.0, "down"))
    out.append(("First turn, pushed", first, turn1, SPEED["first"], "down"))
    if c.snug:
        out.append(("Snug: turn without feed", c.snug / SPEED["first"], turn1, SPEED["first"], "down"))
    out.append(("Screw in", rest, full, SPEED["screw"], "down"))
    if c.shear_turns:
        out.append(("Shearing turns, no feed", c.shear_turns / SPEED["screw"], full, SPEED["screw"], "down"))
    out.append(("Slow lift", 0.020 / SLOW_LIFT, full - 0.020, 0.0, "down"))
    if c.stop_early:
        return out
    out.append(("Lift clear", (full - 0.020) / FAST_LIFT, 0.0, 0.0, "down"))
    out.append(("Foot up", 0.8, 0.0, 0.0, "up"))
    return out


SPUN = np.radians(30)   # the run ends here: the robot has lost its place, and the firmware would have stopped long before
TIPPED = 10.0           # degrees between robot and ground: the push has levered the uphill wheels off, the run ends


def smooth(x):
    return x * x * (3 - 2 * x)


def simulate(c, rate=50):
    """Play one pull. Returns a dict of arrays sampled at `rate` Hz, plus the phase table."""
    s, m = soil(c.soil), build(c)
    d = mujoco.MjData(m)
    coil, foot = Coil(c, s), Foot(c, s)
    ids = {n: m.body(n).id for n in ("chassis", "mast", "carriage", "screw")}
    dof = {n: m.joint(n).dofadr[0] for n in ("mast", "carriage", "screw")}
    adr = {n: m.joint(n).qposadr[0] for n in ("mast", "carriage", "screw")}
    d.qpos[2] = -WEIGHT / 4 / A["tyre_k"] * 0.7
    d.qpos[adr["mast"]] = RAISE
    d.qpos[adr["carriage"]] = 0.0
    dt, every = m.opt.timestep, int(round(1 / rate / m.opt.timestep))
    rows, table, blocked, t0 = [], [], 0.0, 0.0
    settle = [("settle", 0.4, 0.0, 0.0, "up")]
    plan = settle + phases(c)
    tip0 = FREE           # tip above the foot face with the carriage at the top
    car_from, foot_from = 0.0, RAISE
    last = None
    stalled = spun = tipped = None
    angle_cmd = 0.0
    wrench, vel6, bump = np.zeros(6), np.zeros(6), c.bump / 1000
    for k in range(len(plan)):
        name, seconds, car_to, spin, foot_cmd = plan[k]
        if name.startswith("Lower"):
            proud = float(np.clip(d.xpos[ids["mast"]][2] - bump, 0, 0.020))    # felt when the tip meets the ground
            plan = settle + phases(c, proud)
            seconds, car_to = plan[k][1:3]
        steps = int(round(seconds / dt))
        foot_to = RAISE if foot_cmd == "up" else bump * c.foot_follows
        for i in range(steps):
            f = (i + 1) / steps
            car = car_from + (car_to - car_from) * f
            foot_target = foot_from + (foot_to - foot_from) * smooth(min(1.0, f * seconds / 0.6))
            rate_cmd = -2 * np.pi * spin              # clockwise from above is negative
            angle_cmd += rate_cmd * dt
            d.ctrl[:] = (-car, angle_cmd)
            mujoco.mj_step1(m, d)
            d.xfrc_applied[:] = 0
            d.qfrc_applied[:] = 0
            # foot crank: rigid, or a spring in series that lets the foot sink without dragging the chassis along
            q = d.qpos[adr["mast"]]
            if c.link is None or foot_cmd == "up" or f * seconds < 0.6 and foot_from > 0:
                link = -A["link_k"] * (q - foot_target)
            else:
                link = -(c.link + 500.0 * q) - A["link_k"] * max(0.0, q - 0.012)
            d.qfrc_applied[dof["mast"]] = link
            # foot ring on the turf
            R = d.xmat[ids["mast"]].reshape(3, 3)
            arm = foot.at @ R.T
            pos = d.xpos[ids["mast"]] + arm
            mujoco.mj_objectVelocity(m, d, mujoco.mjtObj.mjOBJ_XBODY, ids["mast"], vel6, 0)
            ff = foot.step(pos, vel6[3:] + cross(vel6[:3], arm))
            load = ff[:, 2].sum()
            if foot.depth > 0:       # fins still in their slots hold sideways even when they carry no weight
                lever = pos - d.xipos[ids["mast"]]
                d.xfrc_applied[ids["mast"], :3] = ff.sum(0)
                d.xfrc_applied[ids["mast"], 3:] = cross(lever, ff).sum(0)
            # coil in the soil
            tip = d.xpos[ids["screw"]] + d.xmat[ids["screw"]].reshape(3, 3)[:, 2] * tip0
            deep = bump - tip[2]
            yaw = np.arctan2(d.xmat[ids["chassis"]][3], d.xmat[ids["chassis"]][0])
            angle = d.qpos[adr["screw"]] + yaw
            if last is None:
                last = (tip[2], angle)
            pull, twist, side = coil.step(deep, last[0] - tip[2], last[1] - angle, tip[:2])
            last = (tip[2], angle)
            if deep > 0:
                risen = coil.deepest - deep
                if car_to < car_from:       # the soil under the plug tears over the first 5 mm; a taproot snaps after them
                    pull += coil.base * max(0.0, 1 - risen / 0.005) + c.root * min(risen / 0.005, 1) * (risen < 0.006)
                fs = np.array([side[0], side[1], -pull])
                at = tip + np.array([0, 0, deep / 2])
                d.xfrc_applied[ids["screw"], :3] = fs
                d.xfrc_applied[ids["screw"], 3:] = cross(at - d.xipos[ids["screw"]], fs) + [0, 0, twist]
            mujoco.mj_step2(m, d)
            # a spindle that cannot turn has hit its torque limit
            if spin and deep > 0:
                blocked = blocked + dt if abs(d.qvel[dof["screw"]]) < 0.2 * abs(rate_cmd) else 0.0
                if blocked > 0.3 and stalled is None:
                    stalled = deep * 1000
            up = d.xmat[ids["chassis"]][8]          # cosine of the robot's tilt against the ground
            if i % every == 0 and name != "settle":
                wheel = np.zeros(4)
                for j in range(d.ncon):
                    mujoco.mj_contactForce(m, d, j, wrench)
                    wheel[m.geom_bodyid[max(d.contact[j].geom)] - m.body("wheel0").id] += wrench[0]
                rim = foot.k_rim * max(0.0, bump - d.xpos[ids["mast"]][2] + foot.r_rim * np.sqrt(max(0.0, 1 - R[2, 2] ** 2)))
                rows.append((t0 + i * dt, deep * 1000, -np.degrees(d.qpos[adr["screw"]]),
                             d.qpos[adr["carriage"]] * 1000, d.xpos[ids["mast"]][2] * 1000, pull, twist,
                             np.degrees(yaw), load, *wheel, d.actuator_force[1], d.actuator_force[0],
                             max(ff[:, 2].max() * foot.n / foot.area / 1000, rim), foot.capacity, foot.depth * 1000,
                             np.degrees(np.arccos(min(1, up))), *(d.xpos[ids["mast"]][:2] * 1000), rate_cmd,
                             (car_to - car_from) / seconds, len(table), coil.plug_load))
            if abs(yaw) > SPUN and spun is None:
                spun = deep * 1000
            if up < np.cos(np.radians(TIPPED)) and tipped is None:
                tipped = deep * 1000
            if any(x is not None for x in (stalled, spun, tipped)):
                break
        if name != "settle":
            table.append((name, i * dt + dt, t0))
            t0 += i * dt + dt
        car_from, foot_from = car_to, foot_to
        if any(x is not None for x in (stalled, spun, tipped)):
            break
    keys = ("t depth angle carriage foot pull twist yaw foot_load w0 w1 w2 w3 spindle lift edge_kpa foot_hold "
            "fin_depth tilt x y rate feed phase plug").split()
    out = {k: v for k, v in zip(keys, np.array(rows).T)}
    out.update(case=c, soil=s, phases=table, stalled=stalled, spun=spun, tipped=tipped, area=foot.area)
    return out


def variant(c, **kw):
    return replace(c, **kw)
