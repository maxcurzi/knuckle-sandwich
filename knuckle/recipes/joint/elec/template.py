"""Stored good results for a module set: the placement (warm start for the annealer) and the router's session file for an exact board.

    library/templates/electronics-<module set>.json
        {"modules": [...], "poses": {key: [x, y, theta]}, "routes": {board hash: {"ses": text, "via_cost": n, "holes": n}}}

Nothing here is trusted: a stored placement is re-scored against the hard rules of the CURRENT layout and used only when it passes; a stored
routing is re-imported and judged by kicad-cli like a fresh one. A template only saves time and makes the result the same every time.
Install one from a finished stage folder:  uv run python -m knuckle.recipes.joint.elec.template install <electronics stage folder>
"""
from __future__ import annotations
import hashlib, json, sys
from pathlib import Path

from .parts import ROOT

DIR = ROOT / "library" / "templates"


def module_set_id(mods) -> str:
    sig = sorted((m.key, m.lib, m.side) for m in mods)
    return hashlib.sha1(json.dumps(sig).encode()).hexdigest()[:10]


def path_for(mods) -> Path:
    return DIR / f"electronics-{module_set_id(mods)}.json"


def load(mods) -> dict | None:
    p = path_for(mods)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text())
    except Exception:
        return None


def board_hash(spec: dict, via_cost: int) -> str:
    """hash of everything the router sees: pad positions, sizes, nets, keepouts, rules (coordinates to 1 micron)"""
    def rd(o):
        if isinstance(o, float):
            return round(o, 3)
        if isinstance(o, dict):
            return {k: rd(v) for k, v in sorted(o.items())}
        if isinstance(o, (list, tuple)):
            return [rd(v) for v in o]
        return o
    return hashlib.sha1(json.dumps([rd(spec), via_cost], sort_keys=True).encode()).hexdigest()[:16]


def install(folder: Path) -> Path:
    """copy the candidate a finished stage wrote (template_candidate.json) into library/templates, merging the routes"""
    cand = json.loads((Path(folder) / "template_candidate.json").read_text())
    DIR.mkdir(parents=True, exist_ok=True)
    p = DIR / f"electronics-{cand['id']}.json"
    cur = json.loads(p.read_text()) if p.exists() else {"routes": {}}
    cur.update({"modules": cand["modules"], "poses": cand["poses"], "layout": cand["layout"], "note": cand.get("note", "")})
    cur["routes"] = {**cur.get("routes", {}), **cand["routes"]}
    if len(cur["routes"]) > 6:                                  # keep the newest few
        cur["routes"] = dict(list(cur["routes"].items())[-6:])
    p.write_text(json.dumps(cur, indent=1))
    return p


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "install":
        print(install(Path(sys.argv[2])))
    else:
        print(__doc__)
