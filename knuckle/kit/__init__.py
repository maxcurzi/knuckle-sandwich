"""What a design program is written with. See docs/DESIGNS.md.

    def design(d):
        load = d.ask("load_kg")
        t = d.param("thickness_mm", 5, "mm", lo=2, hi=20)
        ...
"""
from .design import Design, DesignError
from .materials import get as material

__all__ = ["Design", "DesignError", "material"]
