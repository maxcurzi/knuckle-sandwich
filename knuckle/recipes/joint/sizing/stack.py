"""The real axial stack and housing rules of knuckle/recipes/joint/mech/spec.py, as vectorised formulas for the search.

Sizing must predict what `layout` will build, so these are the same rules, not a separate guess:
  - housing diameter: the six M3 screws pass outside the ring teeth (2.0 mm of plastic each side, 1.55 mm if the limit asks);
  - length: rear parts + motor (a constant per motor and output bearing, taken from spec.solve on a baseline design) + face width
            + the front plate under the front bearing (which grows with the pin circle: the cone has to print without support);
  - steel pins come in 18 to 28 mm, so only some face widths can be pinned.
`verify_exact` runs spec.solve on the finished choice and is the last word.
"""
from __future__ import annotations
import functools, math
import numpy as np
from .lib import K

_PIN_LENGTHS = {3.0: (20, 24, 28), 4.0: (18, 20, 22, 24, 26, 28), 5.0: (18, 20, 22, 24, 26, 28)}      # mech/hardware.py PIN_LENGTHS


def _spec():
    from ..mech import spec, hardware
    return spec, hardware


def pin_lengths():
    try:
        return dict(_spec()[1].PIN_LENGTHS)
    except Exception:
        return _PIN_LENGTHS


def pin_window_ok(pin_d, lo, hi):
    """True where a standard steel pin of diameter pin_d (array) has a length in [lo, hi]."""
    pin_d, lo, hi = np.broadcast_arrays(np.asarray(pin_d, float), np.asarray(lo, float), np.asarray(hi, float))
    ok = np.zeros(pin_d.shape, bool)
    for d, lens in pin_lengths().items():
        m = pin_d == d
        for l in lens:
            ok |= m & (lo - 1e-6 <= l) & (l <= hi + 1e-6)
    return ok


def housing_radius(r_in, od_max):
    """Housing radius from the ring root radius (mech/spec.py fit()), 1.55 mm screw walls only if 2.0 mm would break the diameter limit."""
    fit = lambda w: np.ceil((r_in + 0.05 + 2 * (w + K.screw_clear_r_mm) + 0.15) * 4) / 4
    return np.where(2 * fit(K.screw_wall_mm) <= od_max, fit(K.screw_wall_mm), fit(K.screw_wall_tight_mm))


def front_plate(r_pf, pin_R, pin_d, r_i, depth, tf0):
    """Front plate thickness of the planet carrier / pin plate: spec.solve's cone rule. Returns (tf, cone_support)."""
    ri_ = r_i + 0.9
    room = r_pf - (pin_R + pin_d / 2 + 0.4)
    slope = lambda tf: (r_pf - ri_) / (tf - 0.8)
    za = np.maximum(0.8, depth - room / slope(tf0))
    need_fix = (za > 0.8 + 1e-9) | (slope(tf0) > 1.6)
    za2 = np.maximum(0.8, depth - room / 1.6)
    need = za2 + (r_pf - ri_) / 1.6
    tf_a = np.maximum(tf0, np.ceil(need * 20) / 20)
    tf_b = np.maximum(tf0, depth + 1.4)
    tf = np.where(need_fix, np.where(need <= 7.0, tf_a, tf_b), tf0)
    support = need_fix & (need > 7.0)
    return tf, support


@functools.lru_cache(maxsize=256)
def baseline(motor: str, out_bearing: str, kind: str):
    """Constants from spec.solve on a valid baseline design: z of the gear start (g0), rear bearing start, chain height, shim, gap."""
    spec, _ = _spec()
    if kind == "planetary":
        dp = dict(motor=motor, reducer_type="planetary", reducer=dict(zs=12, zp=30, zr=72, module=1.0, n_planets=3, face_mm=14, pa_deg=25, helix_deg=20, clearance_mm=0.065),
                  bearings=dict(output=out_bearing, planet="624-2RS"))
    else:
        dp = dict(motor=motor, reducer_type="cycloidal", reducer=dict(R_mm=33.0, N=12, Rr_mm=3.5, E_mm=1.6, disc_mm=7.0, n_discs=2, n_pins=6, pin_d_mm=4.0, pin_R_mm=20.0, clearance_mm=0.05),
                  bearings=dict(output=out_bearing, eccentric="6802-2RS", roller="MR84ZZ"))
    g = spec.solve(dp, dict(od_max_mm=95, arm_length_m=0.2, payload_kg=0.3), lambda k, d=None: d)
    P = {k: v[0] for k, v in spec.PARAMS.items()}
    p6 = g["p6"]["w"]
    gap = P["fit.running_gap_mm"]
    chain = 0.5 + 3.0 + gap + p6 + 1.6 + P["encoder.air_gap_mm"] + P["encoder.out_chip_height_mm"]      # cf0 -> sensor board
    return dict(g0=float(g["z_gears0"]), brg0=float(g["z_bearing_rear0"]), gap=float(gap), shim=float(P["output.preload_shim_mm"]), chain=float(chain),
                tr=float(P["carrier.rear_plate_mm"]), tf0=float(P["carrier.front_plate_mm"]), face_plate=4.6)


def length_of(b, face, tf, wb):
    """z of the output face = g0 + face + gap + max(chain, tf + shim + bearing width + 1.2) + 4.6 + gap (spec.solve)."""
    return b["g0"] + face + b["gap"] + np.maximum(b["chain"], tf + b["shim"] + wb + 1.2) + b["face_plate"] + b["gap"]


def span_of(b, face, tf):
    """Distance between the centres of the two output bearings."""
    return b["g0"] + face + b["gap"] + tf + b["shim"] - b["brg0"]


def verify_exact(dp: dict, req: dict) -> dict:
    """spec.solve on a finished design point (dict as in sizing.json). Never raises: returns ok, length, od, span or the plain reason."""
    spec, _ = _spec()
    try:
        g = spec.solve(dp, dict(od_max_mm=req["od_max_mm"], arm_length_m=req["arm_length_m"], payload_kg=req["payload_kg"]), lambda k, d=None: d)
    except Exception as e:                                            # the geometry solver's own words
        return dict(ok=False, reason=str(e))
    return dict(ok=True, length_mm=float(g["length"]), od_mm=float(2 * g["Ro"]), span_mm=float(g["z_bearing_front0"] - g["z_bearing_rear0"]),
                tf_mm=float(g["tf"]), mass_note="", stack={k: g[k] for k in ("z_gears0", "z_gears1")})
