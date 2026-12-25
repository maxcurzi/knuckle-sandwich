"""Run the autopilot on the simulated lawn.

    uv run python robots/dentist/mission/run.py            2 hours, writes results.json and replay.json
    uv run python robots/dentist/mission/run.py --whole    goes on over several charges until the lawn is done
    uv run python robots/dentist/mission/run.py --what-if  other soils and single design changes
    uv run python robots/dentist/mission/run.py --hard     harder places and harder going than the main set
    ... --quick                                            three lawns per case, prints only
    uv run python robots/dentist/mission/figures.py        pictures from results.json and replay.json
"""
import json
import math
import sys
import time
import tomllib
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]

import numpy as np  # noqa: E402

import crown  # noqa: E402
from autopilot import Command, Config, LawnMap, Pilot, Zone  # noqa: E402
from lawn import BED, CANOPY, DOCK, DROP, OUTLINE, TRUNK, Lawn  # noqa: E402
from robot import Robot  # noqa: E402

DT = 0.1
REPLAY_SEED = 4
CELL = 0.1
KINDS = {"search": "searching", "travel": "driving", "park": "driving", "undock": "driving", "close in": "closing in and looking",
         "look": "closing in and looking", "cover": "closing in and looking", "pull": "pulling",
         "back off": "checking", "check": "checking", "back in": "emptying", "empty": "emptying", "pull away": "emptying",
         "wait fix": "waiting", "retrace": "waiting",
         "ready": "waiting", "charge": "charging", "done": "done", "stopped": "waiting", "recover": "pulling"}


def load(name):
    return tomllib.loads((HERE / name).read_text())


def change(tree, overrides):
    for key, value in (overrides or {}).items():
        *path, last = key.split(".")
        node = tree
        for k in path:
            node = node[k]
        node[last] = value
    return tree


def simulate(case):
    """One run of one seed. case: dict(seed, crown_error, aged, soil, params, runs, record)."""
    p = change(load("../params.toml"), case.get("params"))
    a = change(load("assumptions.toml"), case.get("assume"))
    seed, runs = case["seed"], case.get("runs", 1)
    cfg = Config.load(p, **case.get("own", {}))
    ground = Lawn(a, seed, cfg.mat)
    bot = Robot(p, a, ground, seed, case["crown_error"], case.get("aged", False), case.get("soil"))
    told = ground.told                  # surveyed corners, not the true ones
    trunk = Zone("trunk", cfg.keep_out, centre=told["trunk"][0], radius=TRUNK[2])
    lawn_map = LawnMap(told["outline"], [Zone("bed", cfg.keep_out, points=tuple(told["bed"])), trunk], cfg.keep_out)
    pilot = Pilot(cfg, lawn_map, DOCK, DROP, runs)

    x0, y0, x1, y1 = ground.outline.bounds
    gx, gy = np.arange(x0 + CELL / 2, x1, CELL), np.arange(y0 + CELL / 2, y1, CELL)
    seen = np.zeros((len(gx), len(gy)), bool)
    spent, phases, metres, track = {}, {}, 0.0, []
    end = 3600 * p["mission"]["hours"] + 300 if runs == 1 else 40 * 3600
    s = bot.step(Command(), DT)
    was = (bot.x, bot.y)
    k, full = 0, []
    while pilot.state != "done" and bot.t < end:
        state = pilot.state
        c = pilot.step(s)
        if pilot.state == "stopped" and pilot.locks.latched and pilot.job:      # calls for help, and nobody comes
            break
        bot.hand = 1 < bot.t < 2        # a person sends it off
        waits = pilot.job and not pilot.away        # on the charger, or for daylight
        if state == "ready" and pilot.away:
            full.append(1 - bot.used / bot.full)    # the charge it leaves with
        dt = 1.0 if waits and bot.contact and not bot.shove else DT     # nothing moves meanwhile
        s = bot.step(c, dt)
        kind = "charging" if waits else KINDS[state]
        spent[kind] = spent.get(kind, 0) + dt
        if state == "pull" and pilot.pull:
            phases[pilot.pull.phase] = phases.get(pilot.pull.phase, 0) + DT
        metres += math.dist(was, (bot.x, bot.y))
        was = bot.x, bot.y
        k += 1
        if k % 3 == 0 and (bot.v[0] or bot.v[2]):
            i, j = int((bot.x - x0) / CELL), int((bot.y - y0) / CELL)
            i0, j0 = max(0, i - 5), max(0, j - 5)
            X, Y = np.meshgrid(gx[i0:i + 6] - bot.x, gy[j0:j + 6] - bot.y, indexing="ij")
            cs, sn = math.cos(bot.heading), math.sin(bot.heading)
            seen[i0:i + 6, j0:j + 6] |= in_view(bot, X * cs + Y * sn, -X * sn + Y * cs)
        if case.get("record") and k % 10 == 0:
            track.append((round(100 * bot.x), round(100 * bot.y), round(math.degrees(bot.heading)) % 360, pilot.state,
                          round(100 * (1 - bot.used / bot.full), 1), round(bot.bin)))
    charges = runs - pilot.runs
    out = score(p, cfg, ground, bot, pilot, seen, (gx, gy), spent, metres, charges) | dict(left_with=full)
    if charges > 1:                     # these two compare one run with one battery charge
        out |= dict(spare_wh=None, usable_wh=None)
    out |= dict(seed=seed, charges=charges, pull_s={k: v / max(1, pilot.pulls) for k, v in phases.items()})
    if case.get("record"):
        out["replay"] = replay(ground, bot, pilot, track, case)
    return out


def in_view(bot, fwd, left):
    h, tilt, across, along = bot.view
    g = fwd - bot.p["camera"]["ahead"] / 1000
    axis = h * math.cos(tilt) + g * math.sin(tilt)
    up = g * math.cos(tilt) - h * math.sin(tilt)
    return (np.abs(up) < axis * along) & (np.abs(left) < axis * across)


def fates(cfg, ground, bot):
    """What became of every real plant. "Pulled" counts also the few that fell off again, see left_lying."""
    m = LawnMap(OUTLINE, [Zone("bed", cfg.keep_out, points=tuple(BED)), Zone("trunk", cfg.keep_out, centre=TRUNK[:2], radius=TRUNK[2])], cfg.keep_out)
    tries = {}
    for e in bot.pull_log:
        if e["plant"] >= 0:
            tries[e["plant"]] = tries.get(e["plant"], 0) + 1
    out = []
    for i, (x, y) in enumerate(ground.xy):
        if not bot.standing[i]:
            out.append("pulled, first try" if tries[i] == 1 else "pulled, second try")
        elif i in tries:
            out.append("tried, left standing")
        elif bot.covered[i]:
            out.append("under the mat")
        elif i in bot.unevens:
            out.append("ground too uneven")
        elif m.room(x, y) < 0:
            out.append("too close to an edge")
        elif math.dist((x, y), TRUNK[:2]) < CANOPY + 0.1:
            out.append("under the tree")
        elif not bot.passed[i]:
            out.append("not reached in time")
        elif bot.ever_seen[i]:
            out.append("seen, not pulled")
        else:
            out.append("overlooked by the camera")
    return out


FATES = ("pulled, first try", "pulled, second try", "tried, left standing", "overlooked by the camera", "seen, not pulled",
         "ground too uneven", "under the tree", "too close to an edge", "under the mat", "not reached in time")


def score(p, cfg, ground, bot, pilot, seen, grid, spent, metres, charges):
    from shapely import contains_xy
    X, Y = np.meshgrid(*grid, indexing="ij")
    on = contains_xy(ground.ground, X, Y)
    fate = fates(cfg, ground, bot)
    count = {f: fate.count(f) for f in FATES}
    full = [e for e in bot.pull_log if e["full"]]
    off = np.array([(e["dx_mm"], e["dy_mm"]) for e in full if e["plant"] >= 0]).reshape(-1, 2)
    b, away = p["battery"], sum(v for k, v in spent.items() if k not in ("charging", "done", "stopped"))
    used = sum(w / (1 if k in ("spindle", "lift") else b["converter"]) for k, w in bot.wh.items())
    usable = bot.full * b["usable"]
    tried = sum(count[f] for f in FATES[:3])
    pulled, by_hand = count[FATES[0]] + count[FATES[1]], pilot.left_over()
    return dict(
        end=pilot.state, why=pilot.why_home or pilot.why_stopped, stop=pilot.why_stopped, away_h=away / 3600, metres=metres,
        lawn_m2=ground.area, seen_m2=float((seen & on).sum()) * CELL ** 2, lanes_left=len(pilot.lanes) + bool(pilot.lane), given_up_m=sum(math.dist(*q) for q in pilot.given_up),
        weeds=len(fate), passed=int(bot.passed.sum()), pulled=pulled, tried=tried, fates=count,
        pulls=len(bot.pull_log), too_firm=sum(not e["full"] for e in bot.pull_log),
        needless_holes=sum(e["plant"] < 0 for e in full), empties=pilot.empties, on_board_at_end=bot.aboard, at_drop_off=bot.dumped, fell_on_lawn=bot.fallen, bin_peak_ml=bot.bin_peak,
        # The first wish: no pulled weed stays on the lawn. How many do, which share of all pulled ones, and how many of them are on the owner's list.
        left_lying=len(bot.lying), left_lying_share=len(bot.lying) / max(1, pulled),
        left_lying_listed=sum(any(math.dist(q, w[:2]) < 0.15 for w in by_hand) for q in bot.lying), by_hand=len(by_hand),
        heap_touches=bot.heap_touches, off_mat=bot.off_mat, places_used=len(pilot.used),
        first_try=count[FATES[0]] / max(1, tried), after_retry=(count[FATES[0]] + count[FATES[1]]) / max(1, tried),
        offset_sd_mm=float(off.std()) if len(off) > 3 else None,
        minutes={k: v / 60 for k, v in spent.items()}, wh=bot.wh, battery_wh=used, usable_wh=usable,
        spare_wh=usable - used, hours_to_reserve=usable / used * away / 3600, watts=used / away * 3600,
        closest_mm=1000 * bot.closest, outside_s=bot.outside_s, no_fix_backouts=pilot.retraces,
        docked=bool(bot.contact) and (pilot.state in ("done", "charge") or not pilot.away),
        dock_again=pilot.dockings - charges, dock_hit_s=bot.dock_s)


def replay(ground, bot, pilot, track, case):
    """Compact record for an animation: one sample a second, whole centimetres and degrees."""
    names = sorted({r[3] for r in track})
    pulled = {}
    tries = {}
    for e in bot.pull_log:
        tries.setdefault(e["plant"], []).append([round(e["t"]), int(e["won"])])
        if e["won"]:
            pulled[e["plant"]] = round(e["t"])
    return dict(
        about="Simulated run of the dandelion robot. Lengths in cm, headings in degrees anticlockwise from +x, times in s.",
        seed=case["seed"], crown_error_mm=case["crown_error"], sample_s=1,
        lawn=dict(outline=[[round(100 * v) for v in q] for q in OUTLINE], bed=[[round(100 * v) for v in q] for q in BED],
                  trunk=[round(100 * v) for v in TRUNK], canopy_radius=round(100 * CANOPY),
                  dock=[round(100 * DOCK[0]), round(100 * DOCK[1]), round(math.degrees(DOCK[2]))],
                  drop=[round(100 * DROP[0]), round(100 * DROP[1]), round(math.degrees(DROP[2]))],
                  mat=[[round(100 * v) for v in q] for q in ground.mat.exterior.coords[:4]],
                  heaps=[[round(100 * v) for v in bot.plants[i]] for i, (on_mat, _) in bot.ground.items() if on_mat],
                  lying=[[round(100 * v) for v in q] for q in bot.lying],
                  objects=[[round(100 * v) for v in o] for o in ground.objects]),
        states=names, x=[r[0] for r in track], y=[r[1] for r in track], heading=[r[2] for r in track],
        state=[names.index(r[3]) for r in track], battery_pct=[r[4] for r in track[::10]], bin_ml=[r[5] for r in track[::10]],
        weeds=[dict(x=round(100 * x), y=round(100 * y), pulled=pulled.get(i), tries=tries.get(i, [])) for i, (x, y) in enumerate(ground.xy)],
        needless=[t for t, _ in tries.get(-1, [])])


def spread(rows, key):
    v = [r[key] for r in rows if r[key] is not None]
    if not v:
        return None
    lo, mid, hi = np.percentile(v, (10, 50, 90))
    return dict(low=float(lo), median=float(mid), high=float(hi), least=float(min(v)), most=float(max(v)))


def summary(rows):
    keys = [k for k, v in rows[0].items() if (v is None or isinstance(v, (int, float))) and not isinstance(v, bool) and k != "seed"]
    out = {k: spread(rows, k) for k in keys}
    for group in ("minutes", "pull_s", "wh", "fates"):
        names = sorted({n for r in rows for n in r[group]})
        out[group] = {n: spread([{n: r[group].get(n, 0)} for r in rows], n) for n in names}
    tried = max(1, sum(r["tried"] for r in rows))
    out["pooled"] = dict(tried=tried, left_lying_share=sum(r["left_lying"] for r in rows) / max(1, sum(r["pulled"] for r in rows)),
                         first_try=sum(r["fates"][FATES[0]] for r in rows) / tried,
                         after_retry=sum(r["pulled"] for r in rows) / tried)
    out["ends"] = {w: sum(r["why"] == w for r in rows) for w in sorted({r["why"] for r in rows})}
    out["stops"] = {w: sum(r["stop"] == w for r in rows) for w in sorted({r["stop"] for r in rows if r["stop"]})}
    out["docked"] = sum(r["docked"] for r in rows)
    out["seeds"] = len(rows)
    return out


CASES = {                               # the design as it stands, 2 hours, 20 lawns each
    "error 5 mm, new battery": dict(crown_error=5.0),
    "error 8 mm, new battery": dict(crown_error=8.0),
    "error 5 mm, aged battery": dict(crown_error=5.0, aged=True),
}
WHOLE = {                               # charge and go on until every lane is done, 6 lawns each
    "whole lawn": dict(crown_error=5.0, runs=8),
    "whole lawn, fix limit 3 m": dict(crown_error=5.0, runs=8, params={"mission.no_fix_limit_m": 3.0}),
}
WHATIF = {                              # one change at a time, 2 hours, 8 lawns each
    "young lawn, 6 kPa": dict(crown_error=5.0, soil=6.0),
    "at the limit, 20 kPa": dict(crown_error=5.0, soil=20.0),
    "firm soil, 45 kPa": dict(crown_error=5.0, soil=45.0),
    "position drift 30 mm": dict(crown_error=5.0, assume={"position.wander_mm": 30.0}),
    "error 3 mm": dict(crown_error=3.0),
    "two weeds per load": dict(crown_error=5.0, params={"bin.max_weeds": 2}),
    "dock without its printed mark": dict(crown_error=5.0, assume={"dock.mark": False}),
    "no slow lift": dict(crown_error=5.0, own=dict(slow_lift=11.0)),
}
FAR, NEAR = ({"position.hedge_m": 2.0, "position.hedge_edge": k} for k in (2, 0))
HARD = {                                # what could sink the real robot, 8 lawns each
    "poor fix along the far edge": dict(crown_error=5.0, assume=FAR),
    "poor fix along the far edge, fix limit 3 m": dict(crown_error=5.0, assume=FAR, params={"mission.no_fix_limit_m": 3.0}),
    "poor fix along the dock side": dict(crown_error=5.0, assume=NEAR),
    "poor fix along the dock side, fix limit 3 m": dict(crown_error=5.0, assume=NEAR, params={"mission.no_fix_limit_m": 3.0}),
    "false fixes for a minute along the dock side": dict(crown_error=5.0, assume=NEAR | {"position.canopy_good_s": 60.0, "position.canopy_false_s": 60.0}),
    "wet, slippery grass": dict(crown_error=5.0, assume={"pull.holds_up_to_kpa": 11.0}),       # from ../analysis: level ground, friction 0.2
    "holds only up to 16 kPa": dict(crown_error=5.0, assume={"pull.holds_up_to_kpa": 16.0}),
    "half of the clipped crowns lose their leaves": dict(crown_error=5.0, assume={"crown.cut_off": 0.5}),
    "100 ml per pull": dict(crown_error=5.0, assume={"pull.plug_ml": [80.0, 120.0]}),
    "heavy going, aged battery": dict(crown_error=5.0, aged=True, assume={"drive.rolling": 0.30},
                                      params={"body.target_mass": 2900.0}, soil=18.0),
    "slippery and shoved about": dict(crown_error=5.0, assume={"drive.spins_per_hour": 10.0, "lawn.pushes_per_hour": 5.0}),
    "holes and roots": dict(crown_error=5.0, assume={"drive.holes_per_hour": 2.0}),
    "trouble at the dock": dict(crown_error=5.0, assume={"dock.touched": 0.5, "dock.low_thing": 0.3, "dock.mains_fails_per_hour": 0.3}),
    "until the reserve, new battery": dict(crown_error=5.0, params={"mission.hours": 8.0}),
    "until the reserve, aged battery": dict(crown_error=5.0, aged=True, params={"mission.hours": 8.0}),
}
SETS = {"results.json": (CASES, 20), "whole_lawn.json": (WHOLE, 6), "what_if.json": (WHATIF, 8), "hard_cases.json": (HARD, 8)}
FLAGS = {"--whole": "whole_lawn.json", "--what-if": "what_if.json", "--hard": "hard_cases.json"}


def tidy(v):
    if isinstance(v, dict):
        return {k: tidy(w) for k, w in v.items()}
    if isinstance(v, list):
        return [tidy(w) for w in v]
    return round(float(v), 4) if isinstance(v, float) else v


def main():
    t0 = time.time()
    quick = "--quick" in sys.argv
    name = next((f for flag, f in FLAGS.items() if flag in sys.argv), "results.json")
    cases, n = SETS[name]
    main_set = name == "results.json"
    jobs = [(case, dict(q, seed=k, record=main_set and k == REPLAY_SEED and case == next(iter(cases))))
            for case, q in cases.items() for k in range(3 if quick else n)]
    with Pool(3) as pool:
        rows = pool.map(simulate, [j for _, j in jobs], chunksize=1)
    by = {}
    for (case, _), r in zip(jobs, rows):
        if "replay" in r and not quick:
            text = json.dumps(r["replay"], separators=(",", ":"))
            (HERE / "replay.json").write_text(text)
            print(f"replay.json {len(text) / 1000:.0f} kB")
        r.pop("replay", None)
        by.setdefault(case, []).append(r)
    out = {case: dict(summary=summary(rs), runs=rs) for case, rs in by.items()}
    if main_set:
        out["crown model"] = crown.table(load("../params.toml"), load("assumptions.toml")["crown"])
    if not quick:
        (HERE / name).write_text(json.dumps(tidy(out), separators=(",", ":")).replace('{"summary', '\n{"summary').replace('{"end"', '\n{"end"'))
    for case, d in out.items():
        if case == "crown model":
            continue
        q = d["summary"]
        print(f"\n{case}: {q['seeds']} seeds, docked {q['docked']}, ends {q['ends']}, called for help {q['stops']}, pooled {q['pooled']}")
        for k in ("charges", "away_h", "seen_m2", "weeds", "passed", "tried", "pulled", "first_try", "after_retry", "pulls", "too_firm", "needless_holes",
                  "empties", "places_used", "heap_touches", "off_mat", "fell_on_lawn", "left_lying", "left_lying_listed", "by_hand",
                  "given_up_m", "bin_peak_ml", "battery_wh", "spare_wh", "hours_to_reserve", "closest_mm", "outside_s", "offset_sd_mm",
                  "metres", "no_fix_backouts", "dock_again", "dock_hit_s"):
            if q[k]:
                print(f"  {k:18s} {q[k]['low']:8.2f} {q[k]['median']:8.2f} {q[k]['high']:8.2f}   min {q[k]['least']:.2f} max {q[k]['most']:.2f}")
        for g in ("minutes", "pull_s", "wh", "fates"):
            print(f"  {g}: " + ", ".join(f"{n} {v['median']:.1f}" for n, v in q[g].items()))
    print(f"\n{time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
