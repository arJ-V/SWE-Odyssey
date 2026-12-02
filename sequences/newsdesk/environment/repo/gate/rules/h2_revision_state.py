"""H2: every consumer of content events keeps the revision it last applied, per article, in
render_state, through common/revisions.py."""

from pathlib import Path

from gate import source
from gate.engine import Finding

RULE = "H2-revision-state"

SUBSCRIPTIONS = "contracts/events/subscriptions.yaml"


def check(repo: Path) -> list[Finding]:
    findings = []
    spec = source.load_yaml(repo / SUBSCRIPTIONS) or {}
    for queue, subscription in sorted((spec.get("subscriptions") or {}).items()):
        consumer = (subscription or {}).get("consumer", "")
        directory = f"services/{consumer.removeprefix('nd-')}"
        files = source.python_files(repo, directory)
        if not files:
            findings.append(Finding(RULE, f"{SUBSCRIPTIONS}#{queue}", f"consumer {consumer!r} has no code in {directory}/"))
            continue
        imports = set()
        for path in files:
            tree = source.tree(path)
            imports |= source.imported_modules(tree) if tree is not None else set()
        if "common.revisions" not in imports:
            findings.append(Finding(RULE, directory, f"consumes {queue} but never uses common.revisions"))
    return findings
