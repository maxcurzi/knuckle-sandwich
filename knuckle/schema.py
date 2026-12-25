"""The shared contract. Every stage reads and writes these models, and nothing else.

Units are SI except where the field name says otherwise (_mm, _deg, _g, _gbp, _c, _nm = newton metre).
Electrical convention: star-equivalent phase-neutral R and L, Kt in Nm per ampere of phase-current AMPLITUDE
(FOC q axis, amplitude-invariant). Never mix in RMS or DC-input currents.
Every element a human can point at has a stable entity id "<kind>:<name>", see `Entity`.
"""
from __future__ import annotations
from typing import Any, Literal
from pydantic import BaseModel, Field, ConfigDict

Confidence = Literal["datasheet", "measured", "vendor", "calculated", "estimate", "unknown"]
Status = Literal["pass", "warn", "fail", "unknown"]


class M(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


# ---------------------------------------------------------------- intent: designs/<name>/design.toml
class Requirements(M):
    torque_peak_nm: float = 3.0
    torque_peak_s: float = 2.0
    torque_cont_nm: float = 1.2
    speed_min_rad_s: float = 12.0          # at the output, while delivering torque_cont_nm
    bus_v: float = 24.0
    od_max_mm: float = 95.0
    length_max_mm: float = 100.0
    mass_max_g: float = 850.0
    backlash_max_deg: float = 1.0
    bom_max_gbp: float = 170.0
    ambient_c: float = 25.0
    arm_length_m: float = 0.20
    payload_kg: float = 0.30
    can_bus: bool = True
    output_encoder: bool = True


class Lock(M):
    """A human decision the agent must respect. `target` is an entity id."""
    target: str
    value: Any = None
    reason: str = ""
    by: str = "engineer"


class DesignIntent(M):
    name: str
    title: str = ""
    brief: str = ""                        # the prompt, verbatim
    requirements: Requirements = Requirements()
    params: dict[str, Any] = {}            # overrides: "param:reducer.type" -> "planetary"
    locks: list[Lock] = []


# ---------------------------------------------------------------- stage outputs
class DesignPoint(M):
    """sizing.json: the discrete choices, picked by search over the library."""
    motor: str
    driver: str
    mcu: str
    reducer_type: Literal["planetary", "cycloidal"]
    ratio: float
    reducer: dict[str, float | int]        # planetary: zs zp zr module n_planets face_mm pa_deg helix_deg clearance_mm
    #                                        cycloidal: R_mm N Rr_mm E_mm disc_mm n_discs n_pins pin_d_mm pin_R_mm clearance_mm
    bearings: dict[str, str]               # role -> library id
    material_gears: str
    material_housing: str
    material_carrier: str
    i_peak_a: float
    i_cont_a: float
    predicted: dict[str, float]            # torque_peak_nm, torque_cont_nm, speed..., od_mm, length_mm, mass_g, backlash_deg, bom_gbp, efficiency
    search: dict[str, Any] = {}            # candidates evaluated, seconds, pareto list for the UI


class Layout(M):
    """layout.json: the axial stack and envelopes shared by mechanics and electronics. z=0 rear face, +z output."""
    od_mm: float
    length_mm: float
    z: dict[str, tuple[float, float]]      # part or bay -> (z0, z1)
    board_radius_mm: float                 # circuit carrier outline
    board_thickness_mm: float
    board_keepouts: list[dict[str, float]] # {x, y, r} circles in board coordinates (mm)
    board_front_height_mm: float           # free height, motor side
    board_rear_height_mm: float            # free height, rear cap side
    motor_wire_exit: tuple[float, float]   # x, y where the three phase wires reach the board
    encoder_axis_mm: tuple[float, float] = (0.0, 0.0)
    output_encoder: dict[str, float] = {}  # x, y, z, gear teeth, ratio to output


Role = Literal["fixed", "motor", "planet", "disc", "output", "encoder_gear"]


class Part(M):
    id: str                                # "part:sun"
    name: str
    kind: Literal["printed", "bought", "module", "wire", "fastener"]
    role: Role = "fixed"                   # how it moves; the viewer animates from this
    index: int = 0                         # planet or disc number
    qty: int = 1
    material: str = ""
    mass_g: float = 0.0
    files: dict[str, str] = {}             # step, stl, glb node name
    transform: list[float] = Field(default_factory=lambda: [1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1])  # row-major 4x4, mm
    explode: tuple[float, float, float] = (0, 0, 0)   # unit direction * mm at full explode
    print: dict[str, Any] = {}             # orientation, supports, walls, infill
    library_id: str = ""


class Sourced(M):
    value: float
    unit: str = ""
    confidence: Confidence = "estimate"
    source: str = ""
    rand: tuple[float, float] | None = None  # multiplicative domain-randomisation range


class Plant(M):
    """plant.json: the ONE parameter set used by Rust, MuJoCo, OpenModelica, firmware and the UI."""
    params: dict[str, Sourced]


PLANT_KEYS = """
v_bus i_peak i_cont R L Kt pole_pairs J_rotor b_rotor tc_rotor alpha_cu
ratio eta tc_out ts_out vs_stribeck b_out backlash k_out c_out J_out
arm_m arm_l arm_J payload_m g
C_w R_wh C_h R_ha T_amb T_w_max T_h_max
enc_motor_bits enc_out_bits enc_delay dt_ctrl
""".split()
# tc_* Coulomb, ts_* static friction (Nm, at that side of the reducer); backlash is the total free angle at the output (rad)


class Module(M):
    """A board or connector placed on the printed circuit carrier."""
    id: str                                # "module:driver"
    library_id: str
    side: Literal["front", "rear"]
    x: float; y: float; rot_deg: float
    pins: dict[str, tuple[float, float]]   # pin name -> board x, y (mm, seen from the FRONT)


class Net(M):
    id: str                                # "net:VM"
    pins: list[str]                        # "driver.VM"
    wire_mm: float = 0.5                   # conductor diameter
    current_a: float = 0.1
    kind: Literal["power", "phase", "signal", "ground"] = "signal"


class Wire(M):
    id: str                                # "wire:W07"
    net: str
    side: Literal["front", "rear"]
    path: list[tuple[float, float]]        # mm, corner points
    a: str; b: str                         # pins or junctions it joins
    cut_mm: float                          # cut length including solder tails
    r_mohm: float = 0.0
    rise_k: float = 0.0


class Electronics(M):
    modules: list[Module]
    nets: list[Net]
    wires: list[Wire] = []
    pin_map: dict[str, str] = {}           # firmware signal -> MCU pin, e.g. PWM_A -> GPIO7
    drc: dict[str, Any] = {}


class Check(M):
    id: str                                # "check:thermal.winding"
    domain: Literal["mechanical", "electrical", "thermal", "control", "learning", "print", "cost", "model"]
    title: str
    value: float | None = None
    limit: float | None = None
    unit: str = ""
    sense: Literal["max", "min", "info"] = "max"
    status: Status = "unknown"
    margin: float | None = None            # fraction of the limit left; negative means failing
    method: str = ""                       # one plain sentence: how it was worked out
    confidence: Confidence = "calculated"
    entities: list[str] = []
    evidence: str = ""                     # artefact path


class Entity(M):
    id: str                                # kind:name; kinds: req param part module net wire pin block signal plot check step file
    title: str
    domain: str
    value: Any = None
    unit: str = ""
    note: str = ""
    confidence: Confidence | None = None
    source: str = ""
    depends_on: list[str] = []             # upstream entity ids; the UI walks these to show the knock-on effects


class Anchor(M):
    """Where exactly a comment is pinned on its entity."""
    point: tuple[float, float, float] | None = None   # 3D, joint coordinates, mm
    plot: tuple[float, float] | None = None           # data coordinates


class Message(M):
    author: Literal["engineer", "knuckle"]
    ts: str
    text: str
    kind: Literal["comment", "explain", "study", "proposal", "flag"] = "comment"
    ref: str = ""                          # study id or variant id


class Thread(M):
    id: str
    entity: str
    anchor: Anchor = Anchor()
    variant: str = "head"
    status: Literal["open", "working", "answered", "resolved"] = "open"
    messages: list[Message] = []


class StageRecord(M):
    name: str
    key: str
    seconds: float
    cached: bool
    ok: bool
    error: str = ""


class Ask(M):
    """Something the person asked for, as a number, in designs that are not a joint: `Requirements` only knows joints."""
    key: str                               # entity "req:<key>"
    label: str
    unit: str = ""
    sense: Literal["max", "min"]
    wanted: float
    check: str = ""                        # id of the check that answers it


class Manifest(M):
    """build/<design>/<variant>/manifest.json: everything the studio needs. Paths are relative to its folder."""
    design: str
    variant: str
    parent: str = ""
    title: str = ""
    created: str = ""
    intent: DesignIntent
    metrics: dict[str, float] = {}         # headline numbers, same keys across variants so they can be compared
    checks: list[Check] = []
    entities: list[Entity] = []
    stages: list[StageRecord] = []
    files: dict[str, str] = {}             # logical name -> relative path
    kind: Literal["joint", "robot"] = "joint"   # what the seven slabs of the studio stand for: studio/src/data/kinds/
    asks: list[Ask] = []                   # replaces intent.requirements where the design is not a joint
