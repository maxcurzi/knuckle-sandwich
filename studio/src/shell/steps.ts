/** The steps of every pipeline in plain words, in the order they run. A joint has fourteen, an open design four. */
import { useEffect, useState } from "react";

const STEP: Record<string, string> = {
  size: "Sizing", layout: "Stack", electronics: "Circuit", carrier: "Carrier", mechanics: "Parts", plant: "Model", control: "Control", learn: "Learning", firmware: "Firmware", stress: "Stress", print: "Slicing", bom: "Shopping", guide: "Guide",
  numbers: "Numbers and checks", model: "Shape and tools", papers: "Drawings and lists", pack: "Packing",
};
const ORDER = Object.keys(STEP);
export const stepName = (s: string) => STEP[s] ?? s;
export const rank = (s: string) => (ORDER.indexOf(s) + 100) % 100;
/** Draws again every so often while something runs. */
export function useClock(on: boolean, ms = 200) { const [, t] = useState(0); useEffect(() => { if (!on) return; const i = setInterval(() => t((v) => v + 1), ms); return () => clearInterval(i); }, [on, ms]); }
