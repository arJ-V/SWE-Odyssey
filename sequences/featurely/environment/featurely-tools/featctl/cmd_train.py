# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""`featctl build-train-set` and `featctl parity-check` (ADR 0006)."""

from __future__ import annotations

import os

from featctl import child
from featctl.context import Context, ToolError, parse_instant


def build_train_set(ctx: Context, args) -> int:
    refs = [r.strip() for r in args.refs.split(",") if r.strip()]
    if not refs:
        raise ToolError("--refs names no feature version", 2)
    child.call(ctx, "featurely.training.build:build", os.path.abspath(args.labels), refs,
               os.path.abspath(args.out), args.format)
    return 0


def parity_check(ctx: Context, args) -> int:
    if args.at:
        parse_instant(args.at)
    if args.sample is not None and args.sample < 1:
        raise ToolError("--sample must be at least 1", 2)
    report = child.call(ctx, "featurely.parity:check", at=args.at, sample=args.sample, refs=args.ref)
    for line in report.get("lines", []):
        print(line)
    return 1 if report.get("mismatched") else 0
