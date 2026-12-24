import { Commentable, fileUrl, hasFile, useDesign } from "../../kit";
import type { PrintFile } from "./types";

interface Item { name: string; what: string; files: string[]; made: string; entity: string }
const ITEMS: Item[] = [
  { name: "Sliced plates (3MF)", what: "Open in Bambu Studio and print.", files: [], made: "print", entity: "file:plate_00" },
  { name: "Assembly (STEP)", what: "Every part in place, for any CAD program.", files: ["assembly.step"], made: "mechanics", entity: "part:carrier" },
  { name: "Circuit carrier (STEP)", what: "The printed carrier with its wire channels.", files: ["carrier.step"], made: "carrier", entity: "part:carrier" },
  { name: "Board project (KiCad)", what: "The routed carrier as a KiCad 9 project.", files: ["board.kicad_pcb", "board.kicad_pro"], made: "electronics", entity: "part:carrier" },
  { name: "Gerbers (zip)", what: "For a board house, if you would rather have the carrier etched than printed.", files: ["gerbers.zip"], made: "electronics", entity: "check:elec.gerbers" },
  { name: "Wiring sheets", what: "Both faces of the carrier with every wire, pin and junction named. For the wall above the bench.", files: ["wiring_sheet_front.svg", "wiring_sheet_rear.svg"], made: "carrier", entity: "file:wire_sheet" },
  { name: "Heat ring (sheet metal)", what: "The outline for a laser or a waterjet, and a drawing to print at full size.", files: ["parts/heat_ring.dxf", "parts/heat_ring.pdf"], made: "mechanics", entity: "part:heat_ring" },
  { name: "Wire cut list", what: "Every piece of copper, in fitting order, as data. The Wiring page walks you through it.", files: ["wire_sheet.json"], made: "carrier", entity: "file:wire_sheet" },
  { name: "Firmware (PlatformIO project)", what: "Build it and flash it onto the microcontroller.", files: ["firmware.zip"], made: "firmware", entity: "file:firmware.zip" },
  { name: "Simulation (FMU)", what: "The plant model for Simulink, OpenModelica and other FMI tools.", files: ["knuckle.fmu"], made: "plant", entity: "file:knuckle.fmu" },
  { name: "Simulation (MuJoCo)", what: "The same joint as a MuJoCo model.", files: ["joint.xml"], made: "plant", entity: "file:joint.xml" },
  { name: "Parts list (CSV)", what: "The shopping list for a spreadsheet.", files: ["bom.csv"], made: "bom", entity: "file:bom.csv" },
];

export function Downloads({ print }: { print: PrintFile | undefined }) {
  const { manifest } = useDesign();
  if (!manifest) return null;
  const rows = ITEMS.map((it) => {
    const files = it.made === "print" ? (print?.plates ?? []).flatMap((p) => [p.file, p.project]) : it.files;
    const have = files.filter((f) => hasFile(manifest, f) || hasFile(manifest, f.split("/").pop()!));
    return { ...it, have, ready: have.length > 0 };
  });
  return (
    <ul className="bu-downloads">{rows.map((r) => (
      <Commentable as="li" look="row" key={r.name} entity={r.entity} className={r.ready ? "" : "off"}>
        <span><b>{r.name}</b><span className="k-note">{r.what}</span></span>
        <span className="bu-dlb">{r.ready ? r.have.map((f) => <a key={f} className="k-btn small" href={fileUrl(manifest, f)} download>{f.split("/").pop()}</a>) : <span className="k-note">Not in this version. The step “{r.made}” makes it.</span>}</span>
      </Commentable>))}</ul>
  );
}
