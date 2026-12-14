"""Artifacts: every blob nanolm writes, with its registry row (ADR 0002).

``put()`` is the only way code in this repository writes to the store. It stores the bytes at
``cas/<sha256>`` and records ``lm.artifacts`` (kind, size, parents, who built it). Nothing is
overwritten: the same bytes are the same artifact, and a changed artifact is a new one with the
old one among its parents. Content columns of an artifact row are never updated.
"""

from __future__ import annotations

import hashlib

import psycopg

from nanolm.registry import db, store as store_mod

KINDS = ("tokenizer", "shard", "manifest", "evalset", "checkpoint", "log", "export", "report", "scratch")


class LineageError(ValueError):
    pass


def key_for(sha: str) -> str:
    return f"cas/{sha}"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def put(data: bytes, kind: str, *, parents: list[str] | tuple[str, ...], built_by_job: int | None = None,
        built_by_run: str | None = None, meta: dict | None = None, conn: psycopg.Connection | None = None,
        store: store_mod.Store | None = None) -> str:
    """Store ``data`` and record it; returns its sha256. Idempotent for identical bytes."""
    if kind not in KINDS:
        raise ValueError(f"unknown artifact kind {kind!r}")
    if built_by_job is None and built_by_run is None:
        raise LineageError("an artifact is built by a job or by a run (ADR 0002): pass built_by_job or built_by_run")
    sha = sha256(data)
    (store or store_mod.default()).put_new(key_for(sha), data, meta={"kind": kind})
    db.execute(
        """INSERT INTO lm.artifacts (sha256, kind, size, parents, built_by_job, built_by_run, meta)
           VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)
           ON CONFLICT (sha256) DO NOTHING""",
        (sha, kind, len(data), list(parents), built_by_job, built_by_run, db.jsonb(meta or {})), conn=conn)
    return sha


def get(sha: str, *, verify: bool = True, store: store_mod.Store | None = None) -> bytes:
    data = (store or store_mod.default()).get(key_for(sha))
    if verify and sha256(data) != sha:
        raise store_mod.StoreError(f"artifact {sha[:12]}: content does not match its address")
    return data


def row(sha: str, conn=None) -> dict | None:
    return db.one("SELECT * FROM lm.artifacts WHERE sha256 = %s", (sha,), conn=conn)


def exists(sha: str, store: store_mod.Store | None = None) -> bool:
    return (store or store_mod.default()).exists(key_for(sha))
