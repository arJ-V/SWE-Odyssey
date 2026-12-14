"""The policy gate (H2): conftest evaluates policies/ on a stack's plan JSON.

The rules (policies/*.rego, package main) are data-driven: conftest gets three documents, the service
catalog, the environments and {env, service} of the stack being checked, and no rule names an
environment or a service. Every rule id must have a test under policies/tests/ (docs/adr/0005).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from planectl import stacks as stacks_mod

RULE_ID = re.compile(r'"([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*-\d{3})"')


class PolicyError(Exception):
    """conftest could not evaluate the policies."""


def conftest() -> str:
    found = shutil.which("conftest")
    if not found:
        raise PolicyError("conftest is not on PATH")
    return found


def rule_files(repo: Path) -> list[Path]:
    return sorted(p for p in (repo / "policies").glob("*.rego") if p.is_file())


def rule_ids(repo: Path) -> dict[str, list[str]]:
    """Rule ids declared in policies/*.rego (string literals such as "TAG-001"), by file."""
    found = {}
    for path in rule_files(repo):
        ids = sorted(set(RULE_ID.findall(path.read_text())))
        if ids:
            found[path.relative_to(repo).as_posix()] = ids
    return found


def data_document(repo: Path, stack) -> dict:
    return {"catalog": {"services": stacks_mod.services(repo), "environments": stacks_mod.environments(repo)},
            "stack": {"env": stack.env, "service": stack.service}}


def check(repo: Path, stack, plan_json: Path, work: Path) -> list[tuple[str, str, str]]:
    """(rule, address, message) for every policy failure on the plan."""
    data = work / "inputs" / f"{stack.slug}.policy-data.json"
    data.write_text(json.dumps(data_document(repo, stack), indent=1, sort_keys=True))
    done = subprocess.run([conftest(), "test", "--no-color", "--output", "json", "--namespace", "main",
                           "--policy", str(repo / "policies"), "--data", str(data), str(plan_json)],
                          capture_output=True, text=True, timeout=300)
    try:
        results = json.loads(done.stdout)
    except ValueError:
        raise PolicyError((done.stderr or done.stdout).strip()[-600:] or f"conftest exit {done.returncode}")
    failures = []
    for result in results:
        for item in (result.get("failures") or []) + (result.get("exceptions") or []):
            meta = item.get("metadata") or {}
            failures.append((str(meta.get("rule") or "policy"), str(meta.get("address") or "-"), str(item.get("msg"))))
    return sorted(failures)


def verify_tests(repo: Path) -> tuple[bool, list[str]]:
    """`conftest verify` over policies/: (passed, the failing tests or errors)."""
    done = subprocess.run([conftest(), "verify", "--no-color", "--policy", str(repo / "policies")],
                          capture_output=True, text=True, timeout=300)
    text = done.stdout + done.stderr
    bad = [ln.strip() for ln in text.splitlines() if ln.strip().startswith(("FAIL", "ERR", "Error"))]
    return done.returncode == 0, bad or ([text.strip()[-300:]] if done.returncode else [])
