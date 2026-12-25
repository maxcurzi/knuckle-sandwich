"""Electronics: mirrored pinouts (the test that matters most), the pin plan, wires from tracks, wire numbers, ngspice, sheet logic,
and (slow) the whole stage with DRC and the carrier."""
import json, math, shutil, subprocess, tempfile, tomllib
from pathlib import Path

import pytest

from knuckle.recipes.joint.elec import netlist, parts, electrical as EL, wires as W, sheet, checks as CK
from knuckle.recipes.joint.elec.parts import part, to_board, to_board_3d, to_module, library, ROOT

SIZING = json.loads((ROOT / "fixtures" / "sizing.json").read_text())
LAYOUT = json.loads((ROOT / "fixtures" / "layout.json").read_text())
REQ = tomllib.loads((ROOT / "designs/knuckle-one/design.toml").read_text())["requirements"]
MOTOR = json.loads((ROOT / "library" / "motors.json").read_text())[SIZING["motor"]]
HW = json.loads((ROOT / "library" / "hardware.json").read_text())["wire"]
KEYS = [k for k in library() if not k.startswith("_")] + ["motor-pads", "harness-i2c"]
POSES = [((0.0, 0.0), 0.0), ((12.5, -7.25), 37.0), ((-20.0, 15.0), 90.0), ((3.3, 30.1), 215.0), ((-8.0, -22.0), 300.0)]


# ------------------------------------------------------------------------------------------------ mirrored pinouts
@pytest.mark.parametrize("key", KEYS)
def test_every_module_mirrors_correctly(key):
    """For every module, every pin, front and rear face, several poses: the 2D formula equals an independent 3D rotation and
    round-trips; seen from the component side (the rear viewer) the pins read exactly as the library draws them."""
    p = part(key)
    for c, th in POSES:
        for side in ("front", "rear"):
            for pin, q in p.pins.items():
                a = to_board(q, c, th, side)
                b = to_board_3d(q, c, th, side)
                assert math.dist(a, b) < 1e-9, (key, pin, side, th)
                back = to_module(a, c, th, side)
                assert math.dist(back, q) < 1e-9
                if side == "rear":
                    # the rear viewer's x axis points the other way: mirror x, rotate by theta, and we are back at the library drawing
                    vx, vy = -(a[0] - c[0]), a[1] - c[1]
                    ux = math.cos(math.radians(-th)) * vx - math.sin(math.radians(-th)) * vy
                    uy = math.sin(math.radians(-th)) * vx + math.cos(math.radians(-th)) * vy
                    assert math.dist((ux, uy), q) < 1e-9


def test_rear_is_really_mirrored_for_an_asymmetric_pin():
    """XIAO pin D0 is at x = -7.62 in the library (left when the USB points up and the module is seen from its component side).
    Laid on the rear face at rotation 0 and seen from the FRONT of the carrier it must be at x = +7.62."""
    p = part("xiao-esp32s3")
    assert p.pins["D0"][0] < 0
    x, y = to_board(p.pins["D0"], (0.0, 0.0), 0.0, "rear")
    assert x > 7.0 and abs(y - p.pins["D0"][1]) < 1e-9
    x, y = to_board(p.pins["D0"], (0.0, 0.0), 0.0, "front")
    assert x < -7.0


def test_pcbnew_flip_agrees():
    """pcbnew's own Flip() (the F key in KiCad) places pads exactly where the carrier model puts the pins of a rear-face module."""
    py = "/usr/bin/python3"
    if subprocess.run([py, "-c", "import pcbnew"], capture_output=True).returncode != 0:
        pytest.skip("system python has no pcbnew")
    cases = []
    for key in ("xiao-esp32s3", "simplefoc-mini-v23", "mt6701-yyc", "d45v5f5", "can-pal"):
        p = part(key)
        for side in ("front", "rear"):
            for th in (0, 30, 90, 215):
                cases.append({"x": 12.0, "y": -7.5, "theta": th, "side": side, "pins": {k: list(v) for k, v in p.pins.items()}, "key": key})
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "in.json").write_text(json.dumps(cases))
        r = subprocess.run([py, str(ROOT / "knuckle/recipes/joint/elec/kicad_worker.py"), "flip", f"{d}/in.json", f"{d}/out.json"], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        out = json.loads((Path(d) / "out.json").read_text())
    for cs, res in zip(cases, out):
        for pin, q in cs["pins"].items():
            a = to_board(q, (cs["x"], cs["y"]), cs["theta"], cs["side"])
            assert math.dist(a, res[pin]) < 1e-4, (cs["key"], cs["side"], cs["theta"], pin)


# ------------------------------------------------------------------------------------------------ pin plan
def build():
    return netlist.build(SIZING, REQ, MOTOR)


def pins_of(nets):
    return {n.key: set(n.pins) for n in nets}


def test_pin_plan_is_the_checked_one():
    mods, nets, pin_map, op = build()
    N = pins_of(nets)
    for sig, xiao, drv in (("PWM_A", "D8", "IN1"), ("PWM_B", "D9", "IN2"), ("PWM_C", "D10", "IN3"), ("EN", "D3", "EN"), ("CS_A", "D0", "CS1"), ("CS_B", "D1", "CS2")):
        assert N[sig] == {f"mcu.{xiao}", f"driver.{drv}"}, sig
    assert N["SSI_CSN"] == {"mcu.D2", "enc.Z"} and N["SSI_CLK"] == {"mcu.D6", "enc.B"} and N["SSI_DO"] == {"mcu.D7", "enc.A"}
    assert N["SDA"] == {"mcu.D4", "oenc.SDA"} and N["SCL"] == {"mcu.D5", "oenc.SCL"}
    assert N["CAN_TX"] == {"mcu.MTDO", "can.TX"} and N["CAN_RX"] == {"mcu.MTDI", "can.RX"}      # back pads, never D6
    allp = {p for n in nets for p in n.pins}
    assert "mcu.D6" in N["SSI_CLK"] and not any("mcu.D6" in n.pins for n in nets if n.key.startswith("CAN"))
    # power: XT30 -> bulk cap and TVS -> driver VM; buck -> Schottky -> XIAO 5V
    assert {"xt30.P", "cap.P", "tvs.K", "driver.VM", "buck.VIN"} == N["VM"]
    assert {"xt30.N", "cap.N", "tvs.A", "driver.PGND", "buck.GND"} == N["PGND"]
    assert N["5V_REG"] == {"buck.VOUT", "d5v.A"} and N["5V"] == {"d5v.K", "mcu.5V"}
    # the traps from the research: CS3, 3V3OUT, VM/11 and PUSH stay open, EN is a GPIO and never tied to 3V3
    for pin in ("driver.CS3", "driver.3V3OUT", "driver.VM11", "enc.PUSH", "enc.OUT"):
        assert pin not in allp
    assert "driver.EN" not in N["3V3"] and "mcu.5V" not in N["PGND"] | N["GND"]
    # firmware pin map equals the library's GPIO numbers for the pins it names
    gpio = library()["xiao-esp32s3"]["gpio"]
    for sig, mcu_pin in (("PWM_A", "D8"), ("EN", "D3"), ("ENC_CLK", "D6"), ("I2C_SDA", "D4")):
        assert pin_map[sig] == f"GPIO{gpio[mcu_pin]}"
    assert pin_map["CAN_TX"] == f"GPIO{gpio['MTDO']}" and pin_map["CAN_RX"] == f"GPIO{gpio['MTDI']}"


def test_every_pin_exists_once_and_nets_have_wire_classes():
    mods, nets, _, _ = build()
    byk = {m.key: m for m in mods}
    seen = set()
    for n in nets:
        assert n.wire_mm in (0.5, 0.8)
        for s in n.pins:
            mk, pk = s.split(".")
            assert pk in part(byk[mk].lib).pins
            assert s not in seen
            seen.add(s)
    for n in nets:
        if n.kind in ("phase",) or n.key in ("VM", "PGND"):
            assert n.wire_mm == 0.8
    # rear-face modules mount on the rear, the angle sensor on the front
    assert byk["enc"].side == "front" and byk["mcu"].side == "rear" and byk["driver"].side == "rear"


def test_wrong_hardware_is_refused():
    bad = dict(SIZING, driver="drv8313-mini-v11")
    with pytest.raises(netlist.Unsupported):
        netlist.build(bad, REQ, MOTOR)


def test_optional_blocks_follow_requirements():
    mods, nets, pm, _ = netlist.build(SIZING, dict(REQ, can_bus=False, output_encoder=False), MOTOR)
    keys = {m.key for m in mods}
    assert "can" not in keys and "oenc" not in keys and "CAN_TX" not in pm and "I2C_SDA" not in pm
    assert not any(n.key in ("SDA", "SCL", "CANH") for n in nets)


# ------------------------------------------------------------------------------------------------ wires from tracks
def test_tracks_become_wires_with_junctions_and_holes():
    pads = [{"ref": "U1", "name": "A", "x": 0.0, "y": 0.0, "net": "N", "size": 2.0, "layers": "F", "drill": 1.0},
            {"ref": "U1", "name": "B", "x": 20.0, "y": 0.0, "net": "N", "size": 2.0, "layers": "F", "drill": 1.0},
            {"ref": "U2", "name": "C", "x": 10.0, "y": 10.0, "net": "N", "size": 2.0, "layers": "F", "drill": 1.0}]
    tr = lambda a, b, l="front": {"x1": a[0], "y1": a[1], "x2": b[0], "y2": b[1], "w": 0.7, "layer": l, "net": "N"}
    tracks = [tr((0, 0), (10, 0)), tr((10, 0), (20, 0)), tr((10, 0), (10.00004, 10.0))]          # a T, 0.04 um off on purpose
    wires, holes, _ = W.build_wires(tracks, [], pads, {"U1": "a", "U2": "b"})
    ends = sorted(sorted([w["a"], w["b"]]) for w in wires)
    assert len(wires) == 3 and all("a.A" in e or "a.B" in e or "b.C" in e for e in ends) and sum(1 for w in wires for e in (w["a"], w["b"]) if e.startswith("J")) == 3
    # through hole: a wire on the front, a wire on the rear, one hole
    pads2 = pads[:2]
    tracks2 = [tr((0, 0), (10, 0)), tr((10, 0), (20, 0), "rear")]
    vias = [{"x": 10.0, "y": 0.0, "drill": 1.0, "d": 1.6, "net": "N"}]
    pads2[1] = dict(pads2[1], layers="B")
    w2, h2, _ = W.build_wires(tracks2, vias, pads2, {"U1": "a"})
    assert len(h2) == 1 and {w["side"] for w in w2} == {"front", "rear"} and all("H1" in (w["a"], w["b"]) for w in w2)
    # a dangling stub that touches nothing is dropped
    w3, _, _ = W.build_wires(tracks + [tr((5, 3), (5, 6))], [], pads, {"U1": "a", "U2": "b"})
    assert len(w3) == 3


def test_pieces_merge_through_holes_and_straight_pins():
    mk = lambda i, a, b, side, path: {"id": f"wire:W{i:02d}", "net": "N", "side": side, "a": a, "b": b, "w": 0.5, "path": path, "cut_mm": 20.0, "plan_mm": 14.0, "chan": 0.7}
    # one pin with exactly two front wires: the copper runs on through the pin; the hole joins the rear wire to it: ONE piece of three wires
    ws = [mk(1, "a.P", "H1", "front", [(0, 0), (10, 0)]), mk(2, "H1", "b.Q", "rear", [(10, 0), (10, 8)]), mk(3, "a.P", "c.R", "front", [(0, 0), (0, -9)])]
    pcs = sheet.build_pieces(ws)
    assert len(pcs) == 1 and {w["id"] for w, _ in pcs[0][1]} == {"wire:W01", "wire:W02", "wire:W03"}
    pts, faces, cut, nodes = sheet.piece_record(*pcs[0])
    assert nodes[0] in ("c.R", "b.Q") and faces.count("rear") == 2 and abs(cut - (3 * 20.0 - 2 * 3.0)) < 1e-9       # one tail pair saved at the pin
    # three wires on one pin cannot all run through it: three pieces
    ws = [mk(1, "a.P", "b.Q", "front", [(0, 0), (10, 0)]), mk(2, "a.P", "c.R", "front", [(0, 0), (0, 9)]), mk(3, "a.P", "d.S", "front", [(0, 0), (-9, 0)])]
    assert len(sheet.build_pieces(ws)) == 3


# ------------------------------------------------------------------------------------------------ numbers
def test_wire_numbers_and_heating():
    w = {"w": 0.8, "path": [(0, 0), (30, 0), (30, 40)], "a": "x.P", "b": "H3"}
    n = EL.wire_numbers(w, HW)
    assert abs(n["plan_mm"] - 70) < 1e-9
    assert abs(n["r_mohm"] - (0.0342 * (70 + 1.5)) ) < 1e-6          # ohm/m * m, plus half the carrier for the hole end
    assert abs(n["cut_mm"] - (70 + 3.0 + 1.5)) < 1e-9
    t_hot = EL.thermal_rise_k(5.5, 0.8, HW)
    assert 1.0 < t_hot < 30.0 and EL.thermal_rise_k(1.0, 0.8, HW) < t_hot / 20
    assert EL.adiabatic_rise_k(4.6, 0.8, 2.0) < 2.0
    L = EL.self_inductance_nh(20.0, 0.8)
    assert 10 < L < 30


def test_ngspice_bus_ripple_and_energy(tmp_path):
    op = {"V": 24.0, "i_bus_peak": 2.565, "i_ph_peak_amp": 6.5}
    path = {"xt30": (0.006, 20e-9), "cap": (0.004, 12e-9), "tvs": (0.004, 12e-9), "buck": (0.01, 20e-9)}
    r = EL.spice_bus(path, path, op, {}, tmp_path)
    assert r["ok"]
    assert 0.05 < r["ripple_pp_v"] < 2.0 and 22.0 < r["v_mean"] <= 24.0
    # the mean current the source delivers equals the load's mean current (+ the 5 V regulator) within a few percent
    assert abs(r["i_supply_mean_a"] - (2.565 + 5 * 0.4 / 0.85 / 24)) < 0.15
    # a much worse capacitor path must make the ripple worse
    bad = dict(path, cap=(0.2, 200e-9))
    r2 = EL.spice_bus(bad, path, op, {}, tmp_path)
    assert r2["ripple_pp_v"] > r["ripple_pp_v"]


def test_check_status_logic():
    c = CK.chk("check:x", "t", 0.5, 1.0, "u", "max", "m")
    assert c["status"] == "pass" and abs(c["margin"] - 0.5) < 1e-9
    assert CK.chk("check:x", "t", 1.2, 1.0, "u", "max", "m")["status"] == "fail"
    assert CK.chk("check:x", "t", 0.95, 1.0, "u", "max", "m")["status"] == "warn"
    assert CK.chk("check:x", "t", 0.3, 0.4, "u", "min", "m")["status"] == "fail"
    assert CK.chk("check:x", "t", None, 0.4, "u", "min", "m")["status"] == "unknown"


def test_independent_connectivity_catches_a_short_and_a_gap():
    mods, nets, pin_map, op = build()
    recs = [{"key": "a", "pads": [{"pin": "1", "x": 0.0, "y": 0.0, "layers": "front", "net": "N1", "pocket": 2.0, "wire_mm": 0.5},
                                  {"pin": "2", "x": 10.0, "y": 0.0, "layers": "front", "net": "N1", "pocket": 2.0, "wire_mm": 0.5},
                                  {"pin": "3", "x": 10.0, "y": 0.9, "layers": "front", "net": "N2", "pocket": 2.0, "wire_mm": 0.5}], "bodyless": False}]
    N = type("N", (), {})
    n1 = N(); n1.key = "N1"; n1.pins = ["a.1", "a.2"]
    n2 = N(); n2.key = "N2"; n2.pins = ["a.3"]
    ok = [{"id": "wire:W01", "net": "N1", "side": "front", "path": [(0, 0), (10, 0)], "a": "a.1", "b": "a.2", "w": 0.5, "chan": 0.7}]
    issues, _ = CK.connectivity_3d(recs, ok, [], [n1])
    assert not issues
    issues, _ = CK.connectivity_3d(recs, [], [], [n1])           # no wire at all: the net is in two pieces
    assert any("separate" in i for i in issues)
    clash = ok + [{"id": "wire:W02", "net": "N2", "side": "front", "path": [(0, 0.2), (10, 0.2)], "a": "a.3", "b": "a.3", "w": 0.5, "chan": 0.7}]
    issues, _ = CK.connectivity_3d(recs, clash, [], [n1, n2])
    assert any("short" in i for i in issues)


# ------------------------------------------------------------------------------------------------ placement
HEADS = [{"x": 15.0, "y": 0.0, "r": 3.0}, {"x": 0.0, "y": 15.0, "r": 3.0}, {"x": -15.0, "y": 0.0, "r": 3.0}, {"x": 0.0, "y": -15.0, "r": 3.0}]


def placer(seed=7):
    from knuckle.recipes.joint.elec import place
    mods, nets, pm, op = build()
    return place.Placer(mods, nets, LAYOUT, heads=HEADS, seed=seed)


def test_fast_cost_agrees_with_the_reference_on_random_poses():
    """the array cost and the shapely cost must agree on which hard rules are broken and on the total (the rim and overlap areas are estimates)"""
    import random
    from knuckle.recipes.joint.elec import place
    pl = placer()
    rng = random.Random(5)
    for t in range(25):
        poses = pl.initial()
        for k in poses:
            if k not in pl.fixed:
                poses[k] = place.Pose(rng.uniform(-32, 32), rng.uniform(-32, 32), rng.choice([0, 90, 180, 270]))
        a, da = pl.cost(poses, detail=True)
        b, db = pl.cost_ref(poses, detail=True)
        assert abs(a - b) <= 0.06 * max(1.0, abs(b)), (t, a, b)
        for tag in set(da["pen"]) | set(db["pen"]):
            assert (da["pen"].get(tag, 0) > 0) == (db["pen"].get(tag, 0) > 0), (t, tag, da["pen"], db["pen"])


def test_search_finds_a_placement_that_keeps_every_hard_rule_and_is_repeatable():
    from knuckle.recipes.joint.elec import place
    pl = placer()
    p1, (c1, d1) = pl.run(iters=2500, restarts=1, repair=1000)
    hard = {k: v for k, v in d1["pen"].items() if k not in place.HARD_SOFT}
    assert not any(v > 0 for v in hard.values()), hard
    p2, (c2, _) = placer().run(iters=2500, restarts=1, repair=1000)
    assert {k: (v.x, v.y, v.theta) for k, v in p1.items()} == {k: (v.x, v.y, v.theta) for k, v in p2.items()}


def test_stored_good_placement_still_satisfies_every_hard_rule():
    from knuckle.recipes.joint.elec import place
    f = ROOT / "tests" / "data" / "elec_poses_knuckle_one.json"
    if not f.exists():
        pytest.skip("no stored placement")
    pl = placer()
    poses = {k: place.Pose(*v) for k, v in json.loads(f.read_text()).items()}
    c, d, hard = pl.hard(poses)
    assert hard < 0.5, d["pen"]


def test_usb_corridor_rule_catches_a_blocker_and_a_socket_that_points_down():
    from knuckle.recipes.joint.elec import place
    pl = placer()
    poses = {k: place.Pose(*v) for k, v in json.loads((ROOT / "tests" / "data" / "elec_poses_knuckle_one.json").read_text()).items()}
    base = pl.cost(poses, detail=True)[1]["pen"]
    assert not base.get("usb_corridor") and not base.get("usb_dir")
    p = pl.parts["mcu"]
    tip, u = place.usb_geometry(p, poses["mcu"])
    assert u[1] >= place.USB_DOWN_LIMIT
    # put the CAN terminal into the plug's way: both cost functions must see it
    bad = dict(poses)
    bad["canout"] = place.Pose(tip[0] + 14 * u[0], tip[1] + 14 * u[1], 0.0)
    for f in (pl.cost, pl.cost_ref):
        assert f(bad, detail=True)[1]["pen"].get("usb_corridor", 0) > 0
    # turn the board so that the socket looks along -y
    down = dict(poses)
    for th in (0, 90, 180, 270):
        down["mcu"] = place.Pose(poses["mcu"].x, poses["mcu"].y, th)
        _, uu = place.usb_geometry(p, down["mcu"])
        if uu[1] < -0.9:
            break
    assert pl.cost(down, detail=True)[1]["pen"].get("usb_dir", 0) > 0


def test_plug_corridor_has_the_mechanics_dimensions():
    """11 mm grip and 6.5 mm height: the same numbers as the mechanics' plug (knuckle/recipes/joint/mech/verify.py task_plug)"""
    from knuckle.recipes.joint.elec import place
    src = (ROOT / "knuckle" / "mech" / "verify.py").read_text()
    assert "box(0.05, 6.7, 8.3, 2.5) + box(6.65, 45, 11.0, 6.5)" in src
    assert place.PLUG_METAL == (0.05, 6.70, 8.3) and place.PLUG_GRIP == (6.65, 45.0, 11.0)
    polys = place.corridor_polygons((0.0, 0.0), (0.0, 1.0))
    assert abs(polys[1].bounds[2] - polys[1].bounds[0] - 11.0) < 1e-9 and abs(polys[1].bounds[3] - 45.0) < 1e-9


def test_template_id_and_board_hash_are_stable_and_sensitive():
    from knuckle.recipes.joint.elec import template
    mods, nets, pm, op = build()
    assert template.module_set_id(mods) == template.module_set_id(list(reversed(mods)))
    assert template.module_set_id(mods) != template.module_set_id(mods[:-1])
    spec = {"radius": 41.0, "modules": [{"ref": "U1", "x": 1.0004}]}
    h = template.board_hash(spec, 5000)
    assert h == template.board_hash({"radius": 41.0, "modules": [{"ref": "U1", "x": 1.0001}]}, 5000)       # a tenth of a micron does not matter
    assert h != template.board_hash({"radius": 41.0, "modules": [{"ref": "U1", "x": 1.01}]}, 5000)
    assert h != template.board_hash(spec, 3000)


def test_screw_heads_are_the_ring_that_clears_the_sensor():
    from knuckle.recipes.joint.elec import stage_impl
    hw = json.loads((ROOT / "library" / "hardware.json").read_text())
    heads, free = stage_impl.screw_heads(MOTOR, hw, dict(LAYOUT, board_front_height_mm=5.0), (22.0, 22.0, 3.0))
    assert len(heads) == 4 and all(abs(math.hypot(h["x"], h["y"]) - 15.0) < 1e-6 for h in heads)
    assert abs(free - 3.4) < 1e-9 and abs(heads[0]["r"] - 3.0) < 1e-9


# ------------------------------------------------------------------------------------------------ surge
def test_surge_the_chosen_clamp_keeps_the_driver_under_its_target_and_the_first_draft_does_not():
    from knuckle.recipes.joint.elec import surge
    sg = surge.analyse(SIZING, REQ, MOTOR)
    ws = sg["worst_stop"]
    assert ws["v_driver_peak_v"] <= sg["limits"]["target_v"] < sg["limits"]["driver_abs_max_v"] == 40.0
    assert sg["unlimited_stop"]["v_driver_peak_v"] <= 38.0
    assert sg["clamp"]["vwm_v"] >= sg["limits"]["bus_v_max"]
    assert ws["e_clamp_j"] * surge.PULSE_SAFETY <= sg["clamp"]["e_allowed_j"]
    rows = {r["id"]: r for r in sg["candidates"]}
    assert not rows["p6ke33a"]["ok"] and rows["p6ke33a"]["v_driver_peak_firmware_limits_v"] > sg["limits"]["target_v"]
    assert sg["firmware"]["speed_limit_out_rad_s"] == pytest.approx(surge.SPEED_MARGIN * REQ["speed_min_rad_s"])
    # energy balance: what comes back is what moved, less the copper loss (friction left out on purpose)
    assert ws["e_clamp_j"] + ws["e_cap_j"] <= ws["e_kinetic_j"] - ws["e_copper_j"] + 0.05


def test_surge_inertia_follows_the_plant_numbers():
    """the plant.json fixture and the module's own estimate give the same reflected inertia to within its 25 % margin"""
    from knuckle.recipes.joint.elec import surge
    plant = json.loads((ROOT / "fixtures" / "plant.json").read_text())
    a = surge.plant_numbers(dict(SIZING, ratio=7.0), REQ, MOTOR, plant)
    b = surge.plant_numbers(dict(SIZING, ratio=7.0), REQ, MOTOR)
    assert a["J_load_out"] == pytest.approx(b["J_load_out"], rel=1e-9) and a["Kt"] == pytest.approx(MOTOR["Kt"])
    assert a["J_eq_motor"] > surge.J_MARGIN * MOTOR["J_rotor"]


def test_surge_more_inertia_or_speed_means_more_voltage():
    from knuckle.recipes.joint.elec import surge
    lo = surge.analyse(SIZING, dict(REQ, speed_min_rad_s=6.0), MOTOR)["worst_stop"]["e_clamp_j"]
    hi = surge.analyse(SIZING, dict(REQ, speed_min_rad_s=20.0), MOTOR)["worst_stop"]["e_clamp_j"]
    assert hi > 4 * lo


def test_surge_ngspice_agrees_with_the_integration(tmp_path):
    from knuckle.recipes.joint.elec import surge
    if not shutil.which("ngspice"):
        pytest.skip("no ngspice")
    paths = {"positive": {k: {"r_mohm": 3.0, "l_nh": 20.0} for k in ("xt30", "cap", "tvs", "buck")}, "negative": {k: {"r_mohm": 3.0, "l_nh": 20.0} for k in ("xt30", "cap", "tvs")}}
    sg = surge.analyse(SIZING, REQ, MOTOR, paths)
    sp = surge.spice_regen(sg, paths, tmp_path)
    assert sp["ok"]
    assert abs(sp["v_driver_peak_v"] - sg["worst_stop"]["v_driver_peak_v"]) < 1.2


# ------------------------------------------------------------------------------------------------ carrier geometry
def _tiny_placement():
    """two small boards on a disc: enough to exercise the layers, the labels and the clearance rules without a router"""
    r1 = {"key": "a", "id": "module:a", "lib": "x", "title": "A", "role": "mcu", "ref": "U1", "side": "rear", "x": -10, "y": 0, "theta": 0, "bodyless": False,
          "body": [[-16, -6], [-4, -6], [-4, 6], [-16, 6]], "size": [12, 12, 5], "height": 5, "standoff": 1.2, "pcb_t": 1.6,
          "pads": [{"pin": "P1", "label": "P1", "x": -12, "y": 3, "pocket": 2.0, "drill": 1.0, "net": "N1", "wire_mm": 0.5, "layers": "front", "back_pad": False}],
          "mount_holes": [], "name": "A", "builtin": False, "notes": []}
    r2 = dict(r1, key="b", id="module:b", ref="U2", role="driver", x=10, body=[[4, -6], [16, -6], [16, 6], [4, 6]], pads=[dict(r1["pads"][0], x=12, pin="P2", label="P2", net="N2")], title="B", name="B")
    return {"radius": 30.0, "thickness": 3.0, "edge_mm": 1.2, "screws": [{"x": 0.0, "y": 26.0, "r": 4.0, "hole": 3.5}], "modules": [r1, r2], "through_holes": [],
            "wires": [{"net": "N1", "side": "front", "path": [[-12, 3], [-12, 12]], "a": "a.P1", "b": "a.P1", "w": 0.5, "chan": 0.7, "id": "wire:W01"}],
            "pcb_t_mm": 1.6, "screw_heads": [], "head_free_mm": 3.4}


def test_layers_union_is_one_watertight_solid_with_the_right_volume():
    from knuckle.recipes.joint.elec import carrier_geom as CG
    pl = _tiny_placement()
    plan = CG.plan(pl)
    lay = CG.layers(pl, plan, 3.0)
    man = CG.to_manifold(lay, 17.0)
    mesh = CG.manifold_mesh(man)
    assert mesh.is_watertight and man.status().name == "NoError"
    z0, z1 = mesh.bounds[:, 2]
    assert z0 < 17.0 - 1.0 and z1 >= 20.0 - 1e-6                       # ledges stand out of the rear face; nothing below the tallest feature
    disc = math.pi * 30.0 ** 2 * 3.0
    assert 0.9 * disc < man.volume() < 1.02 * disc + 200                # the disc less channels and holes, plus the ledges


def test_ledges_and_posts_stay_out_of_other_modules_and_the_usb_plug():
    from knuckle.recipes.joint.elec import carrier_geom as CG
    from shapely.geometry import Polygon
    pl = _tiny_placement()
    pl["modules"][0]["usb"] = {"tip": [-16.0, 0.0], "centre": [-14.0, 0.0], "opening_mm": [11, 8]}      # the plug would point at -x
    plan = CG.plan(pl)
    bodies = {r["key"]: Polygon(r["body"]) for r in pl["modules"]}
    corr = CG.usb_corridors(pl)
    assert corr
    for it in plan["ledges"]["rear"]:
        for k, b in bodies.items():
            if k != it["mod"]:
                assert not it["shape"].intersects(b), (it["kind"], it["mod"], k)
        for c in corr:
            assert not it["shape"].intersects(c), (it["kind"], it["mod"])
    assert plan["ledge_report"]


def test_nothing_tall_stands_over_a_screw_head():
    from knuckle.recipes.joint.elec import carrier_geom as CG
    from shapely.geometry import Point
    pl = _tiny_placement()
    for r in pl["modules"]:
        r["side"] = "front"; r["standoff"] = 3.0
    pl["screw_heads"] = [{"x": -10.0, "y": 0.0, "r": 3.0}]
    pl["head_free_mm"] = 3.4
    plan = CG.plan(pl)
    head = Point(-10.0, 0.0).buffer(3.3)
    tall = [it for it in plan["ledges"]["front"] if it["h"] > 3.4 and it["shape"].intersects(head)]
    assert not tall


def test_text_polygons_have_real_size_and_mirror():
    from knuckle.recipes.joint.elec import carrier_geom as CG
    g = CG.text_poly("VM", 1.6)
    w = g.bounds[2] - g.bounds[0]
    assert 1.2 < w < 3.5 and abs(g.centroid.x) < 0.5
    m = CG.place_text("D8", 1.6, 10.0, 5.0, True)
    n = CG.place_text("D8", 1.6, 10.0, 5.0, False)
    assert abs(m.bounds[2] - m.bounds[0] - (n.bounds[2] - n.bounds[0])) < 1e-9 and m.symmetric_difference(n).area > 0.5


def test_pin_captions_show_silkscreen_name_and_function():
    from knuckle.recipes.joint.elec import carrier_geom as CG
    assert CG.pin_caption({}, {"pin": "Z", "label": "CSN"}) == "Z (CSN)"
    assert CG.pin_caption({}, {"pin": "VM", "label": "VM"}) == "VM"


# ------------------------------------------------------------------------------------------------ the whole thing
@pytest.mark.slow
def test_stage_end_to_end(tmp_path):
    from knuckle.recipes.joint.elec.stage_impl import build_electronics
    from knuckle.recipes.joint.elec.carrier_impl import build_carrier
    from knuckle.recipes.joint.elec.carrier_checks import carrier_checks_and_entities
    req = dict(REQ, _title="Test joint")
    out = tmp_path / "e"
    r = build_electronics(SIZING, LAYOUT, req, {}, out, place_iters=2500, place_restarts=1, use_templates=False)
    for f in ("electronics.json", "board.kicad_pcb", "drc.json", "gerbers.zip", "board_front.svg", "board_rear.svg", "schematic.svg", "checks.json", "entities.json", "placement.json",
              "electrical.json", "timing.json", "template_candidate.json"):
        assert (out / f).exists(), f
    ck = {c["id"]: c for c in r["checks"]}
    assert ck["check:elec.mirror"]["status"] == "pass"
    assert ck["check:elec.drc"]["status"] == "pass", ck["check:elec.drc"]
    assert ck["check:elec.connectivity_3d"]["status"] == "pass", ck["check:elec.connectivity_3d"]["method"]
    assert ck["check:elec.wall"]["status"] in ("pass", "warn")
    assert ck["check:elec.surge_peak"]["status"] in ("pass", "warn") and ck["check:elec.surge_unlimited"]["status"] in ("pass", "warn")
    assert "check:elec.tvs_clamp" not in ck
    el = json.loads((out / "electrical.json").read_text())
    assert el["surge"]["firmware"]["speed_limit_out_rad_s"] > 0 and el["surge"]["clamp"]["vwm_v"] >= 25.2
    pl = json.loads((out / "placement.json").read_text())
    cdir = tmp_path / "c"; cdir.mkdir()
    res = build_carrier(pl, LAYOUT, cdir, step=False, previews=False)
    cks, ents = carrier_checks_and_entities(pl, LAYOUT, res, cdir)
    st = {c["id"]: c["status"] for c in cks}
    assert st["check:carrier.solid"] == "pass" and st["check:carrier.wires_in_channels"] == "pass" and st["check:carrier.holes_open"] == "pass"
    assert st["check:carrier.module_clearance"] == "pass" and st["check:carrier.usb_corridor"] == "pass" and st["check:carrier.usb_direction"] in ("pass", "warn")
    assert st["check:carrier.pin_labels"] == "pass"
    for f in ("carrier.stl", "carrier.glb", "wires.glb", "modules.glb", "wire_sheet.json", "labels.json", "wiring_sheet_front.svg", "wiring_sheet_rear.svg", "wiring_sheet_front.png"):
        assert (cdir / f).exists(), f
    lab = json.loads((cdir / "labels.json").read_text())
    assert lab["totals"]["in_drawing"] == lab["totals"]["soldered_pins"] == sum(len(m["pads"]) for m in pl["modules"])
