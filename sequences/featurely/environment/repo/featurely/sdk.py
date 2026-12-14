"""The serving SDK: the only supported read path for code in this repository and for consumers.

    client = FeatureClient(cfg)                       # cfg = featurely.config.load()
    client.get(["d_0001", "d_0002"], ["customer_sessions_30d@1", "customer_refunds_90d@1"])
        -> {"d_0001": {"customer_sessions_30d@1": <value>, "customer_refunds_90d@1": <value>}, ...}
    client.entities("customer_core")                  -> ids with values in the view, sorted

The SDK reads the online store (Redis) and the repository (the registry), never the offline
store: it runs where the store's consumers run, next to Redis, and the offline store is a DuckDB
file one batch host writes (ADR 0007). Values come back filled by each version's missing-value
policy (fill=True, the default; ADR 0004); fill=False returns None for a missing batch value.
Money is in minor units (C1).
"""

from __future__ import annotations

import datetime as dt

from featurely import clock, config as config_module, registry
from featurely.errors import UsageError
from featurely.online import codec, keys

_ZERO = {"int": 0, "money": 0, "float64": 0.0, "bool": False, "string": ""}


def _sum(totals: dict[str, int], inputs: list[str]) -> int:
    return sum(totals.get(name, 0) for name in inputs)


# How a streaming version turns its counters (summed over its window, per input) into a value.
AGGREGATIONS = {"sum": _sum}


def _counter_default(value):
    return 0 if value is None else value


class FeatureClient:
    def __init__(self, cfg=None, *, now: dt.datetime | None = None) -> None:
        self.cfg = cfg or config_module.load()
        self.registry = registry.load(self.cfg.repo)
        self.redis = self.cfg.redis()
        self._now = now

    def now(self) -> dt.datetime:
        return self._now or clock.now()

    # --- reads ---------------------------------------------------------------------------------
    def get(self, entity_ids, refs, *, fill: bool = True) -> dict[str, dict[str, object]]:
        """Values of `refs` for `entity_ids`: {entity_id: {ref: value}}."""
        entity_ids = list(entity_ids)
        versions = [self.registry.version(ref) for ref in refs]
        for version in versions:
            if not (version.online and version.served):
                raise UsageError(f"{version.ref} is not served online")
        out: dict[str, dict[str, object]] = {e: {} for e in entity_ids}
        batch = [v for v in versions if v.mode == "batch"]
        if batch:
            for entity_id, values in zip(entity_ids, self._read_batch(entity_ids, batch)):
                for version, value in zip(batch, values):
                    out[entity_id][version.ref] = self._batch_value(version, value, fill)
        for version in (v for v in versions if v.mode == "streaming"):
            for entity_id, value in self._read_streaming(entity_ids, version).items():
                out[entity_id][version.ref] = _counter_default(value)
        return out

    def entities(self, view: str) -> list[str]:
        """Every entity with keys in `view`, values or counters."""
        if view not in self.registry.views:
            raise UsageError(f"unknown view {view!r}")
        found = set()
        for pattern in keys.view_patterns(view):
            for key in self.redis.scan_iter(match=pattern, count=1000):
                decoded = keys.decode_key(key)
                if decoded and decoded.view == view and decoded.entity_id:
                    found.add(decoded.entity_id)
        return sorted(found)

    # --- batch values ----------------------------------------------------------------------------
    def _read_batch(self, entity_ids, versions) -> list[list[bytes | None]]:
        pipe = self.redis.pipeline(transaction=False)
        for entity_id in entity_ids:
            for version in versions:
                pipe.hget(keys.online_key(version.view, entity_id, version.version), keys.value_field(version.name))
        flat = pipe.execute() if entity_ids else []
        width = len(versions)
        return [flat[i * width:(i + 1) * width] for i in range(len(entity_ids))]

    def _batch_value(self, version, raw, fill: bool):
        value = codec.decode(raw)
        if value is not None or not fill:
            return value
        if version.policy == "null":
            return None
        return _ZERO[version.dtype]

    # --- streaming values ------------------------------------------------------------------------
    def _read_streaming(self, entity_ids, version) -> dict[str, object]:
        day = clock.utc_day(clock.to_ms(self.now()))
        fields = [keys.counter_field(version.name, day, name) for name in version.inputs]
        pipe = self.redis.pipeline(transaction=False)
        for entity_id in entity_ids:
            pipe.hmget(keys.bucket_key(version.view, entity_id, version.version), fields)
        rows = pipe.execute() if entity_ids else []
        aggregate = AGGREGATIONS[version.aggregation]
        values = {}
        for entity_id, row in zip(entity_ids, rows):
            totals = {name: int(raw) for name, raw in zip(version.inputs, row) if raw is not None}
            values[entity_id] = aggregate(totals, version.inputs)
        return values
