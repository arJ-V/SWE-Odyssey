"""The feature registry as the store reads it: registry/features/<name>.yaml, views.yaml,
entities.yaml and consumers.yaml (docs/registry.md, ADR 0001).

A ref names one version of one feature: `<name>@<version>`, e.g. `customer_sessions_30d@1` (C2).
Publishing and the lock (registry/registry.lock) belong to `featctl publish`; the store never
writes them.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import re
from pathlib import Path

import yaml

from featurely import clock
from featurely.errors import UnknownRef, UsageError

REF = re.compile(r"^([a-z][a-z0-9_]*)@([1-9][0-9]*)$")
SQL_TYPES = {"int": "BIGINT", "money": "BIGINT", "float64": "DOUBLE", "bool": "BOOLEAN", "string": "VARCHAR"}
SERVED = ("published", "deprecated")


def parse_ref(ref: str) -> tuple[str, int]:
    match = REF.match(ref or "")
    if not match:
        raise UsageError(f"{ref!r} is not a ref (<name>@<version>, e.g. customer_sessions_30d@1)")
    return match.group(1), int(match.group(2))


@dataclasses.dataclass(frozen=True)
class Version:
    name: str
    version: int
    entity: str
    view: str
    owner: str
    status: str
    dtype: str
    mode: str
    window: str
    online: bool
    ttl: str
    policy: str
    fill_value: object
    sql: str | None
    stream: dict | None
    lag: str = "none"   # batch: how long after its cutoff a run is served from (registry entry)

    @property
    def ref(self) -> str:
        return f"{self.name}@{self.version}"

    @property
    def column(self) -> str:
        """Its column in training sets, and its run table's name: <name>__v<k>."""
        return f"{self.name}__v{self.version}"

    @property
    def table(self) -> str:
        return f"snap.{self.column}"

    @property
    def sql_type(self) -> str:
        return SQL_TYPES[self.dtype]

    @property
    def window_days(self) -> int | None:
        """Days of the window (`30d`), None for all history."""
        return None if self.window == "all" else clock.duration(self.window).days

    @property
    def ttl_delta(self) -> dt.timedelta | None:
        return None if str(self.ttl) in ("none", "None") else clock.duration(self.ttl)

    @property
    def lag_delta(self) -> dt.timedelta | None:
        return None if str(self.lag) in ("none", "None") else clock.duration(self.lag)

    @property
    def handler_module(self) -> str:
        return f"featurely.stream.handlers.{self.name}_v{self.version}"

    @property
    def inputs(self) -> list[str]:
        return list((self.stream or {}).get("inputs") or [])

    @property
    def aggregation(self) -> str:
        return str((self.stream or {}).get("aggregation") or "")

    @property
    def served(self) -> bool:
        return self.status in SERVED


class Registry:
    def __init__(self, repo: Path) -> None:
        self.repo = Path(repo)
        root = self.repo / "registry"
        self.views: dict = _yaml(root / "views.yaml").get("views", {})
        self.entities: dict = _yaml(root / "entities.yaml").get("entities", {})
        self.consumers: dict = _yaml(root / "consumers.yaml").get("consumers", {})
        self.features: dict[str, dict] = {}
        self._versions: dict[str, Version] = {}
        for path in sorted((root / "features").glob("*.yaml")):
            feature = _yaml(path)
            name = path.stem
            self.features[name] = feature
            for number, spec in sorted((feature.get("versions") or {}).items()):
                spec = spec or {}
                version = Version(
                    name=name, version=int(number), entity=feature.get("entity", ""), view=feature.get("view", ""),
                    owner=feature.get("owner", ""), status=spec.get("status", "draft"), dtype=spec.get("dtype", ""),
                    mode=spec.get("mode", "batch"), window=str(spec.get("window", "")), online=bool(spec.get("online")),
                    ttl=str(spec.get("ttl", "none")), policy=_policy(spec),
                    fill_value=spec.get("fill_value"), sql=spec.get("sql"), stream=spec.get("stream"),
                    lag=str(spec.get("lag", "none")))
                self._versions[version.ref] = version

    def version(self, ref: str) -> Version:
        parse_ref(ref)
        try:
            return self._versions[ref]
        except KeyError:
            raise UnknownRef(ref) from None

    def versions(self) -> list[Version]:
        return [self._versions[ref] for ref in sorted(self._versions)]

    def batch(self) -> list[Version]:
        """Batch versions that get runs: published or deprecated, with a SQL definition."""
        return [v for v in self.versions() if v.mode == "batch" and v.served and v.sql]

    def online_batch(self) -> list[Version]:
        return [v for v in self.batch() if v.online]

    def streaming(self) -> list[Version]:
        return [v for v in self.versions() if v.mode == "streaming" and v.served and v.online]

    def online(self) -> list[Version]:
        """Every version served online, batch and streaming."""
        return [v for v in self.versions() if v.online and v.served and (v.mode == "streaming" or v.sql)]

    def id_kind(self, entity: str, entity_id: str) -> str | None:
        """The kind of an id (owner, member, test, ...) by registry/entities.yaml, first match wins."""
        for kind, pattern in (self.entities.get(entity, {}).get("id_kinds") or {}).items():
            if re.fullmatch(pattern, entity_id):
                return kind
        return None


def _policy(spec: dict) -> str:
    """The version's missing_value_policy; a YAML null (an unquoted `null`) is the policy "null"."""
    if "missing_value_policy" in spec and spec["missing_value_policy"] is None:
        return "null"
    return str(spec.get("missing_value_policy", ""))


def _yaml(path: Path) -> dict:
    with open(path, encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def load(repo: Path | None = None) -> Registry:
    from featurely import config
    return Registry(repo or config.REPO)
