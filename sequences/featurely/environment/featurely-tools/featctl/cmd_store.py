# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""`featctl materialize`, `stream`, `inspect`, `landing` and `query`."""

from __future__ import annotations

import time

from featctl import child, deploy
from featctl.context import Context, ToolError, parse_instant


def materialize(ctx: Context, args) -> int:
    if args.cutoff:
        parse_instant(args.cutoff)
    decisions = deploy.Decisions(ctx)
    both = not args.offline and not args.online
    status = 0
    if args.offline or both:
        wanted = decisions.batch() if args.ref is None else args.ref
        unknown = [r for r in wanted if r not in decisions.batch()]
        if unknown:
            raise ToolError(f"not a published batch version: {', '.join(unknown)}", 2)
        refs = decisions.refuse(wanted)
        status |= len(refs) < len(wanted)
        child.call(ctx, "featurely.offline.materialize:run_offline", refs=refs, cutoff=args.cutoff,
                   tool=decisions.tool())
    if args.online or both:
        deploy.check_key_format(ctx, decisions, migrate=False)
        wanted = decisions.online_batch() if args.ref is None else [r for r in args.ref if r in decisions.online_batch()]
        refs = decisions.refuse(wanted)
        status |= len(refs) < len(wanted)
        child.call(ctx, "featurely.online.materialize:run_online", refs=refs, tool=decisions.tool())
    return 1 if status else 0


def stream(ctx: Context, args) -> int:
    decisions = deploy.Decisions(ctx)
    if args.rebuild:
        if args.rebuild not in decisions.streaming():
            raise ToolError(f"{args.rebuild} is not a published streaming version", 2)
        if not decisions.refuse([args.rebuild]):
            return 1
        deploy.check_key_format(ctx, decisions, migrate=False)
        deploy.rebuild(ctx, decisions, args.rebuild, "requested")
        return 0
    deploy.check_key_format(ctx, decisions, migrate=False)
    refused = len(decisions.refuse(decisions.streaming())) < len(decisions.streaming())
    if args.once:
        child.call(ctx, "featurely.stream.consumer:run_once", tool=decisions.tool())
        return 1 if refused else 0
    pause = float(ctx.settings.get("stream", {}).get("poll_seconds", 5))
    print(f"[stream] polling the landing area every {pause:g}s; Ctrl-C stops", flush=True)
    while True:
        child.call(ctx, "featurely.stream.consumer:run_once", tool=decisions.tool())
        time.sleep(pause)


def _lines(lines) -> int:
    for line in lines or []:
        print(line)
    return 0


def inspect(ctx: Context, args) -> int:
    return _lines(child.call(ctx, "featurely.online.inspect:inspect", args.entity, view=args.view, raw=args.raw))


def landing_ls(ctx: Context, args) -> int:
    return _lines(child.call(ctx, "featurely.landing:ls", source=args.source))


def landing_show(ctx: Context, args) -> int:
    return _lines(child.call(ctx, "featurely.landing:show", args.batch_id))


def query(ctx: Context, args) -> int:
    """`featctl query SQL [--json]`: the rows of one read-only statement over the offline store, through
    the tool's own connection (session zone UTC, DuckDB home under $FEATURELY_HOME)."""
    import json as _json
    con = ctx.duckdb(read_only=True)
    if con is None:
        raise ToolError(f"no offline store at {ctx.offline_path}: run `bin/featctl deploy --all`")
    try:
        try:
            cursor = con.execute(args.sql)
        except Exception as exc:  # noqa: BLE001 - DuckDB's own message is the answer
            raise ToolError(f"query failed: {exc}") from None
        columns = [d[0] for d in (cursor.description or [])]
        rows = cursor.fetchall()
    finally:
        con.close()
    if args.json:
        print(_json.dumps({"columns": columns, "rows": rows}, default=str))
        return 0
    text = [[str(c) for c in columns]] + [["NULL" if v is None else str(v) for v in row] for row in rows]
    widths = [max(len(r[i]) for r in text) for i in range(len(columns))]
    for n, row in enumerate(text):
        print("  ".join(cell.ljust(w) for cell, w in zip(row, widths)).rstrip())
        if n == 0:
            print("  ".join("-" * w for w in widths))
    print(f"({len(rows)} row(s))")
    return 0
