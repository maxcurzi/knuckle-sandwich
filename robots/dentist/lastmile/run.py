"""How well can the robot place its corkscrew on a dandelion it can no longer see?

Each simulated drive renders a lawn, creeps 400 mm towards a dandelion (the strip, where wheels and texture are
scaled against the satellite position), takes a last look at the crown, then drives the blind stretch. The
result is the distance between corkscrew and crown when each way of measuring says "arrived".

    uv run python robots/dentist/lastmile/run.py track     # main case, 7 to 9 min on 3 processes
    uv run python robots/dentist/lastmile/run.py sweep     # other cameras, speeds, frame rates, 2 min each; or name single cases
    uv run python robots/dentist/lastmile/run.py report    # results.json and the two figures

Tracks are kept in .cache, so the report can be redone without rendering again.
"""
import json
import os
import sys
import time

os.environ["OMP_NUM_THREADS"] = "1"
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.special import ndtr

import track
from turf import CROWN, DZ, KINDS, PARAMS, Camera, Drive, World, _march

HERE = Path(__file__).parent
CACHE = HERE / ".cache"

# Assumptions that are not in params.toml
SPEED = 100.0           # mm/s, creep speed for the approach
FPS = 12.0
STRIP = 400.0           # mm of driving before the last look, used to scale wheels and texture
LOOK_MARGIN_DEG = 2.0   # lens mounted, or its picture cut off, this much further forward than drawn. (How the robot stands
                        # hardly matters: 2 degrees nose up or down moves the nearest visible ground by 0.2 mm.)
LOOK_MARGIN_MM = 25.0   # rosette that must still show on the near side of the crown
FIX_NOISE = 5.0         # mm rms, satellite travel over the strip (two averaged fixes a few seconds apart)
RANGE_NOISE = 5.0       # mm rms, grass height from the range sensors
SLIP = (0.02, 0.08)
CROWN_ERRORS = (5.0, 8.0)   # mean distance error of the camera's crown position, mm
CROWN_SIZES = (8.0, 12.0)
LUCK = 10               # satellite and range sensor errors drawn per simulated drive
DRAWS = 200             # detection errors drawn for each of those


def last_look(cam):
    """Ground distance from the corkscrew to the crown at the last useful look."""
    edge = max(cam.tilt_deg - cam.along_deg / 2, 0) + LOOK_MARGIN_DEG
    return cam.ahead + cam.ground(edge) + LOOK_MARGIN_MM


def recessed(cam, back, below):
    """The same if the lens sits this far behind the bumper face, with the opening cut this far down below the lens."""
    edge = max(cam.tilt_deg - cam.along_deg / 2, np.degrees(np.arctan(back / below))) + LOOK_MARGIN_DEG
    return cam.ahead - back + cam.ground(edge) + LOOK_MARGIN_MM


# ---------------------------------------------------------------- simulated drives
def job(a):
    kind, seed, cam, speed, fps, match = a
    cam = Camera(**cam)
    start, blind = (0.0, 15.0 - cam.ahead), last_look(cam)
    travel = STRIP + blind + 30
    lens_end = 15 + travel + cam.near + 4 + track.SIZE * track.CELL
    world = World(kind, seed, width=270.0, length=lens_end + 70, crown=(0.0, start[1] + STRIP + blind))
    drive = Drive(1000 * KINDS.index(kind) + seed, start, speed=speed, length=travel + 50)
    r = track.follow(world, cam, drive, travel, fps=fps, seed=seed, match=getattr(track, match))
    luck = np.random.default_rng([9, KINDS.index(kind), seed]).standard_normal(2)      # satellite and range noise
    return dict(r, cut=world.cut, canopy=world.canopy, kind=KINDS.index(kind), seed=seed, blind=blind, height=cam.height, luck=luck)


def simulate(name, seeds, cam=None, speed=SPEED, fps=FPS, match="phase_shift"):
    jobs = [(k, s, cam or {}, speed, fps, match) for s in seeds for k in KINDS]
    t = time.time()
    with ProcessPoolExecutor(3) as pool:
        runs = list(pool.map(job, jobs))
    CACHE.mkdir(exist_ok=True)
    np.save(CACHE / f"{name}.npy", np.array(runs, dtype=object), allow_pickle=True)
    print(f"{name}: {len(runs)} drives in {time.time() - t:.0f} s", flush=True)


def load(name):
    return list(np.load(CACHE / f"{name}.npy", allow_pickle=True))      # written by simulate() above


def many(runs):
    """Each drive several times over, with fresh satellite and range sensor errors (the same ones for every case)."""
    luck = np.random.default_rng(13).standard_normal((len(runs), LUCK, 2))
    return [dict(r, luck=v) for r, l in zip(runs, luck) for v in l]


FEWER = ("half_resolution", "half_frame_rate", "search_speed", "block_matching")      # 6 seeds x 3 lawns; the others 12 x 3
SWEEP = {                                   # name: settings (a new camera also gets new grass)
    "tilt_20": dict(cam=dict(tilt_deg=20.0)),
    "tilt_35": dict(cam=dict(tilt_deg=35.0)),
    "tilt_45": dict(cam=dict(tilt_deg=45.0)),
    "height_160": dict(cam=dict(height=160.0)),
    "height_212": dict(cam=dict(height=212.0)),
    "half_resolution": dict(cam=dict(cols=160, rows=120)),
    "half_frame_rate": dict(fps=FPS / 2),
    "search_speed": dict(speed=1000 * PARAMS["mission"]["search_speed_mps"]),
    "block_matching": dict(match="block_shift"),
    "slow_readout": dict(cam=dict(readout=0.033)),      # rolling shutter as slow as 30 pictures per second allow
}


# ---------------------------------------------------------------- estimators
METHODS = ["wheels, raw", "wheels, usual slip removed", "wheels, scaled", "texture, flat ground assumed",
           "texture, grass height measured", "texture, scaled", "fused"]
GATE_SPAN = 4           # frames, about 33 mm of creep


def in_strip(r, reading):
    """Reading at the end of the scaling strip, which is where the last look happens."""
    return np.interp(STRIP, r["true"][:, 1], reading)


class Estimators:
    """Turn wheel and texture readings into travel. Constants are learned on the tuning drives only."""

    def __init__(self, tuning, fix_noise=FIX_NOISE, strip=STRIP):
        self.fix_noise, self.strip = fix_noise, strip   # strip: how much of the approach is used for scaling
        gain = np.array([in_strip(r, r["texture"][:, 1]) / STRIP for r in tuning])
        height, seen = np.array([r["height"] for r in tuning]) * (1 - 1 / gain), [r["canopy"] for r in tuning]
        self.fit = np.polyfit(seen, height, 1)          # mean height a range sensor sees to the height the tracker follows
        self.weight, self.gate = 0.5, np.inf
        ends = np.array([[self.stop(r, m)[1] for m in ("wheels, scaled", "texture, scaled")] for r in tuning])
        c = np.cov(ends.T)                              # least-variance weight for the wheels
        self.weight = float(np.clip((c[1, 1] - c[0, 1]) / (c[0, 0] + c[1, 1] - 2 * c[0, 1]), 0, 1))
        self.gate = 4 * np.std(np.concatenate([self.gap(r) for r in tuning]))

    def scales(self, r):
        """Factors that make wheels and texture agree with the best estimate of travel over the strip."""
        wheel, tex = (np.diff(np.interp([STRIP - self.strip, STRIP], r["true"][:, 1], r[k][:, 1]))[0] for k in ("wheel", "texture"))
        noise = self.fix_noise
        fix = self.strip + noise * r["luck"][0]
        usual, usual_sd = wheel * (1 - np.mean(SLIP)), wheel * np.ptp(SLIP) / 12 ** .5
        ref = (fix / noise ** 2 + usual / usual_sd ** 2) / (1 / noise ** 2 + 1 / usual_sd ** 2)
        return ref / wheel, ref / tex

    def gap(self, r):
        """Disagreement between scaled wheels and scaled texture over the last few frames."""
        kw, kt = self.scales(r)
        d = kw * r["wheel"][:, 1] - kt * r["texture"][:, 1]
        return d - np.concatenate([np.full(GATE_SPAN, d[0]), d[:-GATE_SPAN]])

    def travel(self, r, method):
        """Estimated (sideways, forward) position at every frame."""
        wheel, tex, (kw, kt) = r["wheel"], r["texture"], self.scales(r)
        if method == "wheels, raw":
            return wheel
        if method == "wheels, usual slip removed":
            return wheel * (1 - np.mean(SLIP))
        if method == "wheels, scaled":
            return wheel * kw
        if method == "texture, flat ground assumed":
            return tex
        if method == "texture, grass height measured":
            return tex * (1 - np.polyval(self.fit, r["canopy"] + RANGE_NOISE * r["luck"][1]) / r["height"])
        if method == "texture, scaled":
            return tex * kt
        # When the two disagree, follow the texture. That is right if the wheels slip and wrong if the tracker lost a step
        # (see travel_error_with_trouble), so the real robot should stop, back up and look again instead.
        w = np.where(np.abs(self.gap(r)[1:]) > self.gate, 0.0, self.weight)
        ahead = np.cumsum(w * np.diff(wheel[:, 1]) * kw + (1 - w) * np.diff(tex[:, 1]) * kt)
        return np.stack([tex[:, 0] * kt, np.concatenate([[0], ahead])], 1)

    def stop(self, r, method):
        """Placement error (sideways, forward) in mm when this estimate says the crown is under the corkscrew."""
        true, est = r["true"], self.travel(r, method)
        true, est = (v - [in_strip(r, v[:, 0]), in_strip(r, v[:, 1])] for v in (true, est))
        k = min(np.searchsorted(est[:, 1], r["blind"]), len(est) - 1)       # first frame past the target
        f = (r["blind"] - est[k - 1, 1]) / (est[k, 1] - est[k - 1, 1])
        t, e = (v[k - 1] + f * (v[k] - v[k - 1]) for v in (true, est))
        return t[0] - e[0], t[1] - r["blind"]

    def noticed(self, r):
        """Do wheels and texture disagree by more than the limit anywhere in the blind stretch?"""
        return bool(np.any(np.abs(self.gap(r)[r["true"][:, 1] > STRIP]) > self.gate))


# ---------------------------------------------------------------- results
def spread(e):
    d = np.hypot(*np.asarray(e).T)
    return dict(mean=d.mean(), p90=np.quantile(d, .9), worst=d.max(), forward_bias=np.mean(e, 0)[1],
                forward_sd=np.std(e, 0)[1], sideways_sd=np.std(e, 0)[0])


def capture(errors, crown_error, coil=PARAMS["screw"]["inside_d"], extra=0.0):
    """Add detection errors to the travel errors: total distance, and how often the crown is inside the coil.
    extra = rms error in each direction from things this model leaves out (stopping, mast play, camera mounting)."""
    rng = np.random.default_rng(21)
    sd = np.hypot(crown_error / np.sqrt(np.pi / 2), extra)      # two normal directions with this mean distance
    d = np.hypot(*(np.repeat(errors, DRAWS, 0) + sd * rng.standard_normal((len(errors) * DRAWS, 2))).T)
    crown = rng.uniform(*CROWN_SIZES, len(d))
    return dict(mean=d.mean(), p90=np.quantile(d, .9), p99=np.quantile(d, .99),
                whole_crown_inside=np.mean(d + crown / 2 <= coil / 2), crown_centre_inside=np.mean(d <= coil / 2),
                missed_completely=np.mean(d - crown / 2 > coil / 2 + PARAMS["screw"]["wire_d"]),
                coil_inside_for_90pc=np.quantile(2 * d + crown, .9))


def largest_crown_error(errors, chance, coil=PARAMS["screw"]["inside_d"]):
    """Largest mean detection error that still gets the whole crown inside this often."""
    e = np.arange(0.0, 12.0, 0.1)
    ok = [x for x in e if capture(errors, x, coil)["whole_crown_inside"] >= chance]
    return max(ok) if ok else None


def with_slip_event(r):
    """The wheels lose a quarter of their travel for 60 mm of the blind stretch, for example on wet leaves."""
    wheel = r["wheel"].copy()
    wheel[:, 1] += np.clip(r["true"][:, 1] - STRIP - 50, 0, 60) * (1 / (1 - .25) - 1)
    return dict(r, wheel=wheel)


def with_wandering_slip(r, low, high, over=100.0):
    """The same drive, but the slip wanders over the whole range every few hundred mm instead of staying near one value."""
    rng, mm = np.random.default_rng([11, r["kind"], r["seed"]]), np.arange(0, r["true"][-1, 1] + 20)
    wave = gaussian_filter1d(rng.standard_normal(len(mm)), over / 2, mode="wrap") * (np.pi ** .5 * over) ** .5
    wheel = r["wheel"].copy()
    wheel[:, 1] = np.interp(r["true"][:, 1], mm, np.cumsum(1 / (1 - low - (high - low) * ndtr(wave))) - 1)
    return dict(r, wheel=wheel)


def with_lost_steps(r, n):
    """The tracker misses n steps in the blind stretch: a dropped picture, dirt or dew on the lens, wind in the grass."""
    step = np.diff(r["texture"], axis=0, prepend=0)
    k = np.searchsorted(r["true"][:, 1], STRIP + 50)
    step[k:k + n] = 0
    return dict(r, texture=np.cumsum(step, 0))


def flat_check(readout, layer=0):
    """On flat, level ground with perfect angles the tracker should return the true travel. Returns percent error.
    With the ground lifted by some layers it should over-read by exactly h / (camera height - h)."""
    world, cam = World("young", 1, length=700.0, crown=(0, 2000)), Camera(readout=readout)
    soil = world.vox[0].copy()
    world.vox[:] = 0
    world.vox[layer] = soil
    sensor = track.MotionSensor(np.random.default_rng(0), 0, 0, 0)
    r = track.follow(world, cam, Drive(1, (0, 15 - cam.ahead), wobble=0), 300, sensor=sensor)
    sideways, forward = 100 * (r["texture"][-1] - r["true"][-1]) / r["true"][-1, 1]
    return dict(sideways_percent=sideways, forward_percent=forward)


def crown_visible(kind, seeds=range(200, 210)):
    """Share of the crown's top that grass and leaves leave in view at the last look."""
    cam, share = Camera(), []
    eye = np.array([0, cam.ahead, cam.height])
    for seed in seeds:
        world = World(kind, seed, width=270.0, length=last_look(cam) + 260, crown=(0.0, last_look(cam)))
        x, y = np.meshgrid(*[np.linspace(-.5, .5, 25) * world.crown_d] * 2)
        on = np.hypot(x, y) < world.crown_d / 2
        ray = np.stack([x[on], y[on] + last_look(cam), np.full(on.sum(), 3 * DZ)], -1) - eye
        share.append(np.mean(_march(world, eye + 0 * ray, ray[:, :2] / -ray[:, 2:])[0] == CROWN))
    return dict(median=np.median(share), least=min(share), lawns_with_less_than_half=np.mean(np.array(share) < .5))


def geometry(cam):
    look = last_look(cam) - cam.ahead
    angle = lambda y: np.degrees(np.arctan(y / cam.height))
    mid = cam.ground(cam.tilt_deg)
    return dict(nearest_visible_ahead_of_bumper=cam.near, farthest_visible_ahead_of_bumper=cam.far,
                blind_at_best=cam.ahead + cam.near, blind_in_practice=last_look(cam),
                crown_visible_before_last_look=cam.ahead + cam.far - last_look(cam),
                crown_shift_per_degree_of_camera_mounting=cam.height * np.radians(1) / np.cos(np.radians(angle(look))) ** 2,
                crown_shift_per_degree_of_stance_or_slope=last_look(cam) * np.radians(1) * look / cam.height,
                mm_per_pixel_at_last_look=cam.height / np.cos(np.radians(angle(look))) ** 2 / cam.fy,
                crown_shift_per_5mm_height_at_last_look=5 * look / cam.height,
                crown_shift_per_5mm_height_mid_picture=5 * mid / cam.height)


def scaling_quality(runs):
    """Percent change of the scale factor between the strip and the blind stretch: what scaling cannot remove."""
    out = {}
    for name in ("wheel", "texture"):
        q = []
        for r in runs:
            a, y = in_strip(r, r[name][:, 1]), r["true"][:, 1]
            q.append((np.interp(STRIP + r["blind"], y, r[name][:, 1]) - a) / r["blind"] / (a / STRIP) - 1)
        out[name] = 100 * np.std(q)
    return out


def rounded(v):
    if isinstance(v, dict):
        return {k: rounded(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, np.ndarray)):
        return [rounded(x) for x in v]
    return round(float(v), 3) if isinstance(v, (float, np.floating)) else v


def report():
    tuning, drives = many(load("tuning")), load("main")
    runs, est, seen = many(drives), Estimators(tuning), geometry(Camera())["crown_visible_before_last_look"]
    err = {m: np.array([est.stop(r, m) for r in runs]) for m in METHODS}
    none = np.zeros((len(runs), 2))
    kinds = np.array([r["kind"] for r in runs])
    gain = np.array([in_strip(r, r["texture"][:, 1]) / STRIP for r in runs])
    best = ("wheels, scaled", "texture, scaled", "fused")
    trouble = {"none": runs, "wheels slip 25 % for 60 mm": [with_slip_event(r) for r in runs],
               "texture loses 1 step": [with_lost_steps(r, 1) for r in runs],
               "texture loses 2 steps": [with_lost_steps(r, 2) for r in runs]}
    wander = {f"{lo:.0%} to {hi:.0%}": [with_wandering_slip(r, lo, hi) for r in runs] for lo, hi in (SLIP, (.02, .20))}
    table = lambda e, cases, methods: {n: {m: spread([e.stop(r, m) for r in rs]) for m in methods} for n, rs in cases.items()}
    raised = {f"{h:g} mm": dict(measured=flat_check(0.0, int(h / 2))["forward_percent"], expected=100 * h / (Camera().height - h))
              for h in (10.0, 20.0, 40.0)}

    def swept(runs):
        """One changed setting against the design, on lawns and satellite errors with the same seeds."""
        same = [r for r in drives if r["seed"] <= max(q["seed"] for q in runs)]
        e, e0 = (np.array([est.stop(q, "texture, scaled") for q in many(v)]) for v in (runs, same))
        each, each0 = (np.hypot(*v.T).reshape(-1, LUCK).mean(1) for v in (e, e0))
        return dict(blind=runs[0]["blind"], drives=len(runs), scale_change_percent=scaling_quality(runs),
                    texture_scaled=spread(e), mean_as_designed=each0.mean(), change=np.mean(each - each0),
                    change_standard_error=np.std(each - each0) / len(each) ** .5)

    out = dict(
        assumptions=dict(creep_speed_mm_s=SPEED, frames_per_s=FPS, picture=[Camera().cols, Camera().rows],
                         slip=SLIP, scaling_strip_mm=STRIP, satellite_travel_noise_mm=FIX_NOISE,
                         grass_height_sensor_noise_mm=RANGE_NOISE, crown_sizes_mm=CROWN_SIZES, lens_in_line_with_bumper=True,
                         drives_main=len(drives), drives_tuning=len(tuning) // LUCK, satellite_errors_per_drive=LUCK),
        geometry=geometry(Camera()),
        blind_if_lens_is_behind_the_bumper={f"{back:g} mm back, opening {below:g} mm below the lens": recessed(Camera(), back, below)
                                            for back, below in ((5, 40), (10, 30), (10, 156))},
        other_cameras={f"tilt {t:g}, height {h:g}": geometry(Camera(tilt_deg=t, height=h))
                       for t, h in ((20, 190), (24.5, 190), (35, 190), (45, 190), (28, 160), (28, 212))},
        flat_ground_check=flat_check(0.0), flat_ground_with_rolling_shutter=flat_check(Camera().readout),
        raised_ground_overread_percent=raised,
        crown_share_visible_at_last_look={k: crown_visible(k) for k in KINDS},
        texture_overreads_travel_by={k: dict(mean=gain[kinds == i].mean() - 1, least=gain[kinds == i].min() - 1,
                                             most=gain[kinds == i].max() - 1) for i, k in enumerate(KINDS)},
        scale_change_percent=scaling_quality(drives),
        fused_weight_of_wheels=est.weight, fused_gate_mm=est.gate,
        travel_error={m: spread(e) for m, e in err.items()},
        travel_error_by_lawn={k: {m: spread(err[m][kinds == i]) for m in best} for i, k in enumerate(KINDS)},
        travel_error_with_trouble=table(est, trouble, ("wheels, usual slip removed", *best)),
        trouble_noticed_share={n: np.mean([est.noticed(r) for r in rs]) for n, rs in trouble.items()},
        travel_error_if_slip_wanders=table(est, wander, ("wheels, usual slip removed", *best)),
        travel_error_by_satellite_noise={f"{n:g} mm": table(Estimators(tuning, n), {"": runs}, best)[""] for n in (2.0, 5.0, 10.0, 1000.0)},
        travel_error_scaled_only_while_crown_is_visible={"strip_mm": seen, **table(Estimators(tuning, strip=seen), {"": runs}, best)[""]},
        with_crown_error={f"{c:g} mm": {m: capture(e, c) for m, e in {**err, "perfect travel": none}.items()}
                          for c in CROWN_ERRORS},
        whole_crown_inside_with_unmodelled_error={f"{x:g} mm rms each way": {f"{c:g} mm": capture(err["fused"], c, extra=x)["whole_crown_inside"]
                                                                            for c in CROWN_ERRORS} for x in (0.0, 1.0, 2.0, 3.0)},
        largest_mean_crown_error_for={f"{p:.0%} inside, {coil:g} mm coil": largest_crown_error(err["fused"], p, coil)
                                      for p in (.7, .8, .9) for coil in (20.0, 26.0, 30.0)},
        sweep={n: swept(load(n)) for n in SWEEP if (CACHE / f"{n}.npy").exists()})
    (HERE / "results.json").write_text(json.dumps(rounded(out), indent=1) + "\n")
    return out, err


if __name__ == "__main__":
    stage, names = (sys.argv[1:2] or ["report"])[0], sys.argv[2:]
    if stage == "track":
        simulate("tuning", range(100, 112))
        simulate("main", range(0, 36))
    elif stage == "sweep":
        for n in names or SWEEP:
            simulate(n, range(6 if n in FEWER else 12), **SWEEP[n])
    else:
        import figures
        figures.draw(*report())
