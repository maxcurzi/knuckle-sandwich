# Style: one studio, three skins

The studio shows a design as a sandwich that gets cut open. There is one layout and one set of components, and a **skin** decides what they look like:
Slash (default), Poster or Zine. A viewer picks one under "Look", together with Dark and Quiet. The choice is instant and stays in that browser. The page,
the selection and a running simulation carry on as they were.

| Skin | Idea | Ground | Voice |
|---|---|---|---|
| **Slash** | Cut with a knife: all upright edges lean one way, the joint is sliced along its seams, a layer opens like a finishing move | pistachio, black toner, white paper. Dark swaps the plates: black ground, pistachio shards | italic, violent |
| **Poster** | A wall of wheat-pasted bills. Every layer is a band with its own lettering and inks; going there rips the wall down to it | concrete, cobalt, key black, four paper stocks | gig poster |
| **Zine** | Pasted up on a cutting mat: photocopies, scissors, tape, marker | green mat, newsprint, toner | rude but precise |

## Rules for every skin
1. **Only the frame may be loud.** Paper may be crooked, torn or slanted, but tables, charts, text and inputs on it are level, still and
   on a flat colour. No texture behind a number, a warning or an instruction.
2. **Every colour has one fixed meaning.** Pink means talk, or selected. Red is only for failing, and it wins over a pink hover. Amber is a warning, or something
   nobody knows yet. Green is only for passing. In a comparison, say better and worse in words and leave them uncoloured.
   A joint that is armed is amber, because it may move; red is kept for a fault. Results on a part (stress, heat) are steps of one blue, never a rainbow.
   Parts are toner on paper and get a colour only when there is something to say about them. (Poster prints parts with a second ink, cobalt. It never means a state.)
3. **What fails comes first**: first row of its table, and marked on every layer it concerns (`layersOf(check)`). On the joint only what the check
   names is printed red (`layersNamed(check)`), so a bookkeeping check never colours a part.
   A number past its own limit that the pipeline only warns about is named wherever the failures and unknowns are named: verdict, overview, slab, page head.
4. **A limit has a direction.** "at most 9.6 MPa", never "limit 9.6". Where a column has no room the words move under the name; they are never dropped.
5. **Real things keep their real names.** Shouts and stamps are decoration, hidden from screen readers. No jokes on gains, checks, units or steps.
6. **Plain, short English.** The only attitude is one shout per layer, in `words.layer` for a joint and in `words.robot` for a robot.
7. **The art is made from the model.** The repository holds no drawings, masks or renders for it. The 3D joint goes through a photocopier in the shader, so
   nobody has to draw the hero, the page heads and the page changes of a new design.
8. **Nothing has run on real hardware yet.** The bottom strip says so on every screen (`NOT_REAL_YET`),
   and the example data say that they are examples at every width.
9. **Bench mode is read from a metre away.** It shows one thing to do at a time, as large as the screen allows, on flat paper, with two big buttons and no movement.
   Nothing you must read there is smaller than 24 px on a phone. Only the colours and the button shape of the skin stay.
10. Original work. Open-licensed fonts only, self-hosted, licence next to the file (`studio/src/skins/fonts/licences`).

## How a skin is made
`studio/src/skins/<name>/skin.ts` default-exports `defineSkin({...})`, checked by `skins/types.ts`. Drop the folder in and it appears in the switch;
no view and no component changes. This was tried with a fourth skin made of that one file.

| Field | What it decides |
|---|---|
| `color.light`, `color.dark` | every colour token, both themes |
| `vars` | small shapes: `--btn`, `--chip`, `--mark`, `--row-hit` (clip paths), `--display-style`, `--hand`, `--snap` |
| `quiet` | what changes when the viewer wants calm |
| `plates` | the cut of each paper role: edges (`c` scissors, `t` torn, `k` knife; top, right, bottom, left), corner offsets, slant, shadow, tape or staple |
| `rail` | the stack: knife angle, gap, tilt, torn or cut ends, spike, warp, caption, fill and ink per layer |
| `lettering` | a face per layer, a poster face, the brand, and how the joint's own name is set (ransom letters are allowed there and nowhere else) |
| `words` | a shout per layer, for a joint (`layer`) and for a robot (`robot`), and three stamps |
| `ink.light`, `ink.dark` | the photocopier: paper, toner, dot pitch and angle, contrast, grain, outline, paper margin, how roughly it was cut, shadow, second ink per material |
| `hero` | how the joint lies on the overview: pulled apart or not, how crooked, whether a failure lights the layer or the part, stamp or strip |
| `move` | the page change: kind, ms on the first and on later visits, angle |

`skin.css` next to it is optional and scoped to `[data-skin="<name>"]`: the ground, and small extras that data cannot say. It must not touch what is
inside a view.

## The machinery (`studio/src/skins`, `studio/src/stage`)
- `look.ts` keeps skin, theme and quiet in the browser and writes the tokens of all skins into one style sheet at start.
- `engine/paper.ts` works out cut and torn outlines for any size from a seed, so a piece of paper keeps the same cuts and tears every time. `Plate.tsx` draws it.
- `engine/type.ts` measures a word once per face, then sets it to fill a box, using the width axis first and plain stretching after that. `Word.tsx`.
- `engine/textures.ts` draws dots, specks and pulp once and uses them as CSS masks, so they follow the tokens.
- `stage/materials.ts` is the photocopier: the lit, shadowed picture becomes one tone, the tone becomes dots, a second ink and a state colour go under
  them. A skin change sets uniforms; nothing is compiled again. Quiet prints smooth tones. Stress and heat colours are results: they bypass the ink.
- `stage/JointScene.ts` cuts the paper: a few points per part are projected every frame and straight snips laid around each group. `setSlices` paints
  the joint layer by layer, each turned a little on its own. "Cut open" and "See through" put it back in one piece.
- `stage/press.ts` prints one cut-out per layer in the background, in a scene nobody sees, and gives its graphics memory back afterwards.
- `shell/moves.ts` plays the page change. It copies the old page and swaps the real one underneath. It covers the page area only, so the verdict and
  the stack stay readable. Any press or key ends it. With reduced motion or Quiet the page changes at once.
- `engine/stillness.ts`: anything heavy waits until nothing is moving.

## Charts
Series colours per skin and theme pass the palette validator (lightness, chroma, colour blindness, 3 : 1 on the sheet), in this fixed order: blue,
orange, teal, ochre, violet, olive. Poster's blue is a cerulean, kept apart from its cobalt ink. Check again after any change of a sheet colour.

| Skin | light | dark |
|---|---|---|
| Slash | `#1c62c4 #dc5f22 #0b8f7c #a67a00 #8646c6 #587a1c` on `#fbfaf2` | `#5b93f0 #dd6a35 #17a183 #b98a10 #a274dd #7a9a3a` on `#1a2015` |
| Poster | `#0d82b8 #d4581a #008a76 #9a7400 #7a56b0 #5d7a1f` on `#fcfbfa` | `#2f97cc #dd6a35 #1ba392 #b98a10 #9a80dc #7a9a3a` on `#24212d` |
| Zine | `#1f6fc4 #d85f24 #0b8f7c #a67a00 #8a4bc9 #5a7d1e` on `#fbfbf6` | `#4a8fe6 #dd6a35 #17a183 #b98a10 #a274dd #7a9a3a` on `#171c18` |

All text tokens reach 4.5 : 1 on every surface they are meant for, in all six combinations.

## Checking
`SKINS=slash,poster,zine node scripts/shots.mjs` (also `QUIET=1`, `ONLY=small-light`), `node scripts/smoke.mjs`, `node scripts/fps.mjs`, all from `studio/`.
