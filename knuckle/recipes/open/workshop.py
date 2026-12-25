"""What can be made here: library/workshop.json."""
import json
from pathlib import Path

FILE = Path(__file__).resolve().parents[3] / "library" / "workshop.json"


def load() -> dict:
    return json.loads(FILE.read_text())
