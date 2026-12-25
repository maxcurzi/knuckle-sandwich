"""Recipes: the ways a brief can become a design. Each one is a build graph plus what the store, the agent and the studio must know about it.

    open    any design at all: the agent (or a person) writes it as a program, see docs/DESIGNS.md. This is the default.
    joint   a motorised robot joint: a fixed chain of 14 steps that searches a parts library. Fast and deep, but it does nothing else.

A new recipe is a package in this folder with a `RECIPE`. Write one only when many designs of the same sort justify a fixed chain;
everything else belongs in `open`.
"""
from __future__ import annotations

import importlib
import os
import pkgutil
from dataclasses import dataclass, field

from ..engine import Graph


@dataclass
class Recipe:
    id: str
    title: str
    graph: Graph
    stages: str                            # package whose modules register the stages
    kind: str                              # what the studio calls it: Manifest.kind, studio/src/data/kinds
    when: str = ""                         # one sentence for the agent: when to pick this recipe
    quick: tuple[str, ...] = ()            # stages a study may run by default: the ones that take milliseconds
    errors: list[str] = field(default_factory=list)
    _loaded: bool = False

    def load(self) -> list[str]:
        """Import the stage modules, plus KNUCKLE_STAGE_MODULES. Returns import errors: a missing stage is reported, it does not stop the rest."""
        if not self._loaded:
            self._loaded, self.errors = True, []
            names = []
            try:
                pkg = importlib.import_module(self.stages)
                names += [f"{self.stages}.{m.name}" for m in pkgutil.iter_modules(pkg.__path__) if not m.name.startswith("_")]
            except Exception as e:
                self.errors.append(f"{self.stages}: {e}")
            names += [m.strip() for m in os.environ.get("KNUCKLE_STAGE_MODULES", "").split(",") if m.strip()]
            for n in names:
                try:
                    importlib.import_module(n)
                except Exception as e:
                    self.errors.append(f"{n}: {type(e).__name__}: {e}")
        return self.errors


def names() -> list[str]:
    return sorted(m.name for m in pkgutil.iter_modules(__path__) if m.ispkg)


def get(name: str) -> Recipe:
    if name not in names():
        raise KeyError(f"no recipe called '{name}'; there is {', '.join(names())}")
    return importlib.import_module(f"{__name__}.{name}").RECIPE
