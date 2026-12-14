"""H1 module registry: stacks compose published, immutable house modules and declare nothing else.

- Every module directory modules/<name>/<version>/ is published in modules/registry.lock, with the
  hash of its files; every published version has its directory.
- A stack declares only terraform, provider, variable, module, moved, removed, locals and output
  blocks (import blocks are H5's), and every module it calls is a published version.
- Calls of a deprecated version are reported as warnings.

See docs/adr/0001-module-registry.md.
"""

from pathlib import Path

from gate.engine import Finding
from planectl import registry, stacks

RULE = "H1-registry"
ALLOWED = {"terraform", "provider", "variable", "module", "moved", "removed", "locals", "output"}
OTHER_RULES = {"import"}   # reported by H5-migrations


def _label(kind: str, labels: tuple) -> str:
    return " ".join([kind] + [f'"{label}"' for label in labels])


def check(repo: Path) -> list[Finding]:
    findings = []
    try:
        lock = registry.load(repo)
    except registry.RegistryError as exc:
        return [Finding(RULE, registry.LOCK, str(exc))]
    root = repo / "modules"
    for directory in sorted(p for p in root.glob("*/*") if p.is_dir()):
        name, version = directory.parent.name, directory.name
        entry = lock.get((name, version))
        rel = f"modules/{name}/{version}"
        if entry is None:
            findings.append(Finding(RULE, rel, "directory is not published in modules/registry.lock"))
        elif registry.tree_hash(directory) != entry.get("sha256"):
            findings.append(Finding(RULE, rel, "contents differ from the hash published in modules/registry.lock"))
    for (name, version) in sorted(lock):
        if not (root / name / version).is_dir():
            findings.append(Finding(RULE, f"{registry.LOCK}#{name}@{version}", "published version has no directory"))

    for directory in stacks.stack_dirs(repo):
        for path in stacks.tf_files(directory):
            rel = path.relative_to(repo).as_posix()
            try:
                doc = stacks.parse_hcl(path)
            except stacks.StackError as exc:
                findings.append(Finding(RULE, rel, str(exc)))
                continue
            for kind, labels, body, line in stacks.blocks(doc):
                where = f"{rel}:{line}"
                if kind not in ALLOWED and kind not in OTHER_RULES:
                    findings.append(Finding(RULE, where, "stacks declare only terraform, provider, variable, module, "
                                                         "moved, removed, locals and output blocks",
                                            block=_label(kind, labels)))
                    continue
                if kind != "module":
                    continue
                source = str(body.get("source", ""))
                found = stacks.module_dir(repo, directory, source)
                entry = lock.get(found) if found else None
                if entry is None or not (repo / "modules" / found[0] / found[1]).is_dir():
                    findings.append(Finding(RULE, where, f"source {source} is not a published version in "
                                                         f"modules/registry.lock", block=_label(kind, labels)))
                elif entry.get("status") == "deprecated":
                    findings.append(Finding(RULE, where, f"{found[0]}/{found[1]} is deprecated",
                                            block=_label(kind, labels), level="WARN"))
    return findings
