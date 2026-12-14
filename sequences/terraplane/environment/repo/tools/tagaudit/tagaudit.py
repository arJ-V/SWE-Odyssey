#!/usr/bin/env python3
"""tagaudit: are the tags our resources will carry the ones the catalog says, in every stack?

The three cost and ownership tags (env, service, owner) come from the catalog through the context
module, and nothing else may add or override them (ADR 0010); stores of the module versions that take
a class carry a data-class tag of one of four names (ADR 0011). The policy gate judges tags in a plan
(TAG-001, TAG-002, DATA-001), one stack at a time, when the stack changes. This audit reads the code
and the catalog instead, every stack at once, so it also covers stacks nobody has planned since a rule
arrived, and it needs no account:

    tools/tagaudit/tagaudit.py               # every check; FAIL lines exit 1
    tools/tagaudit/tagaudit.py --owners      # teams, their services, tiers and stacks
    tools/tagaudit/tagaudit.py --format json

Checks, by id:

    TA-001 FAIL  a catalog entry's tier is not 0, 1 or 2 (ADR 0017)
    TA-002 WARN  a catalog entry has no description
    TA-003 WARN  a service lists an environment it has no stack in
    TA-010 FAIL  a stack has no context module call, or calls it with env or service other than
                 var.env and var.service
    TA-011 FAIL  a module call's tags are not the context's tags (a tag written by hand, ADR 0010)
    TA-012 FAIL  a module call's context is not the stack's context module
    TA-020 FAIL  a store's data_class is missing or not one of the four classes
    TA-021 WARN  one store has different data classes in different environments
    TA-030 WARN  CODEOWNERS does not give a stack to its catalog owner
    TA-031 WARN  a catalog owner appears nowhere in CODEOWNERS

It reads catalog/, stacks/ (main.tf and stack.yaml), the variables of the module versions the stacks
call, and CODEOWNERS. Run it from anywhere; it finds the repository from its own path.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from planectl import stacks as stacks_mod  # noqa: E402

CLASSES = ("public", "internal", "confidential", "restricted")
TIERS = (0, 1, 2)
TEAM_HANDLE = re.compile(r"^@[\w.-]+/(team-[\w-]+)$")
EXPR = re.compile(r"^\$\{(.*)\}$", re.S)
LEVELS = ("FAIL", "WARN")


@dataclasses.dataclass(frozen=True)
class Finding:
    rule: str
    level: str
    where: str
    what: str
    block: str = ""

    def line(self) -> str:
        block = f" {self.block}" if self.block else ""
        return f"{self.level} {self.rule} {self.where}{block}: {self.what}"


def expression(value) -> str | None:
    """The expression of an HCL attribute (module.ctx.tags), None for a literal."""
    match = EXPR.match(str(value)) if isinstance(value, str) else None
    return match.group(1).strip() if match else None


# --- the catalog -----------------------------------------------------------------------------------

def audit_catalog(repo: Path, services: dict, stack_names: set[str]) -> list[Finding]:
    findings = []
    for name, entry in sorted(services.items()):
        where = f"catalog/services.yaml#{name}"
        if not isinstance(entry, dict):
            continue          # H2-catalog reports it
        if isinstance(entry.get("tier"), int) and entry["tier"] not in TIERS:
            findings.append(Finding("TA-001", "FAIL", where, f"tier {entry['tier']} is not one of 0, 1, 2"))
        if not str(entry.get("description") or "").strip():
            findings.append(Finding("TA-002", "WARN", where, "no description"))
        for env in entry.get("environments") or []:
            if f"{env}/{name}" not in stack_names:
                findings.append(Finding("TA-003", "WARN", where, f"lists {env}, but there is no stacks/{env}/{name}"))
    return findings


# --- stacks ------------------------------------------------------------------------------------------

def module_variables(repo: Path, found: tuple[str, str]) -> dict[str, dict]:
    """Variables a module version declares: name -> {"default": bool}."""
    variables = {}
    for path in stacks_mod.tf_files(repo / "modules" / found[0] / found[1]):
        try:
            doc = stacks_mod.parse_hcl(path)
        except stacks_mod.StackError:
            continue
        for kind, labels, body, _ in stacks_mod.blocks(doc):
            if kind == "variable" and labels:
                variables[labels[0]] = {"default": "default" in body}
    return variables


def settings_value(settings: dict, expr: str):
    """The value of var.settings.<a>.<b> in a stack's settings, else None."""
    if not expr.startswith("var.settings."):
        return None
    value = settings
    for part in expr[len("var.settings."):].split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def audit_stack(repo: Path, directory: Path, classes: dict) -> list[Finding]:
    env, service = directory.parent.name, directory.name
    rel = f"stacks/{env}/{service}"
    try:
        meta = stacks_mod.load_yaml(directory / "stack.yaml") if (directory / "stack.yaml").is_file() else {}
    except stacks_mod.StackError:
        meta = {}
    settings = (meta or {}).get("settings") if isinstance(meta, dict) else None
    settings = settings if isinstance(settings, dict) else {}
    calls = []
    for path in stacks_mod.tf_files(directory):
        try:
            doc = stacks_mod.parse_hcl(path)
        except stacks_mod.StackError:
            continue          # H1-registry reports it
        for kind, labels, body, line in stacks_mod.blocks(doc):
            if kind == "module" and labels:
                calls.append((labels[0], stacks_mod.strip_meta(body), f"{rel}/{path.name}:{line}"))

    findings = []
    contexts = [(name, body, where) for name, body, where in calls
                if (stacks_mod.module_dir(repo, directory, str(body.get("source", ""))) or ("",))[0] == "context"]
    if not contexts:
        findings.append(Finding("TA-010", "FAIL", rel, "no context module call; tags and names come from "
                                                      "modules/context (ADR 0002, ADR 0010)"))
    for name, body, where in contexts:
        for arg in ("env", "service"):
            if expression(body.get(arg)) != f"var.{arg}":
                findings.append(Finding("TA-010", "FAIL", where, f"{arg} is {body.get(arg)!r}, not var.{arg}",
                                        block=f'module "{name}"'))
    ctx_names = {name for name, _, _ in contexts}

    for name, body, where in calls:
        if name in ctx_names:
            continue
        block = f'module "{name}"'
        if "tags" in body and expression(body["tags"]) not in {f"module.{c}.tags" for c in ctx_names}:
            findings.append(Finding("TA-011", "FAIL", where, f"tags are {short(body['tags'])}, not the context's tags",
                                    block=block))
        if "context" in body and expression(body["context"]) not in {f"module.{c}" for c in ctx_names}:
            findings.append(Finding("TA-012", "FAIL", where, f"context is {short(body['context'])}, not the stack's "
                                                             f"context module", block=block))
        found = stacks_mod.module_dir(repo, directory, str(body.get("source", "")))
        if not found:
            continue
        variables = module_variables(repo, found)
        if "data_class" not in variables:
            continue
        raw = body.get("data_class")
        expr = expression(raw) if raw is not None else None
        value = settings_value(settings, expr) if expr else raw
        if raw is None and not variables["data_class"]["default"]:
            findings.append(Finding("TA-020", "FAIL", where, f"{found[0]}/{found[1]} takes a data class; none given",
                                    block=block))
        elif raw is not None and value is None:
            findings.append(Finding("TA-020", "FAIL", where, f"data_class {short(raw)} cannot be read from the code "
                                                             f"or the stack's settings", block=block))
        elif value is not None and value not in CLASSES:
            findings.append(Finding("TA-020", "FAIL", where, f"data_class {value!r} is not one of {', '.join(CLASSES)}",
                                    block=block))
        if value in CLASSES:
            classes[(service, name)][env] = (value, where)
    return findings


def audit_classes(classes: dict) -> list[Finding]:
    findings = []
    for (service, name), by_env in sorted(classes.items()):
        if len({v for v, _ in by_env.values()}) > 1:
            listed = ", ".join(f"{env} {v}" for env, (v, _) in sorted(by_env.items()))
            where = sorted(w for _, w in by_env.values())[0]
            findings.append(Finding("TA-021", "WARN", where, f"{service}'s store is classed differently by "
                                                             f"environment ({listed})", block=f'module "{name}"'))
    return findings


def short(value, limit: int = 80) -> str:
    text = re.sub(r"\s+", " ", str(value))
    return text if len(text) <= limit else text[:limit - 3] + "..."


# --- CODEOWNERS -----------------------------------------------------------------------------------------

def codeowners(repo: Path) -> list[tuple[str, list[str]]]:
    """(pattern, owners) lines of CODEOWNERS, .github/CODEOWNERS or docs/CODEOWNERS (GitHub's order)."""
    for candidate in (repo / ".github" / "CODEOWNERS", repo / "CODEOWNERS", repo / "docs" / "CODEOWNERS"):
        if candidate.is_file():
            rules = []
            for raw in candidate.read_text().splitlines():
                line = raw.split("#", 1)[0].strip()
                if line:
                    pattern, *owners = line.split()
                    rules.append((pattern, owners))
            return rules
    return []


def pattern_matches(pattern: str, path: str) -> bool:
    """GitHub's CODEOWNERS matching (gitignore rules) for a repository path with no leading slash; a
    directory path ends in "/"."""
    anchored = pattern.startswith("/") or "/" in pattern.rstrip("/")
    pat = pattern.lstrip("/")
    if pat.endswith("/"):
        pat += "**"
    regex = ""
    i = 0
    while i < len(pat):
        if pat.startswith("**/", i):
            regex += "(?:.*/)?"
            i += 3
        elif pat.startswith("**", i):
            regex += ".*"
            i += 2
        elif pat[i] == "*":
            regex += "[^/]*"
            i += 1
        elif pat[i] == "?":
            regex += "[^/]"
            i += 1
        else:
            regex += re.escape(pat[i])
            i += 1
    regex = ("^" if anchored else "^(?:.*/)?") + regex + "(?:/.*)?$"
    return re.match(regex, path) is not None


def owners_of(rules: list[tuple[str, list[str]]], path: str) -> list[str]:
    """The owners of a path: the last matching line wins."""
    found: list[str] = []
    for pattern, owners in rules:
        if pattern_matches(pattern, path):
            found = owners
    return found


def audit_codeowners(repo: Path, services: dict, stack_dirs: list[Path]) -> list[Finding]:
    rules = codeowners(repo)
    if not rules:
        return [Finding("TA-030", "WARN", "CODEOWNERS", "no CODEOWNERS file; every stack falls to whoever reviews")]
    findings = []
    teams = {m.group(1) for _, owners in rules for o in owners for m in [TEAM_HANDLE.match(o)] if m}
    for directory in stack_dirs:
        service = directory.name
        entry = services.get(service)
        if not isinstance(entry, dict) or not entry.get("owner"):
            continue
        rel = f"stacks/{directory.parent.name}/{service}/"
        handed = [TEAM_HANDLE.match(o).group(1) for o in owners_of(rules, rel + "main.tf") if TEAM_HANDLE.match(o)]
        if entry["owner"] not in handed:
            findings.append(Finding("TA-030", "WARN", rel.rstrip("/"), f"CODEOWNERS gives it to "
                                                                       f"{', '.join(handed) or 'nobody'}, the catalog "
                                                                       f"to {entry['owner']}"))
    for owner in sorted({str(e.get("owner")) for e in services.values() if isinstance(e, dict) and e.get("owner")}):
        if owner not in teams:
            findings.append(Finding("TA-031", "WARN", "CODEOWNERS", f"{owner} owns services in the catalog and "
                                                                    f"nothing in CODEOWNERS"))
    return findings


# --- the audit ----------------------------------------------------------------------------------------------

def audit(repo: Path) -> list[Finding]:
    try:
        services = stacks_mod.services(repo)
    except stacks_mod.StackError as exc:
        return [Finding("TA-001", "FAIL", "catalog/services.yaml", str(exc))]
    dirs = stacks_mod.stack_dirs(repo)
    names = {f"{d.parent.name}/{d.name}" for d in dirs}
    findings = audit_catalog(repo, services, names)
    classes: dict = defaultdict(dict)
    for directory in dirs:
        findings += audit_stack(repo, directory, classes)
    findings += audit_classes(classes)
    findings += audit_codeowners(repo, services, dirs)
    return sorted(findings, key=lambda f: (LEVELS.index(f.level), f.rule, f.where, f.block))


def owners_table(repo: Path) -> list[str]:
    services = stacks_mod.services(repo)
    dirs = stacks_mod.stack_dirs(repo)
    by_team: dict[str, list[str]] = defaultdict(list)
    for name, entry in sorted(services.items()):
        if not isinstance(entry, dict):
            continue
        envs = [d.parent.name for d in dirs if d.name == name]
        by_team[str(entry.get("owner"))].append(f"{name} (tier {entry.get('tier')}; {', '.join(envs) or 'no stacks'})")
    lines = []
    for team, listed in sorted(by_team.items()):
        lines.append(f"{team}: {'; '.join(listed)}")
    return lines


def main(argv: list[str] | None = None, repo: Path = REPO) -> int:
    parser = argparse.ArgumentParser(prog="tagaudit", description=__doc__.split("\n\n")[1],
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--owners", action="store_true", help="list teams, their services and stacks")
    parser.add_argument("--format", choices=("text", "json"), default="text")
    parser.add_argument("--only", action="append", default=[], metavar="ID", help="run only these checks (TA-011)")
    args = parser.parse_args(argv)
    if args.owners:
        print("\n".join(owners_table(repo)))
        return 0
    findings = [f for f in audit(repo) if not args.only or f.rule in args.only]
    fails = sum(f.level == "FAIL" for f in findings)
    if args.format == "json":
        print(json.dumps({"findings": [dataclasses.asdict(f) for f in findings]}, indent=1))
    else:
        for finding in findings:
            print(finding.line())
        print(f"tagaudit: {len(stacks_mod.stack_dirs(repo))} stack(s); {fails} finding(s), "
              f"{len(findings) - fails} warning(s)", file=sys.stderr)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
