"""Ops on eval results and slots."""

from __future__ import annotations

from nanolm.eval import promotion, results, suite
from nanolm.jobs.ops import op
from nanolm.registry import db, records


@op
def run_eval(ctx, *, checkpoint: str, domains: list[str] | None = None) -> dict:
    rows = suite.run(checkpoint, domains, log=ctx.log)
    return {"checkpoint": checkpoint, "results": len(rows)}


@op
def flag_results(ctx, *, checkpoints: list[str], flag: str, domain: str | None = None) -> dict:
    """Flag every result of the named checkpoints (optionally of one domain)."""
    ids = []
    for name in checkpoints:
        ckpt = records.checkpoint(name)["name"]
        ids += [r["id"] for r in records.eval_results(ckpt, domain)]
    n = results.flag(ids, flag)
    return {"flagged": n}


@op
def set_slot(ctx, *, slot: str, checkpoint: str, template: str | None = None) -> dict:
    promotion.promote(checkpoint, slot, template=template)
    return {"slot": slot, "checkpoint": records.checkpoint(checkpoint)["name"]}
