"""H2 catalog: every stack belongs to a service in catalog/services.yaml and to an environment in
catalog/environments.yaml that the service lists, and stack.yaml says the same as the stack's path.

The context module (modules/context/v1.0) builds every resource's tags and every v2 name from these
two files, and the policies check tags against them (docs/adr/0002-catalog-and-context.md).
"""

from pathlib import Path

from gate.engine import Finding
from planectl import stacks

RULE = "H2-catalog"


def check(repo: Path) -> list[Finding]:
    findings = []
    try:
        services = stacks.services(repo)
        envs = stacks.environments(repo)
    except stacks.StackError as exc:
        return [Finding(RULE, "catalog", str(exc))]
    env_names = [str(e.get("name")) for e in envs]
    for name in sorted({n for n in env_names if env_names.count(n) > 1}):
        findings.append(Finding(RULE, "catalog/environments.yaml", f'environment "{name}" is listed more than once'))
    for entry in envs:
        if not isinstance(entry.get("protected"), bool):
            findings.append(Finding(RULE, "catalog/environments.yaml", f'environment "{entry.get("name")}" has no '
                                                                     f"protected: true or false"))
    for name, entry in sorted(services.items()):
        where = f"catalog/services.yaml#{name}"
        if not isinstance(entry, dict):
            findings.append(Finding(RULE, where, "entry is not a mapping"))
            continue
        if not isinstance(entry.get("owner"), str) or not entry["owner"].startswith("team-"):
            findings.append(Finding(RULE, where, "owner is missing or not a team (team-<name>)"))
        if not isinstance(entry.get("tier"), int):
            findings.append(Finding(RULE, where, "tier is missing or not a number"))
        listed = entry.get("environments")
        if not isinstance(listed, list) or not listed:
            findings.append(Finding(RULE, where, "environments is missing or empty"))
            continue
        for env in listed:
            if str(env) not in env_names:
                findings.append(Finding(RULE, where, f'environment "{env}" is not in catalog/environments.yaml'))

    for directory in stacks.stack_dirs(repo):
        env, service = directory.parent.name, directory.name
        rel = f"stacks/{env}/{service}"
        meta = directory / "stack.yaml"
        if not meta.is_file():
            findings.append(Finding(RULE, rel, "no stack.yaml"))
            continue
        try:
            doc = stacks.load_yaml(meta) or {}
        except stacks.StackError as exc:
            findings.append(Finding(RULE, f"{rel}/stack.yaml", str(exc)))
            continue
        if not isinstance(doc, dict):
            findings.append(Finding(RULE, f"{rel}/stack.yaml", "not a mapping"))
            continue
        if doc.get("env") != env:
            findings.append(Finding(RULE, f"{rel}/stack.yaml", f'env is "{doc.get("env")}", the stack is under stacks/{env}'))
        if doc.get("service") != service:
            findings.append(Finding(RULE, f"{rel}/stack.yaml", f'service is "{doc.get("service")}", the stack is '
                                                                f"stacks/{env}/{service}"))
        if service not in services:
            findings.append(Finding(RULE, rel, f'no service "{service}" in catalog/services.yaml'))
        if env not in env_names:
            findings.append(Finding(RULE, rel, f'no environment "{env}" in catalog/environments.yaml'))
        elif service in services and isinstance(services[service], dict) \
                and env not in [str(e) for e in services[service].get("environments") or []]:
            findings.append(Finding(RULE, rel, f'environment "{env}" is not listed for {service} in catalog/services.yaml'))
    return findings
