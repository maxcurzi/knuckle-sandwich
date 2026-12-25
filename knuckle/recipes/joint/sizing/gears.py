"""Gear and cycloid geometry helpers, all vectorised over numpy arrays. Lengths in mm, angles in radians unless named _deg."""
from __future__ import annotations
import numpy as np
from .lib import K

# Lewis form factor Y for 20 deg full-depth teeth (Shigley / Norton tables, loaded at the tip)
_Z = np.array([12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 24, 26, 28, 30, 34, 38, 43, 50, 60, 75, 100, 150, 300, 1e4], float)
_Y = np.array([.245, .261, .277, .290, .296, .303, .309, .314, .322, .328, .331, .337, .346, .353, .359, .371, .384, .397, .409,
               .422, .435, .447, .460, .472, .485])


def lewis_y(z, pa_deg, helix_deg=0.0):
    """Lewis Y of the normal-plane virtual gear. Pressure-angle scaling is an estimate (strength of the thicker root)."""
    zv = np.asarray(z, float) / np.cos(np.radians(helix_deg)) ** 3
    y20 = np.interp(np.log(np.maximum(zv, 12.0)), np.log(_Z), _Y)
    return y20 * (1 + K.lewis_pa_gain_per_deg * (np.asarray(pa_deg, float) - 20.0))


def alpha_t(pa_deg, helix_deg):
    return np.arctan(np.tan(np.radians(pa_deg)) / np.cos(np.radians(helix_deg)))


def undercut_min_teeth(pa_deg, helix_deg):
    at = alpha_t(pa_deg, helix_deg)
    return 2 * np.cos(np.radians(helix_deg)) / np.sin(at) ** 2


def contact_ratio_external(z1, z2, mod_t, pa_deg, helix_deg):
    """Transverse contact ratio of an external pair, standard teeth (addendum = normal module)."""
    at = alpha_t(pa_deg, helix_deg)
    mn = mod_t * np.cos(np.radians(helix_deg))
    r1, r2 = z1 * mod_t / 2, z2 * mod_t / 2
    ra1, ra2 = r1 + mn, r2 + mn
    rb1, rb2 = r1 * np.cos(at), r2 * np.cos(at)
    a = r1 + r2
    ok1 = np.sqrt(np.maximum(ra1**2 - rb1**2, 0)); ok2 = np.sqrt(np.maximum(ra2**2 - rb2**2, 0))
    pb = np.pi * mod_t * np.cos(at)
    return (ok1 + ok2 - a * np.sin(at)) / pb


def hertz_estar(E1, E2, nu=None):
    """Effective modulus, MPa: 1/E* = (1-nu^2)(1/E1 + 1/E2)."""
    nu = K.poisson if nu is None else nu
    return 1.0 / ((1 - nu**2) * (1.0 / E1 + 1.0 / E2))


def cycloid_rho_min(R, N, E, n_c=96):
    """Smallest convex radius of curvature of the pin-centre curve q(phi) = (R - E e^{i phi}) e^{i phi/(N-1)} (closed form in cos phi).
    The disc lobe tip then has radius rho_min - Rr; undercut-free needs rho_min > Rr. Reproduces checks.json (9.9 mm at R33 N12 E1.6)."""
    R, N, E = np.broadcast_arrays(np.asarray(R, float), np.asarray(N, float), np.asarray(E, float))
    shape = R.shape
    # the curve depends on (R, N, E) only: evaluate each distinct triple once
    key = (np.round(R.ravel() * 1000).astype(np.int64) * 10_000_000 + np.round(N.ravel()).astype(np.int64) * 100_000
           + np.round(E.ravel() * 1000).astype(np.int64))
    _, first, inv = np.unique(key, return_index=True, return_inverse=True)
    inv = inv.ravel()
    R, N, E = R.ravel()[first][None, :], N.ravel()[first][None, :], E.ravel()[first][None, :]
    m = 1.0 / (N - 1)
    c = np.cos(np.linspace(0, np.pi, n_c))[:, None]
    A = m**2 * R**2 + (1 + m) ** 2 * E**2
    B = 2 * m * (1 + m) * R * E
    C = m**3 * R**2 + (1 + m) ** 3 * E**2
    D = m * (1 + m) * (1 + 2 * m) * R * E
    sp = np.maximum(A - B * c, 1e-12)
    cross = C - D * c
    good = cross > 1e-9
    rho = np.where(good, sp**1.5 / np.where(good, cross, 1.0), np.inf)
    return rho.min(axis=0)[inv].reshape(shape)
