"""H3: the lake bucket and the index are written in one place, common/partition.py
(docs/adr/0003-rewrite-records.md)."""

import ast
from pathlib import Path

from gate.engine import Finding

RULE = "H3-single-writer"
WRITER = "common/partition.py"
S3_WRITES = {"put_object", "delete_object", "delete_objects", "copy_object", "upload_fileobj", "upload_file",
             "create_multipart_upload"}
TABLE_WRITES = {"put_item", "update_item", "delete_item", "batch_write_item", "transact_write_items",
                "execute_statement"}
LAKE_NAMES = ("LAKE_BUCKET", "al-lake")
INDEX_NAMES = ("INDEX_TABLE", "lake_index")


def _source_files(repo: Path) -> list[Path]:
    files = [repo / "bin" / "lakectl"]
    for top in ("common", "services", "tools", "deploy"):
        files += [p for p in (repo / top).rglob("*.py") if "__pycache__" not in p.parts]
    return sorted(p for p in files if p.is_file())


def check(repo: Path) -> list[Finding]:
    findings = []
    for path in _source_files(repo):
        where = path.relative_to(repo).as_posix()
        if where == WRITER:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            method = node.func.attr
            text = ast.unparse(node)
            if method in S3_WRITES and any(name in text for name in LAKE_NAMES):
                findings.append(Finding(RULE, f"{where}:{node.lineno}", f"calls {method}() on the lake bucket outside {WRITER}"))
            if method in TABLE_WRITES and any(name in text for name in INDEX_NAMES):
                findings.append(Finding(RULE, f"{where}:{node.lineno}", f"calls {method}() on the index outside {WRITER}"))
    return findings
