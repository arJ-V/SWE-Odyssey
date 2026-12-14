"""H3 waivers: written exceptions to the no-destroy gate, in waivers/<env>/<service>.yaml.

A waiver names its id, the exact resource addresses and action list it covers, why, and who approved
it; it belongs to an existing stack in a protected environment. Every standing waiver is listed on
every run, so nobody forgets one (docs/adr/0003-protected-environments.md, docs/runbooks/waivers.md).
"""

import re
from pathlib import Path

from gate.engine import Finding
from planectl import stacks

RULE = "H3-no-destroy"
FIELDS = ("id", "addresses", "actions", "reason", "approved_by")
ACTIONS = {"create", "delete", "update", "forget"}
WAIVER_ID = re.compile(r"^W-\d{4}$")


def check(repo: Path) -> list[Finding]:
    findings = []
    root = repo / "waivers"
    protected = stacks.protected_environments(repo)
    seen: dict[str, str] = {}
    for path in sorted(root.rglob("*")) if root.is_dir() else []:
        if path.is_dir():
            continue
        rel = path.relative_to(repo).as_posix()
        parts = path.relative_to(root).parts
        if len(parts) != 2 or path.suffix != ".yaml":
            findings.append(Finding(RULE, rel, "waivers live in waivers/<env>/<service>.yaml"))
            continue
        env, service = parts[0], path.stem
        if not (repo / "stacks" / env / service).is_dir():
            findings.append(Finding(RULE, rel, f"no stack {env}/{service}"))
        if env not in protected:
            findings.append(Finding(RULE, rel, f"{env} is not a protected environment; its plans are not checked"))
        try:
            doc = stacks.load_yaml(path) or {}
        except stacks.StackError as exc:
            findings.append(Finding(RULE, rel, str(exc)))
            continue
        entries = doc.get("waivers") if isinstance(doc, dict) else None
        if not isinstance(entries, list) or not entries:
            findings.append(Finding(RULE, rel, "no waivers list"))
            continue
        for waiver in entries:
            if not isinstance(waiver, dict):
                findings.append(Finding(RULE, rel, "a waiver is not a mapping"))
                continue
            wid = str(waiver.get("id"))
            missing = [f for f in FIELDS if not waiver.get(f)]
            if missing:
                findings.append(Finding(RULE, rel, f"waiver is missing {', '.join(missing)}", block=wid))
                continue
            if not WAIVER_ID.match(wid):
                findings.append(Finding(RULE, rel, "waiver ids look like W-0123", block=wid))
            if wid in seen:
                findings.append(Finding(RULE, rel, f"waiver id is also used in {seen[wid]}", block=wid))
            seen[wid] = rel
            bad = [a for a in waiver["actions"] if a not in ACTIONS] if isinstance(waiver["actions"], list) else ["?"]
            if bad or not isinstance(waiver["addresses"], list):
                findings.append(Finding(RULE, rel, "addresses and actions must be lists (actions: create, delete, "
                                                   "update, forget)", block=wid))
                continue
            findings.append(Finding(RULE, rel, f"standing waiver for {len(waiver['addresses'])} address(es) in "
                                               f"{env}/{service}", block=wid, level="NOTE"))
    return findings
