"""pytest fixtures of the gate's tests (helpers in gate_testkit.py).

    repo   a private copy of tests/gate/fixtures/repo with a freshly published registry lock
"""

from __future__ import annotations

from pathlib import Path

import pytest

from gate_testkit import copy_fixture


@pytest.fixture
def repo(tmp_path) -> Path:
    return copy_fixture(tmp_path / "repo")
