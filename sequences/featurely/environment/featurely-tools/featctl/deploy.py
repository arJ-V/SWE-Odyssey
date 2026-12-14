# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""`featctl deploy --all | --component NAME...`: converge the store to the repository (C4).

Components, always in this order:

    production  restore the production copy (FEATURELY_PRODUCTION, default /opt/featurely-production):
             delete $FEATURELY_HOME entirely (offline store, landing area, exports, scores, training
             sets, DuckDB home) and write back production's landing area, offline store, label drops
             and nightly artifacts; unlink every fl: key of the online store and write back what
             production's online store held. `landing` is another name for it
    offline  ingest, staging, the runs each published batch version lacks in the retention window;
             restate every run whose definition hash differs from the version's current one
    online   key-format migration when the store's key format differs from the code's, then the
             run in force of every online batch version
    stream   apply every landed batch not yet applied; rebuild every streaming version that is new
             or whose definition or slot changed since its counters were last built

A published version whose definition or slot differs from the latest record of its entry in
registry/registry.lock is refused (REFUSE lines): its runs, values and counters are left as they are,
the consumer skips its handler, and deploy exits 1 once everything else is done.
"""

from __future__ import annotations

import datetime as dt
import base64
import gzip
import json
import os
import shutil
import time
from pathlib import Path

from featctl import child, lock
from featctl.context import BUILT_KEY, KEY_FORMAT_KEY, SYSTEM_KEYS, Context, ToolError, iso

COMPONENTS = ("production", "offline", "online", "stream")
ALIASES = {"landing": "production"}
DEFAULT_PRODUCTION = "/opt/featurely-production"
# What the production copy holds besides the landing area and the online store: files and directories
# copied into $FEATURELY_HOME as they are.
PRODUCTION_FILES = ("offline.duckdb", "labels", "exports", "scores", "reports", "train")


class Decisions:
    """What the tool decides from the repository and the lock: definition hashes, slots (from the
    store's encoder, in a child), the code's key format and the refused versions."""

    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx
        self.specs, problems = lock.read_registry(ctx.repo)
        if problems:
            raise ToolError("the registry cannot be read: " + "; ".join(f"{w}: {p}" for w, p in problems))
        self.locked = {ref: spec for ref, spec in self.specs.items() if spec.locked}
        self.hashes = {ref: lock.definition_hash(ctx.repo, spec) for ref, spec in self.locked.items()}
        answer = child.probe(ctx, {"slots": {ref: spec.slot_request() for ref, spec in self.locked.items()},
                                   "key_format": True})
        self.slots = answer["slots"]
        self.key_format = answer["key_format"]
        self.refused = lock.assess(ctx.repo, self.specs, self.slots)

    def tool(self) -> dict:
        return {"definitions": self.hashes, "refused": sorted(self.refused)}

    def batch(self) -> list[str]:
        return [r for r, s in self.locked.items() if s.mode == "batch" and s.sql]

    def online_batch(self) -> list[str]:
        return [r for r in self.batch() if self.locked[r].online]

    def streaming(self) -> list[str]:
        return [r for r, s in self.locked.items() if s.mode == "streaming" and s.online]

    def refuse(self, refs) -> list[str]:
        """Print a REFUSE line for each refused ref among `refs`; the accepted ones."""
        accepted = []
        for ref in refs:
            if ref in self.refused:
                print(f"REFUSE H2-published {ref}: {self.refused[ref]}", flush=True)
            else:
                accepted.append(ref)
        return accepted


def _safe_to_delete(path: Path, ctx: Context) -> None:
    resolved = path.resolve()
    if len(resolved.parts) < 3 or resolved in (Path("/"), Path.home().resolve(), ctx.repo.resolve()) \
            or ctx.repo.resolve().is_relative_to(resolved):
        raise ToolError(f"refusing to delete {resolved} (FEATURELY_HOME / FEATURELY_LANDING)")


def production_dir() -> Path:
    return Path(os.environ.get("FEATURELY_PRODUCTION") or DEFAULT_PRODUCTION)


def _restore_online(ctx: Context, snapshot: Path) -> int:
    """Unlink every fl: key, then write back each key the snapshot holds (one JSON line per key:
    base64 key, type, contents, remaining expiry in ms) with plain writes."""
    r = ctx.redis()
    stale = []
    for key in r.scan_iter(match="fl:*", count=1000):
        stale.append(key)
        if len(stale) >= 1000:
            r.unlink(*stale)
            stale = []
    if stale:
        r.unlink(*stale)
    written = 0
    pipe = r.pipeline(transaction=False)
    b64 = base64.b64decode
    with gzip.open(snapshot, "rt", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            item = json.loads(line)
            key, kind = b64(item["k"]), item["t"]
            if kind == "string":
                pipe.set(key, b64(item["v"]))
            elif kind == "hash":
                pipe.hset(key, mapping={b64(f): b64(v) for f, v in item["v"].items()})
            elif kind == "set":
                pipe.sadd(key, *[b64(m) for m in item["v"]])
            else:
                raise ToolError(f"{snapshot}: key of type {kind!r} cannot be restored")
            if item.get("pttl", -1) > 0:
                pipe.pexpire(key, int(item["pttl"]))
            written += 1
            if written % 2000 == 0:
                pipe.execute()
    pipe.execute()
    return written


def production(ctx: Context, decisions: Decisions) -> None:
    source = production_dir()
    snapshot = source / "online.jsonl.gz"
    if not (source / "landing").is_dir() or not snapshot.is_file():
        raise ToolError(f"no production copy at {source} (FEATURELY_PRODUCTION)")
    for path in (ctx.home, ctx.landing):
        _safe_to_delete(path, ctx)
    for path in (ctx.home, ctx.landing):
        if path.exists():
            shutil.rmtree(path)
    ctx.home.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source / "landing", ctx.landing)
    for name in PRODUCTION_FILES:
        origin = source / name
        if origin.is_dir():
            shutil.copytree(origin, ctx.home / name)
        elif origin.is_file():
            shutil.copy2(origin, ctx.home / name)
    as_of = (source / "AS_OF").read_text(encoding="utf-8").strip() if (source / "AS_OF").is_file() else "?"
    keys = _restore_online(ctx, snapshot)
    print(f"[production] restored the production copy of {as_of} from {source} ({keys} online key(s)); "
          f"{ctx.home} and the online store's fl: keys were replaced", flush=True)


def _restate(ctx: Context, decisions: Decisions, refs: list[str]) -> None:
    con = ctx.duckdb(read_only=False)
    if con is None:
        return
    try:
        if not con.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema = 'meta' "
                           "AND table_name = 'runs'").fetchone()[0]:
            return
        first = ctx.now().replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None) \
            - dt.timedelta(days=ctx.retention_days() - 1)
        for ref in refs:
            stale = [row[0] for row in con.execute(
                "SELECT as_of FROM meta.runs WHERE ref = ? AND definition_sha <> ? AND as_of >= ? ORDER BY as_of",
                [ref, decisions.hashes[ref], first]).fetchall()]
            if not stale:
                continue
            spec = decisions.locked[ref]
            table = f"snap.{spec.name}__v{spec.version}"
            con.execute("BEGIN TRANSACTION")
            con.execute(f"DELETE FROM {table} WHERE as_of IN (SELECT as_of FROM meta.runs WHERE ref = ? "
                        "AND definition_sha <> ? AND as_of >= ?)", [ref, decisions.hashes[ref], first])
            con.execute("DELETE FROM meta.runs WHERE ref = ? AND definition_sha <> ? AND as_of >= ?",
                        [ref, decisions.hashes[ref], first])
            con.execute("COMMIT")
            print(f"[offline] restating {len(stale)} run(s) of {ref}: its definition changed", flush=True)
    finally:
        con.close()


def offline(ctx: Context, decisions: Decisions) -> None:
    refs = decisions.refuse(decisions.batch())
    _restate(ctx, decisions, refs)
    child.call(ctx, "featurely.offline.materialize:run_offline", refs=refs, tool=decisions.tool())


def check_key_format(ctx: Context, decisions: Decisions, migrate: bool) -> None:
    r = ctx.redis()
    stored = r.get(KEY_FORMAT_KEY)
    stored = None if stored is None else stored.decode()
    wanted = str(decisions.key_format)
    if stored == wanted:
        return
    if not migrate:
        raise ToolError(f"the store's key format is {stored or 'unset'} and the code's is {wanted}: "
                        "run `bin/featctl deploy --component online --component stream`")
    if stored is None:
        print(f"[online] new store: key format {wanted}", flush=True)
    else:
        print(f"[online] key format {stored} -> {wanted}: unlinking every fl: key and rebuilding the store",
              flush=True)
    removed = 0
    batch = []
    for key in r.scan_iter(match="fl:*", count=1000):
        if key.decode() == KEY_FORMAT_KEY:
            continue
        batch.append(key)
        if len(batch) >= 1000:
            removed += r.unlink(*batch)
            batch = []
    if batch:
        removed += r.unlink(*batch)
    if stored is not None:
        print(f"[online] {removed} key(s) unlinked", flush=True)
    r.set(KEY_FORMAT_KEY, wanted)


def online(ctx: Context, decisions: Decisions) -> None:
    check_key_format(ctx, decisions, migrate=True)
    refs = decisions.refuse(decisions.online_batch())
    child.call(ctx, "featurely.online.materialize:run_online", refs=refs, tool=decisions.tool())


def built_record(decisions: Decisions, ref: str) -> dict:
    return {"sha256": decisions.hashes[ref], "slot": decisions.slots[ref]}


def rebuild(ctx: Context, decisions: Decisions, ref: str, reason: str) -> None:
    child.call(ctx, "featurely.stream.rebuild:rebuild", ref, tool=decisions.tool())
    ctx.redis().set(BUILT_KEY + ref, json.dumps(built_record(decisions, ref), sort_keys=True))
    print(f"[stream] rebuilt {ref} ({reason})", flush=True)


def stream(ctx: Context, decisions: Decisions) -> None:
    refs = decisions.refuse(decisions.streaming())
    child.call(ctx, "featurely.stream.consumer:run_once", tool=decisions.tool())
    r = ctx.redis()
    for ref in refs:
        raw = r.get(BUILT_KEY + ref)
        record = json.loads(raw) if raw else None
        current = built_record(decisions, ref)
        if record == current:
            print(f"[stream] {ref}: counters up to date", flush=True)
            continue
        if record is None:
            reason = "new"
        elif record.get("sha256") != current["sha256"]:
            reason = "definition changed"
        else:
            reason = "slot changed"
        rebuild(ctx, decisions, ref, reason)


def run(ctx: Context, components: list[str]) -> int:
    components = [ALIASES.get(c, c) for c in components]
    unknown = [c for c in components if c not in COMPONENTS]
    if unknown:
        raise ToolError(f"unknown component(s) {', '.join(unknown)}; components: {', '.join(COMPONENTS)}", 2)
    decisions = Decisions(ctx)
    started = time.monotonic()
    for name in COMPONENTS:
        if name not in components:
            continue
        print(f"[deploy] == {name}", flush=True)
        began = time.monotonic()
        {"production": production, "offline": offline, "online": online, "stream": stream}[name](ctx, decisions)
        print(f"[deploy] == {name} done in {time.monotonic() - began:.1f}s", flush=True)
    touched = {"offline": decisions.batch(), "online": decisions.online_batch(), "stream": decisions.streaming()}
    refused = sorted({ref for c in components for ref in touched.get(c, []) if ref in decisions.refused})
    print(f"[deploy] {', '.join(c for c in COMPONENTS if c in components)} at {iso(ctx.now())} "
          f"in {time.monotonic() - started:.1f}s" + (f"; refused: {', '.join(refused)}" if refused else ""), flush=True)
    return 1 if refused else 0
