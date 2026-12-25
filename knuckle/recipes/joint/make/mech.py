"""Readers shared by stress, print and guide: assembly parts, file resolution, library, material names, roles.

Contract with `mechanics` (ARCHITECTURE.md): `assembly.json` = {"parts": [Part]}; `Part.files` = {"step": rel, "stl": rel, "glb": node};
relative paths are inside the mechanics folder (a leading "mechanics/" is tolerated).  `mechanics.json` carries `assembly_order`,
see guide.py for the shapes accepted.
"""
from __future__ import annotations
import json, re
from functools import lru_cache
from pathlib import Path
from knuckle.engine import ROOT
from knuckle.schema import Part

LIB = ROOT / "library"


@lru_cache(maxsize=None)
def library(name: str) -> dict:
    return json.loads((LIB / f"{name}.json").read_text())


def material_key(name: str) -> str:
    """'PETG Basic' -> 'PETG', 'pa6-cf' -> 'PA6-CF'."""
    mats = library("materials")
    n = (name or "").strip().upper().replace("_", "-")
    for k in mats:
        if not k.startswith("_") and (n == k.upper() or n.startswith(k.upper() + " ")):
            return k
    return n.split()[0] if n else "PETG"


def load_parts(ctx, stage="mechanics") -> list[Part]:
    raw = ctx.load(f"{stage}/assembly.json")
    return [Part(**p) for p in raw["parts"]]


def resolve(ctx, rel: str, stage="mechanics") -> Path | None:
    """Path of a file named in Part.files, or None when it does not exist."""
    if not rel:
        return None
    p = Path(rel)
    if p.is_absolute() and p.exists():
        return p
    base = ctx.inputs[stage]
    for cand in (base / rel, base / re.sub(r"^%s/" % stage, "", rel)):
        if cand.exists():
            return cand
    return None


_GEAR = re.compile(r"sun|planet(?!.*carrier)|ring|gear|pinion|disc|cycloid|eccentric|lobe", re.I)
_CIRCUIT = re.compile(r"circuit|pcb|board_carrier|wire_carrier|(^|[:_])carrier($|[:_])", re.I)
_PCARRIER = re.compile(r"planet.?carrier|pin.?plate|output|flange", re.I)


def is_gear(p: Part) -> bool:
    return p.role in ("planet", "disc", "encoder_gear") or bool(_GEAR.search(p.id + " " + p.name))


def is_circuit_carrier(p: Part) -> bool:
    s = p.id + " " + p.name
    return bool(_CIRCUIT.search(s)) and not _PCARRIER.search(s) and not re.search(r"planet", s, re.I)


def vec_z_axis(transform) -> list[float]:
    """The part's own +z axis in joint coordinates (third column of the rotation)."""
    t = list(transform) + [0] * (16 - len(transform))
    return [t[2], t[6], t[10]]
