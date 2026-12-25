"""The thermal table: motor mount, housing and heat ring on the REAL parts, with and without the aluminium ring and the side vents, at the continuous
torque and at stall, for PETG and ASA, at three sets of film coefficients.  Writes docs/reports/thermal_table.md (and a JSON next to it).

    uv run python -m knuckle.recipes.joint.make.thermal_study --mechanics <mechanics folder> --size <size folder> --layout <layout folder> [--out docs/reports/thermal_table.md]

With no arguments it takes the newest cached mechanics, size and layout folders of the build cache.  Every number comes from knuckle/recipes/joint/make/thermal.py: the same
FE model the stress stage uses, so the table and the checks cannot disagree.  Takes a few minutes: 2 CalculiX runs per (configuration, material, film set).
"""
from __future__ import annotations
import argparse, json, os, sys, time
from pathlib import Path
import numpy as np

from knuckle.engine import ROOT, CACHE
from knuckle.schema import Part, JointRequirements
from . import thermal, mech, fea, scratch

MATERIALS = ("PETG", "ASA")
FILMS = ("low", "nominal", "high")


def _newest(stage: str) -> Path:
    ds = [d for d in (CACHE / stage).glob("*") if d.is_dir() and (d / "_stage.json").exists()]
    if not ds:
        raise SystemExit("no cached %s folder: run the build first or pass --%s" % (stage, stage))
    return max(ds, key=lambda d: d.stat().st_mtime)


def allowed_power(model, basis, vent, t_amb: float, t_limit: float, body: str) -> float:
    """Copper loss (W) at which the hottest point of `body` reaches t_limit (the vent flow makes the response slightly non-linear: bisect)."""
    def hot(p):
        r = thermal.combine(model, basis, p, t_amb, vent)
        return next(b["t_max"] for b in r["per_body"] if b["name"] == body)
    lo, hi = 0.0, 40.0
    if hot(hi) < t_limit:
        return hi
    for _ in range(40):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if hot(mid) < t_limit else (lo, mid)
    return 0.5 * (lo + hi)


def _load(mech_dir: Path, layout_dir: Path):
    layout = json.loads((layout_dir / "layout.json").read_text())
    mj = json.loads((mech_dir / "mechanics.json").read_text())
    parts = [Part(**p) for p in json.loads((mech_dir / "assembly.json").read_text())["parts"]]
    return parts, layout, mj


def run(mech_dir: Path, size_dir: Path, layout_dir: Path, out_md: Path, ambient_c: float = 25.0, torque_cont_nm: float = 1.2, log=print, noring=None):
    """noring = (mechanics folder, layout folder) of a build with `param:mount.heat_ring_mm = 0` (the plastic mount drawn by mechanics); without it the plastic
    mount case is taken from the ring build with the ring left out is NOT possible (the mount is an open frame), so a representative ring case is made instead."""
    sz = json.loads((size_dir / "sizing.json").read_text())
    motors, mats = mech.library("motors"), mech.library("materials")
    motor = motors[sz["motor"]]
    from ..stages.stress import motor_powers
    powers = motor_powers(sz, motor, JointRequirements(torque_cont_nm=torque_cont_nm, ambient_c=ambient_c))
    parts, layout, mj = _load(mech_dir, layout_dir)
    has_real_ring = any(p.id == "part:heat_ring" and p.files.get("step") for p in parts)
    configs = []                                               # (name, mechanics dir, parts, layout, mech json, ring mode)
    if noring:
        p0, l0, m0 = _load(Path(noring[0]), Path(noring[1]))
        configs.append(("plastic mount", Path(noring[0]), p0, l0, m0, "auto"))
    else:
        configs.append(("plastic mount (representative)", mech_dir, parts, layout, mj, "none"))
    configs.append(("heat ring" + ("" if has_real_ring else " (representative)"), mech_dir, parts, layout, mj, "auto" if has_real_ring else "synthetic"))
    rows, models = [], {}
    t0 = time.time()
    with scratch("thermal-study") as work:
        for cname, mdir, prts, lay, mjs, ring in configs:
            if ring == "none" and has_real_ring:
                log("skip %s: the real mount is an open frame; pass --mechanics-noring for the plastic-mount case" % cname)
                continue
            sc = thermal.real_scene(mdir, prts, sz, lay, motor, mats, work / ("scene_" + cname.split()[0] + ring), ring=ring, material="PETG", mech_json=mjs)
            model = thermal.build(sc["steps"], sc["names"], sc["roles"], sc["k"])
            log("%s: mesh %s" % (cname, model.note))
            for mat in MATERIALS:
                k_m, t_lim = thermal._material_k(mats, mat)
                model.k = [k_m if r == "plastic" else k for r, k in zip(model.roles, sc["k"])]
                bases = {f: thermal.solve_basis(model, str(work / ("%s_%s_%s" % (cname.split()[0], mat, f))), thermal.FILM_SETS[f]) for f in FILMS}
                log("  %s %s: solved (%s s)" % (cname, mat, ", ".join("%.0f" % b.seconds for b in bases.values())))
                for f in FILMS:
                    for vk, vent in (("vents", sc["vent"]), ("closed", None)):
                        for pk, pv in powers.items():
                            r = thermal.combine(model, bases[f], pv["p_w"], ambient_c, vent)
                            bm = {b["name"]: b for b in r["per_body"]}
                            plastic = [b for b in r["per_body"] if b["role"] == "plastic"]
                            hot = max(plastic, key=lambda b: b["t_max"])
                            rows.append(dict(config=cname, material=mat, films=f, vents=vk, power=pk, p_w=pv["p_w"], i_a=pv["i_a"], t_motor=r["t_motor_c"], t_mount=bm["mount"]["t_max"],
                                             t_housing=bm["housing"]["t_max"], t_cap=bm.get("rear_cap", {}).get("t_max"), t_ring=bm.get("heat_ring", {}).get("t_max"), t_cavity=r["t_cavity_c"],
                                             hot_body=hot["name"], t_hot=hot["t_max"], limit=t_lim, r_case_amb=r["r_case_ambient_k_per_w"], g_vent=r["g_vent_w_per_k"], closure=r["energy_balance"]["closure"]))
                    for vk, vent in (("vents", sc["vent"]), ("closed", None)):
                        rows.append(dict(config=cname, material=mat, films=f, vents=vk, power="allowed", p_w=allowed_power(model, bases[f], vent, ambient_c, t_lim, "mount"), limit=t_lim))
            models[cname] = dict(model=model.note, ring=sc["info"]["ring"], areas=[round(model.area_outer_mm2), round(model.area_inner_mm2)], vent=(sc["vent"].source if sc["vent"] else "none"))
    doc = dict(ambient_c=ambient_c, powers=powers, films=thermal.FILM_SETS, rows=rows, configs=models, seconds=round(time.time() - t0), sizing=dict(motor=sz["motor"], i_cont_a=sz["i_cont_a"], i_peak_a=sz["i_peak_a"]),
               real_ring=has_real_ring, real_plastic_mount=bool(noring))
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.with_suffix(".json").write_text(json.dumps(doc, indent=1, default=float))
    out_md.write_text(markdown(doc))
    return doc


def _f(v, d=1):
    return "-" if v is None else ("%.*f" % (d, v))


def markdown(doc) -> str:
    rows, P = doc["rows"], doc["powers"]
    amb = doc["ambient_c"]
    L = ["# Thermal table: motor mount, housing and heat ring on the real parts", "",
         "Made by `knuckle/recipes/joint/make/thermal_study.py` (the same CalculiX model the `stress` stage uses; %d s of solving). Ambient %.0f C. Temperatures are the HOTTEST POINT of each part, in C." % (doc["seconds"], amb), "",
         ]
    L += summary(doc)
    L += ["## What was computed", ""]
    L += ["- Heat source: copper loss of the motor only, P = 1.5 R I^2 (amplitude currents). No friction, iron, driver or MCU heat."]
    for k, v in P.items():
        L.append("  - **%s**: %.2f A, %.2f W: %s" % (k.replace("_", " "), v["i_a"], v["p_w"], v["what"]))
    L += ["- Configurations: " + "; ".join("**%s** (%s)" % (k, v["ring"]) for k, v in doc["configs"].items()) + ".",
          "- Materials: every printed part in PETG, then every printed part in ASA (library/materials.json: k 0.20 and 0.18 W/mK, long-term limit 50 and 80 C).",
          "- Vents: `vents` = the side slots of the housing exchange air with the room (stack effect, measured slot size); `closed` = no air exchange (dust cover on, or a very small slot).", ""]
    L += ["## Film coefficients and how uncertain they are", "",
          "| set | h outside (W/m2K) | h inside the bay (W/m2K) | vent discharge coefficient |", "|---|---|---|---|"]
    for k, v in doc["films"].items():
        L.append("| %s | %.0f | %.0f | %.1f |" % (k, v["h_out"], v["h_in"], v["cd"]))
    L += ["", thermal.UNCERTAINTY_TEXT, "",
          "Outside: natural convection on a 100 mm vertical cylinder at 15 to 40 K excess is 5 to 8 W/m2K, radiation from a plastic skin (emissivity 0.85 to 0.95) adds 5 to 6; they are combined. "
          "Inside: the bay air barely moves, so the exchange is mostly radiation between facing plastic and metal surfaces (4 to 10) and the motor is treated as one surface. "
          "Vents: one tall opening with air going in at the bottom and out at the top, Q = (Cd w / 3) sqrt(g H^3 dT / T) per slot. The temperature RISE scales with these numbers almost "
          "linearly: use the low set when you want to be safe, the nominal set to compare designs. **Nothing here has been measured on a real joint.**", ""]
    L += ["## Table 1: temperatures at the three power levels (nominal films, vents as drawn)", "",
          "| configuration | material | power | P (W) | motor case | mount | housing | rear cap | heat ring | limit | K/W motor to air |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        if r.get("films") == "nominal" and r.get("vents") == "vents" and r["power"] in P:
            hot = "**%s**" % _f(r["t_mount"]) if r["t_mount"] > r["limit"] else _f(r["t_mount"])
            L.append("| %s | %s | %s | %.2f | %s | %s | %s | %s | %s | %.0f | %.1f |" % (r["config"], r["material"], r["power"].replace("_", " "), r["p_w"], _f(r["t_motor"]), hot, _f(r["t_housing"]), _f(r["t_cap"]), _f(r["t_ring"]),
                                                                                       r["limit"], r["r_case_amb"]))
    L += ["", "Bold = above the material limit.  Stall at the peak current is steady-state if it were held for ever: it can never be reached because the 2 s limit stops it, so read it as 'how bad is a stuck output', not as an operating point.", ""]
    L += ["## Table 2: the same, at the low film set (all coefficients pessimistic) and the high set", "",
          "| configuration | material | power | mount low | mount high | housing low | housing high | limit |", "|---|---|---|---|---|---|---|---|"]
    by = {}
    for r in rows:
        if r.get("vents") == "vents" and r["power"] in P:
            by[(r["config"], r["material"], r["power"], r["films"])] = r
    for (cfg, mat, pk, f), r in sorted(by.items()):
        if f != "low":
            continue
        h = by[(cfg, mat, pk, "high")]
        L.append("| %s | %s | %s | %s | %s | %s | %s | %.0f |" % (cfg, mat, pk.replace("_", " "), _f(r["t_mount"]), _f(h["t_mount"]), _f(r["t_housing"]), _f(h["t_housing"]), r["limit"]))
    L += ["", "## Table 3: how much continuous copper loss the mount allows (hottest point of the mount reaches its limit)", "",
          "| configuration | material | limit (C) | films | vents | allowed P (W) | equals current (A amplitude) | against 'continuous torque' %.2f W | against rated current %.2f W |" % (P["continuous_torque"]["p_w"], P["rated_continuous"]["p_w"]),
          "|---|---|---|---|---|---|---|---|---|"]
    R = None
    for r in rows:
        if r["power"] == "allowed":
            ip = 0.0
            L.append("| %s | %s | %.0f | %s | %s | **%.2f** | %s | %s | %s |" % (r["config"], r["material"], r["limit"], r["films"], r["vents"], r["p_w"], ("%.2f" % ((r["p_w"] / (1.5 * _r_of(doc))) ** 0.5)) if _r_of(doc) else "-",
                                                                          "ok" if r["p_w"] >= P["continuous_torque"]["p_w"] else "**not enough**", "ok" if r["p_w"] >= P["rated_continuous"]["p_w"] else "no"))
    L += ["", "## Table 4: what the vents are worth (nominal films, continuous torque)", "", "| configuration | material | mount with vents | mount closed | difference (K) | air exchange (W/K) |", "|---|---|---|---|---|---|"]
    for (cfg, mat, pk, f), r in sorted(by.items()):
        if f == "nominal" and pk == "continuous_torque":
            c = next(x for x in rows if x.get("films") == "nominal" and x.get("vents") == "closed" and x["config"] == cfg and x["material"] == mat and x["power"] == pk)
            L.append("| %s | %s | %s | %s | %.1f | %.3f |" % (cfg, mat, _f(r["t_mount"]), _f(c["t_mount"]), c["t_mount"] - r["t_mount"], r["g_vent"]))
    L += ["", "## Model and its limits", ""]
    for k, v in doc["configs"].items():
        L.append("- **%s**: %s; mesh %d nodes / %d tets; outer skin %d mm2, inner faces %d mm2; vents: %s." % (k, v["ring"], v["model"]["nodes"], v["model"]["tets"], v["areas"][0], v["areas"][1], v["vent"]))
    L += ["- Touching faces are fused (no contact resistance at screwed or pressed joints): real joints add a little, so the real hottest point of the mount is a few K higher at the motor face.",
          "- The front end of the housing is adiabatic (it joins the gear stack, which is not modelled): slightly pessimistic.",
          "- The motor is one lumped body (stator base cylinder plus bell cylinder, uniform heat, k 15 W/mK). The winding is hotter than its case by P times the winding-to-case resistance, which this model does not compute.",
          "- `hottest point of the mount` is at the motor face: it is nearly the motor case temperature, because aluminium or plastic touching the motor base cannot be much cooler than the base.",
          "- A case marked 'representative' is made from the other drawing: the ring case replaces the top 2 mm of the drawn plastic mount by aluminium (167 W/mK) with the mount's own openings; the plastic case needs a build with `param:mount.heat_ring_mm = 0` (pass it with --mechanics-noring). Cases without that word use the parts mechanics drew.",
          "- Energy balance (heat out through skin and vents against heat in): worst case over all rows %.2f %%." % (100 * max(abs(1 - r["closure"]) for r in rows if "closure" in r)),
          "- Winding temperature, friction heat in the reducer and driver heat are not included. The plant model's R_ha should be compared with the last column of Table 1 (K/W from motor case to the room air).", ""]
    return "\n".join(L)


def summary(doc) -> list:
    """The few sentences the mechanics engineer needs first, all computed from the rows below."""
    rows, P, amb = doc["rows"], doc["powers"], doc["ambient_c"]
    cfgs = list(doc["configs"].keys())
    pick = lambda **kw: next((r for r in rows if all(r.get(k) == v for k, v in kw.items())), None)
    L = ["## Summary for mechanics", ""]
    for cfg in cfgs:
        rs = {f: pick(config=cfg, material="PETG", films=f, vents="vents", power="continuous_torque") for f in FILMS}
        rc = pick(config=cfg, material="PETG", films="nominal", vents="closed", power="continuous_torque")
        if None in rs.values() or rc is None:
            continue
        L.append("- **%s**: heat from motor case to room air %.1f K/W nominal (%.1f with pessimistic films, %.1f optimistic, %.1f with the vents blocked). Use the nominal number for R_ha of the plant model, the pessimistic one for margins." %
                 (cfg, rs["nominal"]["r_case_amb"], rs["low"]["r_case_amb"], rs["high"]["r_case_amb"], rc["r_case_amb"]))
    for mat in MATERIALS:
        parts = []
        for cfg in cfgs:
            a = pick(config=cfg, material=mat, films="nominal", vents="vents", power="allowed")
            lo = pick(config=cfg, material=mat, films="low", vents="vents", power="allowed")
            if a and lo:
                parts.append("%s %.1f W (%.1f W pessimistic)" % (cfg, a["p_w"], lo["p_w"]))
        if parts:
            lim = pick(material=mat, power="allowed")["limit"]
            L.append("- **%s** (limit %.0f C at the mount): the copper loss that brings the mount to its limit is %s. The requirement needs %.2f W (%.2f A), the sizing's rated continuous current %.2f W (%.2f A)." %
                     (mat, lim, "; ".join(parts), P["continuous_torque"]["p_w"], P["continuous_torque"]["i_a"], P["rated_continuous"]["p_w"], P["rated_continuous"]["i_a"]))
    base = [c for c in cfgs if c.startswith("plastic")]
    ring = [c for c in cfgs if c.startswith("heat ring")]
    if base and ring:
        a = pick(config=base[0], material="PETG", films="nominal", vents="vents", power="continuous_torque")
        b = pick(config=ring[0], material="PETG", films="nominal", vents="vents", power="continuous_torque")
        ac = pick(config=base[0], material="PETG", films="nominal", vents="closed", power="continuous_torque")
        bc = pick(config=ring[0], material="PETG", films="nominal", vents="closed", power="continuous_torque")
        L.append("- The aluminium ring takes %.0f %% off the resistance (%.1f to %.1f K/W). The side vents are worth %.1f K (plastic mount) and %.1f K (ring) at the continuous torque (Table 4)." %
                 (100 * (1 - b["r_case_amb"] / a["r_case_amb"]), a["r_case_amb"], b["r_case_amb"], ac["t_mount"] - a["t_mount"], bc["t_mount"] - b["t_mount"]))
    C_motor = 163.0 * 0.5
    st = P["stall_peak"]["p_w"]
    L.append("- Stall at the peak current (%.1f W) is not an operating point. Even with NO heat leaving at all, the motor body (about %.0f J/K: 163 g at 0.5 J/gK) needs at least %.0f s to warm by %.0f K, so the 2 s peak cannot hurt the plastic; the winding, which is much lighter, is the limit there and belongs to the plant model." %
             (st, C_motor, C_motor * 25.0 / st, 25.0))
    L.append("- Everything is an ESTIMATE with film coefficients taken from textbooks (see below). Nothing was measured on a real joint.")
    L.append("")
    return L


def _r_of(doc):
    from . import mech as m
    try:
        return float(m.library("motors")[doc["sizing"]["motor"]]["R"])
    except Exception:
        return 0.0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--mechanics"); ap.add_argument("--size"); ap.add_argument("--layout")
    ap.add_argument("--mechanics-noring", help="mechanics folder of a build with param:mount.heat_ring_mm = 0 (the plastic mount case), needs --layout-noring")
    ap.add_argument("--layout-noring")
    ap.add_argument("--out", default=str(ROOT / "docs/reports/thermal_table.md"))
    ap.add_argument("--from-json", help="only rewrite the markdown from an earlier JSON (no solving)")
    a = ap.parse_args(argv)
    if a.from_json:
        doc = json.loads(Path(a.from_json).read_text())
        Path(a.out).write_text(markdown(doc)); print("wrote", a.out); return
    os.environ.setdefault("TMPDIR", str(Path(__file__).resolve().parents[4] / ".cache/tmp"))
    doc = run(Path(a.mechanics) if a.mechanics else _newest("mechanics"), Path(a.size) if a.size else _newest("size"), Path(a.layout) if a.layout else _newest("layout"), Path(a.out), noring=((a.mechanics_noring, a.layout_noring) if a.mechanics_noring else None))
    print("wrote", a.out, "in", doc["seconds"], "s")


if __name__ == "__main__":
    main()
