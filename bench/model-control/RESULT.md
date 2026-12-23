# bench-model-control: modelling, control design, FMU, embedded C, firmware

Run 2026-12-23 on the workstation. Load average was 60-150 the whole time (other people's builds), so every time below is inflated and noisy.
Timings are best of 3 unless marked "1 run". Numbers are from runs I did; anything else is marked CLAIM or ESTIMATE.

Task model (`modelica/Joint.mo`, 50 lines): PMSM q-axis (R(T), L, Ke), two-inertia with compliance (k, c) and smoothed
backlash (0.5 deg), smoothed Coulomb + viscous friction on both sides, two-node thermal (winding, housing), 7 states,
inputs vq and tau_ext. Reference "truth" = same equations in scipy Radau, rtol 1e-10 (`direct_py.py`, 7 s).

## Environment findings
- `docker ps`: permission denied (user is not in the docker group), so the OpenModelica docker image was NOT used. I downloaded the
  official OpenModelica 1.27.2 noble .debs (omc, libomc, libomcsimulation, omc-common) plus omniORB 4.3 libs from Ubuntu and ran
  `dpkg -x` into the bench folder (no root). It runs natively. The Modelica Standard Library is not in those 4 debs, so the model
  uses plain equations (no MSL components). Needs `LIBRARY_PATH` symlinks for -llapack/-lblas (see `env.sh`, `linklibs/`).
- Julia is not installed. ModelingToolkit.jl/Dyad: NOT RUN (Julia download + precompile judged well over the 15 min budget).
- acados, TFLite-Micro: NOT RUN (acados needs a C build + tera renderer; TFLite-Micro needs the TensorFlow toolchain). No numbers.
- pymoca 0.12.0 + casadi 3.8.2: installed, FAILED on `transfer_model` (`AttributeError: 'MX' object has no attribute '__div__'`).

## Results table

| candidate | version | licence | ran? | time (load) | quality | agent-friendliness | verdict |
|---|---|---|---|---|---|---|---|
| OpenModelica (native, from .deb) | 1.27.2 | OSMC-PL 1.2 or GPL-3 (from the copyright file in the deb) | yes | translate+C compile+sim 3.39 s total (frontend 0.01, backend 0.05, clang 2.1, sim+CSV 1.1), load ~70. FMU export linux64: 12.4 s wall (load ~100). FMU linux64+win64: 31 s | vs scipy ref: rel RMS <= 7e-8 per signal (dassl, tol 1e-8). FMU validates (FMPy: no problems). FMU contains a real win64 DLL | Equations as text, 50 lines, errors are readable. Gotchas: no MSL here, link flags, noisy build logs, cmake FMU path rejects the `x86_64-w64-mingw32` platform string without docker (use `--fmuCMakeBuild=false`, deprecated) | WINNER for the reference model and for FMU export of equation-level models |
| claude-direct, Rust (one source) | rustc 1.x stable, no crates | n/a (own code) | yes | native 3 s sim (300k RK4 steps): 0.078 s (load ~100). rebuild 7.5 s. FMU build+validate: ~20 s | vs scipy ref: rel RMS 1e-7 .. 5e-6 (RK4 dt 10 us); vs OpenModelica: same (phim 2.7e-6 rad, iq 3.6e-6 A RMS). FMU validates after fixing a bug the validator caught (missing UnitDefinitions). WASM 33.8 KB, bit-identical final state to native | 80 lines model + 108 lines hand-written FMI2 + 21 main. Claude wrote all of it first time except the unit bug. Fixed step, no events, no symbolic tools, but fully controllable | WINNER for runtime: one source gives native, FMU linux64+win64, WASM |
| scipy / numpy direct | scipy 1.18.1, numpy 2.5.5 | BSD | yes | 6.95 s (Radau 1e-10, load ~100) | is the reference | trivial | use as ground truth only |
| python-control | 0.10.2 | BSD-3 | yes | design script 1-2 s | c2d, dlqe, margin, frequency_response, pade all worked; margins below | good API, two traps (see pitfalls) | WINNER for margins/Bode/observer gain |
| CasADi codegen | 3.8.2 | LGPL-3+ | yes | gen+gcc 1 s | generated C (464 lines, 7 KB .text x86, 3.8 KB .text xtensa) gives identical SIL metrics to hand C (double precision) | works, but SX gives double math: slow on ESP32-S3 (soft double) | usable; hand C is smaller and float |
| plain C written by Claude | gcc, xtensa gcc 15.2 | n/a | yes | 10-14 ns/step native x86 (load ~80) | 1072 B text on S3; float32 vs python float64 closed loop RMS 6e-6 rad | 42 lines, no libm, gains from generated header | WINNER for the controller |
| Drake | 1.60.0 (pip) | BSD-3 core, "various" | yes | RK3 acc 1e-6: 1.62 s; 1e-9: 8.16 s; implicit Euler 1e-6: 60 s (1 python LeafSystem, python callback dominates) | RK3 rel RMS 1e-7..1e-9 vs ref | easy for simulation; no FMU export, no codegen | skip for this job |
| pythonfmu | 0.7.0 | MIT | yes | FMU 4.87 s for 3 s sim (1 run, load ~100; Python RK4 per doStep) | same numbers as Rust FMU. FMPy validate FAILS: "InitialUnknowns does not contain expected set of variables" | needs a Python interpreter on the target; FMU contains Linux/Win launchers, not the model | skip |
| FMPy as validator/runner | 0.3.32 | not checked (metadata empty) | yes | 0.5 s/3 s sim for Rust FMU, 0.87 s OMC FMU (open loop) | caught the Rust FMU's unit bug | `fmpy.validation.validate_fmu` returns a list | WINNER as validator |
| SimpleFOC (Arduino-FOC) on ESP32-S3 | 2.4.0, espressif32 9.0.0, arduino core 4.0 via PlatformIO 6.2.0 | MIT (CLAIM, not checked) | yes after a workaround | first build (toolchains download) 251 s FAILED, second 69 s OK | builds: RAM 23.6 KB (7.2%), flash 295 KB (8.8%) | default build fails: `mcpwm_private.h` needs `SOC_MCPWM_TIMERS_PER_GROUP`. Workaround `-DSIMPLEFOC_ESP32_USELEDC` (LEDC PWM instead of MCPWM) | works with workaround |
| Claude C controller + 32-32-32-4 MLP on S3 | same toolchain | n/a | yes | build 22 s | RAM 22.7 KB, flash 282 KB (Arduino baseline dominates) | loop-time self-test sketch written (`fw/src_ctrl/main.cpp`), not run: no hardware | OK |
| emlearn | 0.23.2 | not checked (metadata empty) | yes (needs `setuptools` in the venv on py3.12) | native 2.1 us vs plain C 1.2 us per inference (best of 3, load ~80, very noisy: 1.2-4.8 us) | max abs diff vs sklearn 5.6e-6 (emlearn), 6e-7 (plain C) | `emlearn.convert(...).save()` | plain C is smaller (9.2 KB vs 10.6 KB text on S3) and no dependency |
| ModelingToolkit/Dyad, acados, TFLite-Micro | n/a | n/a | NOT RUN | n/a | n/a | n/a | no result |

## Key numbers

Open loop (same analytic input, 3 s), relative RMS vs scipy reference: OpenModelica 4e-9..7e-8, Rust RK4 1e-7..5e-6, Drake RK3(1e-6) 1e-7.
OpenModelica vs Rust direct RMS: phim 2.7e-6 rad, phil 1.5e-7 rad, wm 2.3e-5 rad/s, wl 7.8e-6 rad/s, iq 3.6e-6 A, Tw 3.7e-8 K.
FMU runs (inputs ZOH at 100 us, FMPy): both FMUs rel RMS <= 1.2e-3 vs reference, and identical to each other; the error is the ZOH input, not the models.

Closed loop SIL (embedded C controller <-> FMU, 10 kHz, 14-bit encoder quantisation, quintic 0.5 rad move, 0.3 N m load step at 1.5 s, second move to -0.2 rad):
- Rust FMU vs OpenModelica FMU, same C controller: RMS phil 1.5e-5 rad, iq 2.3e-3 A, vq 2.2e-3 V.
- C float32 vs python float64 controller: RMS phil 6e-6 rad. CasADi-generated C gives the same metrics to 3 digits.
- 30000 SIL steps: Rust FMU 0.98 s, OpenModelica FMU 7.1 s (FMPy overhead included, load ~100).
- Performance of this first-cut tuning: move tracking error after the move 1.5 mrad, peak 3.1 mrad, load-step peak 22.6 mrad, error at the end 2.8 mrad,
  peak current 0.49 A, winding temperature rise 0.006 K (thermal path not stressed). A disturbance observer fed back into the current (gain 1) made the
  hold state hunt (error 60-177 mrad) because of Coulomb friction + backlash, so it is switched off (DHAT=0); only the observer's velocity estimate is used.

Margins (python-control, discrete 1 kHz loop at the plant input iref, observer + velocity PI + position P, current loop modelled with 1.5 Ts delay):
phase margin 32.8 deg at 4.8 Hz, lower gain margin -20 dB (conditionally stable: integrators), upper gain margin 30 dB, observer poles max |z| 0.82, closed loop stable.
Current loop (600 Hz design): GM 8.9 dB, PM 57.6 deg. Bode plot: `bode.png`. These margins are for the linear model without backlash and friction.

Windows binary in an FMU:
- Rust direct: yes, `x86_64-pc-windows-gnu` + `x86_64-w64-mingw32-gcc` linker gives `binaries/win64/knuckle.dll` (PE32+, 1.2 MB, 34 fmi2 symbols); FMU contains linux64 + win64.
- OpenModelica: yes, `platforms={"x86_64-linux-gnu","x86_64-w64-mingw32"}` with `--fmuCMakeBuild=false` gives linux64 .so + win64 .dll (PE32+, imports only KERNEL32 and msvcrt), validates in FMPy.
- Not tested: actually loading either DLL in Simulink or Wine (no Wine installed). The Simulink import itself is not tested; the FMUs are FMI 2.0 CS and pass FMPy's validator.

Firmware loop-time: no hardware, so no measurement. ESTIMATE only: ctrl.c fast tick is ~15 float ops, slow tick (1 kHz) ~80 flops; at ~3 cycles per flop on the S3 FPU this is under 2 us per slow tick and well under 1 us per fast tick at 240 MHz; MLP 2176 MACs ~ 30 us. Run `fw/src_ctrl/main.cpp` on a board to replace this estimate.

## Decision on "established tools vs Claude does it directly"
- Use OpenModelica where a modelling language earns its keep: equation-level multi-domain models, a reference solver with error control, and FMU export with a real Windows binary. It cost nothing to install without docker.
- For the shipped joint plant, controller and firmware, Claude writing the maths directly was faster and smaller than any tool: 80 lines of Rust gave native, FMU (linux+win) and WASM from one file, agreeing with OpenModelica to 5e-6 relative.
- Control design: python-control is the right tool (dlqe, margin, Bode); writing Kalman and margin code by hand would be wasteful.
- Embedded C: write it directly in plain C (42 lines, 1 KB). CasADi codegen is correct but emits double precision (software float on ESP32-S3).
- Always run FMPy's validator: it caught a real bug in the hand-written FMU.

## Reproduce
```
B=scratch/bench-model-control; cd $B
uv venv --python 3.12 .venv && . .venv/bin/activate
uv pip install numpy scipy control casadi fmpy pythonfmu pymoca matplotlib drake wasmtime emlearn scikit-learn setuptools
# OpenModelica without docker/root: download from https://build.openmodelica.org/apt/pool/contrib-noble/ the 4 debs
#   libomc_1.27.2-1_amd64 libomcsimulation_1.27.2-1_amd64 omc-common_1.27.2-1_all omc_1.27.2-1_amd64
# and libomniorb4-3t64 + libomnithread4 (4.3.x) from archive.ubuntu.com; dpkg -x each into $B/omc ; then:
. ./env.sh      # sets LD_LIBRARY_PATH, PATH, LIBRARY_PATH (linklibs/ has liblapack.so, libblas.so symlinks)
python direct_py.py                                   # reference ref_scipy.csv
(cd modelica && omc run_sim.mos)                      # translate+compile+simulate, JointTest_res.csv
(cd modelica/fmu && omc fmu.mos)                      # Joint_omc.fmu (linux64)
(cd modelica/fmu_win && omc --fmuCMakeBuild=false fmu_win.mos)   # linux64+win64 FMU
./mkfmu_rust.sh                                       # Knuckle_rs.fmu (linux64+win64)
cargo_target/release/knuckle_sim rs_out.csv           # native direct sim
python compare.py                                     # RMS tables
python fmu_openloop.py Knuckle_rs.fmu ; python fmu_openloop.py modelica/fmu/Joint_omc.fmu
python design.py                                      # gains.json, ctrl/gains.h, bode.png, margins.json
gcc -O2 -std=c99 -shared -fPIC -o ctrl/libctrl.so ctrl/ctrl.c
python sil.py Knuckle_rs.fmu c ; python sil.py modelica/fmu/Joint_omc.fmu c ; python sil.py Knuckle_rs.fmu py ; python casadi_gen/gen.py && python sil.py Knuckle_rs.fmu cas
python drake_joint.py ; (cd pyfmu && pythonfmu build -f knuckle_py.py -d .)
(cd fw && pio run -e xiao_esp32s3 && pio run -e knuckle_ctrl)   # needs -DSIMPLEFOC_ESP32_USELEDC (already in platformio.ini)
(cd mlp && python mlp.py && gcc -O2 -I$(python -c "import emlearn;print(emlearn.includedir)") bench.c mlp_plain.c -o bench -lm && ./bench)
cd knuckle_rs && cargo build --release --lib --target wasm32-unknown-unknown   # WASM, 33.8 KB
```

## Pitfalls
- Docker is not usable by this user; OpenModelica works from extracted debs.
- OMC 1.27 FMU `platforms={"x86_64-linux-gnu",...}` fails with "Unknown/unsupported platform ... for CMake FMU build" unless `--fmuCMakeBuild=false` (deprecated Makefile path).
- SimpleFOC 2.4.0 + espressif32 9.0.0 default build fails (MCPWM macros); add `-DSIMPLEFOC_ESP32_USELEDC`. First PlatformIO build downloads ~1.3 GB of toolchains (4 min).
- python-control `dlqe` returns the predictor gain (eig(A-LC)); multiplying by A again gave an unstable observer. `margin()` on a conditionally stable loop returns a lower GM below 1 (negative dB).
- ctypes `CDLL` caches by path: reloading a rebuilt .so with the same filename silently reuses the old one (made a whole tuning grid look identical).
- A disturbance observer feeding its estimate back into the current is positive feedback at standstill with Coulomb friction; the loop hunts.
- Hand-written FMI: `modelDescription.xml` units must be declared in UnitDefinitions (FMPy flagged it); wasm test writes into linear memory at 1 MiB (hack, fine for a smoke test).
- emlearn on Python 3.12 needs `setuptools` (distutils). pythonfmu 0.7.0 FMUs fail FMPy validation (InitialUnknowns).
- Open-loop RK4 with the input sampled at the start of each step gave 1e-4 relative error; evaluate the input at the stage times.

## Files (all under the bench folder)
RESULT.md, modelica/Joint.mo, modelica/JointTest.mo, knuckle_rs/ (model.rs, fmi2.rs, main.rs), mkfmu_rust.sh, design.py, ctrl/ctrl.c, ctrl/ctrl.h, ctrl/gains.h,
ctrl_ref.py, casadi_gen/gen.py, ctrl_casadi.py, sil.py, tune_grid.py, compare.py, fmu_openloop.py, drake_joint.py, pyfmu/knuckle_py.py, mlp/mlp.py, mlp/mlp_plain.c,
fw/platformio.ini, fw/src/main.cpp, fw/src_ctrl/main.cpp, bode.png, margins.json, Knuckle_rs.fmu, modelica/fmu/Joint_omc.fmu, modelica/fmu/Joint_omc_win.fmu.

Note: the GTX 1060 on the GPU PC was not used; nothing in this discipline needs a GPU (the MLP policy is 2176 MACs).
