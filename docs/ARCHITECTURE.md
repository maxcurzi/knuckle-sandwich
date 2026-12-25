# KnuckleSandwich: architecture and contract

KnuckleSandwich is a general-purpose engineering design tool. A brief goes in, an agent designs until every check holds, and what comes out can be
built: numbers, 3D parts, print and cut files, a parts list with prices, steps, and the evidence behind each claim. The engineer looks at it in the
studio, comments on anything, and gets back an explanation, a study, or a redesign as a variant next to the current design.

```
brief ──> asks (numbers a check can answer)
             │
             v
        design program ──quick──> checks, in milliseconds ──> search: thousands of versions
        (Python, sandbox)
             │ full
             v
        shapes, slow tools, parts, steps ──> checks of the house ──> build/<design>/<variant>/manifest.json ──> studio
             ^                                       │
             └── what fails, what the reviewer found ┘
```

| Folder | What it is |
|---|---|
| `knuckle/schema.py` | The contract. Everything that crosses a border is one of these models. Change it only by adding optional fields |
| `knuckle/engine.py` | The build graph: a stage runs again only when its inputs changed |
| `knuckle/store.py` | Designs, variants, comments, locks, asks and attempts on disk, and the building of a variant |
| `knuckle/kit/` | What a design program uses: the `d` object, materials, geometry, pictures, search. Runs inside the sandbox |
| `knuckle/tools/` | One adapter per engineering tool, each with textbook cases ([TOOLS.md](TOOLS.md)) |
| `knuckle/sandbox.py` | Runs programs that nobody has read yet: no network, no home folder |
| `knuckle/recipes/open/` | The default route: any design, written as a program ([DESIGNS.md](DESIGNS.md)) |
| `knuckle/recipes/joint/` | A fixed chain for motorised joints ([README](../knuckle/recipes/joint/README.md)) |
| `knuckle/agent/` | The agent, its tools, and the loop that does not give up ([AGENT.md](AGENT.md)) |
| `knuckle/server.py`, `knuckle/cli.py` | The same things over HTTP and on the command line |
| `studio/` | The web page: React, TypeScript, three.js |
| `library/` | Data with sources: materials, motors, hardware, the workshop |
| `designs/`, `build/` | Designs as they are kept in git, and what was built from them (not in git) |
| `bench/` | How the tools were chosen, with the failures |

## Principles
1. The agent does the designing, and picks the method that suits each sub-problem: search, equations, simulation, learning.
2. Use established tools first. If they fall short, extend open source, and write our own last.
3. Checks must be hard to cheat. Every design claim is a `Check` with a value, a limit, a method and a confidence.
   Estimates are labelled as estimates. A failing check is shown as failing: never hide it, and never "fix" it by loosening the limit.
4. There is one parameter set. No constant has a second copy.
5. Everything has an entity id (`part:web`, `param:web_mm`, `check:bending`, `req:load_kg`, `group:arm`, `block:arm.root`, `plot:sag`, `step:3`, `hazard:mains`) and `depends_on` links, so
   a comment on one thing can be followed to everything it touches.
6. The quick part of a design answers in milliseconds. Nothing reruns unless its inputs changed. Slow stages report progress.
7. Anything that has to be measured when the parts arrive is named as such.
8. A program that the agent wrote runs in the sandbox or not at all.

## The open recipe
| Stage | Does | Writes |
|---|---|---|
| `numbers` | Runs the quick part, and moves every param and ask by 2 % to see which results move with it | `numbers.json`, `checks.json`, `entities.json` |
| `model` | Runs the full part: shapes, slow tools, charts, pictures | `parts/*.step`, `*.stl`, `*.dxf`, `assembly.glb`, `charts.json`, `runs.json`, `views/*.png` |
| `papers` | The parts list, the steps, what to make | `bom.json`, `bom.csv`, `guide.json`, `making.json` |
| `pack` | Adds the checks of the house and puts it together | `manifest.json` |

The checks of the house: every ask is answered, parts don't share space, meshes are closed, the biggest part fits the printer, every bought part has a price, every part
appears in a step, and the quick and the full run agree.

## Variants, comments, studies
- A design lives in `designs/<name>/`: `design.toml` (brief, asks, params, locks), `program/` (the design itself), `programs/` (every program a variant or an attempt was built from),
  `attempts.json` and `threads.json`. A variant is a parent plus a set of changes, or plus another program.
- A comment is anchored to an entity (and optionally a 3D point or a plot coordinate). The agent answers with `explain`, `study` or `proposal`.
- A proposal builds a variant and shows a before/after table over `Manifest.metrics` and `checks`. Only the engineer accepts, rejects or locks.
- A study sweeps parameters through the quick stages and stores a table and a plot definition.
- The agent may leave `flag` comments for the engineer ("this friction value is an estimate, measure it").

## Studio (`studio/`)
React + TypeScript + three.js + Vite, served by FastAPI at a relative base path (it must work under `/knuckle/` behind a proxy and as static files).
It reads only `manifest.json` and artefacts, plus the API when present. Its pages follow the design: a design has the pages it has data for ([VIEWS.md](../studio/VIEWS.md)). It should look
confident and a bit punk, part industrial zine and part precision instrument, with the layered "sandwich" as the central visual idea. Its text uses plain words, without hype or invented numbers.

## Interface: studio data and API (base path is relative)
Static data: `data/index.json` = `[{design, title, head, kind?, variants: [{id, title, parent, created, status}]}]`; `data/<design>/<variant>/manifest.json` and
its files; `data/<design>/threads.json` (list of Thread); `data/<design>/attempts.json` (list of Attempt), `reviews.json` and `effort.json` (how the agent is doing); `data/<design>/studies/<id>.json`. The studio must work read-only from these alone.
With the server running:
```
GET  api/health                                  {agent: bool, version}
POST api/designs                {brief, recipe?} -> {design, job}     a new design from one prompt
POST api/designs/{d}/push       {text?}          -> {design, job}     send an open design back to work until it holds
GET  api/tools                                   the toolbox, and what is installed
POST api/designs/{d}/ask        {text, thread?, entity?, variant?} -> {job}   talk to the agent
POST api/designs/{d}/threads    {entity, anchor, variant, text}    -> Thread (the agent answers it; on a robot it is only kept)
POST api/designs/{d}/threads/{id}/messages {text}; PATCH api/designs/{d}/threads/{id} {status}
POST api/designs/{d}/variants/{v}/accept | /reject
POST api/designs/{d}/build      {changes: {"param:..": value, "req:..": value}} -> {job, variant}
POST api/designs/{d}/locks      {target, value, reason}; DELETE api/designs/{d}/locks/{target}
GET  api/events                 server-sent events: {type: stage|log|agent|thread|variant|study|job|search|attempt|effort, design, variant, job, ...}
```
Study file: `{id, title, question, entity, params:[{id,values}], columns:[{key,label,unit}], rows:[...], best, note, seconds, evaluated}`.

### Designs made elsewhere
Anything that writes a valid `manifest.json` can be shown and discussed in the studio. `kind` in the manifest and in the index says what it is: `open`, `joint` or `robot`.
A robot brings its own requirements as `asks` (label, unit, what was wanted, which check answers it), because the joint's `Requirements` do not fit it, and `layout.json` may
hold `mass_g` per layer, which sets the height of the slabs. `robots/dentist/studio.py` is the example: it puts names, meanings and dependencies to the numbers of
`params.toml` and of the robot's own simulations, and adds the design next to the joints in `build/`.
Such a design can be commented on, but the agent does not answer for it and nothing is built or locked: a comment is kept in `designs/<name>/threads.json` and stays
`open` until somebody works through it. Set `KNUCKLE_HOME` to a folder of its own to keep comments and builds out of the checkout.

## Easy to assemble, easy to repair (owner's requirement, 2026-12-23: "it's gonna break, a lot")
A design is not finished until its repair is designed. This applies to everything that moves, wears or can be dropped.
1. Whole modules come out quickly on connectors, without desoldering. Anything soldered sits on one module that is swapped as a unit.
2. Cheap parts break first: give each load path one weak, quick-to-print part (a fuse) that protects motor, bearings and electronics.
3. Keep the tools and screw types few. The target is one or two hex keys and at most three screw lengths per module. Use metal inserts or nuts wherever a
   screw is removed more than once, and no glue on parts that wear.
4. The parts most likely to fail (gears, output, cables, encoder) come out without taking the rest apart.
5. Parts must be impossible to assemble wrong: keyed parts, engraved part names and arrows, connectors that only fit one way.
6. For every part the system lists likely failures, symptoms, how to confirm, steps and minutes to replace, print time, price, and the spare to keep.
Checks (`check:repair.*`): minutes and screws to replace each likely-to-fail part, number of tools, number of screw types, parts glued or soldered in place,
print time of the sacrificial parts. `guide` also writes `repair.json`; the studio gets a "What broke?" entry that starts from the symptom.

## Working rules for builders
- Other work runs on the same machine. Kill nothing you did not start.
- Temporary files go to `$TMPDIR` under `/var/tmp`, never `/tmp` (small RAM disk). `export TMPDIR=$PWD/.cache/tmp`.
- Python: `uv run ...` in this repo. To add a dependency: `flock .uvlock uv add <pkg>`. Never pip install outside a venv. No sudo.
- Edit only the files you own. If you need a change elsewhere, put it in your report.
- Text that people read follows [WRITING.md](WRITING.md).
- No git commits, no pushes, no accounts, no purchases, nothing sent to the printer.
- No personal names or details in code, UI, metadata or web requests.
- Tests in `tests/test_<area>.py`, quick ones under 30 s in total; mark slow ones `@pytest.mark.slow`.
- Finish by running your stage for real, looking at the result (render images and view them), and reporting measured numbers, failures and doubts.
