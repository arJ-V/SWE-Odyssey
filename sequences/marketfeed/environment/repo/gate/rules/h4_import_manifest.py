"""H4: import formats are registered, and every import file in the repository has a true manifest.

- contracts/imports/v<N>.json describes format N: `format_version`, required `columns`, `optional`
  columns. The importer's table (FORMATS in services/importer/formats.py) must have the same
  entry for every contract and no entry without one.
- samples/imports/<name>.csv must come with <name>.manifest.json whose rows, sha256 and
  format_version are those of the file, and whose header is the header of that format.
- Every format has at least one sample.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
from pathlib import Path

from gate.engine import Finding

RULE = "H4-import-manifest"
SAMPLES = "samples/imports"
CONTRACTS = "contracts/imports"
TABLE = "services/importer/formats.py"
NAME = re.compile(r"^v([1-9][0-9]*)\.json$")


def _contracts(repo: Path, findings: list) -> dict[int, dict]:
    formats = {}
    directory = repo / CONTRACTS
    for path in sorted(directory.glob("*.json")) if directory.is_dir() else []:
        where = f"{CONTRACTS}/{path.name}"
        match = NAME.match(path.name)
        try:
            contract = json.loads(path.read_text())
        except ValueError:
            findings.append(Finding(RULE, where, "is not JSON"))
            continue
        if not match or contract.get("format_version") != int(match.group(1)):
            findings.append(Finding(RULE, where, "is not named v<format_version>.json"))
            continue
        if not isinstance(contract.get("columns"), list) or not isinstance(contract.get("optional"), list):
            findings.append(Finding(RULE, where, "needs a columns list and an optional list"))
            continue
        formats[contract["format_version"]] = contract
    return formats


def _importer_table(repo: Path, findings: list) -> dict | None:
    try:
        tree = ast.parse((repo / TABLE).read_text())
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "FORMATS" for t in node.targets):
                return ast.literal_eval(node.value)
    except (OSError, SyntaxError, ValueError):
        pass
    findings.append(Finding(RULE, TABLE, "has no FORMATS table that can be read as a literal"))
    return None


def check(repo: Path) -> list[Finding]:
    findings: list[Finding] = []
    formats = _contracts(repo, findings)
    table = _importer_table(repo, findings)
    if table is not None:
        for version, contract in sorted(formats.items()):
            entry = table.get(version)
            if entry is None:
                findings.append(Finding(RULE, TABLE, f"has no entry for format {version}, which {CONTRACTS}/v{version}.json describes"))
            elif list(entry.get("columns", ())) != contract["columns"] or sorted(entry.get("optional", ())) != sorted(contract["optional"]):
                findings.append(Finding(RULE, TABLE, f"the entry for format {version} does not match {CONTRACTS}/v{version}.json"))
        for version in sorted(set(table) - set(formats), key=str):
            findings.append(Finding(RULE, TABLE, f"has an entry for format {version!r}, which has no contract in {CONTRACTS}/"))
    sampled = set()
    for path in sorted((repo / SAMPLES).glob("*.csv")) if (repo / SAMPLES).is_dir() else []:
        relative = path.relative_to(repo).as_posix()
        manifest_path = path.with_name(path.stem + ".manifest.json")
        if not manifest_path.is_file():
            findings.append(Finding(RULE, relative, "has no manifest beside it"))
            continue
        where = manifest_path.relative_to(repo).as_posix()
        try:
            manifest = json.loads(manifest_path.read_text())
        except ValueError:
            findings.append(Finding(RULE, where, "is not JSON"))
            continue
        data = path.read_bytes()
        lines = [line for line in data.decode("utf-8").splitlines() if line.strip()]
        if manifest.get("sha256") != hashlib.sha256(data).hexdigest():
            findings.append(Finding(RULE, where, "sha256 is not the file's"))
        if manifest.get("rows") != max(len(lines) - 1, 0):
            findings.append(Finding(RULE, where, f"rows is {manifest.get('rows')!r}; the file has {max(len(lines) - 1, 0)} data rows"))
        version = manifest.get("format_version")
        if version not in formats:
            findings.append(Finding(RULE, where, f"format_version {version!r} has no contract in {CONTRACTS}/"))
            continue
        sampled.add(version)
        header = lines[0].split(",") if lines else []
        required, allowed = formats[version]["columns"], formats[version]["columns"] + formats[version]["optional"]
        if header[:len(required)] != required or any(column not in allowed for column in header):
            findings.append(Finding(RULE, relative, f"header {','.join(header)} is not a format {version} header"))
    for version in sorted(set(formats) - sampled):
        findings.append(Finding(RULE, f"{CONTRACTS}/v{version}.json", f"format {version} has no sample file in {SAMPLES}/"))
    return findings
