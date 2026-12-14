"""Tokenizer versions as registered (ADR 0003).

A version is immutable: its artifact (merges, normaliser, specials) never changes. A new version
is a new row with its parent named. ``load("tok-v2")`` returns the tokenizer the registry holds.
"""

from __future__ import annotations

from functools import lru_cache

from nanolm.registry import artifacts, records
from nanolm.tok.bpe import Tokenizer


@lru_cache(maxsize=None)
def load(name: str) -> Tokenizer:
    row = records.tokenizer(name)
    return Tokenizer.from_json(artifacts.get(row["artifact"]))


def ancestors(name: str) -> list[str]:
    out, current = [], records.tokenizer(name)["parent"]
    while current:
        out.append(current)
        current = records.tokenizer(current)["parent"]
    return out


def register(tok: Tokenizer, *, parent: str | None, job: int, sources: list[str] | None = None) -> str:
    """Store ``tok`` as an artifact and register the version; returns the artifact's sha256."""
    parents = []
    if parent:
        parents.append(records.tokenizer(parent)["artifact"])
    sha = artifacts.put(tok.to_json(), "tokenizer", parents=parents, built_by_job=job,
                        meta={"name": tok.name, "sources": sources or []})
    from nanolm.registry import db
    db.execute("""INSERT INTO lm.tokenizers (name, parent, artifact, base_vocab, specials, normaliser, built_by_job)
                  VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s)""",
               (tok.name, parent, sha, tok.base_vocab, db.jsonb(tok.specials), tok.normaliser, job))
    load.cache_clear()
    return sha
