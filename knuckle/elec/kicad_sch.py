"""KiCad schematic of the netlist (net labels on every pin), then `kicad-cli sch erc` and a netlist export that is compared with the board.
Every pin is passive: ERC here proves that labels and pins connect as intended and nothing is left dangling; it does not judge electrical
sense (that is what the board checks and ngspice are for)."""
from __future__ import annotations
import json, subprocess, uuid
from pathlib import Path
import xml.etree.ElementTree as ET


def _id():
    return str(uuid.uuid4())


def _esc(s):
    return s.replace('"', "'")


def schematic_text(recs: list[dict], nets: list) -> str:
    net_of = {s: n.key for n in nets for s in n.pins}
    root = _id()
    libs, syms, labels = [], [], []
    col_x = {"left": 60.0, "mid": 150.0, "right": 240.0}
    placement = {"xt30": ("left", 0), "tvs": ("left", 1), "cap": ("left", 2), "buck": ("left", 3), "d5v": ("left", 4),
                 "mcu": ("mid", 0), "driver": ("right", 0), "enc": ("right", 1), "can": ("right", 2), "canout": ("right", 3), "oenc": ("right", 4), "motor": ("right", 5)}
    ycur = {"left": 30.0, "mid": 30.0, "right": 30.0}
    for r in sorted(recs, key=lambda r: placement.get(r["key"], ("right", 9))[1]):
        pads = sorted(r["pads"], key=lambda p: p["pin"])
        n = len(pads)
        half = max(1, (n + 1) // 2)
        h = half * 2.54 + 2.54                     # half-height is a multiple of 1.27: pins stay on the connection grid
        w = 20.32
        lib = f'knuckle:{r["ref"]}_{r["key"]}'
        pins = []
        for i, p in enumerate(pads):
            left = i < half
            py = h / 2 - 2.54 - 2.54 * (i if left else i - half)
            px = -(w / 2 + 2.54) if left else (w / 2 + 2.54)
            pins.append((p, px, py, left))

        body = f'(symbol "{r["ref"]}_{r["key"]}_0_1" (rectangle (start {-w / 2:.2f} {h / 2:.2f}) (end {w / 2:.2f} {-h / 2:.2f}) (stroke (width 0.254) (type default)) (fill (type background))))'
        pin_txt = ""
        for k, (p, px, py, left) in enumerate(pins, 1):
            pin_txt += (f'(pin passive line (at {px:.2f} {py:.2f} {0 if left else 180}) (length 2.54) '
                        f'(name "{_esc(p["label"])}" (effects (font (size 1.27 1.27)))) (number "{k}" (effects (font (size 1.27 1.27)))))\n')
        libs.append(f'''(symbol "{lib}" (pin_names (offset 0.5)) (exclude_from_sim no) (in_bom yes) (on_board yes)
  (property "Reference" "{r["ref"][0]}" (at 0 {h / 2 + 1.5:.2f} 0) (effects (font (size 1.27 1.27))))
  (property "Value" "{_esc(r["name"])}" (at 0 {-h / 2 - 1.5:.2f} 0) (effects (font (size 1.27 1.27))))
  (property "Footprint" "" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))
  (property "Datasheet" "" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))
  {body}
  (symbol "{r["ref"]}_{r["key"]}_1_1"
{pin_txt}  ))''')
        col = placement.get(r["key"], ("right", 9))[0]
        g = lambda v: round(v / 1.27) * 1.27
        cx, cy = g(col_x[col]), g(ycur[col] + h / 2)
        ycur[col] += h + 12.0
        syms.append(f'''(symbol (lib_id "{lib}") (at {cx:.2f} {cy:.2f} 0) (unit 1) (exclude_from_sim no) (in_bom yes) (on_board yes) (dnp no) (uuid "{_id()}")
  (property "Reference" "{r["ref"]}" (at {cx:.2f} {cy - h / 2 - 3:.2f} 0) (effects (font (size 1.27 1.27))))
  (property "Value" "{_esc(r["name"])}" (at {cx:.2f} {cy + h / 2 + 3:.2f} 0) (effects (font (size 1.27 1.27))))
  (property "Footprint" "" (at {cx:.2f} {cy:.2f} 0) (effects (font (size 1.27 1.27)) (hide yes)))
  (property "Datasheet" "" (at {cx:.2f} {cy:.2f} 0) (effects (font (size 1.27 1.27)) (hide yes)))
  (instances (project "knuckle" (path "/{root}" (reference "{r["ref"]}") (unit 1)))))''')
        for k, (p, px, py, left) in enumerate(pins, 1):
            net = net_of[f'{r["key"]}.{p["pin"]}']
            x = cx + px; y = cy - py
            labels.append(f'(label "{net}" (at {x:.2f} {y:.2f} {180 if left else 0}) (effects (font (size 1.27 1.27)) (justify {"right" if left else "left"} bottom)) (uuid "{_id()}"))')
    return f'''(kicad_sch (version 20250114) (generator "knuckle") (generator_version "1.0") (uuid "{root}") (paper "A2")
  (title_block (title "Knuckle circuit carrier: netlist") (comment 1 "Generated from the same netlist as the board; every pin is passive, so ERC checks connectivity only"))
  (lib_symbols
{chr(10).join(libs)}
  )
{chr(10).join(syms)}
{chr(10).join(labels)}
  (sheet_instances (path "/" (page "1")))
)
'''


def write_and_check(recs, nets, out_dir: Path, tmp: Path, board_pads=None):
    """-> {"erc": {...}, "netlist_matches_board": bool, "mismatches": [...]}"""
    sch = tmp / "knuckle.kicad_sch"
    sch.write_text(schematic_text(recs, nets))
    pro = {"meta": {"filename": "knuckle.kicad_pro", "version": 1}, "erc": {"rule_severities": {"lib_symbol_issues": "ignore", "lib_symbol_mismatch": "ignore", "footprint_link_issues": "ignore"}}}
    (tmp / "knuckle.kicad_pro").write_text(json.dumps(pro))
    erc_json = tmp / "erc.json"
    r = subprocess.run(["kicad-cli", "sch", "erc", "--format", "json", "--severity-all", "-o", str(erc_json), str(sch)], capture_output=True, text=True)
    res = {"ran": erc_json.exists(), "stderr": r.stderr[-300:]}
    if erc_json.exists():
        d = json.loads(erc_json.read_text())
        viol = [v for s in d.get("sheets", []) for v in s.get("violations", [])]
        by = {}
        for v in viol:
            by[v["type"]] = by.get(v["type"], 0) + 1
        res.update({"violations": by, "n": len(viol), "details": [{"type": v["type"], "desc": v["description"]} for v in viol[:10]]})
    xml = tmp / "knuckle.xml"
    subprocess.run(["kicad-cli", "sch", "export", "netlist", "--format", "kicadxml", "-o", str(xml), str(sch)], capture_output=True, text=True)
    mism = []
    if xml.exists():
        tree = ET.parse(xml).getroot()
        got = {}
        for net in tree.iter("net"):
            name = net.get("name").lstrip("/")
            nodes = {(n.get("ref"), n.get("pin")) for n in net.iter("node")}
            got[name] = nodes
        # our nets as (ref, pin number) where the number is the pin's index in the module's sorted pad list
        want = {}
        for n in nets:
            want[n.key] = set()
        num = {}
        for r in recs:
            for k, p in enumerate(sorted(r["pads"], key=lambda p: p["pin"]), 1):
                num[(r["key"], p["pin"])] = (r["ref"], str(k))
        for n in nets:
            for s in n.pins:
                mk, pk = s.split(".")
                want[n.key].add(num[(mk, pk)])
        for k in sorted(set(want) | set(got)):
            if want.get(k) != got.get(k):
                mism.append(k)
    else:
        mism.append("netlist export failed")
    # schematic against the BOARD file: net of every pad as KiCad reads it from the routed .kicad_pcb
    bmis = []
    if board_pads is not None and xml.exists():
        name_of = {(r["ref"], str(k)): p["pin"] for r in recs for k, p in enumerate(sorted(r["pads"], key=lambda p: p["pin"]), 1)}
        sch_pin_net = {}
        for k, nodes in got.items():
            for ref, pin in nodes:
                sch_pin_net[(ref, name_of.get((ref, pin), pin))] = k
        for q in board_pads:
            if q["net"] and sch_pin_net.get((q["ref"], q["name"])) != q["net"]:
                bmis.append(f'{q["ref"]}.{q["name"]}: board {q["net"]}, schematic {sch_pin_net.get((q["ref"], q["name"]))}')
        res["board_pads_checked"] = len([q for q in board_pads if q["net"]])
    res["board_mismatches"] = bmis
    res["netlist_matches_netlist"] = not mism
    res["mismatches"] = mism
    out_dir.joinpath("schematic.kicad_sch").write_text(sch.read_text())
    subprocess.run(["kicad-cli", "sch", "export", "svg", "-o", str(tmp), str(sch)], capture_output=True, text=True)
    svg = tmp / "knuckle.svg"
    if svg.exists():
        out_dir.joinpath("schematic_kicad.svg").write_text(svg.read_text())
    out_dir.joinpath("erc.json").write_text(json.dumps(res, indent=1))
    return res
