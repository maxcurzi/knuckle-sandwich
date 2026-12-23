# Building a view for the studio

A view is one folder. Drop it in and it is live: no list to edit, nothing else to touch.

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
  // fill: true                          // you get the whole area and handle scrolling yourself
});
```

Import everything from **`../../kit`**. It re-exports all of the below with types. Do not reach into other folders, and do not edit
files outside your own folder: if something is missing from the kit, say so in your report.

See every piece live at `#/<design>/<variant>/kit`.

## Layers

| `layer` | Slab | Physical layer | Views that belong here |
|---|---|---|---|
| `load` | Swing | Arm and payload | physics, live simulation |
| `output` | Strength | Output flange and bearing | stress, stiffness |
| `reducer` | Gears | Gearbox | mechanics, sizing, Pareto |
| `motor` | Control | Motor | control loops, heat |
| `board` | Wiring | Circuit carrier | electronics, wires |
| `bay` | Brain | Electronics bay | firmware, learning |
| `cap` | Build | Rear cap | printing, parts list, assembly guide |

Several views on one layer become tabs. The tab "All numbers" is always there and needs nothing from you: it lists every check, number,
part and wire of the layer from the manifest.

## The page you are given

Default: a scrolling area. Start with `<div className="page">`, which sets the margins and a 28 px rhythm. The shell already prints the
layer's name and purpose above you, so do not repeat it. It is a size container called `view`: respond to **its** width, not the window's,
because the talk panel takes 360 px when it opens.

```css
@container view (min-width: 900px) { .el { grid-template-columns: 3fr 2fr; } }
```

It must work at 390 px and at 1440 px, in both themes, with the panel open and closed.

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

Server actions go through `act(() => api.build(design, {...}), "Building the new version")`. It reports failures in words and refuses politely
when there is no server. Disable the control when `useMode() !== "live"` and give `READ_ONLY` as its `title`. The view must stay fully readable
without a server.

## Everything can be pointed at

This is the heart of the studio: a person clicks a thing and talks about it. **Every number, part, wire, step and plot in your view
carries an entity id.**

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
| `Bars` | ranked amounts; `limit` draws a tick |
| `MarginBars` | room left before a limit, one scale for all units |
| `Radar` | at most three things on 4 to 8 axes |
| `Share` | parts of one whole, four at most |
| `StudyPlot`, `StudyView` | a study file, chart chosen from its columns |
| `Figure` | the frame, if you draw your own: title, legend, table twin |

Rules that keep the charts honest and alike:
- Colour names a series (`seriesColor(0..5)`, fixed order, `slot` when series can be switched off). At most three groups in a scatter.
- Never two y axes. Two units, two plots.
- Pass/close/fail colours are for checks only, always with `StatusMark`. Pink is for talk and selection only.
- Text is `var(--ink)`, `--ink-2` or `--ink-3`, never a series colour. Keep a `ScopeBuffer` and the `series` array in `useMemo`.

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
| `controls` | any of `explode section xray spin zoom`; `[]` for none |
| `focus` | only these ids stay solid, the rest turns to outlines |
| `extra` | more GLB files, `[{ file: "stress_carrier.glb", follow: "part:planet_carrier" }]`; vertex colours are used as they are |
| `load` | draws the arm and payload from the requirements |
| `rig` | also shows the bench rig if the model has it |
| `variant`, `wheel`, `padding`, `children` | another version; wheel zooms; free space; overlay |

From `onReady` you get the `JointScene`:

```ts
s.setAngles(motorRad, outputRad)       // both, if your simulation has play or twist; the motor alone moves the gears exactly
s.onTick.add(f); s.run(0)              // f(dt) before each frame, the loop then runs until you delete f
s.onDraw.add(f)                        // after each frame: move your overlays here with s.project([x, y, z], "part:sun")
s.extras.add(mesh); s.invalidate()     // your own three.js objects
s.setTint(id => "none" | "hover" | "selected" | "affected"), s.setVisible(id => boolean), s.nodes, s.partsIn("reducer")
```

It draws only when something changes. Never push per-frame values through React state.

## Look

Plain CSS in your folder, class names with your own short prefix (`el-…`). Use the tokens of `src/styles/tokens.css`; every colour there has a light
and a dark value, so never write a hex colour. Shared classes: `k-h1 k-h2 k-h3 k-lead k-prose k-note k-id k-num k-section k-btn (solid, pink,
small) k-link k-seg k-range k-table (.n for numbers) k-scroll k-empty`.

- The character is a shop drawing with a loud voice: heavy display type, solid slabs, thick rules, hatching for cut faces. No cards, no
  rounded corners, no shadows, no gradients, no icons for decoration. One loud thing per screen; the rest stays quiet.
- Section heading: `<section className="k-section"><header><h2 className="k-h2">…</h2></header>…</section>`.
- Numbers through `withUnit(value, unit)`, always with their confidence nearby (`<ConfidenceMark>`) when it is an estimate or unknown.
- Words: name what people recognise ("Winding temperature", not `tw_max_c`). Short sentences, no hype, no invented numbers. An empty state
  says what is missing and which step makes it.

## Before you report

```
npm run typecheck                     # your view must not break the build for the others
npm run build:fixture && node scripts/shots.mjs /var/tmp/<you> mine=#/knuckle-one/v1/<your view>
```

`shots.mjs` writes 1440 and 390 px in both themes and prints console errors and sideways overflow. **Look at the pictures.** The example data
(`npm run fixture`) hold only what `studio/fixture/make_fixture.py` writes; to see real data run `KNUCKLE_DATA=../build npm run dev`, and with a
server also `KNUCKLE_API=http://127.0.0.1:<port>`.
