"""H3: every configuration key and secret a manifest declares has a starting value in config/."""

from pathlib import Path

import yaml

from gate.engine import Finding

RULE = "H3-config-contract"


def check(repo: Path) -> list[Finding]:
    findings = []
    parameters = yaml.safe_load((repo / "config" / "parameters.yaml").read_text()) or {}
    secrets = yaml.safe_load((repo / "config" / "secrets.yaml").read_text()) or {}
    for path in sorted((repo / "services").glob("*/release.yaml")):
        try:
            manifest = yaml.safe_load(path.read_text()) or {}
        except yaml.YAMLError:
            continue   # H1 reports it
        service = path.parent.name
        where = f"services/{service}/release.yaml"
        for environment, services in parameters.items():
            have = set((services or {}).get(service) or {})
            for key in manifest.get("config") or []:
                if key not in have:
                    findings.append(Finding(RULE, where, f"declares config key {key}, which config/parameters.yaml "
                                                         f"has no value for in {environment}"))
            for key in sorted(have - set(manifest.get("config") or [])):
                findings.append(Finding(RULE, "config/parameters.yaml",
                                        f"has {environment} value {service}/{key}, which {where} does not declare"))
        for name in manifest.get("secrets") or []:
            if name not in (secrets.get(service) or {}):
                findings.append(Finding(RULE, where, f"declares secret {name}, which config/secrets.yaml has no placeholder for"))
    return findings
