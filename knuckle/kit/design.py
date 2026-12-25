"""The `d` in `def design(d):`. A design program tells it what it decided, worked out, checked, drew and bought; it keeps the record.

Two ways of running the same program:
    quick   numbers only, in milliseconds, thousands of times: d.quick is True and the program returns before it draws anything
    full    everything: shapes, the slow tools, charts, the parts list and the steps to put it together
The written guide with an example is docs/DESIGNS.md.
"""
from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path
from typing import Any, Callable, Iterable

KEY = re.compile(r"^[a-z][a-z0-9_.\-]{0,60}$")
DOMAINS = ("mechanical", "electrical", "thermal", "fluid", "electromagnetic", "optical", "acoustic", "chemical", "control", "learning", "software", "safety",
           "print", "making", "cost", "model")
CONFIDENCE = ("measured", "datasheet", "vendor", "calculated", "estimate", "unknown")
CARRIES = ("force", "motion", "power", "signal", "heat", "fluid", "air", "light", "sound", "radio", "material", "data")
GUESS_ROOM = 0.2                                     # a check that rests on an estimate needs this much room to pass; with less it is a warning
MAX_GROUPS = 6                                       # the studio shows one layer for each, and "Build" as the seventh


class DesignError(ValueError):
    """Something the program did cannot be right. The message says what and how to put it right."""


def _num(x, what: str) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        raise DesignError(f"{what} must be a number, got {x!r}") from None
    if not math.isfinite(v):
        raise DesignError(f"{what} came out as {v}")
    return v


def _key(key: str, what: str) -> str:
    if not isinstance(key, str) or not KEY.match(key):
        raise DesignError(f"{what} '{key}' is not a valid key: a lower-case letter first, then letters, digits, _ . -")
    return key


def _one_of(x, options, what):
    if x not in options:
        raise DesignError(f"{what} '{x}' is not known; use one of {', '.join(options)}")
    return x


def margin(value: float, limit: float, sense: str) -> float:
    """Room left as a fraction of the limit; negative is failing. A limit of zero is measured against the value."""
    gap = (limit - value) if sense == "max" else (value - limit)
    return gap / max(abs(limit), abs(value) if limit == 0 else 0, 1e-12)


class Design:
    def __init__(self, intent: dict, out: Path | None = None, quick: bool = False, set_to: dict[str, Any] | None = None, cache: Path | None = None,
                 log: Callable[[str], None] | None = None, program: Path | None = None):
        self.name, self.brief, self.title = intent.get("name", ""), intent.get("brief", ""), intent.get("title", "")
        self.quick = quick
        self.out = Path(out) if out else Path(".")
        self.log = log or (lambda s: None)
        self._set = dict(set_to or {})                # what the design, a variant or the search sets, by key
        self._asks = {a["key"]: a for a in intent.get("asks", [])}
        self._asked: set[str] = set()
        self._t0 = time.time()
        self.r: dict[str, Any] = {k: {} for k in ("params", "nums", "checks", "groups", "blocks", "links", "parts", "bought", "charts", "hazards", "assumptions", "files", "drivers")}
        self.r |= {"steps": [], "goal": [], "notes": []}
        self._shapes: dict[str, Any] = {}             # part key -> shape, for the geometry pass
        self._overlaps: dict[frozenset, str] = {}
        from .tools import Bench
        self.tools = Bench(self, Path(cache) if cache else None, program)

    # ------------------------------------------------------------ what was asked, what was decided
    def ask(self, key: str) -> float:
        """The number the person asked for. The asks belong to the design, so a program can read them and cannot change them."""
        if key not in self._asks:
            raise DesignError(f"nobody asked for '{key}'. The asks are: {', '.join(self._asks) or 'none yet, set them first'}")
        self._asked.add(key)
        return float(self._set.get(f"req:{key}", self._asks[key]["wanted"]))

    def param(self, key: str, value: float, unit: str = "", lo: float | None = None, hi: float | None = None, step: float | None = None, title: str = "", note: str = "",
              group: str = "", confidence: str = "", source: str = "") -> float:
        """A number the design decides. With lo and hi the search may try everything in between (in steps of `step`), so give the widest range that could be built."""
        _key(key, "param")
        if key in self.r["params"]:
            raise DesignError(f"param '{key}' is defined twice")
        v = self._set.get(f"param:{key}", value)
        v = _num(v, f"param '{key}'")
        if step == 1 or (isinstance(step, int) and isinstance(value, int)):
            v = int(round(v))
        if (lo is not None and v < lo - 1e-9) or (hi is not None and v > hi + 1e-9):
            raise DesignError(f"param '{key}' = {v} is outside {lo} to {hi}")
        self.r["params"][key] = dict(value=v, start=value, unit=unit, lo=lo, hi=hi, step=step, title=title or key.replace("_", " "), note=note, group=self._g(group), confidence=confidence,
                                     source=source)
        return v

    def choose(self, key: str, value: Any, options: Iterable[Any], title: str = "", note: str = "", group: str = "") -> Any:
        """A choice between things: a material, a number of blades, a part number. The search tries them all."""
        _key(key, "choice")
        options = list(options)
        if key in self.r["params"]:
            raise DesignError(f"param '{key}' is defined twice")
        v = self._set.get(f"param:{key}", value)
        if v not in options:
            raise DesignError(f"choice '{key}' = {v!r} is not one of {options}")
        self.r["params"][key] = dict(value=v, start=value, options=options, unit="", title=title or key.replace("_", " "), note=note, group=self._g(group))
        return v

    def assume(self, key: str, text: str) -> None:
        """Something the brief did not say and the design rests on. Shown to the person, who may know better."""
        self.r["assumptions"][_key(key, "assumption")] = dict(text=text)

    # ------------------------------------------------------------ what follows from it
    def num(self, key: str, value: float, unit: str = "", title: str = "", how: str = "", confidence: str = "calculated", source: str = "", group: str = "",
            uses: Iterable[str] = ()) -> float:
        """A result worth showing: a mass, a current, a pressure. Returns the value."""
        _key(key, "number")
        v = _num(value, f"number '{key}'")
        self.r["nums"][key] = dict(value=v, unit=unit, title=title or key.replace("_", " "), how=how, confidence=_one_of(confidence, CONFIDENCE, "confidence"), source=source,
                                   group=self._g(group), uses=list(uses))
        return v

    def check(self, key: str, title: str, value: float | None = None, *, answers: str = "", at_most: float | None = None, at_least: float | None = None, ok: bool | None = None,
              unit: str = "", how: str = "", domain: str = "mechanical", confidence: str = "calculated", group: str = "", uses: Iterable[str] = (), evidence: str = "") -> bool:
        """One thing that has to be true. Give `answers="<ask>"` when it settles what the person asked for: the limit is then theirs.
        Otherwise give at_most or at_least with the reason in `how`, or ok=True/False for a yes-or-no check. value=None says that nobody knows yet."""
        _key(key, "check")
        if key in self.r["checks"]:
            raise DesignError(f"check '{key}' is made twice")
        given = [x for x in (answers or None, at_most, at_least, ok) if x is not None]
        if len(given) != 1 and not (value is None and not given):
            raise DesignError(f"check '{key}' needs exactly one of answers=, at_most=, at_least=, ok=")
        _one_of(domain, DOMAINS, "domain"); _one_of(confidence, CONFIDENCE, "confidence")
        limit, sense = None, "info"
        if answers:
            if answers not in self._asks:
                raise DesignError(f"check '{key}' answers '{answers}', which nobody asked for. The asks are: {', '.join(self._asks)}")
            a = self._asks[answers]
            if a["sense"] == "is":
                raise DesignError(f"'{answers}' is a given condition, so there is nothing to answer. Use at_most or at_least")
            limit, sense, unit = self.ask(answers), a["sense"], unit or a.get("unit", "")
            if a.get("unit") and unit != a["unit"]:
                raise DesignError(f"check '{key}' is in '{unit}' and the ask '{answers}' is in '{a['unit']}': convert the value")
        elif at_most is not None or at_least is not None:
            sense = "max" if at_most is not None else "min"
            limit = _num(at_most if at_most is not None else at_least, f"the limit of check '{key}'")
        m, status = None, "unknown"
        if ok is not None:
            status = "pass" if ok else "fail"
        elif value is not None and limit is not None:
            value = _num(value, f"check '{key}'")
            m = margin(value, limit, sense)
            status = "fail" if m < -1e-9 else "warn" if confidence in ("estimate", "unknown") and m < GUESS_ROOM else "pass"
        self.r["checks"][key] = dict(title=title, value=value, limit=limit, sense=sense, unit=unit, status=status, margin=m, how=how, domain=domain, confidence=confidence, group=self._g(group),
                                     uses=list(uses), evidence=evidence, answers=answers)
        return status in ("pass", "warn")

    def holds(self, ask: str, title: str, group: str = "", domain: str = "mechanical") -> None:
        """Answers an ask such as "carries at least 20 kg" with what the design really carries: KnuckleSandwich raises the ask, in the quick part, until the first other check fails, and says which one.
        For asks that go into the calculations as a load, a speed, a voltage or a time."""
        if ask not in self._asks:
            raise DesignError(f"holds('{ask}'): nobody asked for that. The asks are: {', '.join(self._asks)}")
        a = self._asks[ask]
        if a["sense"] != "min":
            raise DesignError(f"holds('{ask}') is for an ask of the kind 'at least'. This one is '{a['sense']}'")
        if ask in self.r["checks"]:
            raise DesignError(f"check '{ask}' is made twice")
        want = self.ask(ask)
        self.r["checks"][ask] = dict(title=title, value=want, limit=want, sense="min", unit=a.get("unit", ""), status="pass", margin=0.0, how="", domain=_one_of(domain, DOMAINS, "domain"), confidence="calculated",
                                     group=self._g(group), uses=[], evidence="", answers=ask, stretch=True)

    def goal(self, minimise: str = "", maximise: str = "", weight: float = 1.0) -> None:
        """What the search should prefer among designs that pass every check: a number, param or check by key, e.g. d.goal(minimise="mass_g")."""
        self.r["goal"].append(dict(key=minimise or maximise, sense="min" if minimise else "max", weight=weight))

    # ------------------------------------------------------------ how it hangs together
    def group(self, key: str, title: str, word: str = "", does: str = "", facts: Iterable[tuple[str, str]] = ()) -> str:
        """A subsystem: one layer in the studio and one box in the block diagram. At most six. `word` is one short word for the layer.
        facts: up to three (id, words) such as ("check:stress", "in the corner"), shown on the layer."""
        _key(key, "group")
        if key not in self.r["groups"] and len(self.r["groups"]) >= MAX_GROUPS:
            raise DesignError(f"at most {MAX_GROUPS} groups: join two that belong together")
        self.r["groups"][key] = dict(title=title, word=word or title.split()[0], does=does, facts=[dict(entity=self._ref(e), label=w) for e, w in facts][:3])
        return key

    def block(self, key: str, title: str, group: str, does: str = "", entities: Iterable[str] = ()) -> str:
        """A box inside a subsystem in the block diagram."""
        self.r["blocks"][_key(key, "block")] = dict(title=title, group=self._g(group), does=does, entities=[self._ref(e) for e in entities])
        return key

    def link(self, a: str, b: str, carries: str, label: str = "", entity: str = "") -> None:
        """An arrow from one group or block to another. carries: force, motion, power, signal, heat, fluid, air, light, sound, radio, material or data."""
        for x in (a, b):
            if x not in self.r["groups"] and x not in self.r["blocks"]:
                raise DesignError(f"link from '{a}' to '{b}': there is no group or block '{x}' yet")
        _one_of(carries, CARRIES, "carries")
        n, k = 2, f"{a}-{b}"
        while k in self.r["links"]:
            k, n = f"{a}-{b}-{n}", n + 1
        self.r["links"][k] = dict(a=a, b=b, carries=carries, label=label, entity=self._ref(entity) if entity else "")

    def driver(self, key: str, title: str, turns: float = 1.0, rpm: float = 10.0) -> str:
        """Something that turns or slides and moves parts with it, such as a crank. Parts follow it with motion=dict(driver=key, ...)."""
        self.r["drivers"][_key(key, "driver")] = dict(title=title, turns=float(turns), rpm=float(rpm))
        return key

    # ------------------------------------------------------------ what it is made of
    def part(self, key: str, title: str, shape: Any, material: str = "PETG", made: str = "print", at: Any = None, group: str = "", colour: str = "", explode: tuple = (0, 0, 0), up: tuple = (0, 0, 1),
             walls: int | None = None, infill: float | None = None, supports: bool | None = None, motion: dict | None = None, note: str = "", price_gbp: float | None = None, source: str = "",
             mass_g: float | None = None) -> Any:
        """A part you make. `shape` is a build123d solid in millimetres. `at` is a build123d Location, or a list of them for several copies.
        made: "print" (3D printer, `up` is the direction that points up on the printer), "cut" (flat sheet: a DXF is written) or "hand".
        motion: dict(driver="crank", kind="turn" or "slide", axis=(0,0,1), origin=(x,y,z), ratio=1.0, carried_by="other part")."""
        self._new_part(key)
        _one_of(made, ("print", "cut", "hand"), "made")
        from . import materials
        mat = materials.get(material)
        self._shapes[key] = shape
        self.r["parts"][key] = dict(title=title, kind={"print": "printed", "cut": "cut", "hand": "made"}[made], material=mat["id"], group=self._g(group), colour=colour or mat.get("colour", ""),
                                    explode=[float(x) for x in explode], note=note, motion=self._motion(motion, key), price_gbp=price_gbp, source=source, places=_places(at), mass_g=mass_g,
                                    print=dict(up=[float(x) for x in up], **{k: v for k, v in (("walls", walls), ("infill", infill), ("supports", supports)) if v is not None}) if made == "print" else {})
        return shape

    def buy(self, key: str, title: str, price_gbp: float | None = None, qty: float = 1, source: str = "", mass_g: float | None = None, shape: Any = None, at: Any = None, group: str = "", colour: str = "",
            explode: tuple = (0, 0, 0), motion: dict | None = None, note: str = "", confidence: str = "", kind: str = "bought") -> Any:
        """A part you buy. price_gbp is for ONE. Give the shop page in `source`; a price without one counts as an estimate, and None says that you do not know it."""
        self._new_part(key)
        _one_of(kind, ("bought", "module", "fastener", "wire"), "kind")
        if price_gbp is not None:
            price_gbp = _num(price_gbp, f"the price of '{key}'")
        self._shapes[key] = shape
        self.r["bought"][key] = dict(title=title, price_gbp=price_gbp, qty=qty, source=source, mass_g=mass_g, group=self._g(group), colour=colour, explode=[float(x) for x in explode],
                                     motion=self._motion(motion, key), note=note, confidence=_one_of(confidence, CONFIDENCE, "confidence") if confidence else ("vendor" if source.startswith("http") else "estimate"),
                                     kind=kind, places=_places(at), drawn=shape is not None)
        return shape

    def may_overlap(self, a: str, b: str, why: str) -> None:
        """Two parts that are meant to share space, such as a screw in a printed hole. Every other overlap fails a check."""
        self._overlaps[frozenset((a, b))] = why

    def step(self, title: str, text: str, parts: Iterable[str] = (), tools: Iterable[str] = (), minutes: float = 5, check: str = "") -> None:
        """One step of putting it together, in order. `check` says how you can tell that it went right."""
        self.r["steps"].append(dict(title=title, text=text, parts=list(parts), tools=list(tools), minutes=float(minutes), check=check))

    def bought_gbp(self) -> float:
        """What the bought parts so far cost. Parts with an unknown price are left out, and a check reports them."""
        return sum((b["price_gbp"] or 0) * b["qty"] for b in self.r["bought"].values())

    def mass_g(self) -> float:
        """Mass of the parts so far: shapes times density, and the bought parts whose mass is known."""
        from . import materials
        m = sum((b["mass_g"] or 0) * b["qty"] for b in self.r["bought"].values())
        for k, p in self.r["parts"].items():
            one = p["mass_g"] if p["mass_g"] is not None else materials.mass_g(self._shapes[k], p)
            m += one * len(p["places"])
        return m

    # ------------------------------------------------------------ what to show and to say
    def chart(self, key: str, title: str, x: Iterable, series: dict[str, Iterable], x_label: str = "", x_unit: str = "", y_label: str = "", y_unit: str = "", kind: str = "line", x_log: bool = False,
              y_log: bool = False, marks: Iterable[dict] = (), quiet: Iterable[str] = (), group: str = "", how: str = "", entities: Iterable[str] = ()) -> None:
        """A chart. series: {"name": [y, ...]} over the shared x. kind: line, scatter or bars (x may be words). marks: [{"y": 80, "label": "at most 80 °C"}]."""
        _key(key, "chart"); _one_of(kind, ("line", "scatter", "bars"), "kind of chart")
        x = [v if isinstance(v, str) else float(v) for v in x]
        ys = {str(n): [None if v is None or not math.isfinite(float(v)) else float(v) for v in y] for n, y in series.items()}
        for n, y in ys.items():
            if len(y) != len(x):
                raise DesignError(f"chart '{key}': '{n}' has {len(y)} values and x has {len(x)}")
        if len(x) > 1200:                                                                     # nobody sees more, and the page has to load on a phone
            s = math.ceil(len(x) / 1200)
            x, ys = x[::s], {n: y[::s] for n, y in ys.items()}
        self.r["charts"][key] = dict(title=title, kind=kind, x_label=x_label, x_unit=x_unit, x=x, x_log=x_log, y_label=y_label, y_unit=y_unit, y_log=y_log,
                                     series=[dict(name=n, y=y, quiet=n in set(quiet)) for n, y in ys.items()], marks=list(marks), group=self._g(group), how=how, entities=[self._ref(e) for e in entities])

    def file(self, name: str, content: str | bytes | None = None, title: str = "", group: str = "") -> Path:
        """A file of the design: firmware, a drawing, a netlist, data. Without content, write to the returned path yourself."""
        if not re.match(r"^(?!.*\.\.)[A-Za-z0-9_][A-Za-z0-9_\-./]{0,120}$", name) or name.split("/")[0] in ("parts", "evidence", "views") or name in RESERVED:
            raise DesignError(f"'{name}' is not a name for a file of the design")
        p = self.out / name
        if not self.quick:
            p.parent.mkdir(parents=True, exist_ok=True)
            if content is not None:
                p.write_bytes(content) if isinstance(content, bytes) else p.write_text(content)
            self.r["files"][name] = dict(title=title or name, group=self._g(group))
        return p

    def hazard(self, key: str, danger: str, do: str, group: str = "") -> None:
        """Something that can hurt a person or start a fire, and what to do about it. Shown before the first step."""
        self.r["hazards"][_key(key, "hazard")] = dict(danger=danger, do=do, group=self._g(group))

    def say(self, text: str) -> None:
        """A remark for the person: a doubt, something to measure when the parts arrive."""
        self.r["notes"].append(str(text))

    # ------------------------------------------------------------ inside
    def _g(self, group: str) -> str:
        if group and group not in self.r["groups"]:
            raise DesignError(f"there is no group '{group}' yet: call d.group('{group}', ...) first")
        return group

    def _new_part(self, key: str) -> None:
        _key(key, "part")
        if key in self.r["parts"] or key in self.r["bought"]:
            raise DesignError(f"part '{key}' is defined twice; use at=[...] for several copies")

    def _motion(self, m: dict | None, key: str) -> dict | None:
        if not m:
            return None
        if m.get("driver") not in self.r["drivers"]:
            raise DesignError(f"part '{key}' follows the driver '{m.get('driver')}', which does not exist yet: call d.driver() first")
        if m.get("carried_by") and m["carried_by"] not in self.r["parts"] and m["carried_by"] not in self.r["bought"]:
            raise DesignError(f"part '{key}' is carried by '{m['carried_by']}', which does not exist yet")
        return dict(driver=m["driver"], kind=_one_of(m.get("kind", "turn"), ("turn", "slide"), "kind of motion"), axis=[float(x) for x in m.get("axis", (0, 0, 1))],
                    origin=[float(x) for x in m.get("origin", (0, 0, 0))], ratio=float(m.get("ratio", 1.0)), curve=[[float(a), float(b)] for a, b in m.get("curve", [])],
                    carried_by=f"part:{m['carried_by']}" if m.get("carried_by") else "")

    def _ref(self, e: str) -> str:
        """'mass_g' or 'check:stress' -> the full id. A bare key is looked up."""
        if ":" in e:
            return e
        for kind, box in (("check", "checks"), ("num", "nums"), ("param", "params"), ("part", "parts"), ("part", "bought"), ("group", "groups"), ("block", "blocks"), ("plot", "charts")):
            if e in self.r[box]:
                return f"{kind}:{e}"
        if e in self._asks:
            return f"req:{e}"
        raise DesignError(f"'{e}' is not a check, number, param, part or group of this design (yet)")

    def values(self) -> dict[str, float]:
        """Every number the program worked out, by id: what the search and the knock-on links look at."""
        out = {f"num:{k}": v["value"] for k, v in self.r["nums"].items()}
        for k, c in self.r["checks"].items():
            out[f"check:{k}"] = c["value"] if c["value"] is not None else {"pass": 1.0, "fail": 0.0}.get(c["status"])
        return out

    def missing(self) -> float:
        """How far the failing checks are from passing, added up as fractions of their limits. 0 means that everything passes."""
        t = 0.0
        for c in self.r["checks"].values():
            if c["status"] == "fail":
                t += min(-c["margin"], 1e3) if c["margin"] is not None else 1.0
        return t


RESERVED = ("result.json", "numbers.json", "manifest.json", "checks.json", "entities.json", "assembly.glb", "assembly.step", "charts.json", "runs.json", "bom.json", "bom.csv", "guide.json",
            "print.json", "error.json", "_stage.json", "pack_report.json", "attempts.json")


def _places(at) -> list[list[float]]:
    """4x4 matrices, row by row, millimetres."""
    if at is None:
        return [[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]]
    if isinstance(at, (list, tuple)) and at and not isinstance(at[0], (int, float)):
        out = [p for x in at for p in _places(x)]
        if len(out) > 400:
            raise DesignError(f"{len(out)} copies of one part is too many to draw")
        return out
    if isinstance(at, (list, tuple)) and len(at) == 3:
        x, y, z = (float(v) for v in at)
        return [[1, 0, 0, x, 0, 1, 0, y, 0, 0, 1, z, 0, 0, 0, 1]]
    if isinstance(at, (list, tuple)) and len(at) == 16:
        return [[float(v) for v in at]]
    if hasattr(at, "to_tuple") or hasattr(at, "wrapped"):
        t = at.wrapped.Transformation()
        return [[float(t.Value(r, c)) for r in (1, 2, 3) for c in (1, 2, 3, 4)] + [0.0, 0.0, 0.0, 1.0]]
    raise DesignError(f"`at` must be a build123d Location, (x, y, z), or a list of those; got {type(at).__name__}")


def dumps(o) -> str:
    def other(x):
        if hasattr(x, "item"):
            return x.item()
        if hasattr(x, "tolist"):
            return x.tolist()
        return str(x)
    return json.dumps(o, default=other)
