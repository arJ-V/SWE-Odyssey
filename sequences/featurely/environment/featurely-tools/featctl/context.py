# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""What the tool works with: the repository, the store's places, the house clock, and its own
clients for the online store and the offline store (it reads both itself, never through the
store's code)."""

from __future__ import annotations

import datetime as dt
import os
import re
from pathlib import Path

import yaml

UTC = dt.timezone.utc
DEFAULT_HOME = "/var/lib/featurely"
# The store's own bookkeeping keys that the tool reads and writes (ADR 0003, "System keys").
SYSTEM_KEYS = "fl:_sys:"
KEY_FORMAT_KEY = SYSTEM_KEYS + "key_format"
BUILT_KEY = SYSTEM_KEYS + "built:"


class ToolError(Exception):
    """A failure the tool reports and exits with (code 1, or 2 for a usage error)."""

    def __init__(self, message: str, code: int = 1) -> None:
        super().__init__(message)
        self.code = code


class Context:
    def __init__(self, repo: Path) -> None:
        self.repo = Path(repo)
        self.home = Path(os.environ.get("FEATURELY_HOME") or DEFAULT_HOME)
        self.landing = Path(os.environ.get("FEATURELY_LANDING") or self.home / "landing")
        with open(self.repo / "featurely.yaml", encoding="utf-8") as handle:
            self.settings = yaml.safe_load(handle)
        self._redis = None
        self.cache: dict = {}

    # --- the house clock --------------------------------------------------------------------------
    def now(self) -> dt.datetime:
        pinned = os.environ.get("FEATURELY_NOW")
        if pinned:
            return parse_instant(pinned)
        return dt.datetime.now(UTC)

    def retention_days(self) -> int:
        return int(self.settings["runs"]["retention_days"])

    # --- the online store ---------------------------------------------------------------------------
    def redis_url(self) -> str:
        url = os.environ.get("FEATURELY_REDIS_URL")
        if url:
            return url.strip()
        path = os.environ.get("FEATURELY_REDIS_URL_FILE")
        if path:
            return Path(path).read_text(encoding="utf-8").strip()
        raise ToolError("no online store: set FEATURELY_REDIS_URL or FEATURELY_REDIS_URL_FILE")

    def redis(self):
        if self._redis is None:
            import redis
            self._redis = redis.Redis.from_url(self.redis_url(), socket_timeout=60, socket_connect_timeout=10)
        return self._redis

    # --- the offline store ----------------------------------------------------------------------------
    @property
    def offline_path(self) -> Path:
        return self.home / "offline.duckdb"

    def duckdb(self, read_only: bool = True):
        """The tool's own connection to the offline store (None when there is no store yet)."""
        if not self.offline_path.is_file():
            return None
        import duckdb
        (self.home / "duckdb").mkdir(parents=True, exist_ok=True)
        con = duckdb.connect(str(self.offline_path), read_only=read_only)
        con.execute(f"SET home_directory = '{self.home / 'duckdb'}'")
        con.execute("SET TimeZone = 'UTC'")
        return con

    # --- children -------------------------------------------------------------------------------------
    def child_env(self) -> dict:
        env = dict(os.environ)
        env["FEATURELY_HOME"] = str(self.home)
        env["FEATURELY_LANDING"] = str(self.landing)
        return env


def parse_instant(text: str) -> dt.datetime:
    value = dt.datetime.fromisoformat(text.strip())
    if value.tzinfo is None:
        raise ToolError(f"{text!r}: write instants in UTC with a trailing Z (2026-03-02T06:00:00Z)", 2)
    return value.astimezone(UTC)


def iso(t: dt.datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def duration(text: str) -> dt.timedelta:
    match = re.fullmatch(r"(\d+)([smhd])", str(text).strip())
    if not match:
        raise ToolError(f"{text!r} is not a duration (30m, 48h, 7d)")
    unit = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}[match.group(2)]
    return dt.timedelta(**{unit: int(match.group(1))})
