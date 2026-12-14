"""pytest fixtures of tagaudit's tests.

    repo   a private copy of tests/fixtures/repo, which passes the audit; each test breaks one thing

tagaudit parses HCL with python-hcl2 (planectl's parser), installed for the `python3` that runs
bin/planectl; the inventory tool's statekit borrows that interpreter's packages when pytest runs from
another environment.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(TOOL), str(TOOL.parent / "inventory" / "tests")]

import statekit  # noqa: E402,F401  (borrows python-hcl2 and PyYAML when needed)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "repo"


@pytest.fixture
def repo(tmp_path) -> Path:
    target = tmp_path / "repo"
    shutil.copytree(FIXTURE, target)
    return target
