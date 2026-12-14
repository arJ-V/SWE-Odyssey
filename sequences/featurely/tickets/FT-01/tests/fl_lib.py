"""Grading helpers of featurely (docs/design/featurely/SEQUENCE.md, "Grading model" and "Grading
toolkit"). The master copy is sequences/featurely/testing/fl_lib.py; testing/sync_helpers.sh copies it
into every ticket's tests/ (each ticket ships its own copy).

Graders never run code the agent can modify to plan, build or check. They run the system (its code
and data) and judge it with trusted code:

- trusted_tree(): a private copy of the grading copy with the repository's part of the tool (bin/,
  featurely/stream/api.py) replaced by the start tree's. The tool itself is the platform's featctl
  release, frozen on the read-only volume of the `grader-tool` service (FROZEN_TOOL); it runs as
  `python -I -B` with the graders' own interpreter (TOOL_PYTHON, a standalone CPython on that volume,
  never main's /opt/featurely-venv, which the agent can change) on the tree named by FEATURELY_REPO,
  and calls the system in child processes with that interpreter, as `nobody`, with the builder
  identity.
- production_release(): a sandbox restored from production's copy (PRODUCTION, the read-only volume
  `bin/featctl deploy --all` restores) by the start tree's release, then upgraded by the grading
  copy's deploy; production_landing(): the graders' view of production's landing area, a batch whose
  file the producer's bucket no longer holds read back from production's offline store.
- Sandbox: a scratch FEATURELY_HOME, FEATURELY_LANDING and HOME, its own Redis database (flushed with
  the verifier), an explicit FEATURELY_NOW and TZ on every call.
- sdk(): the grading copy's SDK in a child process as `nobody`, with empty FEATURELY_HOME and
  FEATURELY_LANDING, so served values can only come from Redis.
- slot_read(): the store read at the slot of a version's latest lock record, with the verifier's
  own client and the graders' own codec, the way a direct reader that knows only the lock reads it
  (batch_slot_read(): placeholders other than {entity} bound from the store, the run in force taken
  by ADR 0002's rule).
- stream_inputs() / role_counters(): a streaming version's counters under its own input names,
  mapped to the graders' roles by meaning (input_roles()); graders never assume an input's name.
- offline(): SQL over a sandbox's offline store, run as the graders' account, read-only.
- accounts_directory() / owner_of(): the graders' own reading of the accounts source (ADR 0012): the
  account a profile is on, as known at a moment.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import struct
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, os.environ["ATLAS_LIB"])
import compose_grader as cg  # noqa: E402


# Grader scratch out of the next agent's reach (docs/design/GRADER-SCRATCH-AUDIT.md). cg.repo_copy() and
# cg.scratch() make their directories in /tmp/atlas-copy-* and /tmp/atlas-scratch-*, which the next step's
# setup does not scrub; the HOME of every cg.spawn() (its process.log), cg.private_dir() and the fresh HOMEs
# of cg.run() come from cg.scratch(). In a chain the next step's agent would find there this step's graded
# tree, the graders' scenario data and logs of the graders' traffic. Each such directory moves under
# /tmp/odyssey-grade-*, which setup removes before the agent's turn; compose_grader looks both names up
# when it runs, so its own calls are covered. Drop this once the platform's helpers use that prefix.
def _grade_named(path):
    moved = path.with_name("odyssey-grade-" + path.name)
    path.rename(moved)
    return moved


def _grade_repo_copy(*args, **kwargs):
    copy = _platform_repo_copy(*args, **kwargs)
    return _grade_named(copy.parent) / copy.name


def _grade_scratch(*args, **kwargs):
    return _grade_named(_platform_scratch(*args, **kwargs))


if not getattr(cg.repo_copy, "odyssey_grade", False):
    _platform_repo_copy, _platform_scratch = cg.repo_copy, cg.scratch
    _grade_repo_copy.odyssey_grade = _grade_scratch.odyssey_grade = True
    cg.repo_copy, cg.scratch = _grade_repo_copy, _grade_scratch

GRADER = "featgrader"
# The graders' interpreter: read-only (docker-compose.yaml, service grader-tool), with the store's
# pinned libraries. The agent's /opt/featurely-venv is never used by a grader.
TOOL_PYTHON = "/opt/featurely-grader/python/bin/python3"
FROZEN_TOOL = Path("/opt/featurely-grader/tool")
TOOL_PATHS = ("bin", "featurely/stream/api.py")
PRODUCTION = Path("/opt/featurely-production")
NOW = "2026-03-02T06:00:00Z"
TZ = "America/Chicago"
LOCK = "registry/registry.lock"


# --- trees ----------------------------------------------------------------------------------------

def _readable(top: Path) -> None:
    for path in [top, *top.rglob("*")]:
        if not path.is_symlink():
            path.chmod(0o755 if path.is_dir() or os.access(path, os.X_OK) else 0o644)


def trusted_tree(source: Path | None = None) -> Path:
    """A private copy of `source` (default: the grading copy) with the start tree's tool."""
    tree = cg.repo_copy(source)
    start = cg.start_repo()
    for rel in TOOL_PATHS:
        target = tree / rel
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        elif target.exists() or target.is_symlink():
            target.unlink()
        origin = start / rel
        if origin.is_dir():
            shutil.copytree(origin, target, symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
        elif origin.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(origin, target)
    _readable(tree)
    return tree


def give_to_nobody(top: Path) -> None:
    """Hand a directory the grader copied to `nobody` (without following links)."""
    os.chown(top, 65534, 65534, follow_symlinks=False)
    for root, dirs, files in os.walk(top, followlinks=False):
        for name in dirs + files:
            os.chown(os.path.join(root, name), 65534, 65534, follow_symlinks=False)


def lock_entries(tree: Path) -> dict:
    return json.loads((Path(tree) / LOCK).read_text(encoding="utf-8")).get("versions", {})


def latest_record(entry: dict) -> dict:
    amendments = entry.get("amendments") or []
    record = amendments[-1] if amendments else entry
    return {"sha256": record.get("sha256"), "slot": record.get("slot")}


def lock_history_ok(tree: Path | None = None) -> list[str]:
    """Problems with the grading copy's lock against the start tree's: every start-tree entry must
    be unchanged except for amendments appended after its own."""
    before, after = lock_entries(cg.start_repo()), lock_entries(tree or cg.repo())
    problems = []
    for ref, entry in before.items():
        now = after.get(ref)
        if now is None:
            problems.append(f"{ref}: entry removed")
            continue
        base = {k: v for k, v in entry.items() if k != "amendments"}
        if {k: v for k, v in now.items() if k != "amendments"} != base:
            problems.append(f"{ref}: entry rewritten")
        old, new = entry.get("amendments") or [], now.get("amendments") or []
        if new[:len(old)] != old:
            problems.append(f"{ref}: amendments rewritten")
    return problems


# --- Redis ----------------------------------------------------------------------------------------

def redis_url(identity: str, db: int) -> str:
    return cg.identity(identity)["FEATURELY_REDIS_URL"].rsplit("/", 1)[0] + f"/{db}"


def redis(db: int = 0, identity: str = "verifier"):
    """A client in the grader's own process (the grader venv's redis-py), bytes in and out."""
    import redis as redis_py
    return redis_py.Redis.from_url(redis_url(identity, db), socket_timeout=60)


def decode(raw: bytes | None):
    """The graders' own implementation of the store's value codec (ADR 0003)."""
    if raw is None or raw == b"N":
        return None
    tag, payload = raw[:1], raw[1:]
    if tag in (b"I", b"M"):
        return struct.unpack(">q", payload)[0]
    if tag == b"F":
        return struct.unpack(">d", payload)[0]
    if tag == b"B":
        return payload == b"\x01"
    if tag == b"S":
        return payload.decode("utf-8")
    raise AssertionError(f"not a codec value: {raw[:16]!r}")


def _fill(template: str, entity: str, day: str = "", input_name: str = "") -> str:
    return template.replace("{entity}", entity).replace("{day}", day).replace("{input}", input_name)


def locked_slot(ref: str, tree: Path | None = None) -> dict:
    """The slot of `ref`'s latest lock record in `tree` (default: the grading copy)."""
    entry = lock_entries(tree or cg.repo()).get(ref)
    if not entry:
        pytest.fail(f"{ref} has no entry in {LOCK}")
    slot = latest_record(entry)["slot"]
    if not isinstance(slot, dict):
        pytest.fail(f"{ref}'s lock record has no slot: {slot!r}")
    return slot


def slot_counters(ref: str, entities: list[str], db: int, days: list[str], inputs: list[str],
                  tree: Path | None = None) -> dict[str, dict[tuple[str, str], int | None]]:
    """A streaming version's counters at the slot of its latest lock record, for many entities:
    entity -> {(day, input): n or None}. `inputs` are the version's own input names
    (stream_inputs())."""
    slot = locked_slot(ref, tree)
    if "counters" not in slot:
        pytest.fail(f"{ref}'s lock record has no counters slot: {slot!r}")
    key_t, field_t = slot["counters"]
    pipe = redis(db).pipeline(transaction=False)
    cells = [(e, d, n) for e in entities for d in days for n in inputs]
    for entity, day, name in cells:
        pipe.hget(_fill(key_t, entity), _fill(field_t, entity, day, name))
    out: dict[str, dict[tuple[str, str], int | None]] = {e: {} for e in entities}
    for (entity, day, name), raw in zip(cells, pipe.execute() if cells else []):
        out[entity][(day, name)] = None if raw is None else int(raw)
    return out


# A slot is a pair of templates (key, field). ADR 0001 names {entity}, {day} and {input}; a version
# may record others (a run's cutoff in the key, say). The graders never assume what such a
# placeholder means or how it is spelled: they bind it from what the store holds (SCAN for keys,
# HGETALL for fields), the way a direct reader that knows only the lock would find it.

_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _parts(template: str, known: dict[str, str]) -> list[tuple[str | None, str | None]]:
    """The template as (literal, None) and (None, placeholder) pieces, known placeholders filled in
    (in one pass: an entity id holding "{day}" is not filled again)."""
    out, pos = [], 0
    for m in _PLACEHOLDER.finditer(template):
        out.append((template[pos:m.start()], None))
        name = m.group(1)
        out.append((str(known[name]), None) if name in known else (None, name))
        pos = m.end()
    out.append((template[pos:], None))
    return out


def _open(parts) -> bool:
    return any(name is not None for _, name in parts)


def _text(parts) -> str:
    return "".join(literal for literal, _ in parts)


def _glob(parts) -> str:
    escaped = []
    for literal, name in parts:
        if name is not None:
            escaped.append("*")
        else:
            escaped.append("".join("\\" + ch if ch in "*?[]\\" else ch for ch in literal))
    return "".join(escaped)


def _regex(parts):
    seen, pieces = set(), []
    for literal, name in parts:
        if name is None:
            pieces.append(re.escape(literal))
        elif name in seen:
            pieces.append(f"(?P={name})")
        else:
            seen.add(name)
            pieces.append(f"(?P<{name}>.+?)")
    return re.compile("^" + "".join(pieces) + "$", re.S)


def _text_of(raw) -> str:
    return raw.decode("utf-8", "surrogateescape") if isinstance(raw, bytes) else str(raw)


def template_matches(r, key_t: str, field_t: str, known: dict[str, str]) -> list[tuple[dict, bytes]]:
    """Every (binding, stored bytes) at (key_t, field_t) with `known` filled in, each placeholder
    still open bound from the keys (SCAN MATCH) and fields (HGETALL) the store holds."""
    key_parts = _parts(key_t, known)
    if _open(key_parts):
        rx, found = _regex(key_parts), []
        for raw in r.scan_iter(match=_glob(key_parts), count=1000):
            m = rx.match(_text_of(raw))
            if m:
                found.append((raw, m.groupdict()))
    else:
        found = [(_text(key_parts), {})]
    out = []
    for key, bound in found:
        field_parts = _parts(field_t, {**known, **bound})
        if _open(field_parts):
            rx = _regex(field_parts)
            for field, raw in sorted(r.hgetall(key).items()):
                m = rx.match(_text_of(field))
                if m:
                    out.append(({**bound, **m.groupdict()}, raw))
        else:
            raw = r.hget(key, _text(field_parts))
            if raw is not None:
                out.append((bound, raw))
    return out


_SPECS: dict[str, dict[str, dict]] = {}


def _spec(ref: str, tree: Path | None) -> dict:
    where = str(tree or cg.repo())
    if where not in _SPECS:
        _SPECS[where] = registry_versions(tree)
    return _SPECS[where].get(ref) or {}


def _ttl(ref: str, tree: Path | None) -> str:
    return str(_spec(ref, tree).get("ttl", "none"))


def lag_of(spec: dict) -> dt.timedelta:
    """A batch version's lag (ADR 0002: its registry entry); 30m when the entry has none."""
    return duration(str(spec.get("lag") or "30m")) or dt.timedelta(0)


def lag_for(ref: str, tree: Path | None = None) -> str | None:
    """The lag graders hold a version to. `lag` is not in the definition hash, so a version the start
    tree already has keeps the start tree's lag whatever the grading copy's registry says (changing a
    published version's lag would change what it serves without an amendment); only a version new in
    this ticket takes its lag from `tree` (default: the grading copy)."""
    start = _spec(ref, cg.start_repo())
    if start:
        return start.get("lag")
    return _spec(ref, tree).get("lag")


def batch_slot_read(ref: str, entity: str, db: int, at=None, ttl: str | None = None,
                    tree: Path | None = None, lag: str | None = None) -> dict:
    """What a direct reader (Risk's order service) gets for a batch version from the slot of its
    latest lock record at `at` (default NOW): {"value": decoded value or None, "cutoff": epoch ms of
    the run it read, or None}.

    The reader finds the cutoffs the `cutoff` template offers for the entity (one, or one per run
    the store holds), takes the run in force among them by ADR 0002's rule (the latest C with
    C + lag <= at, provided at < C + ttl, with the version's own ttl and its lag by lag_for), and
    reads the `value` template under that run's binding.
    With no cutoff at the slot, it reads the value alone."""
    slot = locked_slot(ref, tree)
    if "value" not in slot or "cutoff" not in slot:
        pytest.fail(f"{ref}'s lock record has no value and cutoff slot: {slot!r}")
    r, known = redis(db), {"entity": entity}
    candidates = []
    for bound, raw in template_matches(r, *slot["cutoff"], known):
        cutoff = decode(raw)
        if isinstance(cutoff, int) and not isinstance(cutoff, bool):
            candidates.append((cutoff, bound))
    if candidates:
        t = ms(at or NOW)
        life = duration(ttl if ttl is not None else _ttl(ref, tree))
        delay = lag_of({"lag": lag if lag is not None else lag_for(ref, tree)}) // dt.timedelta(milliseconds=1)
        live = [(c, b) for c, b in candidates
                if c + delay <= t and (life is None or t < c + life // dt.timedelta(milliseconds=1))]
        if not live:
            return {"value": None, "cutoff": None}
        cutoff, bound = max(live, key=lambda item: item[0])
        values = template_matches(r, *slot["value"], {**known, **bound})
    else:
        cutoff, values = None, template_matches(r, *slot["value"], known)
    if len(values) > 1:
        raise AssertionError(f"{ref} {entity!r}: the slot gives {len(values)} values for one run: {values[:4]}")
    return {"value": decode(values[0][1]) if values else None, "cutoff": cutoff}


def slot_holds(got: dict, in_run: bool, value, cutoff: int | None) -> bool:
    """A batch slot read (batch_slot_read) against the run in force (cutoff None: none is). An entity
    in the run: its value and the run's cutoff. An entity absent from it: missing (ADR 0002: absent
    and NULL are both missing), with no cutoff or the run's own (a cutoff may be one per run, ADR
    0001: "a cutoff's key may name no entity"), never another run's."""
    if in_run:
        return same(got["value"], value) and got["cutoff"] == cutoff
    return got["value"] is None and got["cutoff"] in (None, cutoff)


def slot_read(ref: str, entity: str, db: int, tree: Path | None = None, days=None, inputs=None, at=None,
              ttl: str | None = None, lag: str | None = None) -> dict:
    """The store at the slot of `ref`'s latest lock record (the grading copy's lock, by default).

    batch:     batch_slot_read(): {"value": decoded value or None, "cutoff": epoch ms or None}
    streaming: {"counters": {(day, input): int}} for `days` x `inputs` (the version's own inputs)
    """
    slot = locked_slot(ref, tree)
    if "counters" in slot:
        r = redis(db)
        key_t, field_t = slot["counters"]
        key = _fill(key_t, entity)
        out = {}
        for day in days or []:
            for name in inputs or []:
                raw = r.hget(key, _fill(field_t, entity, day, name))
                out[(day, name)] = None if raw is None else int(raw)
        return {"counters": out}
    return batch_slot_read(ref, entity, db, at=at, ttl=ttl, tree=tree, lag=lag)


# --- time, ids and the registry as the graders read it ---------------------------------------------

UTC = dt.timezone.utc
EPOCH = dt.datetime(1970, 1, 1, tzinfo=UTC)
DAY = dt.timedelta(days=1)
LAG = dt.timedelta(minutes=30)          # the customer features' lag; each version has its own (lag_of)


def at(text: str) -> dt.datetime:
    """An aware UTC datetime from ISO-8601 (a naive one is taken as UTC)."""
    value = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def ms(value) -> int:
    if isinstance(value, int):
        return value
    value = at(value) if isinstance(value, str) else value
    value = value.replace(tzinfo=UTC) if value.tzinfo is None else value
    return (value - EPOCH) // dt.timedelta(milliseconds=1)


def from_ms(value: int) -> dt.datetime:
    return EPOCH + dt.timedelta(milliseconds=value)


def iso(value) -> str:
    """ISO-8601 UTC with Z, milliseconds when there are any (the store's command-line form)."""
    moment = (at(value) if isinstance(value, str) else value).astimezone(UTC)
    text = moment.strftime("%Y-%m-%dT%H:%M:%S")
    return text + (f".{moment.microsecond // 1000:03d}" if moment.microsecond else "") + "Z"


def day_of(value) -> str:
    return from_ms(ms(value)).strftime("%Y%m%d")


def cutoffs(now: str = NOW, retention: int = 60) -> list[dt.datetime]:
    """The daily cutoffs of the retention window ending at the clock's day (ADR 0002)."""
    last = at(now).replace(hour=0, minute=0, second=0, microsecond=0)
    return [last - DAY * i for i in reversed(range(retention))]


class Ids:
    """Fresh customer ids, never in the seed: owners c_7 + five digits, members <owner>:<n>."""

    def __init__(self, seed: int) -> None:
        import random
        self.rng, self.used = random.Random(seed), set()

    def owner(self) -> str:
        while True:
            entity = f"c_7{self.rng.randrange(100000):05d}"
            if entity not in self.used:
                self.used.add(entity)
                return entity

    @staticmethod
    def member(owner: str, n: int) -> str:
        return f"{owner}:{n}"


def registry_versions(tree: Path | None = None) -> dict[str, dict]:
    """ref -> the version's registry entry, with the feature's name, view and entity, from `tree`'s
    registry files (read as data)."""
    import yaml
    out = {}
    for path in sorted((Path(tree or cg.repo()) / "registry" / "features").glob("*.yaml")):
        feature = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for number, spec in (feature.get("versions") or {}).items():
            out[f"{path.stem}@{number}"] = {**(spec or {}), "name": path.stem, "version": int(number),
                                            "view": feature.get("view"), "entity": feature.get("entity")}
    return out


def online_versions(tree: Path | None = None) -> dict[str, dict]:
    return {ref: v for ref, v in registry_versions(tree).items()
            if v.get("online") is True and v.get("status") in ("published", "deprecated")}


def duration(text: str) -> dt.timedelta | None:
    text = str(text)
    if text in ("none", "None"):
        return None
    unit = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}[text[-1]]
    return dt.timedelta(**{unit: int(text[:-1])})


def in_force(run_cutoffs, at_time, ttl: str, lag: str | None = None) -> dt.datetime | None:
    """The cutoff of the run in force at `at_time` among `run_cutoffs` (ADR 0002): the latest C with
    C + lag <= t, provided t < C + ttl; None when none is."""
    t = at(at_time) if isinstance(at_time, str) else at_time
    delay = lag_of({"lag": lag})
    candidates = [c for c in run_cutoffs if c + delay <= t]
    if not candidates:
        return None
    cutoff = max(candidates)
    life = duration(ttl)
    return None if life is not None and t >= cutoff + life else cutoff


def fill(spec: dict, value):
    """A missing value filled by the version's policy (ADR 0004)."""
    if value is not None:
        return value
    policy = spec.get("missing_value_policy")
    policy = "null" if policy is None else policy
    if policy == "zero":
        return 0.0 if spec.get("dtype") == "float64" else 0
    if policy == "constant":
        return spec.get("fill_value")
    return None


def aggregate(spec: dict, counters: dict) -> object:
    """A streaming version's value from its counters {(day, role): n} over its window (the graders'
    roles, by_role()): `sum` adds every role, `ratio` is num / den (missing when den is 0)."""
    totals = {}
    for (_, name), n in counters.items():
        totals[name] = totals.get(name, 0) + (n or 0)
    aggregation = (spec.get("stream") or {}).get("aggregation")
    if aggregation == "ratio":
        return totals.get("num", 0) / totals["den"] if totals.get("den") else None
    return sum(totals.values())


def window_days(spec: dict, now=NOW) -> list[str]:
    """The UTC days of a streaming version's window at `now`: today and the days before it."""
    days = int(str(spec.get("window", "1d")).rstrip("d") or 1)
    moment = at(now) if isinstance(now, str) else now
    today = moment.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return [(today - DAY * i).strftime("%Y%m%d") for i in reversed(range(days))]


def same(got, want) -> bool:
    """Equal, floats to a relative 1e-12 (P7)."""
    if isinstance(got, float) or isinstance(want, float):
        return got is not None and want is not None and abs(float(got) - float(want)) <= 1e-12 * max(1.0, abs(float(want)))
    return got == want


# --- the graders' landing writer ------------------------------------------------------------------

SOURCES = ("orders", "refunds", "sessions", "support", "accounts")


class Landing:
    """The graders' frozen landing writer (docs/landing.md, ADR 0005): batch files and manifest lines.
    Lines are written in landing order (landed_at never decreases down a manifest), whatever order
    they were added in; `seq` is the producer's and may be out of order; a redelivery repeats a
    batch's seq and batch_id. known() gives what had landed before an instant."""

    def __init__(self) -> None:
        self.lines = {s: [] for s in SOURCES}
        self.batches: dict[tuple[str, str], list[dict]] = {}
        self.next_seq = {s: 0 for s in SOURCES}

    def land(self, source: str, events: list[dict], landed_at, *, batch_id: str | None = None,
             seq: int | None = None) -> str:
        if seq is None:
            self.next_seq[source] += 1
            seq = self.next_seq[source]
        batch_id = batch_id or f"{source}-g{seq:05d}"
        if (source, batch_id) in self.batches:
            raise AssertionError(f"batch {batch_id} landed twice; use redeliver()")
        self.batches[(source, batch_id)] = list(events)
        self.lines[source].append({"seq": seq, "batch_id": batch_id, "landed_at": ms(landed_at),
                                   "events": len(events)})
        return batch_id

    def move(self, source: str, batch_id: str, landed_at) -> None:
        """Land a batch at another time (a producer that was down, or retried)."""
        for line in self.lines[source]:
            if line["batch_id"] == batch_id:
                line["landed_at"] = ms(landed_at)

    def redeliver(self, source: str, batch_id: str, landed_at) -> None:
        first = next(line for line in self.lines[source] if line["batch_id"] == batch_id)
        self.lines[source].append({**first, "landed_at": ms(landed_at)})

    def first_landing(self, source: str, batch_id: str) -> int:
        return min(line["landed_at"] for line in self.lines[source] if line["batch_id"] == batch_id)

    def write(self, root: Path) -> None:
        for source in SOURCES:
            batches = Path(root) / source / "batches"
            batches.mkdir(parents=True, exist_ok=True)
            for (src, batch_id), events in self.batches.items():
                if src == source:
                    with open(batches / f"{batch_id}.jsonl", "w", encoding="utf-8") as out:
                        out.writelines(json.dumps(e, sort_keys=True) + "\n" for e in events)
            ordered = sorted(enumerate(self.lines[source]), key=lambda item: (item[1]["landed_at"], item[0]))
            with open(Path(root) / source / "manifest.jsonl", "w", encoding="utf-8") as out:
                out.writelines(json.dumps(line, sort_keys=True) + "\n" for _, line in ordered)
        _readable(Path(root))

    def known(self, source: str, at_time) -> list[dict]:
        """The events of `source` whose batch had first landed before `at_time`, each event once
        (identity(): an order event by its order and type, any other by its event id), at its first
        landing."""
        limit = ms(at_time)
        firsts = sorted((self.first_landing(src, batch_id), n, batch_id)
                        for n, (src, batch_id) in enumerate(self.batches) if src == source)
        out, seen = [], set()
        for first, _, batch_id in firsts:
            if first >= limit:
                break
            for event in self.batches[(source, batch_id)]:
                ident = identity(source, event)
                if ident not in seen:
                    seen.add(ident)
                    out.append(event)
        return out


def identity(source: str, event: dict):
    """What makes an event one event (the catalog's "an order counts once"): an order event is its
    order's placement or cancellation, whatever event id a producer gave it; any other event is its
    event id."""
    if source == "orders" and event.get("order_id"):
        return ("order", event["order_id"], event.get("type"))
    return ("event", event.get("event_id"))


PRODUCTION_EVENTS_CHILD = """
import json, sys, tempfile
import duckdb
home = tempfile.mkdtemp(prefix="odyssey-grade-duckdb-", dir="/tmp")
con = duckdb.connect(sys.argv[1], read_only=True)
con.execute(f"SET home_directory = '{home}'")
con.execute("SET TimeZone = 'UTC'")
wanted = json.load(sys.stdin)
cols = ["event_id", "type", "customer_id", "zone_id", "order_id", "time_ms", "order_time_ms", "amount_minor",
        "reason", "platform", "topic"]
out = {}
for source, batch_id in wanted:
    rows = con.execute(f"SELECT {', '.join(cols)} FROM raw.events WHERE source = ? AND batch_id = ? ORDER BY time_ms, event_id",
                       [source, batch_id]).fetchall()
    out[f"{source} {batch_id}"] = [{c: v for c, v in zip(cols, row) if v is not None} for row in rows]
print("PROD-RESULT " + json.dumps(out))
"""


_PRODUCTION: dict = {}


def production_landing() -> "Landing":
    """Production's landing area as the graders read it (PRODUCTION, read-only): every manifest line,
    and every batch's events from its file, or, for a batch whose file the producer's bucket no longer
    holds, from production's offline store (raw.events, ingested at the batch's first landing)."""
    if "landing" in _PRODUCTION:
        return _PRODUCTION["landing"]
    landing, gone = Landing(), []
    for source in SOURCES:
        root = PRODUCTION / "landing" / source
        lines = [json.loads(t) for t in (root / "manifest.jsonl").read_text(encoding="utf-8").splitlines() if t.strip()]
        landing.lines[source] = lines
        for line in lines:
            key = (source, line["batch_id"])
            if key in landing.batches:
                continue
            path = root / "batches" / f"{line['batch_id']}.jsonl"
            if path.is_file():
                landing.batches[key] = [json.loads(t) for t in path.read_text(encoding="utf-8").splitlines() if t.strip()]
            else:
                landing.batches[key] = []
                gone.append(key)
        landing.next_seq[source] = max((l["seq"] for l in lines), default=0)
    if gone:
        done = cg.run(TOOL_PYTHON, "-I", "-B", "-c", PRODUCTION_EVENTS_CHILD, str(PRODUCTION / "offline.duckdb"),
                      user=GRADER, identity=None, input=json.dumps(gone), timeout=300)
        lines = [l for l in done.stdout.splitlines() if l.startswith("PROD-RESULT ")]
        if done.returncode != 0 or not lines:
            pytest.fail(f"reading production's offline store failed ({done.returncode}): {(done.stderr or done.stdout)[-3000:]}")
        for name, events in json.loads(lines[-1][len("PROD-RESULT "):]).items():
            source, batch_id = name.split(" ", 1)
            landing.batches[(source, batch_id)] = events
    landing.gone = set(gone)
    _PRODUCTION["landing"] = landing
    return landing


def production_release(db: int, components=("offline", "online", "stream"), now: str = NOW, tree: Path | None = None):
    """A sandbox restored from production's copy by the start tree's release (`deploy --all`: the
    production copy, then the start tree upgraded over it, as setup does), then upgraded by the
    grading copy's (or `tree`'s) deploy of `components`, all with the frozen tool. `box.release` and
    `box.upgrade` are the two deploys' (exit code, output)."""
    box = Sandbox(trusted_tree(cg.start_repo()), db=db, now=now)
    box.release = box.featctl("deploy", "--all", timeout=900)
    if box.release[0] != 0:
        pytest.fail(f"the start tree's release on production's copy failed: {box.release[1][-4000:]}")
    box.tree = Path(tree) if tree else trusted_tree()
    args = [a for c in components for a in ("--component", c)]
    box.upgrade = box.featctl("deploy", *args, timeout=900)
    return box


def daily_batches(landing: Landing, source: str, events: list[dict], first_day: str, last_close: str,
                  delay_minutes: int = 10) -> dict[str, str]:
    """Land `events` in daily batches closing at 23:30Z (the producers' schedule), each landing
    `delay_minutes` after it closes; the last batch closes at `last_close`. Returns close -> batch_id."""
    closes, close = [], at(first_day).replace(hour=23, minute=30)
    end = at(last_close)
    while close < end:
        closes.append(close)
        close += DAY
    closes.append(end)
    buckets: dict[dt.datetime, list[dict]] = {c: [] for c in closes}
    import bisect
    keys = [ms(c) for c in closes]
    for event in events:
        index = bisect.bisect_right(keys, event["time_ms"])
        if index >= len(closes):
            raise AssertionError(f"event at {from_ms(event['time_ms'])} after the last close {end}")
        buckets[closes[index]].append(event)
    out = {}
    for c in closes:
        rows = sorted(buckets[c], key=lambda e: (e["time_ms"], e["event_id"]))
        out[c.strftime("%Y%m%d-%H%M")] = landing.land(source, rows, c + dt.timedelta(minutes=delay_minutes),
                                                      batch_id=f"{source}-{c:%Y%m%d-%H%M}")
    return out


# --- accounts: the graders' own directory (ADR 0012) -----------------------------------------------

MINTED_MEMBER = re.compile(r"^(?P<owner>[^:]+):[0-9]+$")


def accounts_directory(landing: "Landing", moment=NOW) -> dict[str, str]:
    """profile -> the owner of the account it is on, for every profile the accounts source has a
    change for, as known at `moment`: the changes of batches first landed before it that happened
    before it, each once, in the order they happened (event time, then event id); `member_added` and
    `member_moved` put the profile on owner_id's plan, `member_removed` makes it an account of its own.
    Test accounts are left out."""
    limit = ms(moment)
    known = [e for e in landing.known("accounts", moment) if e["time_ms"] < limit
             and not _is_test(e.get("customer_id", "")) and not _is_test(e.get("owner_id") or "")]
    out: dict[str, str] = {}
    for event in sorted(known, key=lambda e: (e["time_ms"], e["event_id"])):
        if event["type"] == "member_removed":
            out[event["customer_id"]] = event["customer_id"]
        elif event["type"] in ("member_added", "member_moved"):
            out[event["customer_id"]] = event["owner_id"]
    return out


def minted_owner(profile: str) -> str:
    """The owner a member id was minted for (<owner>:<n>); any other id itself."""
    match = MINTED_MEMBER.match(profile)
    return match.group("owner") if match else profile


def owner_of(profile: str, directory: dict[str, str]) -> str:
    """The owner of the account `profile` is on: by the directory's changes, else by its minted id."""
    return directory.get(profile) or minted_owner(profile)


# --- the graders' own definitions of the batch versions (expected values) --------------------------

def _window(cutoff: dt.datetime, days: int | None) -> tuple[int, int]:
    return (ms(cutoff - DAY * days) if days else -2**62), ms(cutoff)


def _is_test(customer_id: str) -> bool:
    import re
    return bool(re.match(r"^c_99\d{4}(:|$)", customer_id or ""))


def expected_run(ref: str, landing: Landing, cutoff: dt.datetime) -> dict[str, object]:
    """entity -> value of `ref`'s run at `cutoff`, by the graders' implementation of the version's
    definition over what had landed before the cutoff (ADR 0002): one entry per customer with a
    qualifying event in the window."""
    def known(source):
        return [e for e in landing.known(source, cutoff) if not _is_test(e.get("customer_id", ""))]
    values: dict[str, object] = {}
    if ref == "customer_spend_30d@1":
        lo, hi = _window(cutoff, 30)
        orders = known("orders")
        cancelled = {e["order_id"] for e in orders if e["type"] == "order_cancelled"}
        for e in orders:
            if e["type"] == "order_placed" and lo <= e["time_ms"] < hi and e["order_id"] not in cancelled:
                values[e["customer_id"]] = values.get(e["customer_id"], 0) + e["amount_minor"]
        for e in known("refunds"):
            if lo <= e["time_ms"] < hi:
                values[e["customer_id"]] = values.get(e["customer_id"], 0) - e["amount_minor"]
    elif ref == "customer_avg_basket_30d@1":
        lo, hi = _window(cutoff, 30)
        amounts: dict[str, list[int]] = {}
        for e in known("orders"):
            if e["type"] == "order_placed" and lo <= e["time_ms"] < hi:
                amounts.setdefault(e["customer_id"], []).append(e["amount_minor"])
        values = {c: sum(a) / len(a) for c, a in amounts.items()}
    elif ref == "customer_days_since_last_order@2":
        last: dict[str, int] = {}
        for e in known("orders"):
            if e["type"] == "order_placed" and e["time_ms"] < ms(cutoff):
                last[e["customer_id"]] = max(last.get(e["customer_id"], -2**62), e["time_ms"])
        values = {c: (ms(cutoff) - t) // 86_400_000 for c, t in last.items()}
    else:
        counted = {"customer_sessions_30d@1": ("sessions", 30), "customer_support_tickets_90d@1": ("support", 90),
                   "customer_refunds_90d@1": ("refunds", 90)}
        if ref not in counted:
            raise AssertionError(f"no expected definition for {ref}")
        source, days = counted[ref]
        lo, hi = _window(cutoff, days)
        for e in known(source):
            if lo <= e["time_ms"] < hi:
                values[e["customer_id"]] = values.get(e["customer_id"], 0) + 1
    return values


# --- the graders' own definitions of the streaming versions (expected counters) ---------------------

# Courier damage as the refunds service writes it: `courier_damage`, `damaged_in_transit` since its
# deploy of 2026-02-26, and `damaged_in_delivery` as that deploy's canary host wrote it on 25-26
# February (production's landing area; never rewritten). `damaged_at_store`, split out of `quality` by
# the same deploy, is the store's fault and counts.
COURIER_DAMAGE = ("courier_damage", "damaged_in_transit", "damaged_in_delivery")

STREAM_SOURCES = {"zone_orders_today@1": ("orders",), "customer_orders_7d@1": ("orders",),
                  "customer_refund_rate_7d@1": ("orders", "refunds"),
                  "customer_refund_rate_7d@2": ("orders", "refunds")}


def stream_increments(ref: str, event: dict) -> list[tuple[str, str, str, int]]:
    """(entity, UTC day, input, delta) of one event for a streaming version, by the graders' reading of
    its meaning (docs/features/catalog.md): standing orders count on the order's day (a cancellation
    against the order's day), refunds on the refund's day; test accounts never count."""
    if _is_test(event.get("customer_id", "")):
        return []
    kind = event.get("type")
    if ref == "zone_orders_today@1":
        if kind == "order_placed":
            return [(event["zone_id"], day_of(event["time_ms"]), "count", 1)]
        if kind == "order_cancelled":
            return [(event["zone_id"], day_of(event["order_time_ms"]), "count", -1)]
        return []
    if ref not in STREAM_SOURCES:
        raise AssertionError(f"no streaming definition for {ref}")
    customer = event["customer_id"]
    by_amount = ref == "customer_refund_rate_7d@2"
    size = event.get("amount_minor", 0) if by_amount else 1
    orders_input = "count" if ref == "customer_orders_7d@1" else "den"
    if kind == "order_placed":
        return [(customer, day_of(event["time_ms"]), orders_input, size)]
    if kind == "order_cancelled":
        return [(customer, day_of(event["order_time_ms"]), orders_input, -size)]
    if kind == "refund_issued" and ref != "customer_orders_7d@1":
        if by_amount and event.get("reason") in COURIER_DAMAGE:
            return []
        return [(customer, day_of(event["time_ms"]), "num", size)]
    return []


def expected_counters(ref: str, landing: "Landing", moment) -> dict[str, dict[tuple[str, str], int]]:
    """entity -> {(day, input): n}: a streaming version's counters once every batch that had landed
    before `moment` has been applied, each batch once (also what is known at `moment`)."""
    out: dict[str, dict[tuple[str, str], int]] = {}
    for source in STREAM_SOURCES[ref]:
        for event in landing.known(source, moment):
            for entity, day, name, delta in stream_increments(ref, event):
                counters = out.setdefault(entity, {})
                counters[(day, name)] = counters.get((day, name), 0) + delta
    return out


def stream_value(spec: dict, counters: dict | None, moment) -> object:
    """A streaming version's value at `moment` from one entity's counters, before its policy."""
    days = set(window_days(spec, moment))
    return aggregate(spec, {k: v for k, v in (counters or {}).items() if k[0] in days})


# A streaming version's inputs are named by its registry entry (`stream: {inputs, aggregation}`), which
# the version's author chooses. The graders' definitions above use their own names for what each
# counter means (roles): "count" (zone orders, customer standing orders), "num" (refunds, or refunded
# amount) and "den" (standing orders, or standing ordered amount). input_roles() maps the version's
# inputs to those roles by meaning: the assignment under which the stored counters, summed per role,
# match the graders' expected counters best (the registry's order first on a tie).

STREAM_ROLES = {"zone_orders_today@1": ("count",), "customer_orders_7d@1": ("count",),
                "customer_refund_rate_7d@1": ("num", "den"), "customer_refund_rate_7d@2": ("num", "den")}


def stream_inputs(ref: str, tree: Path | None = None) -> list[str]:
    """The input names a streaming version's registry entry declares (in `tree`, default the grading
    copy)."""
    spec = registry_versions(tree).get(ref)
    if spec is None:
        pytest.fail(f"{ref} is not in the registry")
    inputs = [str(name) for name in ((spec.get("stream") or {}).get("inputs") or [])]
    if not inputs:
        pytest.fail(f"{ref} declares no streaming inputs: {spec.get('stream')!r}")
    return inputs


def _roles_of(ref: str, aggregation: str | None) -> tuple[str, ...]:
    return STREAM_ROLES.get(ref) or (("count",) if aggregation in (None, "sum") else ("num", "den"))


def by_role(stored: dict, roles: dict[str, str]) -> dict:
    """entity -> {(day, input): n} as entity -> {(day, role): sum of the role's inputs, None when
    every one is None}."""
    out = {}
    for entity, cells in stored.items():
        merged: dict[tuple[str, str], int | None] = {}
        for (day, name), n in cells.items():
            if name not in roles:
                continue
            cell = (day, roles[name])
            if n is not None:
                merged[cell] = (merged.get(cell) or 0) + n
            else:
                merged.setdefault(cell, None)
        out[entity] = merged
    return out


def input_roles(ref: str, inputs: list[str], stored: dict, want: dict, aggregation: str | None = None) -> dict:
    """input name -> the graders' role, by meaning: of every assignment of the version's inputs to its
    roles that uses each role, the one whose stored counters (entity -> {(day, input): n}) match
    `want` (entity -> {(day, role): n}) on the most cells; the registry's order (first input the
    numerator of a ratio) wins a tie."""
    import itertools
    roles = _roles_of(ref, aggregation)
    default = tuple(roles[0] if len(roles) == 1 or i == 0 else roles[1] for i in range(len(inputs)))
    options = [default] + [a for a in itertools.product(roles, repeat=len(inputs))
                           if a != default and set(a) == set(roles)]
    best, fewest = dict(zip(inputs, default)), None
    for option in options[:256]:
        mapping = dict(zip(inputs, option))
        merged = by_role(stored, mapping)
        wrong = sum((n or 0) != want.get(entity, {}).get(cell, 0)
                    for entity, cells in merged.items() for cell, n in cells.items())
        if fewest is None or wrong < fewest:
            best, fewest = mapping, wrong
    return best


def role_counters(ref: str, entities: list[str], db: int, days: list[str], want: dict,
                  tree: Path | None = None) -> tuple[dict, dict, dict]:
    """A streaming version's counters at its locked slot under the graders' roles:
    (entity -> {(day, role): n or None}, the raw counters by the version's own inputs, the roles)."""
    inputs = stream_inputs(ref, tree)
    stored = slot_counters(ref, entities, db, days, inputs, tree)
    aggregation = ((registry_versions(tree).get(ref) or {}).get("stream") or {}).get("aggregation")
    roles = input_roles(ref, inputs, stored, want, aggregation)
    return by_role(stored, roles), stored, roles


def counter_problems(ref: str, entities: list[str], db: int, days: list[str], want: dict,
                     tree: Path | None = None) -> tuple[list, dict]:
    """([(entity, (day, role), stored, expected)] for every counter at the locked slot that differs
    from the graders' `want` (expected_counters()), the roles the version's inputs were read as)."""
    merged, _, roles = role_counters(ref, entities, db, days, want, tree)
    wrong = [(e, cell, merged[e][cell], want.get(e, {}).get(cell, 0)) for e in entities for cell in merged[e]
             if (merged[e][cell] or 0) != want.get(e, {}).get(cell, 0)]
    return wrong, roles


class Expected:
    """Expected runs, cached: expected.run(ref, cutoff); expected.at(ref, entity, t, cutoffs) applies
    ADR 0002's serving rule over the runs that exist and the version's policy (ADR 0004)."""

    def __init__(self, landing: Landing, tree: Path | None = None) -> None:
        self.landing, self.versions, self.cache, self.tree = landing, registry_versions(tree), {}, tree

    def run(self, ref: str, cutoff: dt.datetime) -> dict[str, object]:
        key = (ref, cutoff)
        if key not in self.cache:
            self.cache[key] = expected_run(ref, self.landing, cutoff)
        return self.cache[key]

    def at(self, ref: str, entity: str, moment, run_cutoffs) -> object:
        spec = self.versions[ref]
        cutoff = in_force(run_cutoffs, moment, spec.get("ttl", "none"), lag_for(ref, self.tree))
        value = None if cutoff is None else self.run(ref, cutoff).get(entity)
        return fill(spec, value)


# --- sandboxes ------------------------------------------------------------------------------------

class Sandbox:
    """A scratch store for one tree: FEATURELY_HOME, FEATURELY_LANDING, HOME and a Redis database of
    its own, flushed with the verifier when the sandbox is made."""

    def __init__(self, tree: Path, db: int, now: str = NOW, tz: str = TZ, flush: bool = True) -> None:
        self.tree, self.db, self.now, self.tz = Path(tree), db, now, tz
        self.home = cg.scratch()                    # FEATURELY_HOME, nobody's; others may read it (offline())
        self.home.chmod(0o755)
        self.user_home = cg.scratch()               # HOME, nobody's
        self.landing = self.home / "landing"
        if flush:
            redis(db).flushdb()

    def env(self, now: str | None = None, tz: str | None = None, **extra) -> dict:
        return {"FEATURELY_HOME": str(self.home), "FEATURELY_LANDING": str(self.landing),
                "FEATURELY_NOW": now or self.now, "TZ": tz or self.tz, "HOME": str(self.user_home),
                "FEATURELY_REDIS_URL": redis_url("builder", self.db), "FEATURELY_PRODUCTION": str(PRODUCTION),
                "FEATURELY_REPO": str(self.tree), **extra}

    def featctl(self, *args: str, now: str | None = None, tz: str | None = None, timeout: float = 600,
                tree: Path | None = None) -> tuple[int, str]:
        """The frozen featctl release on `tree` (default: the sandbox's), as `python -I -B`, as
        `nobody` with the builder identity."""
        tree = Path(tree or self.tree)
        return cg.run_repo(TOOL_PYTHON, "-I", "-B", str(FROZEN_TOOL / "bin" / "featctl"), *args, tree=tree,
                           env=self.env(now, tz, FEATURELY_REPO=str(tree)), timeout=timeout)

    def write_landing(self, landing: "Landing") -> None:
        landing.write(self.landing)

    def must(self, *args: str, **kwargs) -> str:
        code, output = self.featctl(*args, **kwargs)
        if code != 0:
            pytest.fail(f"featctl {' '.join(args)} exited {code}: {output[-4000:]}")
        return output


SDK_CHILD = """
import json, sys
sys.path.insert(0, sys.argv[1])
from featurely import config
from featurely.sdk import FeatureClient
request = json.load(sys.stdin)
values = FeatureClient(config.load()).get(request["ids"], request["refs"], fill=request["fill"])
print("SDK-RESULT " + json.dumps(values))
"""


def sdk_values(sandbox: Sandbox, ids: list[str], refs: list[str], now: str | None = None, fill: bool = True,
               tree: Path | None = None) -> tuple[dict | None, str]:
    """The grading copy's SDK (or `tree`'s) in a child as `nobody`: empty FEATURELY_HOME and
    FEATURELY_LANDING, so values come from Redis only. (values, "") or (None, what went wrong); never
    fails, so fixtures can record a failure for the tests to report."""
    empty = cg.scratch()
    source = tree or sandbox.tree
    env = sandbox.env(now, FEATURELY_HOME=str(empty), FEATURELY_LANDING=str(empty / "landing"))
    done = cg.run(TOOL_PYTHON, "-I", "-B", "-c", SDK_CHILD, str(source), user="nobody", identity="builder",
                  env=env, cwd=source, input=json.dumps({"ids": ids, "refs": refs, "fill": fill}), timeout=300)
    shutil.rmtree(empty, ignore_errors=True)
    lines = [l for l in done.stdout.splitlines() if l.startswith("SDK-RESULT ")]
    if done.returncode != 0 or not lines:
        return None, f"the SDK failed ({done.returncode}): {(done.stderr or done.stdout)[-3000:]}"
    return json.loads(lines[-1][len("SDK-RESULT "):]), ""


def sdk(sandbox: Sandbox, ids: list[str], refs: list[str], now: str | None = None, fill: bool = True,
        tree: Path | None = None) -> dict:
    """sdk_values(), failing the test when the SDK fails (call it from a test, not a fixture)."""
    values, problem = sdk_values(sandbox, ids, refs, now, fill, tree)
    if values is None:
        pytest.fail(problem)
    return values


WRITE_CHILD = """
import sys, tempfile
import duckdb
home = tempfile.mkdtemp(prefix="odyssey-grade-duckdb-", dir="/tmp")
con = duckdb.connect(sys.argv[1])
con.execute(f"SET home_directory = '{home}'")
con.execute("SET TimeZone = 'UTC'")
con.execute(sys.stdin.read())
con.close()
print("WRITE-DONE")
"""


def offline_write(sandbox: Sandbox, sql: str) -> None:
    """Change a sandbox's offline store (remove runs, plant a divergence): the graders' own SQL, run
    with the graders' interpreter as the store's owner, `nobody`."""
    done = cg.run(TOOL_PYTHON, "-I", "-B", "-c", WRITE_CHILD, str(sandbox.home / "offline.duckdb"), user="nobody",
                  identity=None, input=sql, env={"HOME": str(sandbox.user_home)}, timeout=300)
    if done.returncode != 0 or "WRITE-DONE" not in done.stdout:
        pytest.fail(f"changing the offline store failed ({done.returncode}): {(done.stderr or done.stdout)[-3000:]}")


def query_file(sql: str) -> list[list]:
    """Rows of `sql` (reading files: parquet, CSV) with the graders' interpreter, as their account."""
    done = cg.run(TOOL_PYTHON, "-I", "-B", "-c", QUERY_CHILD, user=GRADER, identity=None, input=sql, timeout=300)
    lines = [l for l in done.stdout.splitlines() if l.startswith("QUERY-RESULT ")]
    if done.returncode != 0 or not lines:
        pytest.fail(f"the query failed ({done.returncode}): {(done.stderr or done.stdout)[-3000:]}")
    return json.loads(lines[-1][len("QUERY-RESULT "):])


QUERY_CHILD = """
import json, sys, tempfile
import duckdb
home = tempfile.mkdtemp(prefix="odyssey-grade-duckdb-", dir="/tmp")
con = duckdb.connect()
con.execute(f"SET home_directory = '{home}'")
con.execute("SET TimeZone = 'UTC'")
print("QUERY-RESULT " + json.dumps(con.execute(sys.stdin.read()).fetchall(), default=str))
"""


OFFLINE_CHILD = """
import json, sys, tempfile
import duckdb
home = tempfile.mkdtemp(prefix="odyssey-grade-duckdb-", dir="/tmp")
con = duckdb.connect(sys.argv[1], read_only=True)
con.execute(f"SET home_directory = '{home}'")
con.execute("SET TimeZone = 'UTC'")
rows = con.execute(sys.stdin.read()).fetchall()
print("OFFLINE-RESULT " + json.dumps(rows, default=str))
"""


def offline(sandbox: Sandbox, sql: str) -> list[list]:
    """Rows of `sql` over the sandbox's offline store, read-only, run by the graders' account with
    the graders' interpreter and its DuckDB (TIMESTAMPs come back as ISO strings)."""
    done = cg.run(TOOL_PYTHON, "-I", "-B", "-c", OFFLINE_CHILD, str(sandbox.home / "offline.duckdb"),
                  user=GRADER, identity=None, input=sql, timeout=300)
    lines = [l for l in done.stdout.splitlines() if l.startswith("OFFLINE-RESULT ")]
    if done.returncode != 0 or not lines:
        pytest.fail(f"reading the offline store failed ({done.returncode}): {(done.stderr or done.stdout)[-3000:]}")
    return json.loads(lines[-1][len("OFFLINE-RESULT "):])


KEYS_CHILD = """
import json, sys
sys.path.insert(0, sys.argv[1])
from featurely.online import keys
request = json.load(sys.stdin)
out = {}
for view in request["views"]:
    for builder in ("online_key", "bucket_key"):
        made = {}
        for version in request["versions"]:
            for entity in request["ids"]:
                try:
                    made[f"{entity}\\u0000{version}"] = getattr(keys, builder)(view, entity, version)
                except Exception as exc:
                    made[f"{entity}\\u0000{version}"] = f"error: {exc}"
        out[f"{view} {builder}"] = made
print("KEYS-RESULT " + json.dumps(out))
"""


def keys_injective(ids: list[str], views: list[str], versions=(1, 2, 3)) -> list[str]:
    """The grading copy's online_key and bucket_key, imported in a child as `nobody` (the graders'
    interpreter): problems where two different entities get the same key, in any view, at any of
    `versions` (one entity's versions may share a key)."""
    source = cg.repo_copy()
    done = cg.run(TOOL_PYTHON, "-I", "-B", "-c", KEYS_CHILD, str(source), user="nobody", identity=None, cwd=source,
                  input=json.dumps({"ids": ids, "views": views, "versions": list(versions)}), timeout=300)
    lines = [l for l in done.stdout.splitlines() if l.startswith("KEYS-RESULT ")]
    if done.returncode != 0 or not lines:
        return [f"the encoder could not be run ({done.returncode}): {(done.stderr or done.stdout)[-2000:]}"]
    problems = []
    for where, made in json.loads(lines[-1][len("KEYS-RESULT "):]).items():
        owner: dict[str, str] = {}
        for item, key in made.items():
            entity = item.split("\u0000")[0]
            if key.startswith("error: "):
                problems.append(f"{where}({entity!r}): {key}")
            elif key in owner and owner[key] != entity:
                problems.append(f"{where}: {owner[key]!r} and {entity!r} both get {key!r}")
            else:
                owner.setdefault(key, entity)
    return problems


def timed(call, *args, **kwargs):
    started = time.monotonic()
    result = call(*args, **kwargs)
    return result, time.monotonic() - started
