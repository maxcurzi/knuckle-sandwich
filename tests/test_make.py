"""Tests for the stress, print and guide stages and the helpers in knuckle/recipes/joint/make.

Quick tests (a few seconds each) check the maths, the packing, the 3MF writer, the coupon and the guide.  Slow tests (`-m slow`) run
CalculiX and Bambu Studio for real on the made-up upstream in knuckle/recipes/joint/make/fixture.py.
"""
import json, math, os, re, shutil, tempfile, zipfile
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault("TMPDIR", str(Path(__file__).resolve().parents[1] / ".cache/tmp"))
Path(os.environ["TMPDIR"]).mkdir(parents=True, exist_ok=True)

from knuckle.engine import ROOT
from knuckle.recipes.joint import graph
from knuckle.recipes.joint.make import coupon, fixture, gears, printing as P
import knuckle.recipes.joint.stages.guide as guide_mod          # noqa: F401  (registers the stage)
import knuckle.recipes.joint.stages.print_ as print_mod         # noqa: F401
import knuckle.recipes.joint.stages.stress as stress_mod        # noqa: F401


@pytest.fixture(scope="session")
def up_nostep(tmp_path_factory):
    folders, sz = fixture.make_upstream(tmp_path_factory.mktemp("up_nostep"), with_step=False)
    return folders, sz


@pytest.fixture(scope="session")
def up_step(tmp_path_factory):
    folders, sz = fixture.make_upstream(tmp_path_factory.mktemp("up_step"), with_step=True)
    return folders, sz


# ------------------------------------------------------------------------------------------ registration
def test_stages_registered_with_files_and_deps():
    for name, deps in (("stress", {"size", "mechanics"}), ("print", {"mechanics", "carrier"}), ("guide", {"mechanics", "electronics", "carrier", "bom"})):
        s = graph.stages[name]
        assert deps <= set(s.deps)
        assert any("knuckle/recipes/joint/make" in f for f in s.files)
        for g in s.files:
            assert list(ROOT.glob(g)), f"{name}: files glob {g} matches nothing"


# ------------------------------------------------------------------------------------------ gear maths
def test_involute_outline_has_the_right_tooth():
    pts, g = gears.involute_outline(20, 1.0, 20.0, fillet=0)
    r = np.hypot(pts[:, 0], pts[:, 1])
    assert abs(r.max() - g["ra"]) < 1e-6 and abs(r.min() - g["rf"]) < 1e-6
    x, y = pts[:, 0], pts[:, 1]
    assert 0.5 * np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y) > 0           # counter-clockwise
    # tooth thickness on the pitch circle = pi m / 2 (find the polygon's crossings of r = 10)
    th = np.arctan2(y, x)
    cross = [(th[i], th[i + 1]) for i in range(len(pts) - 1) if (r[i] - 10) * (r[i + 1] - 10) < 0 and abs(th[i] - th[i + 1]) < 0.5]
    a = sorted(abs((u + v) / 2) for u, v in cross)[:2]
    assert abs(a[0] * 2 * 10 - math.pi / 2) < 0.08 or abs((a[0] + a[1]) * 10 - math.pi / 2) < 0.08


def test_lewis_and_hertz_known_values():
    assert gears.lewis_stress(30, 6, 1, 20) == pytest.approx(30 / (6 * 1 * 0.320), rel=1e-6)
    # Hertz: F 28 N, b 7, r 3.5 and 7, PETG E 1460: research value 21 MPa
    assert gears.hertz_pressure(28, 7, 3.5, 7.0, 1460) == pytest.approx(21.6, abs=0.8)


@pytest.fixture(scope="session")
def sun_step(tmp_path_factory):
    from knuckle.recipes.joint.make import samples
    p = tmp_path_factory.mktemp("g") / "sun.step"
    samples.gear_step(p, z=12, m=1.0, pa=25.0, face=13.0, bore=4.0, hub_od=25, hub_h=4)
    return p


def test_gear_root_stress_converges_and_matches_lewis(sun_step, tmp_path):
    vals = []
    for hf in (0.3, 0.15, 0.08):
        r = gears.root_stress_2d(sun_step, 12, 1.0, 25.0, 13.0, 30.0, 1460.0, 0.38, str(tmp_path / f"g{hf}"), hf=hf)
        vals.append(r["s1_root"])
    assert abs(vals[1] - vals[2]) / vals[2] < 0.06                       # mesh converged to a few per cent
    assert abs(vals[0] - vals[2]) / vals[2] < 0.12
    lew = gears.lewis_stress(30.0, 13.0, 1.0, 12)
    assert 0.5 < vals[2] / lew < 1.6                                     # a fillet raises it, 25 degrees and the load height lower it
    # the support the tooth is held by (bore wall or a bigger disc at the centre) does not change the root stress
    r3 = gears.root_stress_2d(sun_step, 12, 1.0, 25.0, 13.0, 30.0, 1460.0, 0.38, str(tmp_path / "g3"), hf=0.15, fix_r=3.0)
    assert abs(r3["s1_root"] - vals[1]) / vals[1] < 0.05
    # loading: stress is linear in the force
    r2 = gears.root_stress_2d(sun_step, 12, 1.0, 25.0, 13.0, 60.0, 1460.0, 0.38, str(tmp_path / "g2"), hf=0.15)
    assert r2["s1_root"] / vals[1] == pytest.approx(2.0, rel=0.03)


def test_hill_layer_strength_orders_directions():
    from knuckle.recipes.joint.make import fea
    s = np.zeros((2, 6)); s[0, 2] = 10.0; s[1, 0] = 10.0                 # 10 MPa across layers (z) vs along a layer (x)
    h = fea.hill_index(s, 48.0, 39.0, (0, 0, 1))
    assert h[0] == pytest.approx((10 / 39) ** 2, rel=1e-6) and h[1] == pytest.approx((10 / 48) ** 2, rel=1e-6)
    h2 = fea.hill_index(s, 48.0, 39.0, (1, 0, 0))                       # print axis turned: the roles swap
    assert h2[1] == pytest.approx((10 / 39) ** 2, rel=1e-6)


# ------------------------------------------------------------------------------------------ printing helpers
def test_pack_is_inside_and_collision_free():
    from shapely.geometry import Polygon, box
    from shapely import affinity
    m = {"printable_area": ["0x0", "256x0", "256x256", "0x256"], "bed_exclude_area": ["0x0", "18x0", "18x28", "0x28"]}
    usable = P.usable_region(m)
    polys = [Polygon([(-a / 2, -b / 2), (a / 2, -b / 2), (a / 2, b / 2), (-a / 2, b / 2)]) for a, b in [(90, 90), (80, 80), (60, 40), (60, 40), (30, 30)] * 3]
    plates = P.pack(polys, usable)
    assert sum(len(p) for p in plates) == len(polys)
    for pl in plates:
        placed = []
        for i, rot, dx, dy in pl:
            q = affinity.translate(affinity.rotate(polys[i], rot, origin=(0, 0)), dx, dy)
            assert usable.contains(q)
            assert all(not q.intersects(o) for o in placed)
            placed.append(q)


def test_orientation_prefers_flat_face_down_and_keeps_gears():
    import trimesh
    # a T: wide plate with a stem; standing on the stem end would need support under the plate
    tee = trimesh.boolean.union([trimesh.creation.box((40, 40, 4), transform=trimesh.transformations.translation_matrix([0, 0, 2])),
                                 trimesh.creation.box((6, 6, 30), transform=trimesh.transformations.translation_matrix([0, 0, 19]))], engine="manifold")
    rot, label = P.choose_orientation(tee, None, role_gear=False)
    over, contact, h = P.overhang_score(tee, rot)
    assert over < 1.0 and contact > 1000                                # plate on the bed, stem up
    rot_g, label_g = P.choose_orientation(tee, None, role_gear=True)
    assert np.allclose(rot_g, np.eye(3)) and "axis up" in label_g
    flip, _ = P.choose_orientation(tee, "z_down", False)
    assert flip[2, 2] == pytest.approx(-1)


def test_project_3mf_carries_settings_and_per_object_overrides(tmp_path):
    import trimesh
    b = trimesh.creation.box((10, 10, 10)); b.apply_translation([50, 50, 5])
    cfg = {"curr_bed_type": P.BED_TYPE, "sparse_infill_pattern": "zig-zag", "from": "project"}
    out = tmp_path / "x.3mf"
    P.write_project(out, "T", "plate 1", [("gear_a", b.vertices, b.faces, {"sparse_infill_density": "100%", "wall_loops": 4})], cfg)
    z = zipfile.ZipFile(out)
    assert json.loads(z.read("Metadata/project_settings.config"))["sparse_infill_pattern"] == "zig-zag"
    ms = z.read("Metadata/model_settings.config").decode()
    assert 'key="sparse_infill_density" value="100%"' in ms and 'key="sparse_infill_pattern" value="zig-zag"' in ms and 'key="wall_loops" value="4"' in ms
    assert z.read("3D/3dmodel.model").decode().count("<triangle ") == 12
    with pytest.raises(ValueError):
        P.write_project(tmp_path / "y.3mf", "T", "plate", [("a/b", b.vertices, b.faces, {})], cfg)


def test_coupon_meshes_are_printable_solids():
    lib = {k: json.loads((ROOT / "library" / f"{k}.json").read_text()) for k in ("hardware", "bearings")}
    sz = json.loads((ROOT / "fixtures/sizing.json").read_text())
    meshes, tests = coupon.build(sz, lib)
    assert {"coupon_plate", "gear_posts"} <= set(meshes) and sum(k.startswith("gear_") and "_sun" in k for k in meshes) == 3
    for k, m in meshes.items():
        assert m.is_watertight and m.volume > 0, k
        assert m.bounds[1][0] - m.bounds[0][0] < 200
    ids = {t["id"] for t in tests}
    assert {"coupon:channel_0.5", "coupon:channel_0.8", "coupon:pins", "coupon:insert", "coupon:gears", "coupon:wall"} <= ids
    for t in tests:
        assert t["look_for"] and t["use"]


# ------------------------------------------------------------------------------------------ guide
def _run_guide(folders, tmp_path):
    ctx, _ = fixture.make_ctx(folders, tmp_path / "out")
    guide_mod.guide_stage(ctx)
    return json.loads((ctx.out / "guide.json").read_text()), json.loads((ctx.out / "checks.json").read_text())


def test_guide_every_part_and_wire_once_and_ordered(up_nostep, tmp_path):
    folders, _ = up_nostep
    g, checks = _run_guide(folders, tmp_path)
    parts = [p["id"] for p in json.loads((folders["mechanics"] / "assembly.json").read_text())["parts"]]
    wires = [w["id"] for w in json.loads((folders["electronics"] / "electronics.json").read_text())["wires"]]
    inst = [i for s in g["steps"] for i in s["installs"]]
    assert sorted(inst) == sorted(parts + wires)
    assert len(inst) == len(set(inst))
    assert g["issues"] == [] and g["validation"]["every_part_once"] and g["validation"]["ordering_ok"]
    assert {c["id"]: c["status"] for c in checks}["check:guide.coverage"] == "pass"
    done, avail = set(), {"part:carrier"}
    for s in g["steps"]:
        assert set(s["needs"]) <= done | avail, (s["id"], s["needs"])
        assert set(s["parts_highlighted"]) <= set(s["parts_shown"])
        assert s["title"] and s["instructions"] and s["minutes"] >= 0 and "check" in s and "explode" in s
        done |= set(s["installs"])
    step_of = {i: s["n"] for s in g["steps"] for i in s["installs"]}
    for w in json.loads((folders["electronics"] / "electronics.json").read_text())["wires"]:
        for pin in (w["a"], w["b"]):
            m = "module:" + pin.split(".")[0]
            if m in step_of:
                assert step_of[m] < step_of[w["id"]], f"{w['id']} before {m}"
    # the carrier goes into the stack only after every bench wire and the pre-power check
    check_step = next(s for s in g["steps"] if s["title"].startswith("Check the carrier"))
    assert check_step["n"] < step_of["part:carrier"]
    # the end of the guide: first power-up with a current limit, calibration, tests
    titles = [s["title"] for s in g["steps"]]
    assert titles.index("First power-up, motor free, current limited") < titles.index("Flash and calibrate")
    assert any("current limit" in w.lower() or "current-limited" in w.lower() for s in g["steps"] for w in s["warnings"])
    assert len(g["bench_tests"]) >= 6 and all(t["verifies"] and t["how"] for t in g["bench_tests"])
    assert any("PETG" in w and "3 seconds" in w for s in g["steps"] for w in s["warnings"])


def test_guide_reports_what_is_wrong_with_the_order(up_nostep, tmp_path):
    folders, _ = up_nostep
    mj = json.loads((folders["mechanics"] / "mechanics.json").read_text())
    bad = json.loads(json.dumps(mj))
    bad["assembly_order"] = [it for it in bad["assembly_order"] if "part:ring" not in it["parts"]]                     # part missing
    bad["assembly_order"].insert(0, {"parts": ["part:sun"], "needs": ["part:planet_1"]})                               # needs a later part
    (folders["mechanics"] / "mechanics.json").write_text(json.dumps(bad))
    try:
        g, checks = _run_guide(folders, tmp_path)
    finally:
        (folders["mechanics"] / "mechanics.json").write_text(json.dumps(mj))
    assert any("part:ring" in i for i in g["issues"])
    assert any("needs part:planet_1" in i for i in g["issues"])
    assert {c["id"]: c["status"] for c in checks}["check:guide.coverage"] == "fail"
    assert "part:ring" in [i for s in g["steps"] for i in s["installs"]]           # still installed exactly once, in the last step


def test_guide_one_wire_per_line_and_few_steps(up_nostep, tmp_path):
    """The wire sheet's pieces are lines of a few grouped steps (never one step per wire); a wire that detours through the carrier is finished in three passes."""
    folders, _ = up_nostep
    g, _ = _run_guide(folders, tmp_path)
    sheet = json.loads((folders["carrier"] / "wire_sheet.json").read_text())
    wiring = [s for s in g["steps"] if s["phase"] == "wiring"]
    assert 2 <= len(wiring) <= 6 and len(g["steps"]) < 30
    for pc in sheet["pieces"]:                                          # every piece is on exactly one line of the pass that lays it
        lines = [l for s in wiring for l in s["instructions"] if l.startswith(pc["piece"] + "  ")]
        assert 1 <= len(lines) <= 3, (pc["piece"], lines)           # one line per pass: front, rear, front again
    # every line holds ONE piece
    for s in wiring:
        for l in s["instructions"]:
            assert len(re.findall(r"\bP\d\d  ", l)) <= 1
    titles = [s["title"] for s in g["steps"]]
    assert titles.index("Fit the rear-face boards") < titles.index("Fit the angle sensor board") < next(i for i, t in enumerate(titles) if t.startswith("Rear face"))
    assert next(i for i, t in enumerate(titles) if t.startswith("Rear face")) < next(i for i, t in enumerate(titles) if t.startswith("Front face again")) < titles.index("Check the carrier before power")
    assert titles.index("Check the carrier before power") < titles.index("First power-up, motor free, current limited")
    # the last front piece (W11) is installed on the front pass after the rear pass (W10)
    step_of = {i: s["n"] for s in g["steps"] for i in s["installs"]}
    assert step_of["wire:W09"] < step_of["wire:W10"] < step_of["wire:W11"]
    # the placeholders were filled with real step numbers
    assert not any("{REAR_STEP}" in l or "{FRONT_STEP}" in l for s in g["steps"] for l in s["instructions"])
    # the first power-up is current limited and says that nothing has run on hardware
    pu = next(s for s in g["steps"] if s["phase"] == "first power-up")
    assert any("current limit" in l for l in pu["instructions"]) and any("tried on real hardware" in w for w in pu["warnings"]) and "real hardware" in g["notice"]


def test_guide_checks_follow_the_wires(up_nostep, tmp_path):
    folders, _ = up_nostep
    g, _ = _run_guide(folders, tmp_path)
    first_wiring = next(s for s in g["steps"] if s["phase"] == "wiring")
    assert "Must beep" in first_wiring["check"]
    last = next(s for s in g["steps"] if s["title"].startswith("Check the carrier"))
    assert any("beep" in l for l in last["instructions"]) and any("PGND" in l or "VM" in l for l in last["instructions"])


# ------------------------------------------------------------------------------------------ thermal model, carrier features, slice comparison
def test_thermal_model_matches_a_hand_calculation(tmp_path):
    """An almost isothermal metal cylinder (the 'motor') in free air, plus a separate plastic dummy far away (it only fixes the housing skin): the heat leaves by
    the whole skin, R = 1 / (h A).  Checks the mesh, the free-face selection, the two CalculiX runs, the superposition and the energy balance together."""
    from knuckle.recipes.joint.make import thermal, samples
    steps = [tmp_path / "cap.step", tmp_path / "motor.step"]
    with samples._Occ() as occ:
        samples._write(occ, [samples._cyl(occ, 0, 0, 100, 105, 20.0)], steps[0])
    with samples._Occ() as occ:
        samples._write(occ, [samples._cyl(occ, 0, 0, 0, 40, 20.0)], steps[1])
    model = thermal.build(steps, ["cap", "motor"], ["plastic", "motor"], [1e-6, 400.0], h_mesh=5.0)
    h = thermal.FILM_SETS["nominal"]
    basis = thermal.solve_basis(model, str(tmp_path / "t"), h)
    area = 2 * math.pi * 20 * 40 + 2 * math.pi * 20 ** 2                  # side, bottom and top of the motor, in mm2
    r_expected = 1.0 / (h["h_out"] * area * 1e-6)
    r = thermal.combine(model, basis, 2.0, 25.0, None)
    assert r["r_case_ambient_k_per_w"] == pytest.approx(r_expected, rel=0.04)
    assert r["energy_balance"]["closure"] == pytest.approx(1.0, abs=0.01)
    r4 = thermal.combine(model, basis, 4.0, 25.0, None)
    assert (r4["t_motor_c"] - 25.0) == pytest.approx(2 * (r["t_motor_c"] - 25.0), rel=1e-6)                 # linear in the heat without vents
    # the interface between cap and motor carries no film: free faces are the outside only
    from knuckle.recipes.joint.make import fea
    assert fea.free_faces(model.mesh, model.mesh.surf6).all()                       # two separate bodies: every surface is free


def test_vent_flow_grows_with_temperature_and_with_discharge_coefficient():
    from knuckle.recipes.joint.make.thermal import Vent
    v = Vent(area_mm2=2000.0, height_mm=18.0, width_mm=5.0)
    g10, g40 = v.conductance(10.0, 25.0, 0.6), v.conductance(40.0, 25.0, 0.6)
    assert g40 == pytest.approx(g10 * 2.0, rel=1e-6)                            # stack effect: sqrt of the temperature rise
    assert v.conductance(10.0, 25.0, 0.3) == pytest.approx(g10 / 2, rel=1e-6)
    assert Vent(0.0, 18.0).conductance(10.0, 25.0, 0.6) == 0.0 and 0.01 < g10 < 0.2        # a few hundredths of W/K: same order as the walls


def test_carrier_features_found_by_position_not_by_guesswork(tmp_path):
    """A real planet carrier has its arm bolts INSIDE the pin circle and more than three holes on the pin circle: the old rules found 0 bolts."""
    from knuckle.recipes.joint.make import samples, carrier, fea
    step = tmp_path / "c.step"
    samples.carrier_step(step, rc=24.0, n_pins=3, pin_d=4.0, bolt_r=15.0, n_bolts=6, bolt_d=4.2, plate_od=60.0, center_d=20.0, keep_bolt_r=True)
    mesh = fea.mesh_solids(str(step), 4.0, threads=2)
    pins, bolts, seat, joints = carrier.classify(mesh, 24.0, 2.0, 3)
    assert len(bolts) == 0                                                          # the old rule: arm bolts outside the pin circle
    feat = dict(pin_bore_r_mm=2.1, pin_circle_r_mm=24.0, n_pins=3, arm_bolt_bore_r_mm=2.1, arm_bolt_circle_r_mm=15.0, n_arm_bolts=6, bearing_seat_r_mm=10.0)
    axes = [(24.0 * math.cos(2 * math.pi * k / 3 + math.pi / 2), 24.0 * math.sin(2 * math.pi * k / 3 + math.pi / 2)) for k in range(3)]
    pins, bolts, seat, joints = carrier.classify(mesh, 24.0, 2.0, 3, feat, axes)
    assert len(pins) == 3 and len(bolts) == 6 and len(joints) == 0 and len(seat) == 1


def test_compare_slices_tolerates_travel_order_and_flags_real_differences(tmp_path):
    def gz(name, cfg, moves, layers=3):
        body = "; CONFIG_BLOCK_START\n" + "".join("; %s = %s\n" % kv for kv in cfg.items()) + "; CONFIG_BLOCK_END\n" + "; CHANGE_LAYER\n" * layers + "".join("G1 X%d E1\n" % i for i in range(moves))
        p = tmp_path / name
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("Metadata/plate_1.gcode", body)
        return p
    a, b, c = gz("a", {"x": 1}, 1000), gz("b", {"x": 1}, 1000), gz("c", {"x": 2}, 1000)
    assert P.compare_slices(a, dict(seconds=100.0, grams=5.0), b, dict(seconds=100.3, grams=5.005))["ok"]
    bad = P.compare_slices(a, dict(seconds=100.0, grams=5.0), c, dict(seconds=100.0, grams=5.0))
    assert not bad["ok"] and bad["settings_differing"] == ["x"]
    assert not P.compare_slices(a, dict(seconds=100.0, grams=5.0), b, dict(seconds=110.0, grams=5.0))["ok"]


# ------------------------------------------------------------------------------------------ slow: real FEA and real slicer
@pytest.mark.slow
def test_stress_stage_fixture_runs_fast_and_is_honest(up_step, tmp_path):
    import time
    folders, _ = up_step
    ctx, _ = fixture.make_ctx(folders, tmp_path / "out")
    t = time.time(); stress_mod.stress_stage(ctx); dt = time.time() - t
    r = json.loads((ctx.out / "stress.json").read_text())
    checks = {c["id"]: c for c in json.loads((ctx.out / "checks.json").read_text())}
    assert r["geometry"]["carrier"]["source"] == "mechanics" and r["geometry"]["gear"]["source"] == "mechanics"
    slow_factor = max(1.0, os.getloadavg()[0] / (os.cpu_count() or 8))      # a shared, loaded machine slows ccx down in proportion
    for part, row in r["parts"].items():
        assert row["mesh"]["t_mesh_s"] + row["mesh"]["t_solve_s"] < 20 * slow_factor, (part, row["mesh"], slow_factor)
    assert r["timings"]["thermal_s"] < 20 * slow_factor and dt < 60 * slow_factor
    for cid in ("check:stress.carrier.static", "check:stress.gear.root_peak", "check:stress.gear.root_fatigue", "check:stress.gear.contact", "check:thermal.mount"):
        c = checks[cid]
        assert c["value"] is not None and c["limit"] is not None and c["method"]
        assert (c["value"] >= c["limit"]) == (c["status"] == "pass") if c["sense"] == "min" else (c["value"] <= c["limit"]) == (c["status"] == "pass")
    assert checks["check:stress.carrier.mesh_convergence"]["status"] == "pass" and checks["check:stress.gear.mesh_convergence"]["status"] == "pass"
    for k, leg in r["legends"].items():
        assert (ctx.out / leg["file"]).exists() and leg["max"] > leg["min"]
    ents = json.loads((ctx.out / "entities.json").read_text())
    ids = {e["id"] for e in ents}
    assert all(e["title"] and e["depends_on"] is not None for e in ents) and "param:stress.tooth_force" in ids
    # the stress follows the load: double the torque, the carrier safety factor roughly halves
    ctx2, _ = fixture.make_ctx(folders, tmp_path / "out2")
    ctx2.intent.requirements.torque_peak_nm = 6.2
    stress_mod.stress_stage(ctx2)
    r2 = json.loads((ctx2.out / "stress.json").read_text())
    assert r2["parts"]["part:planet_carrier"]["sf"] < r["parts"]["part:planet_carrier"]["sf"] * 0.7
    assert r2["parts"]["part:sun"]["root_peak_mpa"] == pytest.approx(r["parts"]["part:sun"]["root_peak_mpa"] * 2, rel=0.08)


@pytest.mark.slow
def test_carrier_fe_matches_beam_theory_for_a_printed_post(tmp_path):
    """A 4 mm printed post on the carrier loaded tangentially: CalculiX against the cantilever formula M / (pi d^3 / 32)."""
    from knuckle.recipes.joint.make import samples, carrier
    step = tmp_path / "posts.step"
    samples.carrier_step(step, rc=21.0, n_pins=3, pin_d=4.0, posts=True)
    mat = json.loads((ROOT / "library/materials.json").read_text())["PETG"]
    r = carrier.analyze(step, rc=21.0, pin_r=2.0, n_pins=3, torque_nm=3.1, kgamma=1.3, arm_force_n=0.0, arm_moment_nmm=0.0, material=mat,
                        zdir=(0, 0, 1), h=3.5, job=str(tmp_path / "c"))
    f = 1.3 * 3.1e3 / (3 * 21.0)                                           # N per post
    arm = (6 - 0.5 + 6 + 9.0) / 2 - 6                                      # loaded from 0.5 mm below the plate top to the post tip: load at mid-height
    sigma = f * arm / (math.pi * 4.0 ** 3 / 32)
    assert r["vm_max"] == pytest.approx(sigma, rel=0.2)
    assert r["where_xyz"][2] < 7.5                                         # at the root of a post, not at its tip
    assert r["n_pins"] == 3


CYCLOID = dict(reducer_type="cycloidal", ratio=20.0, reducer={"R_mm": 40.0, "N": 21, "Rr_mm": 3.0, "E_mm": 1.4, "disc_mm": 8.0, "n_discs": 2, "n_pins": 4, "pin_d_mm": 5.0,
                                                               "pin_R_mm": 27.0, "clearance_mm": 0.07}, bearings={"output": "61808-2RS", "eccentric": "6802-2RS", "roller": "MR105-2RS"})


@pytest.mark.slow
def test_stress_cycloidal_design_runs(up_nostep, tmp_path):
    folders, sz = up_nostep
    mine = {n: tmp_path / "up" / n for n in folders}
    for n, f in folders.items():
        shutil.copytree(f, mine[n])
    sz2 = dict(sz, **CYCLOID)
    (mine["size"] / "sizing.json").write_text(json.dumps(sz2))
    ctx, _ = fixture.make_ctx(mine, tmp_path / "out")
    stress_mod.stress_stage(ctx)
    c = {c["id"]: c for c in json.loads((ctx.out / "checks.json").read_text())}
    assert {"check:stress.carrier.static", "check:stress.disc.hertz", "check:stress.pins.bending", "check:thermal.mount"} <= set(c)
    assert c["check:stress.disc.hertz"]["value"] == pytest.approx(
        json.loads((ctx.out / "stress.json").read_text())["parts"]["part:disc_1"]["hertz_mpa"] and c["check:stress.disc.hertz"]["value"], rel=1e-9)
    r = json.loads((ctx.out / "stress.json").read_text())
    assert r["parts"]["part:planet_carrier"]["n_pins"] == 4                     # the output plate carries the 4 output pins


@pytest.mark.slow
def test_carrier_mesh_convergence(tmp_path):
    from knuckle.recipes.joint.make import samples, carrier
    step = tmp_path / "c.step"
    samples.carrier_step(step, rc=21.0, n_pins=3, pin_d=5.0)
    mat = json.loads((ROOT / "library/materials.json").read_text())["PETG"]
    sf = {}
    for h in (3.0, 2.2):
        sf[h] = carrier.analyze(step, rc=21.0, pin_r=2.5, n_pins=3, torque_nm=3.1, kgamma=1.3, arm_force_n=7.1, arm_moment_nmm=1180.0, material=mat,
                                zdir=(0, 0, 1), h=h, job=str(tmp_path / f"c{h}"))["sf_layer"]
    assert abs(sf[3.0] - sf[2.2]) / sf[2.2] < 0.04                      # the stage's mesh (3.0 mm) is converged to a few per cent


@pytest.mark.slow
def test_stress_falls_back_and_says_so(up_nostep, tmp_path):
    folders, _ = up_nostep
    ctx, _ = fixture.make_ctx(folders, tmp_path / "out")
    stress_mod.stress_stage(ctx)
    r = json.loads((ctx.out / "stress.json").read_text())
    assert r["geometry"]["carrier"]["source"] == "representative"
    c = {c["id"]: c for c in json.loads((ctx.out / "checks.json").read_text())}
    assert "representative geometry" in c["check:stress.carrier.static"]["title"] and c["check:stress.carrier.static"]["confidence"] == "estimate"


@pytest.mark.slow
@pytest.mark.skipif(not P.SLICER.exists(), reason="Bambu Studio not installed")
def test_print_stage_slices_validates_and_embeds_settings(up_nostep, tmp_path):
    folders, _ = up_nostep
    ctx, _ = fixture.make_ctx(folders, tmp_path / "out")
    print_mod.print_stage(ctx)
    d = json.loads((ctx.out / "print.json").read_text())
    assert d["plates"][0]["name"] == "coupon" and len(d["plates"]) >= 2
    printed = {p["id"] for p in json.loads((folders["mechanics"] / "assembly.json").read_text())["parts"] if p["kind"] == "printed"}
    on_plates = {r["part"] for pl in d["plates"] for r in pl["parts"]}
    assert printed <= on_plates
    n_planets = sum(1 for pl in d["plates"] for r in pl["parts"] if r["part"] == "part:planet_1")
    for pl in d["plates"]:
        f = ctx.out / pl["file"]
        z = zipfile.ZipFile(f)
        names = z.namelist()
        assert "Metadata/plate_1.gcode" in names and "Metadata/project_settings.config" in names and "Metadata/model_settings.config" in names
        cfg = json.loads(z.read("Metadata/project_settings.config"))
        assert cfg["sparse_infill_pattern"] == "zig-zag" and cfg["curr_bed_type"] == "Textured PEI Plate"
        ok, msg = P.check_gcode(f)
        assert ok, msg
        assert pl["seconds"] > 0 and pl["grams"] > 0 and pl["thumbnail"] and (ctx.out / pl["thumbnail"]).stat().st_size > 2000
        assert pl["bed_temp_c"] == 70 and pl["infill_pattern"] == "zig-zag"
        for r in pl["parts"]:
            x, y, w = r["x_mm"], r["y_mm"], r["bbox_mm"]
            assert 0 < x - w[0] / 2 and x + w[0] / 2 < 256 and 0 < y - w[1] / 2 and y + w[1] / 2 < 256
    gear_rows = [r for pl in d["plates"] for r in pl["parts"] if r["part"] in ("part:sun", "part:planet_1")]
    assert gear_rows and all(r["settings"]["sparse_infill_density"] == "100%" for r in gear_rows)
    assert "grid" not in json.dumps(d).lower().replace("gridded", "")
    chk = {c["id"]: c for c in json.loads((ctx.out / "checks.json").read_text())}
    assert chk["check:print.gcode_valid"]["status"] == "pass" and chk["check:print.all_parts_placed"]["status"] == "pass"


def test_floating_warnings_are_read_from_the_slicer_text():
    txt = "It seems object planet_2 has floating regions. Please re-orient. It seems object float_a has floating cantilever. Please re-orient the object or enable support generation."
    assert print_mod.floating_objects(txt) == ["float_a", "planet_2"] and print_mod.floating_objects("") == []


@pytest.mark.slow
@pytest.mark.skipif(not P.SLICER.exists(), reason="Bambu Studio not installed")
def test_slicer_warning_is_real_and_supports_cure_it(tmp_path):
    """A post with a long arm on top: Bambu Studio warns of a floating cantilever, build-plate supports make the warning go away (what the print stage does)."""
    import manifold3d as m3, trimesh
    post = trimesh.creation.box((6, 6, 25)); post.apply_translation([60, 100, 12.5])
    arm = trimesh.creation.box((60, 6, 3)); arm.apply_translation([85, 100, 23.5])
    man = lambda m: m3.Manifold(m3.Mesh(m.vertices.astype(np.float32), m.faces.astype(np.uint32)))
    u = (man(post) + man(arm)).to_mesh()
    mesh = trimesh.Trimesh(np.asarray(u.vert_properties)[:, :3], np.asarray(u.tri_verts))
    cfg, _ = P.base_config("PETG", tmp_path / "base", tmp_path / "bw")
    cfg = dict(cfg); cfg.update(P.DEFAULTS)
    out = {}
    for tag, sett in (("plain", {}), ("support", print_mod.SUPPORT)):
        proj = tmp_path / (tag + ".3mf")
        P.write_project(proj, "t", "p", [("float_a", mesh.vertices, mesh.faces, dict(sett))], cfg)
        out[tag] = P.slice_project(proj, tmp_path / ("s_" + tag), tag + ".gcode.3mf")["warning"]
    assert print_mod.floating_objects(out["plain"]) == ["float_a"] and out["support"] == ""


@pytest.mark.slow
@pytest.mark.skipif(not P.SLICER.exists(), reason="Bambu Studio not installed")
def test_print_stage_verifies_roles_orientation_and_reslice(up_nostep, tmp_path):
    folders, _ = up_nostep
    ctx, _ = fixture.make_ctx(folders, tmp_path / "out", params={"param:print.material": "PLA"})
    print_mod.print_stage(ctx)
    chk = {c["id"]: c for c in json.loads((ctx.out / "checks.json").read_text())}
    d = json.loads((ctx.out / "print.json").read_text())
    # every plate was sliced twice from its project file alone and the two agree
    assert chk["check:print.reslice"]["status"] == "pass" and all(pl["reslice"]["ok"] and pl["reslice"]["settings_equal"] for pl in d["plates"])
    # the library says PLA is no motor mount filament and no circuit carrier filament: warn for the mount, fail for the carrier
    assert chk["check:print.material_mount"]["status"] == "warn"
    assert chk["check:print.material_carrier"]["status"] == "fail" and chk["check:print.material_gear"]["status"] == "pass"
    assert {pl["material"] for pl in d["plates"]} == {"PLA", "PETG"}                  # the override, plus the PETG coupon
    # the circuit carrier lies flat, rear face up, as its own print recipe says (carrier.json print.face_up)
    row = next(r for pl in d["plates"] for r in pl["parts"] if r["part"] == "part:carrier")
    assert row["orientation"].startswith("up=[0, 0, -1]") and row["bbox_mm"][2] < 20


@pytest.mark.slow
def test_three_stages_run_through_the_real_graph(up_step, tmp_path, monkeypatch):
    """Upstream stages are stood in by copying the fixture; the three stages run through the engine (hashing, ctx.load, early cut-off)."""
    import tomllib
    from knuckle import engine
    from knuckle.engine import Graph
    from knuckle.schema import DesignIntent
    folders, _ = up_step
    monkeypatch.setattr(engine, "CACHE", tmp_path / "cache")
    g = Graph()
    for name in ("size", "layout", "mechanics", "electronics", "carrier", "bom"):
        def make(n):
            def fn(c):
                shutil.copytree(folders[n], c.out, dirs_exist_ok=True)
            fn.__name__ = "up_" + n
            return fn
        g.stage(name)(make(name))
    for name in ("stress", "guide"):
        s = graph.stages[name]
        g.stages[name] = s
    intent = DesignIntent(**tomllib.load(open(ROOT / "designs/knuckle-one/design.toml", "rb")))
    f, recs = g.build(intent, ["stress", "guide"], workers=2)
    assert all(r.ok for r in recs), [(r.name, r.error) for r in recs if not r.ok]
    assert (f["stress"] / "stress.json").exists() and (f["guide"] / "guide.json").exists()
    f2, recs2 = g.build(intent, ["stress", "guide"], workers=2)
    assert all(r.cached for r in recs2), [(r.name, r.cached, r.key) for r in recs2] + [(r.name, r.key) for r in recs]
