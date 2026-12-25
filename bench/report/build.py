"""Builds the tool bake-off page: bench/report/index.html from template.html, boards.json, curves.json and timings.json.

Numbers come from bench/results.json and bench/*/RESULT.md. timings.json holds the re-timed runs (one at a time on a calmer
machine) and wins over the first timings when an entry exists.
"""
import json
from pathlib import Path

H = Path(__file__).parent
T = json.loads((H / "timings.json").read_text()) if (H / "timings.json").exists() else {}
CURVES = json.loads((H / "curves.json").read_text())
FIRST = {  # seconds, best run of the first round, machine busy
    "pcb.freerouting": 15.3, "pcb.own": 3.9, "cad.gearworks": 9.5, "cad.own_mesh": 4.7, "cad.own_step": 10.5, "fea.ccx": 7, "fea.skfem": 17.5, "fea.fenics": 6.8,
    "fea.jaxfem": 30.6, "model.rust": 0.078, "model.openmodelica": 3.39, "model.scipy": 6.95, "model.drake": 1.62,
}
t = lambda k: (T.get(k) or {}).get("best") or FIRST[k]
dag = T.get("dag.all", {}).get("rows") or {"own": [.32, .09, 1, 0], "doit": [.45, .15, 1, 10], "joblib": [.47, .17, 1, 0], "snakemake": [3.5, 1.5, 7, 10], "bazel": [15.5, 1.27, 1, 10]}
O, E = "own", "tool"
ax = lambda name, short, worst=None, best=None, **k: dict(name=name, short=short, worst=worst, best=best, **k)
it = lambda name, kind, v, pick="": dict(name=name, kind=kind, v=v, pick=pick)

rounds = [
    dict(title="Routing the board", verdict="Freerouting wins, because it still finishes when the rules get tight.",
         why="The board is a printed disc with channels for wire, so tracks are 0.7 mm wide and every change of side costs a hole and a solder joint. The 200-line router Claude wrote is about four times faster and just as clean with a 0.45 mm gap between wires. With a 0.8 mm gap it found no solution in more than 7 minutes. Freerouting routed that board too.",
         axes=[ax("Time to route", "Time", 60, 2, log=1, fmt="# s"), ax("Routed, normal rules", "Normal|rules", 0, 100, fmt="#%"), ax("Routed, tight rules", "Tight|rules", 0, 100, fmt="#%"),
               ax("Rule errors", "Rule|errors", 112, 0), ax("Extra holes", "Extra|holes", 7, 0), ax("Wire length", "Wire", 700, 500, fmt="# mm")],
         items=[it("Freerouting 2.6", E, [t("pcb.freerouting"), 100, 100, 0, 0, 565], "Main router"), it("Own grid router", O, [t("pcb.own"), 100, 0, 0, 0, 556], "Backup"), it("tscircuit", E, [26.7, 100, None, 112, 7, 520])],
         boards=[dict(id="freerouting", name="Freerouting", note="565 mm of wire, no extra holes, no errors"), dict(id="own", name="Own grid router", note="556 mm, no extra holes, no errors"),
                 dict(id="tscircuit", name="tscircuit", note="520 mm, 7 extra holes, 112 rule errors"), dict(id="hard", name="Freerouting, tight rules", note="606 mm, no extra holes, no errors")],
         note="KiCad's own rule checker judged every board. It also caught a mistake that Claude's checker missed: pin 1 has a square pad. tscircuit ignored our gap and hole sizes and used slightly different pads, so its board is not an exact twin."),
    dict(title="Cutting the gears", verdict="Claude's own gear maths wins, with a library as the second opinion.",
         why="The herringbone gears come from the same equations either way. Writing them directly makes the play between teeth an exact input and covers cycloidal discs, which no library we found can draw. The library needed fewer lines and agreed with the result, so it stays as a cross-check.",
         axes=[ax("Whole run, one gear set", "Time", 30, 2, log=1, fmt="# s"), ax("Herringbone set with ring", "Planetary|set", yes=1), ax("Cycloidal gears", "Cycloidal", yes=1), ax("Exact CAD file (STEP)", "STEP|file", yes=1), ax("Overlap between teeth", "No|overlap", 1, 0, fmt="# mm³"), ax("Lines to write", "Short", 150, 20)],
         items=[it("Own maths, mesh", O, [t("cad.own_mesh"), 1, 1, 0, 0, 93], "For printing"), it("Own maths, build123d", O, [t("cad.own_step"), 1, 1, 1, 0, 119], "For CAD files"), it("py_gearworks", E, [t("cad.gearworks"), 1, 0, 1, 0, 31], "Cross-check")],
         note="Overlap was checked in four positions of a full mesh cycle. bd_warehouse was tried for gears and could not make a ring or a herringbone, but it supplies the bearings and screws."),
    dict(title="Simulating it fast", verdict="For one joint, plain equations beat every physics engine by 10 to 100 times.",
         why="Training needs millions of steps. A general engine carries machinery for contacts and long chains that a single joint never uses. All of them, ours included, gave the same motion error at the same step size, about 0.064 rad against a reference ten times finer.",
         bars=[dict(name="Own, JAX", kind=O, v=3.5e6, text="2.9 to 4.0 M"), dict(name="Own, Rust, 8 threads", kind=O, v=2.93e6, text="2.9 M"), dict(name="Own, Rust, 1 thread", kind=O, v=2.47e6, text="2.5 M"), dict(name="Own, numpy", kind=O, v=1.23e6, text="1.2 M"),
               dict(name="Own, Rust in the browser", kind=O, v=1.21e6, text="1.2 M"), dict(name="MuJoCo Warp, GTX 1060", kind=E, v=2.33e5, text="233,000"), dict(name="MuJoCo, 8 threads", kind=E, v=5.9e4, text="28,000 to 59,000"),
               dict(name="MJX on the processor", kind=E, v=3.48e4, text="34,800"), dict(name="Newton on the processor", kind=E, v=2.88e4, text="28,800"), dict(name="MuJoCo Warp on the processor", kind=E, v=1.77e4, text="17,700")],
         base=3000, note="Control steps per second over all copies, 4,096 joints at once (16,384 on the graphics card). Each step holds ten physics steps. The scale is logarithmic. These came from the first round on a busy machine, so only large gaps mean anything. MuJoCo stays in the pipeline as an independent referee, and it will drive the walking robot, where contacts matter."),
    dict(title="Learning to swing up", verdict="On the finished joint, the own Rust trainer needs 7 to 9 seconds. Stable-Baselines3 got there once in three tries, after 202 seconds.",
         why="Both trainers got the same simulated joint, network size, settings and exam: swing a hanging arm upright and hold it, with a payload too heavy to simply lift. The own trainer plays about 2.3 million steps per second against 0.1 million, because playing and learning both stay in compiled code. It also has two advantages built for this task: while training, its critic sees the true friction and payload, and it adjusts its step size by itself.",
         curves=CURVES, note="Three random starts each, success on 1,024 unseen joints, exams not counted in the time. Seven settings were tried for Stable-Baselines3, and an expert might find a better one. On the easier task of the first round it was the other way round: once the machine was quiet, Stable-Baselines3 passed 95% in 25 s and the first own trainer, written in JAX, needed 39 s. An earlier version of this page said that Stable-Baselines3 never got there. That was the busy machine, not the library."),
    dict(title="Modelling the joint", verdict="Two winners: OpenModelica as the reference, own Rust code as the part that ships.",
         why="OpenModelica takes readable equations and exports a model that Simulink can import. The Rust version gives the same answer from one source file on Linux, Windows and in the browser. Each checks the other, and the pipeline compares both with MuJoCo in every build.",
         axes=[ax("Time for 3 s of motion", "Time", 10, .02, log=1, fmt="# s"), ax("Error against the reference", "Accuracy", 1e-3, 1e-8, log=1), ax("Valid exchange file (FMU)", "Valid|FMU", yes=1), ax("Windows version", "Windows", yes=1), ax("Runs in a browser", "Browser", yes=1)],
         items=[it("Own Rust", O, [t("model.rust"), 5e-6, 1, 1, 1], "Ships"), it("OpenModelica", E, [t("model.openmodelica"), 7e-8, 1, 1, 0], "Reference"), it("Drake", E, [t("model.drake"), 1e-7, 0, 0, 0]), it("pythonfmu", E, [4.87, 5e-6, 0, 0, 0])],
         note="OpenModelica's time includes compiling the model. The validator, FMPy, found a real units mistake in the Rust export. Loading the Windows files in Simulink itself has not been tried."),
    dict(title="Checking the stress", verdict="CalculiX wins: within 1% and simple to automate.",
         why="Closed formulas are instant and good enough to reject a bad idea. They missed the bending of a bolted arm by 22% and the stress at a gear root by 44%. Their simplest heat estimate said 45 °C where the full model says 130 °C, which would have softened the motor mount.",
         axes=[ax("Time, printed arm", "Time", 60, .5, log=1, fmt="# s"), ax("Bending error", "Bending", 40, .1, log=1, fmt="#%"), ax("Stress error", "Stress", 40, .05, log=1, fmt="#%"), ax("Heat error", "Heat", 100, .3, log=1, fmt="#%")],
         items=[it("CalculiX", E, [t("fea.ccx"), .8, .8, .6], "Used"), it("FEniCSx", E, [t("fea.fenics"), .47, .06, None]), it("scikit-fem", E, [t("fea.skfem"), .3, 1.1, .7]), it("jax-fem", E, [t("fea.jaxfem"), .77, None, None]), it("Closed formulas", O, [.00005, 22, 9, 5.6], "Filter")],
         note="Errors are against a much finer mesh. scikit-fem's bending and stress errors and all heat errors come from a 3 mm mesh, the rest from 4 mm. Closed formulas show their better heat model. With four threads CalculiX gave one silently wrong answer in 12 runs under load, so the pipeline runs it on one thread and checks that the forces balance."),
    dict(title="Rebuilding only what changed", verdict="Our own 37-line cache wins: it reruns the least, and undo is free.",
         why="Renaming a gear label should rerun one step, and undoing a change should rerun none. Only our own cache and joblib restore old results, and joblib does not know the order of the steps.",
         axes=[ax("First build", "First|build", 30, .2, log=1, fmt="# s"), ax("Nothing changed", "Nothing|changed", 3, .05, log=1, fmt="# s"), ax("Steps rerun after a cosmetic change", "Cosmetic|change", 10, 1), ax("Steps rerun after undo", "Undo", 10, 0)],
         items=[it("Own cache", O, dag["own"], "Used"), it("joblib", E, dag["joblib"]), it("doit", E, dag["doit"]), it("Snakemake", E, dag["snakemake"]), it("Bazel", E, dag["bazel"])],
         note="A toy pipeline with ten steps of about 30 ms, so the times show each tool's own overhead. The version in the project has since grown past 37 lines."),
]
score = [
    dict(kind=E, job="Board routing", win="Freerouting", why="Finishes tight boards. Own router as backup."),
    dict(kind=E, job="Board checking", win="KiCad", why="The judge has to be independent."),
    dict(kind=O, job="Gears", win="own maths", why="Exact play, and the only route to cycloidal discs."),
    dict(kind=O, job="Fast simulation", win="own Rust", why="10 to 100 times faster for one joint."),
    dict(kind=O, job="Training", win="own Rust trainer", why="7 to 9 s, three times out of three."),
    dict(kind=E, job="Reference model", win="OpenModelica", why="Readable equations, checked export."),
    dict(kind=E, job="Control margins", win="python-control", why="Standard analysis, nothing to gain by rewriting it."),
    dict(kind=O, job="Motor controller code", win="plain C", why="42 lines and 1 KB on the chip. Same results as generated code."),
    dict(kind=E, job="Stress and heat", win="CalculiX", why="Within 1% of a much finer mesh."),
    dict(kind=O, job="Rebuild cache", win="own cache", why="Undo costs nothing."),
]
skipped = [
    ("KiCadRoutingTools, small CAD repositories, FeaGPT", "Small third-party code may only run in a container here, and none was available."),
    ("Brax, skrl, rsl_rl, CleanRL, PufferLib, SBX", "Training scripts were written for some, but no valid run was finished."),
    ("Genesis", "Not attempted."), ("atopile", "Needs an account to pick parts."), ("Zoo Text-to-CAD", "A closed cloud service that needs an account."),
    ("CadQuery with cq_gears, OpenSCAD with BOSL2", "Could not be installed under the rules of the test."), ("sfepy, Elmer, pymoca", "Installation or import failed."),
    ("Julia ModelingToolkit, acados, TFLite-Micro", "Setup was judged too long for this round."),
]
n = sum(1 for k in FIRST if (T.get(k) or {}).get("best"))
timing = (f"{n} of the {len(FIRST)} main timings were repeated one at a time on a calmer 24-thread workstation, and the best run is shown. The speeds under Simulating it fast and the times of tscircuit, pythonfmu and Bazel are from the first round on a busy machine, so read those roughly."
          if n else "All times were taken on a 24-thread workstation while other builds were running, so they are pessimistic and small gaps are ties. Accuracy, errors and yes or no answers do not depend on load.")
D = dict(lead="Claude's own code won five jobs, established tools won five.",
         pattern="The split has a pattern. Own code wins where the problem is small and fully known: one joint, one kind of gear, one controller. Established tools win where the problem can surprise you, such as a crowded board or an odd shape, and most of the judges here are established tools too: KiCad, FMPy and MuJoCo.",
         score=score, rounds=rounds, skipped=skipped, timing=timing + " On every spider, further out is better, and a dashed ring marks something that was not measured.",
         tracks=json.loads((H / "boards.json").read_text()))
(H / "index.html").write_text((H / "template.html").read_text().replace("/*DATA*/null", json.dumps(D, ensure_ascii=False, separators=(",", ":"))))
print("index.html", (H / "index.html").stat().st_size // 1024, "KB,", n, "timings repeated")
