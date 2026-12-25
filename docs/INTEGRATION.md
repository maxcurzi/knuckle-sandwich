# Open items from the subsystem builders (integration checklist)
1. `size`: use continuous vs peak gear limits (`_gear_basis`), `gear_ok` / `motor_mount_ok` / `carrier_ok` flags, first build in PETG. It currently applies the
   continuous limit at peak torque and lands on PC gears, which are now excluded.
2. `size`: driver peak: 8 A only for well under a second, the brief asks 2 s: model driver heating over the peak time.
3. `learn` optional; `stress` optional? `pack` must still run and report missing stages. Unregistered deps raise KeyError in Graph.closure.
4. Informational checks use status pass + sense info, so "unknown" means the engineer has something to find out.
5. `param:` entity for everything the agent may change.
6. Policy conventions (tw_norm, qm_lag, clipping, weight layout) identical in Rust, firmware C and TypeScript: prove with one shared test vector.
7. Pinion and reducer rotation signs come from mechanics, not from defaults. Pinion ratio integer and coprime with the reducer ratio.
8. mechanics: thinnest wall 0.025 mm at the mount was reported; GLB 7.5 MB against 6 MB; part ids sun, planet_N, planet_carrier, ring, mount, housing, motor, rear_cap, carrier.
9. `materials.json` changed late: rerun stress and sizing. Motor mount thermal check fails on the sample: aluminium ring or airflow.
10. Hunting at rest, 47 mrad overshoot at 1.7 x payload, 21 mrad rebound after a load is removed: known controller limits, show them.
11. Bearing load ratings are missing in the library; tilting moment is not judged yet.
12. Register the pytest marker `slow`. Temporary stage folders `.cache/stages/*/.*` need cleaning.
13. Rebuild the studio after the real data exists; no example data may remain in the served build.
14. The agent was tested on stand-in stages only: repeat on the real pipeline.
15. No code has run on real hardware. Say so in the UI, the guide and the README.

## Round 2 (from docs/reports/*.json)
16. Housing diameter is 2 x (ring root radius + 7.75 mm): sizing must use it (max 78 ring teeth at module 1.0 in 95 mm). Length = face + 83.6 mm (planetary), 2 x disc + 84.6 mm (cycloidal). Real mass 636 to 650 g.
17. Carrier posts and ledges collide with other modules; CAN terminal blocks the USB socket; keep an 11 x 6.5 mm USB corridor through the wall, not towards -y.
18. Electronics stage takes 150 to 260 s: placement about 100 s. Far too slow for the "one prompt" experience.
19. Surge clamp margin 1 %: regenerative braking still needs a proper solution (firmware brake limit, clamp, supply advice).
20. stress does not recognise the planet carrier: use mechanics.json features.
21. Heat path of the motor mount is not computed on the real geometry yet. Option: aluminium ring plus the existing vents.
22. pack: manifest.files by the base names the build view expects (docs/reports/views-build.json).
23. Bearings: load ratings missing. Hardware: 5 mm dowels, 4x22, 4x24, M3x10 standoffs, countersunk M3.

## Round 3 (owner: easy to assemble and repair is a must)
24. Implement the repair section of ARCHITECTURE.md: repair.json, check:repair.*, "What broke?" in the studio, spares in the BOM, a printable spares plate.
25. Joint as designed today: phase wires soldered (use connectors), output sensor gear glued to its cone, screw types to be counted and reduced,
    time to reach the planets and the sun to be computed from the assembly order, choice of the sacrificial part.


## Round 4 (from docs/reports/views-sim.json and the physics agent, which hit the usage limit before reporting)
26. physics: core, plant and learn are done, 26 tests pass, swing-up about 98 to 99.9 % on held-out joints. No written report: re-measure and document.
27. control stage: pass enc_motor_err, enc_out_err, enc_out_turns to the simulator, rerun the Monte Carlo; accept param:ctrl.* so gains can be proposed from the studio.
28. learn stage: the tracking policy loses the target after a 0.4 Nm shove with a heavy arm. Train with random pushes and single moves.
29. pack: keep control/ctrl_gains.h in manifest.files.
30. Run studio/src/views/motion/check.mjs --exam on the first complete build.
