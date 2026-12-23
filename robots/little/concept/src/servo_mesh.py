"""Vendor STEP of the ST3215 -> two light meshes in a servo frame that the concept models use.

Servo frame (mm): output axis = Z, origin on the axis halfway between the two horn faces, body along +X.
"""
from pathlib import Path
from build123d import Compound, Location, export_stl, import_step

ROOT = Path(__file__).resolve().parents[4]
OUT = Path(__file__).resolve().parents[1] / "parts"
s = import_step(str(ROOT / ".tools/vendor/st3215/ST3215.step"))
sol = s.solids()
# STEP frame: axis along Y at X=-25.5; horn faces at Y=9.6 and Y=-28.2 -> middle -9.3
loc = Location((0, 0, 0), (90, 0, 0)) * Location((25.5, 9.3, 0))
case = Compound([sol[i] for i in (0, 1, 2)]).moved(loc)
horn = Compound([sol[i] for i in (6, 7)]).moved(loc)
for n, c in (("servo_case", case), ("servo_horns", horn)):
    export_stl(c, str(OUT / f"{n}.stl"), tolerance=0.12, angular_tolerance=0.35)
    b = c.bounding_box()
    print(n, [round(v, 2) for v in (*b.min, *b.max)], (OUT / f"{n}.stl").stat().st_size)
