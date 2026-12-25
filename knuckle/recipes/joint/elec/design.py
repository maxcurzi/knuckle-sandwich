"""The electronics design flow as plain functions (the stage in knuckle/recipes/joint/stages/electronics.py is a thin wrapper).

place -> board spec -> KiCad board + DSN -> Freerouting and the own grid router -> pick the better DRC-clean result ->
tracks -> wires (graph walk) -> Electronics model. Everything is geometry in mm in the board frame (x right, y up, seen from the front).
"""
from __future__ import annotations
import json, math, os, subprocess, shutil, time
from pathlib import Path

from .parts import part, to_board, body_polygon, WALL_MM, EDGE_MM, STANDOFF_MM, TAIL_MM, ROOT
from .netlist import ModSpec, NetSpec

PYTHON_KICAD = "/usr/bin/python3"
WORKER = str(Path(__file__).with_name("kicad_worker.py"))
JAVA = None
for g in sorted((ROOT / ".tools" / "jdk25").glob("jdk-*/bin/java")):
    JAVA = str(g)
JAR = str(ROOT / ".tools" / "freerouting.jar")

REFS = {"mcu": "U1", "driver": "U2", "enc": "U3", "buck": "U4", "cap": "C1", "tvs": "D1", "d5v": "D2", "xt30": "J1",
        "motor": "J2", "can": "J3", "canout": "J4", "oenc": "J5"}

CLEAR = WALL_MM
RULES = {"clearance": CLEAR, "min_track": 0.7, "min_via_d": 1.6, "min_hole": 1.0, "edge": EDGE_MM}
CLASSES = [
    {"name": "Default", "track": 0.7, "via_d": 1.6, "via_drill": 1.0},
    {"name": "W05", "track": 0.7, "via_d": 1.6, "via_drill": 1.0},
    {"name": "W08", "track": 1.0, "via_d": 2.2, "via_drill": 1.3},
]
CLASS_OF = {0.5: "W05", 0.8: "W08"}
CHAN = {0.5: (0.7, 0.8), 0.8: (1.0, 1.1)}     # channel width, depth (library/hardware.json wire)


def run(cmd, timeout=600, env=None, log=None):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
    if log:
        log(f"$ {' '.join(map(str, cmd[:3]))} ... rc={r.returncode}")
    return r


def fitted_pins(mods: list[ModSpec], nets: list[NetSpec]):
    net_of = {}
    for n in nets:
        for s in n.pins:
            net_of[s] = n
    return net_of


def board_spec(mods, nets, poses, layout, parts_by_key, include_pegs=True):
    """JSON for kicad_worker.build. Pad positions come from the mirror-aware transform in parts.to_board."""
    net_of = fitted_pins(mods, nets)
    spec = {"radius": layout["board_radius_mm"], "rules": RULES, "classes": CLASSES, "screws": [], "modules": [], "nets": []}
    for n in nets:
        spec["nets"].append({"name": n.key, "cls": CLASS_OF[n.wire_mm]})
    for k in layout["board_keepouts"]:
        spec["screws"].append({"x": k["x"], "y": k["y"], "r": k["r"], "hole": 3.5})
    for m in mods:
        p = parts_by_key[m.key]; ps = poses[m.key]
        pads = []
        for pin, q in p.pins.items():
            s = f"{m.key}.{pin}"
            if s not in net_of:
                continue
            x, y = to_board(q, (ps[0], ps[1]), ps[2], m.side)
            layers = "both" if p.bodyless else ("F" if m.side == "rear" else "B")
            pads.append({"name": pin, "x": x, "y": y, "pocket": p.pocket_d(pin), "drill": p.drill(pin), "layers": layers,
                         "net": net_of[s].key})
        d = {"ref": REFS[m.key], "value": p.name, "x": ps[0], "y": ps[1], "side": m.side, "pads": pads, "pegs": []}
        if not p.bodyless:
            d["outline"] = [list(c) for c in body_polygon(p, (ps[0], ps[1]), ps[2], m.side).exterior.coords[:-1]]
        if include_pegs:
            for hx, hy in p.mount_holes:
                x, y = to_board((hx, hy), (ps[0], ps[1]), ps[2], m.side)
                d["pegs"].append({"x": x, "y": y, "r": 2.0, "face": "B" if m.side == "rear" else "F"})
        spec["modules"].append(d)
    return spec


def freerouting(dsn: Path, ses: Path, passes=40, threads=4, timeout=420, log=lambda m: None):
    tmpd = os.environ.get("TMPDIR") or "/var/tmp"
    cmd = [JAVA, "-Xmx1500m", f"-Djava.io.tmpdir={tmpd}", "-jar", JAR, "--gui.enabled=false", "--router.neck_width_um=1000", "--router.autorouter.stagnation_pass_limit=80", "-de", str(dsn), "-do", str(ses), "-mp", str(passes), "-mt", str(int(os.environ.get("KNUCKLE_FR_THREADS", threads)))]
    t0 = time.time()
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        log("freerouting timed out")
        return False, time.time() - t0, ""
    ok = ses.exists() and ses.stat().st_size > 100
    return ok, time.time() - t0, (r.stdout + r.stderr)[-3000:]


def drc(pcb: Path, out: Path):
    """kicad-cli DRC -> summary dict."""
    r = run(["kicad-cli", "pcb", "drc", "--format", "json", "--severity-all", "--all-track-errors", "--units", "mm",
             "-o", str(out), str(pcb)])
    d = json.loads(out.read_text())
    viol = {}
    items = []
    for v in d.get("violations", []):
        viol[v["type"]] = viol.get(v["type"], 0) + 1
        items.append({"type": v["type"], "severity": v.get("severity"), "desc": v.get("description"),
                      "items": [(i.get("description"), i.get("pos")) for i in v.get("items", [])][:3]})
    unc = d.get("unconnected_items", [])
    return {"violations": viol, "n_violations": len(d.get("violations", [])), "unconnected": len(unc),
            "clean": len(d.get("violations", [])) == 0 and len(unc) == 0, "details": items[:40],
            "kicad": d.get("kicad_version", "")}


# ---------------------------------------------------------------------------------------------- DSN patch
def patch_dsn(text: str, spec: dict) -> str:
    """KiCad exports every through-hole pad on all layers. Our pads exist on ONE face only (the far face of their module),
    so rewrite those pins to single-layer padstacks, and make every keepout a via keepout too."""
    import re
    lay = {}
    for m in spec["modules"]:
        for p in m["pads"]:
            lay[(m["ref"], p["name"])] = p["layers"]
    used = {}

    def fix_image(mm):
        block = mm.group(0)
        ref = mm.group(1)

        def pin(pm):
            name = pm.group(2)
            l = lay.get((ref, name.strip('"')))
            if l in ("F", "B"):
                ps = pm.group(1).replace("[A]", "[T]" if l == "F" else "[B]")
                used[ps] = (pm.group(1), l)
                return f"(pin {ps} {pm.group(2)} "
            return pm.group(0)
        return re.sub(r'\(pin (\S+) ("[^"]+"|\S+) ', pin, block)
    text = re.sub(r'\(image knuckle:(\w+)\n(?:.*\n)*?    \)\n', fix_image, text)
    defs = ""
    for new, (old, l) in used.items():
        defs += f'    (padstack {new}\n      (shape (circle {"F.Cu" if l == "F" else "B.Cu"} {re.search(r"Pad_([0-9.]+)_um", old).group(1)}))\n      (attach off)\n    )\n'
    text = text.replace("    (padstack ", defs + "    (padstack ", 1)
    text = re.sub(r'(\(keepout "" \(polygon [^)]*\)\))', lambda m: m.group(1) + "\n    " + m.group(1).replace("(keepout", "(via_keepout", 1), text)
    # copper-to-edge: Freerouting keeps a track edge `clearance` away from the boundary, so shrink the boundary by (edge - clearance)
    rb = (spec["radius"] - spec["rules"]["edge"] + 0.2) * 1000.0
    pts = " ".join(f"{100000 + rb * math.cos(2 * math.pi * i / 120):.1f} {-100000 + rb * math.sin(2 * math.pi * i / 120):.1f}" for i in range(121))
    text = re.sub(r"\(boundary\s*\(path pcb 0[^)]*\)\s*\)", f"(boundary\n      (path pcb 0  {pts})\n    )", text, count=1)
    return text


def grid_problem(spec: dict) -> dict:
    cls = {c["name"]: c for c in spec["classes"]}
    nets = {n["name"]: {"w": cls[n["cls"]]["track"], "via_d": cls[n["cls"]]["via_d"], "via_drill": cls[n["cls"]]["via_drill"]}
            for n in spec["nets"]}
    pads, keepouts = [], []
    for m in spec["modules"]:
        for p in m["pads"]:
            pads.append({"ref": m["ref"], "name": p["name"], "x": p["x"], "y": p["y"], "size": p["pocket"], "drill": p["drill"],
                         "layers": p["layers"], "net": p["net"]})
        for pg in m.get("pegs", []):
            keepouts.append({"x": pg["x"], "y": pg["y"], "r": pg["r"], "layers": pg["face"]})
    for s in spec["screws"]:
        keepouts.append({"x": s["x"], "y": s["y"], "r": s["r"], "layers": "FB"})
    return {"radius": spec["radius"], "clearance": spec["rules"]["clearance"], "edge": spec["rules"]["edge"], "nets": nets,
            "pads": pads, "keepouts": keepouts}


# ---------------------------------------------------------------------------------------------- the flow
def kicad(cmd, *args, log=None):
    r = run([PYTHON_KICAD, WORKER, cmd, *map(str, args)], log=log)
    if r.returncode != 0:
        raise RuntimeError(f"kicad worker {cmd} failed: {r.stderr[-800:]}")
    return r.stdout


def route_and_pick(spec: dict, work: Path, log=lambda m: None, grid_budget=0.0, fr_passes=60, via_costs=(5000, 3000), routes=None, stop_when_clean=True):
    """Build the KiCad board, route it, judge every result with kicad-cli, return candidates best first.
    Freerouting is run once per through-hole cost (a hand-bent hole is expensive, but crossings must be possible), the dearest first (fewest holes),
    and the next one only when the result is not DRC-clean. `routes` (template.py) maps a board hash to a stored session file: the
    same board then needs no routing run at all, and the answer is the same every time. The own grid router is a second opinion that is only
    run when `grid_budget` > 0 (it has never finished a whole board)."""
    from . import grid_router, template
    work.mkdir(parents=True, exist_ok=True)
    (work / "spec.json").write_text(json.dumps(spec))
    cw = {c["name"]: c["track"] for c in spec["classes"]}
    (work / "widths.json").write_text(json.dumps({n["name"]: cw[n["cls"]] for n in spec["nets"]}))
    kicad("build", work / "spec.json", work, log=log)
    kicad("dsn", work / "board.kicad_pcb", work / "board.dsn", log=log)
    base = patch_dsn((work / "board.dsn").read_text(), spec)
    cands = []
    for vc in via_costs:
        tag = f"fr{vc}"
        dsn = base.replace("    (boundary", AUTOROUTE.replace("VIA_COST", str(vc)) + "    (boundary", 1)
        (work / f"{tag}.dsn").write_text(dsn)
        ses = work / f"{tag}.ses"
        bh = template.board_hash(spec, vc)
        stored = (routes or {}).get(bh)
        ok, secs = False, 0.0
        if stored:
            ses.write_text(stored["ses"]); ok = True
            log(f"stored routing for this board (via cost {vc}): no Freerouting run")
        else:
            for attempt in range(3):
                ses.unlink(missing_ok=True)
                ok, secs, out = freerouting(work / f"{tag}.dsn", ses, passes=fr_passes, log=log)
                if ok:
                    break
                log(f"freerouting attempt {attempt + 1} gave no result: {out[-200:].strip()}")
        if not ok:
            continue
        kicad("import", work / "board.kicad_pcb", ses, work / f"{tag}.kicad_pcb", work / "widths.json", work / f"{tag}_ex.json", log=log)
        shutil.copy(work / "board.kicad_pro", work / f"{tag}.kicad_pro")
        d = drc(work / f"{tag}.kicad_pcb", work / f"{tag}_drc.json")
        cands.append({"name": f"freerouting (via cost {vc})", "pcb": work / f"{tag}.kicad_pcb", "drc": d, "seconds": secs, "hash": bh, "ses": ses.read_text(),
                      "stored": bool(stored), "via_cost": vc, "ex": json.loads((work / f"{tag}_ex.json").read_text())})
        log(f"freerouting via cost {vc}: DRC {'clean' if d['clean'] else d['violations']}, {len(cands[-1]['ex']['vias'])} through-holes, {secs:.0f}s")
        if stop_when_clean and d["clean"]:
            break
    # --- the own router finishes what Freerouting left open (only the open connections; everything else stays as it is)
    lay0 = {(m["ref"], q["name"]): q["layers"] for m in spec["modules"] for q in m["pads"]}
    gprob = grid_problem(spec)
    for c in list(cands):
        if c["drc"]["clean"] or c["drc"]["unconnected"] == 0 and c["drc"]["n_violations"] > 0:
            continue
        if any(x["drc"]["clean"] for x in cands):
            break
        for q in c["ex"]["pads"]:
            if (q["ref"], q["name"]) in lay0:
                q["layers"] = lay0[(q["ref"], q["name"])]
        try:
            comp = grid_router.Router(gprob, log=log).complete(c["ex"], budget_s=60.0)
        except Exception as e:
            comp = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        if not comp.get("ok") or not comp["tracks"]:
            log(f"own router could not finish {c['name']}: {comp.get('error', 'nothing to add')}")
            continue
        tag = f"cmp{abs(hash(c['name'])) % 10000}"
        (work / f"{tag}.json").write_text(json.dumps(comp))
        kicad("addtracks", c["pcb"], work / f"{tag}.json", work / f"{tag}.kicad_pcb", log=log)
        shutil.copy(work / "board.kicad_pro", work / f"{tag}.kicad_pro")
        d = drc(work / f"{tag}.kicad_pcb", work / f"{tag}_drc.json")
        kicad("extract", work / f"{tag}.kicad_pcb", work / f"{tag}_ex.json")
        log(f"{c['name']} completed by the own router ({len(comp['tracks'])} tracks, nets {comp['open_nets']}): DRC {'clean' if d['clean'] else d['violations']} unconnected {d['unconnected']}")
        cands.append({"name": c["name"] + " + own router", "pcb": work / f"{tag}.kicad_pcb", "drc": d, "seconds": c["seconds"] + comp["seconds"],
                      "ex": json.loads((work / f"{tag}_ex.json").read_text()), "completed": comp["open_nets"]})
    # --- own grid router, whole board
    try:
        gr = grid_router.Router(gprob, log=log).solve(budget_s=grid_budget) if grid_budget > 0 and not any(x["drc"]["clean"] for x in cands) else \
            {"ok": False, "tries": 0, "seconds": 0.0, "tracks": [], "vias": [], "error": "skipped"}
    except Exception as e:                                # the second opinion must never take the stage down
        gr = {"ok": False, "error": f"{type(e).__name__}: {e}", "tracks": [], "vias": [], "seconds": 0, "tries": 0}
    if gr["ok"]:
        (work / "grid_tracks.json").write_text(json.dumps(gr))
        kicad("addtracks", work / "board.kicad_pcb", work / "grid_tracks.json", work / "grid.kicad_pcb", log=log)
        shutil.copy(work / "board.kicad_pro", work / "grid.kicad_pro")
        d = drc(work / "grid.kicad_pcb", work / "grid_drc.json")
        kicad("extract", work / "grid.kicad_pcb", work / "grid_ex.json")
        cands.append({"name": "own grid router", "pcb": work / "grid.kicad_pcb", "drc": d, "seconds": gr["seconds"], "ex": json.loads((work / "grid_ex.json").read_text())})
    elif gr.get("tries"):
        log(f"own grid router did not finish: {gr.get('error', 'no solution within the budget')} ({gr['tries']} orderings, {gr['seconds']:.0f}s)")
    lay = {(m["ref"], q["name"]): q["layers"] for m in spec["modules"] for q in m["pads"]}
    for c in cands:
        ex = c["ex"]
        for q in ex["pads"]:
            if (q["ref"], q["name"]) in lay:
                q["layers"] = lay[(q["ref"], q["name"])]        # KiCad reports every through-hole pad as two-sided; ours are not
        c["length_mm"] = sum(math.hypot(t["x2"] - t["x1"], t["y2"] - t["y1"]) for t in ex["tracks"])
        c["vias"] = len(ex["vias"])
        c["segments"] = len(ex["tracks"])
    if not cands:
        raise RuntimeError("neither router produced a board")
    cands.sort(key=lambda c: (not c["drc"]["clean"], c["drc"]["n_violations"] + c["drc"]["unconnected"], c["vias"], c["length_mm"]))
    return cands, gr


AUTOROUTE = """    (autoroute_settings
      (fanout off)
      (autoroute on)
      (postroute on)
      (vias on)
      (via_costs VIA_COST)
      (plane_via_costs 5)
      (start_ripup_costs 1500)
      (start_pass_no 1)
      (layer_rule F.Cu
        (active on)
        (preferred_direction horizontal)
        (preferred_direction_trace_costs 1.0)
        (against_preferred_direction_trace_costs 1.0)
      )
      (layer_rule B.Cu
        (active on)
        (preferred_direction vertical)
        (preferred_direction_trace_costs 1.0)
        (against_preferred_direction_trace_costs 1.0)
      )
    )
"""
