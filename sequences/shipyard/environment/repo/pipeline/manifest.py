"""Release manifests: services/<service>/release.yaml.

    service: svc-cart
    release_number: 3            # the service's release counter (docs/adr/0001-release-manifest.md)
    runtime: python3.11
    handler: handler.handler
    timeout: 15
    memory: 128
    config: [currency, max_items]            # keys the service reads; resolved at release time
    secrets: [payment-token]                 # fetched by the service at start-up
    health:
      payload: {action: health}
      expect: {ok: true}

A service whose manifest says `release: legacy-push` is not released by the pipeline yet.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
REQUIRED = ("service", "release_number", "runtime", "handler", "config", "health")


class ManifestError(Exception):
    pass


@dataclasses.dataclass(frozen=True)
class Manifest:
    service: str
    release_number: int
    runtime: str
    handler: str
    timeout: int
    memory: int
    config: tuple[str, ...]
    secrets: tuple[str, ...]
    health_payload: dict
    health_expect: dict
    legacy: bool
    path: Path

    @property
    def directory(self) -> Path:
        return self.path.parent


def parse(path: Path) -> Manifest:
    try:
        raw = yaml.safe_load(path.read_text()) or {}
    except yaml.YAMLError as exc:
        raise ManifestError(f"{path}: not valid YAML ({exc})") from None
    legacy = raw.get("release") == "legacy-push"
    missing = [key for key in REQUIRED if key not in raw and not (legacy and key in ("release_number", "health"))]
    if missing:
        raise ManifestError(f"{path}: missing {', '.join(missing)}")
    if raw["service"] != path.parent.name:
        raise ManifestError(f"{path}: service is {raw['service']!r}, the directory is {path.parent.name!r}")
    health = raw.get("health") or {}
    return Manifest(
        service=raw["service"], release_number=int(raw.get("release_number", 0)), runtime=raw["runtime"],
        handler=raw["handler"], timeout=int(raw.get("timeout", 15)), memory=int(raw.get("memory", 128)),
        config=tuple(raw.get("config") or ()), secrets=tuple(raw.get("secrets") or ()),
        health_payload=dict(health.get("payload") or {}), health_expect=dict(health.get("expect") or {}),
        legacy=legacy, path=path)


def load(service: str, repo: Path = REPO) -> Manifest:
    path = repo / "services" / service / "release.yaml"
    if not path.is_file():
        raise ManifestError(f"services/{service}/release.yaml does not exist")
    return parse(path)


def services(repo: Path = REPO) -> list[str]:
    """Every directory under services/, in name order."""
    return sorted(p.name for p in (repo / "services").iterdir() if p.is_dir() and not p.name.startswith((".", "_")))


def load_all(repo: Path = REPO) -> dict[str, Manifest]:
    return {name: load(name, repo) for name in services(repo)}
