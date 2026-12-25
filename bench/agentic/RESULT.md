# bench-agentic: agentic layer + end-to-end systems (2026-12-23)

All timings measured on the workstation with the load average shown (load was 50-185, other people's builds; numbers are
therefore pessimistic and noisy). "Claim" = taken from a README/paper, not measured by me.
Docker is NOT usable (permission denied on the socket), so third-party repos were run with `bwrap`
(read-only /, only the bench folder writable, `--unshare-net`).

## 1. Coverage matrix (read from code/docs; run where noted)

| Capability | RobotCAD (+MCP) | COMPAct | FeaGPT | text-to-cad (earthtojake, PyPI `cad`) | Zoo Text-to-CAD | awesome-cad-agent (pando / mlightcad) |
|---|---|---|---|---|---|---|
| Requirements + pass/fail gates | no | no (objective only) | no | partial: DFM/interference/DRC/ERC/URDF checks return OK or findings | no | list only |
| Component selection (motor etc.) | no | motor table (`motors.json`, T-Motor U8/MN class, not 2212) | no | no | no | list only |
| Reducer CAD | no | YES: planetary SSPG/CPG/WPG/DSPG parameters (teeth, module, planets, widths) -> equation text for Onshape/SolidWorks | no | generic build123d (you write the gears) | generic | -- |
| Wiring / PCB | no | no | no | KiCad file inspect/DRC/ERC (`cad kicad_pcb drc`) | no | KiCad MCP servers listed |
| Firmware generation | no (ROS2 code only) | no | no | no | no | none found |
| Multi-domain simulation | Gazebo/RViz/ROS2 (URDF) | analytic only | CalculiX FEA (needs FreeCAD + Gemini key) | MuJoCo compile check, CalculiX, netgen integrations | no | verification list |
| RL | no | no | no | no | no | no |
| Print-ready slicing | no | no (3DP material mode only) | no | `cad ... dfm --process printing` check + OrcaSlicer thumbnail only; no slicing | no | no |
| BOM / assembly guide | no | cost/mass CSV per part | no | no | no | no |
| Incremental rebuild | no | no | batch worker only | model scripts cached by `cad` | no | no |
| Agent interface | MCP server (v12.10, Dec 2026, needs FreeCAD GUI) | CLI + `compact_api.py` (python) | Gemini-only planner | skills + MCP (`cad mcp`) for 24 agents | REST API + `zoo_mcp` | -- |
| Licence | LGPL-2.1 | MIT | MIT | MIT (CLI); kernel downloads ~240 MB | proprietary service | CC / lists |

Result: no 2026 open project found that goes prompt -> mechanical + electronics + firmware + sim -> print files.
Every candidate covers one or two slices. The pando list itself says almost every company attacks one slice (its own words).
Not found: any "awesome-hardware" entry doing firmware generation end to end. Not run: RobotCAD (needs FreeCAD GUI, not installed; MCP demo is a video), Zoo (needs an account/API token, none used, pricing unverified), FeaGPT (needs FreeCAD + Gemini key; `generator.py` says novel geometry synthesis "requires LLM" and is a stub; 13 stars, MIT).

## 2. Candidates that DID run

| candidate | version | licence | ran? | time | quality | agent-friendliness | verdict |
|---|---|---|---|---|---|---|---|
| COMPAct `actOpt.py --motor U8_Lite --gb_type sspg --gr 6.5` (bwrap, no net) | repo HEAD 2026-12-18, pkg 2.0.0 | MIT | yes | 0.51-0.64 s, 36 MB RSS (load 116) | 23/52/127 teeth m0.6, 3 planets, GR 6.52 | CLI + `compact_api` (ActuatorMap, final_design); plain text params | USE as the reducer sizing oracle, but only SolidWorks/Onshape CAD exists, so we still generate the geometry ourselves; extend motors.json for our motor |
| COMPAct `--gb_type dspg --gr 25` | same | same | yes | 5.62 s (load ~117), says 3.8 s internal | 27/39/105 + 19/29/77 gives 24.70:1 | same | works; note it rewrites tracked files in CADs/ (run in a copy) |
| text-to-cad `cad` (PyPI) | 0.11.30 | MIT | yes (after 240 MB kernel download, 986 MB cache) | `cad run` of a build123d disc+hole: 11.3-14.4 s warm (load 130), volume 12283.6 mm3 = analytic 12283.6; `cad step dfm --process printing` gave an elephant-foot hint | correct; DFM output usable | CLI with exit codes and text reports; MCP via `cad mcp`; telemetry ON by default (disable with `CAD_TELEMETRY=off`, honoured, verified) | USE for checks only (dfm, interference, KiCad DRC/ERC, URDF/MuJoCo). 12 s per run is slow; plain `python` + build123d would be faster |
| FeaGPT, RobotCAD, Zoo | n/a | | no | | | | not run, see above |

## 3. Claude-direct vs tool (user question)

- Arithmetic of the two-stage reducer (ratio (1+127/23)*(1+105/27)): haiku-5-5 and sonnet-5-5 with NO tools both returned 31.884 (true 31.8841) in 2.3-3.3 s (6 runs, load 126). Calling an MCP tool for gear_ratio took 3.15-4.8 s. For closed-form maths (ratios, torque, tooth counts, bolt lengths) a tool adds time and no accuracy, so Claude does it directly.
- Use tools for what Claude cannot work out itself: volume/interference/overhang/DRC (cad, KiCad), FEA (CalculiX), optimisation over discrete tooth sets (COMPAct 0.5-5 s vs a model guessing), and anything that must be reproducible and hashed. Claude writes the build123d/numpy code, separate checkers judge it, and optimisers do the searching.
- Not measured: Claude writing a full involute gear generator itself (out of time budget); do it in the geometry bake-off.

## 4. Agent plumbing on the workstation (all measured, `run_claude.py`)

Isolation flags (ablation, counts from the init event):

| flags | tools | mcp servers | slash cmds | skills |
|---|---|---|---|---|
| `--tools ""` only | 107 | 42 (user + plugins + claude.ai connectors!) | 132 | 94 |
| + `--strict-mcp-config --mcp-config F` | 2 | 1 | 132 | 94 |
| + `--setting-sources ""` (drops user/project settings AND hooks) | 2 | 1 | 55 | 20 |
| + `--disable-slash-commands` | 2 | 1 | 0 | 0 |

Adversarial check: told haiku to `touch` a file with Bash and WebFetch example.com: it replied it had no such tools, listed only the two mcp tools, file was not created. In the isolated run no hook events appeared although ~/.claude/settings.json has hooks (6).
Gotcha: `--tools ""` alone leaves every user MCP server, so isolation needs `--strict-mcp-config`.
Gotcha: `mcp` PyPI package is now 2.4.1 and `mcp.server.fastmcp` no longer exists: use `from mcp.server.mcpserver import MCPServer` (or pin `mcp<2`). Server started and answered initialize.

Timing prompt -> first tool call -> done (3 runs each, load 52-57, includes ~1 s CLI start; init event arrives at 0.8-2.6 s):

| model | first tool call | completion | cost per run |
|---|---|---|---|
| claude-haiku-5-5 | 1.71 / 1.90 / 1.81 s | 3.15 / 3.15 / 3.23 s | 0.00014 USD (first run 0.00104 cache write) |
| claude-sonnet-5-5 | 3.54 / 2.48 / 2.70 s | 4.77 / 3.66 / 4.22 s | 0.0017 USD (first 0.017) |
| default (resolved to claude-sonnet-5-5) | 1.77 / 2.33 / 2.30 s | 3.02 / 3.75 / 3.48 s | 0.0017 USD |

Resume for follow-up: the `session_id` from the init event, then `claude -p "..." --resume <sid> <same isolation flags>` from the SAME cwd. Verified: follow-up used the earlier answer (5) and called torque_out -> 2.25 (0.5*5*0.9), first tool 2.15 s, done 3.36 s, same session id kept.

Exact command (as in `run_claude.py`):
```
cd <fixed dir>
claude -p "PROMPT" --output-format stream-json --verbose \
  --mcp-config mcp.json --strict-mcp-config \
  --tools "" --allowedTools "mcp__knuckle__gear_ratio,mcp__knuckle__torque_out" \
  --setting-sources "" --disable-slash-commands --model claude-haiku-5-5 </dev/null
# follow-up:  ... --resume <session_id>
```
Always pass `</dev/null` (otherwise it waits 3 s for stdin). Not tested: `--bare`, `--permission-mode`, `--max-turns`, `--max-budget-usd` (exist? not verified, check `claude --help`).

## 5. agy as second brain

`~/.local/bin/agy -p "read-only: do not modify any files. One-line design critique: ..." --model gemini-4-neon-high --sandbox </dev/null` (agy 1.6.3): 18.3 s wall (load 51), one useful sentence: biggest risk is PLA thermal softening (Tg 55-60 C) from motor+mesh heat; suggests the 25:1 two-stage output (~10-12.5 Nm) strips teeth. No files written. Use PETG/PA-CF or mention duty cycle. Good for a critique node, too slow for the inner loop.

## 6. Build DAG with content-hash caching (10-node Knuckle toy, best of 3 for each tool, load ~100)

Scenarios: cold; no-op; change a cosmetic label (gear step reruns, output identical); wall thickness (3 nodes affected); torque (all 10); revert torque (cache?).
Columns: seconds / steps executed.

| tool | version | cold | no-op | cosmetic | wall | torque | revert torque |
|---|---|---|---|---|---|---|---|
| own DAG (37 lines, `mydag.py`) | -- | 0.32/10 | 0.09/0 | 0.37/1 | 0.60/3 | 0.54/10 | 0.07/0 |
| doit | 0.37.0 | 0.45/10 | 0.15/0 | 0.29/1 | 0.28/3 | 0.64/10 | 0.36/10 |
| joblib Memory | 1.6.0 | 0.47/10 | 0.17/0 | 0.75/1 | 0.44/3 | 0.70/10 | 0.24/0 |
| snakemake | 9.27.2 | 3.54/10 | 1.53/0 | 3.66/7 | 3.10/3 | 3.98/10 | 4.68/10 |
| bazel (bazelisk, 8.0.0, genrules, sandboxed) | 8.0.0 | 15.5/10 | 1.27/0 | 1.48/1 | 1.95/3 | 2.35/10 | 2.06/10 (no disk cache enabled) |

(bazel counts "N processes" minus 1 internal.) Notes: snakemake runs each step as a shell/python process (python startup dominates) and its mtime logic re-ran 7 steps after a no-op-content edit; doit does early cutoff on md5 but has no result cache (revert rebuilds); own DAG and joblib restore from a content-addressed store (revert is free) and also cut off early; bazel gives early cutoff and would give revert for free with `--disk_cache`, at a heavy price in startup, config and a JVM (about 10 s first server start). Dagger needs docker (unavailable); buck2 not installed (skipped, not measured).
Caveat: toy compute is ~30 ms/step. With real steps (CAD 10 s, slicer 60 s) the overhead differences vanish, and the choice depends on correct invalidation, early cutoff and a restorable cache, which the own DAG gives in 37 lines. Missing in the own DAG: parallelism, per-key param hashing (use one param file per domain), tool-version hashing (put `cad --version`, slicer version into `version=`), remote cache.

## 7. Recommendation

1. Engine = one Python package `knuckle` (own ~150-line content-hash DAG, nodes are plain functions: requirements -> motor -> reducer (COMPAct-style optimiser we port or call) -> build123d CAD -> cad dfm/interference -> KiCad/ngspice -> firmware template -> slice -> BOM -> guide). Each node hashes (name, version string incl. tool versions, input contents); output store `.cache/<key>`.
2. Three thin front-ends over the same engine: CLI (`knuckle build|status|explain`), MCP server (MCPServer from mcp 2.x; tools: set_requirements, build, status, explain_failure, get_artifact), web UI (same functions via FastAPI, static file viewer). Claude Code drives the engine: `claude -p` with the isolation flags above, MCP restricted to the knuckle server; `agy` as optional critique node.
3. Do not adopt RobotCAD/FeaGPT/Zoo. Adopt: COMPAct as a reference/optimiser for reducers (after reading its licence), text-to-cad `cad` for checks only (telemetry off, ~1 GB cache), KiCad/ngspice/CalculiX via CLI.
4. Let Claude compute closed-form things itself; require a checker with pass/fail for anything geometric or electrical.

## Reproduction
```
cd $B   # this folder
uv venv --python 3.12 .venv && uv pip install -p .venv/bin/python mcp doit snakemake joblib
.venv/bin/python run_claude.py claude-haiku-5-5 "Call gear_ratio with teeth_in=12 teeth_out=60 and reply with just the number."   # uses mcp.json (regenerate with absolute paths)
(cd dag && PATH=$B/.venv/bin:$PATH $B/.venv/bin/python bench.py)       # doit/snakemake/joblib/own DAG
(cd bz && npm i @bazel/bazelisk && USE_BAZEL_VERSION=8.0.0 python3 ../bench_bz.py)   # see bench_bz.py
git clone --depth 1 https://github.com/singhaman1750/COMPAct.git work_compact; uv venv .venv-compact; uv pip install numpy matplotlib pandas requests
bwrap --ro-bind / / --dev /dev --proc /proc --tmpfs /tmp --bind work_compact work_compact --unshare-net --chdir work_compact -- .venv-compact/bin/python actOpt.py --motor U8_Lite --gb_type sspg --gr 6.5
uv pip install cad && CAD_TELEMETRY=off cad server start && CAD_TELEMETRY=off cad run knuckle_part.py   # downloads 240 MB kernel
~/.local/bin/agy -p "read-only: do not modify any files. <question>" --model gemini-4-neon-high --sandbox </dev/null
```
Winning scripts kept beside this file: `run_claude.py`, `knuckle_mcp.py`, `mcp.json`, `dag/mydag.py`, `dag/bench.py`, `bench_bz.py`, `knuckle_part.py`.
