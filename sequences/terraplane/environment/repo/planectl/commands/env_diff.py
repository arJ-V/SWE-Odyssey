"""planectl env diff <a> <b>: how two environments' stacks differ, service by service.

Code is what OpenTofu runs: every *.tf file of the stack directory and the provider lock file. Two
stacks have the same code when those files are byte-identical. Everything else a stack holds is its
stack.yaml (`env`, `after`, `settings`), which is where environments are meant to differ (ADR 0004:
planectl passes env, service and settings in; docs/conventions/naming.md: v2 names come from the
context). The command prints, for every service of either environment:

    <service>: same code                                   [settings: 2 differ]
    <service>: main.tf, terraform.tf differ                [module versions: outbound queue/v1.2 -> queue/v2.1]
    <service>: only in <env>

then, with --diff, a unified diff of each file that differs. The exit code is 1 when a service present
in both environments has different code, so a script can gate on it; a service present in only one
environment is listed but does not fail. Nothing here reads the account.
"""

from __future__ import annotations

import argparse
import difflib
import json
import sys
from pathlib import Path

from planectl import stacks as stacks_mod
from planectl.commands import common

WORD = "env"
LOCK_FILE = ".terraform.lock.hcl"


def register(sub) -> None:
    p = sub.add_parser("env", help="environments: env diff <a> <b> shows the services whose stack code differs")
    esub = p.add_subparsers(dest="env_command", required=True, metavar="diff")
    pp = esub.add_parser("diff", help="services whose stack code (*.tf, provider lock) differs between two environments",
                         description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    pp.add_argument("a", help="an environment (catalog/environments.yaml)")
    pp.add_argument("b", help="another environment")
    pp.add_argument("--diff", action="store_true", help="also print a unified diff of every file that differs")
    pp.add_argument("--json", action="store_true", help="print the comparison as JSON")
    pp.add_argument("--json-out", metavar="FILE", help="also write the JSON to FILE (outside the repository)")
    pp.set_defaults(run=common.entry(run))


# --- comparing two stack directories ----------------------------------------------------------------

def code_files(directory: Path) -> dict[str, bytes]:
    """The files OpenTofu runs in a stack directory: *.tf and the provider lock file."""
    files = {p.name: p.read_bytes() for p in stacks_mod.tf_files(directory)}
    lock = directory / LOCK_FILE
    if lock.is_file():
        files[LOCK_FILE] = lock.read_bytes()
    return files


def differing_files(left: Path, right: Path) -> list[str]:
    """Code files that differ between two stack directories (missing on one side counts), in name order
    with main.tf and terraform.tf first."""
    a, b = code_files(left), code_files(right)
    names = sorted(set(a) | set(b), key=lambda n: (n not in ("main.tf", "terraform.tf"), n != LOCK_FILE, n))
    return [n for n in names if a.get(n) != b.get(n)]


def _stack_doc(directory: Path) -> dict:
    path = directory / "stack.yaml"
    if not path.is_file():
        return {}
    doc = stacks_mod.load_yaml(path)
    return doc if isinstance(doc, dict) else {}


def _after(doc: dict, env: str) -> list[str]:
    """`after` with the environment taken out, so dev/payments and prod/payments compare equal."""
    names = []
    for entry in doc.get("after") or []:
        other_env, _, service = str(entry).partition("/")
        names.append(f"<env>/{service}" if other_env == env else str(entry))
    return sorted(names)


def settings_delta(left: dict, right: dict) -> dict[str, list[str]]:
    """Setting names only on the left, only on the right, and on both with different values."""
    left, right = left or {}, right or {}
    return {"only_a": sorted(set(left) - set(right)), "only_b": sorted(set(right) - set(left)),
            "differ": sorted(k for k in set(left) & set(right) if left[k] != right[k])}


def module_versions(repo: Path, directory: Path) -> dict[str, str]:
    """{module call name: <module>/<version>, or the source when it is not a house module}."""
    found = {}
    for call in stacks_mod.module_calls(directory):
        where = stacks_mod.module_dir(repo, directory, call["source"])
        found[call["name"]] = f"{where[0]}/{where[1]}" if where else call["source"]
    return found


def compare_service(repo: Path, env_a: str, env_b: str, service: str) -> dict:
    left, right = repo / "stacks" / env_a / service, repo / "stacks" / env_b / service
    row: dict = {"service": service}
    if not (left.is_dir() and right.is_dir()):
        row["only_in"] = env_a if left.is_dir() else env_b
        return row
    row["files"] = differing_files(left, right)
    doc_a, doc_b = _stack_doc(left), _stack_doc(right)
    row["settings"] = settings_delta(doc_a.get("settings") or {}, doc_b.get("settings") or {})
    after_a, after_b = _after(doc_a, env_a), _after(doc_b, env_b)
    row["after"] = {"a": after_a, "b": after_b} if after_a != after_b else {}
    row["state_key"] = {"a": doc_a.get("state_key"), "b": doc_b.get("state_key")} \
        if doc_a.get("state_key") or doc_b.get("state_key") else {}
    if row["files"]:
        try:
            mods_a, mods_b = module_versions(repo, left), module_versions(repo, right)
        except stacks_mod.StackError as exc:
            row["modules_error"] = str(exc)
        else:
            row["modules"] = [{"call": name, "a": mods_a.get(name), "b": mods_b.get(name)}
                              for name in sorted(set(mods_a) | set(mods_b)) if mods_a.get(name) != mods_b.get(name)]
    return row


def unified(repo: Path, env_a: str, env_b: str, service: str, name: str) -> list[str]:
    left, right = repo / "stacks" / env_a / service / name, repo / "stacks" / env_b / service / name
    text_a = left.read_text().splitlines(keepends=True) if left.is_file() else []
    text_b = right.read_text().splitlines(keepends=True) if right.is_file() else []
    return [line.rstrip("\n") for line in difflib.unified_diff(
        text_a, text_b, fromfile=f"stacks/{env_a}/{service}/{name}", tofile=f"stacks/{env_b}/{service}/{name}")]


def compare(repo: Path, env_a: str, env_b: str) -> list[dict]:
    known = stacks_mod.environment_order(repo)
    for env in (env_a, env_b):
        if env not in known:
            raise common.CommandError(f"planectl env diff: {env} is not an environment in catalog/environments.yaml "
                                      f"({', '.join(known)})")
    if env_a == env_b:
        raise common.CommandError("planectl env diff: give two different environments")
    roots = [repo / "stacks" / env_a, repo / "stacks" / env_b]
    services = sorted({d.name for root in roots if root.is_dir() for d in root.iterdir() if d.is_dir()})
    return [compare_service(repo, env_a, env_b, service) for service in services]


# --- output -----------------------------------------------------------------------------------------

def describe(row: dict, env_a: str, env_b: str) -> str:
    if "only_in" in row:
        return f"{row['service']}: only in {row['only_in']}"
    head = f"{row['service']}: {', '.join(row['files'])} differ" if row["files"] else f"{row['service']}: same code"
    notes = []
    delta = row["settings"]
    if delta["only_a"] or delta["only_b"] or delta["differ"]:
        parts = []
        if delta["differ"]:
            parts.append(f"{len(delta['differ'])} differ ({', '.join(delta['differ'])})")
        if delta["only_a"]:
            parts.append(f"only in {env_a}: {', '.join(delta['only_a'])}")
        if delta["only_b"]:
            parts.append(f"only in {env_b}: {', '.join(delta['only_b'])}")
        notes.append("settings " + "; ".join(parts))
    if row.get("after"):
        notes.append(f"after {','.join(row['after']['a']) or '-'} vs {','.join(row['after']['b']) or '-'}")
    if row.get("state_key"):
        keys = row["state_key"]
        notes.append(f"both stacks use state_key {keys['a']}" if keys["a"] == keys["b"]
                     else f"state_key {keys['a'] or '-'} vs {keys['b'] or '-'}")
    if row.get("modules"):
        notes.append("module versions " + ", ".join(f"{m['call']} {m['a'] or '-'} -> {m['b'] or '-'}"
                                                    for m in row["modules"]))
    return head + (f"  [{'; '.join(notes)}]" if notes else "")


def run(args, repo: Path) -> int:
    out = common.report_path(args.json_out, repo, "env diff")
    rows = compare(repo, args.a, args.b)
    differ = [r["service"] for r in rows if r.get("files")]
    doc = {"a": args.a, "b": args.b, "services": rows, "different_code": differ}
    if args.json:
        common.say(json.dumps(doc, indent=1, sort_keys=True))
    else:
        for row in rows:
            common.say(describe(row, args.a, args.b))
            if args.diff:
                for name in row.get("files") or []:
                    for line in unified(repo, args.a, args.b, row["service"], name):
                        common.say("    " + line)
    common.write_report(out, doc)
    common.say(f"env diff {args.a} {args.b}: {len(differ)} service(s) with different code"
               + (f" ({', '.join(differ)})" if differ else ""), sys.stderr)
    return 1 if differ else 0
