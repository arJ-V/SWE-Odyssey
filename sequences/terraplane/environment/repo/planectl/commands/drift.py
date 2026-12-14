"""planectl drift: where what runs differs from what the code manages, attribute by attribute.

Plan-based, as `tofu plan -refresh-only` and the usual drift checkers are: each stack is planned against
its own state object (backend.state_key, the key `plan` uses), which refreshes every managed resource
from the account. A resource the plan would update in place has an attribute whose refreshed value
(what runs) differs from the value the code sets; each such attribute is one line:

    DRIFT <env>/<service> <address> <attribute>: live <value>; repository <value>

Only attributes the code manages can differ this way. Attributes a module ignores
(`lifecycle { ignore_changes = [...] }`) are not compared: the plan keeps whatever runs for them. Values
the plan knows only after an apply, and values marked sensitive, are not shown. Resources the plan
would create, destroy or replace are counted, not compared (`planectl plan <stack>` shows them, with
what forces a replacement).

Nothing is applied or saved: the plan and its JSON are written to a scratch directory in planectl's
work directory and removed. The plan reads the account and the state (with its lock, as `plan` does),
so run it with the credentials `plan` uses. It prints values that run, so --json-out writes outside the
repository only. Exit code: 2 when an attribute differs, 1 when a stack could not be checked (or
planectl refuses its state key), else 0.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import dataclasses
import json
import shutil
import sys
from pathlib import Path

from planectl import MAX_PARALLEL, backend, plans, tofu
from planectl import stacks as stacks_mod
from planectl.commands import common

WORD = "drift"
# Attributes OpenTofu derives from others: a difference in them is reported through the one it comes from.
DERIVED = {"tags_all", "id", "arn"}


def register(sub) -> None:
    p = sub.add_parser("drift", help="managed attributes whose live values differ from the code (plan-based; reads the account)",
                       description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("stack", nargs="*", help="stacks (<env>/<service>); default: every stack, or --env's")
    p.add_argument("--env", action="append", metavar="ENV", help="every stack of this environment (repeatable)")
    p.add_argument("--json", action="store_true", help="print the comparison as JSON")
    p.add_argument("--json-out", metavar="FILE", help="also write the JSON to FILE (outside the repository)")
    p.set_defaults(run=common.entry(run))


# --- reading a plan -------------------------------------------------------------------------------------

def has_unknown(marker) -> bool:
    """Whether an after_unknown / *_sensitive marker flags anything inside a value."""
    if marker is True:
        return True
    if isinstance(marker, dict):
        return any(has_unknown(v) for v in marker.values())
    if isinstance(marker, list):
        return any(has_unknown(v) for v in marker)
    return False


def comparable(value):
    """A value as it compares: JSON documents (policies, redrive and filter settings) by content."""
    if isinstance(value, str) and value[:1] in ("{", "["):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def compare(plan: dict) -> list[dict]:
    """One row per attribute of a resource the plan updates in place whose live value differs from the code."""
    rows = []
    for rc in plans.resource_changes(plan):
        change = rc["change"]
        if rc.get("mode", "managed") != "managed" or change["actions"] != ["update"]:
            continue
        before, after = change.get("before") or {}, change.get("after") or {}
        unknown = change.get("after_unknown") or {}
        sensitive = [change.get("before_sensitive") or {}, change.get("after_sensitive") or {}]
        for attribute in sorted(set(before) | set(after)):
            if attribute in DERIVED or has_unknown(unknown.get(attribute)):
                continue
            if comparable(before.get(attribute)) == comparable(after.get(attribute)):
                continue
            hidden = any(isinstance(s, dict) and has_unknown(s.get(attribute)) for s in sensitive)
            rows.append({"address": rc["address"], "type": rc["type"], "attribute": attribute,
                         "live": "(sensitive)" if hidden else comparable(before.get(attribute)),
                         "repository": "(sensitive)" if hidden else comparable(after.get(attribute))})
    return rows


def other_changes(plan: dict) -> dict[str, int]:
    """Planned changes that are not in-place updates: counted by kind."""
    tally: dict[str, int] = {}
    for rc in plans.changes(plan):
        kind = plans.kind(rc["change"]["actions"])
        if kind != "change":
            tally[kind] = tally.get(kind, 0) + 1
    return tally


# --- one stack ------------------------------------------------------------------------------------------

@dataclasses.dataclass
class StackDrift:
    stack: str
    state_key: str | None = None
    rows: list[dict] = dataclasses.field(default_factory=list)
    other: dict = dataclasses.field(default_factory=dict)
    skipped: str = ""
    error: str = ""


def check_stack(repo: Path, stack, work: Path) -> StackDrift:
    result = StackDrift(stack.name)
    objects, refused = common.state_objects([stack])
    if refused:
        result.error = f"refused: {refused[0][1]}"
        return result
    result.state_key = objects[0].key
    try:
        state = common.read_state(result.state_key)
    except common.aws_errors() as exc:
        result.error = f"state object {result.state_key}: {exc}"
        return result
    if state is None:
        result.skipped = f"no state object at {result.state_key} (nothing applied yet)"
        return result
    root = work / "scratch" / "drift" / stack.slug
    try:
        shutil.rmtree(root, ignore_errors=True)
        for sub in ("tf", "plans", "inputs", "backend"):
            (root / sub).mkdir(parents=True, exist_ok=True)
        run = tofu.StackRun(stack, root)
        if run.key != result.state_key:          # the plan must use the stack's own state object
            raise tofu.TofuError(f"{stack.name} would plan against {run.key}, not {result.state_key}")
        done = run.init()
        if done.returncode != 0:
            result.error = f"tofu init failed: {tofu.first_error(done)}"
            return result
        done = run.plan()
        if done.returncode not in (0, 2):
            result.error = f"tofu plan failed: {tofu.first_error(done)}"
            return result
        plan = run.show_json()
        result.rows = compare(plan)
        result.other = other_changes(plan)
    except (tofu.TofuError, stacks_mod.StackError, OSError) as exc:
        result.error = str(exc)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    return result


# --- output ---------------------------------------------------------------------------------------------

def render(result: StackDrift) -> list[str]:
    if result.error:
        return [f"{result.stack}: not checked: {result.error}"]
    if result.skipped:
        return [f"{result.stack}: nothing to check: {result.skipped}"]
    head = f"{result.stack}: {len(result.rows)} attribute(s) differ" if result.rows else f"{result.stack}: no drift"
    if result.other:
        counts = ", ".join(f"{n} to {k}" for k, n in sorted(result.other.items()))
        head += f"; the plan also has {counts} (planectl plan {result.stack})"
    lines = [head]
    for row in result.rows:
        lines.append(f"  DRIFT {result.stack} {row['address']} {row['attribute']}: live {common.shown(row['live'])}; "
                     f"repository {common.shown(row['repository'])}")
    return lines


def run(args, repo: Path) -> int:
    out = common.report_path(args.json_out, repo, "drift")
    chosen = common.select_stacks(repo, args.stack, args.env)
    tofu.check_version()
    work = backend.work_dir(repo)
    results: dict[str, StackDrift] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_PARALLEL) as pool:
        futures = {pool.submit(check_stack, repo, stack, work): stack for stack in chosen}
        for future in concurrent.futures.as_completed(futures):
            stack = futures[future]
            try:
                results[stack.name] = future.result()
            except common.aws_errors() as exc:
                results[stack.name] = StackDrift(stack.name, error=f"AWS call failed: {exc}")
    ordered = [results[s.name] for s in chosen]
    doc = {"stacks": [dataclasses.asdict(r) for r in ordered]}
    if args.json:
        common.say(json.dumps(doc, indent=1, sort_keys=True, default=str))
    else:
        for result in ordered:
            for line in render(result):
                common.say(line)
    common.write_report(out, doc)
    drifted = [r for r in ordered if r.rows]
    failed = [r for r in ordered if r.error]
    clean = [r for r in ordered if not (r.rows or r.error or r.skipped)]
    common.say(f"drift: {len(ordered)} stack(s): {len(drifted)} with drift ({sum(len(r.rows) for r in drifted)} "
               f"attribute(s)), {len(clean)} without, {sum(1 for r in ordered if r.skipped)} not applied yet, "
               f"{len(failed)} not checked", sys.stderr)
    return 1 if failed else (2 if drifted else 0)
