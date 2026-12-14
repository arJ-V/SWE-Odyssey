"""Where the store keeps things, and its settings (featurely.yaml).

    FEATURELY_HOME             state outside the repository (default /var/lib/featurely):
                               offline.duckdb, landing/, exports/, scores/, train/, duckdb/
    FEATURELY_LANDING          the landing area (default $FEATURELY_HOME/landing)
    FEATURELY_REDIS_URL        the online store, redis://user:password@host:port/db
    FEATURELY_REDIS_URL_FILE   or a file holding that URL (on the workstation: /shared/agent/redis_url)
    FEATURELY_NOW              the house clock (featurely.clock)

`featctl` runs every entry point of the store with a Config from load(); `cfg.tool` carries what the
tool decided for that call (the definition hash of each version, the versions it refused), see
docs/architecture.md.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import os
from pathlib import Path

import yaml

from featurely import clock

REPO = Path(__file__).resolve().parents[1]
DEFAULT_HOME = "/var/lib/featurely"


@dataclasses.dataclass
class Config:
    repo: Path
    home: Path
    landing: Path
    settings: dict
    tool: dict = dataclasses.field(default_factory=dict)
    _redis: object = dataclasses.field(default=None, repr=False)

    # --- places ---------------------------------------------------------------------------------
    @property
    def offline_path(self) -> Path:
        return self.home / "offline.duckdb"

    @property
    def duckdb_home(self) -> Path:
        return self.home / "duckdb"

    @property
    def exports_dir(self) -> Path:
        return self.home / "exports"

    @property
    def scores_dir(self) -> Path:
        return self.home / "scores"

    @property
    def train_dir(self) -> Path:
        return self.home / "train"

    # --- settings -------------------------------------------------------------------------------
    @property
    def retention_days(self) -> int:
        return int(self.settings["runs"]["retention_days"])

    @property
    def view_expiry(self) -> dt.timedelta:
        return clock.duration(self.settings["online"]["view_expiry"])

    @property
    def counter_expiry(self) -> dt.timedelta:
        return clock.duration(self.settings["online"]["counter_expiry"])

    def definition_sha(self, ref: str) -> str:
        """The definition hash featctl computed for `ref` (recorded with every run it computes)."""
        return str((self.tool.get("definitions") or {}).get(ref, "unknown"))

    def refused(self) -> set[str]:
        """Versions featctl refused for this call (their definition or slot differs from the lock)."""
        return set(self.tool.get("refused") or [])

    # --- the online store -------------------------------------------------------------------------
    def redis_url(self) -> str:
        url = os.environ.get("FEATURELY_REDIS_URL")
        if url:
            return url.strip()
        path = os.environ.get("FEATURELY_REDIS_URL_FILE")
        if path:
            return Path(path).read_text(encoding="utf-8").strip()
        raise RuntimeError("no online store: set FEATURELY_REDIS_URL or FEATURELY_REDIS_URL_FILE")

    def redis(self):
        """A client for the online store (bytes in, bytes out; see featurely.online.codec)."""
        if self._redis is None:
            import redis
            self._redis = redis.Redis.from_url(self.redis_url(), socket_timeout=60, socket_connect_timeout=10)
        return self._redis


def settings(repo: Path = REPO) -> dict:
    with open(repo / "featurely.yaml", encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def load(tool: dict | None = None, repo: Path = REPO) -> Config:
    home = Path(os.environ.get("FEATURELY_HOME") or DEFAULT_HOME)
    landing = Path(os.environ.get("FEATURELY_LANDING") or home / "landing")
    return Config(repo=repo, home=home, landing=landing, settings=settings(repo), tool=dict(tool or {}))
