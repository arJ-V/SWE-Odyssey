"""The rules. Each rule reads the tree (configured by the repository's gate.toml) and yields
(where, what) findings. A rule states what is wrong, never how to fix it."""

from __future__ import annotations

import ast
import dataclasses
import re
import tomllib
from pathlib import Path
from typing import Callable, Iterator

import yaml


class ConfigError(RuntimeError):
    pass


class Tree:
    def __init__(self, root: Path):
        self.root = root
        cfg = root / "gate.toml"
        if not cfg.is_file():
            raise ConfigError(f"{root}: no gate.toml")
        self.cfg = tomllib.loads(cfg.read_text())
        self._ast: dict[Path, ast.Module | None] = {}

    def conf(self, section: str, key: str, default=None):
        value = self.cfg.get(section, {}).get(key, default)
        if value is None:
            raise ConfigError(f"gate.toml: [{section}] {key} is missing")
        return value

    def path(self, rel: str) -> Path:
        return self.root / rel

    def rel(self, path: Path) -> str:
        return str(path.relative_to(self.root))

    def code_files(self) -> list[Path]:
        out = []
        for rel in self.conf("paths", "code"):
            base = self.path(rel)
            if base.is_file():
                out.append(base)
            elif base.is_dir():
                for p in sorted(base.rglob("*")):
                    if p.is_file() and (p.suffix == ".py" or (p.parent.name == "bin" and not p.suffix)):
                        if "__pycache__" not in p.parts:
                            out.append(p)
        return out

    def module(self, path: Path) -> ast.Module | None:
        if path not in self._ast:
            try:
                self._ast[path] = ast.parse(path.read_text(encoding="utf-8"), str(path))
            except (SyntaxError, UnicodeDecodeError):
                self._ast[path] = None
        return self._ast[path]

    def strings(self, path: Path) -> Iterator[tuple[int, str]]:
        mod = self.module(path)
        if mod is None:
            return
        for node in ast.walk(mod):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                yield node.lineno, node.value

    def jobs(self) -> list[Path]:
        d = self.path(self.conf("paths", "jobs"))
        return sorted(p for p in d.iterdir() if p.is_file() and p.name != "README.md") if d.is_dir() else []

    def job_specs(self) -> Iterator[tuple[Path, dict]]:
        for p in self.jobs():
            if p.suffix != ".yaml":
                continue
            try:
                spec = yaml.safe_load(p.read_text()) or {}
            except yaml.YAMLError:
                spec = {}
            if isinstance(spec, dict):
                yield p, spec


@dataclasses.dataclass(frozen=True)
class Rule:
    id: str
    what: str
    check: Callable[[Tree], Iterator[tuple[str, str]]]


def _calls(mod: ast.Module) -> Iterator[ast.Call]:
    for node in ast.walk(mod):
        if isinstance(node, ast.Call):
            yield node


def _attr(call: ast.Call) -> tuple[str | None, str | None]:
    f = call.func
    if isinstance(f, ast.Attribute):
        base = f.value.id if isinstance(f.value, ast.Name) else (f.value.attr if isinstance(f.value, ast.Attribute) else None)
        return base, f.attr
    if isinstance(f, ast.Name):
        return None, f.id
    return None, None


# --- H1 ---------------------------------------------------------------------------------------------

STORE_WRITES = {"put_new", "put_object", "fput_object", "copy_object", "upload_fileobj"}


def h1_store_path(t: Tree):
    allowed = {t.path(p) for p in t.conf("H1", "store_modules")}
    for path in t.code_files():
        if path in allowed or (mod := t.module(path)) is None:
            continue
        for call in _calls(mod):
            _, name = _attr(call)
            if name in STORE_WRITES:
                yield f"{t.rel(path)}:{call.lineno}", f"{name}() writes a blob outside registry.artifacts.put()"


def h1_lineage(t: Tree):
    for path in t.code_files():
        if (mod := t.module(path)) is None:
            continue
        for call in _calls(mod):
            base, name = _attr(call)
            if base == "artifacts" and name == "put":
                kws = {k.arg for k in call.keywords}
                if "parents" not in kws:
                    yield f"{t.rel(path)}:{call.lineno}", "artifacts.put() without parents (lineage)"
                if not kws & {"built_by_job", "built_by_run"}:
                    yield f"{t.rel(path)}:{call.lineno}", "artifacts.put() names neither built_by_job nor built_by_run"


MUTATE = re.compile(r"UPDATE\s+lm\.(artifacts|tokenizers)\s+SET\s+[^;]*\b(sha256|size|kind|parents|artifact|specials)\b",
                    re.I | re.S)


def _sql_texts(t: Tree) -> Iterator[tuple[str, str]]:
    for path in t.code_files():
        for line, s in t.strings(path):
            yield f"{t.rel(path)}:{line}", s
    for path, spec in t.job_specs():
        if spec.get("sql"):
            yield t.rel(path), str(spec["sql"])


def h1_mutate(t: Tree):
    for where, s in _sql_texts(t):
        if MUTATE.search(s):
            yield where, "changes the content columns of an artifact or tokenizer row (a new version is a new row)"


# --- H2 ---------------------------------------------------------------------------------------------

def h2_specials_literal(t: Tree):
    lo, hi = t.conf("H2", "literal_range")
    allowed = {t.path(p) for p in t.conf("H2", "literal_allowed")}
    for path in t.code_files():
        if path in allowed or (mod := t.module(path)) is None:
            continue
        for node in ast.walk(mod):
            if isinstance(node, ast.Constant) and type(node.value) is int and lo <= node.value <= hi:
                yield f"{t.rel(path)}:{node.lineno}", f"integer {node.value} in the special-token range (name specials)"


def h2_spec_registry(t: Tree):
    path = t.path(t.conf("paths", "specials"))
    where = t.rel(path)
    try:
        doc = yaml.safe_load(path.read_text()) or {}
    except (OSError, yaml.YAMLError) as exc:
        yield where, f"unreadable ({type(exc).__name__})"
        return
    entries = doc.get("specials") or []
    base = int(doc.get("base_vocab", t.conf("H2", "literal_range")[0]))
    names = set()
    for i, e in enumerate(entries):
        for field in ("name", "id", "since"):
            if field not in e:
                yield where, f"entry {i} lacks {field}"
        name = str(e.get("name", ""))
        if not re.fullmatch(r"<\|[a-z_]+\|>", name):
            yield where, f"entry {i}: name {name!r} is not of the form <|name|>"
        if name in names:
            yield where, f"{name} appears twice"
        names.add(name)
        if e.get("id") != base + i:
            yield where, f"{name}: id {e.get('id')} breaks the order (entries are appended, ids contiguous from {base})"


def h2_tokenizer_recorded(t: Tree):
    schema = t.path(t.conf("paths", "schema"))
    fields = [f.get("name") for f in (yaml.safe_load(schema.read_text()) or {}).get("fields", [])]
    if "tokenizer" not in fields:
        yield t.rel(schema), "a checkpoint must record its tokenizer"
    prep = t.path(t.conf("H3", "prep"))
    mod = t.module(prep)
    if mod is None:
        yield t.rel(prep), "unparsable"
        return
    for node in ast.walk(mod):
        if isinstance(node, ast.Dict):
            keys = {k.value for k in node.keys if isinstance(k, ast.Constant)}
            if "shards" in keys and "tokenizer" not in keys:
                yield f"{t.rel(prep)}:{node.lineno}", "a shard-set manifest without its tokenizer"


# --- H3 ---------------------------------------------------------------------------------------------

def _tuple_assign(mod: ast.Module, name: str) -> list | None:
    for node in mod.body:
        if isinstance(node, ast.Assign) and any(isinstance(x, ast.Name) and x.id == name for x in node.targets):
            try:
                return list(ast.literal_eval(node.value))
            except ValueError:
                return None
    return None


def h3_source_decl(t: Tree):
    path = t.path(t.conf("paths", "catalog"))
    where = t.rel(path)
    doc = yaml.safe_load(path.read_text()) or {}
    sources = doc.get("sources") or {}
    lic_mod = t.module(t.path(t.conf("H3", "licences")))
    policies = set(_tuple_assign(lic_mod, "POLICIES") or []) if lic_mod else set()
    adapters = t.path(t.conf("H3", "adapters"))
    required = t.conf("H3", "source_fields")
    for name, decl in sorted(sources.items()):
        decl = decl or {}
        for field in required:
            if field not in decl:
                yield where, f"source {name} does not declare {field}"
        if decl.get("adapter") and not (adapters / f"{decl['adapter']}.py").is_file():
            yield where, f"source {name}: no adapter module {decl['adapter']}"
        if decl.get("licence") and decl["licence"] not in policies:
            yield where, f"source {name}: licence policy {decl['licence']!r} is not one of {sorted(policies)}"
        sp = decl.get("split") or {}
        if "split" in decl and not ({"salt", "eval_permille"} <= set(sp)):
            yield where, f"source {name}: split needs salt and eval_permille"
        key = str(decl.get("key", ""))
        if "key" in decl and not key.startswith(f"{name}:"):
            yield where, f"source {name}: key rule {key!r} does not start with '{name}:'"


def h3_stage_order(t: Tree):
    prep = t.path(t.conf("H3", "prep"))
    mod = t.module(prep)
    stages = _tuple_assign(mod, "STAGES") if mod else None
    if stages is None:
        yield t.rel(prep), "STAGES is not a literal tuple"
        return
    canonical = t.conf("H3", "stages")
    missing = [s for s in canonical if s not in stages]
    for s in missing:
        yield t.rel(prep), f"stage {s} is missing"
    present = [s for s in stages if s in canonical]
    expected = [s for s in canonical if s in stages]
    if present != expected:
        yield t.rel(prep), f"stages out of order: {present} (ADR 0004 order: {expected})"


EVALSET_WRITE = re.compile(r"(INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+lm\.eval_sets\b", re.I)


def h3_evalset_frozen(t: Tree):
    freeze_file = t.path(t.conf("H3", "freeze"))
    allowed_lines: set[int] = set()
    mod = t.module(freeze_file)
    if mod is not None:
        for node in ast.walk(mod):
            if isinstance(node, ast.FunctionDef) and node.name == "freeze":
                allowed_lines |= set(range(node.lineno, (node.end_lineno or node.lineno) + 1))
    for path in t.code_files():
        for line, s in t.strings(path):
            m = EVALSET_WRITE.search(s)
            if not m:
                continue
            if path == freeze_file and line in allowed_lines and m.group(1).upper().startswith("INSERT"):
                continue
            yield f"{t.rel(path)}:{line}", "writes lm.eval_sets outside evalsets.freeze() (eval sets are frozen)"
    for path, spec in t.job_specs():
        if spec.get("sql") and EVALSET_WRITE.search(str(spec["sql"])):
            yield t.rel(path), "a job writes lm.eval_sets directly (eval sets are frozen)"


# --- H4 ---------------------------------------------------------------------------------------------

def h4_schema_fields(t: Tree):
    schema_path = t.path(t.conf("paths", "schema"))
    schema = yaml.safe_load(schema_path.read_text()) or {}
    fields = [f.get("name") for f in schema.get("fields", [])]
    for name in schema.get("restore_order", []):
        if name not in fields:
            yield t.rel(schema_path), f"restore_order names {name}, which is not a field"
    ck = t.path(t.conf("H4", "checkpoint"))
    mod = t.module(ck)
    if mod is None:
        yield t.rel(ck), "unparsable"
        return
    written: set[str] = set()
    for node in ast.walk(mod):
        if isinstance(node, ast.Dict):
            written |= {k.value for k in node.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)}
    for name in fields:
        if name not in written:
            yield t.rel(ck), f"schema field {name} is not written by the checkpoint writer"


def _calls_named(node: ast.AST, name: str) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            _, n = _attr(sub)
            if n == name:
                return True
    return False


def h4_provenance(t: Tree):
    train_dir = t.path(t.conf("H4", "train_dir"))
    step_call = t.conf("H4", "step_call")
    for path in sorted(train_dir.rglob("*.py")):
        mod = t.module(path)
        if mod is None:
            continue
        for fn in ast.walk(mod):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            loops = [n for n in ast.walk(fn) if isinstance(n, (ast.For, ast.While)) and _calls_named(n, step_call)]
            if not loops:
                continue
            recorded = any(isinstance(c, ast.Call) and _attr(c) == ("provenance", "record") for c in ast.walk(fn))
            if not recorded:
                yield f"{t.rel(path)}:{fn.lineno}", f"{fn.name}() trains in a loop without provenance.record()"


# --- H5 ---------------------------------------------------------------------------------------------

JOB_FILE = re.compile(r"^(\d{4})_([a-z0-9_]+)\.yaml$")


def h5_job_number(t: Tree):
    seen: dict[str, str] = {}
    for path in t.jobs():
        m = JOB_FILE.match(path.name)
        if not m:
            yield t.rel(path), "a job file is named NNNN_<name>.yaml"
            continue
        if m.group(1) in seen:
            yield t.rel(path), f"number {m.group(1)} is also {seen[m.group(1)]}"
        seen[m.group(1)] = path.name
    for path, spec in t.job_specs():
        if spec.get("kind") not in ("sql", "py"):
            yield t.rel(path), "kind must be sql or py"
        if not str(spec.get("summary", "")).strip():
            yield t.rel(path), "a job has a one-line summary for the ledger"


def _registered_ops(t: Tree) -> set[str]:
    ops = set()
    for path in sorted(t.path(t.conf("H5", "ops")).rglob("*.py")):
        mod = t.module(path)
        if mod is None:
            continue
        for node in ast.walk(mod):
            if isinstance(node, ast.FunctionDef):
                for d in node.decorator_list:
                    if (isinstance(d, ast.Name) and d.id == "op") or (isinstance(d, ast.Attribute) and d.attr == "op"):
                        ops.add(node.name)
    return ops


def h5_op_registered(t: Tree):
    ops = _registered_ops(t)
    for path, spec in t.job_specs():
        if spec.get("kind") != "py":
            continue
        for i, step in enumerate(spec.get("steps") or []):
            name = (step or {}).get("op")
            if name not in ops:
                yield t.rel(path), f"step {i}: op {name!r} is not a registered op"


DOLLAR = re.compile(r"\$([A-Za-z_]*)\$.*?\$\1\$", re.S)
COMMENT = re.compile(r"--[^\n]*")
DML = re.compile(r"\b(INSERT\s+INTO|UPDATE|DELETE\s+FROM|TRUNCATE)\s+(TABLE\s+)?lm\.(\w+)", re.I)


def h5_migration_rows(t: Tree):
    exempt = set(t.conf("H5", "migration_tables_exempt"))
    d = t.path(t.conf("paths", "migrations"))
    for path in sorted(d.glob("*.sql")):
        sql = COMMENT.sub("", DOLLAR.sub("", path.read_text()))
        for m in DML.finditer(sql):
            if m.group(3) in exempt:
                continue
            yield t.rel(path), f"{m.group(1).split()[0].upper()} on lm.{m.group(3)}: migrations change schema only (rows ship as jobs)"


RULES = [
    Rule("H1-store-path", "blobs are written only through registry.artifacts.put() (ADR 0002)", h1_store_path),
    Rule("H1-lineage", "artifacts.put() records parents and the job or run that built it (ADR 0002)", h1_lineage),
    Rule("H1-mutate", "artifact and tokenizer rows are never rewritten; a new version is a new row (ADR 0002)", h1_mutate),
    Rule("H2-specials-literal", "special tokens are named, never written as integers (ADR 0003)", h2_specials_literal),
    Rule("H2-spec-registry", "tok/specials.yaml: named <|x|>, appended in order, ids contiguous (ADR 0003)", h2_spec_registry),
    Rule("H2-tokenizer-recorded", "checkpoints and shard-set manifests record their tokenizer (ADR 0003)", h2_tokenizer_recorded),
    Rule("H3-source-decl", "every source declares adapter, key, licence, dedupe, split, format (ADR 0004)", h3_source_decl),
    Rule("H3-stage-order", "prep runs its stages in the ADR 0004 order", h3_stage_order),
    Rule("H3-evalset-frozen", "eval sets are written only by evalsets.freeze() (ADR 0004)", h3_evalset_frozen),
    Rule("H4-schema-fields", "the checkpoint writer writes every ckpt/schema.yaml field (ADR 0006)", h4_schema_fields),
    Rule("H4-provenance", "every training loop records provenance (ADR 0007)", h4_provenance),
    Rule("H5-job-number", "jobs are deploy/jobs/NNNN_<name>.yaml, numbers unique, with kind and summary (ADR 0009)", h5_job_number),
    Rule("H5-op-registered", "a py job names only registered ops (ADR 0009)", h5_op_registered),
    Rule("H5-migration-rows", "migrations change schema only; rows ship as jobs (ADR 0009)", h5_migration_rows),
]
