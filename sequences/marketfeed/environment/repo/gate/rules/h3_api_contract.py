"""H3: the generated API files are what api/openapi.yaml produces, and every route has its code.

api/generated/gateway.json and services/catalog/operations.py are generated from the contract
(apigen/generate.py). They must be up to date, and every handler the contract names must be a
function in services/catalog/ops.py.
"""

import ast
from pathlib import Path

from gate.engine import Finding

RULE = "H3-api-contract"
OPS = "services/catalog/ops.py"


def check(repo: Path) -> list[Finding]:
    import sys
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    from apigen import generate
    try:
        rendered = generate.render(repo)
    except Exception as exc:  # noqa: BLE001 - whatever is wrong with the contract is the finding
        return [Finding(RULE, generate.CONTRACT, f"cannot be generated from: {exc}")]
    findings = [Finding(RULE, path, f"is not what {generate.CONTRACT} generates")
                for path, content in rendered.items()
                if not (repo / path).is_file() or (repo / path).read_text() != content]
    try:
        defined = {node.name for node in ast.parse((repo / OPS).read_text()).body if isinstance(node, ast.FunctionDef)}
    except (OSError, SyntaxError):
        return findings + [Finding(RULE, OPS, "cannot be read")]
    import json
    for route in json.loads(rendered[generate.GATEWAY])["routes"]:
        if route["handler"] and route["handler"] not in defined:
            findings.append(Finding(RULE, f"{generate.CONTRACT}#{route['operation']}",
                                    f"names handler {route['handler']}, which {OPS} does not define"))
    return findings
