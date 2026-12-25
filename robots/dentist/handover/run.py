"""Fills and empties the bin with random weeds and writes results.json. Then run figures.py.

    uv run python robots/dentist/handover/run.py            (three processes, about half an hour)
"""
import json
from multiprocessing import Pool
from pathlib import Path

import rig as R
from model import Layout

HERE = Path(__file__).parent
CASES = {
    "as designed": dict(seeds=24, number=2, per_load=4),
    "stickier weeds, friction 0.6": dict(seeds=6, number=1, per_load=4, layout=Layout(friction=0.6)),
    "slippery weeds, friction 0.25": dict(seeds=6, number=1, per_load=4, layout=Layout(friction=0.25)),
}


def job(item):
    name, seed, kw = item
    return name, R.loads(seed, **kw)


def main():
    todo = [(name, seed, {k: v for k, v in kw.items() if k != "seeds"}) for name, kw in CASES.items() for seed in range(kw["seeds"])]
    rows = {name: [] for name in CASES}
    with Pool(3) as pool:
        for name, found in pool.imap(job, todo, chunksize=1):
            rows[name] += found
            print(name, found, flush=True)
    # A load that has lost a weed ends there: the bin is not emptied.
    out = {name: dict(loads=len(found), weeds=sum(r["pulled"] for r in found), lost=sum(r["lost"] for r in found),
                      emptied=sum("left_inside" in r for r in found), loads_with_one_left_inside=sum(r.get("left_inside", 0) > 0 for r in found),
                      most_left_inside=max(r.get("left_inside", 0) for r in found), rows=found) for name, found in rows.items()}
    (HERE / "results.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
