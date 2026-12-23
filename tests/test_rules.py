"""Hard rules. If one fails, change the design, not the rule."""
import json
import re
from knuckle.engine import ROOT

FIBRE = re.compile(r"-(CF|GF)\d*$")


def test_circuit_carrier_is_never_fibre_filled():
    """Carbon fibre can conduct between bare copper wires."""
    for f in [*(ROOT / "fixtures").glob("sizing*.json"), *(ROOT / ".cache/stages/size").glob("*/sizing.json")]:
        assert not FIBRE.search(json.loads(f.read_text())["material_carrier"]), f
