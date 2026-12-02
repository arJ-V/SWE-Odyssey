"""H4: personal values are tokenized before they leave a service (docs/adr/0004-tokenization.md).

Declared personal fields are passed as pii(...), nothing else is, and only common/audit.py and the
log forwarder write to the audit stream or to the audit log groups.
"""

import ast
from pathlib import Path

from common import taxonomy
from gate.calls import audit_calls, service_files
from gate.engine import Finding

RULE = "H4-tokenization"
STREAM_WRITES = {"put_record", "put_records", "put_log_events"}
ALLOWED = {"services/forwarder/handler.py"}


def check(repo: Path) -> list[Finding]:
    findings = []
    try:
        types = taxonomy.load(repo / "taxonomy")
    except ValueError:
        types = {}     # H1 reports files that do not load
    for call in audit_calls(repo):
        spec = types.get(call.event_type or "")
        if spec is None:
            continue
        where = f"{call.path}:{call.line}"
        for name, marked in sorted(call.fields.items()):
            if name in spec.tokenized and not marked:
                findings.append(Finding(RULE, where, f"passes {call.event_type}.{name}, which the taxonomy declares personal or linkable, without pii(...)"))
            if marked and name not in spec.tokenized and name in spec.fields:
                findings.append(Finding(RULE, where, f"passes {call.event_type}.{name} as pii(...), but the taxonomy declares it neither personal nor linkable"))
    for path in service_files(repo) + sorted((repo / "tools").glob("*.py")):
        where = path.relative_to(repo).as_posix()
        if where in ALLOWED:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in STREAM_WRITES:
                findings.append(Finding(RULE, f"{where}:{node.lineno}", f"calls {node.func.attr}() itself instead of going through common/audit.py"))
    return findings
