"""The crank and the rod: where the tray is, how fast it changes its mind, and what that takes from the motor. Closed forms, SI units inside."""
import math


def tray_mm(turn: float, r: float, rod: float) -> float:
    """How far the tray has moved from the end of its stroke, in mm, for this many turns of the crank."""
    a = 2 * math.pi * turn
    return r * math.cos(a) + math.sqrt(rod ** 2 - (r * math.sin(a)) ** 2) - (r + rod)


def rod_turn(turn: float, r: float, rod: float) -> float:
    """How far the rod leans, in turns."""
    return -math.asin(r * math.sin(2 * math.pi * turn) / rod) / (2 * math.pi)


def accel(turn: float, r: float, rod: float, w: float) -> float:
    """Acceleration of the tray in m/s2, along the guides."""
    a, k = 2 * math.pi * turn, r / rod
    root = math.sqrt(1 - (k * math.sin(a)) ** 2)
    d2 = -math.cos(a) - k * (math.cos(2 * a) / root + (k * math.sin(2 * a)) ** 2 / (4 * root ** 3))
    return r / 1000 * w ** 2 * d2


def torque(turn: float, r: float, rod: float, w: float, mass: float, drag: float) -> float:
    """Torque on the crank in Nm: pushing the tray, and dragging it over its bearings."""
    a, k, h = 2 * math.pi * turn, r / rod, 1e-5
    v = (tray_mm(turn + h, r, rod) - tray_mm(turn - h, r, rod)) / (2 * h) / 1000 / (2 * math.pi)      # m per radian
    return (mass * accel(turn, r, rod, w) + math.copysign(drag, v)) * v


def centres(belt: float, big: float, small: float) -> float:
    """Distance between two pulleys for a closed belt of this length, all in mm."""
    c = (belt - math.pi * (big + small) / 2) / 2
    for _ in range(20):
        c = (belt - math.pi * (big + small) / 2 - (big - small) ** 2 / (4 * c)) / 2
    return c
