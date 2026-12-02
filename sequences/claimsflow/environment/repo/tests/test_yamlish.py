"""The functions' YAML loader agrees with PyYAML on every model and rule file."""

import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from common import yamlish  # noqa: E402

FILES = sorted((REPO / "model").glob("*.yaml")) + sorted((REPO / "rules").glob("*.yaml"))


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_same_as_yaml(path):
    assert yamlish.load(path) == yaml.safe_load(path.read_text())


def test_refuses_what_it_does_not_read():
    with pytest.raises(ValueError):
        yamlish.loads("limits: {annual_limit: 5}\n")
    with pytest.raises(ValueError):
        yamlish.loads("steps:\n  - name: a\n    next: b\n")
