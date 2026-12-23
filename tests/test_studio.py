"""The studio's contract with the pipeline: generated types are current and the example data obey the schema. The browser test is marked slow."""
import json, shutil, subprocess, sys
from pathlib import Path
import pytest
from knuckle.schema import DesignPoint, Electronics, Layout, Manifest, Part, Plant, Thread

ROOT = Path(__file__).resolve().parent.parent
STUDIO = ROOT / "studio"
DATA = STUDIO / "fixture" / "data"


def test_typescript_types_match_schema():
    r = subprocess.run([sys.executable, str(STUDIO / "scripts" / "gen_types.py"), "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_example_data_are_valid_and_labelled():
    index = json.loads((DATA / "index.json").read_text())
    assert index and all(d["fixture"] is True for d in index), "example data must carry the flag that makes the studio say so"
    for d in index:
        assert d["head"] in {v["id"] for v in d["variants"]}
        for t in json.loads((DATA / d["design"] / "threads.json").read_text()):
            Thread(**t)
        for v in d["variants"]:
            folder = DATA / d["design"] / v["id"]
            m = Manifest(**json.loads((folder / "manifest.json").read_text()))
            assert all((folder / p).is_file() for p in m.files.values())
            ids = {e.id for e in m.entities}
            assert not {x for e in m.entities for x in e.depends_on} - ids
            assert not {x for c in m.checks for x in c.entities} - ids
            read = lambda n: json.loads((folder / m.files[n]).read_text())
            DesignPoint(**read("sizing.json")); Layout(**read("layout.json")); Plant(**read("plant.json")); Electronics(**read("electronics.json"))
            assert all(Part(**p).id for p in read("assembly.json")["parts"])


@pytest.mark.slow
def test_studio_in_a_browser():
    if not (STUDIO / "node_modules").is_dir() or not shutil.which("google-chrome"):
        pytest.skip("needs npm install in studio/ and Chrome")
    r = subprocess.run(["npm", "run", "smoke"], cwd=STUDIO, capture_output=True, text=True, timeout=400)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-1000:]
