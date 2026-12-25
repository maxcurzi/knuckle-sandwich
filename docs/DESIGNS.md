# Writing a design

A design is a folder: `design.toml` holds the brief and what was asked for as numbers, `program/design.py` is the design itself, written as a Python function.
The agent writes that function. You can write or change it too. KnuckleSandwich runs it in a sandbox (no network, no home folder, nothing but the tools)
and turns what it says into checks, 3D parts, a parts list, steps and studio pages.

```python
from knuckle.kit import material

def design(d):
    load = d.ask("load_kg")                                   # what the person asked for
    t = d.param("web_mm", 6, "mm", lo=3, hi=14)               # what the design decides
    m = material("PETG")

    stress = load * 9.81 / 2 * 100 * 6 / (t * 110 ** 2)       # work it out
    d.check("bending", "Bending stress at the wall", stress, at_most=m["yield_xy_mpa"] / 5, unit="MPa",
            how="M / W, against a fifth of the strength so that it does not creep")
    d.goal(minimise="bending")
    if d.quick:
        return                                                # everything above runs thousands of times in a search

    from build123d import Box
    d.part("web", "Web", Box(100, t, 110), "PETG")            # shapes, slow tools, charts, steps
```

## Two runs of the same function

`d.quick` is True when only numbers are wanted. That run takes milliseconds, and the search, the studies and the knock-on links use it: KnuckleSandwich moves every param and every ask
a little and looks which results move with it. Put closed-form calculations and the fast tools before `if d.quick: return`, and shapes and slow tools after it.
A check that exists in both runs has to come out the same in both, otherwise the build fails a check that says so. When a slow tool confirms a quick estimate, give the result a check of its own.

Call `d.buy` before `if d.quick: return` as well (without a shape), so that a check on the price can use `d.bought_gbp()` and the search can weigh one part against another. For a bought part that is also drawn,
work out the shape only `if not d.quick`.

Millimetres, x to the right, z up. The front, the side a person looks at, faces -y; a wall or a desk edge behind the thing is at +y.

## What `d` can do

| Call | For |
|---|---|
| `d.ask("load_kg")` | The number the person asked for. The program can read the asks and cannot change them. |
| `d.param(key, value, unit, lo=, hi=, step=, title=, note=, group=, confidence=, source=)` | A number the design decides. With `lo` and `hi` the search may move it. |
| `d.choose(key, value, options, title=, note=, group=)` | A choice: a material, a part number, a number of blades. |
| `d.assume(key, text)` | Something the brief did not say and the design rests on. |
| `d.num(key, value, unit, title, how=, confidence=, source=, group=, uses=)` | A result worth showing. |
| `d.check(key, title, value, answers= / at_most= / at_least= / ok=, unit=, how=, domain=, confidence=, group=, uses=, evidence=)` | Something that has to be true. `answers="load_kg"` takes the limit from the ask. `value=None` means that nobody knows yet. |
| `d.holds("load_kg", "Weight it carries", group=)` | Answers an ask of the kind "at least" with what the design really reaches: KnuckleSandwich raises the ask until the first other check fails, and names it. |
| `d.goal(minimise="mass_g")` or `d.goal(maximise="run_h")` | What the search should prefer among designs that pass everything. |
| `d.group(key, title, word, does, facts=[("check:bending", "at the wall")])` | A subsystem: a layer in the studio and a box in the block diagram. At most six. |
| `d.block(key, title, group, does, entities=)`, `d.link(a, b, carries, label, entity=)` | The block diagram: smaller boxes, and what flows between them. |
| `d.tools.<id>(...)` | An engineering tool, see [TOOLS.md](TOOLS.md). The answer is kept, and the run is listed as evidence. |
| `d.part(key, title, shape, material, made="print"/"cut"/"hand", at=, group=, explode=, up=, walls=, infill=, supports=, motion=, note=)` | A part you make, a build123d solid in mm. `at` takes a Location, `(x, y, z)`, or a list for several copies. |
| `d.buy(key, title, price_gbp, qty=, source=, mass_g=, shape=, at=, group=, note=, kind="bought"/"module"/"fastener"/"wire")` | A part you buy, with the price of one and the page it comes from. |
| `d.may_overlap(a, b, why)` | Two parts that are meant to share space, such as a screw in its hole. |
| `d.driver(key, title, turns, rpm)` | Something that turns; parts follow it with `motion=dict(driver=key, kind="turn", axis=(0,0,1), origin=(x,y,z), ratio=1)`. |
| `d.step(title, text, parts, tools, minutes, check)` | One step of putting it together. |
| `d.chart(key, title, x, {"name": y}, x_label, x_unit, y_label, y_unit, kind="line"/"scatter"/"bars", marks=)` | A chart. |
| `d.file("firmware/main.cpp", text, title)` | Any other file: firmware, a netlist, a drawing. |
| `d.hazard(key, danger, do)` | What can hurt somebody, and what to do about it. |
| `d.say(text)` | A doubt, or something to measure when the parts arrive. |
| `d.mass_g()`, `d.bought_gbp()` | What the parts so far weigh and cost. |

Keys are lower case: `web_mm`, `arm.sag`. In the studio they become `param:web_mm`, `check:arm.sag`, `part:web`, and every one can be commented on.

## What KnuckleSandwich checks by itself

- every ask that has a limit is answered by a check, and not with the ask itself;
- no two parts share space, unless `d.may_overlap` says why;
- the biggest printed part fits the printer in `library/workshop.json`;
- every bought part has a price, and every part appears in a step;
- a check that rests on an estimate passes only with 20 % to spare, otherwise it is a warning;
- limits: what an ask says is fixed when the design starts. The list of attempts shows every limit that moved.

## More than one file

Anything else in `program/` can be imported (`from gears import tooth`). A file `program/tools/<id>.py` that defines a `TOOL` adds a tool to this design only.
