"""planectl's command line (bin/planectl)."""

from __future__ import annotations

import argparse
import concurrent.futures
import dataclasses
import json
import shutil
import sys
import threading
import time
from pathlib import Path

from botocore.exceptions import BotoCoreError, ClientError

from gate import engine
from gate.engine import Finding
from planectl import FRESH_PARALLEL, MAX_PARALLEL, REPO, backend, commands, journal, migrate, nodestroy, plans, policy, registry
from planectl import stacks as stacks_mod
from planectl import tofu

DESCRIPTION = """\
planectl: plan, check and apply this repository's OpenTofu stacks.

A stack is named <env>/<service> (the directory stacks/<env>/<service>/). Every plan uses the state
backend planectl computes for the stack; `apply` applies the plan it just made, and only after the
policy gate (policies/) and, in a protected environment, the no-destroy gate (waivers/) passed.

commands:
  list [--json]                           stacks in apply order: state key, protection, after, modules
  plan <stack> [--json-out FILE]          plan one stack; nothing is applied
  plan --all --json-out-dir DIR           plan every stack, saving each plan's JSON as DIR/<env>-<service>.json
  apply <stack> | --affected | --all [--approve]
                                          plan, check and, with --approve, apply. --affected: the stacks a change
                                          since the repository's first commit can affect; --all: every stack
  policy-check <stack> [--plan-json FILE] the policy gate on a fresh plan, or on a saved plan JSON
  verify-no-destroy <stack> [--plan-json FILE]
                                          the no-destroy gate of a protected environment
  verify [--static] [--all] [--stack S]   the house rules: static rules, then plan, policies and no-destroy for
                                          each affected stack (--all: every stack), state provenance and pending
                                          migrations. --static: the static rules only (no AWS)
  migrate [--plan]                        run pending state migrations (migrations/); --plan: show them
  module publish <name> <version>         publish modules/<name>/<version> in modules/registry.lock
  tf <stack> -- <args>                    a read-only OpenTofu command with the stack's backend: state list,
                                          state show, state pull, show, output, providers, validate, graph, version

Plans, plan JSON and OpenTofu's data directories are kept in ~/.cache/planectl/<repository id>/, never
in the repository; `plan` prints where. Exit codes: 0 ok; 1 failed or refused; 2 usage; 3 apply
without --approve (nothing was applied).
"""

READ_ONLY = {"show", "output", "providers", "validate", "graph", "version"}
READ_ONLY_STATE = {"list", "show", "pull"}
_lock = threading.Lock()


def say(text: str = "", stream=None) -> None:
    with _lock:
        print(text, file=stream or sys.stdout, flush=True)


@dataclasses.dataclass
class Outcome:
    stack: stacks_mod.Stack
    lines: list[str] = dataclasses.field(default_factory=list)
    findings: list[Finding] = dataclasses.field(default_factory=list)
    plan: dict | None = None
    changed: bool = False
    error: str = ""
    code: int = 0
    run: tofu.StackRun | None = None

    def fail(self, message: str, detail: str = "") -> "Outcome":
        self.error, self.code = message, 1
        self.findings.append(Finding(rule="plan", where=self.stack.name, what=message))
        if detail.strip():
            self.lines.append(detail.rstrip())
        return self


# --- one stack -------------------------------------------------------------------------------------

def plan_stack(stack, work: Path, *, need_json: bool, show_text: bool) -> Outcome:
    out = Outcome(stack)
    out.lines.append(f"planectl: {stack.name} state {backend.state_url(stack)}")
    run = tofu.StackRun(stack, work)
    out.run = run
    done = run.init()
    if done.returncode != 0:
        return out.fail(f"tofu init failed: {tofu.first_error(done)}", done.stderr)
    done = run.plan()
    if done.returncode not in (0, 2):
        return out.fail(f"tofu plan failed: {tofu.first_error(done)}", (done.stdout + done.stderr)[-6000:])
    out.changed = done.returncode == 2
    if show_text:
        out.lines.append(done.stdout.rstrip())
    if need_json or out.changed:
        out.plan = run.show_json()
    return out


def check_stack(stack, out: Outcome, work: Path) -> None:
    """Policies on every plan with changes; the no-destroy gate in protected environments."""
    if out.plan is None or not out.changed or out.run is None:
        return
    for rule, address, message in policy.check(REPO, stack, out.run.plan_json_path, work):
        out.findings.append(Finding(rule=rule, where=stack.name, block=address, what=message))
    if stack.protected:
        for level, address, text in nodestroy.check(REPO, stack, out.plan):
            out.findings.append(Finding(rule=nodestroy.RULE, where=stack.name, block=address, what=text, level=level))


def apply_stack(stack, work: Path, *, approve: bool, pending: dict[str, list[str]]) -> Outcome:
    if stack.name in pending:
        out = Outcome(stack, lines=[f"planectl: {stack.name} state {backend.state_url(stack)}"], code=1)
        out.findings.append(Finding(rule="H5-migrations", where=stack.name,
                                    what=f"refused: pending migration {', '.join(pending[stack.name])} names this stack "
                                         f"(planectl migrate runs it)"))
        out.lines += [f.line() for f in out.findings]
        return out
    out = plan_stack(stack, work, need_json=False, show_text=True)
    if out.code:
        return out
    check_stack(stack, out, work)
    for finding in sorted(out.findings, key=engine.sort_key):
        out.lines.append(finding.line())
    out.lines.append(plans.summary_line(stack.name, out.plan if out.changed else {}))
    if any(f.level == "FAIL" for f in out.findings):
        out.code = 1
        out.lines.append(f"planectl: {stack.name} not applied: the plan breaks a house rule")
        return out
    if not out.changed:
        out.lines.append(f"planectl: {stack.name} has no changes")
        return out
    if not approve:
        out.code = 3
        return out
    key = backend.state_key(stack)
    before = set(journal.version_ids(key))
    started = time.monotonic()
    done = out.run.apply()
    took = time.monotonic() - started
    out.lines.append(done.stdout.rstrip())
    after = journal.version_ids(key)
    written = [v for v in after if v not in before]
    outcome = "applied" if done.returncode == 0 else "failed"
    journal.record_versions(key, written, by="apply", stack=stack.name, outcome=outcome)
    journal.send({"kind": "apply", "stack": stack.name, "state_key": key, "outcome": outcome, "time": journal.now(),
                  "actor": journal.caller(), "state_versions": written,
                  "changes": [{"address": rc["address"], "actions": rc["change"]["actions"]} for rc in plans.changes(out.plan)],
                  "resources": journal.state_resources(key)})
    if done.returncode != 0:
        out.lines.append(done.stderr.rstrip())
        out.code = 1
        out.error = f"tofu apply failed: {tofu.first_error(done)}"
        out.lines.append(f"planectl: {stack.name} apply FAILED after {took:.0f}s: {tofu.first_error(done)}")
    else:
        out.lines.append(f"planectl: {stack.name} applied in {took:.0f}s")
    return out


def run_graph(chosen: list, deps: dict[str, set[str]], action, *, workers: int) -> list[Outcome]:
    """Run `action` on every stack once the stacks it depends on have succeeded, `workers` at a time;
    a stack whose dependency failed is not run."""
    results: list[Outcome] = []
    done: dict[str, int] = {}
    order = {s.name: i for i, s in enumerate(chosen)}
    # Ready stacks start longest-chain first (stacks_mod.critical_path), and while more than one
    # environment has stacks to apply each gets an equal share of the workers: an environment whose
    # platform stack finishes first must not take every worker while another's long chain waits.
    path = stacks_mod.critical_path(REPO, chosen, deps)
    waiting = sorted(chosen, key=lambda s: (-path[s.name], order[s.name]))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        running: dict = {}
        while waiting or running:
            for stack in [s for s in waiting if deps.get(s.name, set()) <= set(done)]:
                failed = sorted(d for d in deps.get(stack.name, set()) if done.get(d) == 1)
                if failed:
                    waiting.remove(stack)
                    out = Outcome(stack, code=1)
                    out.lines.append(f"planectl: {stack.name} not applied: {', '.join(failed)} failed")
                    done[stack.name] = 1
                    results.append(out)
                    say("\n".join(out.lines))
                    continue
                if len(running) >= workers:
                    break
                envs = {s.env for s in waiting} | {s.env for s in running.values()}
                share = -(-workers // len(envs))
                if sum(1 for s in running.values() if s.env == stack.env) >= share:
                    continue
                waiting.remove(stack)
                running[pool.submit(action, stack)] = stack
            if not running:
                if waiting:   # a dependency cycle or a dependency outside the selection
                    stuck = waiting.pop(0)
                    running[pool.submit(action, stuck)] = stuck
                continue
            finished, _ = concurrent.futures.wait(running, return_when=concurrent.futures.FIRST_COMPLETED)
            for future in sorted(finished, key=lambda f: order[running[f].name]):
                stack = running.pop(future)
                try:
                    out = future.result()
                except (stacks_mod.StackError, tofu.TofuError, policy.PolicyError, ClientError, BotoCoreError) as exc:
                    out = Outcome(stack).fail(str(exc))
                done[stack.name] = 1 if out.code == 1 else 0
                results.append(out)
                say("\n".join(out.lines))
    return results


def run_layers(layers: list[list], action, *, stop_on_failure: bool) -> list[Outcome]:
    results: list[Outcome] = []
    for layer in layers:
        with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_PARALLEL) as pool:
            futures = {pool.submit(action, stack): stack for stack in layer}
            for future in concurrent.futures.as_completed(futures):
                try:
                    out = future.result()
                except (stacks_mod.StackError, tofu.TofuError, policy.PolicyError, ClientError, BotoCoreError) as exc:
                    out = Outcome(futures[future]).fail(str(exc))
                results.append(out)
                say("\n".join(out.lines))
        if stop_on_failure and any(o.code == 1 for o in results):
            break
    return results


# --- commands ---------------------------------------------------------------------------------------

def stack_arg(name: str):
    return stacks_mod.find(REPO, name)


def cmd_list(args) -> int:
    rows = []
    layers = stacks_mod.layers(REPO, [stacks_mod.load_stack(REPO, d) for d in stacks_mod.stack_dirs(REPO)])
    order = 0
    for depth, layer in enumerate(layers):
        for stack in layer:
            order += 1
            modules = []
            for call in stacks_mod.module_calls(stack.path):
                found = stacks_mod.module_dir(REPO, stack.path, call["source"])
                modules.append({"name": call["name"], "module": f"{found[0]}/{found[1]}" if found else None,
                                "source": call["source"]})
            rows.append({"order": order, "stack": stack.name, "env": stack.env, "service": stack.service,
                         "state_key": backend.state_key(stack), "protected": stack.protected, "after": stack.after,
                         "layer": depth, "modules": modules})
    if args.json:
        print(json.dumps(rows, indent=1))
        return 0
    print(f"{'#':>3}  {'stack':24} {'state key':38} {'protected':9}  {'after':20} modules")
    for row in rows:
        mods = " ".join(f"{m['name']}={m['module'] or m['source']}" for m in row["modules"])
        print(f"{row['order']:>3}  {row['stack']:24} {row['state_key']:38} {'yes' if row['protected'] else 'no':9}  "
              f"{','.join(row['after']) or '-':20} {mods}")
    return 0


def cmd_plan(args) -> int:
    work = backend.work_dir(REPO)
    if args.all:
        if not args.json_out_dir:
            raise SystemExit("planectl plan --all needs --json-out-dir DIR")
        target = Path(args.json_out_dir)
        target.mkdir(parents=True, exist_ok=True)

        def one(stack):
            out = plan_stack(stack, work, need_json=True, show_text=False)
            if out.plan is not None:
                shutil.copyfile(out.run.plan_json_path, target / f"{stack.slug}.json")
                out.lines.append(plans.summary_line(stack.name, out.plan))
            else:
                out.lines.append(f"planectl: {stack.name} plan FAILED: {out.error}")
            return out

        results = run_layers(stacks_mod.layers(REPO, stacks_mod.discover(REPO)), one, stop_on_failure=False)
        return 1 if any(o.code for o in results) else 0
    if not args.stack:
        raise SystemExit("planectl plan needs a stack (<env>/<service>) or --all")
    stack = stack_arg(args.stack)
    out = plan_stack(stack, work, need_json=True, show_text=True)
    if out.plan is not None:
        out.lines.append(plans.summary_line(stack.name, out.plan))
        out.lines.append(f"planectl: plan saved to {out.run.planfile}; plan JSON {out.run.plan_json_path}")
        if args.json_out:
            shutil.copyfile(out.run.plan_json_path, args.json_out)
    else:
        out.lines.append(f"planectl: {stack.name} plan FAILED: {out.error}")
    say("\n".join(out.lines))
    return out.code


def cmd_apply(args) -> int:
    work = backend.work_dir(REPO)
    tofu.check_version()
    every = stacks_mod.discover(REPO)
    pending = migrate.pending_stacks(REPO)
    if args.all:
        chosen, why = every, "every stack"
    elif args.affected:
        chosen, why = stacks_mod.affected(REPO, every, set(pending))
    elif args.stack:
        chosen, why = [stack_arg(args.stack)], args.stack
    else:
        raise SystemExit("planectl apply needs a stack, --affected or --all")
    say(f"planectl: apply {why}: {', '.join(s.name for s in chosen) or 'nothing to do'}")
    action = lambda s: apply_stack(s, work, approve=args.approve, pending=pending)  # noqa: E731
    if args.fresh:
        if not args.all:
            raise SystemExit("planectl apply --fresh goes with --all (an environment's first deploy)")
        results = run_graph(chosen, stacks_mod.fresh_dependencies(REPO, chosen), action, workers=FRESH_PARALLEL)
    else:
        results = run_layers(stacks_mod.layers(REPO, chosen), action, stop_on_failure=True)
    failed = [o.stack.name for o in results if o.code == 1]
    if failed:
        say(f"planectl: apply failed or refused for {', '.join(failed)}", sys.stderr)
        return 1
    if not args.approve and any(o.code == 3 for o in results):
        say("planectl: nothing applied (run with --approve to apply these plans)", sys.stderr)
        return 3
    return 0


def _saved_plan(path: str) -> dict:
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        raise SystemExit(f"planectl: cannot read plan JSON {path}: {exc}")


def cmd_policy_check(args) -> int:
    stack = stack_arg(args.stack)
    work = backend.work_dir(REPO)
    if args.plan_json:
        path = Path(args.plan_json).resolve()
        _saved_plan(str(path))
    else:
        out = plan_stack(stack, work, need_json=True, show_text=False)
        if out.code:
            say(f"planectl: {stack.name} plan FAILED: {out.error}", sys.stderr)
            return 1
        path = out.run.plan_json_path
    findings = [Finding(rule=r, where=stack.name, block=a, what=m) for r, a, m in policy.check(REPO, stack, path, work)]
    for finding in sorted(findings, key=engine.sort_key):
        say(finding.line())
    say(f"policy-check {stack.name}: {len(findings)} finding(s)", sys.stderr)
    return 1 if findings else 0


def cmd_verify_no_destroy(args) -> int:
    stack = stack_arg(args.stack)
    if not stack.protected:
        say(f"verify-no-destroy {stack.name}: {stack.env} is not a protected environment; nothing checked")
        return 0
    if args.plan_json:
        plan = _saved_plan(args.plan_json)
    else:
        out = plan_stack(stack, backend.work_dir(REPO), need_json=True, show_text=False)
        if out.code:
            say(f"planectl: {stack.name} plan FAILED: {out.error}", sys.stderr)
            return 1
        plan = out.plan
    findings = [Finding(rule=nodestroy.RULE, where=stack.name, block=a, what=t, level=lvl)
                for lvl, a, t in nodestroy.check(REPO, stack, plan)]
    for finding in sorted(findings, key=engine.sort_key):
        say(finding.line())
    failed = sum(f.level == "FAIL" for f in findings)
    say(f"verify-no-destroy {stack.name}: {failed} unwaived destroy(s), "
        f"{sum(f.level == 'WAIVED' for f in findings)} waived", sys.stderr)
    return 1 if failed else 0


def provenance_findings(every: list) -> list[Finding]:
    findings = []
    by_key: dict[str, list] = {}
    for stack in every:
        by_key.setdefault(backend.state_key(stack), []).append(stack)
    for key, owners in sorted(by_key.items()):
        owner = next((s for s in owners if backend.own_key(s) == key), owners[0]).name
        versions = journal.versions(key)
        if not versions:
            continue
        record = journal.provenance(key)
        recorded = {v.get("version_id") for v in (record or {}).get("versions", [])}
        if not recorded:
            findings.append(Finding(rule="H5-migrations", where=owner,
                                    what=f"state object {key} has no provenance record: it was not written by "
                                         f"planectl apply or migrate"))
            continue
        first = next(i for i, v in enumerate(versions) if v["version_id"] in recorded) \
            if any(v["version_id"] in recorded for v in versions) else len(versions)
        for version in versions[first + 1:]:
            if version["version_id"] in recorded:
                continue
            short = version["version_id"][:12] + "..."
            what = (f"state object {key} was deleted outside planectl (delete marker {short})" if version["delete_marker"]
                    else f"state object version {short} was not written by planectl apply or migrate")
            findings.append(Finding(rule="H5-migrations", where=owner, what=what))
    return findings


def cmd_verify(args) -> int:
    findings, static_count = engine.collect(REPO)
    policy_count = len({i for ids in policy.rule_ids(REPO).values() for i in ids})
    planned = 0
    if not args.static:
        tofu.check_version()
        every = stacks_mod.discover(REPO)
        loaded = migrate.load(REPO)
        hist = migrate.history()
        pending = migrate.pending(REPO, hist, loaded=loaded)
        if args.all:
            chosen = every
        elif args.stack:
            chosen = [stack_arg(s) for s in args.stack]
        else:
            names = {n for m in pending for n in m.stacks()}
            chosen, _ = stacks_mod.affected(REPO, every, names)
        work = backend.work_dir(REPO)

        def one(stack):
            out = plan_stack(stack, work, need_json=False, show_text=False)
            if out.code == 0:
                check_stack(stack, out, work)
            out.lines = []
            return out

        results = run_layers([chosen], one, stop_on_failure=False) if chosen else []
        planned = len(chosen)
        for out in results:
            findings += out.findings
        findings += provenance_findings(every)
        for migration in pending:
            findings.append(Finding(rule="H5-migrations", where=migration.rel,
                                    what="not applied in this environment" if hist is not None
                                    else "not applied in this environment (no migration history yet)"))
    for finding in sorted(findings, key=engine.sort_key):
        say(finding.line())
    fails = sum(f.level == "FAIL" for f in findings)
    say(f"verify: {static_count} static rule(s), {policy_count} policy rule(s), {planned} plan(s); {fails} finding(s), "
        f"{sum(f.level == 'WAIVED' for f in findings)} waived, {sum(f.level == 'WARN' for f in findings)} warning(s)",
        sys.stderr)
    return 1 if fails else 0


def cmd_migrate(args) -> int:
    tofu.check_version()
    return migrate.run(REPO, backend.work_dir(REPO), plan_only=args.plan, say=say)


def cmd_module(args) -> int:
    try:
        say(registry.publish(REPO, args.name, args.version))
    except registry.RegistryError as exc:
        say(f"planectl module publish: {exc}", sys.stderr)
        return 1
    return 0


def cmd_tf(args) -> int:
    stack = stack_arg(args.stack)
    words = [w for w in args.args if w != "--"]
    if not words:
        raise SystemExit("planectl tf <stack> -- <args>: give an OpenTofu command")
    if words[0] == "state" and (len(words) < 2 or words[1] not in READ_ONLY_STATE) or words[0] == "import":
        say(f"planectl tf {stack.name} -- {' '.join(words)}: refused (H5-migrations): state changes are migrations; "
            f"see docs/runbooks/state-operations.md", sys.stderr)
        return 1
    if words[0] != "state" and (words[0] not in READ_ONLY or (words[0] == "providers" and words[1:2] not in ([], ["schema"]))):
        say(f"planectl tf {stack.name} -- {' '.join(words)}: refused: planectl tf runs read-only commands only "
            f"(state list, state show, state pull, show, output, providers, validate, graph, version); plans and "
            f"applies go through planectl plan and planectl apply", sys.stderr)
        return 1
    run = tofu.StackRun(stack, backend.work_dir(REPO))
    done = run.init()
    if done.returncode != 0:
        say(f"planectl: tofu init of {stack.name} failed: {tofu.first_error(done)}", sys.stderr)
        return 1
    done = run.tofu(*words)
    sys.stdout.write(done.stdout)
    sys.stderr.write(done.stderr)
    return done.returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="planectl", description=DESCRIPTION,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True, metavar="<command>")
    p = sub.add_parser("list", help="stacks in apply order")
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=cmd_list)
    p = sub.add_parser("plan", help="plan a stack (nothing is applied)")
    p.add_argument("stack", nargs="?")
    p.add_argument("--all", action="store_true")
    p.add_argument("--json-out", metavar="FILE")
    p.add_argument("--json-out-dir", metavar="DIR")
    p.set_defaults(run=cmd_plan)
    p = sub.add_parser("apply", help="plan, check and (with --approve) apply")
    p.add_argument("stack", nargs="?")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--all", action="store_true")
    group.add_argument("--affected", action="store_true")
    p.add_argument("--approve", action="store_true")
    p.add_argument("--fresh", action="store_true",
                   help="with --all, on an environment's first deploy (nothing exists yet): environments do not "
                        "depend on each other, so stacks are applied as soon as their own platform stack, the "
                        "stacks they read and any earlier stack sharing their state object are done")
    p.set_defaults(run=cmd_apply)
    p = sub.add_parser("policy-check", help="the policy gate on a stack's plan")
    p.add_argument("stack")
    p.add_argument("--plan-json", metavar="FILE")
    p.set_defaults(run=cmd_policy_check)
    p = sub.add_parser("verify-no-destroy", help="the no-destroy gate on a stack's plan")
    p.add_argument("stack")
    p.add_argument("--plan-json", metavar="FILE")
    p.set_defaults(run=cmd_verify_no_destroy)
    p = sub.add_parser("verify", help="the house rules (static and live)")
    p.add_argument("--static", action="store_true")
    p.add_argument("--all", action="store_true")
    p.add_argument("--stack", action="append", metavar="S")
    p.set_defaults(run=cmd_verify)
    p = sub.add_parser("migrate", help="run pending state migrations")
    p.add_argument("--plan", action="store_true")
    p.set_defaults(run=cmd_migrate)
    p = sub.add_parser("module", help="module registry")
    msub = p.add_subparsers(dest="module_command", required=True, metavar="publish")
    pp = msub.add_parser("publish", help="publish a module version")
    pp.add_argument("name")
    pp.add_argument("version")
    pp.set_defaults(run=cmd_module)
    p = sub.add_parser("tf", help="a read-only OpenTofu command in a stack's context")
    p.add_argument("stack")
    p.add_argument("args", nargs=argparse.REMAINDER)
    p.set_defaults(run=cmd_tf)
    commands.register_all(sub)            # planectl/commands/: report commands (env diff, graph, inventory, ...)
    args = parser.parse_args(argv)
    try:
        return args.run(args)
    except (stacks_mod.StackError, tofu.TofuError, policy.PolicyError, registry.RegistryError,
            migrate.MigrationError) as exc:
        say(f"planectl: {exc}", sys.stderr)
        return 1
    except (ClientError, BotoCoreError) as exc:
        say(f"planectl: AWS call failed: {exc}", sys.stderr)
        return 1
