"""Electronic circuits with ngspice: operating point, sweep, frequency response and behaviour in time."""
from __future__ import annotations

import csv
import functools
import hashlib
import math
import re
from pathlib import Path

from . import Case, Tool, ToolProblem, command, first_version, run

LIB = Path(__file__).with_name("data") / "circuit_models.lib"
SUFFIX = {"t": 1e12, "g": 1e9, "meg": 1e6, "k": 1e3, "mil": 25.4e-6, "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15}
PINS = {"r": 2, "c": 2, "l": 2, "v": 2, "i": 2, "d": 2, "e": 4, "g": 4, "f": 2, "h": 2, "b": 2, "s": 4, "w": 2, "t": 4, "k": 0}
METER = "rcldvibefghsqmjxw"                               # parts whose currents are reported
BY_AMMETER = "dqmjxs"                                     # measured with a 0 V source in each pin, so that charging currents count and KCL holds
TIME = ("avg", "rms", "min", "max", "pp", "end", "at", "rise", "fall", "settle", "overshoot_pct", "freq", "duty_pct", "cross", "integral", "efficiency_pct")
FREQ = ("gain_db", "phase_deg", "mag", "f_3db", "f_low", "f_high", "bandwidth", "f_peak", "peak_db", "q", "f_unity", "phase_margin")
OWN = ("op", "tran", "ac", "sweep", "curves", "use", "worst_use", "worst_part", "step_change_pct", "files", "warnings", "parts")


# ------------------------------------------------------------------ the netlist
@functools.lru_cache(1)
def library() -> dict[str, dict]:
    """name -> {text, what, pins, ratings, source} of the models in data/circuit_models.lib"""
    out, about, block = {}, {}, None
    for line in LIB.read_text().splitlines():
        if line.startswith("*@"):
            name, what, pins, ratings, source = (x.strip() for x in line[2:].split("|"))
            about = dict(name=name, what=what, pins=pins, ratings={k: float(v) for k, v in (r.split("=") for r in ratings.split())}, source=source)
        elif line.lower().startswith(".model"):
            out[line.split()[1].lower()] = {**about, "text": line}
        elif line.lower().startswith(".subckt"):
            block = [line]
        elif block is not None:
            block.append(line)
            if line.lower().startswith(".ends"):
                out[block[0].split()[1].lower()] = {**about, "text": "\n".join(block)}
                block = None
    return out


def number(s: str) -> float | None:
    """A SPICE number, or None: 4.7k, 100n, 1Meg."""
    m = re.match(r"^([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)(meg|mil|[tgkmunpf])?[a-z]*$", s.strip().lower())
    return float(m[1]) * SUFFIX.get(m[2] or "", 1.0) if m else None


def _value(name: str, s: str) -> str:
    """The value of a resistor, capacitor or inductor as SPICE wants it. Catches the ways of writing that SPICE silently misreads."""
    kind, t = name[0].lower(), s.replace("µ", "u").replace("μ", "u").replace("Ω", "").replace("Ω", "").strip()
    if t.startswith(("{", "'")):
        return t
    m = re.match(r"^(\d+)(meg|[RrKkMmUuNnPpGg])(\d+)$", t, re.I)                             # 4k7, 2R2, 4n7
    if m:
        t = f"{m[1]}.{m[3]}" + ("" if m[2].lower() == "r" else m[2])
    if kind == "r" and re.match(r"^[\d.]+M$", t):
        raise ToolProblem(f"{name} {s}: in SPICE, M means milli. Write {t[:-1]}Meg for megohms, or {t[:-1]}m if you do mean milliohms")
    if kind == "c" and re.match(r"^[\d.]+(e[+-]?\d+)?F$", t, re.I):
        raise ToolProblem(f"{name} {s}: in SPICE, a bare F after a number means femto. Write {t[:-1]} for farads")
    if re.match(r"^[\d.]+r$", t, re.I):
        t = t[:-1]
    v = number(t)
    if v is None:
        raise ToolProblem(f"{name}: '{s}' is not a value. Write 4.7k, 100n, 10u, 1Meg or 1e-6, and a parameter in braces: {{name}}")
    if v <= 0 and kind != "r" or v == 0:
        raise ToolProblem(f"{name} has the value {s}: leave the part out, or give it a small value")
    return t


def _braces(line: str) -> str:
    """ngspice pastes {a*b} into the formula of a B source as a*b, so x/{a*b} would become x/a*b."""
    return re.sub(r"\{([^{}]*)\}", r"({\1})", line)


def _lines(netlist) -> list[str]:
    if isinstance(netlist, (list, tuple)):
        out = []
        for p in netlist:
            if isinstance(p, str):
                out += p.splitlines()
            elif isinstance(p, (list, tuple)):
                out.append(" ".join(f"{x:.12g}" if isinstance(x, float) else " ".join(f"{k}={v}" for k, v in x.items()) if isinstance(x, dict) else str(x) for x in p))
            else:
                raise ToolProblem(f"a part is a line of SPICE or a tuple such as ('R1', 'in', 'out', '1k'), got {p!r}")
    elif isinstance(netlist, str):
        out = netlist.splitlines()
    else:
        raise ToolProblem("netlist is SPICE text, or a list of parts such as [('R1', 'in', 'out', '1k')]")
    done = []
    for raw in out:
        s = re.split(r"\s;|\s\$\s|^;", raw.strip())[0].strip()
        if not s or s.startswith("*"):
            continue
        if s.startswith("+"):
            if not done:
                raise ToolProblem("the netlist starts with a continuation line (+)")
            done[-1] += " " + s[1:].strip()
        else:
            done.append(s)
    return done


class Netlist:
    """The circuit as text, checked, with the models it uses added and an ammeter where one is needed."""

    def __init__(self, netlist):
        lines = _lines(netlist)
        self.own = {l.split()[1].lower() for l in lines if l.lower().startswith((".model", ".subckt")) and len(l.split()) > 1}
        self.parts: dict[str, dict] = {}
        self.dots, self.deck, self.warnings, inside, wanted = [], [], [], False, set()
        for n, l in enumerate(lines):
            low = l.lower()
            if low.startswith("."):
                word = low.split()[0]
                if word in (".tran", ".ac", ".dc", ".op"):
                    raise ToolProblem(f"leave out the line '{l}' and pass it as an argument: tran=0.01, ac=(10, 1e6) or sweep=('V1', 0, 5, 0.1); the operating point is always worked out")
                if word in (".meas", ".measure", ".control", ".endc", ".plot", ".print", ".probe", ".save", ".four"):
                    raise ToolProblem(f"leave out the line '{l}' and ask with measure={{'name': 'avg v(out)'}}")
                if word in (".include", ".inc", ".lib"):
                    raise ToolProblem(f"'{l}': files cannot be read here. Paste the .model or .subckt into the netlist, or use a built-in model: {_names()}")
                if word == ".end":
                    break
                if word == ".subckt":
                    inside = True
                self.deck.append(l)
                if word == ".ends":
                    inside = False
                continue
            t = re.sub(r"\s*=\s*", "=", l).split()
            k = t[0][0].lower()
            if inside:                                                                        # taken as it is; only the models it names are looked up
                self.deck.append(self._repair(t) if k in "rcl" and len(t) > 3 else _braces(l) if k == "b" else l)
                wanted |= {x.lower() for x in t[1:]}
                continue
            if k not in PINS and k not in "qmjx":
                if n == 0:
                    continue                                                                  # a title
                raise ToolProblem(f"cannot read the line '{l}'. A part starts with its letter: R C L V I D Q M J X E G F H B S K T")
            if n == 0 and (len(t) < 4 or k in "qmjxd" and not {x.lower() for x in t[2:]} & (self.own | set(library()))):
                raise ToolProblem(f"the first line, '{l}', is not a part. If it is a title, leave it out or start it with *. If it is a part, it is too short or its model is not known. Built-in models: {_names()}")
            if t[0].lower() in self.parts:
                raise ToolProblem(f"two parts are called {t[0]}")
            p = dict(name=t[0], kind=k, nodes=[], model="", value=None, line=_braces(" ".join(t)) if k == "b" else " ".join(t))
            if k in "qmjx":
                rest = [x for x in t[1:] if "=" not in x and x.lower() != "params:"]
                hit = next((i for i, x in enumerate(rest) if i >= (1 if k == "x" else 3) and (x.lower() in self.own or x.lower() in library())), None)
                if hit is None:
                    raise ToolProblem(f"'{l}': no model of that name. Built in are {_names()}. Or write your own .model or .subckt line into the netlist")
                p["nodes"], p["model"] = rest[:hit], rest[hit]
            elif k != "k":
                if len(t) < PINS[k] + (2 if k in "rcldvi" else 1):
                    raise ToolProblem(f"'{l}' is too short: a {k.upper()} line is {k.upper()}name, {PINS[k]} nodes, then its value or model")
                p["nodes"] = t[1:1 + PINS[k]]
                if k in "eg" and re.match(r"^(value|vol|cur|poly|table)", t[3], re.I):
                    p["nodes"] = t[1:3]
                if k == "d":
                    p["model"] = t[3]
                    if t[3].lower() not in self.own and t[3].lower() not in library():
                        raise ToolProblem(f"{t[0]}: there is no diode model '{t[3]}'. Built in are {_names()}. Or write your own .model line, for example .model {t[3]} D(IS=1n N=1.8 RS=0.1)")
                if k in "rcl":
                    p["line"] = self._repair(t)
                    p["value"] = number(p["line"].split()[3])
                if k in "vi":
                    p["line"] = " ".join(t[:3] + [self._source(t[0], x) for x in t[3:]])
            for x in p["nodes"]:
                if "__" in x:
                    raise ToolProblem(f"node '{x}': names with two underscores are used by the tool")
            wanted |= {x.lower() for x in p["line"].split()[1:]}
            self.parts[t[0].lower()] = p
        if not self.parts:
            raise ToolProblem("the netlist has no parts")
        self.used = self._library(wanted)
        self._ground()

    @staticmethod
    def _repair(t: list[str]) -> str:
        if "=" in t[3]:
            a, b = t[3].split("=", 1)
            return " ".join([*t[:3], _value(t[0], b) if a.lower() == t[0][0].lower() else t[3], *t[4:]])
        return " ".join([*t[:3], _value(t[0], t[3]), *t[4:]])

    @staticmethod
    def _source(name: str, x: str) -> str:
        """5V and 2A mean what they say; to SPICE, 2A would be 2 atto."""
        x = x.replace("µ", "u").replace("μ", "u")
        return re.sub(r"(?<![\w.])([\d.]+(?:e[+-]?\d+)?)(meg|[tgkmunpf])?([av])(?![\w])", lambda m: m[1] + (m[2] or ""), x, flags=re.I)

    def _library(self, wanted: set[str]) -> list[str]:
        lib, todo, names = library(), sorted(wanted), []
        while todo:
            n = todo.pop(0)
            if n in lib and n not in self.own and n not in names:
                names.append(n)
                todo += [x.lower() for x in lib[n]["text"].split()[2:] if x.lower() in lib]
        return names

    def _ground(self) -> None:
        """Every node needs a way to ground that lets direct current through, otherwise its voltage means nothing."""
        up, count = {}, {}

        def find(x):
            while up.setdefault(x, x) != x:
                x = up[x]
            return x
        loop_up = {}

        def lfind(x):
            while loop_up.setdefault(x, x) != x:
                x = loop_up[x]
            return x
        zero = lambda x: "0" if x.lower() in ("0", "gnd") else x.lower()
        for p in self.parts.values():
            ns = [zero(x) for x in p["nodes"]]
            for x in ns:
                find(x)
                count[x] = count.get(x, 0) + 1
            k = p["kind"]
            joined = ns[:2] if k in "rlvdehwbs" else [ns[0], ns[2]] if k in "mj" else ns if k in "qxt" else []
            if k == "b" and not re.search(r"\bv\s*=", p["line"], re.I):
                joined = []
            for x in joined[1:]:
                up[find(joined[0])] = find(x)
            if k in "vleh" or k == "b" and joined:
                a, b = lfind(ns[0]), lfind(ns[1])
                if a == b:
                    raise ToolProblem(f"{p['name']} closes a loop that has only voltage sources and coils in it, so its direct current has no limit. Put a small resistor in series, such as 1m")
                loop_up[a] = b
        if "0" not in up:
            raise ToolProblem("no part is connected to node 0, which is ground. Call the common return 0")
        lost = [x for x in up if find(x) != find("0")]
        if lost:
            raise ToolProblem(f"node{'s' if len(lost) > 1 else ''} {', '.join(sorted(lost))} {'have' if len(lost) > 1 else 'has'} no path to ground for direct current (only capacitors, gates or current sources lead there). "
                              "Add a large resistor to 0, such as 10Meg; the secondary side of a transformer needs one too")
        inner = {zero(x) for p in self.parts.values() if p["kind"] == "x" for x in p["nodes"]}          # the speed of a motor is there to be looked at
        once = [x for x, n in count.items() if n == 1 and x not in inner]
        if once:
            self.warnings.append(f"only one part is connected to node {', '.join(sorted(once))}: a typing mistake, or a pin left open")

    def text(self) -> str:
        out = []
        for p in self.parts.values():
            if p["kind"] in BY_AMMETER:
                t = p["line"].split()
                for i, n in enumerate(p["nodes"]):
                    pin = f"{p['name'].lower()}__{i + 1}"
                    out.append(f"V__{pin} {n} {pin} 0")
                    t[1 + i] = pin
                out.append(" ".join(t))
            else:
                out.append(p["line"])
        return "\n".join(out + self.deck + [library()[n]["text"] for n in self.used])

    def plain(self) -> str:
        return "\n".join([p["line"] for p in self.parts.values()] + self.deck + [library()[n]["text"] for n in self.used])

    def saves(self) -> str:
        return " ".join(f"@{n}[{'current' if p['kind'] == 'i' else 'i'}]" for n, p in self.parts.items() if p["kind"] in "rcbgfi")

    def pin(self, part: dict, which: str) -> int:
        names = {"q": ["c", "b", "e", "s"], "m": ["d", "g", "s", "b"], "j": ["d", "g", "s"], "d": ["a", "k"]}.get(part["kind"], [])
        if part["kind"] == "x":
            m = part["model"].lower()
            head = next((l for l in self.deck if l.lower().startswith(".subckt") and l.split()[1].lower() == m), "") if m in self.own else library()[m]["text"].splitlines()[0]
            names = [x.lower() for x in head.split()[2:]]
        w = which.lower()
        if w.isdigit() and 1 <= int(w) <= len(part["nodes"]):
            return int(w) - 1
        if w in names[:len(part["nodes"])]:
            return names.index(w)
        raise ToolProblem(f"{part['name']} has no pin '{which}'. It has {', '.join(names[:len(part['nodes'])]) or 'pins 1 to ' + str(len(part['nodes']))}")


def _names() -> str:
    return ", ".join(v["name"] for v in library().values())


# ------------------------------------------------------------------ running ngspice
def _raw(path: Path) -> tuple[list[str], "np.ndarray"]:
    import numpy as np
    b = path.read_bytes()
    head, _, data = b.partition(b"Binary:\n")
    h = head.decode(errors="replace").splitlines()
    get = lambda k: next(l.split(":", 1)[1].strip() for l in h if l.startswith(k))
    nv = int(get("No. Variables"))
    names = [l.split("\t")[2].lower() for l in h[h.index("Variables:") + 1:] if l.startswith("\t")][:nv]
    kind = np.complex128 if "complex" in get("Flags") else np.float64
    a = np.frombuffer(data, kind)
    return names, a[:len(a) // nv * nv].reshape(-1, nv).T


def _explain(out: str) -> str:
    """What ngspice said, in words that lead to a repair."""
    low = out.lower()
    bad = [l.strip() for l in out.splitlines() if re.search(r"error|fatal|unknown|undefined|can't find|unable", l, re.I) and "no. of" not in l.lower()][:4]
    said = " ngspice said: " + " | ".join(bad) if bad else ""
    if "timestep too small" in low:
        m = re.search(r"trouble with node \"?([^\s\"]+)|trouble with ([^\s\"]+)[- ]instance (\S+)", out, re.I)
        at = f" near {next(x for x in m.groups() if x)}" if m else ""
        return f"the run in time got stuck{at}: something jumps faster than the solver can follow. Give switching sources a rise and fall time (10n), put a snubber or a small capacitor (100p) on the switching node, a resistor in series with ideal capacitors and coils{said}"
    if "singular matrix" in low:
        return f"the circuit has no single answer (singular matrix): look for a node that nothing holds, two voltage sources in parallel, or a coil straight across a voltage source{said}"
    if "no convergence" in low or "iteration limit" in low or "gmin stepping failed" in low or "source stepping failed" in low:
        return f"ngspice did not find a stable operating point. Check polarity and supplies first; then add a .nodeset line such as .nodeset v(out)=5, or start from zero with start='zero'{said}"
    return f"ngspice could not run the circuit.{said or ' ' + out[-500:]}"


class Result:
    """What one run of ngspice gave: any v(..), i(..), p(..) as an array."""

    def __init__(self, net: Netlist, names, data, kind: str):
        import numpy as np
        self.net, self.kind, self.np = net, kind, np
        self.x = data[0].real if kind != "op" else np.zeros(1)
        self.col = {n: data[i] for i, n in enumerate(names)}

    def node(self, n: str):
        n = n.strip().lower()
        if n in ("0", "gnd"):
            return self.np.zeros_like(self.x)
        v = self.col.get(f"v({n})", self.col.get(n))
        if v is None:
            nodes = sorted(k[2:-1] for k in self.col if k.startswith("v(") and "__" not in k)
            raise ToolProblem(f"there is no node '{n}'. The nodes are {', '.join(nodes)}")
        return v

    def part(self, name: str) -> tuple[dict, str]:
        base, _, pin = name.strip().partition(".")
        p = self.net.parts.get(base.lower())
        if p is None:
            raise ToolProblem(f"there is no part '{base}'. The parts are {', '.join(q['name'] for q in self.net.parts.values())}")
        return p, pin

    def current(self, p: dict, pin: int = 0):
        """Into pin `pin` of the part."""
        n, k = p["name"].lower(), p["kind"]
        if k in BY_AMMETER:
            return self.col[f"i(v__{n}__{pin + 1})"]
        sign = 1 if pin == 0 else -1
        for key in (f"i({n})", f"i(@{n}[i])", f"i(@{n}[current])", f"@{n}[i]", f"@{n}[current]"):
            if key in self.col and (self.kind != "ac" or key == f"i({n})"):
                return sign * self.col[key]
        if self.kind == "ac" and p["value"] and k in "rc":
            v = self.node(p["nodes"][0]) - self.node(p["nodes"][1])
            return sign * (v / p["value"] if k == "r" else v * 2j * math.pi * self.x * p["value"])
        raise ToolProblem(f"the current of {p['name']} is not available in this run. Put a 0 V source in series and ask for its current")

    def power(self, p: dict):
        if self.kind == "ac":
            raise ToolProblem("p(..) has no meaning in the frequency response: use tran= with a sine source")
        if p["kind"] in "kt":
            raise ToolProblem(f"no power is worked out for {p['name']}")
        return sum(self.node(n) * self.current(p, i) for i, n in enumerate(p["nodes"][:2] if p["kind"] in "eg" else p["nodes"]))

    def signal(self, expr: str):
        """v(out), v(a,b), i(R1), p(R1), and sums and products of them."""
        got = {}

        def sub(m):
            f, arg = m[1].lower(), m[2]
            if f == "v":
                ns = arg.split(",")
                y = self.node(ns[0]) - (self.node(ns[1]) if len(ns) > 1 else 0)
            else:
                p, pin = self.part(arg)
                y = self.power(p) if f == "p" else self.current(p, self.net.pin(p, pin) if pin else 0)
            got[f"s{len(got)}_"] = y
            return f"s{len(got) - 1}_"
        code = re.sub(r"\b([vip])\(\s*([^()]*?)\s*\)", sub, expr, flags=re.I)
        if not got:
            raise ToolProblem(f"'{expr}' names no signal. Signals are v(node), v(a,b), i(part), i(part.pin) and p(part)")
        if not re.fullmatch(r"(s\d+_|abs|sqrt|\d+\.?\d*(e[+-]?\d+)?|[-+*/(). ])+", code):
            raise ToolProblem(f"cannot read '{expr}'. Use + - * / ( ) abs sqrt with v(..), i(..) and p(..)")
        with self.np.errstate(divide="ignore", invalid="ignore"):
            try:
                return self.np.asarray(eval(code.replace("^", "**"), {"__builtins__": {}}, {**got, "abs": self.np.abs, "sqrt": self.np.sqrt}))
            except SyntaxError:
                raise ToolProblem(f"cannot read '{expr}'. Use + - * / ( ) with v(..), i(..) and p(..)") from None


def _spice(work: Path, net: Netlist, kind: str, line: str, temp_c: float, name: str, reltol: float = 2e-4) -> Result:
    """One analysis. If it does not converge, once more with sturdier settings, and a warning.
    ngspice's own reltol of 1e-3 gets switching losses wrong by half and the period of a flip-flop by 20 %; 2e-4 settles both."""
    from numpy import isfinite
    exe = command("ngspice")
    said = ""
    for i, opts in enumerate(("", ".options method=gear reltol=0.003 gmin=1e-10 itl1=500 itl4=200 cshunt=1e-15")):
        saves = net.saves() if kind != "ac" else ""
        (work / f"{name}.cir").write_text(f"* {name}\n{net.text()}\n.options temp={temp_c:g} {'' if kind == 'ac' else f'itl4=60 reltol={reltol:g}'}\n{opts}\n.save all {saves}\n{line}\n.end\n")
        (work / f"{name}.raw").unlink(missing_ok=True)
        out = run([exe, "-b", "-n", "-r", f"{name}.raw", f"{name}.cir"], work, timeout=600, ok_codes=None)
        said = said or out
        raw = work / f"{name}.raw"
        if raw.exists() and raw.stat().st_size and "aborted" not in out.lower() and "singular matrix" not in out.lower():
            names, data = _raw(raw)
            if data.size and isfinite(data).all():
                if i and name in ("op", "tran", "ac", "sweep"):
                    net.warnings.append(f"{name}: ngspice needed looser settings to get through, so trust this to about 1 % at best")
                return Result(net, names, data, kind)
        if re.search(r"no such|unknown|undefined|can't find|syntax", out, re.I):
            break
    raise ToolProblem(_explain(said))


# ------------------------------------------------------------------ measuring
def _mean(np, x, y):
    return float(np.trapezoid(y, x) / (x[-1] - x[0]))


def _crossings(np, x, y, level: float, up: bool | None = None):
    """Places where y passes `level`, by straight lines between points."""
    a, b = y[:-1] - level, y[1:] - level
    hit = np.nonzero((a < 0) & (b >= 0) if up else (a > 0) & (b <= 0) if up is False else (a * b < 0) | ((b == 0) & (a != 0)))[0]
    return x[hit] + (x[hit + 1] - x[hit]) * (-a[hit]) / (b[hit] - a[hit])


def _over_time(np, what: str, at: float | None, x, y, expr: str) -> float:
    end = float(y[-1])
    if what in ("avg", "rms", "integral", "efficiency_pct"):
        return _mean(np, x, y) if what == "avg" else math.sqrt(_mean(np, x, y * y)) if what == "rms" else float(np.trapezoid(y, x))
    if what in ("min", "max", "pp", "end"):
        return {"min": lambda: float(y.min()), "max": lambda: float(y.max()), "pp": lambda: float(y.max() - y.min()), "end": lambda: end}[what]()
    if what == "at":
        return float(np.interp(at, x, y))
    if what in ("rise", "fall", "settle", "overshoot_pct"):
        lo, hi = (float(y[0]), end) if what in ("settle", "overshoot_pct") else (float(y.min()), float(y.max()))
        if abs(hi - lo) < 1e-12 * max(abs(hi), abs(lo), 1e-12):
            raise ToolProblem(f"'{what} {expr}': the signal does not move")
        if what == "overshoot_pct":
            return max(0.0, float(((y - lo) / (hi - lo)).max() - 1) * 100)
        if what == "settle":
            out = np.nonzero(np.abs(y - end) > 0.02 * abs(hi - lo))[0]
            return float(x[min(out[-1] + 1, len(x) - 1)] - x[0]) if len(out) else 0.0
        a, b = lo + 0.1 * (hi - lo), lo + 0.9 * (hi - lo)
        first = _crossings(np, x, y, a if what == "rise" else b, what == "rise")
        for t in first:
            then = _crossings(np, x, y, b if what == "rise" else a, what == "rise")
            then = then[then > t]
            if len(then):
                t0 = first[first < then[0]][-1]
                return float(then[0] - t0)
        raise ToolProblem(f"'{what} {expr}': the signal does not go from {'10 to 90' if what == 'rise' else '90 to 10'} % of its range in this window")
    if what in ("freq", "duty_pct"):
        mid = (y.max() + y.min()) / 2
        ups, downs = _crossings(np, x, y, mid, True), _crossings(np, x, y, mid, False)
        if len(ups) < 2:
            raise ToolProblem(f"'{what} {expr}': needs at least two periods in the window")
        if what == "freq":
            return float((len(ups) - 1) / (ups[-1] - ups[0]))
        inside = (downs > ups[0]) & (downs < ups[-1])
        return float(sum(d - ups[ups < d][-1] for d in downs[inside]) / (ups[-1] - ups[0]) * 100)
    if what == "cross":
        c = _crossings(np, x, y, at)
        if not len(c):
            raise ToolProblem(f"'cross@{at:g} {expr}': it never gets there, it stays between {y.min():.4g} and {y.max():.4g}")
        return float(c[0])
    raise ToolProblem(f"no measurement '{what}'")


def _over_freq(np, what: str, at: float | None, f, y, expr: str) -> float:
    mag = np.abs(y)
    if not mag.max() > 0:
        raise ToolProblem(f"'{what} {expr}' is zero at every frequency. Does a source have AC 1 in its line, such as V1 in 0 DC 0 AC 1?")
    db, lf = 20 * np.log10(np.maximum(mag, 1e-30)), np.log10(f)
    ang = np.unwrap(np.angle(y))
    if what in ("gain_db", "phase_deg", "mag"):
        if at is None:
            raise ToolProblem(f"'{what} {expr}' needs a frequency: '{what}@1000 {expr}'")
        if not f[0] * 0.999 <= at <= f[-1] * 1.001:
            raise ToolProblem(f"'{what}@{at:g}': the run goes from {f[0]:g} to {f[-1]:g} Hz")
        v = float(np.interp(math.log10(at), lf, {"gain_db": db, "phase_deg": np.degrees(ang), "mag": mag}[what]))
        return (v + 180) % 360 - 180 if what == "phase_deg" else v
    k = int(db.argmax())
    peak, where = float(db[k]), float(f[k])
    if 0 < k < len(f) - 1:                                                                    # the top of a parabola through three points
        a, b, c = db[k - 1:k + 2]
        d = 0.5 * (a - c) / (a - 2 * b + c) if a - 2 * b + c else 0.0
        peak, where = float(b - 0.25 * (a - c) * d), float(10 ** (lf[k] + d * (lf[k + 1] - lf[k - 1]) / 2))
    if what in ("peak_db", "f_peak"):
        return peak if what == "peak_db" else where
    low = [10 ** v for v in _crossings(np, lf, db, peak - 3.0103, True) if 10 ** v <= where]
    high = [10 ** v for v in _crossings(np, lf, db, peak - 3.0103, False) if 10 ** v >= where]
    if what in ("f_low", "f_high", "bandwidth", "q"):
        need = {"f_low": [low], "f_high": [high]}.get(what, [low, high])
        if not all(need):
            raise ToolProblem(f"'{what} {expr}': the response does not fall 3 dB below its peak of {peak:.2f} dB on {'the low side' if not low and what != 'f_high' else 'the high side'} between {f[0]:g} and {f[-1]:g} Hz. Widen ac=")
        return {"f_low": lambda: low[-1], "f_high": lambda: high[0], "bandwidth": lambda: high[0] - low[-1], "q": lambda: where / (high[0] - low[-1])}[what]()
    if what == "f_3db":
        ends = float(db[0]), float(db[-1])
        if max(ends) < peak - 20 or abs(ends[0] - ends[1]) < 3:
            raise ToolProblem(f"'f_3db {expr}' is for a low-pass or a high-pass. This one is {ends[0]:.1f} dB at the low end, {ends[1]:.1f} dB at the high end and {peak:.1f} dB at its peak: use f_low, f_high, bandwidth or q, or widen ac=")
        c = _crossings(np, lf, db, ends[0] - 3.0103, False) if ends[0] > ends[1] else _crossings(np, lf, db, ends[1] - 3.0103, True)
        return float(10 ** (c[0] if ends[0] > ends[1] else c[-1]))
    if what in ("f_unity", "phase_margin"):
        c = _crossings(np, lf, db, 0.0, False)
        if not len(c):
            raise ToolProblem(f"'{what} {expr}': the magnitude does not fall through 1 between {f[0]:g} and {f[-1]:g} Hz")
        return float(10 ** c[-1]) if what == "f_unity" else (180 + math.degrees(float(np.interp(c[-1], lf, ang)))) % 360
    raise ToolProblem(f"no measurement '{what}'")


def _read_measure(name: str, spec) -> tuple[str, float | None, str]:
    if name in OWN or not re.match(r"^[a-z]\w*$", name, re.I):
        raise ToolProblem(f"measure: '{name}' cannot be a name. Use a word such as ripple_v, and none of {', '.join(OWN)}")
    m = re.match(r"^\s*(\w+)\s*(?:@\s*([-+\d.eE]+(?:meg|[a-z])?))?\s+(.+?)\s*$", str(spec), re.I)
    if not m or m[1].lower() not in TIME + FREQ + ("op",):
        raise ToolProblem(f"measure '{name}': '{spec}' is not understood. It is a word and a signal, such as 'avg v(out)', 'pp i(L1)' or 'gain_db@1000 v(out)/v(in)'. "
                          f"In time or over a sweep: {', '.join(TIME)}. Over frequency: {', '.join(FREQ)}. At the operating point: op")
    at = number(m[2]) if m[2] else None
    if m[1].lower() in ("at", "cross") and at is None:
        raise ToolProblem(f"measure '{name}': write '{m[1]}@<number> {m[3]}'")
    return m[1].lower(), at, m[3]


def _measure(np, runs: dict[str, Result], settle: float, spec: tuple) -> float:
    what, at, expr = spec
    if what == "op":
        return float(runs["op"].signal(expr)[0])
    if what in FREQ:
        if "ac" not in runs:
            raise ToolProblem(f"'{what} {expr}' needs the frequency response: pass ac=(10, 1e6) and give one source AC 1")
        r = runs["ac"]
        return _over_freq(np, what, at, r.x, r.signal(expr), expr)
    kind = "tran" if "tran" in runs else "sweep"
    if kind not in runs:
        raise ToolProblem(f"'{what} {expr}' needs a run in time or a sweep: pass tran=<seconds> or sweep=(...)")
    r = runs[kind]
    keep = r.x >= settle * (1 - 1e-9) if kind == "tran" else slice(None)
    if what == "efficiency_pct":
        a, _, b = expr.partition("/")
        if not b:
            raise ToolProblem("efficiency is 'efficiency_pct p(Rload)/p(V1)'")
        return abs(_mean(np, r.x[keep], r.signal(a)[keep])) / max(abs(_mean(np, r.x[keep], r.signal(b)[keep])), 1e-30) * 100
    return _over_time(np, what, at, r.x[keep], r.signal(expr)[keep], expr)


# ------------------------------------------------------------------ the tool
def circuit(work: Path, netlist: str | list, tran: float | None = None, ac: tuple | None = None, sweep: tuple | None = None, measure: dict | None = None, ratings: dict | None = None,
            show: list | None = None, settle: float = 0.0, step: float | None = None, start: str = "op", temp_c: float = 25.0, check: bool = True) -> dict:
    """Voltages, currents and powers of an electronic circuit. Volts, amperes, watts, seconds, hertz.

    netlist: SPICE text without title and analysis lines, or a list of parts. Ground is node 0. Write 4.7k, 100n, 10u, 1Meg (M alone means milli in SPICE).
             "V1 in 0 DC 12\\nR1 in out 1k\\nC1 out 0 100n"   or   [("V1", "in", 0, 12), ("R1", "in", "out", "1k"), ("C1", "out", 0, 100e-9)]
             Sources: DC 12 | SIN(offset amplitude hertz) | PULSE(low high delay rise fall on-time period) | PWL(t1 v1 t2 v2 ...) | AC 1 for the frequency response.
             Own .model, .subckt, .param, .ic and .nodeset lines are fine.
    Built-in models (typical parts; a real one differs by its datasheet's spread):
      diodes "D1 anode cathode NAME": 1N4148 1N4007 1N5819 SS34, zeners 1N4733A (5.1 V) 1N4742A (12 V), LED_RED LED_GREEN LED_BLUE LED_WHITE LED_WHITE_1W LED_IR
      MOSFETs "M1 drain gate source NAME": n-channel 2N7002 AO3400A IRLZ44N IRF540N, p-channel AO3401A
      transistors "Q1 collector base emitter NAME": npn 2N3904 BC547B 2N2222A, pnp 2N3906 BC557B 2N2907A
      op-amps "X1 in+ in- supply+ supply- out NAME": LM358 TL072 MCP6002, OPAMP GBW=1e6 SR=1e6 ILIM=25m, comparator LM393 (needs a pull-up)
      "X1 in out supply gnd GATE_DRIVER RUP=5 RDN=5 TD=30n"      "X1 in boot high_gate switch supply low_gate gnd HALF_BRIDGE_DRIVER DT=100n"
      "X1 in out gnd BUCK VSET=5 EFF=0.9 ILIM=3" (averaged, no ripple; also BOOST)      "X1 in out gnd LDO VSET=3.3 DROP=0.3 ILIM=0.5"
      "X1 in switch gnd duty BUCK_STAGE" (averaged half bridge for a control loop, put L and C behind it)      "X1 plus minus speed DC_MOTOR R=1 L=0.5m KT=10m J=1e-6 TLOAD=0"
    tran:    length of a run in time, in seconds. step: largest time step (chosen by itself if left out). settle: seconds at the start that the results leave out.
             start: "op" starts from the operating point, "zero" with every capacitor empty and every coil without current (or at its IC=).
    ac:      (from Hz, to Hz), frequency response; one source needs AC 1.
    sweep:   (source, resistor or "temp", from, to, step), e.g. ("V1", 0, 5, 0.05).
    measure: {"ripple_v": "pp v(out)", "loss_w": "avg p(M1)", "eff": "efficiency_pct p(Rload)/p(V1)", "f3": "f_3db v(out)/v(in)"}: each comes back under its own name.
             signals: v(node) v(a,b) i(part) p(part) i(Q1.b) i(X1.out), with + - * / ( ) abs sqrt.
             i(part) flows into its first pin (into the collector or drain), so a source that delivers has a negative current and a negative power. p(part) is what the part takes in.
             in time or over a sweep: avg rms min max pp end at@<x> cross@<level> rise fall (10 to 90 % of the range, first edge) settle (into 2 %) overshoot_pct freq duty_pct integral efficiency_pct
             over frequency: gain_db@<Hz> phase_deg@<Hz> mag@<Hz> f_3db f_low f_high bandwidth f_peak peak_db q f_unity phase_margin.      operating point: op
    ratings: {"M1": {"v": 30, "a": 5, "a_avg": 2, "a_rms": 3, "w": 1, "vgs": 12}, "R1": {"w": 0.25}, "C1": {"v": 25, "a_rms": 1}}: peak voltage across, peak, average and rms current, average power, gate voltage.
             Built-in parts bring their own. Anything over its rating is in warnings.
    show:    signals for the curves, e.g. ["v(out)", "i(L1)"]. Left out: those that are measured.

    Returns every name in measure; op {"v(out)": V, "i(R1)": A, "p(R1)": W, ...}; tran {"v(out)": {avg, rms, min, max, pp}, ...} for every node and part;
    curves {"tran" | "ac" | "sweep": {"x": [...], "v(out)": [...]}} with up to 600 points for d.chart (over frequency: "v(out) dB" and "v(out) deg", x evenly spaced on a log scale);
    use {"M1.w": fraction of the rating}, worst_part, worst_use; step_change_pct (how much the measured values move in a second run with twice the step; check=False saves that run).
    Files: circuit.cir (runs in any ngspice) and the full data as CSV.
    """
    import numpy as np
    net = Netlist(netlist)
    if start not in ("op", "zero"):
        raise ToolProblem("start is 'op' or 'zero'")
    specs = {k: _read_measure(k, v) for k, v in (measure or {}).items()}
    runs: dict[str, Result] = {}
    if start != "zero" or not tran:
        runs["op"] = _spice(work, net, "op", ".op", temp_c, "op")
    change = None
    if tran is not None:
        tran = float(tran)
        if not tran > settle >= 0:
            raise ToolProblem(f"tran={tran:g} s has to be longer than settle={settle:g} s")
        h = float(step) if step else _pick_step(net, tran)
        if tran / h > 3e6:
            raise ToolProblem(f"{tran / h:.0f} time steps are too many: shorten tran= (start near the end state with .ic v(out)=5 and i of a coil with IC=) or raise step=")
        line = lambda k: f".tran {h * k / 100:.6g} {tran:.10g} 0 {h * k:.6g}{' uic' if start == 'zero' else ''}"
        runs["tran"] = _spice(work, net, "tran", line(1), temp_c, "tran")
        if runs["tran"].x[-1] < tran * 0.999:
            raise ToolProblem(f"the run stopped at {runs['tran'].x[-1]:.4g} s of {tran:g} s")
    if ac is not None:
        f1, f2 = float(ac[0]), float(ac[1])
        if not 0 < f1 < f2:
            raise ToolProblem("ac=(from, to) in hertz, both above 0")
        if not any(p["kind"] in "vi" and re.search(r"\bac\b", p["line"], re.I) for p in net.parts.values()):
            raise ToolProblem("the frequency response needs a source with AC 1 in its line, such as V1 in 0 DC 5 AC 1")
        dec = math.log10(f2 / f1)
        runs["ac"] = _spice(work, net, "ac", f".ac dec {max(50, min(400, math.ceil(600 / dec)))} {f1:.10g} {f2:.10g}", temp_c, "ac")
    if sweep is not None:
        if len(sweep) != 4:
            raise ToolProblem("sweep=(source, from, to, step), e.g. ('V1', 0, 5, 0.05)")
        what, a, b, s = str(sweep[0]), *(float(x) for x in sweep[1:])
        if what.lower() != "temp" and (what.lower() not in net.parts or what[0].lower() not in "vir"):
            raise ToolProblem(f"sweep: '{what}' has to be a voltage source, a current source or a resistor of the netlist, or 'temp'")
        if s == 0 or a == b or abs(b - a) / abs(s) > 1e5:
            raise ToolProblem("sweep: from and to must differ, and the step has to be of a sensible size")
        runs["sweep"] = _spice(work, net, "sweep", f".dc {what} {a:.10g} {b:.10g} {math.copysign(abs(s), b - a):.10g}", temp_c, "sweep")
    out = {k: _measure(np, runs, settle, s) for k, s in specs.items()}
    warn = net.warnings

    if "tran" in runs and check:                                                              # the same with twice the step: how much do the answers move?
        two = {**runs, "tran": _spice(work, net, "tran", line(2), temp_c, "tran_check")}
        if specs:
            pairs = []
            for k, s in specs.items():
                if s[0] in TIME:
                    try:
                        pairs.append((out[k], _measure(np, two, settle, s)))
                    except ToolProblem:
                        warn.append(f"{k} could be measured with one time step and not with another: give it a longer run, so that the window holds several periods")
        else:
            pairs = [(_measure(np, r, settle, ("rms", None, f"v({n})")), _measure(np, two, settle, ("rms", None, f"v({n})"))) for r in (runs,) for n in _nodes(net)]
        change = max((abs(a - b) / max(abs(a), abs(b), 1e-9) * 100 for a, b in pairs), default=0.0)
        if change > 3:
            warn.append(f"the measured values move by {change:.1f} % when the time step is doubled: set step={h / 4:.2g} or smaller")
        for f in ("tran_check.cir", "tran_check.raw"):
            (work / f).unlink(missing_ok=True)

    if "op" in runs:
        r = runs["op"]
        out["op"] = {f"v({n})": float(r.node(n)[0]) for n in _nodes(net)}
        for p in net.parts.values():
            if p["kind"] in METER:
                out["op"][f"i({p['name']})"] = float(r.current(p)[0])
                out["op"][f"p({p['name']})"] = float(r.power(p)[0])
    if "tran" in runs:
        r = runs["tran"]
        keep = r.x >= settle * (1 - 1e-9)
        x, out["tran"] = r.x[keep], {}
        sig = {f"v({n})": r.node(n) for n in _nodes(net)}
        for p in net.parts.values():
            if p["kind"] in METER:
                sig[f"i({p['name']})"], sig[f"p({p['name']})"] = r.current(p), r.power(p)
        for k, y in sig.items():
            y = y[keep]
            out["tran"][k] = dict(avg=_mean(np, x, y), rms=math.sqrt(max(_mean(np, x, y * y), 0)), min=float(y.min()), max=float(y.max()), pp=float(y.max() - y.min()))
    use = _ratings(np, net, runs, settle, ratings or {})
    warn += [f"{k} is at {v * 100:.0f} % of its rating" for k, v in use.items() if v > 1.0]
    if use:
        out["worst_part"], out["worst_use"] = max(use.items(), key=lambda kv: kv[1])
    out["use"] = use
    if change is not None:
        out["step_change_pct"] = change

    files = {"circuit.cir": work / "circuit.cir"}
    lines = [".op"] + ([line(1)] if tran else []) + ([f".ac dec 100 {f1:g} {f2:g}"] if ac else []) + ([f".dc {what} {a:g} {b:g} {s:g}"] if sweep else [])
    (work / "circuit.cir").write_text(f"* written by the circuit tool of KnuckleSandwich\n{net.plain()}\n.options temp={temp_c:g}\n" + "\n".join(lines) + "\n.end\n")
    out["curves"] = {}
    wanted = show or list(dict.fromkeys(m for s in specs.values() for m in ([s[2]] if s[0] != "efficiency_pct" else s[2].split("/")))) or [f"v({n})" for n in _nodes(net)][:6]
    for kind, r in runs.items():
        if kind == "op":
            continue
        ys = {}
        for e in wanted:
            try:
                ys[e.strip()] = r.signal(e)
            except ToolProblem:
                if show and kind != "ac":
                    raise
        if kind == "ac":
            ys = {f"{e} {u}": g for e, y in ys.items() for u, g in (("dB", 20 * np.log10(np.maximum(np.abs(y), 1e-30))), ("deg", np.degrees(np.unwrap(np.angle(y)))))}
        x = r.x
        with open(work / f"{kind}.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow([{"tran": "s", "ac": "Hz", "sweep": str(sweep[0]) if sweep else ""}[kind], *ys])
            hop = max(1, len(x) // 50_000)
            w.writerows([[f"{v:.7g}" for v in row] for row in zip(x[::hop], *(y[::hop] for y in ys.values()))])
        files[f"{kind}.csv"] = work / f"{kind}.csv"
        keep = x >= (settle if kind == "tran" else -math.inf)
        grid = x[keep] if len(x[keep]) <= 600 else np.geomspace(x[0], x[-1], 400) if kind == "ac" else np.linspace(x[keep][0], x[-1], 600)
        order = slice(None) if x[-1] >= x[0] else slice(None, None, -1)
        out["curves"][kind] = {"x": grid, **{k: np.interp(grid, x[order], y[order]) for k, y in ys.items()}}
    for f in work.glob("*.raw"):
        f.unlink()
    for f in ("op.cir", "tran.cir", "ac.cir", "sweep.cir"):
        (work / f).unlink(missing_ok=True)
    return {**out, "files": files, "warnings": warn}


def _nodes(net: Netlist) -> list[str]:
    seen = {}
    for p in net.parts.values():
        for n in p["nodes"]:
            if n.lower() not in ("0", "gnd"):
                seen.setdefault(n.lower(), n)
    return list(seen.values())


def _pick_step(net: Netlist, tran: float) -> float:
    """A thousand steps, and at least forty in a period of the fastest source and ten in its shortest pulse."""
    h = tran / 1000
    for p in net.parts.values():
        if p["kind"] not in "vi":
            continue
        m = re.search(r"\b(sin|pulse)\s*\(?\s*([^)]*)", p["line"], re.I)
        if not m:
            continue
        v = [number(x) or 0.0 for x in re.split(r"[\s,]+", m[2].strip())]
        if m[1].lower() == "sin" and len(v) > 2 and v[2] > 0:
            h = min(h, 1 / v[2] / 40)
        if m[1].lower() == "pulse" and len(v) > 6 and v[6] > 0:
            h = min(h, v[6] / 40, max(v[5] / 10, v[6] / 400))
    return h


def _ratings(np, net: Netlist, runs: dict[str, Result], settle: float, given: dict) -> dict[str, float]:
    """{"M1.w": how much of the rating is used}"""
    known = {k.lower(): v for k, v in given.items()}
    for k in known:
        if k not in net.parts:
            raise ToolProblem(f"ratings: there is no part '{k}'")
    r = runs.get("tran") or runs.get("op")
    if r is None:
        return {}
    keep = r.x >= settle * (1 - 1e-9) if r.kind == "tran" else slice(None)
    mean = (lambda y: _mean(np, r.x[keep], y)) if r.kind == "tran" else (lambda y: float(y[0]))
    out = {}
    for n, p in net.parts.items():
        lim = {**(library()[p["model"].lower()]["ratings"] if p["model"] and p["model"].lower() in library() and p["model"].lower() not in net.own else {}), **known.get(n, {})}
        if not lim or p["kind"] in "kt":
            continue
        ns, k = p["nodes"], p["kind"]
        a, b = (ns[0], ns[2]) if k in "mqj" else (ns[2], ns[3]) if k == "x" and len(ns) == 5 else (ns[0], ns[1])
        v, i = (r.node(a) - r.node(b))[keep], r.current(p)[keep]
        if k == "d":
            v = np.maximum(-v, 0)
        for what, limit in lim.items():
            if not float(limit) > 0:
                raise ToolProblem(f"ratings: {p['name']} {what} has to be above 0")
            if what == "v":
                got = float(np.abs(v).max())
            elif what == "a":
                got = float(np.abs(i).max())
            elif what == "a_avg":
                got = abs(mean(i))
            elif what == "a_rms":
                got = math.sqrt(max(mean(i * i), 0.0))
            elif what == "w":
                got = mean(r.power(p)[keep])
            elif what == "vgs" and k == "m":
                got = float(np.abs(r.node(ns[1]) - r.node(ns[2]))[keep].max())
            else:
                raise ToolProblem(f"ratings: '{what}' of {p['name']} is not known. Use v, a, a_avg, a_rms, w, and vgs for a MOSFET")
            out[f"{p['name']}.{what}"] = got / float(limit)
    return out


# ------------------------------------------------------------------ known answers
def cases(call) -> list[Case]:
    pi = math.pi
    rc = call("V1 in 0 AC 1\nR1 in out 1k\nC1 out 0 100n", ac=(10, 1e6), measure=dict(f="f_3db v(out)/v(in)", phase="phase_deg@1591.549 v(out)"))
    step = call("V1 in 0 PULSE(0 5 0 1n 1n 1 2)\nR1 in out 1k\nC1 out 0 100n", tran=1e-3, measure=dict(rise="rise v(out)", tau="cross@3.160603 v(out)"))
    L, C, R = 1e-3, 1e-6, 10.0
    f0, q = 1 / (2 * pi * math.sqrt(L * C)), math.sqrt(L / C) / R
    rlc = call(f"V1 in 0 AC 1\nL1 in a {L}\nC1 a out {C}\nR1 out 0 {R}", ac=(500, 50e3), measure=dict(f="f_peak v(out)", bw="bandwidth v(out)", q="q v(out)"))
    # full-wave rectifier with a smoothing capacitor: it empties through R from the crest until the next half wave is as high, Vp cos θ = Vp exp(-(π - θ) / (ω R C))
    Vp, f, Cf, Rl = 20.0, 50.0, 4700e-6, 100.0
    rect = call(f".model ideal D(IS=1e-9 N=0.05 RS=1m)\nV1 a 0 SIN(0 {Vp} {f})\nV2 b 0 SIN(0 -{Vp} {f})\nD1 a out ideal\nD2 b out ideal\nC1 out 0 {Cf}\nR1 out 0 {Rl}", tran=0.2, settle=0.1, step=2e-5,
                measure=dict(ripple="pp v(out)", freq="freq v(out)"))
    th = 0.1
    for _ in range(100):
        th = math.acos(math.exp(-(pi - th) / (2 * pi * f * Rl * Cf)))
    # common emitter stage: gain = -gm (RC || ro), gm = IC / VT, with an ideal transistor model so that the formula is exact
    vt = 1.380649e-23 * 298.15 / 1.602176634e-19
    ce = call(".model q NPN(IS=1e-15 BF=100 VAF=100)\nVcc vcc 0 12\nVb b 0 DC 0.7 AC 1\nRC vcc c 4.7k\nQ1 c b 0 q", ac=(10, 1e4), measure=dict(gain="mag@1000 v(c)", ic="op i(Q1)", vce="op v(c)"))
    ro = (100 + ce["vce"] - 0.7) / ce["ic"]
    want_gain = ce["ic"] / vt * (4700 * ro / (4700 + ro))
    # synchronous buck, ideal switches: Vout = D Vin, inductor ripple Vout (1 - D) / (f L), output ripple dI / (8 f C)
    Vin, D, fs, Lb, Cb, Rb = 12.0, 0.4167, 100e3, 47e-6, 47e-6, 2.5
    Vo = D * Vin
    buck = call(f""".model sw SW(VT=0.5 VH=0 RON=1m ROFF=1Meg)
        V1 in 0 {Vin}
        Vg g 0 PULSE(0 1 0 1n 1n {D / fs - 1e-9:.6g} {1 / fs})
        Vh h 0 1
        S1 in sw g 0 sw
        S2 sw 0 h g sw
        L1 sw out {Lb} IC={Vo / Rb}
        C1 out 0 {Cb} IC={Vo}
        R1 out 0 {Rb}""", tran=3e-3, settle=2.6e-3, start="zero", measure=dict(v="avg v(out)", di="pp i(L1)", dv="pp v(out)", eff="efficiency_pct p(R1)/p(V1)"))
    di = Vo * (1 - D) / fs / Lb
    opamp = call("V1 in 0 AC 1\nVp vp 0 5\nVn vn 0 -5\nX1 in fb vp vn out OPAMP GBW=1e6 SR=1e6\nR1 fb 0 1k\nR2 out fb 9k", ac=(10, 1e7), measure=dict(g="gain_db@100 v(out)", f="f_3db v(out)"))
    led = call("V1 in 0 5\nR1 in a 150\nD1 a 0 LED_RED")
    # a model has to stay inside its datasheet
    fet = call([("V1", "g", 0, 4.5), ("I1", 0, "d", 5.0), ("M1", "d", "g", 0, "AO3400A")])
    return [Case("RC low-pass, 1 kohm and 100 nF: -3 dB frequency", rc["f"], 1 / (2 * pi * 1e3 * 100e-9), 0.002, "1 / (2 π R C)", "Hz"),
            Case("the same: phase there", rc["phase"], -45.0, 0.002, "-45° at the corner", "deg"),
            Case("the same in time: 10 to 90 % rise", step["rise"], math.log(9) * 1e-4, 0.005, "R C ln 9", "s"),
            Case("the same: time to 63.2 %", step["tau"], 1e-4, 0.005, "R C", "s"),
            Case("Series RLC: resonance", rlc["f"], f0, 0.002, "1 / (2 π √(L C))", "Hz"), Case("the same: bandwidth", rlc["bw"], R / (2 * pi * L), 0.005, "R / (2 π L)", "Hz"),
            Case("the same: quality factor", rlc["q"], q, 0.005, "√(L/C) / R", ""),
            Case("Full-wave rectifier, 4700 µF, 100 ohm: ripple", rect["ripple"], Vp * (1 - math.cos(th)), 0.02, "exponential discharge from the crest to where the next half wave meets it (Sedra & Smith, rectifier circuits)", "V"),
            Case("the same: ripple frequency", rect["freq"], 2 * f, 0.005, "twice the mains", "Hz"),
            Case("Common emitter stage: gain", ce["gain"], want_gain, 0.01, "gm (RC || ro), gm = IC / (kT/q)", ""),
            Case("Step-down converter: output voltage", buck["v"], Vo, 0.01, "D Vin", "V"), Case("the same: ripple of the coil current", buck["di"], di, 0.01, "Vout (1 - D) / (f L)", "A"),
            Case("the same: output ripple", buck["dv"], di / (8 * fs * Cb), 0.05, "ΔI / (8 f C)", "V"),
            Case("the same: efficiency with switches of 1 mohm", buck["eff"], 100 / (1 + 1e-3 / Rb), 0.01, "1 / (1 + Ron / R)", "%"),
            Case("Non-inverting amplifier x10: gain", opamp["g"], 20.0, 0.002, "1 + R2 / R1", "dB"), Case("the same: bandwidth", opamp["f"], 1e5, 0.05, "GBW / gain", "Hz"),
            Case("Red LED on 5 V through 150 ohm: current", led["op"]["i(D1)"], 0.02, 0.03, "(5 V - 2.0 V) / 150 ohm", "A"),
            Case("AO3400A at 4.5 V and 5 A: on-resistance", fet["op"]["v(d)"] / 5.0, 0.019, 0.08, "AO3400A datasheet, typical 19 mohm", "ohm")]


def _version() -> str:
    v = first_version(["ngspice", "--version"], r"ngspice-(\d+(?:\.\d+)*)")
    return f"{v}, models {hashlib.sha256(LIB.read_bytes()).hexdigest()[:6]}" if v else ""      # the models are part of the answer


TOOL = Tool(id="circuit", title="Electronic circuits", field="electrical", call=circuit, engine="ngspice", licence="BSD-3-Clause", url="https://ngspice.sourceforge.io", version=_version,
            install="apt install ngspice", fast=True, cases=cases,
            example='''r = d.tools.circuit("""V1 in 0 12
M1 led g 0 AO3400A
Vg g 0 PULSE(0 5 0 20n 20n 500u 1m)
R1 in a 27
D1 a led LED_WHITE_1W
R2 g 0 10k""", tran=3e-3, settle=1e-3, measure={"led_a": "avg i(D1)", "peak_a": "max i(D1)", "fet_w": "avg p(M1)"}, ratings={"R1": {"w": 3}})
d.check("led.current", "Peak current of the LED", r.peak_a, at_most=0.35, unit="A", domain="electrical", how="ngspice")
c = r.curves["tran"]
d.chart("led", "LED current", c["x"], {"LED": c["i(D1)"]}, x_unit="s", y_unit="A")''',
            limits="Models are typical parts at one temperature: no self-heating, no tolerance, no wiring inductance unless you draw it as coils. Datasheet limits decide, not the model. "
                   "An operating point or a frequency response takes about 10 ms; a long switching run takes seconds, so keep it after `if d.quick: return`.")
