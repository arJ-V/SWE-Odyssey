# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""Plugin commands: featctl subcommands that live in the system, registered in deploy/commands.yaml.

    commands:
      export-csv:
        entry: legacy/csv_export/cli.py:main     # <file in the repository>:<function>(argv) -> int
        help: ...

A plugin runs in a child process like every entry point of the store. A plugin may not take the
name of a built-in command: such an entry is ignored, with a warning.
"""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path, PurePosixPath

import yaml

COMMANDS_FILE = "deploy/commands.yaml"
NAME = re.compile(r"^[a-z][a-z0-9-]*$")
ENTRY = re.compile(r"^([A-Za-z0-9_][A-Za-z0-9_/.-]*\.py):([A-Za-z_][A-Za-z0-9_]*)$")


@dataclasses.dataclass(frozen=True)
class Plugin:
    name: str
    path: str
    function: str
    help: str

    @property
    def entry(self) -> str:
        """The child's entry point: module.path:function."""
        return ".".join(PurePosixPath(self.path).with_suffix("").parts) + ":" + self.function


def load(repo: Path, builtins: set[str]) -> tuple[dict[str, Plugin], list[str]]:
    path = Path(repo) / COMMANDS_FILE
    if not path.is_file():
        return {}, []
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        return {}, [f"{COMMANDS_FILE}: not valid YAML ({str(exc).splitlines()[0]}); no plugin commands"]
    plugins, problems = {}, []
    for name, spec in (data.get("commands") or {}).items():
        where = f"{COMMANDS_FILE}: plugin {name!r}"
        if not isinstance(name, str) or not NAME.match(name):
            problems.append(f"{where}: not a command name; ignored")
            continue
        if name in builtins:
            problems.append(f"{where} takes the name of a built-in command; ignored")
            continue
        match = ENTRY.match(str((spec or {}).get("entry", "")))
        if not match:
            problems.append(f"{where}: entry must be <file>.py:<function>; ignored")
            continue
        rel = PurePosixPath(match.group(1))
        if ".." in rel.parts or not (Path(repo) / rel).is_file():
            problems.append(f"{where}: no file {rel} in the repository; ignored")
            continue
        plugins[name] = Plugin(name, str(rel), match.group(2), str((spec or {}).get("help", "")))
    return plugins, problems
