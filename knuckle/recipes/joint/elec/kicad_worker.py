"""pcbnew side of the electronics stage. Runs under the SYSTEM python (/usr/bin/python3, which has pcbnew), never imported
by the venv: the stage talks to it with JSON files.

    python3 kicad_worker.py build   spec.json outdir      -> outdir/board.kicad_pcb, board.kicad_pro, board.dsn
    python3 kicad_worker.py import  board.kicad_pcb in.ses out.kicad_pcb
    python3 kicad_worker.py extract board.kicad_pcb out.json
    python3 kicad_worker.py addtracks board.kicad_pcb tracks.json out.kicad_pcb   (own router result)
    python3 kicad_worker.py flip    in.json out.json           (pcbnew's own Flip(): pad positions of a flipped footprint)

Board frame -> KiCad: kx = CX + x, ky = CY - y  (y up in our frame, y down in KiCad), so F.Cu viewed from above is the
FRONT view with x right, y up.
"""
import sys, os, json, math, uuid
import pcbnew

MM = pcbnew.FromMM
CX, CY = 100.0, 100.0


def P(x, y):
    return pcbnew.VECTOR2I(MM(CX + x), MM(CY - y))


def layer_set(which):
    ls = pcbnew.LSET()
    if which in ("F", "both"): ls.AddLayer(pcbnew.F_Cu)
    if which in ("B", "both"): ls.AddLayer(pcbnew.B_Cu)
    return ls


def rule_area(b, layer_names, pts, name="keepout"):
    z = pcbnew.ZONE(b)
    z.SetIsRuleArea(True)
    z.SetDoNotAllowTracks(True); z.SetDoNotAllowVias(True); z.SetDoNotAllowPads(False)
    z.SetDoNotAllowCopperPour(True); z.SetDoNotAllowFootprints(False)
    ls = pcbnew.LSET()
    for n in layer_names:
        ls.AddLayer(pcbnew.F_Cu if n == "F" else pcbnew.B_Cu)
    z.SetLayerSet(ls)
    ol = z.Outline()
    ol.NewOutline()
    for (x, y) in pts:
        ol.Append(MM(CX + x), MM(CY - y))
    z.SetZoneName(name)
    b.Add(z)
    return z


def circle_pts(cx, cy, r, n=24):
    return [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)]


def write_pro(path, spec):
    rules = spec["rules"]
    classes = []
    for c in spec["classes"]:
        classes.append({"name": c["name"], "clearance": rules["clearance"], "track_width": c["track"], "via_diameter": c["via_d"],
                        "via_drill": c["via_drill"], "diff_pair_gap": rules["clearance"], "diff_pair_width": c["track"],
                        "diff_pair_via_gap": rules["clearance"], "microvia_diameter": 0.3, "microvia_drill": 0.1,
                        "wire_width": 6, "bus_width": 12, "line_style": 0, "pcb_color": "rgba(0, 0, 0, 0.000)",
                        "schematic_color": "rgba(0, 0, 0, 0.000)", "priority": 2147483647 if c["name"] == "Default" else 1})
    assigns = [{"netclass": n["cls"], "pattern": n["name"]} for n in spec["nets"] if n["cls"] != "Default"]
    pro = {"meta": {"filename": "board.kicad_pro", "version": 3},
           "board": {"design_settings": {"rules": {"min_clearance": rules["clearance"], "min_track_width": rules["min_track"],
                                                    "min_via_diameter": rules["min_via_d"], "min_through_hole_diameter": rules["min_hole"],
                                                    "min_copper_edge_clearance": rules["edge"], "min_via_annular_width": 0.2,
                                                    "min_hole_clearance": rules["clearance"], "min_hole_to_hole": 0.45,
                                                    "min_microvia_diameter": 0.2, "min_microvia_drill": 0.1},
                                   "defaults": {"copper_line_width": rules["min_track"]},
                                   "rule_severities": {"silk_overlap": "ignore", "silk_over_copper": "ignore", "silk_edge_clearance": "ignore",
                                                        "lib_footprint_issues": "ignore", "lib_footprint_mismatch": "ignore",
                                                        "footprint_type_mismatch": "ignore", "missing_courtyard": "ignore",
                                                        "courtyards_overlap": "ignore", "text_height": "ignore", "text_thickness": "ignore"}}},
           "net_settings": {"classes": classes, "meta": {"version": 4}, "net_colors": None, "netclass_assignments": None,
                            "netclass_patterns": assigns}}
    json.dump(pro, open(path, "w"), indent=1)


def build(specpath, outdir):
    spec = json.load(open(specpath))
    os.makedirs(outdir, exist_ok=True)
    b = pcbnew.CreateEmptyBoard()
    nets = {}
    for n in spec["nets"]:
        ni = pcbnew.NETINFO_ITEM(b, n["name"]); b.Add(ni); nets[n["name"]] = ni
    for m in spec["modules"]:
        fp = pcbnew.FOOTPRINT(b)
        fp.SetReference(m["ref"]); fp.SetValue(m["value"])
        fp.SetFPID(pcbnew.LIB_ID("knuckle", m["ref"]))
        fp.SetPosition(P(m["x"], m["y"]))
        fp.Reference().SetVisible(False); fp.Value().SetVisible(False)
        for pd in m["pads"]:
            pad = pcbnew.PAD(fp)
            pad.SetNumber(pd["name"])
            pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
            pad.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
            pad.SetSize(pcbnew.VECTOR2I(MM(pd["pocket"]), MM(pd["pocket"])))
            pad.SetDrillSize(pcbnew.VECTOR2I(MM(pd["drill"]), MM(pd["drill"])))
            pad.SetLayerSet(layer_set(pd["layers"]))
            pad.SetPosition(P(pd["x"], pd["y"]))
            if pd.get("net"):
                pad.SetNet(nets[pd["net"]])
            fp.Add(pad)
            # the hole is open on the other face too: keep tracks off it
            if pd["layers"] in ("F", "B"):
                other = "B" if pd["layers"] == "F" else "F"
                rule_area(b, [other], circle_pts(pd["x"], pd["y"], pd["pocket"] / 2), f"hole_{m['ref']}_{pd['name']}")
        for mh in m.get("pegs", []):                       # printed pegs on the module's own face stay free of channels
            rule_area(b, [mh["face"]], circle_pts(mh["x"], mh["y"], mh["r"]), f"peg_{m['ref']}")
        # silkscreen outline (front or rear silk)
        if m.get("outline"):
            lay = pcbnew.F_SilkS if m["side"] == "front" else pcbnew.B_SilkS
            pts = m["outline"]
            for i in range(len(pts)):
                a, c = pts[i], pts[(i + 1) % len(pts)]
                seg = pcbnew.PCB_SHAPE(b); seg.SetShape(pcbnew.SHAPE_T_SEGMENT); seg.SetLayer(lay)
                seg.SetStart(P(*a)); seg.SetEnd(P(*c)); seg.SetWidth(MM(0.15)); b.Add(seg)
        b.Add(fp)
    # screw holes + keepouts (no tracks near a screw)
    for i, k in enumerate(spec["screws"]):
        fp = pcbnew.FOOTPRINT(b); fp.SetReference(f"H{i + 1}"); fp.SetPosition(P(k["x"], k["y"]))
        fp.Reference().SetVisible(False); fp.Value().SetVisible(False)
        pad = pcbnew.PAD(fp); pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE); pad.SetAttribute(pcbnew.PAD_ATTRIB_NPTH)
        pad.SetSize(pcbnew.VECTOR2I(MM(k["hole"]), MM(k["hole"]))); pad.SetDrillSize(pcbnew.VECTOR2I(MM(k["hole"]), MM(k["hole"])))
        pad.SetLayerSet(pcbnew.LSET.AllCuMask()); pad.SetPosition(P(k["x"], k["y"])); fp.Add(pad); b.Add(fp)
        rule_area(b, ["F", "B"], circle_pts(k["x"], k["y"], k["r"]), f"screw{i}")
    c = pcbnew.PCB_SHAPE(b); c.SetShape(pcbnew.SHAPE_T_CIRCLE); c.SetLayer(pcbnew.Edge_Cuts)
    c.SetCenter(P(0, 0)); c.SetEnd(P(spec["radius"], 0)); c.SetWidth(MM(0.1)); b.Add(c)
    pcb = os.path.join(outdir, "board.kicad_pcb")
    pcbnew.SaveBoard(pcb, b)                                # (SaveBoard rewrites board.kicad_pro, so ours goes in after it)
    write_pro(os.path.join(outdir, "board.kicad_pro"), spec)
    print(json.dumps({"ok": True, "pcb": pcb}))


def dsn(pcb, out):
    """separate process on purpose: only a fresh load picks up the project's net classes"""
    b = pcbnew.LoadBoard(pcb)
    ok = pcbnew.ExportSpecctraDSN(b, out)
    ns = b.GetDesignSettings().m_NetSettings
    print(json.dumps({"ok": bool(ok), "default_track_mm": ns.GetDefaultNetclass().GetTrackWidth() / 1e6}))


def import_ses(pcb, ses, out, widths_json=None, extract_out=None):
    b = pcbnew.LoadBoard(pcb)
    ok = pcbnew.ImportSpecctraSES(b, ses)
    fixed = 0
    if widths_json:                                          # the router sometimes necks a track down at a pad: restore the class width
        W = json.load(open(widths_json))
        for t in b.GetTracks():
            if t.GetClass() != "PCB_VIA" and t.GetNetname() in W and abs(t.GetWidth() / 1e6 - W[t.GetNetname()]) > 1e-4:
                t.SetWidth(MM(W[t.GetNetname()])); fixed += 1
    pcbnew.SaveBoard(out, b)
    if extract_out:                                          # one process for both: pcbnew takes a second to start
        extract(out, extract_out, b)
    print(json.dumps({"ok": bool(ok), "widths_fixed": fixed}))


def extract(pcb, out, b=None):
    b = b or pcbnew.LoadBoard(pcb)
    mm = lambda v: v / 1e6
    fx = lambda v: mm(v) - CX
    fy = lambda v: CY - mm(v)
    lay = lambda l: "front" if l == pcbnew.F_Cu else "rear"
    tracks, vias, pads = [], [], []
    for t in b.GetTracks():
        if t.GetClass() == "PCB_VIA":
            vias.append({"x": fx(t.GetX()), "y": fy(t.GetY()), "drill": mm(t.GetDrillValue()), "d": mm(t.GetWidth(pcbnew.F_Cu)), "net": t.GetNetname()})
        else:
            tracks.append({"x1": fx(t.GetStart().x), "y1": fy(t.GetStart().y), "x2": fx(t.GetEnd().x), "y2": fy(t.GetEnd().y),
                           "w": mm(t.GetWidth()), "layer": lay(t.GetLayer()), "net": t.GetNetname()})
    for fp in b.GetFootprints():
        for p in fp.Pads():
            pads.append({"ref": fp.GetReference(), "name": p.GetNumber(), "x": fx(p.GetPosition().x), "y": fy(p.GetPosition().y),
                         "net": p.GetNetname(), "drill": mm(p.GetDrillSizeX()), "size": mm(p.GetSizeX()),
                         "layers": "both" if p.IsOnLayer(pcbnew.F_Cu) and p.IsOnLayer(pcbnew.B_Cu) else ("F" if p.IsOnLayer(pcbnew.F_Cu) else "B")})
    json.dump({"tracks": tracks, "vias": vias, "pads": pads}, open(out, "w"))
    print(json.dumps({"tracks": len(tracks), "vias": len(vias)}))


def addtracks(pcb, tracks_json, out):
    """own router result -> tracks and vias in the board"""
    b = pcbnew.LoadBoard(pcb)
    T = json.load(open(tracks_json))
    nets = b.GetNetsByName()
    for t in T["tracks"]:
        s = pcbnew.PCB_TRACK(b)
        s.SetStart(P(t["x1"], t["y1"])); s.SetEnd(P(t["x2"], t["y2"])); s.SetWidth(MM(t["w"]))
        s.SetLayer(pcbnew.F_Cu if t["layer"] == "front" else pcbnew.B_Cu); s.SetNet(nets[t["net"]]); b.Add(s)
    for v in T["vias"]:
        s = pcbnew.PCB_VIA(b)
        s.SetPosition(P(v["x"], v["y"])); s.SetDrill(MM(v["drill"])); s.SetWidth(MM(v["d"]))
        s.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu); s.SetNet(nets[v["net"]]); b.Add(s)
    pcbnew.SaveBoard(out, b)
    print(json.dumps({"ok": True}))


def flip(inp, outp):
    """Place footprints with pcbnew and flip them to the back like KiCad's F key: an independent mirror reference."""
    cases = json.load(open(inp))
    res = []
    for cs in cases:
        b = pcbnew.CreateEmptyBoard()
        fp = pcbnew.FOOTPRINT(b)
        fp.SetPosition(P(cs["x"], cs["y"]))
        for n, (px, py) in cs["pins"].items():
            pad = pcbnew.PAD(fp); pad.SetNumber(n); pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE); pad.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
            pad.SetSize(pcbnew.VECTOR2I(MM(1.6), MM(1.6))); pad.SetDrillSize(pcbnew.VECTOR2I(MM(1.0), MM(1.0)))
            pad.SetPosition(P(cs["x"] + px, cs["y"] + py)); fp.Add(pad)
        b.Add(fp)
        fp.SetOrientationDegrees(cs["theta"])
        if cs["side"] == "rear":
            fp.Flip(P(cs["x"], cs["y"]), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
        out = {}
        for pad in fp.Pads():
            out[pad.GetNumber()] = [pad.GetPosition().x / 1e6 - CX, CY - pad.GetPosition().y / 1e6]
        res.append(out)
    json.dump(res, open(outp, "w"))


if __name__ == "__main__":
    cmd = sys.argv[1]
    {"build": lambda: build(sys.argv[2], sys.argv[3]), "dsn": lambda: dsn(sys.argv[2], sys.argv[3]), "import": lambda: import_ses(*sys.argv[2:7]),
     "extract": lambda: extract(sys.argv[2], sys.argv[3]), "addtracks": lambda: addtracks(*sys.argv[2:5]),
     "flip": lambda: flip(sys.argv[2], sys.argv[3])}[cmd]()
