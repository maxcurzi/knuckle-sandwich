"""Properties of real fluids and of moist air, and the corner points of vapour cycles, with CoolProp."""
from __future__ import annotations

import difflib
import functools
import math
from pathlib import Path

from . import Case, Tool, ToolProblem, package_version

ATM = 1.01325                                                                                # bar
WORDS = {"steam": "Water", "co2": "CarbonDioxide", "carbon dioxide": "CarbonDioxide", "r744": "CarbonDioxide", "propane": "n-Propane", "r290": "n-Propane", "butane": "n-Butane", "r600": "n-Butane",
         "isobutane": "IsoButane", "r600a": "IsoButane", "pentane": "n-Pentane", "hexane": "n-Hexane", "heptane": "n-Heptane", "octane": "n-Octane", "dodecane": "n-Dodecane", "nh3": "Ammonia",
         "r717": "Ammonia", "n2": "Nitrogen", "o2": "Oxygen", "h2": "Hydrogen", "he": "Helium", "ar": "Argon", "sf6": "SulfurHexafluoride", "r1234ze": "R1234ze(E)", "alcohol": "Ethanol"}
MIXES = {"ethylene glycol": "MEG", "propylene glycol": "MPG", "glycerol": "MGL", "ethanol": "MEA", "methanol": "MMA", "salt": "MNA", "calcium chloride": "MCA", "potassium formate": "MKF",
         "potassium acetate": "MKA", "lithium bromide": "LiBr"}                               # in water, by mass
OILS = {"therminol 66": "T66", "dowtherm q": "DowQ", "dowtherm j": "DowJ", "syltherm 800": "S800"}
_STATES: dict = {}


def _cp():
    import CoolProp.CoolProp as CP
    return CP


@functools.lru_cache(1)
def _names() -> dict[str, str]:
    """Every name CoolProp answers to, in lower case."""
    CP, out = _cp(), {}
    for n in CP.get_global_param_string("fluids_list").split(","):
        for x in (*CP.get_fluid_param_string(n, "aliases").split(","), n):
            out[x.strip().lower()] = n
    return out | WORDS


def _state(name: str, pct: float | None = None):
    """(CoolProp state, True if it is a liquid mix without vapour)"""
    key = (name, pct)
    if key in _STATES:
        return _STATES[key]
    CP, low = _cp(), str(name).strip().lower()
    if pct is not None:
        if low not in MIXES:
            raise ToolProblem(f"pct is for a mix with water, and '{name}' is not one of them: {', '.join(MIXES)}")
        a = CP.AbstractState("INCOMP", MIXES[low])
        top = CP.PropsSI("fraction_max", f"INCOMP::{MIXES[low]}[0.1]")
        if not 0 < pct / 100 <= top:
            raise ToolProblem(f"{name} in water is known from above 0 to {top * 100:.0f} % by mass, got {pct}")
        a.set_mass_fractions([pct / 100])
        out = (a, True)
    elif low in OILS:
        out = (CP.AbstractState("INCOMP", OILS[low]), True)
    else:
        try:
            out = (CP.AbstractState("HEOS", _names().get(low, str(name).strip())), False)
        except ValueError:
            if low in MIXES:
                raise ToolProblem(f"'{name}' is known as a mix with water: say how much of it with pct=30 (percent by mass)") from None
            near = difflib.get_close_matches(low, [*_names(), *OILS, *MIXES], 5, 0.5)
            raise ToolProblem(f"there is no fluid '{name}'. Close to it: {', '.join(near) or 'nothing'}. It knows for example water, air, nitrogen, co2, ammonia, propane, r134a, r32, r600a, ethanol, "
                              f"and mixes with water: {', '.join(MIXES)} with pct=") from None
    _STATES[key] = out
    return out


def _number(key, v) -> float:
    try:
        v = float(v)
    except (TypeError, ValueError):
        raise ToolProblem(f"{key} has to be a number, got {v!r}") from None
    if not math.isfinite(v):
        raise ToolProblem(f"{key} has to be a number, got {v}")
    return v


def _get(f, scale: float = 1.0) -> float | None:
    try:
        v = f() * scale
        return v if math.isfinite(v) else None
    except (ValueError, RuntimeError):
        return None


def properties(name: str, temp_c: float | None = None, pressure_bar: float | None = None, pct: float | None = None, **more) -> dict:
    """The state of a fluid as a dict, for the other tools of this folder. `more`: quality, h_kj_kg, s_kj_kgk, density_kg_m3."""
    CP = _cp()
    a, mix = _state(name, pct)
    si = {"temp_c": (CP.iT, 1, 273.15), "pressure_bar": (CP.iP, 1e5, 0), "quality": (CP.iQ, 1, 0), "h_kj_kg": (CP.iHmass, 1e3, 0), "s_kj_kgk": (CP.iSmass, 1e3, 0), "density_kg_m3": (CP.iDmass, 1, 0)}
    given = {k: _number(k, v) for k, v in dict(temp_c=temp_c, pressure_bar=pressure_bar, **more).items() if v is not None}
    if len(given) == 1 and "pressure_bar" not in given:
        given["pressure_bar"] = ATM
    if len(given) != 2:
        raise ToolProblem(f"a state is fixed by two of {', '.join(si)}, got {', '.join(given) or 'none'}. One alone is taken at {ATM} bar")
    if "quality" in given and not 0 <= given["quality"] <= 1:
        raise ToolProblem(f"quality is the share of vapour by mass, from 0 to 1, got {given['quality']}")
    if given.get("pressure_bar", 1) <= 0:
        raise ToolProblem(f"pressure_bar is absolute and has to be above 0, got {given['pressure_bar']}")
    if given.get("temp_c", 0) <= -273.15:
        raise ToolProblem(f"temp_c = {given['temp_c']} is below absolute zero")
    if mix and set(given) & {"quality", "s_kj_kgk"}:
        raise ToolProblem(f"'{name}' is known as a liquid only: give temp_c, and pressure_bar if it matters")
    if mix and pct is not None and given.get("temp_c") is not None:
        freeze = CP.PropsSI("T_freeze", "T", 300, "P", 1e5, f"INCOMP::{MIXES[name.strip().lower()]}[{pct / 100}]") - 273.15
        if given["temp_c"] < freeze:
            raise ToolProblem(f"{pct:g} % {name} in water freezes at {freeze:.1f} °C, and temp_c is {given['temp_c']:g}")
    (k1, v1), (k2, v2) = given.items()
    q = lambda k, v: (si[k][0], v * si[k][1] + si[k][2])
    warn = []
    try:
        a.update(*CP.generate_update_pair(*q(k1, v1), *q(k2, v2)))
    except ValueError as e:
        raise ToolProblem(f"no state of {name} at {k1} = {v1:g} and {k2} = {v2:g}: {_reach(a, mix)}. CoolProp says: {str(e)[:160]}") from None
    T, p = a.T(), a.p()
    out = dict(temp_c=T - 273.15, pressure_bar=p / 1e5)
    if mix:
        out["phase"] = "liquid"
        if pct is not None:
            out["freezes_at_c"] = CP.PropsSI("T_freeze", "T", 300, "P", 1e5, f"INCOMP::{MIXES[name.strip().lower()]}[{pct / 100}]") - 273.15
    else:
        ph = a.phase()
        out["phase"] = {CP.iphase_liquid: "liquid", CP.iphase_supercritical_liquid: "liquid", CP.iphase_gas: "gas", CP.iphase_supercritical_gas: "gas", CP.iphase_twophase: "two-phase",
                        CP.iphase_supercritical: "supercritical"}.get(ph, "critical point")
        out["quality"] = a.Q() if ph == CP.iphase_twophase else None
        if out["quality"] in (0, 1):
            out["phase"] = "gas" if out["quality"] else "liquid"
        pc, tc, _, _ = _boil(a, name)
        if abs(T / tc - 1) < 0.003 and abs(p / pc - 1) < 0.02:
            warn.append("right at the critical point, where cp, conductivity and expansion shoot up: do not design with these numbers")
    two = out["phase"] == "two-phase"
    rho = a.rhomass()
    out |= dict(density_kg_m3=rho, h_kj_kg=a.hmass() / 1e3, s_kj_kgk=a.smass() / 1e3)
    if two:
        out |= dict.fromkeys(("viscosity_pa_s", "kinematic_m2_s", "conductivity_w_mk", "cp_j_kgk", "cv_j_kgk", "prandtl", "sound_m_s", "expansion_1_k"))
        warn.append("a mix of liquid and vapour: viscosity, conductivity and cp belong to each phase by itself, ask with quality=0 and quality=1")
    else:
        mu, k, cp = _get(a.viscosity), _get(a.conductivity), _get(a.cpmass)
        if mu is None or k is None:
            warn.append(f"CoolProp has no {' and no '.join(w for w, x in (('viscosity', mu), ('conductivity', k)) if x is None)} for {name} here")
        out |= dict(viscosity_pa_s=mu, kinematic_m2_s=mu / rho if mu else None, conductivity_w_mk=k, cp_j_kgk=cp, cv_j_kgk=_get(a.cvmass), prandtl=mu * cp / k if mu and k and cp else None,
                    sound_m_s=None if mix else _get(a.speed_sound), expansion_1_k=None if mix else _get(a.isobaric_expansion_coefficient))
    if not mix:
        boils = lat = sat = tension = None
        b = _boil(a, name)
        if b[2] <= p < b[0]:
            s, _ = _state(name, None)
            boils = _get(lambda: (s.update(CP.PQ_INPUTS, p, 0), s.T() - 273.15)[1])
            hl = _get(s.hmass)
            hv = _get(lambda: (s.update(CP.PQ_INPUTS, p, 1), s.hmass())[1])
            lat = (hv - hl) / 1e3 if hl is not None and hv is not None else None
        if b[3] <= T < b[1]:
            s, _ = _state(name, None)
            sat = _get(lambda: (s.update(CP.QT_INPUTS, 0, T), s.p() / 1e5)[1])
            tension = _get(s.surface_tension)
        out |= dict(boils_at_c=boils, boils_at_bar=sat, latent_kj_kg=lat, surface_tension_n_m=tension)
        if boils is not None and out["phase"] in ("liquid", "gas") and abs(T - 273.15 - boils) < 0.1 and "quality" not in given:
            warn.append(f"within 0.1 K of boiling at this pressure ({boils:.2f} °C), so liquid and vapour are both close: give quality=0 or quality=1 to say which one you mean")
    lo, hi = a.Tmin(), a.Tmax()
    if not lo - 0.01 <= T <= hi + 0.01 or (not mix and p > a.pmax() * 1.0001):
        warn.append(f"outside the range the equation was made for: {_reach(a, mix)}")
    return dict(**out, warnings=warn)


_CRIT: dict = {}


def _boil(a, name) -> tuple:
    if name not in _CRIT:
        CP = _cp()
        n = a.name()
        _CRIT[name] = tuple(CP.PropsSI(k, n) for k in ("pcrit", "Tcrit", "ptriple", "Ttriple"))
    return _CRIT[name]


def _reach(a, mix) -> str:
    return f"it is known from {a.Tmin() - 273.15:.0f} to {a.Tmax() - 273.15:.0f} °C" + ("" if mix else f" and up to {a.pmax() / 1e5:.0f} bar")


def moist_air(temp_c: float, pressure_bar: float = ATM, **wet) -> dict:
    CP = _cp()
    how = {"rh_pct": ("R", 0.01, 0), "dew_c": ("D", 1, 273.15), "wet_bulb_c": ("B", 1, 273.15), "humidity_g_kg": ("W", 1e-3, 0)}
    wet = {k: float(v) for k, v in wet.items() if v is not None}
    if len(wet) != 1 or temp_c is None:
        raise ToolProblem(f"moist air needs temp_c and exactly one of {', '.join(how)}, got {', '.join(wet) or 'none'}")
    (k, v), = wet.items()
    if k == "rh_pct" and not 0 <= v <= 100:
        raise ToolProblem(f"rh_pct goes from 0 to 100, got {v}")
    if k in ("dew_c", "wet_bulb_c") and v > temp_c + 1e-9:
        raise ToolProblem(f"{k} = {v} cannot be above the air temperature of {temp_c} °C")
    n, m, o = how[k]
    T, p = temp_c + 273.15, pressure_bar * 1e5
    ask = lambda x: CP.HAPropsSI(x, "T", T, "P", p, n, v * m + o)
    try:
        W = ask("W")
        r = dict(temp_c=temp_c, pressure_bar=pressure_bar, phase="gas", rh_pct=ask("R") * 100, humidity_g_kg=W * 1e3, dew_c=ask("D") - 273.15 if W > 1e-9 else None, wet_bulb_c=ask("B") - 273.15,
                 density_kg_m3=(1 + W) / ask("V"), h_kj_kg=ask("H") / 1e3, s_kj_kgk=ask("S") / 1e3, cp_j_kgk=ask("cp_ha"), viscosity_pa_s=ask("M"), conductivity_w_mk=ask("K"), vapour_pa=ask("P_w"))
    except ValueError as e:
        raise ToolProblem(f"no moist air at {temp_c} °C, {pressure_bar} bar and {k} = {v}: {str(e)[:200]}") from None
    if not all(x is None or isinstance(x, str) or math.isfinite(x) for x in r.values()):
        raise ToolProblem(f"no moist air at {temp_c} °C, {pressure_bar} bar and {k} = {v}. At this temperature it may not be able to hold that much water")
    r |= dict(kinematic_m2_s=r["viscosity_pa_s"] / r["density_kg_m3"], prandtl=r["viscosity_pa_s"] * r["cp_j_kgk"] / r["conductivity_w_mk"])
    return dict(**r, warnings=["more water than the air can hold: some of it is fog"] if r["rh_pct"] > 100.01 else [])


def _point(name, where, **k) -> dict:
    s = properties(name, **k)
    return dict(where=where, **{x: s[x] for x in ("temp_c", "pressure_bar", "h_kj_kg", "s_kj_kgk", "density_kg_m3", "quality", "phase")})


def cooling(name: str, c: dict) -> dict:
    """Refrigerator, air conditioner or heat pump with one compressor."""
    known = {"kind", "evaporate_c", "condense_c", "superheat_k", "subcool_k", "compressor", "cooling_w", "heating_w", "flow_g_s", "high_bar", "cooler_out_c"}
    _known(c, known)
    eta = _share(c, "compressor", 0.7)
    te, sup = _need(c, "evaporate_c"), float(c.get("superheat_k", 5))
    crit = _cp().PropsSI("Tcrit", _state(name)[0].name()) - 273.15
    if te >= crit:
        raise ToolProblem(f"{name} has no boiling point above {crit:.1f} °C, so it cannot evaporate at {te} °C")
    suck = _point(name, "into the compressor", **({"pressure_bar": properties(name, temp_c=te, quality=1)["pressure_bar"], "temp_c": te + sup} if sup > 0 else {"temp_c": te, "quality": 1}))
    if c.get("high_bar"):
        hi = float(c["high_bar"])
        out = _point(name, "out of the gas cooler", pressure_bar=hi, temp_c=_need(c, "cooler_out_c"))
    else:
        tc, sub = _need(c, "condense_c"), float(c.get("subcool_k", 0))
        if tc >= crit:
            raise ToolProblem(f"{name} does not condense above {crit:.1f} °C. For a cycle above that give high_bar and cooler_out_c instead of condense_c")
        hi = properties(name, temp_c=tc, quality=0)["pressure_bar"]
        out = _point(name, "out of the condenser", **({"pressure_bar": hi, "temp_c": tc - sub} if sub > 0 else {"temp_c": tc, "quality": 0}))
    lo = suck["pressure_bar"]
    if hi <= lo:
        raise ToolProblem(f"the high side ({hi:.3g} bar) has to be above the low side ({lo:.3g} bar)")
    ideal = properties(name, pressure_bar=hi, s_kj_kgk=suck["s_kj_kgk"])
    h2 = suck["h_kj_kg"] + (ideal["h_kj_kg"] - suck["h_kj_kg"]) / eta
    press = _point(name, "out of the compressor", pressure_bar=hi, h_kj_kg=h2)
    valve = _point(name, "after the valve", pressure_bar=lo, h_kj_kg=out["h_kj_kg"])
    work, cool, heat = h2 - suck["h_kj_kg"], suck["h_kj_kg"] - out["h_kj_kg"], h2 - out["h_kj_kg"]
    if cool <= 0:
        raise ToolProblem("this cycle does not cool: the fluid leaves the hot side with as much heat as it has at the compressor")
    m = _flow(c, dict(cooling_w=cool, heating_w=heat))
    warn = []
    if press["temp_c"] > 120:
        warn.append(f"{press['temp_c']:.0f} °C out of the compressor: many oils and seals do not last above about 120 °C")
    if hi / lo > 8:
        warn.append(f"a pressure ratio of {hi / lo:.1f} is a lot for one compressor stage")
    if lo < ATM:
        warn.append(f"the low side is under atmospheric pressure ({lo:.2f} bar), so a leak lets air in")
    if ideal["phase"] == "two-phase":
        warn.append("the compressor would get wet: more superheat at its inlet")
    r = dict(cop_cooling=cool / work, cop_heating=heat / work, low_bar=lo, high_bar=hi, pressure_ratio=hi / lo, discharge_c=press["temp_c"], work_kj_kg=work, cooling_kj_kg=cool, heating_kj_kg=heat, points=[suck, press, out, valve])
    if m:
        r |= dict(flow_g_s=m * 1e3, compressor_w=m * work * 1e3, cooling_w=m * cool * 1e3, heating_w=m * heat * 1e3, suction_m3h=m / suck["density_kg_m3"] * 3600)
    return dict(**r, warnings=warn)


def power(name: str, c: dict) -> dict:
    """Pump, boiler, turbine, condenser."""
    _known(c, {"kind", "boiler_bar", "boiler_c", "condense_c", "turbine", "pump", "power_w", "flow_g_s"})
    et, ep = _share(c, "turbine", 0.8), _share(c, "pump", 0.7)
    hi, tl = _need(c, "boiler_bar"), _need(c, "condense_c")
    wet = _point(name, "out of the condenser", temp_c=tl, quality=0)
    lo = wet["pressure_bar"]
    if hi <= lo:
        raise ToolProblem(f"boiler_bar ({hi:g}) has to be above the pressure of the condenser ({lo:.3g} bar at {tl:g} °C)")
    fed = _point(name, "into the boiler", pressure_bar=hi, h_kj_kg=wet["h_kj_kg"] + (properties(name, pressure_bar=hi, s_kj_kgk=wet["s_kj_kgk"])["h_kj_kg"] - wet["h_kj_kg"]) / ep)
    live = _point(name, "into the turbine", pressure_bar=hi, **({"temp_c": float(c["boiler_c"])} if c.get("boiler_c") is not None else {"quality": 1}))
    if live["phase"] == "liquid":
        raise ToolProblem(f"{name} is still liquid at {hi:g} bar and {c['boiler_c']:g} °C: it boils at {properties(name, pressure_bar=hi, quality=1)['temp_c']:.1f} °C")
    ideal = properties(name, pressure_bar=lo, s_kj_kgk=live["s_kj_kgk"])["h_kj_kg"]
    spent = _point(name, "out of the turbine", pressure_bar=lo, h_kj_kg=live["h_kj_kg"] - et * (live["h_kj_kg"] - ideal))
    wt, wp, heat = live["h_kj_kg"] - spent["h_kj_kg"], fed["h_kj_kg"] - wet["h_kj_kg"], live["h_kj_kg"] - fed["h_kj_kg"]
    m = _flow(c, dict(power_w=wt - wp))
    warn = [f"{(1 - spent['quality']) * 100:.0f} % water in the exhaust: more than about 12 % wears the blades"] if spent["quality"] is not None and spent["quality"] < 0.88 else []
    r = dict(efficiency=(wt - wp) / heat, work_kj_kg=wt - wp, turbine_kj_kg=wt, pump_kj_kg=wp, heat_kj_kg=heat, low_bar=lo, high_bar=hi, exhaust_quality=spent["quality"], points=[fed, live, spent, wet])
    if m:
        r |= dict(flow_g_s=m * 1e3, power_w=m * (wt - wp) * 1e3, heat_w=m * heat * 1e3)
    return dict(**r, warnings=warn)


def _need(c, k) -> float:
    if c.get(k) is None:
        raise ToolProblem(f"the cycle needs {k}")
    return float(c[k])


def _share(c, k, default) -> float:
    v = float(c.get(k, default))
    if not 0 < v <= 1:
        raise ToolProblem(f"{k} is the efficiency against the ideal machine, above 0 and up to 1, got {v}")
    return v


def _known(c, names) -> None:
    odd = set(c) - names
    if odd:
        raise ToolProblem(f"the cycle does not know {', '.join(sorted(odd))}. It takes {', '.join(sorted(names))}")


def _flow(c, per_kg: dict) -> float | None:
    """kg/s from whichever size is given."""
    given = [k for k in (*per_kg, "flow_g_s") if c.get(k) is not None]
    if len(given) > 1:
        raise ToolProblem(f"give the size of the cycle once, got {' and '.join(given)}")
    if not given:
        return None
    return float(c[given[0]]) / 1e3 if given[0] == "flow_g_s" else float(c[given[0]]) / per_kg[given[0]] / 1e3


def _dome(name: str, r: dict) -> dict:
    """Pressure over enthalpy: the saturation line and the cycle on one list of x, ready for d.chart."""
    CP = _cp()
    a, _ = _state(name)
    top, tc, _, tt = _boil(a, name)
    T0 = max(tt, min(p["temp_c"] for p in r["points"]) + 273.15 - 15)
    Ts = [T0 + (tc - T0) * (1 - (1 - i / 21) ** 2) * 0.9995 for i in range(22)]
    left, right = [], []
    for T in Ts:
        try:
            a.update(CP.QT_INPUTS, 0, T); left.append((a.hmass() / 1e3, a.p() / 1e5))
            a.update(CP.QT_INPUTS, 1, T); right.append((a.hmass() / 1e3, a.p() / 1e5))
        except ValueError:
            continue
    line = left + right[::-1]
    loop = [(p["h_kj_kg"], p["pressure_bar"]) for p in [*r["points"], r["points"][0]]]
    return dict(h_kj_kg=[x for x, _ in line + loop], saturation_bar=[y for _, y in line] + [None] * len(loop), cycle_bar=[None] * len(line) + [y for _, y in loop])


def fluid(work: Path, name: str, temp_c: float | list | None = None, pressure_bar: float | None = None, quality: float | None = None, h_kj_kg: float | None = None, s_kj_kgk: float | None = None,
          density_kg_m3: float | None = None, pct: float | None = None, rh_pct: float | None = None, dew_c: float | None = None, wet_bulb_c: float | None = None, humidity_g_kg: float | None = None,
          cycle: dict | None = None) -> dict:
    """Density, viscosity, boiling point and the other properties of a real fluid, of moist air, and the corner points of a refrigerator, heat pump or steam cycle. Pressures are absolute.

    name:  "water", "air", "nitrogen", "co2", "ammonia", "propane", "r134a", "r32", "r410a", "r600a", "ethanol", "helium" and about 130 more.
           With pct (percent by mass in water): "ethylene glycol", "propylene glycol", "glycerol", "ethanol", "methanol", "salt", "calcium chloride", "potassium formate".
    A state is fixed by two of temp_c, pressure_bar, quality (share of vapour by mass: 0 boiling liquid, 1 dry vapour), h_kj_kg, s_kj_kgk, density_kg_m3. One alone is taken at 1.01325 bar.
    temp_c may be a list: the answer is then `table`, with a list for every property, ready for d.chart.
    Moist air: name "air" with temp_c and one of rh_pct, dew_c, wet_bulb_c, humidity_g_kg (gram of water per kg of dry air).

    Returns temp_c, pressure_bar, phase ("liquid", "gas", "two-phase", "supercritical"), density_kg_m3, viscosity_pa_s, kinematic_m2_s, conductivity_w_mk, cp_j_kgk, cv_j_kgk, prandtl, sound_m_s,
    expansion_1_k, h_kj_kg and s_kj_kgk (only differences of these two mean something), quality, boils_at_c (at this pressure), boils_at_bar (at this temperature), latent_kj_kg, surface_tension_n_m;
    freezes_at_c for a mix with water. Moist air also has rh_pct, humidity_g_kg, dew_c, wet_bulb_c, vapour_pa, and its h_kj_kg is per kg of dry air.
    What CoolProp does not know comes back as None.

    cycle=dict(kind="cooling", evaporate_c=, condense_c=, superheat_k=5, subcool_k=0, compressor=0.7 (isentropic efficiency), and one of cooling_w, heating_w, flow_g_s to size it)
          Above the critical point (CO2 heat pumps) give high_bar= and cooler_out_c= instead of condense_c.
          Returns cop_cooling, cop_heating, low_bar, high_bar, pressure_ratio, discharge_c, cooling_kj_kg, work_kj_kg, and with a size flow_g_s, compressor_w, cooling_w, heating_w, suction_m3h.
    cycle=dict(kind="power", boiler_bar=, boiler_c= (leave out for saturated vapour), condense_c=, turbine=0.8, pump=0.7, and one of power_w, flow_g_s)
          Returns efficiency, work_kj_kg, heat_kj_kg, exhaust_quality, and with a size flow_g_s, power_w, heat_w.
    Both also return points [{where, temp_c, pressure_bar, h_kj_kg, s_kj_kgk, density_kg_m3, quality, phase}] and ph {h_kj_kg, saturation_bar, cycle_bar} for d.chart.
    """
    wet = dict(rh_pct=rh_pct, dew_c=dew_c, wet_bulb_c=wet_bulb_c, humidity_g_kg=humidity_g_kg)
    if cycle is not None:
        kind = cycle.get("kind")
        if kind not in ("cooling", "power"):
            raise ToolProblem(f'cycle needs kind="cooling" (refrigerator, air conditioner, heat pump) or kind="power" (steam engine, organic Rankine), got {kind!r}')
        if pct is not None or _state(name)[1] or str(name).lower() in ("air",):
            raise ToolProblem(f"'{name}' does not boil and condense in a cycle here: take a pure fluid such as r290, r134a, ammonia, co2 or water")
        r = (cooling if kind == "cooling" else power)(name, cycle)
        return dict(**{k: v for k, v in r.items() if k != "warnings"}, ph=_dome(name, r), warnings=r["warnings"])
    if any(v is not None for v in wet.values()):
        if str(name).strip().lower() not in ("air", "moist air", "humid air"):
            raise ToolProblem(f"{', '.join(k for k, v in wet.items() if v is not None)} is for moist air: name has to be 'air', got '{name}'")
        one = lambda t: moist_air(t, ATM if pressure_bar is None else _number("pressure_bar", pressure_bar), **wet)
    else:
        one = lambda t: properties(name, t, pressure_bar, pct, quality=quality, h_kj_kg=h_kj_kg, s_kj_kgk=s_kj_kgk, density_kg_m3=density_kg_m3)
    if isinstance(temp_c, (list, tuple)):
        if not temp_c or len(temp_c) > 500:
            raise ToolProblem("temp_c as a list takes 1 to 500 temperatures")
        rows = [one(_number("temp_c", t)) for t in temp_c]
        said = sorted({w for r in rows for w in r["warnings"]})
        return dict(table={k: [r[k] for r in rows] for k in rows[0] if k != "warnings"}, warnings=said[:6])
    return one(None if temp_c is None else _number("temp_c", temp_c))


def cases(call) -> list[Case]:
    s100, dry = call("water", temp_c=100, quality=1), call("water", temp_c=400, pressure_bar=40)
    cold = call("water", temp_c=20)
    r = call("r134a", temp_c=-10, quality=1)
    wet = call("air", temp_c=25, wet_bulb_c=15)
    sat = lambda bar: call("r134a", pressure_bar=bar, quality=1)["temp_c"]
    fridge = call("r134a", cycle=dict(kind="cooling", evaporate_c=sat(1.4), condense_c=sat(8), superheat_k=0, compressor=1, flow_g_s=50))
    steam = call("water", cycle=dict(kind="power", boiler_bar=30, boiler_c=350, condense_c=call("water", pressure_bar=0.75, quality=0)["temp_c"], turbine=1, pump=1))
    dry_air = call("air", temp_c=26.85)
    glycol = call("ethylene glycol", temp_c=20, pct=30)
    return [Case("Steam at 100 °C: pressure", s100["pressure_bar"], 1.0142, 0.001, "steam tables, IAPWS", "bar"), Case("the same: heat of evaporation", s100["latent_kj_kg"], 2256.5, 0.001, "steam tables, IAPWS", "kJ/kg"),
            Case("Steam at 40 bar and 400 °C: enthalpy", dry["h_kj_kg"], 3214.4, 0.001, "steam tables, IAPWS-IF97", "kJ/kg"), Case("the same: entropy", dry["s_kj_kgk"], 6.7712, 0.001, "steam tables, IAPWS-IF97", "kJ/kgK"),
            Case("Water at 20 °C: viscosity", cold["viscosity_pa_s"], 1.0016e-3, 0.002, "IAPWS 2008, ISO/TR 3666", "Pa s"), Case("Air at 300 K: viscosity", dry_air["viscosity_pa_s"], 1.85e-5, 0.01, "Lemmon and Jacobsen 2004; Incropera, table A.4", "Pa s"),
            Case("R134a at -10 °C: vapour pressure", r["pressure_bar"], 2.006, 0.002, "ASHRAE Fundamentals, R-134a table", "bar"),
            Case("Air at 25 °C, wet bulb 15 °C: relative humidity", wet["rh_pct"], 33.2, 0.02, "Cengel and Boles, example 14-3", "%"), Case("the same: water in the air", wet["humidity_g_kg"], 6.53, 0.02, "Cengel and Boles, example 14-3", "g/kg"),
            Case("Ideal R134a refrigerator, 1.4 to 8 bar: COP", fridge["cop_cooling"], 3.97, 0.01, "Cengel and Boles, example 11-1", ""), Case("the same with 0.05 kg/s: cooling", fridge["cooling_w"], 7180, 0.01, "Cengel and Boles, example 11-1", "W"),
            Case("Ideal steam cycle, 30 bar 350 °C to 0.75 bar: efficiency", steam["efficiency"], 0.260, 0.01, "Cengel and Boles, example 10-1", ""),
            Case("30 % ethylene glycol: freezes this far below 0 °C", -glycol["freezes_at_c"], 14.1, 0.05, "ASHRAE Fundamentals, glycol table", "K")]


TOOL = Tool(id="fluid", title="Properties of fluids, moist air and vapour cycles", field="fluid", call=fluid, engine="CoolProp", licence="MIT", url="https://github.com/CoolProp/CoolProp", version=lambda: package_version("CoolProp"),
            install="uv add coolprop", fast=True, cases=cases,
            example='''air = d.tools.fluid("air", temp_c=35, rh_pct=60)
d.num("dew", air.dew_c, "°C", "Water condenses on anything colder than this")
hp = d.tools.fluid("r290", cycle=dict(kind="cooling", evaporate_c=2, condense_c=50, superheat_k=5, subcool_k=3, compressor=0.65, heating_w=3000))
d.check("cop", "Heat out per electricity in", hp.cop_heating, at_least=3, how="R290 cycle from CoolProp, compressor at 65 % of the ideal")
d.chart("ph", "The cycle", hp.ph["h_kj_kg"], {"saturation": hp.ph["saturation_bar"], "cycle": hp.ph["cycle_bar"]}, "enthalpy", "kJ/kg", "pressure", "bar", y_log=True)''',
            limits="Pure fluids, a few refrigerant blends taken as one fluid without glide, and liquid mixes with water. Cycles have no pressure drop in pipes and no heat loss.")
