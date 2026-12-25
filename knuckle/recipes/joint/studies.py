"""Fast-path studies: sweep parameters through the sizing model (milliseconds a point) and, for dynamic metrics, the Rust plant.

    from knuckle.recipes.joint.studies import run_study, sensitivity
    study = run_study(intent, [{"id": "param:reducer.face_mm", "values": [10, 14, 18]}], ["mass_g", "torque_peak_nm"], "what does face width buy?")
    sens  = sensitivity(spec, requirements)        # one-at-a-time, every metric: the numbers behind the knock-on view

Parameter ids (the same ids as everywhere else):
  req:<name>                       any numeric requirement. mode "redesign" (default for limits) re-runs the whole search, so the answer is
                                   the best joint for that value; mode "fixed" (default for operating conditions) keeps the design.
  param:reducer.module|face_mm|n_planets|zs|zp|pa_deg|helix_deg|R_mm|N|Rr_mm|E_mm|disc_mm|n_pins   geometry of the chosen design
  param:motor, param:material.gears, param:material.housing, param:thermal.r_wh_scale
  param:friction.eta, param:friction.coulomb_nm, param:motor.Kt|R|L|p_cont_w, param:driver.i_peak_a|i_cont_rms_a    model inputs
Metrics: every key of `METRICS` plus `feasible`, `score`, and (only when knuckle/recipes/joint/sim.py and the Rust core load) the plant metrics `PLANT_METRICS`.
Outputs may also be given as check ids ("check:size.torque_peak"): they are mapped to the metric behind them.

The study file written is the documented one: {id, title, question, entity, params:[{id,values}], columns:[{key,label,unit}], rows:[...],
best, note, seconds, evaluated}, plus design, variant, created, total, caveat, plot.
"""
from __future__ import annotations
import copy, itertools, json, os, time
from datetime import datetime, timezone
from pathlib import Path
import numpy as np

from knuckle.schema import DesignIntent, JointRequirements
from .sizing import Lib, search
from .sizing.lib import K, k_override
from .sizing.model import Env, REQS
from .sizing import evaluate as ev

METRICS = {
    "torque_peak_nm": ("Peak torque it can deliver", "Nm", "check:size.torque_peak"),
    "torque_cont_nm": ("Continuous torque", "Nm", "check:size.torque_cont"),
    "speed_rad_s": ("Speed while holding the continuous torque", "rad/s", "check:size.speed"),
    "ratio": ("Gear ratio", "", "param:reducer.ratio"),
    "od_mm": ("Outer diameter", "mm", "check:size.od"),
    "length_mm": ("Length", "mm", "check:size.length"),
    "mass_g": ("Mass", "g", "check:size.mass"),
    "backlash_deg": ("Play at the output (new)", "deg", "check:size.backlash"),
    "backlash_worn_deg": ("Play at the output (worn)", "deg", "check:size.backlash_worn"),
    "bom_gbp": ("Parts cost", "GBP", "check:cost.bom"),
    "efficiency": ("Efficiency at the continuous point", "", ""),
    "gear_efficiency": ("Gearbox efficiency", "", "param:friction.eta"),
    "tw_c": ("Winding temperature, continuous", "degC", "check:thermal.winding"),
    "tw_peak_c": ("Winding temperature, end of peak", "degC", "check:thermal.winding_peak"),
    "th_c": ("Housing temperature", "degC", "check:thermal.housing"),
    "td_c": ("Driver temperature", "degC", "check:thermal.driver"),
    "td_peak_c": ("Driver temperature, end of peak", "degC", "check:thermal.driver_peak"),
    "tmount_c": ("Motor mount face temperature", "degC", "check:thermal.mount_face"),
    "i_peak_a": ("Peak current limit", "A", "param:i_peak"),
    "i_cont_a": ("Continuous current limit", "A", "param:i_cont"),
    "print_g": ("Filament", "g", ""),
    "availability_risk": ("Stock risk", "", "check:cost.availability"),
}
PLANT_METRICS = {
    "track_rms_mrad": ("Tracking error, 0.5 Hz sine, PD + gravity feed-forward", "mrad"),
    "track_max_iq_a": ("Largest current while tracking", "A"),
    "track_tw_rise_k": ("Winding temperature rise over the tracking run", "K"),
}
ALIAS = {v[2]: k for k, v in METRICS.items() if v[2]}
LIMIT_REQS = {"torque_peak_nm", "torque_cont_nm", "speed_min_rad_s", "od_max_mm", "length_max_mm", "mass_max_g", "backlash_max_deg", "bom_max_gbp"}
PL_MAP = {"module": "mod", "face_mm": "face", "n_planets": "n", "zs": "zs", "zp": "zp", "pa_deg": "pa", "helix_deg": "hx"}
CY_MAP = {"R_mm": "R", "R": "R", "N": "N", "Rr_mm": "Rr", "Rr": "Rr", "E_mm": "E", "E": "E", "disc_mm": "t", "n_pins": "n_pins"}
MOTOR_KEYS = {"Kt", "R", "L", "p_cont_w"}
DRIVER_KEYS = {"i_peak_a": "i_peak_a", "i_cont_rms_a": "i_cont_rms_a"}
MAX_EVALS = 4000


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _lib_with(lib: Lib, motor: str, motor_ov: dict, driver: str, driver_ov: dict) -> Lib:
    if not motor_ov and not driver_ov:
        return lib
    l2 = copy.copy(lib)
    l2.raw_motors = copy.deepcopy(lib.raw_motors)
    l2.raw_modules = copy.deepcopy(lib.raw_modules)
    for k, v in motor_ov.items():
        l2.raw_motors[motor][k] = v
    for k, v in driver_ov.items():
        l2.raw_modules[driver][k] = v
    return l2


class _Row:
    """One study point: what to change relative to the base design."""
    def __init__(self):
        self.req, self.geom, self.k, self.fixed, self.motor_ov, self.driver_ov = {}, {}, {}, {}, {}, {}
        self.motor = self.g = self.h = None
        self.redesign = False


def _apply(row: _Row, pid: str, val, spec: dict, mode: str | None, lib: Lib):
    kind, _, name = pid.partition(":")
    kk = spec["kind"]
    if kind == "req":
        if name not in JointRequirements.model_fields:
            raise ValueError(f"unknown requirement {name!r}")
        row.req[name] = val
        row.redesign = row.redesign or ((mode or ("redesign" if name in LIMIT_REQS else "fixed")) == "redesign")
        return
    if kind != "param":
        raise ValueError(f"{pid!r}: ids start with req: or param:")
    if name.startswith("reducer."):
        short = name[8:]
        m = PL_MAP if kk == "planetary" else CY_MAP
        if short not in m:
            raise ValueError(f"{pid!r} does not apply to a {kk} reducer. Choose from {sorted(m)}")
        row.geom[m[short]] = float(val)
    elif name == "motor":
        row.motor = str(val)
    elif name == "material.gears":
        row.g = val
    elif name == "material.housing":
        row.h = val
    elif name == "thermal.r_wh_scale":
        row.fixed["thermal.r_wh_scale"] = float(val)
    elif name == "friction.eta":
        row.k["eta_planetary" if kk == "planetary" else "eta_cycloidal"] = float(val)
    elif name == "friction.coulomb_nm":
        row.k["tc_planetary_nm" if kk == "planetary" else "tc_cycloidal_nm"] = float(val)
    elif name.startswith("motor.") and name[6:] in MOTOR_KEYS:
        row.motor_ov[name[6:]] = float(val)
    elif name.startswith("driver.") and name[7:] in DRIVER_KEYS:
        row.driver_ov[DRIVER_KEYS[name[7:]]] = float(val)
    elif name == "thermal.h_conv_w_m2k":
        row.k["h_conv_w_m2k"] = float(val)
    else:
        raise ValueError(f"cannot sweep {pid!r} through the fast path; supported: reducer geometry, motor, materials, thermal.r_wh_scale, "
                         f"friction.eta, friction.coulomb_nm, motor.Kt|R|L|p_cont_w, driver.i_peak_a|i_cont_rms_a, req:*")


def _mat_index(lib: Lib, name_or_idx, default):
    if name_or_idx is None:
        return default
    if isinstance(name_or_idx, (int, np.integer)):
        return int(name_or_idx)
    return lib.mat_ids.index(name_or_idx)


def evaluate_rows(spec: dict, req: JointRequirements, rows: list[_Row], lib: Lib | None = None, fixed: dict | None = None,
                  best: dict | None = None, redesign_budget_s: float = 90.0) -> list[dict]:
    """Metrics for every row. Rows with the same constants are batched into one vectorised call."""
    lib = lib or Lib.load()
    fixed = {k: v for k, v in (fixed or {}).items() if k not in ("motor", "driver")}      # the design is explicit; only constants carry over
    out: list[dict | None] = [None] * len(rows)
    groups: dict = {}
    t0 = time.time()
    for j, r in enumerate(rows):
        if r.redesign:
            if time.time() - t0 > redesign_budget_s:
                out[j] = {"error": "time budget used up before this redesign"}
                continue
            try:
                rq = req.model_copy(update=r.req)
                f = {**fixed, **r.fixed}
                if r.motor:
                    f["motor"] = r.motor
                if r.g is not None:
                    f["material.gears"] = r.g
                if r.h is not None:
                    f["material.housing"] = r.h
                with k_override(**r.k):
                    res = search(rq, _lib_with(lib, spec["motor"], r.motor_ov, spec["driver"], r.driver_ov), f, n_top=3, n_pareto=0)
                if res.best is None:
                    out[j] = {"error": "no design passes the geometry rules"}
                    continue
                m = dict(res.best["metrics"]); m["feasible"] = float(res.feasible); m["score"] = res.best["score"]
                m["family"] = res.best["family"]; m["motor"] = res.best["motor"]; m["ratio"] = res.best["ratio"]
                out[j] = m
            except Exception as e:                       # a study row must not take the study down
                out[j] = {"error": f"{type(e).__name__}: {e}"[:200]}
            continue
        key = json.dumps([r.req, r.k, r.fixed, r.motor_ov, r.driver_ov], sort_keys=True, default=str)
        groups.setdefault(key, []).append(j)
    for key, js in groups.items():
        r0 = rows[js[0]]
        try:
            rq = req.model_copy(update=r0.req)
            with k_override(**r0.k):
                lib2 = _lib_with(lib, spec["motor"], r0.motor_ov, spec["driver"], r0.driver_ov)
                f = {**fixed, **r0.fixed}
                batch = []
                for j in js:
                    r = rows[j]
                    d = {"param." + k: v for k, v in r.geom.items()}
                    if r.motor:
                        d["motor"] = r.motor
                    if r.g is not None:
                        d["g"] = _mat_index(lib2, r.g, spec["g"])
                    if r.h is not None:
                        d["h"] = _mat_index(lib2, r.h, spec["h"])
                    batch.append(d)
                res = ev.evaluate_design(spec, rq, batch, fixed=f, lib=lib2)
            for j, m in zip(js, res):
                m = dict(m); m["feasible"] = float(m.pop("ok")); out[j] = m
        except Exception as e:
            for j in js:
                out[j] = {"error": f"{type(e).__name__}: {e}"[:200]}
    return out


def _values(p: dict) -> list:
    if "values" in p and p["values"] is not None:
        return list(p["values"])
    if "range" in p:
        lo, hi, n = p["range"]
        return [float(x) for x in np.linspace(lo, hi, int(n))]
    raise ValueError(f"{p.get('id')}: give values=[...] or range=[lo, hi, n]")


def _context(intent: DesignIntent, base: dict | None, lib: Lib | None, log):
    """(lib, fixed, spec) of the design the study varies. Without `base` the best design for the intent is searched first."""
    from .stages.size import fixed_from_intent, FIXABLE
    lib = lib or Lib.load()
    fixed = {k: v for k, v in fixed_from_intent(intent).items() if k in FIXABLE}
    if base is None:
        res = search(intent.requirements, lib, fixed, n_top=5, n_pareto=0, log=log)
        if res.best is None:
            raise ValueError("no design to vary: " + (res.deaths[0]["reason"] if res.deaths else "nothing passes the geometry rules"))
        base = res.best
    return lib, fixed, (base["spec"] if "spec" in base else base), base


def run_study(intent: DesignIntent, params: list[dict], metrics: list[str], question: str = "", *, entity: str = "", title: str = "",
              study_id: str | None = None, out_dir: str | Path | None = None, base: dict | None = None, design: str = "", variant: str = "",
              lib: Lib | None = None, log=lambda m: None, max_evals: int = MAX_EVALS) -> dict:
    """Sweep the grid of `params` through the fast path. `base` is a candidate dict from the search (or its `spec`); default is the best design."""
    t0 = time.time()
    if not params or len(params) > 3:
        raise ValueError("give 1 to 3 swept parameters")
    lib, fixed, spec, base_c = _context(intent, base, lib, log)
    axes = [(p["id"], _values(p), p.get("mode")) for p in params]
    n = int(np.prod([len(v) for _, v, _ in axes]))
    if n > max_evals:
        raise ValueError(f"{n} combinations is too many (limit {max_evals})")
    want = [ALIAS.get(m, m[7:] if m.startswith("metric:") else m) for m in metrics]
    unknown = [m for m in want if m not in METRICS and m not in PLANT_METRICS and m not in ("feasible", "score")]
    if unknown:
        raise ValueError(f"unknown outputs {unknown}. Metrics: {sorted(METRICS) + ['feasible', 'score'] + sorted(PLANT_METRICS)}; or a check id such as check:size.torque_peak")
    rows, combos = [], []
    for combo in itertools.product(*[v for _, v, _ in axes]):
        r = _Row()
        for (pid, _, mode), val in zip(axes, combo):
            _apply(r, pid, val, spec, mode, lib)
        rows.append(r); combos.append(combo)
    results = evaluate_rows(spec, intent.requirements, rows, lib, fixed)
    plant_want = [m for m in want if m in PLANT_METRICS]
    plant_note = ""
    if plant_want:
        plant_note = _add_plant_metrics(spec, intent.requirements, rows, results, plant_want, lib, fixed)
    out_rows = []
    for combo, res in zip(combos, results):
        row = {pid: val for (pid, _, _), val in zip(axes, combo)}
        if "error" in res and not any(k in res for k in want):
            row["error"] = res["error"]
        for m, orig in zip(want, metrics):
            v = res.get(m)
            row[orig] = (round(float(v), 5) if isinstance(v, (int, float, np.floating)) else v)
        out_rows.append(row)
    columns = [{"key": pid, "label": pid.split(":", 1)[1], "unit": ""} for pid, _, _ in axes]
    for m, orig in zip(want, metrics):
        lab, unit = (METRICS[m][:2] if m in METRICS else PLANT_METRICS[m] if m in PLANT_METRICS else (m, ""))
        columns.append({"key": orig, "label": lab, "unit": unit})
    sid = study_id or "s" + os.urandom(4).hex()
    note = "Same design, one value changed at a time" if not any(r.redesign for r in rows) else "Rows with a requirement limit re-run the whole search: each is the best joint for that value"
    ok_rows = [i for i, r in enumerate(results) if "error" not in r]
    best_i = None
    first_out = want[0] if want else None
    if first_out and ok_rows and all(isinstance(results[i].get(first_out), (int, float)) for i in ok_rows):
        feas = [i for i in ok_rows if results[i].get("feasible", 1.0) > 0.5] or []
        pool = feas
        if pool:
            sense = "max" if first_out in ("torque_peak_nm", "torque_cont_nm", "speed_rad_s", "efficiency", "feasible") else "min"
            best_i = (max if sense == "max" else min)(pool, key=lambda i: results[i][first_out])
            note += f"; best row = {sense} of {first_out} among rows whose design still meets every requirement"
        else:
            note += "; no row meets every requirement, so no best row is named"
    if plant_note:
        note += ". " + plant_note
    err = [r for r in results if "error" in r and not any(k in r for k in want)]
    if err:
        note += f". {len(err)} row(s) could not be evaluated: {err[0]['error']}"
    study = {"id": sid, "design": design or intent.name, "variant": variant, "created": _now(), "by": "knuckle",
             "title": title or (question[:80] or "Study"), "question": question, "entity": entity,
             "params": [{"id": pid, "values": v} for pid, v, _ in axes], "columns": columns, "rows": out_rows, "best": best_i, "note": note,
             "seconds": round(time.time() - t0, 3), "evaluated": len(out_rows), "total": n,
             "plot": {"kind": "line" if len(axes) == 1 and all(isinstance(x, (int, float)) for x in axes[0][1]) else "bar",
                      "x": axes[0][0], "y": list(metrics)},
             "caveat": "Fast path: closed-form sizing model" + (" and the Rust plant" if plant_want and not plant_note else "") +
                       ". Friction, efficiency and heat paths are estimates; only a full build checks geometry and the printed parts."}
    if out_dir:
        p = Path(out_dir); p.mkdir(parents=True, exist_ok=True)
        (p / f"{sid}.json").write_text(json.dumps(study, indent=1))
    return study


# ====================================================================== plant metrics (Rust core through knuckle/recipes/joint/sim.py)
def plant_params(c: dict, req: JointRequirements, lib: Lib) -> dict:
    """Plant parameter dict for knuckle.recipes.joint.sim from a described candidate, on top of fixtures/plant.json defaults."""
    from .sim import load_plant
    base = load_plant(Path(__file__).resolve().parents[3] / "fixtures" / "plant.json")
    d = c["_detail"]
    mot = lib.raw_motors[c["motor"]]
    al = req.arm_length_m
    arm_m = 0.3 * al
    mat_h = lib.raw_materials[c["material_housing"]]
    base.update(v_bus=req.bus_v, i_peak=c["metrics"]["i_peak_a"], i_cont=c["metrics"]["i_cont_a"], R=mot["R"], L=mot["L"], Kt=mot["Kt"],
                pole_pairs=float(mot["pole_pairs"]), J_rotor=mot["J_rotor"], ratio=c["ratio"], eta=float(d["T"]["eta"]), tc_out=float(d["T"]["tc"]),
                ts_out=1.33 * float(d["T"]["tc"]), backlash=float(np.radians(c["metrics"]["backlash_deg"])), k_out=float(d["T"]["stiff"]),
                arm_m=arm_m, arm_l=al, arm_J=arm_m * al * al / 3.0, payload_m=req.payload_kg, T_amb=req.ambient_c,
                C_w=float(d["M"]["C_w"]), R_wh=float(d["M"]["R_wh"]), R_ha=float(d["M"]["R_ha"]), T_h_max=float(mat_h["t_max_c"]))
    return base


def _add_plant_metrics(spec, req, rows, results, want, lib, fixed) -> str:
    """Fills results[j][metric] for the wanted plant metrics. Returns a note when the plant is not available."""
    try:
        from . import sim
        sim.lib()
    except Exception as e:                               # core missing or not built
        return f"plant metrics unavailable: {type(e).__name__}: {str(e)[:120]}"
    for j, r in enumerate(rows):
        if "error" in results[j]:
            continue
        try:
            rq = req.model_copy(update=r.req)
            env = Env.make(rq, lib, {**fixed, **r.fixed})
            P = {k: np.array([v]) for k, v in spec["params"].items()}
            P.update({k: np.array([v]) for k, v in r.geom.items()})
            motor = r.motor or spec["motor"]
            with k_override(**r.k):
                lib2 = _lib_with(lib, spec["motor"], r.motor_ov, spec["driver"], r.driver_ov)
                env = Env.make(rq, lib2, {**fixed, **r.fixed})
                c = ev.describe_rows(env, spec["kind"], P, np.array([env.motor_ids.index(motor)]), np.array([env.driver_ids.index(spec["driver"])]),
                                     np.array([_mat_index(lib2, r.g, spec["g"])]), np.array([_mat_index(lib2, r.h, spec["h"])]), detail=True)[0]
            results[j].update(track_metrics(plant_params(c, rq, lib2)))
        except Exception as e:
            results[j]["error_plant"] = f"{type(e).__name__}: {str(e)[:100]}"
    return ""


def track_metrics(plant: dict, amp_rad: float = 0.5, hz: float = 0.5, seconds: float = 4.0, bandwidth_hz: float = 6.0, zeta: float = 0.9) -> dict:
    """Closed loop on the Rust plant: PD with gravity feed-forward follows a sine about horizontal. Returns track_* metrics."""
    from . import sim
    s = sim.Sim(plant)
    p = s.params
    N, eta, Kt = p["ratio"], p["eta"], p["Kt"]
    Jout = p["J_out"] + p["arm_J"] + p["payload_m"] * p["arm_l"] ** 2 + p["J_rotor"] * N * N
    wn = 2 * np.pi * bandwidth_hz
    kp, kd = Jout * wn * wn, 2 * zeta * Jout * wn
    dt = p["dt_ctrl"]
    n = int(seconds / dt)
    q0 = np.pi / 2
    w = 2 * np.pi * hz
    gfac = p["g"] * (p["arm_m"] * p["arm_l"] / 2 + p["payload_m"] * p["arm_l"])
    t = np.arange(n) * dt
    qref = q0 + amp_rad * np.sin(w * t)
    wref = amp_rad * w * np.cos(w * t)
    aref = -amp_rad * w * w * np.sin(w * t)
    imax = p["i_peak"]
    k = {"i": 0}

    def ctrl(st):
        i = min(k["i"], n - 1); k["i"] += 1
        q, wd = st[13], st[14]
        tau = Jout * aref[i] + kp * (qref[i] - q) + kd * (wref[i] - wd) + gfac * np.sin(q)    # angle 0 = hanging down: gravity ~ sin(q)
        return float(np.clip(tau / (N * eta * Kt), -imax, imax))

    import ctypes
    cb = sim.CTRL(lambda _u, st: ctrl(st))           # own callback: Sim.run_ctrl's wrapper rebinds `ctrl` inside its own closure
    s.reset(q=q0, seed=0)
    out = s.run_ctrl(ctypes.cast(cb, ctypes.c_void_p), n)
    err = out["q"][n // 4:] - qref[n // 4:]
    return dict(track_rms_mrad=float(1000 * np.sqrt(np.mean(err**2))), track_max_iq_a=float(np.abs(out["iq"][n // 4:]).max()),
                track_tw_rise_k=float(out["Tw"][-1] - out["Tw"][0]))


# ====================================================================== sensitivity (knock-on view)
INPUTS_REQ = ["torque_peak_nm", "torque_peak_s", "torque_cont_nm", "speed_min_rad_s", "bus_v", "od_max_mm", "length_max_mm", "mass_max_g",
              "backlash_max_deg", "bom_max_gbp", "ambient_c", "arm_length_m", "payload_kg"]
REQ_TITLE = ev.REQ_TITLES
REQ_UNIT = ev.REQ_UNITS


def sensitivity(spec: dict, req: JointRequirements, lib: Lib | None = None, fixed: dict | None = None, best: dict | None = None,
                delta_pct: float = 10.0, metrics: list[str] | None = None) -> dict:
    """One-at-a-time central differences of every metric for every input the design depends on.
    Elasticity = (dy/y) / (dx/x). A zero elasticity means the metric does not depend on that input; 'feasible' flips are listed apart."""
    t0 = time.time()
    lib = lib or Lib.load()
    delta = delta_pct / 100.0
    kk = spec["kind"]
    metrics = metrics or [m for m in METRICS if m not in ("print_g",)] + ["print_g"]
    base_row = _Row()
    inputs = []
    # --- inputs
    for name in INPUTS_REQ:
        v = float(getattr(req, name))
        if v == 0:
            continue
        inputs.append(dict(id=f"req:{name}", title=REQ_TITLE[name], unit=REQ_UNIT[name], base=v, kind="req", apply=lambda r, x, n=name: r.req.__setitem__(n, x),
                           fixed_design=True))
    geom = {"planetary": [("module", "Gear module", "mm"), ("face_mm", "Gear face width", "mm")],
            "cycloidal": [("R_mm", "Ring lobe circle radius", "mm"), ("E", "Eccentricity", "mm"), ("Rr_mm", "Ring lobe radius", "mm"),
                          ("disc_mm", "Disc thickness", "mm")]}[kk]
    pm = PL_MAP if kk == "planetary" else CY_MAP
    for short, title, unit in geom:
        key = pm[short]
        inputs.append(dict(id=f"param:reducer.{short}", title=title, unit=unit, base=float(spec["params"][key]), kind="geom",
                           apply=lambda r, x, key=key: r.geom.__setitem__(key, x)))
    eta_k, tc_k = ("eta_planetary", "tc_planetary_nm") if kk == "planetary" else ("eta_cycloidal", "tc_cycloidal_nm")
    inputs += [
        dict(id="param:friction.eta", title="Gearbox efficiency", unit="", base=float(getattr(K, eta_k)), kind="k", apply=lambda r, x: r.k.__setitem__(eta_k, min(x, 0.999))),
        dict(id="param:friction.coulomb_nm", title="Gearbox sticking friction", unit="Nm", base=float(getattr(K, tc_k)), kind="k", apply=lambda r, x: r.k.__setitem__(tc_k, x)),
        dict(id="param:thermal.r_winding_housing", title="Heat path winding to housing", unit="K/W", base=1.0, kind="fixed", scale=True,
             apply=lambda r, x: r.fixed.__setitem__("thermal.r_wh_scale", x)),
        dict(id="param:thermal.r_housing_ambient", title="Heat path housing to room", unit="K/W", base=float(K.h_conv_w_m2k), kind="k", inverse=True,
             apply=lambda r, x: r.k.__setitem__("h_conv_w_m2k", x)),
    ]
    mot = lib.raw_motors[spec["motor"]]
    for k, title, unit in (("Kt", "Motor torque per ampere", "Nm/A"), ("R", "Motor winding resistance", "ohm"), ("p_cont_w", "Heat the motor may shed in still air", "W")):
        inputs.append(dict(id=f"param:motor.{k}", title=title, unit=unit, base=float(mot[k]), kind="lib", apply=lambda r, x, k=k: r.motor_ov.__setitem__(k, x)))
    drv = lib.raw_modules[spec["driver"]]
    inputs.append(dict(id="param:driver.i_peak_a", title="Driver short-burst current", unit="A", base=float(drv["i_peak_a"]), kind="lib",
                       apply=lambda r, x: r.driver_ov.__setitem__("i_peak_a", x)))
    inputs.append(dict(id="param:driver.i_cont_rms_a", title="Driver continuous current (rms)", unit="A", base=float(drv["i_cont_rms_a"]), kind="lib",
                       apply=lambda r, x: r.driver_ov.__setitem__("i_cont_rms_a", x)))
    # --- rows: base, then minus and plus for every input
    rows = [base_row]
    for it in inputs:
        for sign in (-1, +1):
            r = _Row()
            x = it["base"] * (1 + sign * delta)
            it["apply"](r, x)
            rows.append(r)
    res = evaluate_rows(spec, req, rows, lib, fixed)
    if "error" in res[0]:
        raise ValueError("the base design does not evaluate: " + res[0]["error"])
    base = res[0]
    mats = []
    for i, it in enumerate(inputs):
        lo, hi = res[1 + 2 * i], res[2 + 2 * i]
        el, up, dn = [], [], []
        for m in metrics:
            y0, a, b = base.get(m), lo.get(m), hi.get(m)
            ok = all(isinstance(v, (int, float)) for v in (y0, a, b)) and "error" not in lo and "error" not in hi
            if ok and abs(y0) > 1e-12:
                e = (b - a) / (2 * delta * abs(y0))
                if it.get("inverse"):
                    e = -e                       # the input is a conductance; the entity is the resistance
                el.append(round(float(e), 4))
            else:
                el.append(0.0 if ok else None)
            up.append(None if not ok else round(float(b), 5)); dn.append(None if not ok else round(float(a), 5))
        flips = {"feasible_minus": lo.get("feasible"), "feasible_plus": hi.get("feasible")}
        mats.append(dict(el=el, minus=dn, plus=up, **flips))
    cols = []
    for m in metrics:
        lab, unit, ent = METRICS[m]
        cols.append(dict(key=m, title=lab, unit=unit, entity=ent, base=round(float(base[m]), 5) if isinstance(base.get(m), (int, float)) else None))
    out = dict(
        method=(f"One at a time, central difference at +-{delta_pct:g}% of each input, through the closed-form sizing model with the design held fixed. "
                "elasticity = (dy/y)/(dx/x): +1 means a 1% rise of the input raises the metric by 1%. Gear stress and thermal limits are inside the capability metrics."),
        delta_pct=delta_pct, design=dict(family=kk, motor=spec["motor"], params=spec["params"]),
        inputs=[dict(id=it["id"], title=it["title"], unit=it["unit"], base=it["base"]) for it in inputs], metrics=cols,
        elasticity=[m["el"] for m in mats], minus=[m["minus"] for m in mats], plus=[m["plus"] for m in mats],
        feasible_flips=[dict(input=it["id"], minus=m["feasible_minus"], plus=m["feasible_plus"]) for it, m in zip(inputs, mats)
                        if (m["feasible_minus"] is not None and m["feasible_plus"] is not None and base.get("feasible") is not None
                            and (m["feasible_minus"] != base["feasible"] or m["feasible_plus"] != base["feasible"]))],
        base_feasible=base.get("feasible"), seconds=round(time.time() - t0, 3))
    # strongest links, ready for the knock-on view
    links = []
    for i, it in enumerate(inputs):
        for j, m in enumerate(metrics):
            e = out["elasticity"][i][j]
            if e is not None and abs(e) >= 0.05:
                links.append(dict(input=it["id"], metric=m, entity=METRICS[m][2], elasticity=e))
    out["links"] = sorted(links, key=lambda l: -abs(l["elasticity"]))[:80]
    return out
