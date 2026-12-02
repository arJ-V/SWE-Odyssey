"""H3: task tokens stay in review_tasks (docs/adr/0003-review-tasks.md).

Whoever holds a task token can answer for the adjuster. Only the functions that open and complete
review tasks may handle one, and even they never put it into an event, a queue message, a log
line or an answer.
"""

import ast
from pathlib import Path

import yaml

from gate.engine import Finding

RULE = "H3-task-tokens"
SINKS = ("publish", "transition", "annotate", "put_events", "send_message", "info", "warning", "error", "exception",
         "debug", "print", "answer", "dumps")


def holders(repo: Path) -> set[str]:
    return set((yaml.safe_load((repo / "model" / "token_holders.yaml").read_text()) or {}).get("holders") or [])


def check(repo: Path) -> list[Finding]:
    findings, allowed = [], holders(repo)
    for directory in ("common", "services", "tools", "bin"):
        for path in sorted((repo / directory).rglob("*")):
            if not path.is_file() or path.suffix not in (".py", "") or "__pycache__" in path.parts:
                continue
            where = path.relative_to(repo).as_posix()
            try:
                text = path.read_text()
                tree = ast.parse(text)
            except (UnicodeDecodeError, SyntaxError):
                continue
            if "task_token" not in text and "taskToken" not in text and "Task.Token" not in text:
                continue
            if where not in allowed:
                findings.append(Finding(RULE, where, "handles task tokens but is not listed in model/token_holders.yaml"))
                continue
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
                if name in SINKS and "token" in (ast.get_source_segment(text, node) or "").lower():
                    findings.append(Finding(RULE, f"{where}:{node.lineno}", f"passes a task token to {name}()"))
    return findings
