"""What every check of the monitor is given: the moment measured, the registry, the lock, the spec,
the saved history, and the stores, opened when a check asks.

A check reads the offline store only through `ctx.offline()`, a read-only connection the check
closes when it is done (`with ctx.offline() as con:`): the parity check opens the store on its own,
and DuckDB does not let one process hold the file read-only and read-write at once.
"""

from __future__ import annotations

import contextlib
import dataclasses
import datetime as dt

from featurely import clock, registry as registry_module
from featurely.errors import UsageError
from featurely.monitor import history as history_module, lockfile, spec as spec_module
from featurely.offline import db

PLATFORM = "platform"


@dataclasses.dataclass
class Context:
    cfg: object
    at: dt.datetime                      # aware UTC
    registry: registry_module.Registry
    lock: lockfile.Lock
    spec: spec_module.MonitorSpec
    refs: tuple[str, ...] | None = None  # None: every online version
    client: object = None                # a FeatureClient (or a test's double); made on first use
    options: dict = dataclasses.field(default_factory=dict)   # per-check options (drift's dataset, ...)
    past: object = None                  # featurely.monitor.history.History of the saved runs

    # --- versions -------------------------------------------------------------------------------
    def versions(self, mode: str | None = None) -> list:
        """The online versions monitored (all, or the `refs` asked for), of `mode` when given."""
        out = self.registry.online()
        if self.refs is not None:
            out = [v for v in out if v.ref in self.refs]
        if mode is not None:
            out = [v for v in out if v.mode == mode]
        return out

    def owner(self, ref: str | None) -> str:
        if ref is None:
            return PLATFORM
        try:
            return self.registry.version(ref).owner or PLATFORM
        except UsageError:
            return PLATFORM

    def readers(self, ref: str) -> list[str]:
        """The consumers registry/consumers.yaml declares as reading `ref`."""
        return sorted(name for name, item in (self.registry.consumers or {}).items()
                      if ref in ((item or {}).get("reads") or []))

    # --- the stores -----------------------------------------------------------------------------
    @contextlib.contextmanager
    def offline(self):
        if not self.cfg.offline_path.is_file():
            raise UsageError(f"no offline store at {self.cfg.offline_path} (`bin/featctl deploy --all`)")
        con = db.connect(self.cfg, read_only=True)
        try:
            yield con
        finally:
            con.close()

    def redis(self):
        return self.cfg.redis()

    def sdk(self):
        if self.client is None:
            from featurely.sdk import FeatureClient
            self.client = FeatureClient(self.cfg, now=self.at)
        return self.client

    # --- time -----------------------------------------------------------------------------------
    @property
    def at_naive(self) -> dt.datetime:
        return clock.to_naive_utc(self.at)

    @property
    def window_start(self) -> dt.datetime:
        """00:00Z of the first day of the history window (naive UTC, as meta.runs stores it)."""
        first = clock.day_start(self.at) - dt.timedelta(days=self.spec.history_days - 1)
        return clock.to_naive_utc(first)


def hours(delta: dt.timedelta) -> float:
    return round(delta.total_seconds() / 3600.0, 3)


def make(cfg, at=None, refs=None, spec=None, client=None, options=None, past=None) -> Context:
    reg = registry_module.load(cfg.repo)
    moment = clock.parse(at) if isinstance(at, str) else clock.as_utc(at) if at else clock.now()
    if refs:
        online = {v.ref for v in reg.online()}
        for ref in refs:
            reg.version(ref)
            if ref not in online:
                raise UsageError(f"{ref} is not served online; the monitor watches online versions")
    return Context(cfg=cfg, at=moment, registry=reg, lock=lockfile.load(cfg.repo),
                   spec=spec or spec_module.load(cfg.repo), refs=tuple(refs) if refs else None, client=client,
                   options=dict(options or {}), past=past if past is not None else history_module.load(cfg))
