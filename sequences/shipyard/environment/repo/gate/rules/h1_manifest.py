"""H1: every service has a release manifest, and the manifest declares what the service reads."""

import json
import re
from pathlib import Path

import yaml

from gate.engine import Finding

RULE = "H1-release-manifest"
REQUIRED = ("service", "runtime", "handler", "config")
PIPELINE_ONLY = ("release_number", "health")
CONFIG_READ = re.compile(r"""\b(?:cfg|config)(?:\[|\.get\()\s*["']([A-Za-z0-9_]+)["']""")
SECRET_READ = re.compile(r"""\bsecret\(\s*["']([A-Za-z0-9_-]+)["']""")
SECRETS_ARG = re.compile(r"secrets\s*=\s*\(([^)]*)\)")


def _secrets_used(text: str) -> set[str]:
    used = set(SECRET_READ.findall(text))
    for group in SECRETS_ARG.findall(text):
        used |= set(re.findall(r"""["']([A-Za-z0-9_-]+)["']""", group))
    return used


def check(repo: Path) -> list[Finding]:
    findings = []
    for directory in sorted(p for p in (repo / "services").iterdir() if p.is_dir() and not p.name.startswith((".", "_"))):
        where = f"services/{directory.name}/release.yaml"
        path = directory / "release.yaml"
        if not path.is_file():
            findings.append(Finding(RULE, f"services/{directory.name}", "has no release.yaml"))
            continue
        try:
            manifest = yaml.safe_load(path.read_text()) or {}
        except yaml.YAMLError:
            findings.append(Finding(RULE, where, "is not valid YAML"))
            continue
        legacy = manifest.get("release") == "legacy-push"
        for field in REQUIRED + (() if legacy else PIPELINE_ONLY):
            if field not in manifest:
                findings.append(Finding(RULE, where, f"does not declare {field}"))
        if manifest.get("service") != directory.name:
            findings.append(Finding(RULE, where, f"declares service {manifest.get('service')!r}"))
        health = manifest.get("health") or {}
        if not legacy and not (isinstance(health, dict) and health.get("payload") and health.get("expect")):
            findings.append(Finding(RULE, where, "health check has no payload or no expected result"))
        declared = set(manifest.get("config") or [])
        secrets = set(manifest.get("secrets") or [])
        for source in sorted(directory.rglob("*.py")):
            text = source.read_text()
            relative = source.relative_to(repo).as_posix()
            for key in sorted(set(CONFIG_READ.findall(text)) - declared):
                findings.append(Finding(RULE, relative, f"reads config key {key}, which {where} does not declare"))
            for name in sorted(_secrets_used(text) - secrets):
                findings.append(Finding(RULE, relative, f"reads secret {name}, which {where} does not declare"))
        policy_path = repo / "iam" / f"{directory.name}.json"
        if not policy_path.is_file():
            findings.append(Finding(RULE, f"iam/{directory.name}.json", "does not exist"))
            continue
        policy = json.loads(policy_path.read_text())
        allowed = []
        for statement in policy.get("Statement", []):
            actions = statement.get("Action", [])
            if "secretsmanager:GetSecretValue" in ([actions] if isinstance(actions, str) else actions):
                resources = statement.get("Resource", [])
                allowed += [resources] if isinstance(resources, str) else resources
        for name in sorted(secrets):
            if not any(f":secret:shipyard/{directory.name}/{name}" in resource for resource in allowed):
                findings.append(Finding(RULE, f"iam/{directory.name}.json",
                                        f"does not let the service read its declared secret {name}"))
        for resource in allowed:
            match = re.search(rf":secret:shipyard/{re.escape(directory.name)}/([A-Za-z0-9_-]+?)\*?$", resource)
            if not match or match.group(1) not in secrets:
                findings.append(Finding(RULE, f"iam/{directory.name}.json",
                                        f"grants {resource}, which is not a secret {where} declares"))
    return findings
