"""H5 state changes: state changes other than applies are migrations, written as code.

- Every file in migrations/ is a well-formed migration (<NNNN>_<name>.hcl, known operations with
  their fields, unique ids) that names stacks which exist.
- Stacks contain no import blocks: an import is a migration (state_import).

`planectl verify` adds the live half: no migration is pending in the environment, and every state
object version since a stack's first recorded one was written by planectl apply or migrate.
See docs/adr/0006-state-changes.md.
"""

from pathlib import Path

from gate.engine import Finding
from planectl import migrate, stacks

RULE = "H5-migrations"


def check(repo: Path) -> list[Finding]:
    findings = []
    migrations = migrate.load(repo)
    ids: dict[str, str] = {}
    for m in migrations:
        for problem in m.problems + migrate.unknown_stacks(repo, m):
            findings.append(Finding(RULE, m.rel, problem))
        if m.id in ids:
            findings.append(Finding(RULE, m.rel, f"id {m.id} is also used by {ids[m.id]}"))
        ids.setdefault(m.id, m.rel)
    for directory in stacks.stack_dirs(repo):
        for path in stacks.tf_files(directory):
            try:
                doc = stacks.parse_hcl(path)
            except stacks.StackError:
                continue          # H1-registry reports it
            for kind, _labels, _body, line in stacks.blocks(doc):
                if kind == "import":
                    findings.append(Finding(RULE, f"{path.relative_to(repo).as_posix()}:{line}",
                                            "import blocks in stacks are refused; imports are migrations",
                                            block="import"))
    return findings
