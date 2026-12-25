/** ZINE. Pasted up on a cutting mat: photocopies, scissors, tape, a marker. Black toner is neutral; coloured ink is always a state.
 *  The paper is crooked, the text on it is level. Torn means pasted on top or said by somebody, cut means instrument or button. */
import { defineSkin } from "../types";

const fat = { family: "Anybody", weight: 900, stretch: "fit" } as const;
const any = (stretch: number) => ({ family: "Anybody", weight: 900, stretch }) as const;

export default defineSkin({
  id: "zine", name: "Zine", blurb: "Photocopies and tape", order: 3,
  color: {
    light: {
      "--ground": "#93b28a", "--ground-2": "#7f9f77", "--on-ground": "#11150f", "--on-ground-2": "#26301f",
      "--shard": "#2f5a45", "--on-shard": "#f4f6ec", "--on-shard-2": "#d3dfcf", "--under": "#11150f4d", "--fibre": "#ffffff",
      "--sheet": "#fbfbf6", "--sheet-up": "#ffffff", "--sheet-down": "#e6eadc", "--rule": "#d3d9c9", "--rule-strong": "#97a38c",
      "--ink": "#11150f", "--ink-2": "#454f43", "--ink-3": "#5a6557", "--slab-ink": "#11150f", "--on-slab-ink": "#f4f6ec",
      "--paint": "#93b28a", "--paint-deep": "#2f5a45", "--on-deep": "#f4f6ec",
      "--pink": "#ff6fae", "--pink-soft": "#ffc2da", "--pink-ink": "#a3124f", "--on-pink": "#11150f",
      "--fail": "#cf1a2b", "--on-fail": "#ffffff", "--fail-ink": "#b01226", "--warn": "#f2ab00", "--on-warn": "#11150f", "--warn-ink": "#7a5200", "--pass": "#1b7a3d", "--on-pass": "#ffffff", "--pass-ink": "#16662f",
      "--s1": "#1f6fc4", "--s2": "#d85f24", "--s3": "#0b8f7c", "--s4": "#a67a00", "--s5": "#8a4bc9", "--s6": "#5a7d1e", "--quiet": "#89947f", "--grid": "#e6eadd", "--axis": "#97a38c",
      "--art-shard": "#2f5a45", "--art-glint": "#e8ebdf", "--page": "#e8ebdf", "--news": "#d9decd", "--mat-line": "#7f9f77", "--fail-wash": "#f6dcdb", "--warn-wash": "#fbecc6",
    },
    dark: {
      "--ground": "#17332b", "--ground-2": "#20443a", "--on-ground": "#eef1e6", "--on-ground-2": "#c3cfbf",
      "--shard": "#2a5a49", "--on-shard": "#f4f6ec", "--on-shard-2": "#cfdccb", "--under": "#00000099", "--fibre": "#cdd4c4",
      "--sheet": "#171c18", "--sheet-up": "#1c221d", "--sheet-down": "#29322b", "--rule": "#2f3930", "--rule-strong": "#5f6d5d",
      "--ink": "#eef1e6", "--ink-2": "#b4beae", "--ink-3": "#9ca897", "--slab-ink": "#eef1e6", "--on-slab-ink": "#0c0f0c",
      "--paint": "#20443a", "--paint-deep": "#8fb39c", "--on-deep": "#0c0f0c",
      "--pink": "#ff7ab4", "--pink-soft": "#4d2437", "--pink-ink": "#ffb0d0", "--on-pink": "#11150f",
      "--fail": "#d8344a", "--on-fail": "#ffffff", "--fail-ink": "#ff8b93", "--warn": "#f2b01e", "--on-warn": "#11150f", "--warn-ink": "#f2b01e", "--pass": "#4cba74", "--on-pass": "#0c0f0c", "--pass-ink": "#6fd193",
      "--s1": "#4a8fe6", "--s2": "#dd6a35", "--s3": "#17a183", "--s4": "#b98a10", "--s5": "#a274dd", "--s6": "#7a9a3a", "--quiet": "#71806d", "--grid": "#242c25", "--axis": "#56634f",
      "--art-shard": "#2a5a49", "--art-glint": "#0c0f0c", "--page": "#0c0f0c", "--news": "#29322b", "--mat-line": "#20443a", "--fail-wash": "#43191f", "--warn-wash": "#3d3112",
    },
  },
  vars: {
    "--display-style": "normal", "--display-skew": "0deg", "--h2-stretch": "78%", "--hand": '"Sedgwick Ave Display"', "--typed": '"Special Elite"',
    "--btn": "polygon(4px 2px, 100% 0, calc(100% - 5px) 100%, 0 calc(100% - 2px))", "--chip": "polygon(0 5%, 100% 0, 98% 100%, 1% 95%)", "--mark": "polygon(8% 0, 100% 6%, 92% 100%, 0 94%)",
    "--snap": "cubic-bezier(.16,1.3,.4,1)", "--ground-tilt": "0deg", "--row-hit": "none",
  },
  quiet: { vars: { "--btn": "none", "--chip": "none", "--mark": "none" }, light: { "--ground": "#c3d0bc", "--ground-2": "#c3d0bc", "--mat-line": "#c3d0bc" }, dark: { "--ground": "#121a16", "--ground-2": "#121a16", "--mat-line": "#121a16" } },
  plates: {
    sheet: { edges: "tccc", lean: [0, 0, 0, -3, 3, 2, -3, 0], shadow: [3, 4] },
    note: { edges: "cctc", lean: [-3, 4, 3, -3, -2, 2, 3, -2], shadow: [3, 4], hold: "tape" },
    shout: { edges: "ctcc", lean: [-3, 3, 4, -4, 2, 3, 2, -2], shadow: [3, 5], fill: "var(--tone)", ink: "var(--on-tone)" },
    talk: { edges: "tctc", lean: [4, -2, -2, 4, 5, 2, -4, -3], shadow: [3, 4], fill: "var(--pink)", ink: "var(--on-pink)" },
    card: { edges: "cctc", lean: [2, -2, -3, 3, 1, 2, -1, 3], shadow: [3, 4], fill: "var(--sheet-up)", hold: "staple" },
    dark: { edges: "ctcc", lean: [-3, 2, 3, -2, 0, 2, 2, -1], shadow: [3, 4], fill: "var(--shard)", ink: "var(--on-shard)" },
    tag: { edges: "ctct", lean: [0, 0, 2, -2, 0, 1, -2, 0], shadow: [2, 3], fill: "var(--sheet)", ink: "var(--ink)" },
    side: { edges: "kkkt", lean: [4, 0, 0, 0, 0, 0, -3, 0], shadow: [-4, 0] },
    head: { edges: "kktk", lean: [0, 0, 0, 0, 0, -22, 0, 0], shadow: [0, 5], fill: "var(--shard)", ink: "var(--on-shard)" },
    blade: { edges: "ktck", lean: [0, 0, -4, 0, -10, 2, 0, 0], shadow: [3, 5] },
  },
  rail: {
    knife: 0, gap: 5, tilt: 3, left: "torn", right: "torn", out: 18, spike: 0, warp: false, filling: true, caption: "under",
    slab: {
      load: { fill: "var(--news)", ink: "var(--ink)" }, output: { fill: "var(--sheet)", ink: "var(--ink)" }, reducer: { fill: "var(--slab-ink)", ink: "var(--on-slab-ink)" }, motor: { fill: "var(--sheet)", ink: "var(--ink)" },
      board: { fill: "var(--news)", ink: "var(--ink)" }, bay: { fill: "var(--slab-ink)", ink: "var(--on-slab-ink)" }, cap: { fill: "var(--sheet)", ink: "var(--ink)" },
    },
    open: { fill: "var(--pink)", ink: "var(--on-pink)" },
  },
  lettering: {
    layer: { load: fat, output: fat, reducer: fat, motor: fat, board: fat, bay: fat, cap: fat }, brand: fat,
    name: {
      kind: "ransom", tilt: -3,
      faces: [{ face: any(62), scale: 1.05 }, { face: { family: "Alfa Slab One" }, scale: 1.02 }, { face: any(130), scale: 0.84 }, { face: { family: "Chango" }, scale: 0.86 }, { face: { family: "Bowlby One" }, scale: 0.86 }, { face: { family: "Protest Strike" }, scale: 1.08 }, { face: { family: "Ultra" }, scale: 0.92 }],
      papers: [{ fill: "var(--sheet)", ink: "var(--ink)" }, { fill: "var(--slab-ink)", ink: "var(--on-slab-ink)" }, { fill: "var(--ground)", ink: "var(--on-ground)" }, { fill: "var(--sheet)", ink: "var(--ink)", pattern: "dots" }, { fill: "var(--slab-ink)", ink: "var(--on-slab-ink)" }, { fill: "var(--sheet)", ink: "var(--ink)", pattern: "lines" }],
    },
  },
  words: {
    layer: { load: "give it a shove", output: "won't bend", reducer: "all teeth", motor: "heel, boy", board: "that's a lot of wire", bay: "learns fast", cap: "get your hands dirty" },
    robot: { load: "roots and all", output: "what snaps first?", reducer: "mow this", motor: "try tipping me", board: "still going?", bay: "spot the weed", cap: "some assembly required" },
    open: { load: "give it a shove", output: "won't bend", reducer: "chew on this", motor: "off you go", board: "looks fine from here", bay: "one more go", cap: "get your hands dirty" },
    stamp: { fail: "Hold it", warn: "Measure", pass: "Smash it" }, home: "rude but precise",
  },
  ink: {
    light: { paper: "#fbfbf6", toner: "#11150f", pitch: 3.6, angle: 45, black: 0.2, white: 0.68, grain: 0.22, line: 1.4, edge: { pad: 8, sides: 22, rough: 0.8, shadow: [4, 6], shade: "#11150f50" }, hot: "#ff6fae", fail: "#cf1a2b", warn: "#f2ab00", pass: "#1b7a3d" },
    dark: { paper: "#eef1e6", toner: "#0c0f0c", pitch: 3.6, angle: 45, black: 0.2, white: 0.7, grain: 0.22, line: 1.4, edge: { pad: 8, sides: 22, rough: 0.8, shadow: [4, 6], shade: "#00000090" }, hot: "#ff7ab4", fail: "#d8344a", warn: "#f2b01e", pass: "#4cba74" },
  },
  hero: { stamp: "stamp", explode: 0, crooked: 0.7, gap: 5, lit: "layer", turn: -4, pad: [0.24, 0.12], shift: 0 },
  move: { kind: "rip", first: 760, again: 430, angle: 14 },
});
