"""Write studio/src/data/schema.ts from knuckle/schema.py, so the browser and the pipeline cannot drift apart.

Run:  uv run python studio/scripts/gen_types.py          (or `npm run types` in studio/)
      uv run python studio/scripts/gen_types.py --check  (exit 1 if the file on disk is out of date)
"""
from __future__ import annotations
import inspect, sys, types, typing
from pathlib import Path
from pydantic import BaseModel
from pydantic_core import PydanticUndefined

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from knuckle import schema  # noqa: E402

OUT = ROOT / "studio" / "src" / "data" / "schema.ts"
ALIASES = {n: v for n, v in vars(schema).items() if typing.get_origin(v) is typing.Literal}


def ts(t) -> str:
    for name, alias in ALIASES.items():
        if t is alias or t == alias:
            return name
    o, a = typing.get_origin(t), typing.get_args(t)
    if o is typing.Literal:
        return " | ".join(repr(x).replace("'", '"') for x in a)
    if o in (typing.Union, types.UnionType):
        return " | ".join(dict.fromkeys(ts(x) for x in a))
    if o is list:
        inner = ts(a[0])
        return f"({inner})[]" if " | " in inner else f"{inner}[]"
    if o is tuple:
        return "[" + ", ".join(ts(x) for x in a) + "]"
    if o is dict:
        return f"Record<string, {ts(a[1])}>"
    if t is type(None):
        return "null"
    if t is typing.Any:
        return "unknown"
    if t in (float, int):
        return "number"
    if t is str:
        return "string"
    if t is bool:
        return "boolean"
    if inspect.isclass(t) and issubclass(t, BaseModel):
        return t.__name__
    raise TypeError(f"no TypeScript form for {t!r}")


def models():
    return [m for _, m in inspect.getmembers(schema, inspect.isclass)
            if issubclass(m, BaseModel) and m.__module__ == schema.__name__ and m.__name__ != "M"]


def render() -> str:
    lines = ["// Generated from knuckle/schema.py by studio/scripts/gen_types.py. Do not edit by hand.", ""]
    for n, v in ALIASES.items():
        lines.append(f"export type {n} = {' | '.join(repr(x).replace(chr(39), chr(34)) for x in typing.get_args(v))};")
    order = {name: i for i, name in enumerate(k for k in vars(schema))}
    for m in sorted(models(), key=lambda m: order[m.__name__]):
        hints = typing.get_type_hints(m)
        lines += ["", f"export interface {m.__name__} {{"]
        for f, info in m.model_fields.items():
            t = ts(hints[f])
            lines.append(f"  {f}: {t};")
        lines.append("}")
    reqs = {f: i.default for f, i in schema.Requirements.model_fields.items() if i.default is not PydanticUndefined}
    lines += ["", "/** Every requirement field, in the order the schema lists them. */",
              "export const REQUIREMENT_KEYS = [" + ", ".join(f'"{k}"' for k in reqs) + "] as const;",
              "", "/** Order of the plant parameters in the Rust core's C interface. */",
              "export const PLANT_KEYS = [" + ", ".join(f'"{k}"' for k in schema.PLANT_KEYS) + "] as const;", ""]
    return "\n".join(lines)


if __name__ == "__main__":
    text = render()
    if "--check" in sys.argv:
        ok = OUT.exists() and OUT.read_text() == text
        print("schema.ts is up to date" if ok else "schema.ts is out of date: run npm run types in studio/")
        sys.exit(0 if ok else 1)
    OUT.write_text(text)
    print(f"wrote {OUT.relative_to(ROOT)}")
