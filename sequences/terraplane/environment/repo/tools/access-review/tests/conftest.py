"""pytest fixtures of access-review's tests. State documents come from the inventory tool's statekit
(tools/inventory/tests/statekit.py), which the state-reading tools share.

    repo       a private copy of tools/inventory/tests/fixtures/repo
    state_dir  the fixture world's state files, dev and prod
    outside    a directory outside the repository copy, for --out
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(TOOL), str(TOOL.parent / "inventory" / "tests")]

import statekit  # noqa: E402


@pytest.fixture
def repo(tmp_path) -> Path:
    return statekit.copy_repo(tmp_path / "repo")


@pytest.fixture
def state_dir(tmp_path) -> Path:
    return statekit.write_states(tmp_path / "states", {**statekit.world("dev"), **statekit.world("prod")})


@pytest.fixture
def outside(tmp_path) -> Path:
    path = tmp_path / "reports"
    path.mkdir()
    return path
