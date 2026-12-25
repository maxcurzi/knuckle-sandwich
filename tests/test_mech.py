"""Mechanics: tooth shapes, geometry solver, kinematics, and proof that the checks can fail.

How the play formula in verify.task_mesh_planetary comes about (sun and ring held, carrier free):
let the planet centre move by x along the pitch circle and the planet turn by w about its centre. At the sun mesh the tooth surface moves
x - rp w, at the ring mesh x + rp w. With free windows Ws and Wr (planet angle), |x - rp w| <= rp Ws / 2 and |x + rp w| <= rp Wr / 2, so
|x| <= rp (Ws + Wr) / 4 and the carrier turns by 2 |x| / C = rp (Ws + Wr) / (2 C) in total. test_play_formula checks it by brute force.
"""
import json, math
import numpy as np
import pytest
from shapely import affinity
from shapely.geometry import Polygon, box

from knuckle.recipes.joint.mech import assembly as A, hardware as H, profiles as P, spec, verify as V
from knuckle.schema import Layout, JointRequirements

ROOT = H.ROOT
REQ = JointRequirements().model_dump()
DP = json.loads((ROOT / "fixtures" / "sizing.json").read_text())
CYC = dict(DP, reducer_type="cycloidal", ratio=11, bearings={"output": "61808-2RS", "eccentric": "6802-2RS", "roller": "MR84ZZ"},
           reducer=dict(R_mm=33, N=12, Rr_mm=3.5, E_mm=1.6, disc_mm=7, n_discs=2, n_pins=6, pin_d_mm=4, pin_R_mm=20, clearance_mm=0.05))


def solve(dp=DP, **over):
    return spec.solve(dp, REQ, lambda k, d=None: over.get(k.replace(".", "__"), d))


def gear(z, c, space=False, m=1.0, pa=25.0, n=40):
    s, i = P.gear_tooth(z, m, pa, c, fillet=0.25, space=space, n=n)
    return Polygon(P.polygon(s, z, i, arc_n=9))


def turned(p, a, x=0.0, y=0.0):
    return affinity.translate(affinity.rotate(p, a, origin=(0, 0), use_radians=True), x, y)


# ------------------------------------------------------------------ tooth shapes
@pytest.mark.parametrize("zs,zp,zr", [(12, 30, 72), (12, 33, 78), (15, 30, 75), (18, 18, 54)])
def test_conjugate_teeth_keep_the_same_gap(zs, zp, zr):
    c = 0.05; sun, pl, cut = gear(zs, c), gear(zp, c), gear(zr, c, True)
    C = (zs + zp) / 2; window = box(C - 40, -12, C + zp / 2 + 5, 12)
    ring = window.difference(turned(cut, math.pi / zr if zp % 2 == 0 else 0.0)); p0 = math.pi - math.pi / zp
    for f in np.linspace(0, 1, 5, endpoint=False):
        t = 2 * math.pi / zs * f; ap = -t * zs / zp
        planet = turned(pl, p0 + ap, C)
        assert turned(sun, t).distance(planet) == pytest.approx(2 * c, abs=0.002)
        r = window.difference(turned(cut, (math.pi / zr if zp % 2 == 0 else 0.0) + ap * zp / zr))
        assert r.intersection(planet).area == 0 and r.distance(planet) == pytest.approx(2 * c, abs=0.002)
    assert ring.is_valid


def test_tooth_outline_is_closed_and_round():
    for z, sp in ((12, False), (30, False), (72, True)):
        s, i = P.gear_tooth(z, 1.0, 25, 0.05, space=sp)
        for (_, a), (_, b) in zip(s, s[1:]):
            assert np.allclose(a[-1], b[0], atol=1e-9)
        assert np.allclose(P.rot(s[0][1][:1], 2 * math.pi / z), s[-1][1][-1:], atol=1e-9)


def test_play_formula():
    """Closed form against moving the carrier until something touches."""
    g = solve(); r = V.task_mesh_planetary(dict(g), phases=4)
    assert r["te_arcmin"] < 0.1
    sun, pl, cut = gear(12, 0.05), gear(30, 0.05), gear(72, 0.05, True); C = g.C; p0 = math.pi - math.pi / 30
    ring = box(-60, -60, 60, 60).difference(turned(cut, math.pi / 72))

    def fits(d):                                                    # carrier turned by d: is there any planet angle that touches nothing?
        x, y = C * math.cos(d), C * math.sin(d)
        return any(not (q := turned(pl, p0 + w, x, y)).intersects(sun) and not q.intersects(ring) for w in np.linspace(-0.02, 0.02, 81) + d)
    lo, hi = 0.0, 0.02
    for _ in range(9):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if fits(m) else (lo, m)
    assert math.degrees(2 * lo) == pytest.approx(r["play_deg"], rel=0.06)


def test_cycloid_gap_is_the_clearance():
    r = V.task_mesh_cycloid(dict(solve(CYC)), phases=8)
    assert r["gap_mm"] == pytest.approx(0.05, abs=2e-3) and r["te_arcmin"] < 1 and 0.4 < r["play_deg"] < 0.9
    tight = dict(CYC, reducer=dict(CYC["reducer"], clearance_mm=-0.02))
    assert "error" in V.task_mesh_cycloid(dict(solve(tight)), phases=4)


# ------------------------------------------------------------------ solver
@pytest.mark.parametrize("dp", [DP, CYC])
def test_stack_closes(dp):
    g = solve(dp); lay = Layout(**spec.layout_dict(g))
    assert lay.od_mm <= REQ["od_max_mm"] and lay.length_mm <= REQ["length_max_mm"]
    z = lay.z
    for a, b in (("rear_cap", "bay_rear"), ("bay_rear", "board"), ("board", "bay_front"), ("bay_front", "mount"), ("mount", "motor"), ("reducer", "front_housing"), ("front_housing", "face_plate")):
        assert z[a][1] == pytest.approx(z[b][0], abs=1e-3), (a, b)
    assert z["motor"][1] + 3.0 < z["gears"][0]                      # sun flange fits under the planets
    assert len(lay.board_keepouts) == 4 and all(abs(math.hypot(k["x"], k["y"]) - g.r_post) < 1e-3 for k in lay.board_keepouts)
    assert g.motor_gap == pytest.approx(1.0) and g.cup_web == 0.0


def test_output_sensor_ratio_never_shares_a_factor():
    for zr, zp, want in ((72, 30, 4), (84, 36, 3), (60, 24, 5)):
        g = solve(dict(DP, reducer=dict(DP["reducer"], zp=zp, zr=zr)))
        assert g.e_ratio == want and g.abs_sep_deg > 20
    bad = dict(DP, reducer=dict(DP["reducer"], zp=36, zr=84))
    assert solve(bad, encoder__out_ratio=4).abs_sep_deg == 0.0      # a bad choice is shown as bad, not corrected


def test_solver_refuses_in_plain_words():
    with pytest.raises(ValueError, match="hole pattern is not published"):
        solve(dict(DP, motor="gm5208-24"))
    with pytest.raises(ValueError, match="centre distance"):
        solve(dict(DP, reducer=dict(DP["reducer"], zr=71)))
    with pytest.raises(ValueError, match="outside the ring teeth"):
        solve(housing__od_mm=84.0)
    with pytest.raises(ValueError, match="undercuts"):
        solve(dict(CYC, bearings=dict(CYC["bearings"], eccentric="6803-2RS"), reducer=dict(CYC["reducer"], E_mm=2.8)))


def test_rules_that_rule_designs_out():
    """Sizing asks the solver (sizing/stack.py verify_exact), so every rule must come back as one plain sentence."""
    with pytest.raises(ValueError, match="whole number of times"):
        solve(dict(DP, reducer=dict(DP["reducer"], zp=33, zr=78)))
    assert spec.solve(dict(DP, reducer=dict(DP["reducer"], zp=33, zr=78)), dict(REQ, output_encoder=False), lambda k, d=None: None).ratio == 7.5
    with pytest.raises(ValueError, match="too thin"):
        solve(dict(CYC, reducer=dict(CYC["reducer"], disc_mm=5)))
    with pytest.raises(ValueError, match="two eccentrics"):
        solve(dict(CYC, reducer=dict(CYC["reducer"], E_mm=2.0)))
    with pytest.raises(ValueError, match="heat ring does not fit"):
        solve(mount__heat_ring_mm=5.0)


# ------------------------------------------------------------------ heat ring
def test_heat_ring_costs_no_length_and_can_be_left_out():
    a, b = solve(), solve(mount__heat_ring_mm=0)
    assert a.hr == 2.0 and b.hr == 0.0 and a.length == b.length and a.z_mount1 == b.z_mount1
    assert a.z_mtop == a.z_mount1 - 2.0 and "heat_ring" in spec.layout_dict(a)["z"] and "heat_ring" not in spec.layout_dict(b)["z"]
    for g in (a, b, solve(mount__heat_ring_mm=3), solve(mount__heat_ring_mm=1.5)):
        reach = g.L_motor - (g.z_mount1 - g.z_mseat); assert 2.4 <= reach <= g.shape["base_t"] - 0.5      # enough thread, never the windings
        assert 2.0 <= 6.0 - g.fl <= g.shape["hub_tap"] - 0.4
    ids = lambda g: {r["id"] for r in A.rows(g, DP)}
    assert ids(a) - ids(b) == {"part:heat_ring", "part:wire_grommet"} and not ids(b) - ids(a)


def test_heat_ring_files_match_the_solid(tmp_path):
    """DXF, drawing and solid must be the same shape: compare areas, and look for holes that touch each other or the edge."""
    import ezdxf
    from shapely.geometry import Point
    from knuckle.recipes.joint.mech import build as B, drawing, shapes
    from knuckle.kit import mesh as M
    g = solve(); p = shapes.heat_ring_plan(g); drawing.heat_ring_files(g, tmp_path)
    cut = [Point(x, y).buffer(r, 64) for x, y, r, _ in p["holes"]] + [Polygon(drawing.slot_outline(a, b, w, 64)) for a, b, w, _ in p["slots"]]
    for i, a in enumerate(cut):
        assert Point(0, 0).buffer(p["r"], 256).exterior.distance(a) > 1.4 and all(a.distance(b) > 1.4 for b in cut[i + 1:])
    flat = math.pi * p["r"] ** 2 - sum(a.area for a in cut)
    d = ezdxf.readfile(tmp_path / "heat_ring.dxf"); assert not d.audit().errors and d.units == 4
    circles = sorted((round(e.dxf.center.x, 3), round(e.dxf.center.y, 3), round(e.dxf.radius, 3)) for e in d.modelspace().query("CIRCLE"))
    assert circles == sorted([(0.0, 0.0, p["r"])] + [(round(x, 3), round(y, 3), round(r, 3)) for x, y, r, _ in p["holes"]])
    assert len(d.modelspace().query("LWPOLYLINE")) == len(p["slots"])
    folder, meta, _ = B.build_part("heat_ring", dict(g)); v, f = B.load_mesh(folder)[0]
    assert meta["valid"] and M.mass_props(v, f)[0] == pytest.approx(flat * g.hr, rel=0.01)
    assert (tmp_path / "heat_ring.pdf").read_bytes().startswith(b"%PDF") and "<svg" in (tmp_path / "heat_ring.svg").read_text()
    a = (tmp_path / "heat_ring.dxf").read_bytes(); drawing.heat_ring_files(g, tmp_path); assert a == (tmp_path / "heat_ring.dxf").read_bytes()      # same input, same file: the build graph compares bytes


# ------------------------------------------------------------------ rotation signs
def test_exported_rotation_signs():
    from knuckle.recipes.joint.stages.mechanics import kinematics
    for dp, s in ((DP, 1), (CYC, -1)):
        g = solve(dp); r = kinematics(g)["rotation"]; lay = spec.layout_dict(g)["output_encoder"]; k = V.kin(g)
        ang = lambda role: math.atan2(*(V.motion(k, role, 0, 0.1)[[1, 0], 0]))
        assert r["reducer_sign"] == s == np.sign(ang("output")) == lay["reducer_sign"]
        assert r["pinion_sign"] == -1 == np.sign(ang("encoder_gear")) * np.sign(ang("output")) == lay["sign"]
        assert ang("encoder_gear") == pytest.approx(0.1 * r["motor_to_pinion_sign"] * g.e_ratio / g.ratio)


def test_magnet_follows_the_sensor():
    g = solve(); spec.place_magnet(g, 3.0)                          # lower board than planned: the cup grows, the gap stays
    assert g.motor_gap == pytest.approx(1.0) and g.cup_web == pytest.approx(1.2)
    spec.place_magnet(g, 5.0)                                       # taller board: no cup can save it, and the number says so
    assert g.motor_gap < 0.5


# ------------------------------------------------------------------ kinematics
def test_planets_roll_without_overlap():
    g = solve(); k = V.kin(g); sun, pl, cut = gear(12, 0.05), gear(30, 0.05), gear(72, 0.05, True); ring = box(-60, -60, 60, 60).difference(turned(cut, math.pi / 72))
    rows = {r["id"]: r for r in A.rows(g, DP)}
    for qm in (0.0, 0.37, 2.1, 9.9, 31.0):
        s = turned(sun, qm); ps = []
        for i in range(3):
            M = V.motion(k, "planet", i, qm) @ rows[f"part:planet_{i + 1}"]["transform"]
            ps.append(affinity.affine_transform(pl, [M[0, 0], M[0, 1], M[1, 0], M[1, 1], M[0, 3], M[1, 3]]))
            assert ps[-1].intersection(s).area < 1e-6 and ps[-1].intersection(ring).area < 1e-6
        assert ps[0].distance(ps[1]) > 3


def test_discs_roll_without_overlap():
    g = solve(CYC); k = V.kin(g); rows = {r["id"]: r for r in A.rows(g, CYC)}; d = Polygon(P.cycloid_disc(33, 3.5, 1.6, 12, 0.05, n=2400))
    from shapely.geometry import Point
    lobes = [Point(33 * math.cos(2 * math.pi * i / 12), 33 * math.sin(2 * math.pi * i / 12)).buffer(3.5, 64) for i in range(12)]
    for qm in (0.0, 1.0, 4.0, 20.0):
        for i in range(2):
            M = V.motion(k, "disc", i, qm) @ rows[f"part:disc_{i + 1}"]["transform"]
            q = affinity.affine_transform(d, [M[0, 0], M[0, 1], M[1, 0], M[1, 1], M[0, 3], M[1, 3]])
            assert max(q.intersection(l).area for l in lobes) < 1e-4


def test_every_part_is_assembled_once_and_exists():
    mods = [dict(id="module:mcu", side="rear"), dict(id="module:enc", side="front")]
    for dp in (DP, CYC):
        g = solve(dp); ids = [r["id"] for r in A.rows(g, dp)]; used = [p for s in A.order(g, mods) for p in s["parts"]]
        assert len(ids) == len(set(ids)) and len(used) == len(set(used))
        assert set(used) - {"part:carrier", "module:mcu", "module:enc"} == set(ids)
        seen = set()
        for s in A.order(g, mods):
            assert set(s["needs"]) <= seen | set(s["parts"]), s
            seen |= set(s["parts"])


def test_check_lists_name_real_parts():
    """Insertion and key-access lists skip parts a reducer does not have, so a typing mistake would quietly weaken them."""
    import inspect, re
    from knuckle.recipes.joint.stages import mechanics as X
    known = {r["id"][5:] for dp in (DP, CYC) for r in A.rows(solve(dp), dp)} | {"carrier"}
    for fn in (X.insertions, X.accesses):
        src = inspect.getsource(fn); used = set()
        for call in re.findall(r"\bq\(((?:[^()]|\([^()]*\))*)\)", src):
            used |= set(re.findall(r'"([a-z_0-9]+)"', call))
        assert len(used) > 15 and used <= known, used - known
    explode = {n.split(":")[0] for dp in (DP, CYC) for lay in A.explode_layers(solve(dp)) for n in lay}
    builders = {r["builder"] for dp in (DP, CYC) for r in A.rows(solve(dp), dp) if not r["rig"]}
    assert builders - {"disc_b"} <= explode                         # nothing stays behind in the exploded view


# ------------------------------------------------------------------ the checks must be able to fail
@pytest.fixture(scope="module")
def train(tmp_path_factory):
    """Sun, one planet, rear ring half and rear plate, built for real."""
    from knuckle.recipes.joint.mech import build as B
    g = solve(); rows = {r["id"]: r for r in A.rows(g, DP)}; items = []
    for pid in ("part:sun", "part:planet_1", "part:ring_rear", "part:planet_carrier_rear"):
        r = rows[pid]; folder, meta, _ = B.build_part(r["builder"], dict(g)); assert meta["valid"] and meta["solids"] == 1
        items.append(dict(id=pid, folder=folder, T=r["transform"].tolist(), role=r["role"], index=r["index"], pressed=r["pressed"], builder=r["builder"]))
    return g, items


def test_interference_is_found_when_a_part_is_moved(train):
    g, items = train; k = V.kin(g)
    assert not [h for h in V.task_pose(items, k, 1.234) if h[2] > V.EPS]
    bad = [dict(i, T=(A.T(0.15, 0) @ np.array(i["T"])).tolist()) if i["id"] == "part:sun" else i for i in items]
    assert [h for h in V.task_pose(bad, k, 1.234) if h[2] > V.EPS]
    assert V.task_gap(items, k, [("a", "part:sun", "part:planet_1")], [0.0, 0.5])["a"] == pytest.approx(0.094, abs=0.01)


def test_a_wrong_sign_makes_teeth_collide(train):
    """The exported signs are proved by the shapes: turn one part the wrong way and the teeth overlap."""
    from knuckle.recipes.joint.mech import build as B
    g, items = train; k = V.kin(g); rows = {r["id"]: r for r in A.rows(g, DP)}; two = []
    for pid in ("part:sensor_gear", "part:pinion"):
        r = rows[pid]; folder, meta, _ = B.build_part(r["builder"], dict(g)); assert meta["valid"]
        two.append(dict(id=pid, folder=folder, T=r["transform"].tolist(), role=r["role"], index=r["index"], pressed=r["pressed"], builder=r["builder"]))
    clash = lambda its, kk: sum(h[2] for qm in (0.4, 1.1, 2.3) for h in V.task_pose(its, kk, qm))
    assert clash(two, k) < V.EPS and clash(two, dict(k, e_ratio=-k["e_ratio"])) > 1.0
    assert clash(items, k) < V.EPS and clash(items, dict(k, sign=-1)) > 1.0


def test_usb_plug_must_miss_the_table():
    go = lambda a: V.task_plug([], None, "usb", 20 * math.cos(a), 20 * math.sin(a), 12.0, a, [], -54.0)[1]
    assert go(0.0)[0] == 0 and go(math.pi)[0] == 0 and go(math.pi / 2)[0] == 0
    assert go(-math.pi / 2)[0] > 50 and go(-math.pi / 2)[1] == "table"


def test_ring_half_only_goes_on_with_the_right_twist(train):
    g, items = train; k = V.kin(g); kt = math.tan(math.radians(g.helix)) / (g.zr * g.m / 2)
    go = lambda s: V.task_insert(items, k, "ring", ["part:ring_rear"], ["part:planet_1", "part:sun"], [(-d, -s * kt * d, 0, 0) for d in (6.0, 3.0, 1.0)])[1][0]
    assert go(1) <= V.EPS and go(-1) > 1.0 and go(0) > 1.0


def test_key_is_blocked_when_a_planet_is_in_the_way(train):
    g, items = train; k = V.kin(g); z = g.z_bell + g.fl + 0.05
    key = lambda a: [(9 * math.cos(a), 9 * math.sin(a), z, 1, 1.155, 60)]
    assert V.task_access(items, k, "gap", 0.0, key(math.pi / 3), ["part:planet_1", "part:sun"])[1][0] == 0
    assert V.task_access(items, k, "planet", 0.0, key(0.0), ["part:planet_1", "part:sun"])[1][0] > 5


def test_workers_never_run_the_callers_script(tmp_path):
    """A script without a __main__ guard must not start itself again in every worker."""
    import subprocess, sys
    f = tmp_path / "unguarded.py"
    f.write_text("import os\nprint('RUN', flush=True)\nfrom knuckle.recipes.joint.mech import build as B\nex = B.pool(3)\nf = [ex.submit(B._ready, 0.4) for _ in range(9)]\nprint(len({x.result() for x in f}) == 3, __file__.endswith('unguarded.py'))\nex.shutdown()\n")
    out = subprocess.run([sys.executable, str(f)], capture_output=True, text=True, cwd=ROOT, timeout=120)
    assert out.stdout.count("RUN") == 1 and "True True" in out.stdout, out.stdout + out.stderr


def test_wall_measurement_reads_a_known_tube(tmp_path):
    import manifold3d as m3
    t = m3.Manifold.cylinder(10, 10, 10, 96) - m3.Manifold.cylinder(12, 9.1, 9.1, 96).translate([0, 0, -1]); q = t.to_mesh64()
    np.savez(tmp_path / "mesh.npz", v0=np.array(q.vert_properties)[:, :3], f0=np.array(q.tri_verts).astype(np.int32))
    assert V.task_wall(str(tmp_path))[0] == pytest.approx(0.9, abs=0.02)


@pytest.mark.slow
@pytest.mark.parametrize("dp", [DP, CYC], ids=["planetary", "cycloidal"])
def test_whole_stage(dp, tmp_path):
    """The real stage with a placed board and a plain disc for the circuit carrier: every mechanics check passes except what the stand-ins cannot know."""
    import struct
    import manifold3d as m3
    from knuckle.engine import Ctx
    from knuckle.recipes.joint import graph
    from knuckle.schema import Check, DesignIntent, Entity, Part
    from knuckle.kit import mesh as M
    import knuckle.recipes.joint.stages.layout, knuckle.recipes.joint.stages.mechanics  # noqa: F401
    d = {n: tmp_path / n for n in ("size", "layout", "electronics", "carrier", "mechanics")}
    for p in d.values(): p.mkdir()
    (d["size"] / "sizing.json").write_text(json.dumps(dp)); intent = DesignIntent(name="t", recipe="joint")
    graph.stages["layout"].fn(Ctx(intent, d["layout"], {"size": d["size"]}, print)); g = json.loads((d["layout"] / "stack.json").read_text())
    place = [("mcu", "xiao-esp32s3", "rear", -17.0, -12.5, 270), ("driver", "simplefoc-mini-v23", "rear", 18.0, 9.7, 0), ("enc", "mt6701-yyc", "front", 0, 0, 0), ("xt30", "xt30-m", "rear", -4.0, 32.0, 0), ("can", "can-pal", "rear", -20.0, 15.6, 90)]
    (d["electronics"] / "electronics.json").write_text(json.dumps(dict(modules=[dict(id=f"module:{k}", library_id=l, side=s, x=x, y=y, rot_deg=a, pins={}) for k, l, s, x, y, a in place], nets=[])))
    c = m3.Manifold.cylinder(3, 41, 41, 96)
    for k in g["a_post"]:
        c = c - m3.Manifold.cylinder(5, 1.75, 1.75, 24).translate([g["r_post"] * math.cos(math.radians(k)), g["r_post"] * math.sin(math.radians(k)), -1])
    q = c.translate([0, 0, g["z_board0"]]).to_mesh64(); M.write_stl(d["carrier"] / "carrier.stl", np.array(q.vert_properties)[:, :3], np.array(q.tri_verts).astype(int))
    graph.stages["mechanics"].fn(Ctx(intent, d["mechanics"], {k: d[k] for k in ("size", "layout", "electronics", "carrier")}, print))
    out = d["mechanics"]; checks = [Check(**x) for x in json.loads((out / "checks.json").read_text())]; [Entity(**x) for x in json.loads((out / "entities.json").read_text())]
    assert not [(x.id, x.value) for x in checks if x.status == "fail"]
    parts = [Part(**x) for x in json.loads((out / "assembly.json").read_text())["parts"]]
    raw = (out / "assembly.glb").read_bytes(); n = struct.unpack_from("<I", raw, 12)[0]; nodes = [x["name"] for x in json.loads(raw[20:20 + n])["nodes"]]
    assert sorted(nodes) == sorted(p.id for p in parts) and len(raw) < 6e6
    for p in parts:
        for k, f in p.files.items():
            assert k == "glb" or (out / f).stat().st_size > 200
    m = json.loads((out / "mechanics.json").read_text()); hp = m["heat_path"]; area = {(c["a"], c["b"]): c["area_mm2"] for c in hp["contacts"]}
    assert 250 < area[("part:motor", "part:heat_ring")] < 600 and area[("part:heat_ring", "part:mount")] > 800 and sum(f["area_mm2"] for f in hp["air_faces"]) > 6000
    assert hp["vents"]["lower_mm2"] > 700 and hp["vents"]["upper_mm2"] > 700 and hp["vents"]["rise_mm"] > 40
