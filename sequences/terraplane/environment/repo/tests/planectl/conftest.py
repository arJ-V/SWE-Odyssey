"""pytest fixtures of planectl's tests (the fakes themselves are in planectl_testkit.py).

    repo      a private copy of tests/planectl/fixtures/repo
    outside   a directory outside that copy, for --json-out
    states    state objects from a dict instead of tp-tfstate (common.read_state)
    account   a FakeAccount instead of AWS (common.client)
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from planectl_testkit import FIXTURES, FakeAccount, States


@pytest.fixture
def repo(tmp_path) -> Path:
    """A private copy of the fixture repository."""
    target = tmp_path / "repo"
    shutil.copytree(FIXTURES / "repo", target)
    return target


@pytest.fixture
def outside(tmp_path) -> Path:
    """A directory outside the repository copy, for --json-out."""
    path = tmp_path / "reports"
    path.mkdir()
    return path


@pytest.fixture
def states(monkeypatch) -> States:
    from planectl.commands import common
    fake = States()
    monkeypatch.setattr(common, "read_state", fake)
    return fake


@pytest.fixture
def account(monkeypatch) -> FakeAccount:
    from planectl.commands import common
    fake = FakeAccount()
    monkeypatch.setattr(common, "client", fake.client)
    return fake
