"""pipeline/settings.yaml as an object. Read once per process."""

from __future__ import annotations

from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
_PATH = Path(__file__).resolve().with_name("settings.yaml")


class Settings(dict):
    def __getattr__(self, name: str):
        try:
            return self[name]
        except KeyError:
            raise AttributeError(f"pipeline/settings.yaml has no setting {name}") from None


_settings: Settings | None = None


def load() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings(yaml.safe_load(_PATH.read_text()) or {})
    return _settings
