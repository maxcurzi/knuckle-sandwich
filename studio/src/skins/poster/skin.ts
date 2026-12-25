/** POSTER. A wall of wheat-pasted bills is a sandwich too: every layer is a band with its own lettering and its own inks, and going there rips the wall down to it.
 *  Frames lean, tear and shout; instruments are pasted on top, level, on clean paper. Three inks: key black, cobalt and (for talk only) hot pink. */
import { defineSkin } from "../types";

const any = (stretch: number | "fit", italic = false) => ({ family: "Anybody", weight: 900, italic, stretch }) as const;
const layer = { load: { family: "Shrikhand" }, output: { family: "Ultra", track: -0.02 }, reducer: { family: "Grenze Gotisch", weight: 900 }, motor: any("fit"), board: { family: "Bungee Inline" }, bay: { family: "Matemasie", track: -0.02 }, cap: { family: "Saira Stencil One" } } as const;

export default defineSkin({
  id: "poster", name: "Poster", blurb: "Torn paper posters", order: 2,
  color: {
    light: {
      "--ground": "#b7b3bd", "--ground-2": "#8f8a99", "--on-ground": "#14111c", "--on-ground-2": "#38333f",
      "--shard": "#2337e6", "--on-shard": "#ffffff", "--on-shard-2": "#dfe3ff", "--under": "#14111c59", "--fibre": "#ffffff",
      "--sheet": "#fcfbfa", "--sheet-up": "#ffffff", "--sheet-down": "#eceaef", "--rule": "#d8d4dd", "--rule-strong": "#9a94a6",
      "--ink": "#14111c", "--ink-2": "#474252", "--ink-3": "#635d70", "--slab-ink": "#14111c", "--on-slab-ink": "#fcfbfa",
      "--paint": "#b4c9e6", "--paint-deep": "#2337e6", "--on-deep": "#ffffff",
      "--pink": "#ff62b0", "--pink-soft": "#ffc9e2", "--pink-ink": "#a80f5e", "--on-pink": "#14111c",
      "--fail": "#cf0f1c", "--on-fail": "#ffffff", "--fail-ink": "#b80d19", "--warn": "#f3ab00", "--on-warn": "#14111c", "--warn-ink": "#7a5000", "--pass": "#11803e", "--on-pass": "#ffffff", "--pass-ink": "#0d6b33",
      "--s1": "#0d82b8", "--s2": "#d4581a", "--s3": "#008a76", "--s4": "#9a7400", "--s5": "#7a56b0", "--s6": "#5d7a1f", "--quiet": "#8b8697", "--grid": "#e7e4eb", "--axis": "#8f8a99",
      "--art-shard": "#2337e6", "--art-glint": "#dbd7dc", "--stock-a": "#b4c9e6", "--stock-b": "#dbd7dc", "--stock-c": "#e9dfc9", "--key": "#14111c", "--fail-wash": "#fbdcdd", "--warn-wash": "#fdebc4",
    },
    dark: {
      "--ground": "#17151d", "--ground-2": "#2c2836", "--on-ground": "#f3f0f8", "--on-ground-2": "#c4bfd0",
      "--shard": "#3a4ff2", "--on-shard": "#ffffff", "--on-shard-2": "#e1e5ff", "--under": "#00000099", "--fibre": "#a7a1b3",
      "--sheet": "#24212d", "--sheet-up": "#292633", "--sheet-down": "#322e3d", "--rule": "#403b4d", "--rule-strong": "#766f88",
      "--ink": "#f3f0f8", "--ink-2": "#c4bfd0", "--ink-3": "#aaa4b8", "--slab-ink": "#f3f0f8", "--on-slab-ink": "#14111c",
      "--paint": "#2c4066", "--paint-deep": "#9aa8ff", "--on-deep": "#14111c",
      "--pink": "#ff6cb6", "--pink-soft": "#5e2b4a", "--pink-ink": "#ff9acb", "--on-pink": "#14111c",
      "--fail": "#d92532", "--on-fail": "#ffffff", "--fail-ink": "#ff8d94", "--warn": "#f5b521", "--on-warn": "#14111c", "--warn-ink": "#f5b521", "--pass": "#2fae62", "--on-pass": "#0b130d", "--pass-ink": "#67d493",
      "--s1": "#2f97cc", "--s2": "#dd6a35", "--s3": "#1ba392", "--s4": "#b98a10", "--s5": "#9a80dc", "--s6": "#7a9a3a", "--quiet": "#7d778c", "--grid": "#353140", "--axis": "#736d82",
      "--art-shard": "#3a4ff2", "--art-glint": "#3a3644", "--stock-a": "#2c4066", "--stock-b": "#3a3644", "--stock-c": "#4a4335", "--key": "#0c0a12", "--fail-wash": "#4a1a24", "--warn-wash": "#44361a",
    },
  },
  vars: {
    "--display-style": "normal", "--display-skew": "-8deg", "--h2-stretch": "70%", "--hand": '"Permanent Marker"', "--typed": '"Special Elite"',
    "--btn": "polygon(0 0, 100% 5%, 98% 100%, 1% 95%)", "--chip": "polygon(0 6%, 100% 0, 98% 94%, 2% 100%)", "--mark": "none",
    "--snap": "cubic-bezier(.16,1.4,.4,1)", "--ground-tilt": "0deg", "--row-hit": "none",
  },
  quiet: { vars: { "--btn": "none", "--chip": "none" }, light: { "--ground": "#d3d0d7", "--ground-2": "#d3d0d7", "--shard": "#34406f", "--art-shard": "#4a5688" }, dark: { "--ground": "#1a1820", "--ground-2": "#1a1820", "--shard": "#3f4a7d", "--art-shard": "#3f4a7d" } },
  plates: {
    sheet: { edges: "tkkk", lean: [0, 3, 0, -2, 0, 0, 0, 0], shadow: [4, 5] },
    note: { edges: "cctc", lean: [2, 0, -1, 2, 0, -2, -1, 1], shadow: [4, 5], hold: "tape" },
    shout: { edges: "cccc", lean: [0, 5, 0, -3, -3, 0, 3, -4], shadow: [4, 5], fill: "var(--tone)", ink: "var(--on-tone)" },
    talk: { edges: "tctc", lean: [2, 0, -2, 3, 0, 0, -2, -2], shadow: [4, 5], fill: "var(--pink)", ink: "var(--on-pink)" },
    card: { edges: "tccc", lean: [0, 0, -2, 2, 0, -2, 2, 0], shadow: [3, 4], hold: "staple" },
    dark: { edges: "cccc", lean: [0, 3, -2, 0, 2, -3, 0, 0], shadow: [4, 5], fill: "var(--slab-ink)", ink: "var(--on-slab-ink)" },
    tag: { edges: "cccc", lean: [0, 2, -1, 0, 0, -2, 1, 0], shadow: [2, 3], fill: "var(--slab-ink)", ink: "var(--on-slab-ink)" },
    side: { edges: "kkkt", lean: [6, 0, 0, 0, 0, 0, -4, 0], shadow: [-5, 0] },
    head: { edges: "kttk", lean: [0, 0, 0, 0, 0, -6, 0, 0], shadow: [3, 5], fill: "var(--stock)", ink: "var(--on-stock)" },
    blade: { edges: "ktck", lean: [0, 0, -8, 0, -4, -4, 0, 2], shadow: [3, 4] },
  },
  rail: {
    knife: 0, gap: 0, tilt: 11, left: "flat", right: "torn", out: 16, spike: 0, warp: true, filling: false, caption: "slip",
    slab: {
      load: { fill: "var(--stock-a)", ink: "var(--ink)", ghost: "var(--fibre)" }, output: { fill: "var(--sheet)", ink: "var(--ink)", ghost: "var(--stock-a)" }, reducer: { fill: "#14111c", ink: "#fcfbfa", ghost: "#2a40f0" },
      motor: { fill: "var(--shard)", ink: "#ffffff", ghost: "#14111c" }, board: { fill: "var(--sheet)", ink: "var(--paint-deep)" }, bay: { fill: "var(--stock-c)", ink: "var(--ink)", ghost: "var(--fibre)" }, cap: { fill: "var(--stock-b)", ink: "var(--ink)", ghost: "var(--fibre)" },
    },
    open: { fill: "var(--pink)", ink: "var(--on-pink)", ghost: "#ffffff" },
  },
  lettering: {
    layer, poster: { board: { family: "Monoton" } }, brand: any("fit"),
    name: { kind: "block", tilt: -3, ghost: "var(--key)", faces: [{ face: any(74), scale: 1 }], papers: [{ fill: "transparent", ink: "#ffffff" }] },
  },
  words: {
    layer: { load: "Up and at 'em", output: "Hard head", reducer: "Clench your teeth", motor: "Steady hands", board: "So many wires", bay: "The brainy bit", cap: "Home made" },
    robot: { load: "The big pull", output: "The weakest link", reducer: "Weed by weed", motor: "All four wheels down", board: "Full of beans", bay: "Aim for the middle", cap: "Home made" },
    open: { load: "Up and at 'em", output: "Hard head", reducer: "Clench your teeth", motor: "Steady hands", board: "Not a word", bay: "Second helping", cap: "Home made" },
    stamp: { fail: "Postponed", warn: "Almost", pass: "Show's on" }, home: "The whole bill",
  },
  ink: {
    light: { paper: "#fdfcfb", toner: "#14111c", pitch: 4, angle: 22, black: 0.18, white: 0.66, grain: 0.05, line: 1.5, edge: { pad: 6, sides: 27, rough: 0.7, shadow: [5, 7], shade: "#14111c70" },
      parts: { housing: { ink: "#2a40f0", light: 0.55, shade: 1 }, output: { ink: "#2a40f0", light: 0.2, shade: 1 }, gear: { ink: "#2a40f0", light: 0.12, shade: 0.75 }, board: { ink: "#2a40f0", light: 0.6, shade: 1 }, copper: { ink: "#2a40f0", light: 1, shade: 1 } }, hot: "#ff5cad", fail: "#cf0f1c", warn: "#f3ab00", pass: "#11803e" },
    dark: { paper: "#dcd8e2", toner: "#14111c", pitch: 4, angle: 22, black: 0.18, white: 0.66, grain: 0.05, line: 1.5, edge: { pad: 6, sides: 27, rough: 0.7, shadow: [5, 7], shade: "#00000090" },
      parts: { housing: { ink: "#2a40f0", light: 0.55, shade: 1 }, output: { ink: "#2a40f0", light: 0.2, shade: 1 }, gear: { ink: "#2a40f0", light: 0.12, shade: 0.75 }, board: { ink: "#2a40f0", light: 0.6, shade: 1 }, copper: { ink: "#2a40f0", light: 1, shade: 1 } }, hot: "#ff5cad", fail: "#d92532", warn: "#f5b521", pass: "#2fae62" },
  },
  hero: { stamp: "strip", explode: 0.36, crooked: 1.2, gap: 6, lit: "part", turn: 0, pad: [0.1, 0.05], shift: 0.1 },
  move: { kind: "poster", first: 860, again: 440, angle: 62 },
});
