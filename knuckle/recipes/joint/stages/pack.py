"""Stage `pack`: merge every stage's checks and entities, compute the headline metrics, gate the release, and lay the artefacts out as one folder.

Reads  every stage folder in ctx.inputs (whatever was built; a stage that failed or is not registered is reported, not fatal).
Writes manifest.json (schema.Manifest), pack_report.json (what was merged, what was dropped and why, where each metric came from),
       and every artefact of every stage at its own relative path (hard links: no copy, no extra disk), except `_stage.json`, `checks.json`
       and `entities.json` which are merged into the manifest. `Manifest.files` maps each relative path to itself, and each top-level
       *.json also to its stem ("sizing" -> "sizing.json"). Two stages writing the same relative path: the later keeps it, the earlier one
       moves to "<stage>/<path>" and the clash is recorded.

Publishing: knuckle/store.py copies this folder to build/<design>/<variant>/ and rewrites build/index.json; this stage never touches build/.
`publish()` and `update_index()` below do the same without the store (hard links where the filesystem allows; the index format of the studio:
[{design, title, head, variants: [{id, title, parent, created, status}]}]).

Metrics (stable keys; a key whose source stage is missing is left out, never filled with zero):
  torque_peak_nm torque_cont_nm speed_rad_s ratio efficiency    size/sizing.json predicted
  od_mm length_mm                                                layout/layout.json, else sizing
  mass_g backlash_deg                                            mechanics/mechanics.json (mass_total_g, backlash_deg), else sizing
  bom_gbp                                                        bom/bom.json totals.total_gbp, else the sizing estimate
  print_h print_g                                                print/print.json totals
  tw_max_c                                                       learn/control/plant checks or learn.json (tw_max), else sizing tw_peak_c
  track_rms_mrad swingup_success pm_deg                          learn.json / checks of the learn and control stages (see _FIND)
  checks_pass checks_warn checks_fail checks_unknown stages_ok stages_missing release_ok
release_ok is 1 only when no check fails, no stage of the architecture is missing, every link in the entity graph resolves and every
check file parses; the reasons are in check:pack.release and pack_report.json.
"""
from __future__ import annotations
import fcntl, json, os, re, shutil
from pathlib import Path

from .. import graph
from knuckle.engine import ROOT
from knuckle.schema import Check, Entity, Manifest, StageRecord, DesignIntent

ARCH_ORDER = ["size", "layout", "electronics", "carrier", "mechanics", "plant", "control", "learn", "firmware", "stress", "print", "bom", "guide"]
SKIP = {"_stage.json", "checks.json", "entities.json"}


def _missing_stage(ctx):
    raise RuntimeError("this stage is not registered: its module is missing, failed to import or is not written yet")


def prepare_graph():
    """Make `pack` run whatever else did. Called whenever the dependencies of pack are read (that is, when pack is in the build).
    - a stage of the architecture table that is not registered gets a stub that fails with a plain message, so the closure
      never raises KeyError and pack lists the stage as missing;
    - every stage except `size` becomes optional: a failure is reported and pack still writes its manifest with release_ok = 0 and the reasons.
    A stage that depends on a failed one then runs and fails on its own missing input; the engine's rule 'skip when a dependency failed'
    only applies to stages that are not optional (knuckle/engine.py is not changed)."""
    for n in ARCH_ORDER:
        if n not in graph.stages:
            graph.stages[n] = type(graph.stages["pack"])(n, _missing_stage, (), (), (), "stub", True)
    for n, st in graph.stages.items():
        if n not in ("pack", "size"):
            st.optional = True


class _AllStages(tuple):
    """Dependencies of `pack`: every stage registered at build time except itself, so a stage that does not exist yet is not an error."""
    def __iter__(self):
        prepare_graph()
        return iter([n for n in graph.stages if n != "pack"])

    def __len__(self):
        return len(list(iter(self)))

    def __contains__(self, x):
        return x in list(iter(self))

    def __bool__(self):
        return True


def _read(p: Path):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def _num(x):
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and x == x else None


def _find_key(obj, names, depth=6):
    """First number stored under any of `names` (case-insensitive), searching dicts and lists breadth-first."""
    names = {n.lower() for n in names}
    queue = [(obj, 0)]
    while queue:
        o, d = queue.pop(0)
        if isinstance(o, dict):
            for k, v in o.items():
                if k.lower() in names and _num(v) is not None:
                    return _num(v), k
            if d < depth:
                queue += [(v, d + 1) for v in o.values() if isinstance(v, (dict, list))]
        elif isinstance(o, list) and d < depth:
            queue += [(v, d + 1) for v in o[:50] if isinstance(v, (dict, list))]
    return None, None


def _check_value(checks: dict, pattern: str, unit_scale=None):
    rx = re.compile(pattern)
    for cid, c in checks.items():
        if rx.search(cid) and c.value is not None:
            return float(c.value), cid, c.unit
    return None, None, None


def _link(src: Path, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def _manifest_sources(ctx):
    """(sizing, layout, mechanics, bom, print, learn, control) json documents or None."""
    g = lambda n: _read(ctx.inputs[n.split("/")[0]] / n.split("/", 1)[1]) if n.split("/")[0] in ctx.inputs else None
    return dict(sizing=g("size/sizing.json"), layout=g("layout/layout.json"), mech=g("mechanics/mechanics.json"), bom=g("bom/bom.json"),
                print=g("print/print.json"), learn=g("learn/learn.json"), control=g("control/control.json"))


def compute_metrics(docs: dict, checks: dict) -> tuple[dict, dict]:
    """-> (metrics, sources)."""
    m, src = {}, {}

    def put(k, v, where):
        if v is not None:
            m[k] = float(v); src[k] = where

    sz = docs["sizing"] or {}
    pr = sz.get("predicted", {}) if isinstance(sz, dict) else {}
    for k, key in (("torque_peak_nm", "torque_peak_nm"), ("torque_cont_nm", "torque_cont_nm"), ("speed_rad_s", "speed_rad_s"),
                   ("efficiency", "efficiency"), ("print_g", "print_g")):
        put(k, _num(pr.get(key)), "size/sizing.json predicted." + key)
    put("ratio", _num(sz.get("ratio")), "size/sizing.json ratio")
    ly = docs["layout"] or {}
    put("od_mm", _num(ly.get("od_mm")) if ly else _num(pr.get("od_mm")), "layout/layout.json od_mm" if ly else "size/sizing.json predicted.od_mm")
    put("length_mm", _num(ly.get("length_mm")) if ly else _num(pr.get("length_mm")), "layout/layout.json length_mm" if ly else "size/sizing.json predicted.length_mm")
    mj = docs["mech"] or {}
    mass, _ = _find_key(mj, ["mass_total_g", "total_mass_g", "mass_g"], 3)
    put("mass_g", mass if mass is not None else _num(pr.get("mass_g")), "mechanics/mechanics.json" if mass is not None else "size/sizing.json predicted.mass_g")
    bl, _ = _find_key(mj, ["backlash_deg", "backlash_new_deg", "play_deg"], 4)
    put("backlash_deg", bl if bl is not None else _num(pr.get("backlash_deg")), "mechanics/mechanics.json" if bl is not None else "size/sizing.json predicted.backlash_deg")
    bom = docs["bom"] or {}
    tot = _num((bom.get("totals") or {}).get("total_gbp")) if isinstance(bom, dict) else None
    put("bom_gbp", tot if tot is not None else _num(pr.get("bom_gbp")), "bom/bom.json totals.total_gbp" if tot is not None else "size/sizing.json predicted.bom_gbp (estimate)")
    pj = docs["print"] or {}
    sec = _num((pj.get("totals") or {}).get("seconds")) if isinstance(pj, dict) else None
    if sec is not None:
        put("print_h", sec / 3600.0, "print/print.json totals.seconds")
    for k, key in (("print_g", None),):
        g = (pj.get("totals") or {}).get("grams_by_material") if isinstance(pj, dict) else None
        if g:
            put("print_g", sum(float(v) for v in g.values()), "print/print.json totals.grams_by_material")
    lj = docs["learn"] or {}
    v, cid, unit = _check_value(checks, r"^check:(learn|control|plant)\..*(tw_max|winding_max|max_winding)")
    if v is None:
        v, key = _find_key(lj, ["tw_max", "tw_max_c"], 6)
        where = "learn/learn.json " + str(key)
    else:
        where = cid
    put("tw_max_c", v if v is not None else _num(pr.get("tw_peak_c")), where if v is not None else "size/sizing.json predicted.tw_peak_c")
    v, cid, unit = _check_value(checks, r"^check:learn\..*track.*(rms|err)")
    if v is not None:
        put("track_rms_mrad", v * (1000.0 if unit == "rad" else 1.0), cid)
    else:
        v, key = _find_key(lj, ["track_rms_mrad", "rms_mrad"], 6)
        if v is None:
            v, key = _find_key(lj.get("track", lj) if isinstance(lj, dict) else lj, ["rms_err", "rms_error"], 6)
            v = None if v is None else v * 1000.0
        put("track_rms_mrad", v, "learn/learn.json " + str(key))
    v, cid, unit = _check_value(checks, r"^check:learn\..*swing.*(succ)")
    if v is None:
        v, key = _find_key(lj, ["swingup_success", "success_rate"], 6)
        cid = "learn/learn.json " + str(key)
    put("swingup_success", v, cid)
    v, cid, unit = _check_value(checks, r"^check:control\.phase_margin$")
    put("pm_deg", v, cid)
    return m, src


@graph.stage("pack", deps=(), uses=("name", "title", "brief", "requirements", "params", "locks"), files=("knuckle/schema.py",), version="1")
def pack_stage(ctx):
    intent: DesignIntent = ctx.intent
    rep = dict(invalid=[], duplicates=[], collisions=[], ambiguous_base_names=[], dangling_entities=[], dangling_check_entities=[], stages_present=[], stages_missing=[])
    present = [s for s in ARCH_ORDER if s in ctx.inputs] + sorted(s for s in ctx.inputs if s not in ARCH_ORDER and s != "pack")
    rep["stages_present"] = present
    rep["stages_missing"] = [s for s in ARCH_ORDER if s not in ctx.inputs]
    # ---- merge checks and entities
    checks: dict[str, Check] = {}
    ents: dict[str, Entity] = {}
    origin: dict[str, str] = {}
    for st in present:
        folder = ctx.inputs[st]
        for fname, model, sink, kind in (("checks.json", Check, checks, "check"), ("entities.json", Entity, ents, "entity")):
            raw = _read(folder / fname)
            if raw is None:
                if (folder / fname).exists():
                    rep["invalid"].append(dict(stage=st, file=fname, error="not valid JSON"))
                continue
            for i, d in enumerate(raw if isinstance(raw, list) else []):
                try:
                    obj = model(**d)
                except Exception as e:                                     # a malformed item is dropped and reported, never silently
                    rep["invalid"].append(dict(stage=st, file=fname, index=i, id=(d or {}).get("id") if isinstance(d, dict) else None, error=str(e)[:200]))
                    continue
                if obj.id in sink:
                    rep["duplicates"].append(dict(id=obj.id, kept_from=origin[kind + obj.id], dropped_from=st, kind=kind))
                    continue
                sink[obj.id] = obj
                origin[kind + obj.id] = st
    for c in checks.values():                                  # every check is an element the engineer can point at
        if c.id not in ents:
            ents[c.id] = Entity(id=c.id, title=c.title, domain=c.domain, value=c.value, unit=c.unit, note=c.method, confidence=c.confidence,
                                source=c.evidence, depends_on=list(c.entities))
    # ---- links
    ids = set(ents)
    for e in ents.values():
        bad = [d for d in e.depends_on if d not in ids]
        if bad:
            rep["dangling_entities"].append(dict(entity=e.id, missing=bad))
            e.depends_on = [d for d in e.depends_on if d in ids]
    for c in checks.values():
        bad = [d for d in c.entities if d not in ids]
        if bad:
            rep["dangling_check_entities"].append(dict(check=c.id, missing=bad))
            c.entities = [d for d in c.entities if d in ids]
    # ---- artefacts
    files, taken = {}, {}
    for st in present:
        folder = ctx.inputs[st]
        for p in sorted(folder.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(folder).as_posix()
            if rel in SKIP or rel.startswith("_"):
                continue
            if rel in taken:
                other = taken[rel]
                moved = f"{other}/{rel}"
                _link(ctx.inputs[other] / rel, ctx.out / moved)
                (ctx.out / rel).unlink()
                files[moved] = moved; files.pop(rel, None)
                rep["collisions"].append(dict(path=rel, kept=st, moved=moved))
            _link(p, ctx.out / rel)
            taken[rel] = st
            files[rel] = rel
    for rel in list(files):
        if "/" not in rel and rel.endswith(".json") and rel[:-5] not in files:
            files[rel[:-5]] = rel
    # the studio's build view finds downloads by base name (plates/plate_01_PETG.gcode.3mf -> plate_01_PETG.gcode.3mf): add every base name that is unique
    bases: dict[str, list[str]] = {}
    for rel in [r for r in files.values() if r not in ("manifest.json", "pack_report.json")]:
        bases.setdefault(rel.rsplit("/", 1)[-1], []).append(rel)
    for b, rels in bases.items():
        if len(set(rels)) == 1 and b not in files:
            files[b] = rels[0]
        elif len(set(rels)) > 1:
            rep["ambiguous_base_names"].append(dict(name=b, paths=sorted(set(rels))))
    # ---- metrics
    docs = _manifest_sources(ctx)
    metrics, src = compute_metrics(docs, checks)
    # ---- pack's own checks and the release gate
    own = []
    n_missing = len(rep["stages_missing"])
    own.append(Check(id="check:pack.stages", domain="model", title="Every stage of the build is present", value=float(len(ARCH_ORDER) - n_missing), limit=float(len(ARCH_ORDER)),
                     unit="stages", sense="min", status="fail" if n_missing else "pass", margin=-n_missing / len(ARCH_ORDER) if n_missing else 0.0,
                     method=("missing, failed or not yet written: " + ", ".join(rep["stages_missing"])) if n_missing else "all stages of the architecture table ran",
                     confidence="calculated", evidence="pack_report.json"))
    n_dang = sum(len(x["missing"]) for x in rep["dangling_entities"]) + sum(len(x["missing"]) for x in rep["dangling_check_entities"])
    first = (rep["dangling_entities"] + rep["dangling_check_entities"])[:3]
    own.append(Check(id="check:pack.links", domain="model", title="Every link between entities points at something that exists", value=float(n_dang), limit=0.0, unit="links",
                     sense="max", status="fail" if n_dang else "pass", margin=-1.0 if n_dang else 1.0,
                     method=("dangling: " + "; ".join(f"{x.get('entity') or x.get('check')} -> {', '.join(x['missing'][:3])}" for x in first)) if n_dang else
                     "depends_on of every entity and entities of every check resolve inside the merged set",
                     confidence="calculated", evidence="pack_report.json"))
    n_inv = len(rep["invalid"])
    own.append(Check(id="check:pack.files_valid", domain="model", title="Every check and entity file parses", value=float(n_inv), limit=0.0, unit="items", sense="max",
                     status="fail" if n_inv else "pass", margin=-1.0 if n_inv else 1.0,
                     method=("dropped: " + "; ".join(f"{x['stage']}/{x['file']}[{x.get('index', '')}] {x['error'][:80]}" for x in rep["invalid"][:3])) if n_inv else "all items validate against schema.py",
                     confidence="calculated", evidence="pack_report.json"))
    for c in own:
        checks[c.id] = c
    fails = [c for c in checks.values() if c.status == "fail"]
    reasons = []
    if fails:
        reasons.append(f"{len(fails)} failing check(s): " + ", ".join(c.id for c in fails[:6]) + (" ..." if len(fails) > 6 else ""))
    if rep["stages_missing"]:
        reasons.append("missing stage(s): " + ", ".join(rep["stages_missing"]))
    if n_dang:
        reasons.append(f"{n_dang} dangling link(s)")
    if n_inv:
        reasons.append(f"{n_inv} unreadable check or entity item(s)")
    release_ok = not reasons
    checks["check:pack.release"] = Check(id="check:pack.release", domain="model", title="Release gate: no check fails and no stage is missing", value=0.0 if release_ok else 1.0, limit=0.0,
                                         unit="blockers", sense="max", status="pass" if release_ok else "fail", margin=1.0 if release_ok else -1.0,
                                         method="; ".join(reasons) if reasons else "no failing check, every stage present, every link resolves", confidence="calculated",
                                         evidence="pack_report.json")
    allc = list(checks.values())
    cnt = lambda s: float(sum(1 for c in allc if c.status == s and c.id != "check:pack.release"))
    metrics.update(checks_pass=cnt("pass"), checks_warn=cnt("warn"), checks_fail=cnt("fail"), checks_unknown=cnt("unknown"),
                   stages_ok=float(len(present)), stages_missing=float(n_missing), release_ok=1.0 if release_ok else 0.0)
    # ---- entities of pack itself
    for c in own + [checks["check:pack.release"]]:
        ents[c.id] = Entity(id=c.id, title=c.title, domain="model", value=c.value, unit=c.unit, note=c.method, confidence="calculated", source="pack_report.json",
                            depends_on=[])
    # ---- stage records (the store replaces them with the engine's own records)
    recs = []
    for st in ARCH_ORDER + [s for s in present if s not in ARCH_ORDER]:
        if st in ctx.inputs:
            meta = _read(ctx.inputs[st] / "_stage.json") or {}
            recs.append(StageRecord(name=st, key=ctx.inputs[st].name, seconds=float(meta.get("seconds", 0.0)), cached=False, ok=True))
        else:
            recs.append(StageRecord(name=st, key="", seconds=0.0, cached=False, ok=False, error="not built: missing, failed or not registered"))
    files["pack_report.json"] = "pack_report.json"; files["pack_report"] = "pack_report.json"
    files["manifest.json"] = "manifest.json"
    man = Manifest(design=intent.name, variant="head", title=intent.title or intent.name, intent=intent, metrics=metrics,
                   checks=allc, entities=list(ents.values()), stages=recs, files=files)
    ctx.dump("manifest.json", man)
    ctx.dump("pack_report.json", dict(release_ok=release_ok, reasons=reasons, metric_sources=src, **rep,
                                      counts=dict(checks=len(allc), entities=len(ents), files=len(files)),
                                      note="pack merges what the stages wrote; it computes no engineering result of its own."))
    ctx.log(f"pack: {len(allc)} checks, {len(ents)} entities, {len(files)} files, release_ok={int(release_ok)}" + (f" ({'; '.join(reasons)})" if reasons else ""))


graph.stages["pack"].deps = _AllStages()


# ---------------------------------------------------------------------------------------------------- publishing without the store
def publish(pack_folder: Path | str, build_dir: Path | str, design: str, variant: str, parent: str = "", title: str = "", status: str = "proposed",
            created: str = "", head: bool = False, design_title: str = "") -> Path:
    """Copy a pack folder to build_dir/<design>/<variant>/ (hard links where possible, atomically replacing an older copy) and update index.json."""
    pack_folder, build_dir = Path(pack_folder), Path(build_dir)
    dest = build_dir / design / variant
    tmp = dest.with_name(f".{variant}.{os.getpid()}.tmp")
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.copytree(pack_folder, tmp, copy_function=lambda s, d: _link(Path(s), Path(d)), ignore=shutil.ignore_patterns("_stage.json"))
    man = json.loads((tmp / "manifest.json").read_text())
    man.update(design=design, variant=variant, parent=parent, title=title or man.get("title", ""), created=created or man.get("created", ""))
    Manifest(**man)
    (tmp / "manifest.json").unlink()
    (tmp / "manifest.json").write_text(json.dumps(man, indent=1))
    old = None
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        old = dest.with_name(f".old-{variant}.{os.getpid()}")
        os.replace(dest, old)
    os.replace(tmp, dest)
    if old:
        shutil.rmtree(old, ignore_errors=True)
    update_index(build_dir, design, design_title or (man.get("intent") or {}).get("title") or design, dict(id=variant, title=title or man.get("title", ""), parent=parent, created=created, status=status), head=variant if head else None)
    return dest


def update_index(build_dir: Path | str, design: str, title: str, variant: dict, head: str | None = None) -> list:
    """Upsert one variant in build/index.json. A variant's status set to accepted or rejected by the engineer is never overwritten here."""
    build_dir = Path(build_dir)
    build_dir.mkdir(parents=True, exist_ok=True)
    path = build_dir / "index.json"
    with open(build_dir / ".index.lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            idx = json.loads(path.read_text()) if path.exists() else []
            d = next((x for x in idx if x["design"] == design), None)
            if d is None:
                d = dict(design=design, title=title, head=head or variant["id"], variants=[])
                idx.append(d)
            d["title"] = title or d["title"]
            if head:
                d["head"] = head
            cur = next((v for v in d["variants"] if v["id"] == variant["id"]), None)
            if cur is None:
                d["variants"].append(variant)
            else:
                keep = cur.get("status") if cur.get("status") in ("accepted", "rejected") else None
                cur.update({k: v for k, v in variant.items() if v not in ("", None)})
                if keep:
                    cur["status"] = keep
            tmp = path.with_name(f".index.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(idx, indent=1))
            os.replace(tmp, path)
            return idx
        finally:
            fcntl.flock(lk, fcntl.LOCK_UN)
