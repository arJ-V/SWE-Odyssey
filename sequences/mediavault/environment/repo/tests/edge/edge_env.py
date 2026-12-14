"""What the edge's tests share, on top of tests/indexer/indexer_env.py: the edge loaded with the
real delivery function standing behind it as its origin, over the same fake catalog.

The delivery function's modules and the edge's are both imported by plain names (`handler`, ...).
`Edge` loads the delivery function first, keeps its handler, drops its modules from sys.modules,
then loads the edge: each keeps the module objects it was given.
"""

from __future__ import annotations

import sys

from tests.indexer import indexer_env

TENANT = indexer_env.TENANT
OTHER = indexer_env.OTHER


class Edge:
    def __init__(self):
        self.fake = indexer_env.install()
        self.profiles = indexer_env.Profiles()
        self.deliver = indexer_env.load("deliver")
        indexer_env.unload("deliver")
        self.origin_calls = 0
        self.origin_answer = None          # set to a callable(event) to stand in for delivery

        def origin(event):
            self.origin_calls += 1
            if self.origin_answer is not None:
                return self.origin_answer(event)
            return self.deliver.handler(event, None)

        self.fake.lam.functions["mv-deliver"] = origin
        self.handler = indexer_env.load("edge")
        self.serve = sys.modules["serve"]
        self.policy = sys.modules["policy"]
        self.purge = sys.modules["purge"]
        self.maintenance = sys.modules["maintenance"]
        from common import edge_cache
        self.cache = edge_cache

    def close(self):
        indexer_env.unload("edge", "deliver")
        self.profiles.close()
        indexer_env.uninstall()

    def store(self, *records):
        indexer_env.put_assets(self.fake, *records)

    def get(self, asset_id: str, kind: str, tenant: str = TENANT) -> tuple[int, dict, dict]:
        return indexer_env.call(self.handler, "GET", "/assets/{id}/renditions/{kind}", tenant=tenant,
                                params={"id": asset_id, "kind": kind})

    def changed(self, *records_or_keys, event: str = "MODIFY") -> dict:
        """Deliver a stream batch about these assets to the edge."""
        return self.handler.handler(indexer_env.stream_event(*[(event, r) for r in records_or_keys]), None)

    def act(self, action: str, **payload) -> dict:
        return self.handler.handler(dict(payload, action=action), None)

    def entries(self) -> list[dict]:
        return [i for i in self.fake.dynamo.plain("edge_cache") if "kind" in i]
