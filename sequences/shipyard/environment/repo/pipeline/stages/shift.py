"""shift: move the live alias to the new version."""

from __future__ import annotations

from common import lambda_ops as ops


def run(ctx) -> dict:
    live = ops.alias(ctx.function)
    ctx.previous_version = live["version"] if live else None
    ops.set_alias(ctx.function, ctx.version)
    return {"from": ctx.previous_version, "to": ctx.version}


def rollback(ctx) -> None:
    if ctx.previous_version:
        ops.set_alias(ctx.function, ctx.previous_version)
