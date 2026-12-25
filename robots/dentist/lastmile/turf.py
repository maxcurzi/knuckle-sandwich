"""Procedural turf and a pinhole camera, used to test ground tracking for the last blind stretch.

A lawn is a stack of thin horizontal layers (voxels, 0.5 mm across, 2 mm high). Grass blades, dandelion
leaves and soil are written into it as real 3D shapes, so tall blades hide what is behind them and move
faster through the picture than the soil does (parallax). The camera casts one ray per pixel and takes the
first filled voxel from above.

Axes in this folder: x right, y forward (the drawings use front = -y), z up. Lengths in mm, angles in radians.
"""
import tomllib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter, uniform_filter

PARAMS = tomllib.loads((Path(__file__).parents[1] / "params.toml").read_text())
VOX, DZ, LAYERS = 0.5, 2.0, 27
SOIL, GRASS, DRY, LEAF, RIB, CROWN = 1, 2, 3, 4, 5, 6
PALETTE = np.array([[0, 0, 0], [.30, .22, .15], [.25, .37, .09], [.60, .53, .30],
                    [.20, .37, .09], [.50, .53, .28], [.62, .50, .36]])
GREY = PALETTE @ [.30, .59, .11]
KINDS = ("lawn", "patchy", "young")


# ---------------------------------------------------------------- the lawn
def noise(rng, shape, size_mm):
    """Smooth random field, mean 0 and spread 1, with features of about size_mm."""
    step = max(1, int(size_mm / VOX / 6))
    coarse = [n // step + 3 for n in shape]
    f = gaussian_filter(rng.standard_normal(coarse), size_mm / VOX / step / 2, mode="wrap")
    f = (f - f.mean()) / f.std()
    return np.repeat(np.repeat(f, step, 0), step, 1)[:shape[0], :shape[1]]


class World:
    """One piece of lawn. kind: lawn (closed turf), patchy (clumps and soil gaps), young (soil with seedlings)."""

    def __init__(self, kind, seed, width=290.0, length=1000.0, crown=(0.0, 700.0), overcast=None):
        rng = np.random.default_rng([KINDS.index(kind), seed])
        self.shape = (int(length / VOX), int(width / VOX))
        self.kind, self.width, self.length = kind, self.shape[1] * VOX, self.shape[0] * VOX
        self.mat = np.zeros((LAYERS, *self.shape), np.uint8)
        self.alb = np.zeros_like(self.mat)          # brightness of the material
        self.face = np.zeros_like(self.mat)         # how squarely it faces the sun
        self.crown = crown
        self.crown_d = rng.uniform(8, 12)
        elev = np.radians(rng.uniform(25, 60))      # working hours: an hour after sunrise or later
        azim = rng.uniform(0, 2 * np.pi)
        self.sun = np.array([np.cos(elev) * np.cos(azim), np.cos(elev) * np.sin(azim), np.sin(elev)])
        self.overcast = rng.random() < 0.4 if overcast is None else overcast
        self._soil(rng)
        self._grass(rng)
        self._dandelion(rng)
        self._light()

    def _soil(self, rng):
        n = [noise(rng, self.shape, s) for s in (2.5, 8, 60)]
        relief = {"lawn": 1.0, "patchy": 1.5, "young": 3.0}[self.kind]
        h = np.clip(relief * (0.7 * n[1] + 0.5 * n[0] + 0.7 * n[2]) + relief, 0, 10)
        tone = np.clip(0.55 + 0.11 * n[0] + 0.09 * n[1] + 0.07 * n[2], 0.15, 1)
        for k in range(6):
            on = h >= k * DZ
            self.mat[k][on], self.alb[k][on], self.face[k][on] = SOIL, 255 * tone[on], 190

    def _grass(self, rng):
        # leaves per cm2, cutting height mm, leaf length, leaf width; young = seedlings 2 to 4 weeks old
        per_cm2, cut, length, width = {"lawn": (6.0, rng.uniform(32, 48), 62, 2.8),
                                       "patchy": (4.5, rng.uniform(28, 48), 58, 2.6),
                                       "young": (1.6, rng.uniform(25, 45), 34, 1.2)}[self.kind]
        self.cut = cut
        n = int(per_cm2 * self.width * self.length / 100)
        x, y = rng.uniform(0, self.width, n), rng.uniform(0, self.length, n)
        clump = noise(rng, self.shape, 35) + 0.6 * noise(rng, self.shape, 12)
        here = clump[(y / VOX).astype(int), (x / VOX).astype(int)]
        keep = here > {"lawn": -2.2, "patchy": -0.35, "young": -1.0}[self.kind]
        r = np.hypot(x - self.width / 2 - self.crown[0], y - self.crown[1])
        keep &= rng.random(n) < np.clip((r - 6) / 60, 0.05, 1)       # the rosette shades out the grass
        x, y, n = x[keep], y[keep], keep.sum()
        tall = noise(rng, self.shape, 110)[(y / VOX).astype(int), (x / VOX).astype(int)]
        length = length * np.clip(rng.normal(1, .22, n), .4, 1.6) * np.clip(1 + .13 * tall, .6, 1.4)
        dry = rng.random(n) < {"lawn": .10, "patchy": .14, "young": .03}[self.kind]
        self._ribbons(x, y, rng.uniform(0, 2 * np.pi, n), length, width * rng.uniform(.6, 1.3, n),
                      np.radians(rng.uniform(3, 35, n)) + dry * 0.8, np.radians(rng.uniform(25, 115, n)),
                      np.where(dry, DRY, GRASS), rng.uniform(.55, 1.0, n), cut=cut + 2.5 * tall)

    def _dandelion(self, rng):
        cx, cy = self.width / 2 + self.crown[0], self.crown[1]
        n = rng.integers(11, 18)
        a = 2 * np.pi * (np.arange(n) + rng.uniform(-.35, .35, n)) / n
        flat = 0.0 if self.kind == "young" else 0.25                 # leaves stand up more in tall grass
        self._ribbons(np.full(n, cx) + 3 * np.cos(a), np.full(n, cy) + 3 * np.sin(a), a,
                      rng.uniform(50, 105, n), rng.uniform(13, 22, n),
                      np.radians(rng.uniform(58, 80, n)) - flat, np.radians(rng.uniform(88, 108, n)),
                      np.full(n, LEAF), rng.uniform(.75, 1.0, n), teeth=True, z0=3.0)
        yy, xx = np.ogrid[:self.shape[0], :self.shape[1]]
        disc = np.hypot(xx * VOX - cx, yy * VOX - cy) < self.crown_d / 2
        for k in range(1, 4):
            self.mat[k][disc], self.alb[k][disc], self.face[k][disc] = CROWN, 170, 200

    def _ribbons(self, x, y, azim, length, width, lean0, lean1, mat, tone, cut=None, teeth=False, z0=0.0):
        """Curved strips that start at (x, y) and bend from lean0 to lean1 away from vertical."""
        ns, nq = (280, 56) if teeth else (80, 8)
        s, q = (np.arange(ns) + .5) / ns, np.linspace(-1, 1, nq)
        shape = np.sin(np.pi * np.clip(s, 0, 1) ** 1.6) ** .6 * (.35 + .65 * (s * 6.5 % 1)) if teeth else (1 - s ** 4)
        for i in range(0, len(x), 1500):
            j = slice(i, i + 1500)
            lean = lean0[j, None] + (lean1 - lean0)[j, None] * s ** 1.5
            step = length[j, None] / ns
            out, z = np.cumsum(np.sin(lean), 1) * step, z0 + np.cumsum(np.cos(lean), 1) * step
            ca, sa = np.cos(azim[j])[:, None], np.sin(azim[j])[:, None]
            facing = np.abs(-np.cos(lean) * (ca * self.sun[0] + sa * self.sun[1]) + np.sin(lean) * self.sun[2])
            half = width[j, None] / 2 * shape
            px = (x[j, None] + out * ca)[..., None] - (half * sa)[..., None] * q
            py = (y[j, None] + out * sa)[..., None] + (half * ca)[..., None] * q
            k = (z / DZ).astype(int)[..., None] + np.zeros(nq, int)
            ix, iy = (px / VOX).astype(int), (py / VOX).astype(int)
            ok = (ix >= 0) & (iy >= 0) & (ix < self.shape[1]) & (iy < self.shape[0]) & (k >= 0) & (k < LAYERS)
            if cut is not None:
                ok &= (z < cut[j, None])[..., None]
            m = np.broadcast_to(mat[j, None, None], ok.shape).copy()
            if teeth:
                m[..., np.abs(q) < .10] = RIB
            alb = 255 * tone[j, None, None] * (1 - .28 * np.abs(q)) * (.72 + .28 * s[:, None])
            at = k[ok], iy[ok], ix[ok]
            self.mat[at], self.alb[at] = m[ok], alb[ok]
            self.face[at] = np.broadcast_to((255 * (.25 + .75 * facing))[..., None], ok.shape)[ok]

    def _light(self):
        """Shade under other leaves (sky light) and cast shadows (sun light), each kept as one byte per voxel."""
        self.vox = np.zeros(self.mat.shape, np.uint32)               # material, sky light, sun light in one word
        above, shade, recent = np.zeros(self.shape, np.float32), np.zeros(self.shape, bool), np.zeros(self.shape, bool)
        seen = np.zeros(self.shape, np.float32)
        slope, moved = -self.sun[:2] / self.sun[2] * DZ / VOX, np.zeros(2, int)
        for i, k in enumerate(range(LAYERS - 1, -1, -1)):
            to = np.round(slope * (i + 1)).astype(int)
            shade = np.roll(shade, (to - moved)[::-1], (0, 1))
            moved, alb = to, self.alb[k].astype(np.float32)
            sky = alb * np.exp(-0.16 * uniform_filter(above, 21))
            sun = alb * (self.face[k] / 255.0) * ~shade
            self.vox[k] = self.mat[k] + (sky.astype(np.uint32) << 8) + (sun.astype(np.uint32) << 16)
            shade |= np.roll(recent, to - np.round(slope * i).astype(int), (1, 0))   # skip the layer just above,
            recent = self.mat[k] > 0                                                 # or leaves shade themselves
            above += recent
            seen[recent & (seen == 0)] = k * DZ + 1
        self.canopy = seen.mean()                    # mean height of the surface seen from straight above
        del self.alb, self.face, self.mat


# ---------------------------------------------------------------- the camera
@dataclass
class Camera:
    height: float = PARAMS["camera"]["height"]
    tilt_deg: float = PARAMS["camera"]["tilt_deg"]
    across_deg: float = PARAMS["camera"]["fov_across_deg"]
    along_deg: float = PARAMS["camera"]["fov_along_deg"]
    ahead: float = PARAMS["body"]["length"] / 2     # lens in line with the bumper face (assumed)
    cols: int = 320
    rows: int = 240
    exposure: float = 0.002                         # s
    readout: float = 0.020                          # s, top row to bottom row (rolling shutter, assumed)

    def __post_init__(self):
        self.fx = self.cols / 2 / np.tan(np.radians(self.across_deg / 2))
        self.fy = self.rows / 2 / np.tan(np.radians(self.along_deg / 2))

    def rays(self, col, row):
        """Direction of each pixel in the robot's own frame, for a level robot."""
        u, v = (col + .5 - self.cols / 2) / self.fx, (row + .5 - self.rows / 2) / self.fy
        c, s = np.cos(np.radians(self.tilt_deg)), np.sin(np.radians(self.tilt_deg))
        return np.stack([u, s - v * c, -c - v * s], -1)        # straight ahead of the lens = (0, sin, -cos)

    def pixels(self, d):
        """Inverse of rays: robot-frame direction to column and row."""
        c, s = np.cos(np.radians(self.tilt_deg)), np.sin(np.radians(self.tilt_deg))
        depth = s * d[..., 1] - c * d[..., 2]
        return (d[..., 0] / depth * self.fx + self.cols / 2 - .5,
                (-c * d[..., 1] - s * d[..., 2]) / depth * self.fy + self.rows / 2 - .5)

    def ground(self, along_deg, z=0.0):
        """How far in front of the lens a ray at this angle from straight down meets height z."""
        return (self.height - z) * np.tan(np.radians(along_deg))

    @property
    def near(self):                                 # nearest visible ground, ahead of the lens
        return self.ground(max(self.tilt_deg - self.along_deg / 2, 0))   # behind that is the robot's own nose

    @property
    def far(self):
        return self.ground(self.tilt_deg + self.along_deg / 2)


def rotation(pitch, roll, yaw):
    """Robot to lawn. pitch > 0 nose up, roll > 0 right side down, yaw > 0 to the left. Arrays give a stack."""
    cp, sp, cr, sr, cy, sy = np.cos(pitch), np.sin(pitch), np.cos(roll), np.sin(roll), np.cos(yaw), np.sin(yaw)
    o, i = np.zeros_like(cp), np.ones_like(cp)
    m = lambda *a: np.stack([np.stack(a[j:j + 3], -1) for j in (0, 3, 6)], -2)
    return m(cy, -sy, o, sy, cy, o, o, o, i) @ m(i, o, o, o, cp, -sp, o, sp, cp) @ m(cr, o, sr, o, i, o, -sr, o, cr)


def render(world, cam, pose, t, rng, cols=None, rows=None, colour=False, samples=4, robot_shadow=True):
    """One picture. pose(t) gives (x, y, heave, pitch, roll, yaw) arrays of the point under the corkscrew."""
    cols, rows = cols or (0, cam.cols), rows or (0, cam.rows)
    r, c = np.meshgrid(np.arange(*rows), np.arange(*cols), indexing="ij")
    line, total = (r - rows[0]).ravel(), 0.0
    for n in range(samples):                        # spread over the pixel and over the exposure (motion blur)
        jr, jc = (n * .5 + .25) % 1 - .5, (n + .5) / samples - .5
        when = t + (np.arange(*rows) / cam.rows - .5) * cam.readout + ((n + .5) / samples - .5) * cam.exposure
        x, y, up, pitch, roll, yaw = pose(when)
        rot = rotation(pitch, roll, yaw)
        eye = rot @ np.array([0, cam.ahead, cam.height]) + np.stack([x, y, up], -1)
        d = np.einsum("nij,nj->ni", rot[line], cam.rays((c + jc).ravel(), (r + jr).ravel()), optimize=True)
        eye, slope = eye[line], d[:, :2] / -d[:, 2:]
        mat, sky, sun, z = _march(world, eye, slope)
        if robot_shadow and not world.overcast:
            sun = sun * ~_in_robot_shadow(world, eye, slope, x[line], y[line], yaw[line], z)
        light = (0.9 * sky if world.overcast else 0.40 * sky) + (0.10 if world.overcast else 1.0) * sun
        total = total + (PALETTE[mat] * light[:, None] if colour else GREY[mat] * light)
    img = (total / samples / 255).reshape(*r.shape, *([3] if colour else []))
    img = img * 0.40 / (img @ [.30, .59, .11] if colour else img).mean()        # auto exposure
    img = np.clip(img, 0, 1.0) + rng.standard_normal(img.shape) * np.sqrt(0.012 ** 2 + 0.0006 * np.clip(img, 0, 1))
    img = np.clip(img, 0, 1)
    return img ** (1 / 1.9) if colour else np.round(img * 255).astype(np.float32)


def _march(world, eye, slope):
    ny, nx = world.shape
    word, z_hit = np.zeros(len(eye), np.uint32), np.zeros(len(eye), np.float32)
    left = np.arange(len(eye))
    x0 = ((eye[:, 0] + world.width / 2 + eye[:, 2] * slope[:, 0]) / VOX).astype(np.float32)     # where it meets z = 0
    y0 = ((eye[:, 1] + eye[:, 2] * slope[:, 1]) / VOX).astype(np.float32)
    sx, sy = (slope * DZ / VOX).astype(np.float32).T
    for k in range(LAYERS - 1, -1, -1):
        ix = (x0 - k * sx).astype(np.int32).clip(0, nx - 1)
        iy = (y0 - k * sy).astype(np.int32).clip(0, ny - 1)
        w = world.vox[k].ravel().take(iy * nx + ix)
        hit = w > 0
        word[left[hit]], z_hit[left[hit]] = w[hit], k * DZ
        go = ~hit
        left, x0, y0, sx, sy = left[go], x0[go], y0[go], sx[go], sy[go]
        if not len(left):
            break
    return word & 255, ((word >> 8) & 255).astype(np.float32), ((word >> 16) & 255).astype(np.float32), z_hit


def _in_robot_shadow(world, eye, slope, x, y, yaw, z):
    """True where the straight line to the sun passes through the robot's body (a box)."""
    b = PARAMS["body"]
    p = eye[:, :2] + (eye[:, 2] - z)[:, None] * slope - np.stack([x, y], -1)
    c, s = np.cos(yaw), np.sin(yaw)
    px, py = c * p[:, 0] + s * p[:, 1], -s * p[:, 0] + c * p[:, 1]
    sx, sy = c * world.sun[0] + s * world.sun[1], -s * world.sun[0] + c * world.sun[1]
    lo, hi = np.zeros(len(p)), np.full(len(p), 1e9)
    for a, da, low, high in ((px, sx, -b["width"] / 2, b["width"] / 2), (py, sy, -b["length"] / 2, b["length"] / 2),
                             (z, world.sun[2], b["belly"], b["height"])):
        da = np.where(np.abs(da) < 1e-9, 1e-9, da)
        t1, t2 = (low - a) / da, (high - a) / da
        lo, hi = np.maximum(lo, np.minimum(t1, t2)), np.minimum(hi, np.maximum(t1, t2))
    return lo < hi


# ---------------------------------------------------------------- how the robot moves
class Drive:
    """A straight creep at constant speed with slow random wobble. slip and drift are fractions of the travel."""

    def __init__(self, seed, start, speed=100.0, length=900.0, wobble=1.0):
        rng = np.random.default_rng([77, seed])
        self.start, self.speed = start, speed
        self.freq = rng.uniform(.4, 3.0, (4, 5))
        self.phase = rng.uniform(0, 2 * np.pi, (4, 5))
        # rms size of each: heave mm, pitch, roll, yaw (peaks are about 2.5 times larger)
        self.size = wobble * np.array([1.6, np.radians(.8), np.radians(.8), np.radians(.4)]) * np.sqrt(2 / 5)
        self.drift = rng.uniform(-.02, .02)          # sideways creep
        self.slip = rng.uniform(.02, .08)            # this lawn's average slip
        s = np.linspace(0, length, 200)
        wiggle = [gaussian_filter(rng.standard_normal(260), 25)[30:230] for _ in range(2)]
        wiggle = [w / gaussian_filter(np.eye(1, 260, 130)[0], 25).std() / 260 ** .5 for w in wiggle]
        # slip changes by about 1.2 % rms on the way (1.1 % after clipping), sideways creep by about 0.7 %
        self._s, slip = s, np.clip(self.slip + .010 * wiggle[0], .02, .08)
        self._wheel = np.concatenate([[0], np.cumsum(np.diff(s) / (1 - slip[1:]))])
        self._side = np.concatenate([[0], np.cumsum(np.diff(s) * (self.drift + .006 * wiggle[1][1:]))])

    def wheel(self, travel):
        return np.interp(travel, self._s, self._wheel)

    def side(self, travel):
        return np.interp(travel, self._s, self._side)

    def pose(self, t):
        t = np.atleast_1d(t)
        s = self.speed * t
        w = np.sin(2 * np.pi * self.freq[..., None] * t + self.phase[..., None]).sum(1) * self.size[:, None]
        return self.start[0] + self.side(s), self.start[1] + s, w[0], w[1], w[2], w[3]
