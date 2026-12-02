"""H3: output paths and the cache manifest. Keys in the site bucket are built by common/paths.py,
and objects are written or deleted only through common/site.py, which records each change in the
cache manifest."""

from pathlib import Path

from gate import source
from gate.engine import Finding

RULE = "H3-site-writes"

PATHS = "common/paths.py"
WRITERS = ("common/site.py", "common/manifest.py")
WRITE_CALLS = ("put_object", "delete_object", "delete_objects", "copy_object", "upload_file", "upload_fileobj")
KEY_PARTS = ("index.html", "index.json", "cache-manifest.json")


def check(repo: Path) -> list[Finding]:
    findings = []
    for path in source.python_files(repo):
        relative = source.rel(repo, path)
        tree = source.tree(path)
        if tree is None:
            continue
        if relative not in WRITERS:
            for name, line in source.called_attributes(tree):
                if name in WRITE_CALLS:
                    findings.append(Finding(RULE, f"{relative}:{line}", f"calls {name}() instead of going through common/site.py"))
        if relative != PATHS:
            for value, line in source.string_constants(tree):
                for part in KEY_PARTS:
                    if part in value:
                        findings.append(Finding(RULE, f"{relative}:{line}", f"spells out {part!r}; site keys are built in {PATHS}"))
    return findings
