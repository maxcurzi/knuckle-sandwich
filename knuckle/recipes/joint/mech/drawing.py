"""Workshop files for the one sheet-metal part, the heat ring: a DXF for a laser cutter, and a 1:1 drawing (PDF and SVG, A4) to glue on the sheet and drill through.

All three come from shapes.heat_ring_plan, the same outline the solid is built from.
"""
from __future__ import annotations
import math, zlib
from pathlib import Path
from .shapes import heat_ring_plan

W, H = 210.0, 297.0                                                 # A4, mm
FONT = 3.2


class Sheet:
    """Lines, circles and text on an A4 page in mm (y up), written as SVG and as PDF without any extra library."""

    def __init__(self):
        self.ops = []

    def line(self, x0, y0, x1, y1, w=0.18, dash=False):
        self.ops.append(("L", x0, y0, x1, y1, w, dash))

    def circle(self, x, y, r, w=0.35):
        self.ops.append(("C", x, y, r, w))

    def arc_path(self, pts, w=0.35):
        self.ops.append(("P", pts, w))

    def text(self, x, y, s, size=FONT, anchor="start"):
        self.ops.append(("T", x, y, s, size, anchor))

    def svg(self):
        o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:g}mm" height="{H:g}mm" viewBox="0 0 {W:g} {H:g}" fill="none" stroke="#111" font-family="Helvetica, Arial, sans-serif">', f'<rect width="{W:g}" height="{H:g}" fill="#fff" stroke="none"/>']
        for q in self.ops:
            if q[0] == "L":
                o.append(f'<line x1="{q[1]:.3f}" y1="{H - q[2]:.3f}" x2="{q[3]:.3f}" y2="{H - q[4]:.3f}" stroke-width="{q[5]}"' + (' stroke-dasharray="4 1 0.6 1"' if q[6] else "") + "/>")
            elif q[0] == "C":
                o.append(f'<circle cx="{q[1]:.3f}" cy="{H - q[2]:.3f}" r="{q[3]:.3f}" stroke-width="{q[4]}"/>')
            elif q[0] == "P":
                o.append('<polygon points="' + " ".join(f"{x:.3f},{H - y:.3f}" for x, y in q[1]) + f'" stroke-width="{q[2]}"/>')
            else:
                t = q[3].replace("&", "&amp;").replace("<", "&lt;")
                o.append(f'<text x="{q[1]:.3f}" y="{H - q[2]:.3f}" font-size="{q[4]}" text-anchor="{q[5]}" fill="#111" stroke="none">{t}</text>')
        return "\n".join(o + ["</svg>"]) + "\n"

    def pdf(self):
        k = 72 / 25.4; f = lambda v: f"{v * k:.3f}"; c = ["1 J 1 j"]
        for q in self.ops:
            if q[0] == "L":
                c.append(f"{f(q[5])} w " + (f"[{f(4)} {f(1)} {f(0.6)} {f(1)}] 0 d " if q[6] else "[] 0 d ") + f"{f(q[1])} {f(q[2])} m {f(q[3])} {f(q[4])} l S")
            elif q[0] in "CP":
                if q[0] == "C":
                    x, y, r, w = q[1:]; b = r * 0.5522847
                    c.append(f"{f(w)} w [] 0 d {f(x + r)} {f(y)} m {f(x + r)} {f(y + b)} {f(x + b)} {f(y + r)} {f(x)} {f(y + r)} c {f(x - b)} {f(y + r)} {f(x - r)} {f(y + b)} {f(x - r)} {f(y)} c "
                             f"{f(x - r)} {f(y - b)} {f(x - b)} {f(y - r)} {f(x)} {f(y - r)} c {f(x + b)} {f(y - r)} {f(x + r)} {f(y - b)} {f(x + r)} {f(y)} c s")
                else:
                    p = q[1]; c.append(f"{f(q[2])} w [] 0 d {f(p[0][0])} {f(p[0][1])} m " + " ".join(f"{f(x)} {f(y)} l" for x, y in p[1:]) + " s")
            else:
                s = q[3].encode("latin-1", "replace").decode("latin-1").replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
                wd = 0.5 * q[4] * len(q[3]); x = q[1] - (wd if q[5] == "end" else wd / 2 if q[5] == "middle" else 0)
                c.append(f"BT /F1 {f(q[4])} Tf {f(x)} {f(q[2])} Td ({s}) Tj ET")
        body = zlib.compress("\n".join(c).encode("latin-1"))
        obj = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>", f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 {W * k:.2f} {H * k:.2f}]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>".encode(),
               b"<</Length %d/Filter/FlateDecode>>\nstream\n" % len(body) + body + b"\nendstream", b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>"]
        out = bytearray(b"%PDF-1.4\n"); at = []
        for i, b in enumerate(obj):
            at.append(len(out)); out += b"%d 0 obj\n" % (i + 1) + b + b"\nendobj\n"
        x = len(out); out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(obj) + 1) + b"".join(b"%010d 00000 n \n" % a for a in at)
        return bytes(out + b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(obj) + 1, x))


def slot_outline(p0, p1, w, n=16):
    """Closed outline of a slot with round ends."""
    a = math.atan2(p1[1] - p0[1], p1[0] - p0[0]); r = w / 2
    half = lambda c, b: [(c[0] + r * math.cos(b + math.pi * i / n), c[1] + r * math.sin(b + math.pi * i / n)) for i in range(n + 1)]
    return half(p1, a - math.pi / 2) + half(p0, a + math.pi / 2)


def draw(g):
    """The A4 page: outline at 1:1 seen from the motor side, hole table, instructions."""
    p = heat_ring_plan(g); s = Sheet(); cx, cy = W / 2, 200.0; R = p["r"]; t = g["hr"]
    s.text(15, 283, "Heat ring", 7); s.text(15, 276.5, f"Aluminium sheet, {t:g} mm (5754 or 6082). Seen from the motor side. Scale 1:1, all sizes in mm.")
    s.line(cx - R - 6, cy, cx + R + 6, cy, 0.13, True); s.line(cx, cy - R - 6, cx, cy + R + 6, 0.13, True)
    s.circle(cx, cy, R, 0.5)
    kinds, row = {}, []
    for x, y, r, what in p["holes"]:
        key = (what, round(2 * r, 2))
        if key not in kinds:
            kinds[key] = chr(65 + len(kinds)); row.append((kinds[key], round(2 * r, 2), what, []))
        next(q for q in row if q[0] == kinds[key])[3].append((x, y)); s.circle(cx + x, cy + y, r)
        if r < 11:
            s.line(cx + x - 1.2, cy + y, cx + x + 1.2, cy + y, 0.13); s.line(cx + x, cy + y - 1.2, cx + x, cy + y + 1.2, 0.13)
            far = math.hypot(x, y) > 0.7 * R and x > 0                # keep the letter off the outline
            s.text(cx + x - (r + 0.6 if far else -r - 0.6), cy + y + (-r * 0.4 - 2.2 if far else r * 0.4 + 0.3), kinds[key], 2.6, "end" if far else "start")
    s.text(cx + 7.0, cy + 6.6, "A", 2.6)
    for a, b, w, what in p["slots"]:
        s.arc_path([(cx + x, cy + y) for x, y in slot_outline(a, b, w)])
        for x, y in (a, b):
            s.line(cx + x - 1.2, cy + y, cx + x + 1.2, cy + y, 0.13); s.line(cx + x, cy + y - 1.2, cx + x, cy + y + 1.2, 0.13)
        s.text(cx + (a[0] + b[0]) / 2, cy + (a[1] + b[1]) / 2 - 1, "S", 2.6, "middle")
    y = cy + R + 9                                                   # overall size
    s.line(cx - R, cy + 4, cx - R, y + 1.5); s.line(cx + R, cy + 4, cx + R, y + 1.5); s.line(cx - R, y, cx + R, y); s.text(cx, y + 1, f"diameter {2 * R:g}", FONT, "middle")
    for e, d in ((cx - R, 1), (cx + R, -1)):
        s.line(e, y, e + 2 * d, y + 0.6); s.line(e, y, e + 2 * d, y - 0.6)
    s.line(15, 141, 65, 141, 0.35); s.line(15, 139.5, 15, 142.5, 0.35); s.line(65, 139.5, 65, 142.5, 0.35); s.text(17, 142.2, "50 mm: measure this line before you cut", 2.6)      # print-scale check
    y = 129
    s.text(15, y, "Mark", 3); s.text(29, y, "Size", 3); s.text(47, y, "For", 3); s.text(104, y, "Centres x, y from the middle", 3); s.line(15, y - 1.6, 195, y - 1.6, 0.25); y -= 6.2
    for mark, d, what, pts in row:
        s.text(15, y, mark); s.text(29, y, f"{d:g}"); s.text(47, y, what)
        for i in range(0, len(pts), 4):
            s.text(104, y, "   ".join(f"({round(a, 1) + 0.0:.1f}, {round(b, 1) + 0.0:.1f})" for a, b in pts[i:i + 4]), 2.9); y -= 4.6
        y -= 1.2
    for a, b, w, what in p["slots"]:
        s.text(15, y, "S"); s.text(29, y, f"{w:g} wide"); s.text(47, y, what); s.text(104, y, f"end centres ({a[0]:.1f}, {a[1]:.1f})   ({b[0]:.1f}, {b[1]:.1f})", 2.9); y -= 8
    for txt in ("By laser: send the DXF. By hand: glue this page on the sheet, centre-punch every cross, drill 2 mm pilot holes, then the full sizes.",
                "The middle hole: step drill or hole saw. The slot: drill both ends, then file. Cut the outside with a jigsaw or tin snips and file to the line.",
                "0.3 mm of error does no harm: the printed parts locate, the metal only carries heat and the motor. Break every edge with a file.",
                "Matt black paint or anodising on the open faces lets the ring lose more heat. Keep the seat under the motor bare."):
        s.text(15, y, txt, 2.7); y -= 4.6
    return s


def heat_ring_files(g, folder: Path):
    """heat_ring.dxf, .pdf and .svg."""
    import ezdxf
    ezdxf.options.write_fixed_meta_data_for_testing = True          # no time stamp or random id in the file: the build graph compares bytes
    p = heat_ring_plan(g); d = ezdxf.new("R2000", setup=False); d.units = ezdxf.units.MM; m = d.modelspace(); d.layers.add("CUT", color=1)
    at = dict(layer="CUT"); m.add_circle((0, 0), p["r"], dxfattribs=at)
    for x, y, r, _ in p["holes"]:
        m.add_circle((x, y), r, dxfattribs=at)
    for a, b, w, _ in p["slots"]:
        q = math.atan2(b[1] - a[1], b[0] - a[0]); n = (-math.sin(q) * w / 2, math.cos(q) * w / 2); deg = math.degrees(q)
        side = lambda c, s: (c[0] + s * n[0], c[1] + s * n[1])
        m.add_lwpolyline([(*side(a, -1), 0), (*side(b, -1), 1), (*side(b, 1), 0), (*side(a, 1), 1)], format="xyb", close=True, dxfattribs=at)
    d.saveas(folder / "heat_ring.dxf")
    s = draw(g); (folder / "heat_ring.svg").write_text(s.svg()); (folder / "heat_ring.pdf").write_bytes(s.pdf())
