"""H1: AWS clients are built in common/clients.py and nowhere else.

Code in services/, common/, tools/ and bin/ must not call boto3.client, boto3.resource or
boto3.Session (or botocore's session) itself. The exceptions are the factory, the two modules it
is built from, and the layer loader, which runs before the shared code can be imported.
"""

import ast
from pathlib import Path

from gate.engine import Finding

RULE = "H1-client-factory"
SCOPE = ("services", "common", "tools", "bin")
EXEMPT = {"common/clients.py", "common/faults.py", "runtime/layers.py"}
BUILDERS = {"client", "resource", "Session", "session", "get_session", "create_client"}
MODULES = {"boto3", "botocore", "aiobotocore"}
FACTORY_HOOKS = ("faults.attach(", "parity.attach(")


def _sources(repo: Path):
    for top in SCOPE:
        base = repo / top
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and (path.suffix == ".py" or top == "bin"):
                yield path


def check(repo: Path) -> list[Finding]:
    findings = []
    for path in _sources(repo):
        relative = path.relative_to(repo).as_posix()
        if relative in EXEMPT:
            continue
        try:
            tree = ast.parse(path.read_text())
        except (SyntaxError, UnicodeDecodeError):
            continue
        aliases: dict[str, str] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for name in node.names:
                    if name.name.split(".")[0] in MODULES:
                        aliases[(name.asname or name.name).split(".")[0]] = name.name
            elif isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] in MODULES:
                for name in node.names:
                    if name.name in BUILDERS:
                        findings.append(Finding(RULE, f"{relative}:{node.lineno}",
                                                f"imports {name.name} from {node.module}; clients come from common/clients.py"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in BUILDERS:
                root = node.func.value
                while isinstance(root, ast.Attribute):
                    root = root.value
                if isinstance(root, ast.Name) and root.id in aliases:
                    findings.append(Finding(RULE, f"{relative}:{node.lineno}",
                                            f"builds an AWS client with {aliases[root.id]}.{node.func.attr}(); "
                                            "clients come from common/clients.py"))
    factory = repo / "common" / "clients.py"
    text = factory.read_text() if factory.is_file() else ""
    for hook in FACTORY_HOOKS:
        if hook not in text:
            findings.append(Finding(RULE, "common/clients.py", f"the factory no longer calls {hook.rstrip('(')} on the clients it builds"))
    return findings
