"""dh's command line.

    dh deploy --all | --component seeds|releases|warehouse|exports [--component ...]
    dh build [dbt build arguments]          dbt build, then the house tests that failed
    dh nightly [dbt build arguments]        what the scheduler runs every night (recorded in ops.runs)
    dh backfill [--fact NAME] [--from DAY] [--dry-run] [--force]
                                            re-derive an incremental fact over the landing window
    dh status                               the warehouse, its last runs, its facts, the landing, releases
    dh runs [--failed] [--kind KIND] [-n N] ops.runs
    dh releases                             the release ledger and the steps still to apply
    dh diff <warehouse-a> <warehouse-b> <schema.relation> [--columns "a, b"]
    dh sql "<SQL>" [--drops] [--limit N]    a read-only query on the warehouse (or on the drops)
    dh drops ls [<vendor>[/<feed>]]
    dh drops head <vendor>/<feed> [--dt YYYY-MM-DD] [-n N]
    dh drops mirror --to <dir>
    dh dev-warehouse [--to PATH]            a warehouse built from nothing, for development
    dh test [--unit|--data|--tools] [--model M ...] [--children] [--changed] [-- dbt args]
                                            the project's tests, chosen by what you change
    dh lineage <name> [--up] [--down] [--depth N] [--column C] [--paths]
                                            what a model reads and everything that reads it
    dh explain <name> [--sql]               one page on a model, source, exposure or export
    dh freshness [--as-of DAY] [--source S] [--strict]
                                            have the feeds arrived, and has the warehouse caught up
    dh audit [<name>] [--all] [-n N]        the failing rows the tests stored in the audit schema
"""

from __future__ import annotations

import argparse
import sys

from . import backfill, build, deploy, dev, drops, ops, release, sql


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["build"]:
        return build.run(argv[1:])
    if argv[:1] == ["nightly"]:
        return build.nightly(argv[1:])
    if argv[:1] == ["test"]:
        from . import testrun
        return testrun.main(argv[1:])
    parser = argparse.ArgumentParser(prog="dh", description="Deploy, build and query the warehouse.")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("deploy", help="deploy the warehouse (the platform's entry point)")
    p.add_argument("--all", action="store_true", help="every component, in order")
    p.add_argument("--component", action="append", choices=deploy.ORDER, default=[], help="one component (repeatable)")
    p.set_defaults(func=lambda a: deploy.run(a.all, a.component))
    sub.add_parser("build", help="dbt build, then the house tests' failures (dbt arguments pass through)")
    sub.add_parser("nightly", help="the nightly run (dbt build, recorded in ops.runs)")
    p = sub.add_parser("backfill", help="re-derive an incremental fact over the landing window")
    p.add_argument("--fact", default="fct_product_events")
    p.add_argument("--from", dest="start", help="first day to re-derive (default: the landing window's first)")
    p.add_argument("--dry-run", action="store_true", help="say what it would do; change nothing")
    p.add_argument("--force", action="store_true", help="skip the shrink guard")
    p.set_defaults(func=lambda a: backfill.run(a.fact, a.start, a.dry_run, a.force))
    p = sub.add_parser("status", help="the warehouse, its last runs, its facts, the landing and releases")
    p.set_defaults(func=lambda a: ops.status())
    p = sub.add_parser("runs", help="the runs recorded in ops.runs")
    p.add_argument("--failed", action="store_true")
    p.add_argument("--kind", choices=["nightly", "backfill", "deploy"])
    p.add_argument("-n", type=int, default=30)
    p.set_defaults(func=lambda a: ops.runs(a.failed, a.kind, a.n))
    p = sub.add_parser("releases", help="the release ledger and the steps still to apply")
    p.set_defaults(func=lambda a: release.show())
    p = sub.add_parser("diff", help="rows one warehouse has that the other has not (multiset)")
    p.add_argument("a")
    p.add_argument("b")
    p.add_argument("relation")
    p.add_argument("--columns")
    p.add_argument("-n", type=int, default=20)
    p.set_defaults(func=lambda a: ops.diff(a.a, a.b, a.relation, a.columns, a.n))
    p = sub.add_parser("sql", help="a read-only query")
    p.add_argument("query")
    p.add_argument("--drops", action="store_true", help="query the drop and close roots instead of the warehouse")
    p.add_argument("--limit", type=int, default=200)
    p.set_defaults(func=lambda a: sql.run(a.query, a.drops, a.limit))
    p = sub.add_parser("drops", help="the vendors' files")
    dsub = p.add_subparsers(dest="action", required=True)
    q = dsub.add_parser("ls")
    q.add_argument("what", nargs="?", default="")
    q.set_defaults(func=lambda a: drops.ls(a.what))
    q = dsub.add_parser("head")
    q.add_argument("feed")
    q.add_argument("--dt")
    q.add_argument("-n", type=int, default=10)
    q.set_defaults(func=lambda a: drops.head(a.feed, a.dt, a.n))
    q = dsub.add_parser("mirror")
    q.add_argument("--to", required=True)
    q.set_defaults(func=lambda a: drops.mirror(a.to))
    p = sub.add_parser("dev-warehouse", help="a warehouse built from nothing, for development")
    p.add_argument("--to", default=".sandbox/dev/duckhouse.duckdb")
    p.set_defaults(func=lambda a: dev.run(a.to))
    # The data-quality tools (ADR 0014), imported when used.
    sub.add_parser("test", help="the project's tests, chosen by what you change (dh test --help)")
    p = sub.add_parser("lineage", help="what a model reads and everything that reads it, to exposures and exports")
    p.add_argument("name", help="a model, seed, source (<source>.<table>) or exposure")
    p.add_argument("--up", action="store_true", help="every level up")
    p.add_argument("--down", action="store_true", help="every level down (or --depth levels)")
    p.add_argument("--depth", type=int, help="levels to walk")
    p.add_argument("--column", help="only readers that name this column, followed while they pass it on")
    p.add_argument("--paths", action="store_true", help="the files alone, one per line")
    p.set_defaults(func=lambda a: _lineage(a))
    p = sub.add_parser("explain", help="one page on a model, source, exposure or export")
    p.add_argument("name")
    p.add_argument("--sql", action="store_true", help="also where the compiled SQL is")
    p.set_defaults(func=lambda a: _explain(a))
    p = sub.add_parser("freshness", help="have the feeds arrived (as of the business date), has the warehouse caught up")
    p.add_argument("--as-of", dest="as_of", help="measure against this day (default: the business date)")
    p.add_argument("--source", help="one source, <source>.<table>")
    p.add_argument("--strict", action="store_true", help="exit 1 on a warning too")
    p.add_argument("--warn", type=int, help="warn after this many days (overrides the policy)")
    p.add_argument("--error", type=int, help="error after this many days (overrides the policy)")
    p.set_defaults(func=lambda a: _freshness(a))
    p = sub.add_parser("audit", help="the failing rows the tests stored in the audit schema")
    p.add_argument("name", nargs="?", help="a test, model or relation name (or part of one): print its rows")
    p.add_argument("--all", action="store_true", help="every relation, empty and stale ones too")
    p.add_argument("-n", type=int, default=20)
    p.set_defaults(func=lambda a: _audit(a))
    args = parser.parse_args(argv)
    return args.func(args)


def _lineage(a) -> int:
    from . import lineage
    return lineage.run(a.name, a.up, a.down, a.depth, a.column, a.paths)


def _explain(a) -> int:
    from . import explain
    return explain.run(a.name, a.sql)


def _freshness(a) -> int:
    from . import freshness
    return freshness.run(a.as_of, a.source, a.strict, a.warn, a.error)


def _audit(a) -> int:
    from . import audit
    return audit.run(a.name, a.all, a.n)
