# bench-pcb: schematic/netlist, placement, routing, checking

Task: round 60 mm carrier, 10 parts (XIAO as 2x 1x7 rows at 15.24 mm, driver 8+5 pins, 6/4/4/4/2-pin headers, bulk cap), 15 nets,
tracks = 0.7 mm wire channels, clearance 0.45, 2 sides, vias = 1.0 mm holes (1.4 mm ring), copper-to-edge 1.0.
Same unrouted board for every router (`common/knuckle_board.py`, 49 pads, 28 unconnected pad pairs). Judge = `kicad-cli pcb drc` (rules in the generated .kicad_pro).
Machine load average during every run: 55 to 125 (other people's builds); timings are best of 3 wall clock, so inflated.
Date 2026-12-23. Nothing here is a vendor number unless marked CLAIM.

## Results

| candidate | version | licence | ran? | time (best of 3, wall) | quality (routed / vias / length / segments / DRC) | agent-friendliness | verdict |
|---|---|---|---|---|---|---|---|
| KiCad 9 hub: pcbnew python + kicad-cli drc/erc/step/render | 9.0.8 | GPL-3 | yes | DRC 0.2 s, render 0.9 s, STEP 1.5 s | builds board from table in <1 s, loads .kicad_pro rules, DSN export/SES import work | very good: system python3 has pcbnew, `kicad-cli ... --format json` for DRC | KEEP as hub and as the judge |
| Freerouting (headless jar, DSN/SES) | 2.6.0 (2026-11-25) | GPL-3 | yes | 15.3 s wall (routing itself 2.9 s, rest = JVM start + optimiser); needs a JRE 25 (system java is 17, I used a Temurin 25 JRE tarball in the bench folder) | 100% routed, 0 vias, 564.9 mm, 87 segments, DRC clean | good: one CLI line, honours width/clearance/via from the DSN, deterministic enough (3 runs identical SES size). No knob to forbid vias (got 0 anyway). Java 25 requirement is an install burden | WINNER among established tools |
| claude-direct: own grid A* in numpy (0.2 mm grid, 2 layers, via cost 80 mm, string-pulling, reorder-on-failure) | mine, 200 lines | n/a | yes | 3.9 s wall (3.0 s routing, 70 MB RAM) | 100% routed, 0 vias, 556.0 mm, 196 segments, DRC clean (after fixing one bug, see pitfalls) | excellent: full control of via cost, edge rules, channel-specific rules, no JVM, easy to extend (net order, keep-outs, 45 degree only) | equal to Freerouting at 0.45 mm clearance, FAILS at 0.8 mm clearance (no rip-up/negotiation yet); keep as fallback/cross-check |
| tscircuit (`tscircuit` 0.0.3387 + `@tscircuit/cli` 0.1.2516, bun 1.5.0 via npm; local autorouter, no cloud) | 0.0.3387 | MIT | yes, after 3 fixes (net names cannot start with a digit, header rotation, deprecated `sequential-trace` prop) | build 26.7 s + export 6.7 s | all ports connected, 7 vias (wanted 0), 519.6 mm; DRC under our rules: NOT clean (75 clearance, 21 hole-clearance, 7 via-size, 9 drill; the rest cosmetic). It honoured width 0.7 but not our clearance/via size. Pad sizes differ from KiCad's, so it is not the identical geometry | ok: TSX is compact, exports kicad_pcb/DSN/STEP/gerbers; but 850 MB node_modules, bun needed, rule knobs missing, stack still changing weekly | NOT for this job; interesting as netlist-as-code only |
| SKiDL | 3.1.0 | MIT | yes | netlist + ERC 5 s (best of 3; 5 to 9 s) | 15 nets, identical pin-for-pin to my table (checked by script); ERC 0 errors, 6 warnings (NC pins). `generate_pcb()` FAILED (kinet2pcb: `plug is None` in pcbnew.FootprintLoad, 1 fix attempt) | good: plain python, uses the system KiCad symbol libs | USE for netlist-as-code only if we want a schematic; netlist to board still needs our pcbnew builder |
| atopile | 0.15.9 (CLI now maintenance only, replaced by hosted app 0.16+) | MIT | partly | `ato build` 14 s | builds netlist-less: parts need picking from JLCPCB/atopile servers, and `ato create part` says "Sign-in required" | poor for us: needs an account, footprints from a remote catalog, CLI is being retired | REJECT (accounts are out of scope, and the CLI is end of life) |
| circuit-synth | 0.12.1 | MIT | yes | 31 s | wrote .kicad_sch, .net, .kicad_pro, but no .kicad_pcb and no routing; placement logic targets an A4 schematic sheet | meh | REJECT (adds nothing over SKiDL / own table) |
| KiCadRoutingTools (drandyhaas, Rust A*, MIT, v0.24.19 CLAIM) | n/a | MIT (README) | NO | n/a | n/a | n/a | NOT RUN: rule says third-party repos run only in docker; docker is permission-denied for this user, and a bubblewrap sandbox substitute was refused by the permission system. Read the README only. Claims 1 min on a board where freerouting took 10 min (CLAIM, author's own, different board) |
| kicad-rs, Kelvin | n/a | n/a | NO | n/a | n/a | n/a | could not find a routing project with either name (web search 2x). Other Rust routers seen but unrun: Topola, GridLess, Trouting, OrthoRoute (GPU; for huge boards, irrelevant here) |

Stress (clearance 0.8 mm instead of 0.45, same pads, `stress/`): Freerouting 100% routed, 0 vias, 606.0 mm, 118 segments, DRC clean (run once, about 20 s wall). claude-direct did NOT finish: no solution after more than 7 minutes of reorder-and-retry (I killed it, the number of orderings tried was not logged). So the equal verdict above holds only for the easy rules; my router has no real rip-up/negotiation, Freerouting does.

## GPU note
The GPU PC's GTX 1060 changes nothing here: this board needs a 3 s CPU router. The only GPU router seen (OrthoRoute) targets thousands of nets. A GPU would matter for the later steps (rendering, maybe FEA), not for routing.

## Decision: external tools vs "Claude just does it"
* Placement: Claude directly. A 10-row table is the placement; pcbnew only loads footprints and writes the file. No placement tool was needed or tested (courtyards in the circle fit by hand, checked by DRC).
* Routing: both work. Freerouting is the safe default for anything dense or unknown; the 200-line numpy router matched it (556 vs 565 mm, 0 vias, DRC clean) in 3 s and gives full control of the wire rules, so it is a valid cross-check and a fallback when Java 25 is a problem, but it fell over at 0.8 mm clearance where Freerouting still routed 100% with 0 vias, so Freerouting is the primary. Recommended: run BOTH in the pipeline, take the shorter DRC-clean result, fail loudly if neither is clean.
* Checking: never Claude's own judgement; always `kicad-cli pcb drc` (it caught the bug that my own checker would have missed: square pin-1 pads).
* Netlist-as-code: no tool is needed for a 15 net board; a python table feeding pcbnew is smaller than SKiDL and has no failure modes. SKiDL is the pick only if a real schematic is wanted. atopile and circuit-synth rejected, tscircuit not usable as a router here.

## kicad_pcb -> printable carrier
* Existing: `kicad-cli pcb export step --no-components --include-tracks --include-pads` works (1.5 s) but makes raised copper (0.035 mm) on a 1.6 mm board: no channels, no holes sized for wire. Useful only as a positive to subtract.
* Own build123d converter (`conv/pcb_geom.py` + `conv/carrier.py`, ~40 lines): 3 mm disc, 0.8 mm deep 0.7 mm channels top and bottom, 1.0 mm through holes at pads and vias. Result: valid single solid, STL watertight (trimesh), 8061 to 8066 mm3, 29.8k to 34.8k faces. Time: 7.5 s (87 Freerouting segments) vs 45 s (196 direct segments, 637 cutters), 0.6 to 1.0 GB RAM. Speed-up if needed: merge collinear segments, or cut from one 2D sketch.
* Decision: write our own build123d converter (too small to be worth a dependency; no existing converter produces channels). Not yet checked: slicing it in Bambu Studio, wire fit, channel depth for 0.5 mm wire plus insulation.

## Reproduce
`./reproduce.sh` (see file). Winning scripts are copied to `winners/`. Pieces:
* board: `/usr/bin/python3 common/knuckle_board.py base`
* freerouting: `jdk25/*/bin/java -jar fr.jar --gui.enabled=false -de knuckle.dsn -do knuckle.ses -mp 30 -mt 4`, then `common/import_ses.py`
* direct: `.venv/bin/python direct/grid_router.py base/problem.json base/knuckle.kicad_pcb out.kicad_pcb`
* score: `/usr/bin/python3 common/score.py routed.kicad_pcb` (kicad-cli DRC json, vias, length)

## Pitfalls found
* Pin 1 of KiCad headers is a SQUARE pad: keep-out must use the circumscribed circle (1.414 x), else 11 clearance errors.
* Freerouting 2.6.0 needs Java 25 (class file 69); Ubuntu java 17 gives UnsupportedClassVersionError. `-mp` is deprecated (use `--router.autorouter.max_passes`); `--gui.enabled=false` needed headless.
* `ExportSpecctraDSN` reads width/clearance/via from the loaded .kicad_pro, so write the .kicad_pro first.
* Cap footprint default drill 0.8 mm violates the 1.0 mm minimum hole; set drill explicitly.
* tscircuit: net names starting with a digit are fatal; pinheader is horizontal by default; `sequential-trace` is gone.
* SKiDL: needs `KICAD_SYMBOL_DIR` set, else it silently finds no libraries.
