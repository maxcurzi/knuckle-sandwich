"""Build the sample of an open design: a machine that shakes four jars of paint. It uses everything a design program can write, so it is a test of the kit as well.

    uv run python studio/fixture/open/make.py [folder]        default: .cache/open-sample

Then look at it:  cd studio && KNUCKLE_DATA=../.cache/open-sample/build npm run dev
Nothing of it is a machine that somebody has built. Its prices are round figures and its motor curve is a guess, and the design says so itself.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from knuckle.schema import Ask  # noqa: E402
from knuckle.store import Store  # noqa: E402

BRIEF = "A desk machine that shakes four jars of paint, 250 g each, back and forth by 40 mm at 180 shakes a minute. No wider than 360 mm, quiet enough to talk next to it, parts for less than 75 pounds. Nobody may get a finger in the crank."
ASKS = [
    Ask(key="jars", label="Jars at once", sense="is", wanted=4),
    Ask(key="jar_g", label="Mass of a full jar", unit="g", sense="is", wanted=250),
    Ask(key="rate_per_min", label="Shakes a minute", unit="rpm", sense="min", wanted=180),
    Ask(key="stroke_mm", label="Stroke", unit="mm", sense="min", wanted=40),
    Ask(key="width_mm", label="Width", unit="mm", sense="max", wanted=360),
    Ask(key="cost_gbp", label="Cost of the parts", unit="GBP", sense="max", wanted=75),
    Ask(key="mass_kg", label="Mass with full jars", unit="kg", sense="max", wanted=5, assumed=True, note="Light enough to lift into a cupboard with one hand"),
    Ask(key="noise_db", label="Noise at one metre", unit="dB", sense="max", wanted=55, assumed=True, note="Quiet enough to talk next to it"),
]


def make(folder: Path) -> str:
    store = Store(folder)
    name = "shaker"
    if not (store.designs_dir / name / "design.toml").exists():
        store.create_design(BRIEF, name=name, title="Paint shaker")
    program = {p.relative_to(HERE / "program").as_posix(): p.read_text() for p in sorted((HERE / "program").rglob("*.py"))}
    store.save_intent(name, store.load_intent(name).model_copy(update={"asks": ASKS, "program": program}))
    store.build(name)
    return name


if __name__ == "__main__":
    make(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / ".cache" / "open-sample")
