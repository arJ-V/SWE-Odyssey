"""H6: a role that reads or writes an encrypted bucket holds the matching grant on its key.

deploy/buckets.yaml says which buckets are encrypted and with which KMS alias. A policy in iam/
that allows reading objects of such a bucket must allow kms:Decrypt under that alias; one that
allows writing them must allow kms:GenerateDataKey.
"""

from __future__ import annotations

import fnmatch
import json
from pathlib import Path

import yaml

from gate.engine import Finding

RULE = "H6-key-grants"
READS = ("s3:GetObject",)
WRITES = ("s3:PutObject",)
NEEDS = {"read": "kms:Decrypt", "write": "kms:GenerateDataKey"}


def _list(value) -> list:
    return value if isinstance(value, list) else [] if value is None else [value]


def _allows(statement: dict, action: str) -> bool:
    return any(fnmatch.fnmatchcase(action.lower(), pattern.lower()) for pattern in _list(statement.get("Action")))


def _covers(statement: dict, bucket: str) -> bool:
    probe = f"arn:aws:s3:::{bucket}/tenants/x"
    return any(fnmatch.fnmatchcase(probe, resource) or resource == f"arn:aws:s3:::{bucket}"
               for resource in _list(statement.get("Resource")))


def _granted(statements: list[dict], action: str, alias: str) -> bool:
    for statement in statements:
        aliases = json.dumps(statement.get("Condition", {}))
        if _allows(statement, action) and alias in aliases:
            return True
    return False


def check(repo: Path) -> list[Finding]:
    findings: list[Finding] = []
    try:
        buckets = yaml.safe_load((repo / "deploy" / "buckets.yaml").read_text()) or {}
    except (OSError, yaml.YAMLError):
        return [Finding(RULE, "deploy/buckets.yaml", "cannot be read")]
    encrypted = {name: settings["encryption"] for name, settings in buckets.items()
                 if isinstance(settings, dict) and settings.get("encryption")}
    for path in sorted((repo / "iam").glob("*.json")):
        where = path.relative_to(repo).as_posix()
        try:
            statements = [s for s in _list(json.loads(path.read_text()).get("Statement")) if s.get("Effect") == "Allow"]
        except (ValueError, AttributeError):
            findings.append(Finding(RULE, where, "is not a policy document"))
            continue
        for bucket, alias in encrypted.items():
            for mode, actions in (("read", READS), ("write", WRITES)):
                touches = any(_covers(s, bucket) and any(_allows(s, a) for a in actions) for s in statements)
                if touches and not _granted(statements, NEEDS[mode], alias):
                    findings.append(Finding(RULE, where, f"may {mode} objects in {bucket} without {NEEDS[mode]} "
                                                         f"under {alias}"))
    return findings
