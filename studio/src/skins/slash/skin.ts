/** SLASH. A sandwich cut on the diagonal. One knife: every upright edge leans the same way, every long line follows the same cut, and a layer opens like a finishing move.
 *  Pistachio is the ground, black toner on white paper is the voice. In the dark the plates swap: black ground, pistachio shards. */
import { defineSkin } from "../types";

const shout = { family: "Anybody", weight: 900, italic: true, stretch: "fit" } as const;
const wide = (stretch: number) => ({ family: "Anybody", weight: 900, italic: true, stretch }) as const;

export default defineSkin({
  id: "slash", name: "Slash", blurb: "All cut at one angle", order: 1,
  color: {
    light: {
      "--ground": "#b4c88f", "--ground-2": "#94ad6b", "--on-ground": "#10120e", "--on-ground-2": "#2c3322",
      "--shard": "#10120e", "--on-shard": "#fbfaf2", "--on-shard-2": "#c6ccb7", "--under": "#10120e", "--fibre": "#fbfaf2",
      "--sheet": "#fbfaf2", "--sheet-up": "#fdfcf6", "--sheet-down": "#eceee0", "--rule": "#d3d8c4", "--rule-strong": "#97a083",
      "--ink": "#10120e", "--ink-2": "#41473a", "--ink-3": "#5a6150", "--slab-ink": "#10120e", "--on-slab-ink": "#fbfaf2",
      "--paint": "#b4c88f", "--paint-deep": "#5b7340", "--on-deep": "#fbfaf2",
      "--pink": "#ff6aa9", "--pink-soft": "#ffc9df", "--pink-ink": "#a80f55", "--on-pink": "#10120e",
      "--fail": "#cb0f24", "--on-fail": "#ffffff", "--fail-ink": "#b30d1f", "--warn": "#f7ab00", "--on-warn": "#10120e", "--warn-ink": "#7a5000", "--pass": "#0b7a3b", "--on-pass": "#ffffff", "--pass-ink": "#0a6832",
      "--s1": "#1c62c4", "--s2": "#dc5f22", "--s3": "#0b8f7c", "--s4": "#a67a00", "--s5": "#8646c6", "--s6": "#587a1c", "--quiet": "#8a9279", "--grid": "#e4e6d8", "--axis": "#9aa287",
      "--art-shard": "#10120e", "--art-glint": "#fbfaf2", "--fail-wash": "#f8dcda", "--warn-wash": "#fbeac2",
    },
    dark: {
      "--ground": "#10140d", "--ground-2": "#2c381f", "--on-ground": "#f3f4e8", "--on-ground-2": "#c3cab3",
      "--shard": "#a9c182", "--on-shard": "#10120e", "--on-shard-2": "#2c3322", "--under": "#5b7340", "--fibre": "#fbfaf2",
      "--sheet": "#1a2015", "--sheet-up": "#1f2619", "--sheet-down": "#272f1f", "--rule": "#39422e", "--rule-strong": "#66705a",
      "--ink": "#f3f4e8", "--ink-2": "#c3cab3", "--ink-3": "#a3ab93", "--slab-ink": "#f3f4e8", "--on-slab-ink": "#10120e",
      "--paint": "#2c381f", "--paint-deep": "#a9c182", "--on-deep": "#10120e",
      "--pink": "#ff6aa9", "--pink-soft": "#5a2a40", "--pink-ink": "#ff8fbf", "--on-pink": "#10120e",
      "--fail": "#d81c32", "--on-fail": "#ffffff", "--fail-ink": "#ff8b8f", "--warn": "#f7ab00", "--on-warn": "#10120e", "--warn-ink": "#ffc34d", "--pass": "#0f7f40", "--on-pass": "#ffffff", "--pass-ink": "#6fd193",
      "--s1": "#5b93f0", "--s2": "#dd6a35", "--s3": "#17a183", "--s4": "#b98a10", "--s5": "#a274dd", "--s6": "#7a9a3a", "--quiet": "#6b745c", "--grid": "#2b3322", "--axis": "#5a644c",
      "--art-shard": "#a9c182", "--art-glint": "#5b7340", "--fail-wash": "#45171b", "--warn-wash": "#3d3112",
    },
  },
  vars: {
    "--display-style": "italic", "--display-skew": "0deg", "--h2-stretch": "80%", "--hand": '"Sedgwick Ave Display"', "--typed": "var(--text)",
    "--btn": "polygon(9px 0, 100% 2px, calc(100% - 9px) 100%, 0 calc(100% - 2px))", "--chip": "polygon(5px 0, 100% 2px, calc(100% - 5px) 100%, 0 calc(100% - 2px))", "--mark": "polygon(8% 0, 100% 6%, 92% 100%, 0 90%)",
    "--snap": "cubic-bezier(.16,1.1,.3,1)", "--ground-tilt": "-12deg", "--row-hit": "polygon(0 50%, 22px 0, 100% 3px, calc(100% - 9px) 100%, 14px calc(100% - 3px))",
  },
  quiet: { vars: { "--btn": "polygon(4px 0, 100% 0, calc(100% - 4px) 100%, 0 100%)", "--chip": "none", "--mark": "none" }, light: { "--ground": "#d5dcc4", "--ground-2": "#d5dcc4" }, dark: { "--ground": "#12160f", "--ground-2": "#12160f" } },
  plates: {
    sheet: { edges: "kkkk", lean: [6, 5, 0, 0, 0, -4, 0, 0], slant: [0.016, 0, 16], shadow: [-8, 9], shade: "var(--under)" },
    note: { edges: "tktk", lean: [10, 2, 0, -2, 0, 0, 0, -5], shadow: [0, 7], fill: "var(--shard)", ink: "var(--on-shard)" },
    shout: { edges: "kkkk", lean: [4, 14, -6, 0, 0, -10, -2, 0], shadow: [-7, 9], fill: "var(--tone)", ink: "var(--on-tone)" },
    talk: { edges: "kkkk", lean: [3, 0, 0, 5, -4, 0, 0, -5], shadow: [5, 6], fill: "var(--pink)", ink: "var(--on-pink)" },
    card: { edges: "kkkk", lean: [0, 6, 0, 0, -5, 0, 4, -7], shadow: [6, 7], fill: "var(--sheet-down)" },
    dark: { edges: "kkkk", lean: [8, 0, 0, 5, -8, 0, 0, -4], shadow: [-6, 7], fill: "var(--shard)", ink: "var(--on-shard)", shade: "var(--ground-2)" },
    tag: { edges: "kkkk", lean: [6, 0, 0, 2, -6, 0, 0, -2], shadow: [3, 3], fill: "var(--shard)", ink: "var(--on-shard)", shade: "var(--ground-2)" },
    side: { edges: "kkkk", lean: [0, 0, 0, 0, 0, 0, 0, 0], slant: [0.045, 0, 34], shadow: [-12, 0], shade: "var(--under)" },
    head: { edges: "kkkkk", lean: [0, 16, 0, -4, 0, -26, 0, 0], shadow: [0, 9], fill: "var(--shard)", ink: "var(--on-shard)", shade: "var(--ground-2)" },
    blade: { edges: "kkkk", lean: [10, 0, 26, 0, 4, 0, -14, -5], shadow: [-7, 7], shade: "var(--under)" },
  },
  rail: {
    knife: 0.118, gap: 6, tilt: 5, left: "flat", right: "knife", out: 20, spike: 38, warp: false, filling: false, caption: "under",
    slab: {
      load: { fill: "var(--shard)", ink: "var(--on-shard)" }, output: { fill: "#fbfaf2", ink: "#10120e" }, reducer: { fill: "var(--shard)", ink: "var(--on-shard)" }, motor: { fill: "#fbfaf2", ink: "#10120e" },
      board: { fill: "#fbfaf2", ink: "#10120e", hatch: true }, bay: { fill: "var(--shard)", ink: "var(--on-shard)" }, cap: { fill: "#fbfaf2", ink: "#10120e" },
    },
    open: { fill: "var(--pink)", ink: "var(--on-pink)" },
  },
  lettering: {
    layer: { load: shout, output: shout, reducer: shout, motor: shout, board: shout, bay: shout, cap: shout }, brand: shout,
    name: {
      kind: "ransom", tilt: -5,
      faces: [{ face: { family: "Alfa Slab One" }, scale: 1.12 }, { face: wide(62), scale: 1.08 }, { face: { family: "UnifrakturCook", weight: 700 }, scale: 1.3 }, { face: { family: "Abril Fatface" }, scale: 1.26 }, { face: wide(145), scale: 0.86 }, { face: { family: "Ultra" }, scale: 1.02 }],
      papers: [{ fill: "#fbfaf2", ink: "#10120e" }, { fill: "#10120e", ink: "#fbfaf2" }, { fill: "#fbfaf2", ink: "#10120e" }, { fill: "#94ad6b", ink: "#10120e" }, { fill: "#10120e", ink: "#b4c88f" }],
    },
  },
  words: {
    layer: { load: "Take a swing.", output: "Built to be hit.", reducer: "Bite down.", motor: "Easy, tiger.", board: "Mind the wires.", bay: "Think fast.", cap: "Get building." },
    robot: { load: "Twist and shout.", output: "Something's got to give.", reducer: "One weed at a time.", motor: "Try not to tip.", board: "Count every watt.", bay: "Eyes on the crown.", cap: "Measure twice." },
    open: { load: "Lean on it.", output: "Hold the line.", reducer: "Bite down.", motor: "Make it move.", board: "Mind the gap.", bay: "Hit it again.", cap: "Get building." },
    stamp: { fail: "Not yet", warn: "Measure!", pass: "Go!" }, home: "The whole thing.",
  },
  ink: {
    light: { paper: "#fbfaf2", toner: "#10120e", pitch: 5.2, angle: 45, black: 0.2, white: 0.68, grain: 0.1, line: 1.7, edge: { pad: 7, sides: 25, rough: 0.7, shadow: [7, 9], shade: "#10120e" }, hot: "#ff6aa9", fail: "#cb0f24", warn: "#f7ab00", pass: "#0b7a3b" },
    dark: { paper: "#fbfaf2", toner: "#10120e", pitch: 5.2, angle: 45, black: 0.2, white: 0.68, grain: 0.1, line: 1.7, edge: { pad: 7, sides: 25, rough: 0.7, shadow: [7, 9], shade: "#5b7340" }, hot: "#ff6aa9", fail: "#d81c32", warn: "#f7ab00", pass: "#0f9a4c" },
  },
  hero: { stamp: "pass", explode: 0, crooked: 1.6, gap: 13, lit: "layer", turn: 7, pad: [0.25, 0.09], shift: 0.03 },
  move: { kind: "slash", first: 820, again: 420, angle: 19 },
});
