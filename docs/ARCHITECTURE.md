# KnuckleSandwich: architecture and contract

KnuckleSandwich is a general-purpose engineering design tool. Its automatic route designs one thing so far, a motorised joint, and most of this
document describes that route: requirements, motor and gearbox choice, printable parts, a printed circuit carrier with wire channels, firmware,
simulation, control, reinforcement learning, print files, parts list and assembly guide. Opening the route to any design is the current work.
The engineer and the agent work like two people pair-programming. The engineer can comment on anything and gets back an explanation, a study,
or a redesign as a variant next to the current design, which the engineer accepts or rejects.

`knuckle/schema.py` is the contract between stages. Read it first. Change it only by adding optional fields, and say so in your report.

## Principles
1. The agent does the designing, and picks the method that suits each sub-problem: search, equations, RL or classical control.
2. Use established tools first. If they fall short, extend open source, and write our own last. The choices were measured in `bench/` and are summarised below.
3. Checks must be hard to cheat. Every design claim is a `Check` with a value, a limit, a method and a confidence.
   Estimates are labelled as estimates. A failing check is shown as failing: never hide it, and never "fix" it by loosening the limit.
4. There is one parameter set. `plant.json` feeds Rust, MuJoCo, OpenModelica, the firmware and the browser, and no constant has a second copy.
5. Everything has an entity id (`part:sun`, `net:VM`, `wire:W07`, `param:reducer.module`, `check:thermal.winding`, `signal:iq`,
   `block:ctrl.vel_loop`, `req:torque_peak_nm`, `plot:bode.velocity`, `step:12`) and `depends_on` links, so a comment on a gear tooth can be
   followed to friction, control, heat and print time.
6. Sizing answers in under 2 s. Nothing reruns unless its inputs changed. Slow stages report progress through `ctx.log`.
7. Anything that has to be measured when the parts arrive (encoder board outline, driver height) is a parameter with a "measure me" flag.

## Tool choices (measured on the workstation, see bench/)
| Job | Tool | Notes |
|---|---|---|
| Build graph | own `knuckle/engine.py` | content hash, early cut-off, reverting is free |
| CAD | build123d 0.15, own numpy gear/cycloid profiles | profiles verified numerically; bd_warehouse not compatible, model bearings as simple rings |
| Fast meshes | manifold3d + trimesh | previews, interference |
| PCB | KiCad 9 (`/usr/bin/python3` has pcbnew; `kicad-cli`) as hub and judge | Freerouting 2.6 (needs JRE 25, in bench) as router, own grid router as second opinion |
| Physics | own Rust core (native, WASM, FMU from one source) | referees: MuJoCo and OpenModelica 1.27 |
| Control design | python-control, own C code | C runs in the loop against the Rust plant before it is ever flashed |
| Firmware | SimpleFOC on ESP32-S3, PlatformIO | |
| Stress | gmsh + CalculiX (`ccx`) | closed form where that is enough |
| Slicing | Bambu Studio CLI | recipe in "Printing" below |
| Agent | `claude -p` isolated to our MCP server; `agy` for a second opinion | flags in bench/agentic |

## Stages (`knuckle/recipes/joint/stages/<name>.py`, registered with `@graph.stage`)
| Stage | Needs | Writes (in its folder) |
|---|---|---|
| `size` | requirements, params | `sizing.json` (DesignPoint), `pareto.json` (candidates for the UI) |
| `layout` | size | `layout.json` (Layout) |
| `electronics` | size, layout | `electronics.json` (Electronics, with wires), `board.kicad_pcb`, `drc.json`, `gerbers.zip`, `board_front.svg`, `board_rear.svg` |
| `carrier` | electronics, layout | `carrier.step`, `carrier.stl`, `wires.glb` (one node per wire id), `wire_sheet.json` (cut list in fitting order) |
| `mechanics` | size, layout, electronics, carrier | `assembly.json` ({"parts": [Part]}), `parts/*.step`, `parts/*.stl`, `assembly.glb` (node name = part id), `assembly.step`, `mechanics.json` (masses, inertias, interference, transmission error, backlash) |
| `plant` | size, mechanics, electronics (wire resistance, driver limits) | `plant.json` (Plant), `joint.xml` (MJCF), `Joint.mo`, `knuckle.fmu`, `crosscheck.json` (Rust vs MuJoCo vs OpenModelica) |
| `control` | plant | `control.json` (gains, margins, Bode and step data), `ctrl_gains.h` |
| `learn` | plant, control | `policy_<task>.json`, `learn.json` (curves, evaluation against the classical controller, wall time, steps/s) |
| `firmware` | plant, control, learn, electronics | `firmware.zip` (complete PlatformIO project), `firmware.json` (build size, SIL results, protocol) |
| `stress` | size, mechanics | `stress.json`, `stress_<part>.glb` (vertex colours) |
| `print` | mechanics, carrier | `plates/*.3mf`, `print.json` (plates, time, grams, settings) |
| `bom` | size, electronics, mechanics, print | `bom.json` (lines with price, source, stock note), `bom.csv` |
| `guide` | mechanics, electronics, carrier, bom | `guide.json` (ordered steps) |
| `pack` | everything (tolerates failed optional stages) | `manifest.json` (Manifest), then copied to `build/<design>/<variant>/` with all artefacts |

`pack` sets `metrics.release_ok` to 0 and lists the reasons if any check fails or any stage is missing. When a downstream check fails (stress, thermal,
interference), the agent proposes a design change; nobody edits the limit.

Each stage also writes `checks.json` (list of Check) and `entities.json` (list of Entity); `pack` merges them.

## The joint (physical concept)
Axial sandwich, z = 0 at the rear face, output at +z, centred on the z axis:
rear cap, electronics bay with the **circuit carrier** (modules mostly on its rear side, motor encoder board on its front side, centred on
the axis, 1.0 mm from a 6 x 2.5 mm diametric magnet glued to the motor's rear shaft end), motor mount plate (stator bolts, open or
vented so heat does not have to cross plastic), motor (outrunner, bell towards the output), reducer, output flange on a thin-section
bearing with an M3 bolt circle for the arm.
- The motor bell takes screws only on bolt circles of 12 and 18 mm, so the sun (root diameter about 9.5 mm) or the eccentric shaft is one printed
  piece with a flange of about 25 mm; screw heads must stay clear of the planets and the 4 mm stub gives the centring.
- The output is held by two bearings some distance apart (or one bearing plus the planet carrier's rear bearing); check the tilting moment.
- **Planetary**: herringbone, sun flange bolted to the bell, ring fixed in the housing, planet carrier is the output. 12/30/72 module 1.0, 25 deg
  pressure angle gives 7:1 with 3 planets. Must be assemblable: planets need to go in (split ring, split planets or helix that allows screwing in).
- **Cycloidal**: 11:1, R 33, N 12, Rr 3.5, E 1.6, two 7 mm discs 180 deg apart, 6 x 4 mm steel output pins at R 20 with MR84ZZ rollers, 6802
  eccentric bearings. The disc root must keep at least 2 mm to the output holes.
- **Output encoder**: the axis is blocked, so the output rim carries a small gear that turns a pinion in a housing lobe, with a magnet over an
  AS5600. The gear ratio is chosen so that (pinion angle, motor angle) is unique over a full output turn, which gives absolute position.
- Routing rules in KiCad encode channel widths and walls, and the finished carrier is checked again in 3D (wall between channels, floor between
  front and rear channels, holes, clearance to screws and bosses).
- Driver thermal limit: about 3 A rms continuous (4.2 A amplitude), 8 A amplitude for short peaks. Current sensing is on the driver board.
- Two kinds of wire: 0.5 mm for signals and logic, 0.8 mm for supply and phases. Channels 0.7 x 0.8 and 1.0 x 1.1 mm. 

Facts to respect are in `docs/research/checks.json` (adversarially checked) and `library/*.json`. If research and checks disagree, checks win.
Reducer numbers for sizing (estimates, randomise): cycloidal eta 0.82 (0.65-0.90), Coulomb 0.5 Nm (0.2-1.5), play 0.6 deg new and 1.8 worn,
300 Nm/rad (150-600). Planetary eta 0.85 (0.70-0.92), Coulomb 0.12 Nm (0.05-0.35), play from the flank clearance, 250 Nm/rad (150-500).

## Plant model (Rust `core/`, mirrored in Modelica and MJCF)
States: motor angle and speed, output angle and speed, iq, winding and housing temperature. Motor electrical, amplitude convention (phase-neutral amplitudes, torque = Kt iq):
`L diq/dt = vq - R(T) iq - (2/3) Kt w_m`, copper loss `1.5 R iq^2`, voltage limit `v_bus / sqrt(3)`. Never leave out the 2/3: it makes
electrical power 1.5 vq iq equal mechanical power, and it reproduces the measured 99.4 rpm/V. Add a power-balance test. Reducer: spring-damper with a backlash dead zone, and friction
as a torque budget with Coulomb, viscous, Stribeck and load terms (BAM model M4, arXiv 2410.08650) that can only stop motion, never reverse it.
Do not also multiply by an efficiency: the load term is `(1 - eta) * |transmitted torque|`, so `eta` enters exactly once.
MuJoCo has no native Stribeck or backlash: referee matched physics (same terms through a limited joint and applied forces), and say what is not compared.
Load: arm plus payload under gravity, external torque input. Angle 0 = arm hanging down, pi = upright. Encoders are quantised and delayed.
Controller interface: at 1 kHz the controller returns `iq_ref`; the inner current loop runs in the plant step.
Policies are trained only on what the firmware knows: quantised, delayed encoder readings, its own speed estimate, and winding
temperature from its own thermal model. They never see the true simulator state. Observation vocabulary for policies (firmware, Rust and browser implement exactly these): `cos_q sin_q w q_err w_ref iq_prev tw_norm qm_lag`.
Policy file: `{task, rate_hz, obs:[{name,scale}], layers:[{W,b}], activation:"tanh", action:"iq_ref", action_scale, metrics, curve}`.
Tasks: `swingup` (payload too heavy to lift statically inside the continuous current limit, so it must pump energy, then balance) and `track`
(follow a trajectory with unknown payload, friction, backlash and wear). Always report the classical controller on the same episodes.

## Variants, comments, studies
- A design lives in `designs/<name>/design.toml` (requirements, params, locks) plus `threads.json`. A variant = parent + a set of changes.
- A comment is anchored to an entity (and optionally a 3D point or a plot coordinate). The agent answers with `explain`, `study` or `proposal`.
- A proposal builds a variant and shows a before/after table over `Manifest.metrics` and `checks`. Only the engineer accepts, rejects or locks.
- A study sweeps parameters through the fast path (`size` closed form and the Rust plant) and stores a table and a plot definition.
- The agent may leave `flag` comments for the engineer ("this friction value is an estimate, measure it").

## Studio (`studio/`)
React + TypeScript + three.js + Vite, served by FastAPI at a relative base path (it must work under `/knuckle/` behind a proxy and as static files).
It reads only `manifest.json` and artefacts, plus the API when present. It should look confident and a bit punk, part industrial
zine and part precision instrument, with the layered "sandwich" as the central visual idea. Its text uses plain words, without hype or invented numbers.

## Printing
Printer: Bambu X1C, 0.4 mm nozzle. Slicer: `~/bs-test/bambu-studio/AppRun` (not on PATH). Flatten presets with
`~/.claude/tools/bambu/flatten_preset.py`; pass `--curr-bed-type "Textured PEI Plate"`; zig-zag or gyroid infill, never grid; check the result with
`python3 ~/.claude/tools/bambu/bambu_print.py check <file.gcode.3mf>`. NEVER run `send` or `start`, never write G-code, never contact the printer.

## Working rules for builders
- Shared machine (24 threads, 29 GB, mostly used). Stay under 3 GB and 8 threads outside short benchmarks. Kill nothing you did not start.
- Temporary files go to `$TMPDIR` under `/var/tmp`, never `/tmp` (small RAM disk). `export TMPDIR=$PWD/.cache/tmp`.
- Python: `uv run ...` in this repo. To add a dependency: `flock .uvlock uv add <pkg>`. Never pip install outside a venv. No sudo.
- Edit only the files you own. If you need a change elsewhere, put it in your report.
- Text that people read follows [WRITING.md](WRITING.md).
- No git commits, no pushes, no accounts, no purchases, nothing sent to the printer.
- No personal names or details in code, UI, metadata or web requests.
- Tests in `tests/test_<area>.py`, quick ones under 30 s in total; mark slow ones `@pytest.mark.slow`.
- Finish by running your stage for real, looking at the result (render images and view them), and reporting measured numbers, failures and doubts.

## Interface: Rust core C ABI (`core/target/release/libknuckle_core.so`, also WASM)
```
Sim* kn_new(const double* params, size_t n)      // n = len(PLANT_KEYS), in that order (knuckle/schema.py)
void kn_free(Sim*); void kn_reset(Sim*, double q, double w, uint64_t seed)
void kn_step(Sim*, double iq_ref, double tau_ext, double dt)            // one control period; substeps are internal
void kn_step_v(Sim*, double vq, double tau_ext, double dt)              // voltage input, for the FMU and current-loop tests
void kn_get(const Sim*, double out[16])  // t qm wm q w iq vq Tw Th tau_out i_bus p_loss qm_meas q_meas w_est tau_grav
```
WASM exports the same functions plus a batched environment and the trainer; the TypeScript wrapper is `studio/src/core/`.

## Interface: studio data and API (base path is relative)
Static data: `data/index.json` = `[{design, title, head, kind?, variants: [{id, title, parent, created, status}]}]`; `data/<design>/<variant>/manifest.json` and
its files; `data/<design>/threads.json` (list of Thread); `data/<design>/studies/<id>.json`. The studio must work read-only from these alone.
With the server running:
```
GET  api/health                                  {agent: bool, version}
POST api/designs                {brief}          -> {design, job}     a new joint from one prompt
POST api/designs/{d}/ask        {text, thread?, entity?, variant?} -> {job}   talk to the agent
POST api/designs/{d}/threads    {entity, anchor, variant, text}    -> Thread (the agent answers it; on a robot it is only kept)
POST api/designs/{d}/threads/{id}/messages {text}; PATCH api/designs/{d}/threads/{id} {status}
POST api/designs/{d}/variants/{v}/accept | /reject
POST api/designs/{d}/build      {changes: {"param:..": value, "req:..": value}} -> {job, variant}
POST api/designs/{d}/locks      {target, value, reason}; DELETE api/designs/{d}/locks/{target}
GET  api/events                 server-sent events: {type: stage|log|agent|thread|variant|study|job, design, variant, job, ...}
```
Study file: `{id, title, question, entity, params:[{id,values}], columns:[{key,label,unit}], rows:[...], best, note, seconds, evaluated}`.
Control plot data in `control.json`: `bode: [{id:"plot:bode.velocity", title, w:[], mag_db:[], phase_deg:[], margins:{gm_db, pm_deg, w_gc}}]`,
`steps: [{id, title, unit, t:[], series:[{name, y:[]}]}]`, `gains: {name: {value, unit, note}}`, `blocks` and `links` for the block diagram
(`{id:"block:ctrl.vel_loop", title, kind, equation, x, y, entities:[]}`, `{from, to, signal}`).

### Designs that do not come from the joint pipeline
Anything that writes a valid `manifest.json` can be shown and discussed in the studio. `kind` in the manifest and in the index says what it is: `joint` (default) or `robot`.
A robot brings its own requirements as `asks` (label, unit, what was wanted, which check answers it), because the joint's `Requirements` do not fit it, and `layout.json` may
hold `mass_g` per layer, which sets the height of the slabs. `robots/dentist/studio.py` is the example: it puts names, meanings and dependencies to the numbers of
`params.toml` and of the robot's own simulations, and adds the design next to the joints in `build/`.
Such a design can be commented on, but the agent does not answer for it and nothing is built or locked: a comment is kept in `designs/<name>/threads.json` and stays
`open` until somebody works through it. Set `KNUCKLE_HOME` to a folder of its own to keep comments and builds out of the checkout.

## Easy to assemble, easy to repair (owner's requirement, 2026-12-23: "it's gonna break, a lot")
A design is not finished until its repair is designed. This applies to this joint and to every robot built from it.
1. Whole modules come out quickly on connectors, without desoldering. Anything soldered sits on one module that is swapped as a unit.
2. Cheap parts break first: give each load path one weak, quick-to-print part (a fuse) that protects motor, bearings and electronics.
3. Keep the tools and screw types few. The target is one or two hex keys and at most three screw lengths per module. Use metal inserts or nuts wherever a
   screw is removed more than once, and no glue on parts that wear.
4. The parts most likely to fail (gears, output, cables, encoder) come out without taking the rest apart.
5. Parts must be impossible to assemble wrong: keyed parts, engraved part names and arrows, connectors that only fit one way.
6. For every part the system lists likely failures, symptoms, how to confirm, steps and minutes to replace, print time, price, and the spare to keep.
Checks (`check:repair.*`): minutes and screws to replace each likely-to-fail part, number of tools, number of screw types, parts glued or soldered in place,
print time of the sacrificial parts. `guide` also writes `repair.json`; the studio gets a "What broke?" entry that starts from the symptom.

## Materials (owner's setup: X1C, 0.4 mm nozzle, ORIGINAL AMS)
`library/materials.json` holds independent, room-humidity values and per-role flags `gear_ok`, `motor_mount_ok`, `carrier_ok`: respect them.
- First build and fit check: PETG everywhere (gears stay below about 50 C).
- Final joint: ASA housing and circuit carrier; motor mount ASA or PC with a metal ring or air gap (no plastic is proven under load at 80 to 110 C).
- Gears: PETG, ASA or PLA if cool, PAHT-CF if hot or if size stability matters; the evidence does not separate PAHT-CF from plain nylon.
- PC is not a gear material. The circuit carrier is never fibre-filled. PA6-CF, PET-CF and PPA-CF do not work with the AMS.

## Findings that arrived after the start (bench/fea, bench/physics-rl): integration must verify they are used
- **Heat:** plastic hardly spreads heat. 8 W in a motor bolted to 3 mm PETG gives about 130 C (13 K/W), where a lumped estimate says 45 C.
  PETG at 25 C ambient therefore allows about 2.5 W of continuous copper loss, ASA about 4.5 W, unless a metal ring or airflow is designed in.
- **Tooth strength:** use the rule in `library/materials.json` `_gear_basis` (continuous torque against continuous limits, peak against peak limits).
  Real root stress is about 1.8 x plain Lewis: use that only to compare with finite-element results.
- **CalculiX:** run with ONE thread (4 threads silently gave a wrong answer in 1 of 12 runs under load) and check reactions equal loads.
  Never report the raw maximum at bolt holes or sharp corners: use fillets and a probe region.
- **RL baseline:** on the finished swing-up task, with the same settings and exam, the Rust trainer (`core/src/ppo.rs`) reaches 95 % in 7 to 9 s in 3 of 3 runs;
  Stable-Baselines3 in 1 of 3 (202 s), the others stay at 72 and 81 % after 7 minutes (`bench/race`). On the simpler first task and a quiet machine Stable-Baselines3
  (25 s) beat the first JAX trainer (39 s): the earlier note that it never reached 95 % came from the loaded machine.
- **GPU:** MuJoCo Warp on the GPU PC's GTX 1060 reached 2.3 M physics steps/s; plain Rust or JAX on the workstation's CPU reached 25 to 40 M for this model. GPU not needed.
