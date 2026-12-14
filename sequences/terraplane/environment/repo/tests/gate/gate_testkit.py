"""The pieces the gate's tests share: the fixture repository, the rules, and small edits.

The tests run the static rules of this repository (gate/rules/*.py, loaded the way gate/engine.py
loads them) on a copy of tests/gate/fixtures/repo, which passes every rule. Each test breaks one
thing in its copy and checks the finding: the rule, where, the block and the message. The rules read
the repository only, so nothing here needs AWS, OpenTofu or a network; H2-policy's `conftest verify`
half is replaced unless conftest is installed (test_gate_h2_policy.py).

Run from the repository root: `pytest tests/gate` (or `make test`).
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "repo"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _borrow_planectl_packages() -> None:
    """The rules parse HCL with python-hcl2, installed for the `python3` that runs bin/planectl; when
    pytest runs from another environment, borrow that interpreter's packages."""
    try:
        import hcl2  # noqa: F401
        import yaml  # noqa: F401
        return
    except ImportError:
        pass
    python = shutil.which("python3")
    if not python:
        return
    done = subprocess.run([python, "-c", "import json, sys; print(json.dumps(sys.path))"],
                          capture_output=True, text=True)
    for entry in json.loads(done.stdout or "[]") if done.returncode == 0 else []:
        if entry and entry.endswith("site-packages") and entry not in sys.path:
            sys.path.append(entry)


_borrow_planectl_packages()

from gate import engine  # noqa: E402
from planectl import registry  # noqa: E402


def copy_fixture(target: Path) -> Path:
    """A copy of the fixture repository with modules/registry.lock published from its files."""
    shutil.copytree(FIXTURE, target)
    publish_all(target)
    return target


def publish_all(repo: Path, deprecated: tuple[tuple[str, str], ...] = (("queue", "v0.9"),)) -> None:
    entries = {}
    for directory in sorted(p for p in (repo / "modules").glob("*/*") if p.is_dir()):
        key = (directory.parent.name, directory.name)
        entries[key] = {"name": key[0], "version": key[1], "sha256": registry.tree_hash(directory),
                        "status": "deprecated" if key in deprecated else "current"}
    registry.save(repo, entries)


def rules() -> dict:
    """The repository's static rules by id."""
    return {r.RULE: r for r in engine.load_rules(ROOT / "gate" / "rules")}


def findings(repo: Path, rule: str, level: str | None = "FAIL") -> list:
    found = sorted(rules()[rule].check(repo), key=engine.sort_key)
    return [f for f in found if level is None or f.level == level]


def lines(repo: Path, rule: str, level: str | None = "FAIL") -> list[str]:
    return [f.line() for f in findings(repo, rule, level)]


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text()
    assert old in text, f"{path}: {old!r} not found"
    path.write_text(text.replace(old, new, 1))


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def lock(repo: Path) -> dict:
    return json.loads((repo / "modules" / "registry.lock").read_text())
