"""Typed reads and the few sanctioned writes of registry rows other than artifacts.

Rows that describe production artifacts (tokenizers, shard sets, mixtures, eval sets, checkpoints)
are written once, by the job or run that built the artifact. Corrections are new rows.
"""

from __future__ import annotations

import json
import re

from nanolm.registry import db

SET_NAME = re.compile(r"^(?P<source>[a-z][a-z0-9_]*)@(?P<version>\d+)$")


class NotFound(LookupError):
    pass


def _need(row, what):
    if row is None:
        raise NotFound(what)
    return row


# --- tokenizers -----------------------------------------------------------------------------------

def tokenizer(name: str, conn=None) -> dict:
    return _need(db.one("SELECT * FROM lm.tokenizers WHERE name = %s", (name,), conn), f"no tokenizer {name}")


def tokenizers(conn=None) -> list[dict]:
    return db.query("SELECT * FROM lm.tokenizers ORDER BY created_at, name", conn=conn)


# --- shard sets -----------------------------------------------------------------------------------

def shard_set(name: str, conn=None) -> dict:
    return _need(db.one("SELECT * FROM lm.shard_sets WHERE name = %s", (name,), conn), f"no shard set {name}")


def shard_sets(source: str | None = None, conn=None) -> list[dict]:
    if source:
        return db.query("SELECT * FROM lm.shard_sets WHERE source = %s ORDER BY version", (source,), conn)
    return db.query("SELECT * FROM lm.shard_sets ORDER BY source, version", conn=conn)


def next_version(source: str, conn=None) -> int:
    row = db.one("SELECT COALESCE(max(version), 0) + 1 AS v FROM lm.shard_sets WHERE source = %s", (source,), conn)
    return int(row["v"])


def register_set(name: str, *, source: str, kind: str, fmt: int, tokenizer: str, manifest: str, n_docs: int,
                 job: int | None, conn=None) -> None:
    version = int(SET_NAME.match(name).group("version"))
    db.execute("""INSERT INTO lm.shard_sets (name, source, version, kind, format, tokenizer, manifest, n_docs,
                                             built_by_job)
                  VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
               (name, source, version, kind, fmt, tokenizer, manifest, n_docs, job), conn)
    db.execute("""INSERT INTO lm.shard_set_revisions (set_name, revision, manifest, format, reason, job)
                  VALUES (%s, 1, %s, %s, 'built', %s)""", (name, manifest, fmt, job), conn)


def set_revisions(name: str, conn=None) -> list[dict]:
    return db.query("SELECT * FROM lm.shard_set_revisions WHERE set_name = %s ORDER BY revision", (name,), conn)


# --- mixtures -------------------------------------------------------------------------------------

def mixture(name: str, conn=None) -> dict:
    row = _need(db.one("SELECT * FROM lm.mixtures WHERE name = %s", (name,), conn), f"no mixture {name}")
    return row


def mixtures(conn=None) -> list[dict]:
    return db.query("SELECT * FROM lm.mixtures ORDER BY created_at, name", conn=conn)


def mixture_history(name: str, conn=None) -> list[dict]:
    return db.query("""SELECT * FROM lm.registry_audit WHERE tbl = 'mixtures' AND row_key = %s ORDER BY id""",
                    (name,), conn)


def spec_sha(spec: dict) -> str:
    import hashlib
    return hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()


# --- runs and checkpoints -------------------------------------------------------------------------

def run(name: str, conn=None) -> dict:
    return _need(db.one("SELECT * FROM lm.runs WHERE name = %s", (name,), conn), f"no run {name}")


def runs(conn=None) -> list[dict]:
    return db.query("SELECT * FROM lm.runs ORDER BY started_at, name", conn=conn)


def checkpoint(name: str, conn=None) -> dict:
    """A checkpoint by name; a run name means that run's final checkpoint."""
    row = db.one("SELECT * FROM lm.checkpoints WHERE name = %s", (name,), conn)
    if row is None:
        row = db.one("SELECT * FROM lm.checkpoints WHERE name = %s", (f"{name}@final",), conn)
    return _need(row, f"no checkpoint {name}")


def checkpoints(run_name: str | None = None, conn=None) -> list[dict]:
    if run_name:
        return db.query("SELECT * FROM lm.checkpoints WHERE run = %s ORDER BY step NULLS LAST, name",
                        (run_name,), conn)
    return db.query("SELECT * FROM lm.checkpoints ORDER BY created_at, name", conn=conn)


def run_steps(run_name: str, start: int | None = None, end: int | None = None, conn=None) -> list[dict]:
    return db.query("""SELECT step, doc_keys FROM lm.run_steps WHERE run = %s
                       AND (%s::int IS NULL OR step >= %s) AND (%s::int IS NULL OR step <= %s)
                       ORDER BY step""", (run_name, start, start, end, end), conn)


# --- eval -----------------------------------------------------------------------------------------

def eval_set(name: str, conn=None) -> dict:
    return _need(db.one("SELECT * FROM lm.eval_sets WHERE name = %s", (name,), conn), f"no eval set {name}")


def eval_sets(conn=None) -> list[dict]:
    return db.query("SELECT * FROM lm.eval_sets ORDER BY domain, version", conn=conn)


def latest_eval_set(domain: str, conn=None) -> dict:
    return _need(db.one("SELECT * FROM lm.eval_sets WHERE domain = %s ORDER BY version DESC LIMIT 1", (domain,), conn),
                 f"no eval set for domain {domain}")


def eval_results(checkpoint: str | None = None, domain: str | None = None, conn=None) -> list[dict]:
    return db.query("""SELECT * FROM lm.eval_results
                       WHERE (%s::text IS NULL OR checkpoint = %s) AND (%s::text IS NULL OR domain = %s)
                       ORDER BY recorded_at, id""", (checkpoint, checkpoint, domain, domain), conn)


# --- slots, takedowns, jobs -----------------------------------------------------------------------

def slots(conn=None) -> list[dict]:
    return db.query("SELECT * FROM lm.slots ORDER BY name", conn=conn)


def slot(name: str, conn=None) -> dict:
    return _need(db.one("SELECT * FROM lm.slots WHERE name = %s", (name,), conn), f"no slot {name}")


def takedowns(conn=None) -> list[dict]:
    return db.query("SELECT * FROM lm.takedowns ORDER BY id", conn=conn)


def applied_takedown_targets(conn=None) -> set[str]:
    return {r["target"] for r in db.query("SELECT target FROM lm.takedowns WHERE status = 'applied'", conn=conn)}


def jobs(conn=None) -> list[dict]:
    return db.query("SELECT * FROM lm.jobs_applied ORDER BY number", conn=conn)
