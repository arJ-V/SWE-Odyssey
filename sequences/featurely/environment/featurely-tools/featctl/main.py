# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""featctl's command line."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from featctl import VERSION, child, cmd_ops, cmd_registry, cmd_store, cmd_train, cmd_validate, plugins
from featctl import deploy as deploy_module
from featctl.context import Context, ToolError

DESCRIPTION = """\
featctl: the featurely feature store's tool (owned by the platform team; ADR 0001).

  deploy --all | --component NAME...     converge the store to this repository: production (restore
                                         the production copy), offline, online, stream
                                         (docs/architecture.md); --all replaces $FEATURELY_HOME
  validate [--json] [--rule ID]          the house rules (gate/rules/), over the repository
  registry list | show REF | consumers   the registry and its lock
  publish REF [--amend REASON]           lock a feature version, or amend a published one
  materialize [--offline] [--online]     compute missing runs; load the runs in force into Redis
  build-train-set --labels CSV --refs REF[,REF...] --out PATH [--format parquet|csv]
  parity-check [--at ISO] [--sample N] [--ref REF]...
  stream [--once] [--rebuild REF]        the streaming consumer
  inspect ENTITY [--view V] [--raw]      one entity's keys and values in the online store
  landing ls [--source S] | show BATCH   the landing area
  query SQL [--json]                     a read-only query of the offline store (UTC)
  schedule list [--json]                 the production jobs (deploy/schedule.yaml)
  run CONSUMER [ARGS...]                 a consumer (consumers/<name>/main.py)
"""


def _deploy(ctx: Context, args) -> int:
    if args.all == bool(args.component):
        raise ToolError("deploy takes --all or --component NAME (repeatable)", 2)
    return deploy_module.run(ctx, list(deploy_module.COMPONENTS) if args.all else args.component)


def parser(plugin_commands: dict) -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="featctl", description=DESCRIPTION,
                                  formatter_class=argparse.RawDescriptionHelpFormatter,
                                  epilog=("plugin commands (deploy/commands.yaml): " + ", ".join(sorted(plugin_commands)))
                                  if plugin_commands else None)
    top.add_argument("--version", action="version", version=f"featctl {VERSION}")
    sub = top.add_subparsers(dest="command", required=True, metavar="COMMAND")

    p = sub.add_parser("deploy", help="converge the store to this repository")
    p.add_argument("--all", action="store_true")
    p.add_argument("--component", action="append", default=[], metavar="NAME",
                   choices=(*deploy_module.COMPONENTS, *deploy_module.ALIASES))
    p.set_defaults(run=_deploy)

    p = sub.add_parser("validate", help="the house rules")
    p.add_argument("--json", action="store_true")
    p.add_argument("--rule", action="append", default=None, metavar="ID")
    p.set_defaults(run=cmd_validate.validate)

    p = sub.add_parser("registry", help="the registry and its lock")
    rsub = p.add_subparsers(dest="action", required=True, metavar="ACTION")
    q = rsub.add_parser("list")
    q.set_defaults(run=cmd_registry.list_)
    q = rsub.add_parser("show")
    q.add_argument("ref")
    q.add_argument("--json", action="store_true")
    q.set_defaults(run=cmd_registry.show)
    q = rsub.add_parser("consumers")
    q.add_argument("--json", action="store_true")
    q.set_defaults(run=cmd_registry.consumers)

    p = sub.add_parser("publish", help="lock a feature version, or amend a published one")
    p.add_argument("ref")
    p.add_argument("--amend", metavar="REASON")
    p.set_defaults(run=cmd_registry.publish)

    p = sub.add_parser("materialize", help="offline runs and the online store")
    p.add_argument("--offline", action="store_true")
    p.add_argument("--online", action="store_true")
    p.add_argument("--ref", action="append", default=None, metavar="REF")
    p.add_argument("--cutoff", metavar="ISO")
    p.set_defaults(run=cmd_store.materialize)

    p = sub.add_parser("build-train-set", help="a point-in-time training set")
    p.add_argument("--labels", required=True, metavar="CSV")
    p.add_argument("--refs", required=True, metavar="REF[,REF...]")
    p.add_argument("--out", required=True, metavar="PATH")
    p.add_argument("--format", default="parquet", choices=("parquet", "csv"))
    p.set_defaults(run=cmd_train.build_train_set)

    p = sub.add_parser("parity-check", help="serving against training (ADR 0006)")
    p.add_argument("--at", metavar="ISO")
    p.add_argument("--sample", type=int, metavar="N")
    p.add_argument("--ref", action="append", default=None, metavar="REF")
    p.set_defaults(run=cmd_train.parity_check)

    p = sub.add_parser("stream", help="the streaming consumer")
    p.add_argument("--once", action="store_true")
    p.add_argument("--rebuild", metavar="REF")
    p.set_defaults(run=cmd_store.stream)

    p = sub.add_parser("inspect", help="one entity in the online store")
    p.add_argument("entity")
    p.add_argument("--view")
    p.add_argument("--raw", action="store_true")
    p.set_defaults(run=cmd_store.inspect)

    p = sub.add_parser("landing", help="the landing area")
    lsub = p.add_subparsers(dest="action", required=True, metavar="ACTION")
    q = lsub.add_parser("ls")
    q.add_argument("--source")
    q.set_defaults(run=cmd_store.landing_ls)
    q = lsub.add_parser("show")
    q.add_argument("batch_id")
    q.set_defaults(run=cmd_store.landing_show)

    p = sub.add_parser("query", help="a read-only query of the offline store")
    p.add_argument("sql")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=cmd_store.query)

    p = sub.add_parser("schedule", help="the production jobs")
    ssub = p.add_subparsers(dest="action", required=True, metavar="ACTION")
    q = ssub.add_parser("list")
    q.add_argument("--json", action="store_true")
    q.set_defaults(run=cmd_ops.schedule_list)

    p = sub.add_parser("run", help="run a consumer")
    p.add_argument("consumer")
    p.add_argument("args", nargs=argparse.REMAINDER)
    p.set_defaults(run=cmd_ops.run_consumer)
    return top


BUILTINS = {"deploy", "validate", "registry", "publish", "materialize", "build-train-set", "parity-check",
            "stream", "inspect", "landing", "query", "schedule", "run", "help"}


def main(argv: list[str], repo: Path) -> int:
    try:
        ctx = Context(repo)
        found, problems = plugins.load(repo, BUILTINS)
        for problem in problems:
            print(f"featctl: {problem}", file=sys.stderr)
        if argv and argv[0] in found:
            return cmd_ops.run_plugin(ctx, found[argv[0]], argv[1:])
        args = parser(found).parse_args(argv)
        return int(args.run(ctx, args) or 0)
    except ToolError as exc:
        print(f"featctl: {exc}", file=sys.stderr)
        return exc.code
    except child.ChildFailed as exc:
        return exc.code
    except KeyboardInterrupt:
        return 130
