/** What a skin is: data. Views and components never ask which skin is on; they use roles and tokens, and the engine reads this.
 *  A new skin is a new folder with a skin.ts that default-exports one of these (and, if it wants, a skin.css scoped to [data-skin="<id>"]). */
import { KIND, type LayerId } from "../data/layers";
import type { Stuff } from "../stage/materials";

export type Vars = Record<`--${string}`, string>;
export type Tone = "fail" | "warn" | "pass";

/** A typeface for big words. stretch "fit" uses the width axis of a variable face; without it the word is pulled to size like type on a photocopier. */
export interface Face { family: string; weight?: number; italic?: boolean; stretch?: "fit" | number; /** closes the gaps between letters, em */ track?: number }

/** How a piece of paper is cut. Edges run top, right, bottom, left: "c" scissors, "t" torn, "k" knife (dead straight). */
export interface Cut {
  edges: string;
  /** corner offsets in px: top-left x y, top-right x y, bottom-right x y, bottom-left x y */
  lean?: readonly [number, number, number, number, number, number, number, number];
  /** extra slant of the left and right edge, as a share of the height, and where it stops (px) */
  slant?: readonly [left: number, right: number, max: number];
  /** hard shadow */
  shadow?: readonly [number, number];
  fill?: string; ink?: string; shade?: string;
  /** something that holds the paper in place */
  hold?: "tape" | "staple" | "none";
}
export type PlateRole = "sheet" | "note" | "shout" | "talk" | "card" | "dark" | "tag" | "side" | "head" | "blade";

/** The sandwich as navigation: one recipe for all slabs, two to seven of them. */
export interface RailLook {
  /** the right-hand ends follow one straight cut: px lost per px of height */
  knife: number;
  gap: number;
  /** downhill, uphill, downhill: px each cut runs off the level */
  tilt: number;
  left: "flat" | "torn" | "cut"; right: "knife" | "torn" | "cut";
  /** the open slab: how far it sticks out, and whether it stabs a spike into the page */
  out: number; spike: number;
  /** warp the word into the slab's crooked shape */
  warp: boolean;
  /** show the layer's own parts sticking out between the slabs (on the phone menu and on hover) */
  filling: boolean;
  /** caption below the word, or in the corner on its own slip */
  caption: "under" | "slip";
  /** surface per layer: fill, ink and ghost plate */
  slab: Record<LayerId, { fill: string; ink: string; ghost?: string; hatch?: boolean }>;
  open: { fill: string; ink: string; ghost?: string };
}

/** The joint's name. Ransom letters are allowed here and nowhere else. */
export interface NameLook {
  kind: "ransom" | "block";
  faces: { face: Face; scale: number }[];
  papers: { fill: string; ink: string; pattern?: "dots" | "lines" }[];
  tilt: number; ghost?: string;
}

/** Second ink of a part: how much of it lies in the light and in the shade, 0..1. */
export interface PartInk { ink: string; light: number; shade: number }
export interface InkLook {
  paper: string; toner: string;
  /** screen: css px between dots, degrees */
  pitch: number; angle: number;
  /** tones darker than `black` run solid, lighter than `white` stay bare */
  black: number; white: number; grain: number;
  /** width of the drawn outline, css px */
  line: number;
  /** the cut-out: margin of paper around the part, how roughly it was cut, hard shadow */
  edge: { pad: number; sides: number; rough: number; torn?: boolean; shadow: readonly [number, number]; shade: string; rim?: string };
  parts?: Partial<Record<Stuff, PartInk>>;
  /** an open design brings the colour of every part itself: how much of it is printed */
  paint?: { light: number; shade: number };
  /** tones of parts that say something */
  hot: string; fail: string; warn: string; pass: string;
}
/** How the joint lies on the overview. */
export interface HeroLook { /** how the verdict is repeated on the picture: a rubber stamp, a strip pasted across, or only when everything passes */ stamp: "stamp" | "strip" | "pass"; explode: number | "auto"; crooked: number; gap: number; lit: "layer" | "part"; turn: number; /** share of the free height at top and bottom */ pad: readonly [number, number]; shift: number }

/** The page change. All kinds share one engine: cover, swap behind the cover, reveal. Never over the verdict, any press skips it. */
export interface MoveLook {
  kind: "slash" | "poster" | "rip";
  /** ms: the first time a layer is opened, and every time after that */
  first: number; again: number;
  /** angle of the cut in degrees */
  angle: number;
}

export interface Skin {
  id: string; name: string; /** one line for the switch */ blurb: string; order: number;
  color: { light: Vars; dark: Vars };
  vars?: Vars;
  /** overrides while the quiet switch is on */
  quiet?: { vars?: Vars; light?: Vars; dark?: Vars };
  plates: Record<PlateRole, Cut>;
  rail: RailLook;
  lettering: { /** the big word of each layer in the rail and at the top of its page */ layer: Record<LayerId, Face>; /** the same at full size, if it differs */ poster?: Partial<Record<LayerId, Face>>; brand: Face; name: NameLook };
  words: { /** a shout per layer: attitude, never information */ layer: Record<LayerId, string>; /** the same for a robot */ robot: Record<LayerId, string>; /** and for a design whose slabs can be anything */ open: Record<LayerId, string>; stamp: Record<Tone, string>; home: string };
  ink: { light: InkLook; dark: InkLook };
  hero: HeroLook;
  move: MoveLook;
}
export const defineSkin = (s: Skin) => s;
/** The shouts for the kind of design on screen. */
export const shout = (w: Skin["words"]) => w[KIND.shouts];
