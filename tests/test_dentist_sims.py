"""Quick checks of the dandelion robot's other simulations: the whole lawn, the way into the bin, the last blind centimetres."""
import importlib
import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROBOT = Path(__file__).resolve().parents[1] / "robots" / "dentist"


def load(folder, *names):
    """The folders have files of the same name, so each import starts from a clean slate."""
    for name in ("model", "run", "figures", "rig", "robot", "lawn", "crown", "track", "turf"):
        sys.modules.pop(name, None)
    sys.path.insert(0, str(ROBOT / folder))
    try:
        return [importlib.import_module(n) for n in names]
    finally:
        sys.path.remove(str(ROBOT / folder))


# ---- the whole lawn -----------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def mission():
    return load("mission", "run")[0]


def test_coil_takes_a_centred_crown_and_misses_a_far_one():
    crown, = load("mission", "crown")
    off = np.linspace(0, 25, 200)
    for rule in crown.RULES:
        g = crown.grip(off, 5.0, 14.0, rule)
        assert g[0] == 1 and g[-1] == 0 and (np.diff(g) <= 0).all()
    a = dict(radius_mm=[4.0, 6.0], root_holds=0.95, own_share=0.5)
    assert crown.chance(0.01, 28.0, a) == pytest.approx([0.95, 1 - 0.05**2])
    first, second = zip(*(crown.chance(e, 28.0, a) for e in (3.0, 5.0, 8.0)))
    assert first == tuple(sorted(first, reverse=True)) and all(s > f for f, s in zip(first, second))


def test_a_short_mission_ends_on_the_dock(mission):
    case = dict(seed=5, crown_error=5.0, params={"mission.hours": 0.2})
    out = mission.simulate(case)
    assert out["docked"] and out["outside_s"] == 0 and out["pulls"] >= 1
    assert sum(out["fates"].values()) == out["weeds"]
    assert out["pulled"] == mission.simulate(case)["pulled"]        # the same seed gives the same run


def test_saved_missions_add_up():
    out = json.loads((ROBOT / "mission" / "results.json").read_text())
    rows = [r for name, case in out.items() if name != "crown model" for r in case["runs"]]
    assert len(rows) >= 20
    for r in rows:
        assert sum(r["fates"].values()) == r["weeds"] and r["pulled"] <= r["weeds"]


# ---- into the bin and out of it -----------------------------------------------------------------------------
def test_one_weed_goes_into_the_bin_and_out_of_the_door():
    M, R = load("handover", "model", "rig")
    rig = R.Rig([M.Weed()], M.Layout())
    rig.drop()
    assert not rig.lost() and rig.packed >= R.FULL
    rig.empty()
    assert not rig.still_inside()


# ---- the last centimetres -----------------------------------------------------------------------------------
def test_the_camera_finds_a_known_shift():
    track, = load("lastmile", "track")
    n = track.SIZE
    big = np.random.default_rng(2).normal(size=(n + 40, n + 40))
    big = sum(np.roll(big, (i, j), (0, 1)) for i in range(3) for j in range(3))
    a, b = big[20:20 + n, 20:20 + n], big[23:23 + n, 18:18 + n]        # three cells one way, two the other
    for find in (track.phase_shift, track.block_shift):
        shift = np.abs(find(a, b)[0]) / track.CELL
        assert shift == pytest.approx([2, 3], abs=0.2)
