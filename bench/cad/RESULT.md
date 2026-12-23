# bench-cad: parametric mechanical CAD for printed reducers (measured 2026-12-23, 24-thread workstation)

Load average during all timings: 45-65 (other people's builds). Timings are best of 3 unless marked; wall seconds include Python start + `import build123d` (about 3-6 s under this load). Memory peak 0.45 GB (gearworks), 0.9 GB (manifold), 2.4 GB (OCC serial), 2.0 GB (3 procs). Machine has no usable GPU path for any of this; the GTX1060 is irrelevant to CAD (it only matters for rendering/slicing previews).

Task A: herringbone planetary, sun 12 / planet 18 / ring 48 teeth, normal module 1, helix 25 deg, 3 planets, ratio 5:1 (ring held), face width 10 mm, ring OD 57.4 mm.
Task B: cycloidal 15:1 (16 pins -> 15 lobes), pin circle 44 mm, housing OD 52 mm, e = 0.8, 2 discs 180 deg apart, 2 x 6800 bearings, 6 x M3x18 bolts as output pins, eccentric shaft, 2 output plates.

## Results table

| candidate | version | licence | ran? | time (best of 3, wall) | quality (measured) | agent-friendliness | verdict |
|---|---|---|---|---|---|---|---|
| py_gearworks on build123d | 0.0.26 / 0.15.0 (nanocct) | MIT (claim, not checked) | yes, Task A | build 3.9 s (5 solids, no reuse of identical planets), 9.5 s total wall incl. STEP+STL export | 5 solids valid; 3D overlap 0 over 4 rotating poses (<=0.03 mm3 = tessellation noise); min gap 0.005 mm at backlash 0; backlash coefficient works: 0.0 -> 0.1 widened the free window by 1.37 deg = 0.24 mm, matching the stated "sum of both gears' coefficients" rule; STEP 8.6 MB | needs reading: normal-system module (centre distance 16.55 not 15), `mesh_to` direction sign for rings is inverted vs intuition (I got ring at 33 mm first), planet phases via PlanetaryGearset helper. 31 lines | BEST of the tools for planetary. No cycloidal drive (only cycloidal-tooth gears) |
| bd_warehouse | 0.3.0 (needs old OCP) / 0.2.0 with build123d 0.10 | MIT (claim) | gears: yes, partly; bearings + fasteners: yes | SpurGear z18 0.5 s; bearing 0.3 s; M3 screw 0.2 s | Gear: external spur only (no ring, no helical/herringbone), z48 raised "Invalid configuration". Bearings (M10-19-5 = 6800) and ISO 4762 M3 screws valid and used in the cycloid stage | pip 0.3.0 is incompatible with build123d 0.15 (`No module named OCP`; 0.15 moved to nanocct), so it needs a second venv with build123d 0.10, then STEP hand-over | USE for bearings/screws only (STEP export once, import in main venv) |
| CadQuery + cq_gears | cadquery 2.8.0 installed; cq_gears not on PyPI | cq_gears: MIT (claim) | NO for cq_gears | n/a | n/a | cq_gears is install-from-git only (small repo). The git install was blocked by the sandbox policy and Docker is not accessible to me, so I did not run it. Web claim: spur/helical/herringbone. | not measured; not needed (py_gearworks covers it) |
| SolidCraft | n/a | n/a | not re-run | n/a | previous evaluation (2026-12-01): exact, no gear generator, ~20x slower than build123d | | drop |
| cadai, vcad (ecto/vcad Rust, Apache-2.0 claim), CADIO | n/a | | NO | n/a | small/unknown repos, no Docker access for me, no gear or cycloid generator found by search | | not measured |
| OpenSCAD + BOSL2 | n/a | n/a | NO | n/a | `openscad` binary not installed, no apt/sudo/docker allowed to me | | not measured |
| COMPAct (arXiv 2510.07197) | github.com/singhaman1750/COMPAct (public, Python, 14 stars, pushed 2026-12-18) | licence not checked | NO (code read only as README) | n/a | Sizes planetary gearboxes (teeth, module, planets, face width) for a given motor and ratio, min mass/width, max efficiency. README: its CAD output writes parameter files for SolidWorks/Onshape, no build123d/STEP output. Planetary types only, no cycloid. | Small repo, would need Docker to run per the rules; Docker is not accessible | USEFUL AS A SIZING IDEA; our own 20 line torque/mass sweep may be enough. Not measured |
| **claude-direct: numpy involute/trochoid maths + manifold3d** (mesh only) | numpy, manifold3d 4.0.0 | n/a | yes, Task A | **0.12-0.16 s** build of the 3 unique solids; 4.7 s total wall (all STL writing + python start) | 0 overlap over 4 poses; min gap 0.006 mm; **backlash is exact by construction** (jt = 0.2 mm per tooth thinning -> 2.40 deg planet window = 0.416 mm at r 9.9 mm, expected 0.4 mm); meshes watertight; STL only (no valid B-rep) | most agent-friendly: pure functions, no API surprises. 38 lines + 55 lib | BEST for fast iteration and for the printing path (printers take meshes) |
| **claude-direct: same maths -> build123d splines + twisted extrude** (STEP + STL) | build123d 0.15.0 | n/a | yes, Task A | cold serial 9.7 s gears / 14.8 s total; 3 processes 6.9-9.3 s gears / 10.5-13.4 s total; warm cache 3.2-4.8 s total | all 5 solids `is_valid`, volumes agree with the mesh path to 0.02%; 3D overlap 0 and min gap 0.009 mm; STEP written | first attempt had a 124 s ring (extruding a twisted circle) and a silent trap (`Solid.extrude(face, 3)` returns volume 0, needs a vector). Fix: extrude only the toothed face, fuse halves with `glue=True`, ring = cylinder minus cutter solid: ring 5.7 s. 64 lines | WINNER where STEP is needed |
| **claude-direct cycloid stage -> build123d** | build123d 0.15.0 + STEP from bd_warehouse | n/a | yes, Task B | 6.2 s wall (parts build 2.6-4.2 s; best of 3, 5.8 s) | 10 parts valid, exported STEP+STL. Kinematics on the EXPORTED disc outline over a full input turn: penetration 0, min gap 0.134 mm (nominal clearance 0.15; the 0.016 is STL tessellation), free window 1.46 deg of disc = backlash set by one number, transmission error 42 arcsec peak-peak at the disc (measurement floor; with analytic points 1-36 arcsec). 3D boolean overlap of all 45 part pairs at 6 input angles: 0.00000 mm3 | no library exists for cycloid reducers (py_gearworks has cycloidal-TOOTH gears only), so Claude writes it. The check caught a real design error: housing bore too small (disc tip reach 21.45 mm vs bore 21.2 mm, 6 mm3 overlap), fixed by bore 21.7 mm | the only option for Task B |

"Claude does it directly" vs "use the tool": for involute herringbone the tool (py_gearworks) works and builds in about 4 s with fewer lines than my direct build123d version (31 vs about 120), but it has no cycloid, takes the transverse/normal module convention from its code, and its undocumented `mesh_to` signs cost minutes. My direct numpy version was correct on the first sun-planet mesh and needed one phase fix for the ring (gap-centred cutter needs half a pitch) found by a 4-line overlap test. Direct maths is faster to run (0.15 s vs 4 s for the gears), exact for backlash, and the only route for cycloids. The costs: Claude must write a verifier (done: `check_planetary.py`, `cyc_check.py`, `cyc_check3d.py`), and OCC B-rep generation of twisted splines has performance traps. The recommended split is: established tools for non-gear parts (bd_warehouse bearings/screws, py_gearworks as the cross-check and for bevel/helical rack variants), Claude-direct for conjugate profiles and backlash, one independent numeric verifier for everything.

## Backlash and conjugacy numbers (what was measured)
- gearworks, `backlash` per gear 0.0 vs 0.1: planet-angle free window 0.37 deg vs 1.74 deg (+1.37 deg = 0.24 mm circumferential; expected (0.1+0.1) m / cos 22 deg = 0.24 mm).
- direct mesh: jt 0 -> 0.185 deg sun-planet window and 0.093 deg planet-ring window (tessellation floor), jt 0.2 -> 2.50 / 2.40 deg. Transmission error measured as window-centre drift: 72-108 arcsec, equal to the grid resolution (0.01 deg = 36 arcsec) times 2-3; i.e. conjugate to within measurement. I did NOT measure sub-arcminute TE for the planetary.
- cycloid analytic disc: clearance 0 -> window 0.0105 deg (tolerance floor), TE 1.1 arcsec; clearance 0.15 -> gap 0.150 mm exactly, window 1.45 deg; clearance 0.30 -> gap 0.300 mm, window 2.91 deg.
- Measurement caveat: STL chords limit the 2D sections to about 0.005-0.03 mm; coarse export (angular tolerance 0.5 rad) gave 0.03 mm outline error, `tolerance=0.001, angular_tolerance=0.1` fixed it. A 3D overlap under about 0.03 mm3 is tessellation noise.

## Can a full rebuild be under 20 s?
Yes, measured. Planetary STEP+STL cold: 10.5-14.8 s wall (3 processes 10.5-13.4 s; serial 14.8 s). Cycloid: 5.8-8 s. Run both stages in parallel processes: about 14 s cold at this load. Two-pass caching (hash the parameters, keep per-gear `.brep`): planetary warm 3.2-4.8 s, so changing only the placement or the carrier needs no gear rebuild. The mesh-only path is 0.15 s plus about 4 s of Python/STL overhead. The 8-thread limit was respected (3 processes). Not measured: both stages concurrent on this loaded box.

## Reproduce
```
cd bench-cad
uv venv --python 3.12 .venv && source .venv/bin/activate
uv pip install build123d py_gearworks manifold3d numpy scipy trimesh shapely networkx rtree
# bd_warehouse needs the old OCP stack (separate venv), one-off STEP export of bearing + screw:
uv venv --python 3.12 .venv-old && VIRTUAL_ENV=$PWD/.venv-old uv pip install "build123d<0.11" bd_warehouse numpy
.venv-old/bin/python bdw_parts.py                    # -> bearing_6800.step, m3x18.step
# Task A
python gw_planetary.py 0 gw        && FINE=1 python gw_planetary.py 0 gwf && python check_planetary.py gwf 12 18 48
python cd_planetary_mesh.py 0 cdm0 && python check_planetary.py cdm0 12 18 48     # 0.2 for backlash
PAR=3 NOCACHE=1 python cd_planetary_step.py 0 cds && python check_planetary.py cds 12 18 48
# Task B
python cd_cycloid.py 0.15 cyc && python cyc_check3d.py cyc
```
Outputs kept here: `cds_planetary.step`, `cds_planetary.stl`, `gw_planetary.step`, `cyc_stage.step`, `cyc_stage.stl`, per-part STLs.

## Not done / honest gaps
cq_gears, OpenSCAD+BOSL2, vcad, cadai, CADIO, COMPAct: not run (reasons above). The ring's 57 mm OD and ratio 5:1 are my choice of "about 50 mm". The cycloid has no output main bearing (plates float on the housing with 0.2 mm gaps) and no input-shaft support: those are design items still open. Planet carrier of the planetary is not modelled. Disc profile is the standard epitrochoid-offset with constant pin clearance; no tip/root relief optimisation.
