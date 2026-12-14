"""Ops on shard sets, eval sets and mixtures."""

from __future__ import annotations

from nanolm.data import prep
from nanolm.eval import evalsets
from nanolm.jobs.ops import op
from nanolm.registry import db, records


@op
def build_set(ctx, *, source: str, batches: list[str], set_name: str | None = None, tokenizer: str | None = None,
              format: int | None = None) -> dict:  # noqa: A002 - the catalog's word
    """Build and register a shard set of ``source`` from raw drops."""
    return prep.build(source, batches, set_name=set_name, tokenizer=tokenizer, fmt=format, job=ctx.number,
                      register=True, log=ctx.log)


@op
def freeze_eval_set(ctx, *, domain: str, source: str, batches: list[str], version: int,
                    tokenizer: str | None = None) -> dict:
    return evalsets.freeze(domain, source, batches, version=version, job=ctx.number, tokenizer=tokenizer)


@op
def register_mixture(ctx, *, name: str, spec: dict, note: str = "") -> dict:
    """Register a new mixture. Every set it names must exist."""
    for set_name, weight in spec.items():
        records.shard_set(set_name)
        if float(weight) < 0:
            raise ValueError(f"{name}: negative weight for {set_name}")
    db.execute("INSERT INTO lm.mixtures (name, spec, created_by_job, note) VALUES (%s, %s::jsonb, %s, %s)",
               (name, db.jsonb({k: float(v) for k, v in spec.items()}), ctx.number, note))
    return {"mixture": name, "spec": spec}
