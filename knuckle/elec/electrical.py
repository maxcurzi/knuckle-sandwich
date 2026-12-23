"""Electrical numbers of the routed carrier: wire resistance and inductance, heating, voltage drop, power budgets, and an
ngspice transient of the 24 V input (supply cable, XT30, carrier wires, bulk capacitor, TVS, driver PWM current)."""
from __future__ import annotations
import heapq, json, math, os, re, subprocess, tempfile
from pathlib import Path

from .parts import ROOT

CARRIER_T = 3.0


def hw_wire() -> dict:
    return json.loads((ROOT / "library" / "hardware.json").read_text())["wire"]


def self_inductance_nh(length_mm: float, d_mm: float) -> float:
    """Partial self inductance of a straight round wire (Rosa): L = 2e-7 l (ln(2l/r) - 0.75), l and r in metres."""
    l = length_mm / 1000.0; r = d_mm / 2000.0
    if l <= 0:
        return 0.0
    return 2e-7 * l * (math.log(2 * l / r) - 0.75) * 1e9


def wire_numbers(w: dict, hw: dict, tail=None) -> dict:
    """plan length, cut length (with solder tails and the carrier thickness for a through-hole end), R, L"""
    tail = hw["solder_tail_mm"] if tail is None else tail
    key = f"{w['w']:.1f}"
    L = sum(math.dist(a, b) for a, b in zip(w["path"], w["path"][1:]))
    ends = [w["a"], w["b"]]
    transit = sum(CARRIER_T / 2 for e in ends if e.startswith("H"))
    cut = L + sum(0.0 if e.startswith("H") else tail for e in ends) + transit
    r = hw[key]["ohm_per_m"] * (L + transit) / 1000.0
    return {"plan_mm": L, "cut_mm": cut, "r_mohm": r * 1000.0, "l_nh": self_inductance_nh(L + transit, w["w"])}


def thermal_rise_k(i_rms: float, w_mm: float, hw: dict, k_plastic=0.2, h_film=10.0) -> float:
    """Steady temperature rise of a bare wire lying in a printed channel (estimate).
    P' = I^2 rho' per metre. Heat leaves into the plastic (buried-cylinder shape factor S = 2 pi / ln(4 z / d), z = axis depth)
    and then through the faces to air (film h over a strip 10 mm wide per face)."""
    key = f"{w_mm:.1f}"
    p = i_rms ** 2 * hw[key]["ohm_per_m"]
    depth = hw[key]["channel_d"] - w_mm / 2
    S = 2 * math.pi / math.log(4 * depth / w_mm)
    r_cond = 1.0 / (k_plastic * S)
    r_film = 1.0 / (h_film * 0.010 * 2)
    return p * (r_cond + r_film)


def adiabatic_rise_k(i_rms: float, w_mm: float, t_s: float) -> float:
    """Copper heating with no heat loss: dT = J^2 rho t / (rho_d c). Upper bound for a short peak."""
    A = math.pi * (w_mm / 2000.0) ** 2
    J = i_rms / A
    return J ** 2 * 1.72e-8 * t_s / (8960.0 * 385.0)


def graph_rl(wires: list[dict], hw: dict, net: str):
    """adjacency {node: [(node, r_ohm, l_h, wire_id)]} for one net"""
    adj: dict[str, list] = {}
    for w in wires:
        if w["net"] != net:
            continue
        n = wire_numbers(w, hw)
        for a, b in ((w["a"], w["b"]), (w["b"], w["a"])):
            adj.setdefault(a, []).append((b, n["r_mohm"] / 1000.0, n["l_nh"] * 1e-9, w["id"]))
    return adj


def path_rl(wires, hw, net, a, b):
    """lowest-resistance path between two nodes of a net -> (R ohm, L henry, [wire ids]) or None"""
    adj = graph_rl(wires, hw, net)
    if a not in adj or b not in adj:
        return None
    dist = {a: (0.0, 0.0, [])}
    pq = [(0.0, a)]
    done = set()
    while pq:
        d, u = heapq.heappop(pq)
        if u in done:
            continue
        done.add(u)
        if u == b:
            return dist[u]
        for v, r, l, wid in adj.get(u, []):
            nd = d + r
            if v not in dist or nd < dist[v][0]:
                dist[v] = (nd, dist[u][1] + l, dist[u][2] + [wid])
                heapq.heappush(pq, (nd, v))
    return None


# --------------------------------------------------------------------------------------------- ngspice
def spice_bus(path_pos: dict, path_neg: dict, op: dict, driver: dict, work: Path, f_pwm=20e3, log=lambda m: None) -> dict:
    """24 V input transient.
    path_pos/neg: {"xt30": (R, L), "cap": (R, L), "tvs": (R, L), "buck": (R, L)} wire R (ohm) and L (H) from the driver's power
    pin to that part's pin (VM side and ground side, each leg separately)."""
    V = op["V"]
    Ibus = op["i_bus_peak"]
    Ipk = op["i_ph_peak_amp"]
    duty = min(0.95, Ibus / Ipk)
    T = 1.0 / f_pwm
    # assumptions, all flagged as estimates in the checks
    Rsup, Lsup = 0.05, 1.0e-6          # bench supply / battery lead, 1 m of cable
    Rxt = 0.012                        # XT30 pair contact resistance (2 x 6 mohm)
    esr, esl = 0.06, 12e-9             # 470 uF low-ESR electrolytic at 100 kHz
    c_bulk = 470e-6
    c_drv, esr_drv = 10e-6, 0.005      # ceramic on the driver board (library note: 10 uF + 100 nF)
    i_buck = 5.0 * 0.4 / 0.85 / V      # regulator input current at 0.4 A out
    p, n = path_pos, path_neg
    net = f"""* knuckle carrier 24 V input
Vsup s0 0 DC {V}
Rsup s0 s1 {Rsup}
Lsup s1 s2 {Lsup}
Rxt  s2 xp {Rxt}
* positive rail: wires from the driver VM pin node (vd) to each part
Rpx  xp xpa {p['xt30'][0]:.6g}
Lpx  xpa vd {p['xt30'][1]:.6g}
Rpc  vd cpa {p['cap'][0]:.6g}
Lpc  cpa cpb {p['cap'][1]:.6g}
Rpt  vd tpa {p['tvs'][0]:.6g}
Lpt  tpa vt {p['tvs'][1]:.6g}
Rpb  vd bpa {p['buck'][0]:.6g}
Lpb  bpa vb {p['buck'][1]:.6g}
* negative rail: supply return arrives at xn, wires to the driver PGND node (gd)
Rnx  xn xna {n['xt30'][0]:.6g}
Lnx  xna gd {n['xt30'][1]:.6g}
Rnc  gd cna {n['cap'][0]:.6g}
Lnc  cna cnb {n['cap'][1]:.6g}
Rnt  gd tna {n['tvs'][0]:.6g}
Lnt  tna gt {n['tvs'][1]:.6g}
Rxn  xn 0 {Rxt}
* bulk capacitor with ESR and ESL
Ccap cmid cnb {c_bulk} IC={V}
Rcesr cpb cesl {esr}
Lcesl cesl cmid {esl}
* TVS (P6KE33A: breakdown 33 V, about 1 ohm dynamic)
Dtvs gt vt TVS
.model TVS D(BV=33 IBV=1m RS=1.0 CJO=2n)
* driver ceramic and the switching load
Cdrv vd drvm {c_drv} IC={V}
Rdrv drvm gd {esr_drv}
Iload vd gd PULSE(0 {Ipk} 0 100n 100n {duty * T:.6g} {T:.6g})
Ibk  vb gb DC {i_buck:.6g}
Rgb  gb gd 1u
.tran 50n 2.6m uic
.options reltol=1e-3 abstol=1e-9 method=gear
.control
run
wrdata {work / 'spice_out.txt'} v(vd) v(gd) v(vt) i(Vsup) i(Lcesl)
.endc
.end
"""
    # the return of the supply: Vsup is referenced to ground at node 0, the load returns through xn -> Rxn -> 0
    (work / "bus.cir").write_text(net)
    r = subprocess.run(["ngspice", "-b", "-o", str(work / "spice.log"), str(work / "bus.cir")], capture_output=True, text=True, timeout=180)
    out = work / "spice_out.txt"
    if not out.exists() or out.stat().st_size < 100:
        return {"ok": False, "error": (r.stderr or r.stdout)[-300:]}
    rows = []
    for line in out.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith(("t", "i", "v", "#")) and not re.match(r"\s*[-+0-9.]", line):
            continue
        try:
            rows.append([float(x) for x in line.split()])
        except ValueError:
            continue
    import numpy as np
    A = np.array(rows)
    t = A[:, 0]
    vd = A[:, 1] - A[:, 3]                     # voltage across the driver's VM / PGND pins
    vt_mask = t > 1.6e-3
    vdw = vd[vt_mask]
    vtw = (A[:, 5] - A[:, 3])[vt_mask]
    isup = A[:, 7][vt_mask]
    icap = A[:, 9][vt_mask]
    res = {"ok": True, "v_mean": float(vdw.mean()), "v_min": float(vdw.min()), "v_max": float(vdw.max()),
           "ripple_pp_v": float(vdw.max() - vdw.min()), "i_supply_mean_a": float(-isup.mean()),
           "i_cap_rms_a": float(np.sqrt((icap ** 2).mean())), "duty": duty, "f_pwm_hz": f_pwm, "pulse_a": Ipk,
           "v_tvs_max": float(vtw.max()), "samples": int(len(t))}
    (work / "spice_trace.json").write_text(json.dumps({"t_ms": [round(x * 1e3, 5) for x in t[::4][-1500:]],
                                                      "vd": [round(float(x), 4) for x in vd[::4][-1500:]]}))
    return res
