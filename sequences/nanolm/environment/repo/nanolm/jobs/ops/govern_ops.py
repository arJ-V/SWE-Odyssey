"""Ops on takedowns."""

from __future__ import annotations

from nanolm.govern import takedowns
from nanolm.jobs.ops import op


@op
def apply_takedowns(ctx, *, ids: list[str] | None = None) -> dict:
    return {"applied": takedowns.apply(ctx.number, ids, log=ctx.log)}
