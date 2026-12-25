"""Materials for design programs: metals, wood and sheet from library/engineering.json, printed plastics from library/materials.json.

    m = material("PETG"); m["E_mpa"], m["yield_mpa"], m["density"]

Printed plastics have two strengths: `yield_mpa` is the weaker one, across the layers, and `yield_xy_mpa` the one along them.
"""
from __future__ import annotations

import functools
import json
from pathlib import Path

LIBRARY = Path(__file__).resolve().parent.parent.parent / "library"
WASTE_G_PER_CM2 = 0.0


@functools.lru_cache(1)
def all() -> dict[str, dict]:
    out = {k: {"id": k, "printed": False, **v} for k, v in json.loads((LIBRARY / "engineering.json").read_text()).items() if not k.startswith("_")}
    colours = {"PLA": "#E8D9B5", "PETG": "#3E7CB1", "ASA": "#4A4C52", "PC": "#C9D3D8", "PAHT-CF": "#2A2A2E", "PA6/66": "#EFEDE6"}
    for k, v in json.loads((LIBRARY / "materials.json").read_text()).items():
        if k.startswith("_"):
            continue
        out[k] = {"id": k, "printed": True, "name": v["name"], "density": v["density"], "E_mpa": min(v["E_xy_mpa"], v["E_z_mpa"]), "E_xy_mpa": v["E_xy_mpa"], "nu": 0.36,
                  "yield_mpa": v["tensile_z_mpa"], "tensile_mpa": v["tensile_z_mpa"], "yield_xy_mpa": v["tensile_xy_mpa"], "k_w_mk": v["k_w_mk"], "cp_j_kgk": 1300, "alpha_1e6": 70, "t_max_c": v["t_max_c"],
                  "price_gbp_kg": v["price_gbp_kg"], "colour": colours.get(k, "#7FA83C"), "confidence": v.get("confidence", "estimate") if isinstance(v.get("confidence"), str) else "estimate",
                  "note": "Printed. A load that stays needs a fifth of the strength along the layers, or it creeps. " + v.get("notes", "")}
    return out


def get(name: str) -> dict:
    """One material by its id, or by any part of its name if only one fits."""
    m = all()
    if name in m:
        return dict(m[name])
    low = name.lower()
    hit = [k for k, v in m.items() if k.lower() == low] or [k for k, v in m.items() if low in k.lower() or low in v["name"].lower()]
    if len(hit) == 1:
        return dict(m[hit[0]])
    from .design import DesignError
    raise DesignError(f"no material '{name}'" + (f"; did you mean {', '.join(hit)}?" if hit else f". There is {', '.join(m)}") + ". For another one work with its numbers and pass mass_g to the part.")


def volume_mm3(shape) -> float:
    if hasattr(shape, "volume"):
        return abs(float(shape.volume))
    from .design import DesignError
    raise DesignError(f"a part needs a build123d solid or a trimesh mesh, got {type(shape).__name__}")


def mass_g(shape, part: dict) -> float:
    """Volume times density. A printed part with infill: 1.3 mm of solid skin, and the infill inside."""
    m = get(part["material"])
    v = volume_mm3(shape)
    solid = v * m["density"] / 1000
    fill = (part.get("print") or {}).get("infill")
    if not m["printed"] or fill is None or fill >= 100:
        return solid
    area = float(shape.area)
    skin = min(area * 0.42 * (part["print"].get("walls") or 3), v)
    return (skin + (v - skin) * fill / 100) * m["density"] / 1000
