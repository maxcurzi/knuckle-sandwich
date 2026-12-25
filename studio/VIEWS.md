# Building a view for the studio

A view is one folder. Drop it in and the studio finds it; there is no list to edit.

```
studio/src/views/<name>/index.tsx     default-exports defineView({...})
studio/src/views/<name>/*             everything else you need, including your own .css
```

```tsx
// studio/src/views/electronics/index.tsx
import { lazy } from "react";
import { defineView } from "../../kit";
export default defineView({
  id: "electronics",                     // the folder name; also the address: #/<design>/<variant>/electronics
  title: "Circuit",                      // the tab, one or two plain words
  layer: "board",                        // which slab opens it, see the table
  order: 1,                              // first tab of the layer = what a click on the slab opens
  needs: ["electronics.json"],           // missing file: the shell says "not built yet" instead of opening you
  component: lazy(() => import("./View")),
  // fill: true                          // you get the whole area, without a sheet of paper, and handle scrolling yourself
  // lead: "…"                           // only for tools without a layer: one sentence under the big title
});
```

Import everything from **`../../kit`**. It re-exports all of the below with types. Do not reach into other folders, and do not edit
files outside your own folder: if something is missing from the kit, say so in your report.

See every piece live at `#/<design>/<variant>/kit`.

## Layers

| `layer` | Slab | Physical layer | Views that belong here |
|---|---|---|---|
| `load` | Swing | Arm and payload | physics, live simulation |
| `output` | Strength | Output flange and bearing | strength: stress, what breaks first |
| `reducer` | Gears | Gearbox | mechanics, sizing, Pareto |
| `motor` | Control | Motor | control loops, heat |
| `board` | Wiring | Circuit carrier | electronics, wires |
| `bay` | Brain | Electronics bay | firmware, learning |
| `cap` | Build | Rear cap | printing, parts list, assembly guide |

The table is for a joint. A design can also be a **robot** (`"kind": "robot"` in its manifest and in `data/index.json`); then the same seven slabs carry other words:

| `layer` | Slab | Part of the robot | Its view |
|---|---|---|---|
| `load` | Pull | Corkscrew and its motor | `pull` |
| `output` | Strength | Lift tower and foot | `forces` |
| `reducer` | Lawn | Weed bin and paddle | `lawn` |
| `motor` | Balance | Chassis and wheels | `balance` |
| `board` | Battery | Battery and its contacts | `battery` |
| `bay` | Aim | Camera and boards | `aim` |
| `cap` | Build | Shell and bumper | `plates` |

A view says which kind it is for with `kind: "robot"` or `kind: "any"`; without it, it is for joints. Words, colours, id rules, the numbers on the slabs and what the bars
at the edge say are in one file per kind in `src/data/kinds/`. The shell, the stage and the skins read them there (`KIND`) and do not ask which kind it is. Another kind of machine needs

- its file in `src/data/kinds/`, and its name in `KindId` (`src/data/kinds/types.ts`) and in `KINDS` (`src/data/layers.ts`);
- the same name in `kind` of the manifest (`knuckle/schema.py`, then `npm run types`);
- its shouts, one per slab, in `words` (`src/skins/types.ts` and the `skin.ts` of every skin), which its file points at with `shouts`;
- its views, each with its `kind`. `src/views/registry.ts` is the one place that compares kinds: a view of another kind is never listed, and an address that names one opens the same slab instead.

## Open designs

A design of kind `"open"` can be anything: a pump, a lamp, a desk machine. Its slabs are not in the code. The program that is the design names one to six groups
(`d.group("drive", "Belt drive", word="Drive")`), each group is a slab, and **Build** is always the last one. So there are two to seven slabs, and their words, facts
and heights come from the manifest. A program that names no group gets one slab, "Design", for everything.

A view for open designs is registered in one of two ways:

```tsx
// stands on the slab of EVERY group, as a tab
export default defineView({ id: "charts", kind: "open", layer: "groups", title: "Charts", order: 2, needs: ["charts.json"],
  when: (m, group) => m.entities.some((e) => e.id.startsWith("plot:") && e.group === group?.key),      // no tab where there is nothing to show
  component: lazy(() => import("./View")) });

// stands once, on Build
export default defineView({ id: "making", kind: "open", layer: "cap", title: "Put it together", order: 1, needs: ["guide.json"], component: lazy(() => import("./View")) });
```

| | |
|---|---|
| `layer: "groups"` | one tab on every group's slab. The view is mounted once for each slab, with its own address `#/<design>/<variant>/<slab>.<id>`, for instance `output.charts` |
| `layer: "cap"` | one tab on Build |
| `when(manifest, group)` | optional: `false` takes the tab away. `group` is `null` on Build |
| `order` | the lowest number is the tab that a click on the slab opens. Without any view the slab opens "All numbers" |
| `kind: "any"` | also for joints and robots; such a view is filed by a fixed slab, and an open design that does not have the slab does not list it |

Inside the view, `useGroup()` says which group is on screen. It is `null` on Build, on the overview, and for a joint or a robot:

```tsx
const group = useGroup();                       // GroupHere | null
group.key, group.title, group.word, group.does  // as the program wrote them
group.layer                                     // the slab: group.layer.id is the first half of the address
group.checks                                    // filed under the group or naming one of its parts; what fails comes first
group.parts, group.blocks, group.numbers        // numbers: its num:, param: and assume: entities
group.links                                     // links with at least one end in the group
group.has(x)                                    // "part:frame", or a check, a part, an entity, a chart: is it about this group?

const charts = data.filter((c) => !group || c.group === group.key);      // one component for a slab and for Build
```

- Another group's page: `go({ view: viewAt("charts", "drive") })`. Without a group, `viewAt("charts")` opens the first slab that has the view, and a plain
  address `#/…/charts` does the same. An address that does not exist in this design leads to its slab, or to the overview.
- What lies where: a thing lies on the slab of its `group` (`Entity.group`, `Check.group`, `Part.group`, `Chart.group`). Everything about money, printing and steps lies
  on Build whatever its group says (domain `cost`, `print`, `making`; ids `req:`, `step:`, `file:`), and so does everything without a group.
- `KIND.noun` is "design". Never write "joint" in a view for open designs.
- The slab ids (`load` … `cap`) are only places in the stack here, and which place a group gets depends on how many groups there are. Never write one down; use `group.layer.id`.
- `manifest.parts` has every part with its `group`, `kind`, `material`, `mass_g` (for one), `qty`, `places`, `colour` and `motion`. There is no `assembly.json`, `layout.json`
  or `sizing.json`.
- `given(manifest)` are the conditions the brief states (`sense: "is"`), `achieved(manifest)` what it asked for with the check that answers it. `metricInfo(key)` knows the
  title and the unit the program gave a number.

To look at one: `studio/fixture/open/` is a sample design that uses everything a program can write; its README says how to build it.

Several views on one layer become tabs. The tab "All numbers" is always there and needs nothing from you: it lists every check, number,
part and wire of the layer from the manifest.

## The page you are given

Your view sits on a sheet of flat paper that already has margins. Start with `<div className="page">`, which sets a 30 px rhythm. The shell prints the
layer's word, its part, three numbers and the tabs above you, so do not repeat them. All of it scrolls together; `position: sticky; top: 0` works.
The sheet is a size container called `view`. Set your breakpoints on its width; the window's width misleads, because the talk panel takes about 400 px when it opens.

```css
@container view (min-width: 900px) { .el { grid-template-columns: 3fr 2fr; } }
```

It must work at 390, 1280 and 1440 px, in both themes, in all three skins, with the panel open and closed, and with Quiet on. You get the skins for
free if you use the pieces below and never write a colour, a clip path or a font name yourself.

`useRoute().at` is a place inside your view (a symptom, a step), the fourth part of the address: set it with `go({ at: "…" })`.

## Data

```tsx
const { manifest, info, variant, variantId, head } = useDesign();          // what is on screen
const { data, error, loading } = useArtifact<Electronics>("electronics.json");   // any JSON of this variant, cached
const before = useArtifact<ControlData>("control.json", variant?.parent);  // the same file of another variant
if (!data) return <p className="k-note">{error || "Loading…"}</p>;
fileUrl(manifest, "board_front.svg")                                       // URL for <img>, downloads, fetch
hasFile(manifest, "stress_carrier.glb")                                    // is it there at all?
```

File names resolve through `manifest.files`, so `"control.json"` and `"control/control.json"` both work. Types come from
`src/data/schema.ts`, which is generated from `knuckle/schema.py` (`npm run types`). Never copy a constant from the pipeline into a view.
A number you compute yourself in the browser must be labelled as such on screen.

Server actions go through `act(() => api.build(design, {...}), "Building the new version")`. It reports failures in words, and says that this is a
read-only copy when there is no server. Comments use `useTalk()`: the server keeps them on every design, also on a robot, for which it can neither answer nor build. Disable any other control when `useMode() !== "live"` and give `READ_ONLY` as its `title`. The view must stay fully readable
without a server.

## Everything can be pointed at

People click a thing in the studio and talk about it. For that to work, every number, part, wire, step and plot in your view needs an entity id.

```tsx
<Commentable entity="param:reducer.face_mm">…</Commentable>               // any block
<Commentable as="li" look="row" entity={wire.id}>…</Commentable>          // list rows
<p>It holds <Commentable as="span" look="inline" entity="param:motor.i_cont">3.5 A</Commentable> for ever.</p>

const { e, props } = useCommentable(net.id);                              // table rows, SVG groups: spread the props
<tr {...props}>…<td><TalkMark count={e.open} /></td></tr>

const e = useEntity("part:sun");
// e.title e.entity(value, unit, note, confidence) e.checks e.status e.threads e.open e.selected e.hovered e.affected e.lock
// e.select({ point: [x, y, z] })  e.hover(true)  e.dependsOn  e.usedBy
```

- A row (`look="row"`) is hit from the left by a pink blade when somebody points at it. The numbers in it must not move.
- Selection lives in the address bar, hover in the store: both are shared by all views and by the 3D stage. `hoverEntity(id)` lights an
  element up everywhere. `useKnockOn()` gives the ids that move with the selection while the knock-on panel is open; `Commentable` marks
  them by itself, in your own SVG use `e.affected != null`.
- An id the pipeline has not described still works: it can be selected and commented. Never invent an id for a real element, though; use the
  one from the artefact.
- Buttons and links inside a `Commentable` keep their own click.
- `<EntityLink id="part:sun" />` is a link with the plain title. `<RichText text={…} />` renders the agent's Markdown and links ids.

## Charts

All of them have hover, keyboard reading, a table twin and pinned comments. Give `entity="plot:…"` or there is nothing to comment on.

| Piece | For |
|---|---|
| `LinePlot` | lines over a shared x: histories, sweeps, learning curves. `quiet: true` for a reference, `marks` for limits, `xAxis.log` |
| `Scope` + `ScopeBuffer` | live signals from a simulation, on canvas |
| `BodePair` | `control.json` `bode[i]`; pass `before` for the previous variant |
| `Scatter` | clouds with a Pareto edge (`better={["less", "more"]}`); a point with `entity` opens it |
| `Bars` | ranked amounts; `limit` draws a tick, `sense: "min"` if the value has to stay above it |
| `MarginBars` | asked for, got, room left, one scale for all units. Sorts what fails to the top. `wanted` carries its direction: "at least 3 Nm" |
| `Radar` | at most three things on 4 to 8 axes |
| `Share` | parts of one whole, four at most |
| `StudyPlot`, `StudyView` | a study file, chart chosen from its columns |
| `Figure` | the frame, if you draw your own: title, legend, table twin |

Rules for every chart:
- Colour names a series (`seriesColor(0..5)`, fixed order, `slot` when series can be switched off). At most three groups in a scatter.
- Never two y axes. The second unit gets a plot of its own.
- Pass/close/fail colours are for checks only, always with `StatusMark`; an unknown is amber. Pink is for talk and selection only.
- A limit always says which side is safe: `limitText(check)` gives "at most 9.6 MPa". The word "limit" next to a bare number is a bug, also on a chart
  (`marks={[{ y: 80, label: "at most 80 °C" }]}`).
- What fails is the first row of its table: `sortChecks(checks)`. A check that concerns two layers shows on both: `layersOf(check)`.
- Text is `var(--ink)`, `--ink-2` or `--ink-3`, never a series colour. Keep a `ScopeBuffer` and the `series` array in `useMemo`.

## Checks, long pages, and the bench

| Piece | For |
|---|---|
| `<CheckMargins checks={…} />` | checks as people read them: asked for, got, room left. Failing first, then the tightest; the rest folds away (`first`). Yes-or-no checks become a short list, plain facts are left out, the methods are one press away. Use it instead of a table of your own |
| `<LayerFails layer="board" />` | the first thing on a page: what fails on this layer or is past its own limit. Draws nothing when nothing does |
| `<Jump items={[["el-nets", "Nets"], …]} />` | first child of a long `page`: a table of contents that stays in sight. The ids go on `<section className="k-section" id="el-nets">` |
| `<Bench where title page done next onNext onBack onClose canBack>` | the whole screen for one thing to do, set as large as it fits, for a phone a metre away. The picture (a stage or a drawing that fills its box) is the child. It keeps the screen awake, takes swipes and arrow keys, reads aloud, and gives the focus back. A `BenchPage` is `{ key, say, text, figure?: { value, unit }, tone?: "warn" }` |
| `thoughts(text)` | cuts an instruction into pages at sentence ends; short sentences share a page |

A line on the bench is one action or one number. Warnings are pages of their own and come before the step they are about. See `views/build/Guide.tsx` and
`views/electronics/Fitting.tsx`.

## The 3D stage

```tsx
<div style={{ height: 480, position: "relative" }}>
  <JointStage explode={0.3} focus={ids} controls={["explode", "section", "xray"]} onReady={(s) => { … ; return () => { … } }} />
</div>
```

It loads `assembly.glb` and `wires.glb`, colours parts by material, picks, highlights and carries comment pins. Units are mm, z up, z = 0 at the
rear face. Put it in a box with a height. One stage per screen: each one is a WebGL context.

| Prop | |
|---|---|
| `explode` 0..1 or "auto", `section` mm or null, `xray`, `spinning` | starting values; the controls take over |
| `whole` | in one piece until somebody taps it, then as far apart as `explode` says; a button does the same both ways. The overview uses it for kinds with `stage.whole`, such as robots |
| `glow` | parts that glow through the model while it is in one piece, with their strength from 0 to 1. `troubled(manifest)` gives the failing checks by part |
| `controls` | any of `explode section xray spin zoom`; `[]` for none |
| `focus` | only these ids stay solid, the rest turns to outlines |
| `extra` | more GLB files, `[{ file: "stress_carrier.glb", follow: "part:planet_carrier" }]`; vertex colours are used as they are |
| `load` | draws the arm and payload from the requirements |
| `rig` | also shows the bench rig if the model has it |
| `tones` | `(id) => "fail" \| "warn" \| "pass" \| "hover" \| "none"`: parts that have something to say. Default: parts of failing checks are red. Keep it in `useMemo` |
| `cut` | lays the parts on scissor-cut paper with a hard shadow. Only for a stage on the ground, outside a sheet |
| `variant`, `wheel`, `padding`, `children` | another version; wheel zooms; free space; overlay |
| `onLoaded` | like `onReady`, but once the model is in the scene, and again after a change of version. For close-ups and for anything that measures parts. Keep it in `useCallback` |

`onReady` runs before the model is there. You get the `JointScene`:

```ts
s.setAngles(motorRad, outputRad)       // both, if your simulation has play or twist; the motor alone moves the gears exactly
s.onTick.add(f); s.run(0)              // f(dt) before each frame, the loop then runs until you delete f
s.onDraw.add(f)                        // after each frame: move your overlays here with s.project([x, y, z], "part:sun")
s.extras.add(mesh); s.invalidate()     // your own three.js objects
s.closeUp([x, y, z], radiusMm, [dx, dy, dz])   // go near a point, seen from a direction; "Reset" comes back here. closeUp(null): the whole joint
s.setTint(id => "none" | "hover" | "selected" | "affected" | "fail" | "warn" | "pass"), s.setVisible(id => boolean), s.nodes, s.partsIn("reducer")
```

It draws only when something changes. Never push per-frame values through React state.

- A selected part that cannot be seen from outside is pasted on top of the joint in its place, with the words "Sits inside, shown on top". The stage does this by itself.
- What fails stays red, whatever points at it. The hover of a slab lights a layer on the overview only, never on the layer's own page.
- A scene hands its canvas and its graphics context on to the next one, because making or dropping a context stops the page. Heavy work of your own (a big matrix,
  a second renderer) waits for `whenStill()` from `skins/engine/stillness`, so it never runs during a page change.

Everything in the scene goes through the skin's photocopier (dots, toner, outline) without any code from you:
- `MeshStandardMaterial` objects you add to `s.extras` are inked by themselves; their colour only decides how dark they print. Set
  `material.userData.plain = true` for an object that must keep its colour.
- GLB files other than the assembly and the wires keep their vertex colours untouched, because those are results (stress, heat). The stress stage paints
  them with a rainbow that contains red and green; `views/strength/heat.ts` turns it back into numbers and draws bands of one colour.
- Colours for your own objects: `readToken("var(--s1)")`, in an effect that depends on `useLookKey()`.
- Do not read or write `mesh.material.color`; use `setTint` or `tones`. There is no `setTheme()` any more: the stage follows skin, theme and Quiet.

**Robots.** `useRobot()` gives `D` (`robot.json`) and `R`, the hand calculations that a slider may redo; `tests/test_dentist_studio.py` compares them with the Python originals.
`new Motion(file)` with `motion.json` turns joint values into a movement for every part:

```tsx
M.set({ foot_lift: 0, lift: 60 }); s.setMotion(M.part);     // mm and degrees; geared and tied joints follow by themselves
M.set({ foot_lift: 0, lift: 40 }); s.moved();               // after every change
M.base = matrix;                                             // the whole robot, for instance onto a slope
```

`screwed(M, depth)` gives the joint values with the corkscrew that deep in the turf. `cycle(M, t, depth)` gives the moment `t` of a whole weed, from standing over it to a packed bin.

## Look

Read `docs/STYLE.md` once. In a view, use the roles and tokens below. Do not ask which skin is on, and do not write `[data-skin=…]`, a hex colour, a
`clip-path`, a font family or a rotation. Write plain CSS in your folder, with your own prefix on the class names (`el-…`).

**Pieces**

| Piece | For |
|---|---|
| `<Plate role="note">` | words somebody wrote |
| `<Plate role="card">` | a boxed detail or a decision |
| `<Plate role="dark">` | the loud opposite of the page. One per screen |
| `<Plate role="shout" tone="fail">` | one result with its tone (`fail`, `warn`, `pass`, `unknown`) |
| `<Plate role="tag" as="span">` | a small label |
| `<Plate role="talk">` | conversation only |
| `<LayerArt layer="motor" tone="fail" />` | the layer as a cut-out, printed from the model on screen. Decoration |
| `<Word text face w h />`, `<JointName name />` | big lettering. The shell uses them; you hardly ever need to |
| `k-h1 k-h2 k-h3 k-lead k-prose k-note k-id k-num` | type |
| `k-section` with `<header><h2 className="k-h2">…</h2></header>` | a section. Prefer it to a plate, because a page full of plates gets noisy |
| `k-btn` (`solid`, `pink`, `small`), `k-link`, `k-seg`, `k-range` | controls. `pink` only for talking and deciding. `aria-pressed="true"` inks a button |
| `k-table` (`.n` for numbers), `k-scroll`, `k-empty` | tables, wide things, nothing there yet |

`Plate` takes `as`, `seed` (any string: the same seed gives the same cut), `hold={false}` (no tape, no staple), `aria` (the ARIA role) and the usual
attributes. A plate has padding only for `note`, `card`, `dark`, `talk` and `tag`. Its paper is drawn behind the content, so the text stays level.

**Colour tokens**

| Token | Use |
|---|---|
| `--sheet`, `--sheet-up`, `--sheet-down` | the paper you are on, a plot area, a quiet box |
| `--ink`, `--ink-2`, `--ink-3` | text: main, second, faint. All three are readable on all three papers |
| `--rule`, `--rule-strong`, `--grid`, `--axis` | lines |
| `--slab-ink` + `--on-slab-ink` | a solid block with text on it |
| `--paint-deep` + `--on-deep` | the skin's own colour, when you need one that means nothing |
| `--pink` + `--on-pink`, `--pink-ink` | talk and selection |
| `--fail`, `--warn`, `--pass`, each with `--on-…` (text on it) and `--…-ink` (as text) | checks |
| `--fail-wash`, `--warn-wash` | the background of a row or a note that fails or warns |
| `--s1` … `--s6`, `--quiet` | chart series and references, through `seriesColor()` |
| `--ground` + `--on-ground` | only outside a sheet |

Fonts: `--display` (with `font-style: var(--display-style)`), `--text`, `--mono`. Easing: `--snap`.

**Do**
- Write numbers through `withUnit(value, unit)`, with their confidence nearby (`<ConfidenceMark confidence source>`) when it is an estimate or unknown. Pass the
  `source`: a figure from the parts library reads "measured by others", because nothing here has run on our own hardware. Money goes through `money()` (pence
  in a column that adds up: `money(x, true)`), long times through `hours(seconds)`.
- A number that answers a requirement comes from `headline(manifest, "torque_peak_nm")`, not from `manifest.metrics`: several steps work out the same thing,
  the last one counts, and every page has to show the same. If your page needs another one on purpose, say why next to it.
- Counting checks is `release(manifest)`: `passed` of `total`, `fails`, `unknowns`, `over` (warnings past their own limit), `warns` (the other warnings).
  A warning is never a pass. The pipeline's own release check repeats the others and is not counted.
- How far a value is from its limit is `room(check)` or `roomText(check)`. Temperatures are told in degrees, never in per cent.
- `<Plain c={check} />` is what a check asks of the reader, `<Explain c={check} />` adds the working, folded away. Sentences of a pipeline file you show
  yourself go through `plainly(text)` first: it turns file names into places on the page and writes the units.
- Use names people recognise: write "Winding temperature" for `tw_max_c`. Keep sentences short and in plain English.
- Say in an empty state what is missing and which step makes it.
- Check `calm()` before you animate anything for show; it is true for reduced motion and for Quiet.
- Give buttons people use at the bench at least 40 px.

**Don't**
- No rounded corners, soft shadows, gradients or decorative icons. No texture, tilt or movement on anything a person has to read.
- No jokes on gains, checks, units or instructions. The shell brings the attitude.
- No red, amber or green for anything but a check. No pink for "nice".
- No second loud thing: the head above you already shouts.

## Before you report

```
npm run typecheck                     # your view must not break the build for the others
npm run build:fixture && SKINS=slash,poster,zine node scripts/shots.mjs /var/tmp/<you> mine=#/knuckle-one/v1/<your view>
QUIET=1 ONLY=laptop-light node scripts/shots.mjs /var/tmp/<you> quiet=#/knuckle-one/v1/<your view>
```

`shots.mjs` writes 1440 and 390 px in both themes (`ONLY=small-light` for 1280 x 720) and prints console errors and sideways overflow. **Look at the pictures.** The example data
(`npm run fixture`) hold only what `studio/fixture/make_fixture.py` writes; to see real data run `KNUCKLE_DATA=../build npm run dev`, and with a
server also `KNUCKLE_API=http://127.0.0.1:<port>`.
