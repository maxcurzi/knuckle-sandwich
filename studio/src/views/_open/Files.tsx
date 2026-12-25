/** Files to take away. Each one says what it is and what opens it. */
import { fileUrl, type Manifest } from "../../kit";
import "./open.css";

const WHAT: Record<string, string> = { step: "for a CAD program", stl: "for the slicer", "3mf": "ready for the slicer", dxf: "for the laser or the router", csv: "table", json: "numbers for a program", png: "picture", jpg: "picture", svg: "drawing", glb: "3D model with colours", py: "Python", ino: "for the Arduino program", cpp: "C++", c: "C", h: "C header", frd: "for the CalculiX viewer", inp: "input of the tool", net: "netlist", cir: "circuit for SPICE", txt: "text", md: "text", pdf: "document", zip: "archive", gbr: "for the board maker", kicad_pcb: "for KiCad", kicad_sch: "for KiCad", vtu: "for ParaView", vtk: "for ParaView", msh: "mesh", nec: "for NEC", s2p: "for a network analyser", wav: "sound" };
export const kindOfFile = (f: string) => { const e = f.split(".").pop()!.toLowerCase(); return WHAT[e] ?? `${e} file`; };
export function Files({ m, files }: { m: Manifest; files: [name: string, path: string][] }) {
  return <ul className="op-files">{files.map(([name, path]) => <li key={path}><a className="k-link" href={fileUrl(m, path)} download={path.split("/").pop()}>{name.split("/").pop()}</a><span className="k-note">{kindOfFile(path)}</span></li>)}</ul>;
}
