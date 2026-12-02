"""Access to the files in contracts/: the registries (YAML subset, see yamlish.py) and the JSON
schemas. In a Lambda the directory sits beside common/ in the deployment package; on a
workstation it is the repository's contracts/ directory."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from common import yamlish

CONTRACTS = Path(__file__).resolve().parents[1] / "contracts"


class RegistryError(RuntimeError):
    pass


def path(relative: str) -> Path:
    return CONTRACTS / relative


@lru_cache(maxsize=None)
def load_yaml(relative: str):
    target = path(relative)
    try:
        return yamlish.loads(target.read_text())
    except FileNotFoundError:
        raise RegistryError(f"contracts/{relative} does not exist") from None
    except yamlish.YamlishError as exc:
        raise RegistryError(f"contracts/{relative}: {exc}") from None


@lru_cache(maxsize=None)
def load_json(relative: str):
    target = path(relative)
    try:
        return json.loads(target.read_text())
    except FileNotFoundError:
        raise RegistryError(f"contracts/{relative} does not exist") from None
    except ValueError as exc:
        raise RegistryError(f"contracts/{relative}: {exc}") from None
