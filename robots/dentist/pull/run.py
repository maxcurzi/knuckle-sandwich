"""Runs the weed-pull cases and writes results.json and trace.json. Then run figures.py.

    uv run python robots/dentist/pull/run.py            (three processes, about two minutes)
"""
import json
from dataclasses import asdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

import model as M
from model import A, Case, G, P, WEIGHT, variant

HERE = Path(__file__).parent
SOILS = P["soil"]["names"]
SLOPES = [(0, "up"), (10, "up"), (10, "down"), (10, "across"), (15, "up"), (15, "down"), (15, "across")]
LIMITS = dict(yaw_deg=5.0, slide_mm=5.0, kpa_established=20.0, kpa_young=10.0, servo_nm=P["screw"]["spindle_limit"])
DISC = 4.0             # mm, thickness of the release disc at the top of the coil
TOP = P["screw"]["depth"] + P["screw"]["release_room"]     # mm of coil from the tip to its top
MIDDLE = 16.0          # kPa, softer than the moist case
DESIGN = Case()        # everything as in params.toml


def summary(o):
    """The few numbers that matter from one simulated pull."""
    c, coil = o["case"], o["depth"] > 0
    names = [p[0] for p in o["phases"]]
    start = np.isin(o["phase"], [i for i, n in enumerate(names) if n.startswith(("First", "Snug"))])
    wheels = np.sum([o[f"w{i}"] for i in range(4)], axis=0)
    hold = o["foot_hold"] + c.mu * wheels * M.R_WHEEL
    yaw = np.abs(o["yaw"])
    slide = np.hypot(o["x"] - o["x"][start][0], o["y"] - o["y"][start][0])
    fail = {word: o[key] for word, key in (("tips", "tipped"), ("spins", "spun"), ("stalls", "stalled")) if o[key] is not None}
    out = next(iter(fail), "holds")
    if out == "holds" and (yaw.max() > LIMITS["yaw_deg"] or slide.max() > LIMITS["slide_mm"]):
        out = "shifts"
    plug = o["angle"].max() / 360 * P["screw"]["pitch"]        # how far the soil has risen inside the coil
    return dict(
        soil=c.soil, slope=c.slope, heading=c.heading, outcome=out, fails_at_mm=fail.get(out),
        yaw_deg=yaw.max(), slide_mm=slide.max(), tilt_deg=o["tilt"][coil].max(),
        wheels_off=sum(o[f"w{i}"][start].min() < 0.1 for i in range(4)),
        push_n=-o["pull"].min(), pull_n=o["pull"].max(), foot_load_n=o["foot_load"].max(), edge_kpa=o["edge_kpa"].max(),
        servo_nm=np.abs(o["spindle"][coil]).max() / M.GEAR / A["gear_eff"], twist_nm=o["twist"].max(),
        hold_over_twist=(hold / np.maximum(o["twist"], 0.05))[coil & (o["twist"] > 0.05)].min(),
        depth_mm=o["depth"].max(), foot_sinks_mm=-o["foot"].min(), plug_mm=plug, plug_room_left_mm=TOP - DISC - plug, seconds=o["t"][-1])


def clean(v):
    """Plain, rounded numbers for JSON."""
    if isinstance(v, dict):
        return {str(k): clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, np.ndarray)):
        return [clean(x) for x in v]
    if isinstance(v, (float, np.floating)):
        return round(float(v), 3)
    return v.item() if isinstance(v, np.generic) else v


def job(item):
    key, case = item
    o = M.simulate(case)
    keep = key[0] == "strength" and key[2] == 0 or key == ("grid", "moist", 0, "up")
    return key, summary(o), {k: o[k] for k in ("depth", "twist", "foot_hold", "spindle", "w0", "w1", "w2", "w3", "yaw")} if keep else None


def cases():
    """Every run, by name. They stop after the slow lift, when all the peaks are past."""
    todo, quick = {}, variant(DESIGN, stop_early=True)
    for soil in ("young", MIDDLE, "moist", "firm"):
        for slope, way in SLOPES:
            todo[("grid", soil, slope, way)] = variant(quick, soil=soil, slope=float(slope), heading=way)
    for lag in (0.0, 0.05, 0.10, 0.15, 0.20):
        for snug in (0.0, 0.15):
            for slope in (0.0, 10.0):
                todo[("lag", lag, snug, slope)] = variant(quick, lag=lag, snug=snug, slope=slope)
    for kpa in (6, 10, 13, 16, 18, 20, 21, 22, 23, 24, 25, 26, 28, 32, 45):
        for slope in (0.0, 10.0):
            todo[("strength", kpa, slope)] = variant(quick, soil=float(kpa), slope=slope, heading="down")
    fins = dict(no_fins=dict(fin_height=0.01), as_drawn={}, eight_shorter_ones=dict(fin_count=8, fin_height=8.0),
                blunt_studs=dict(fin_count=8, fin_height=8.0, fin_thick=3.0), eight_mm=dict(fin_height=8.0), ten_mm=dict(fin_height=10.0),
                fifteen_mm=dict(fin_height=15.0))
    for name, kw in fins.items():
        for slope in (0.0, 10.0):
            todo[("fins", name, slope)] = variant(quick, slope=slope, **kw)
    push = M.soil("moist")["start_push"]
    for name, kw in dict(as_drawn={}, soil_breaks_sooner=dict(slip_scale=0.5), soil_breaks_later=dict(slip_scale=2.0),
                         keeps_70_percent=dict(residual=0.7), keeps_35_percent=dict(residual=0.35),
                         start_push_20_percent_more=dict(start_push=1.2 * push), start_push_50_percent_more=dict(start_push=1.5 * push),
                         start_push_a_third_less=dict(start_push=push / 1.5),
                         fins_hold_a_quarter_less=dict(fin_np=1.5), fins_hold_half=dict(fin_np=1.0),
                         slippery_grass=dict(mu=0.2), dry_grass=dict(mu=0.6), lighter_robot=dict(mass_g=2200.0),
                         old_foot=dict(area_mm2=6836.0), half_time_step=dict(dt=0.0005), quarter_time_step=dict(dt=0.00025)).items():
        for slope in (0.0, 10.0):
            todo[("sensitivity", name, slope)] = variant(quick, slope=slope, heading="down", **kw)
    # the ground under the foot is a little higher or lower than under the wheels
    for bump in (-10, -5, -3, 3, 5, 10):
        for how in (False, True):
            todo[("uneven", bump, "stops on the ground" if how else "fixed stroke")] = variant(quick, bump=float(bump), foot_follows=how)
    for newton in (20, 40, 60, 80):
        todo[("root", newton)] = variant(quick, root=float(newton))
    return todo


# ----------------------------------------------------------------------------------------------- hand calculations
def balance_point(mass_g, foot_down, carriage):
    """Centre of mass (y, z in m) from the masses in ASSUMED; carriage = how far it has moved down the mast."""
    up = 0 if foot_down else M.RAISE
    screw = P["screw"]["mass"] / 1000
    parts = [(4 * A["m_wheel"], 0, M.WR), (A["m_mast"], -0.007, 0.107 + up), (A["m_carriage"], -0.018, 0.135 + up - carriage),
             (screw, 0, 0.05 + up - carriage)]
    chassis = mass_g / 1000 - sum(p[0] for p in parts)
    parts.append((chassis, A["com_y"], A["com_z"]))
    return tuple(sum(p[0] * p[i] for p in parts) / (mass_g / 1000) for i in (1, 2))


def start_by_hand():
    """Push the robot can give before the uphill wheels go light, against the push the first turn needs.

    Moments about the downhill wheels: push x half track = weight across the slope - weight down the slope x height."""
    rows = []
    for mass in (2400.0, P["body"]["target_mass"], 2900.0):
        y, h = balance_point(mass, True, M.FREE)
        for slope in (0, 10, 15):
            s, k = np.sin(np.radians(slope)), np.cos(np.radians(slope))
            for way, arm in (("up", M.WY - y), ("down", M.WY + y), ("across", M.WX)):
                half = M.WX if way == "across" else M.WY
                give = mass / 1000 * G * min(k, (k * arm - s * h) / half)
                for name in SOILS:
                    need = M.soil(name)["start_push"]
                    rows.append(dict(mass_g=mass, slope=slope, heading=way, soil=name, need_n=need, before_wheels_lift_n=give,
                                     margin_n=give - need))
    return h * 1000, y * 1000, rows


def twist_arms():
    """Newton-metres of hold per newton of load, wet grass (0.35)."""
    mu, foot = 0.35, M.Foot(DESIGN, M.soil("moist"))
    return dict(mu=mu, wheel_pointed_mm=mu * M.R_WHEEL * 1000, foot_ring_mm=mu * foot.arm * foot.r * 1000,
                cost_of_pull_mm=M.PULL_TO_TWIST * 1000, steer_needed_deg=M.AXIS_ANGLE, steer_limit_deg=P["wheel"]["steer_limit_deg"])


# --------------------------------------------------------------------------------------- servos, time and battery
def above_ground():
    """What happens between two pulls, from ../handover: name, seconds, torque at the screw servo, small servos working."""
    n = (P["screw"]["depth"] - DISC) / P["screw"]["pitch"] * 1.0
    return [("Park the release disc", 1.0, 0.1, 0), ("Tip the screw back", P["tip"]["top_travel"] / 11.0, 0.0, 0), ("Paddle to the front", 0.6, 0.0, 1),
            ("Push the weed out: screw in reverse", n / 1.0, 0.5, 0), ("Paddle packs the weed", 1.0, 0.0, 1),
            ("Tip the screw forward", P["tip"]["top_travel"] / 11.0, 0.0, 0)]


def drives(o):
    """Servo load, time and battery energy, phase by phase, for the full moist pull."""
    s, el = P["servos"], P["electronics_w"]
    base_w = sum(el.values()) / P["battery"]["converter"]
    hang = (A["m_carriage"] + P["screw"]["mass"] / 1000) * G
    small_w = s["small"]["volts"] * M.servo("small", s["small"]["rated"])[1] * 0.6 / P["battery"]["converter"]
    rows, at = [], 0.0

    def add(name, seconds, torque, lift, spindle_on, lift_on, small):
        nonlocal at
        amps_s = np.where(spindle_on, M.servo("spindle", torque)[1], 0.0)
        amps_l = 2 * M.servo("lift", lift)[1] * lift_on
        joules = (np.mean(A["pack_v"] * (amps_s + amps_l)) + small * small_w + base_w) * seconds
        rows.append(dict(phase=name, start_s=at, seconds=seconds, servo_nm=float(np.max(torque * spindle_on)), spindle_a=float(np.max(amps_s)),
                         lift_nm_each=float(np.max(lift * lift_on)), joules=joules, joules_without_electronics=joules - base_w * seconds))
        at += seconds

    add("Point the wheels at the screw", 0.7, np.zeros(1), np.zeros(1), 0, 0, 4)
    for i, (name, seconds, _) in enumerate(o["phases"]):
        q = o["phase"] == i
        lift = np.array([M.lift_servo_torque(f + hang) for f in o["pull"][q]])
        working = abs(o["feed"][q][0]) > 0 or np.abs(o["pull"][q]).max() > 5
        add(name, seconds, np.abs(o["spindle"][q]) / M.GEAR / A["gear_eff"], lift, float(np.abs(o["rate"][q][0]) > 0.01), float(working),
            1 if name.startswith("Foot") else 0)
    up = np.array([M.lift_servo_torque(hang)])
    for name, seconds, torque, small in above_ground():
        add(name, seconds, np.array([torque]), up, float(torque > 0), float("screw" in name and "Tip" in name), small)
    busy = np.isin(o["phase"], [i for i, p in enumerate(o["phases"]) if p[0].startswith(("First", "Snug", "Screw"))])
    torque = np.abs(o["spindle"][busy]) / M.GEAR / A["gear_eff"]
    lift_worst = max(r["lift_nm_each"] for r in rows)
    rpm = lambda kind, t: float(M.servo(kind, t)[0] * 60 / 2 / np.pi)
    return dict(phases=rows, total_s=at, total_j=sum(r["joules"] for r in rows),
                spindle=dict(worst_nm=torque.max(), rms_nm=float(np.sqrt((torque**2).mean())), rated_nm=s["spindle"]["rated"],
                             stall_at_pack_nm=s["spindle"]["stall"] * A["pack_v"] / s["spindle"]["volts"],
                             seconds_over_rated=float((torque > s["spindle"]["rated"]).sum() / 50),
                             rpm_needed=M.SPEED["screw"] * 60 * M.GEAR, rpm_available=rpm("spindle", torque.max())),
                lift=dict(worst_nm_each=lift_worst, stall_nm=s["lift"]["stall"], share_of_stall=lift_worst / s["lift"]["stall"],
                          rpm_needed=M.TRAVEL * 1000 / P["lift"]["lead"] * 60, rpm_available=rpm("lift", lift_worst)),
                foot_crank=foot_crank())


def foot_crank():
    """Torque on the small foot servo while it stands the robot on fins that have not sunk in yet (moist soil)."""
    r, proud = P["foot"]["raise"] / 2, P["foot"]["fin_height"]
    t = WEIGHT * r / 1000 * np.sin(np.arccos(1 - proud / r))
    small = P["servos"]["small"]
    return dict(torque_nm=t, rated_nm=small["rated"], stall_nm=small["stall"])


def write_trace(o):
    fields = dict(t="t", depth_mm="depth", screw_deg="angle", carriage_mm="carriage", foot_mm="foot",
                  vertical_n="pull", twist_nm="twist", yaw_deg="yaw", phase="phase")
    data = {k: np.round(o[v], 4 if k in ("t", "twist_nm") else 2).tolist() for k, v in fields.items()}
    meta = dict(about="One simulated pull in moist soil, flat ground, wet grass.", rate_hz=50,
                phases=[dict(name=n, start_s=round(b, 3), seconds=round(s, 3)) for n, s, b in o["phases"]],
                meaning=dict(depth_mm="coil tip below the undisturbed ground; negative means above it",
                             screw_deg="turn of the coil relative to the robot, positive = screwing in (clockwise from above)",
                             carriage_mm="carriage on the mast, 0 = top of its straight travel, negative = lower",
                             foot_mm="height of the flat face of the foot ring above the ground",
                             vertical_n="net pull of the soil on the coil: positive pulls the robot down",
                             twist_nm="twist of the soil on the coil; it turns the robot counter-clockwise from above when positive",
                             yaw_deg="turn of the whole robot, counter-clockwise from above is positive"))
    (HERE / "trace.json").write_text(json.dumps({**meta, **data}))


def main():
    todo = cases()
    with Pool(3) as pool:
        done = {k: (s, c) for k, s, c in pool.imap(job, todo.items(), chunksize=1)}
    full = M.simulate(variant(DESIGN, full=True))
    write_trace(full)
    com, com_y, start = start_by_hand()

    def pick(tag, *names):
        return [dict(zip(names, k[1:]), **s) for k, (s, _) in done.items() if k[0] == tag]

    amps = lambda nm: float(M.servo("spindle", nm / M.GEAR / A["gear_eff"])[1])
    refuse, lines = [], {}
    for k, (s, c) in done.items():
        if k[0] == "strength":
            ok = s["outcome"] == "holds" and s["edge_kpa"] <= LIMITS["kpa_established"] and s["servo_nm"] <= LIMITS["servo_nm"] * 0.99
            refuse.append(dict(kpa=k[1], slope_down=k[2], passes=bool(ok), outcome=s["outcome"], edge_kpa=s["edge_kpa"], servo_nm=s["servo_nm"]))
            if c:
                end = int(np.argmax(c["depth"])) + 1
                lines[str(k[1])] = dict(depth=c["depth"][:end][::3], amps=[amps(abs(x)) for x in c["spindle"][:end][::3]])
    out = dict(
        limits=LIMITS, assumed=A, design=asdict(DESIGN), weight_n=WEIGHT, foot_area_mm2=M.foot_area() * 1e6,
        centre_of_mass_height_mm=com, centre_of_mass_y_mm=com_y, soils={n: M.soil(n) for n in SOILS}, start_by_hand=start,
        twist_arms=twist_arms(),
        dead_lift_by_hand={n: dict(foot_kpa=(M.soil(n)["dead_lift"] + WEIGHT) / M.foot_area() / 1000) for n in SOILS},
        grid=pick("grid", "k_soil", "k_slope", "k_way"), lag=pick("lag", "lag", "snug", "k_slope"), fins=pick("fins", "fins", "k_slope"),
        sensitivity=pick("sensitivity", "change", "k_slope"), uneven=pick("uneven", "bump_mm", "foot"), root=pick("root", "root_n"),
        refuse=refuse, drives=drives(full), full_pull=summary(full), amps_curves=lines,
        curves={f: np.round(v[::4], 3) for f, v in done[("grid", "moist", 0, "up")][1].items()})
    (HERE / "results.json").write_text(json.dumps(clean(out), indent=1))


if __name__ == "__main__":
    main()
