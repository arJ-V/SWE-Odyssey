# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""`featctl validate [--json] [--rule ID]`: the house rules over the repository (gate/)."""

from __future__ import annotations

from featctl.context import Context


def validate(ctx: Context, args) -> int:
    from gate import engine
    return engine.run(ctx.repo, as_json=args.json, only=args.rule, context=ctx)
