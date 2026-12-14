"""Frozen eval sets (ADR 0004).

An eval set is drawn once, by the split rule, from a source's raw drops through the same prep
stages as training data, and frozen by name and version: ``ev-<domain>@<n>``. Its members (keys and
token ids) are one artifact; neither the artifact nor the row ever changes. Contamination is
decided by identity: a train set never holds a member's document.
"""

from __future__ import annotations

from nanolm.data import prep, shards_v2
from nanolm.registry import artifacts, db, records
from nanolm.tok import versions


class FrozenError(RuntimeError):
    pass


def members(name: str) -> list[dict]:
    return shards_v2.read(artifacts.get(records.eval_set(name)["artifact"]))


def member_keys(name: str) -> list[str]:
    return [d["key"] for d in members(name)]


def freeze(domain: str, source: str, batches: list[str], *, version: int, job: int, tokenizer: str | None = None,
           source_set: str | None = None) -> dict:
    """Draw and freeze ``ev-<domain>@<version>``; refuses a name that exists."""
    name = f"ev-{domain}@{version}"
    if db.one("SELECT 1 AS x FROM lm.eval_sets WHERE name = %s", (name,)):
        raise FrozenError(f"eval set {name} is frozen; a new draw is a new version")
    tokenizer = tokenizer or prep.DEFAULT_TOKENIZER
    docs = prep.adapt(source, batches)
    _, evals = prep.select(source, docs)
    evals.sort(key=lambda d: d.key)
    encoded = prep.tokenize(evals, versions.load(tokenizer))
    blob = shards_v2.write(encoded, tokenizer)
    sha = artifacts.put(blob, "evalset", parents=[records.tokenizer(tokenizer)["artifact"]], built_by_job=job,
                        meta={"eval_set": name})
    db.execute("""INSERT INTO lm.eval_sets (name, domain, version, source_set, artifact, tokenizer, n_members,
                                           built_by_job)
                  VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
               (name, domain, version, source_set or source, sha, tokenizer, len(encoded), job))
    return {"eval_set": name, "members": len(encoded), "artifact": sha}
