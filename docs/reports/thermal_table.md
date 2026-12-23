# Thermal table: motor mount, housing and heat ring on the real parts

Made by `knuckle/make/thermal_study.py` (the same CalculiX model the `stress` stage uses; 139 s of solving). Ambient 25 C. Temperatures are the HOTTEST POINT of each part, in C.

## Summary for mechanics

- **plastic mount**: heat from motor case to room air 16.1 K/W nominal (23.8 with pessimistic films, 12.8 optimistic, 19.7 with the vents blocked). Use the nominal number for R_ha of the plant model, the pessimistic one for margins.
- **heat ring**: heat from motor case to room air 8.8 K/W nominal (12.3 with pessimistic films, 7.3 optimistic, 10.9 with the vents blocked). Use the nominal number for R_ha of the plant model, the pessimistic one for margins.
- **PETG** (limit 50 C at the mount): the copper loss that brings the mount to its limit is plastic mount 1.5 W (1.0 W pessimistic); heat ring 3.1 W (2.2 W pessimistic). The requirement needs 2.17 W (2.65 A), the sizing's rated continuous current 2.48 W (2.83 A).
- **ASA** (limit 80 C at the mount): the copper loss that brings the mount to its limit is plastic mount 3.5 W (2.3 W pessimistic); heat ring 7.2 W (4.9 W pessimistic). The requirement needs 2.17 W (2.65 A), the sizing's rated continuous current 2.48 W (2.83 A).
- The aluminium ring takes 45 % off the resistance (16.1 to 8.8 K/W). The side vents are worth 7.8 K (plastic mount) and 4.4 K (ring) at the continuous torque (Table 4).
- Stall at the peak current (16.2 W) is not an operating point. Even with NO heat leaving at all, the motor body (about 82 J/K: 163 g at 0.5 J/gK) needs at least 125 s to warm by 25 K, so the 2 s peak cannot hurt the plastic; the winding, which is much lighter, is the limit there and belongs to the plant model.
- Everything is an ESTIMATE with film coefficients taken from textbooks (see below). Nothing was measured on a real joint.

## What was computed

- Heat source: copper loss of the motor only, P = 1.5 R I^2 (amplitude currents). No friction, iron, driver or MCU heat.
  - **continuous torque**: 2.65 A, 2.17 W: the requirement: 1.20 Nm continuously
  - **rated continuous**: 2.83 A, 2.48 W: the sizing's continuous current (2.83 A amplitude)
  - **stall peak**: 7.25 A, 16.24 W: output blocked, peak current 7.25 A held until the temperatures settle (the 2 s limit must stop this)
- Configurations: **plastic mount** (none: the motor bolts to the plastic mount); **heat ring** (real part:heat_ring from mechanics).
- Materials: every printed part in PETG, then every printed part in ASA (library/materials.json: k 0.20 and 0.18 W/mK, long-term limit 50 and 80 C).
- Vents: `vents` = the side slots of the housing exchange air with the room (stack effect, measured slot size); `closed` = no air exchange (dust cover on, or a very small slot).

## Film coefficients and how uncertain they are

| set | h outside (W/m2K) | h inside the bay (W/m2K) | vent discharge coefficient |
|---|---|---|---|
| low | 7 | 5 | 0.3 |
| nominal | 10 | 8 | 0.6 |
| high | 13 | 11 | 0.7 |

h_out 10 W/m2K (7 to 13) is natural convection plus radiation on the outer skin; h_in 8 W/m2K (5 to 11) is the same inside the closed bay, where radiation between plastic surfaces carries most of it; the vent discharge coefficient is 0.6 (0.3 to 0.7). The resulting temperature rise is uncertain by about +50 % / -20 % (low set / high set). They are textbook estimates, not measurements of this joint.

Outside: natural convection on a 100 mm vertical cylinder at 15 to 40 K excess is 5 to 8 W/m2K, radiation from a plastic skin (emissivity 0.85 to 0.95) adds 5 to 6; they are combined. Inside: the bay air barely moves, so the exchange is mostly radiation between facing plastic and metal surfaces (4 to 10) and the motor is treated as one surface. Vents: one tall opening with air going in at the bottom and out at the top, Q = (Cd w / 3) sqrt(g H^3 dT / T) per slot. The temperature RISE scales with these numbers almost linearly: use the low set when you want to be safe, the nominal set to compare designs. **Nothing here has been measured on a real joint.**

## Table 1: temperatures at the three power levels (nominal films, vents as drawn)

| configuration | material | power | P (W) | motor case | mount | housing | rear cap | heat ring | limit | K/W motor to air |
|---|---|---|---|---|---|---|---|---|---|---|
| plastic mount | PETG | continuous torque | 2.17 | 60.0 | **59.9** | 60.0 | 36.3 | - | 50 | 16.1 |
| plastic mount | PETG | rated continuous | 2.48 | 64.6 | **64.5** | 64.6 | 37.6 | - | 50 | 16.0 |
| plastic mount | PETG | stall peak | 16.24 | 255.3 | **255.0** | 255.6 | 82.7 | - | 50 | 14.2 |
| plastic mount | ASA | continuous torque | 2.17 | 60.5 | 60.4 | 60.5 | 36.5 | - | 80 | 16.3 |
| plastic mount | ASA | rated continuous | 2.48 | 65.1 | 65.1 | 65.2 | 37.9 | - | 80 | 16.2 |
| plastic mount | ASA | stall peak | 16.24 | 258.4 | **258.1** | 258.7 | 83.8 | - | 80 | 14.4 |
| heat ring | PETG | continuous torque | 2.17 | 44.2 | 42.8 | 44.5 | 37.8 | 43.3 | 50 | 8.8 |
| heat ring | PETG | rated continuous | 2.48 | 46.7 | 45.1 | 47.0 | 39.5 | 45.7 | 50 | 8.8 |
| heat ring | PETG | stall peak | 16.24 | 148.2 | **138.0** | 150.3 | 102.9 | 141.5 | 50 | 7.6 |
| heat ring | ASA | continuous torque | 2.17 | 44.5 | 43.1 | 44.8 | 37.8 | 43.6 | 80 | 9.0 |
| heat ring | ASA | rated continuous | 2.48 | 47.1 | 45.5 | 47.4 | 39.5 | 46.0 | 80 | 8.9 |
| heat ring | ASA | stall peak | 16.24 | 150.1 | **140.0** | 152.3 | 102.6 | 143.5 | 80 | 7.7 |

Bold = above the material limit.  Stall at the peak current is steady-state if it were held for ever: it can never be reached because the 2 s limit stops it, so read it as 'how bad is a stuck output', not as an operating point.

## Table 2: the same, at the low film set (all coefficients pessimistic) and the high set

| configuration | material | power | mount low | mount high | housing low | housing high | limit |
|---|---|---|---|---|---|---|---|
| heat ring | ASA | continuous torque | 50.7 | 39.7 | 52.5 | 41.4 | 80 |
| heat ring | ASA | rated continuous | 54.0 | 41.7 | 56.1 | 43.5 | 80 |
| heat ring | ASA | stall peak | 190.5 | 118.8 | 203.5 | 130.8 | 80 |
| heat ring | PETG | continuous torque | 50.2 | 39.5 | 52.0 | 41.1 | 50 |
| heat ring | PETG | rated continuous | 53.5 | 41.4 | 55.5 | 43.3 | 50 |
| heat ring | PETG | stall peak | 187.4 | 117.3 | 200.4 | 129.3 | 50 |
| plastic mount | ASA | continuous torque | 77.4 | 53.0 | 77.5 | 53.1 | 80 |
| plastic mount | ASA | rated continuous | 84.3 | 56.7 | 84.4 | 56.8 | 80 |
| plastic mount | ASA | stall peak | 372.3 | 209.6 | 372.9 | 210.2 | 80 |
| plastic mount | PETG | continuous torque | 76.6 | 52.7 | 76.6 | 52.7 | 50 |
| plastic mount | PETG | rated continuous | 83.4 | 56.3 | 83.5 | 56.4 | 50 |
| plastic mount | PETG | stall peak | 367.0 | 207.3 | 367.5 | 207.9 | 50 |

## Table 3: how much continuous copper loss the mount allows (hottest point of the mount reaches its limit)

| configuration | material | limit (C) | films | vents | allowed P (W) | equals current (A amplitude) | against 'continuous torque' 2.17 W | against rated current 2.48 W |
|---|---|---|---|---|---|---|---|---|
| plastic mount | PETG | 50 | low | vents | **1.01** | 1.81 | **not enough** | no |
| plastic mount | PETG | 50 | low | closed | **0.88** | 1.69 | **not enough** | no |
| plastic mount | PETG | 50 | nominal | vents | **1.52** | 2.22 | **not enough** | no |
| plastic mount | PETG | 50 | nominal | closed | **1.27** | 2.03 | **not enough** | no |
| plastic mount | PETG | 50 | high | vents | **1.95** | 2.51 | **not enough** | no |
| plastic mount | PETG | 50 | high | closed | **1.64** | 2.30 | **not enough** | no |
| plastic mount | ASA | 80 | low | vents | **2.28** | 2.72 | ok | no |
| plastic mount | ASA | 80 | low | closed | **1.90** | 2.48 | **not enough** | no |
| plastic mount | ASA | 80 | nominal | vents | **3.47** | 3.35 | ok | ok |
| plastic mount | ASA | 80 | nominal | closed | **2.75** | 2.98 | ok | ok |
| plastic mount | ASA | 80 | high | vents | **4.45** | 3.79 | ok | ok |
| plastic mount | ASA | 80 | high | closed | **3.55** | 3.39 | ok | ok |
| heat ring | PETG | 50 | low | vents | **2.15** | 2.64 | **not enough** | no |
| heat ring | PETG | 50 | low | closed | **1.79** | 2.40 | **not enough** | no |
| heat ring | PETG | 50 | nominal | vents | **3.13** | 3.18 | ok | ok |
| heat ring | PETG | 50 | nominal | closed | **2.45** | 2.81 | ok | no |
| heat ring | PETG | 50 | high | vents | **3.91** | 3.55 | ok | ok |
| heat ring | PETG | 50 | high | closed | **3.07** | 3.15 | ok | ok |
| heat ring | ASA | 80 | low | vents | **4.92** | 3.99 | ok | ok |
| heat ring | ASA | 80 | low | closed | **3.85** | 3.53 | ok | ok |
| heat ring | ASA | 80 | nominal | vents | **7.25** | 4.84 | ok | ok |
| heat ring | ASA | 80 | nominal | closed | **5.27** | 4.13 | ok | ok |
| heat ring | ASA | 80 | high | vents | **9.04** | 5.41 | ok | ok |
| heat ring | ASA | 80 | high | closed | **6.62** | 4.63 | ok | ok |

## Table 4: what the vents are worth (nominal films, continuous torque)

| configuration | material | mount with vents | mount closed | difference (K) | air exchange (W/K) |
|---|---|---|---|---|---|
| heat ring | ASA | 43.1 | 47.6 | 4.5 | 0.054 |
| heat ring | PETG | 42.8 | 47.2 | 4.4 | 0.054 |
| plastic mount | ASA | 60.4 | 68.4 | 8.0 | 0.059 |
| plastic mount | PETG | 59.9 | 67.7 | 7.8 | 0.059 |

## Model and its limits

- **plastic mount**: none: the motor bolts to the plastic mount; mesh 47979 nodes / 24813 tets; outer skin 19532 mm2, inner faces 51221 mm2; vents: area from mechanics.json vent_area_mm2, slot height 22.6 mm measured on housing.stl, slot width 5.0 mm (housing.vent_mm).
- **heat ring**: real part:heat_ring from mechanics; mesh 48782 nodes / 25340 tets; outer skin 19901 mm2, inner faces 50657 mm2; vents: area from mechanics.json vent_area_mm2, slot height 22.6 mm measured on housing.stl, slot width 5.0 mm (housing.vent_mm).
- Touching faces are fused (no contact resistance at screwed or pressed joints): real joints add a little, so the real hottest point of the mount is a few K higher at the motor face.
- The front end of the housing is adiabatic (it joins the gear stack, which is not modelled): slightly pessimistic.
- The motor is one lumped body (stator base cylinder plus bell cylinder, uniform heat, k 15 W/mK). The winding is hotter than its case by P times the winding-to-case resistance, which this model does not compute.
- `hottest point of the mount` is at the motor face: it is nearly the motor case temperature, because aluminium or plastic touching the motor base cannot be much cooler than the base.
- A case marked 'representative' is made from the other drawing: the ring case replaces the top 2 mm of the drawn plastic mount by aluminium (167 W/mK) with the mount's own openings; the plastic case needs a build with `param:mount.heat_ring_mm = 0` (pass it with --mechanics-noring). Cases without that word use the parts mechanics drew.
- Energy balance (heat out through skin and vents against heat in): worst case over all rows 1.45 %.
- Winding temperature, friction heat in the reducer and driver heat are not included. The plant model's R_ha should be compared with the last column of Table 1 (K/W from motor case to the room air).
