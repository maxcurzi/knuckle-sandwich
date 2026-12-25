"""Measure the robot's travel by following the grass texture from one picture to the next.

1. Rectify: use the camera geometry and the motion sensor's pitch, roll and heading to redraw a square of
   ground in front of the bumper as if seen from straight above. The ground is taken as a flat plane at z = 0.
2. Match: find the shift between two such squares, by phase correlation or by block matching.
3. Scale: grass stands above the plane and so seems to move too fast. calibrate() removes that factor by
   comparing with a reference (satellite position) over the drive just before the blind stretch.
"""
import numpy as np
from scipy.fft import irfft2, rfft2
from scipy.ndimage import gaussian_filter, map_coordinates

from turf import render, rotation

CELL, SIZE = 1.25, 128                               # mm per cell, cells: a square of 160 x 160 mm
_f = np.hypot(np.fft.fftfreq(SIZE)[:, None], np.fft.rfftfreq(SIZE)[None])
BAND = np.exp(-(_f / 0.16) ** 2) * (1 - np.exp(-(_f / 0.03) ** 2))   # drop slow shading and pixel noise
HANN = np.outer(np.hanning(SIZE), np.hanning(SIZE))


class MotionSensor:
    """Pitch, roll and heading as the robot knows them: fixed tilt error, fresh noise and a small time lag."""

    def __init__(self, rng, offset_deg=1.0, noise_deg=0.06, lag=0.005):
        self.offset = np.radians(offset_deg) * rng.standard_normal(3) * [1, 1, 0]
        self.noise, self.lag, self.rng = np.radians(noise_deg), lag, rng

    def read(self, drive, t):
        angles = np.array([a[0] for a in drive.pose(t - self.lag)[3:]])
        return angles + self.offset + self.noise * self.rng.standard_normal(3)


def window(cam, margin_deg=3.0):
    """Ground square used for tracking (nearest edge, ahead of the lens) and the picture area that covers it."""
    first = cam.ahead + cam.near + 4.0
    corners = np.array([[x, y, 0] for x in (-1, 1) for y in (0, 1)]) * [SIZE * CELL / 2 + 6, SIZE * CELL + 12, 0]
    c, r = cam.pixels(corners + [0, first - 6, 0] - [0, cam.ahead, cam.height])
    m = np.radians(margin_deg) * cam.fx
    box = lambda v, n: (int(max(0, v.min() - m)), int(min(n, v.max() + m)))
    return first, box(c, cam.cols), box(r, cam.rows)


def rectify(frame, cam, first, shift, corner):
    """Top view of the square, moved by shift (x, y). frame = picture and measured angles; corner = the
    column and row of its first pixel in the full picture."""
    img, angles = frame
    g = np.arange(SIZE) * CELL
    x, y = np.meshgrid(g - SIZE * CELL / 2 + shift[0], g + first + shift[1])
    ground = np.stack([x, y, np.zeros_like(x)], -1)
    c, r = cam.pixels(ground @ rotation(*angles) - [0, cam.ahead, cam.height])
    return map_coordinates(img, [r - corner[1], c - corner[0]], order=1, mode="nearest")


def _parabola(a, b, c):
    d = a - 2 * b + c
    return 0.0 if d == 0 else np.clip(0.5 * (a - c) / d, -.5, .5)


def phase_shift(a, b, reach=6.0):
    """Shift of b against a in mm (x, y), searched within reach, and the height of the match peak."""
    fa, fb = rfft2((a - a.mean()) * HANN), rfft2((b - b.mean()) * HANN)
    cross = fa * fb.conj()
    peak = np.fft.fftshift(irfft2(cross / (np.abs(cross) + 1e-3 * np.abs(cross).mean()) * BAND, (SIZE, SIZE)))
    m, n = SIZE // 2, int(reach / CELL)
    part = peak[m - n:m + n + 1, m - n:m + n + 1]
    i, j = np.unravel_index(part.argmax(), part.shape)
    i, j = i + m - n, j + m - n
    dy = i - m + _parabola(peak[i - 1, j], peak[i, j], peak[i + 1, j])
    dx = j - m + _parabola(peak[i, j - 1], peak[i, j], peak[i, j + 1])
    return np.array([dx, dy]) * CELL, peak[i, j] / BAND.mean()


def block_shift(a, b, reach=6.0, blocks=4):
    """Same, as the median over 4 x 4 blocks matched by smallest squared difference."""
    a, b = (gaussian_filter(p, .8) - gaussian_filter(p, 8) for p in (a, b))
    n = int(reach / CELL)
    inner, size = slice(n + 2, SIZE - n - 2), (SIZE - 2 * n - 4) // blocks
    cost = np.empty((2 * n + 1, 2 * n + 1, blocks, blocks))
    for i in range(-n, n + 1):
        for j in range(-n, n + 1):
            d = (a[inner, inner] - np.roll(b, (i, j), (0, 1))[inner, inner])[:size * blocks, :size * blocks] ** 2
            cost[i + n, j + n] = d.reshape(blocks, size, blocks, size).sum((1, 3))
    found = []
    for q in np.ndindex(blocks, blocks):
        c = cost[(..., *q)]
        i, j = np.unravel_index(c.argmin(), c.shape)
        if 0 < i < 2 * n and 0 < j < 2 * n:
            found.append([j - n + _parabola(c[i, j - 1], c[i, j], c[i, j + 1]),
                          i - n + _parabola(c[i - 1, j], c[i, j], c[i + 1, j])])
    return (np.median(found, 0) * CELL if found else np.zeros(2)), len(found) / blocks ** 2


def follow(world, cam, drive, travel, fps=12.0, seed=0, match=phase_shift, samples=2, sensor=None):
    """Drive the given distance and track. Returns true, wheel and texture position (x, y) at every frame."""
    rng = np.random.default_rng([5, seed])
    sensor = sensor or MotionSensor(rng)
    first, cols, rows = window(cam)
    corner = (cols[0], rows[0])
    step = np.array([0.0, 1.1 * drive.speed / fps])   # the commanded step, 10 % off, only centres the search
    true, wheel, texture, score, last = [], [], [np.zeros(2)], [], None
    for t in np.arange(0, travel / drive.speed, 1 / fps):
        img = render(world, cam, drive.pose, t, rng, cols, rows, samples=samples)
        now = img, sensor.read(drive, t)
        x, y = (v[0] for v in drive.pose(t)[:2])
        true.append([x - drive.start[0], y - drive.start[1]])
        wheel.append([0.0, drive.wheel(drive.speed * t)])
        if last is not None:
            guess = step.copy()
            for reach in (6.0, 2.5):                  # second pass starts from the first answer, so the window
                a = rectify(last, cam, first, guess / 2, corner)              # no longer pulls it to zero
                b = rectify(now, cam, first, -guess / 2, corner)
                move, s = match(a, b, reach)
                guess = guess + move
            texture.append(texture[-1] + guess)
            score.append(s)
        last = now
    return {k: np.array(v) for k, v in dict(true=true, wheel=wheel, texture=texture, score=score).items()}

