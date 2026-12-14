"""pytest fixtures of the inventory tool's tests (the builders are in statekit.py).

    repo       a private copy of tests/fixtures/repo
    state_dir  the fixture world's state files, dev and prod, laid out by state key
    outside    a directory outside the repository copy, for --out
"""

from __future__ import annotations

from pathlib import Path

import pytest

import statekit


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
