/** What an arrow can carry. Each kind has its own line and its own sign, so nobody needs the colours of a screen to tell them apart. */
import type { ReactNode } from "react";
import type { Link } from "../../kit";

export type Carries = Link["carries"];
interface Style { word: string; w: number; dash?: string; /** a second line inside, in the colour of the paper */ core?: number; sign: ReactNode }
const line = (d: string, w = 1.8) => <path d={d} fill="none" stroke="currentColor" strokeWidth={w} strokeLinejoin="miter" />;
const solid = (d: string) => <path d={d} fill="currentColor" />;
export const CARRIES: Record<Carries, Style> = {
  force: { word: "force", w: 6, sign: <>{line("M1 8h8M14 2v12", 2.4)}{solid("M7 3.500 13 8 7 12.500z")}</> },
  motion: { word: "motion", w: 6, core: 2, sign: <>{line("M12.800 9.500A5.200 5.200 0 1 1 11.500 4.200", 2.2)}{solid("M8.800 5.600 14.500 6.300 13 .8z")}</> },
  power: { word: "power", w: 4, sign: solid("M9.500 0 2.500 9h4.300L5.500 16 13.500 6.500H8.800z") },
  signal: { word: "signal", w: 2, sign: line("M0 12h3.500V4h4.500v8h4.500V4H16") },
  data: { word: "data", w: 3, dash: "3 3", sign: solid("M1 2h5v5H1zM10 2h5v5h-5zM5.500 9h5v5h-5z") },
  heat: { word: "heat", w: 4, dash: "2 2", sign: line("M3.500 15c-2.500-3 2.500-4.500 0-7s2.500-4.500 0-7M8.500 15c-2.500-3 2.500-4.500 0-7s2.500-4.500 0-7M13.500 15c-2.500-3 2.500-4.500 0-7s2.500-4.500 0-7") },
  fluid: { word: "liquid", w: 5, dash: "16 4", sign: solid("M8 0c3.500 4.500 5.500 7 5.500 10a5.500 5.500 0 0 1-11 0C2.500 7 4.500 4.500 8 0z") },
  air: { word: "air", w: 3, dash: "9 5", sign: line("M0 5.500h9.500a2.300 2.300 0 1 0-2.200-3M0 9h13a2.300 2.300 0 1 1-2.200 3M0 12.500h6.500") },
  light: { word: "light", w: 2.5, dash: "12 4 2 4", sign: <>{solid("M8 4.500a3.500 3.500 0 1 1 0 7 3.500 3.500 0 0 1 0-7z")}{line("M8 0v3M8 13v3M0 8h3M13 8h3M2.300 2.300l2.100 2.100M11.600 11.600l2.100 2.100M13.700 2.300l-2.100 2.100M4.400 11.600l-2.100 2.100")}</> },
  sound: { word: "sound", w: 3, dash: "2 5", sign: <>{solid("M0 5.500h3L8 1.500v13L3 10.500H0z")}{line("M10.500 5c1.700 2 1.700 4 0 6M13 2.500c3 3.500 3 7.500 0 11")}</> },
  radio: { word: "radio", w: 2, dash: "8 3 2 3 2 3", sign: <>{line("M8 7v9M4.500 9.500a5 5 0 0 1 0-6M11.500 9.500a5 5 0 0 0 0-6M2 12a8.500 8.500 0 0 1 0-11M14 12a8.500 8.500 0 0 0 0-11")}{solid("M6 4.500h4v4H6z")}</> },
  material: { word: "material", w: 7, dash: "12 2", sign: line("M1.500 4.500 8 1.500l6.500 3v7L8 14.500l-6.500-3zM1.500 4.500 8 7.500l6.500-3M8 7.500v7") },
};
export const Sign = ({ of, x = 0, y = 0, s = 15 }: { of: Carries; x?: number; y?: number; s?: number }) => <g transform={`translate(${x} ${y}) scale(${s / 16})`} className="dg-sign">{CARRIES[of].sign}</g>;
export function Stroke({ of, d }: { of: Carries; d: string }) {
  const c = CARRIES[of];
  return <><path d={d} className="dg-line" strokeWidth={c.w} strokeDasharray={c.dash} />{c.core && <path d={d} className="dg-core" strokeWidth={c.core} />}</>;
}
