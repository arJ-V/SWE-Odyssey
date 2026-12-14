"""The shared vectors (sdk/vectors/, ADR 0015) against this SDK. The TypeScript SDK and the
gateway's tests read the same files."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from .caveat import Caveat
from .errors import GkTokenError
from .token import inspect

NOT_A_TOKEN = "not-a-token"


def _load(directory: Path, name: str) -> Dict[str, Any]:
    with open(directory / name, encoding="utf-8") as f:
        return json.load(f)


def _error_of(fn) -> Optional[str]:
    try:
        fn()
    except GkTokenError as e:
        return e.code
    return None


def check(directory: Path) -> List[str]:
    """Every way this SDK disagrees with the vectors in ``directory`` (empty: none)."""
    directory = Path(directory)
    failures: List[str] = []
    tokens = _load(directory, "roots.json")["tokens"]
    by_name = {t["name"]: t["token"] for t in tokens}
    for t in tokens:
        try:
            got = inspect(t["token"]).as_dict()
        except GkTokenError as e:
            failures.append(f"roots.json {t['name']}: inspect raised {e.code}: {e}")
            continue
        if got != t["inspect"]:
            failures.append(f"roots.json {t['name']}: inspect gave {got}, the vector says {t['inspect']}")
        if inspect(t["token"]).signature.hex() != t["signature_hex"]:
            failures.append(f"roots.json {t['name']}: the signature bytes differ")
    for case in _load(directory, "malformed.json")["cases"]:
        got = _error_of(lambda: inspect(case["token"]))
        if got != case["inspect_error"]:
            failures.append(f"malformed.json {case['name']}: inspect gave {got or 'no error'}, the vector says {case['inspect_error'] or 'no error'}")
    children = _load(directory, "children.json")
    for c in children["children"]:
        try:
            got = Caveat.of(c["caveat"]).to_request(inspect(by_name[c["parent"]]))
        except GkTokenError as e:
            failures.append(f"children.json {c['name']}: raised {e.code}: {e}")
            continue
        if got != c["request"]:
            failures.append(f"children.json {c['name']}: request {got}, the vector says {c['request']}")
    for c in children["refused"]:
        parent = by_name[c["parent"]] if c["parent"] is not None else NOT_A_TOKEN
        got = _error_of(lambda: Caveat.of(c["caveat"]).to_request(inspect(parent)))
        if got != c["error"]:
            failures.append(f"children.json refused {c['name']}: {got or 'no error'}, the vector says {c['error']}")
    return failures
