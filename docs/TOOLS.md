# The toolbox

KnuckleSandwich does not have its own solvers. It uses the open source programs that engineers already trust, and puts each one behind the same small plug, so that a design program,
the search and the agent can call any of them in one line and get checked numbers back.

    knuckle tools              what is there, and what is installed
    knuckle tools check        run every tool on problems with a known answer
    knuckle tools help frame   how to call one

## A tool is one file

`knuckle/tools/<id>.py`, or `designs/<name>/program/tools/<id>.py` for one design only. [frame.py](../knuckle/tools/frame.py) is a complete example.

```python
def fan(work: Path, blades: int, d_mm: float, rpm: float) -> dict:
    """One paragraph that says what it answers. Then the units, every argument and every number that comes back."""
    ...
    return dict(flow_m3h=..., pressure_pa=..., files={"field": work / "field.vtu"}, warnings=["the mesh is coarse near the tips"])

TOOL = Tool(id="fan", title="Fans", field="fluid", call=fan, engine="OpenFOAM", licence="GPL-3.0", url="...", version=lambda: first_version(["simpleFoam", "-help"]),
            install="apt install openfoam", example="...", cases=cases, limits="steady flow, no noise")
```

Rules, all of them checked by the tests:

- **The docstring is the manual.** The agent reads nothing else before it calls the tool. Units in the names (`_mm`, `_n`, `_pa`, `_c`), or in the docstring where a name would be silly.
- **Plain arguments, plain answers.** Numbers, words, lists, dicts, and build123d solids where a shape is needed. Numbers first: the one the engineer asked for has an obvious name.
- **`cases` proves that it works.** At least two problems with a known answer from a textbook, a standard or a published measurement, with the source and an honest tolerance. `cases(call)` gets the function with the folder taken care of.
- **It says when not to believe it.** Not converged, outside its range, a mesh that is too coarse: raise `ToolProblem` with words that help, or add to `warnings`. A wrong number without a warning is the worst thing a tool can do.
- **It checks itself where it can.** Two mesh sizes, an energy balance, reactions that add up to the loads. Report the difference as a number, such as `mesh_change_pct`.
- **`fast=True`** only if a call takes milliseconds. Those may be used before `if d.quick: return`, thousands of times.
- It writes only in `work`, needs no network, and leaves other tools alone. Same input, same answer.
- It never asks for a licence key, and never sends anything to a printer or a machine.

Each tool runs inside the sandbox of the design program. Its answers are kept: the same question is free the next time, and the evidence in the studio lists the tool, its version, what went in and what came out.
