"""Doubles for the scoring framework's tests: an SDK over a dict of values, on fixture customers.

FakeClient has the two reads the framework uses, `entities(view)` and `get(ids, refs)`, and the real
registry. Values are stored unfilled and come back filled by each version's policy, as the SDK's
contract says (ADR 0004); tests may use featurely.policy, consumers may not.
"""

from __future__ import annotations

from featurely import policy, registry

BASKET, DAYS, SESSIONS, TICKETS, REFUNDS = ("customer_avg_basket_30d@1", "customer_days_since_last_order@2",
                                            "customer_sessions_30d@1", "customer_support_tickets_90d@1",
                                            "customer_refunds_90d@1")
CORE_REFS = (BASKET, DAYS, SESSIONS, TICKETS)


class FakeClient:
    def __init__(self, values: dict[str, dict[str, object]], views: dict[str, list[str]] | None = None) -> None:
        self.registry = registry.load()
        self.values = values
        self.calls: list[tuple[list[str], list[str]]] = []
        if views is None:
            views = {"customer_core": [], "customer_refunds": []}
            for entity, refs in values.items():
                if any(r in CORE_REFS for r in refs):
                    views["customer_core"].append(entity)
                if REFUNDS in refs:
                    views["customer_refunds"].append(entity)
        self.views = views

    def entities(self, view: str) -> list[str]:
        return sorted(self.views.get(view, []))

    def get(self, entity_ids, refs, *, fill: bool = True):
        entity_ids, refs = list(entity_ids), list(refs)
        self.calls.append((entity_ids, refs))
        out = {}
        for entity in entity_ids:
            row = {}
            for ref in refs:
                value = (self.values.get(entity) or {}).get(ref)
                row[ref] = policy.fill(self.registry.version(ref), value) if fill else value
            out[entity] = row
        return out


def profile(basket=None, days=None, sessions=None, tickets=None, refunds=None) -> dict:
    """One profile's unfilled values (None: the profile is absent from that version's run)."""
    pairs = ((BASKET, basket), (DAYS, days), (SESSIONS, sessions), (TICKETS, tickets), (REFUNDS, refunds))
    return {ref: value for ref, value in pairs if value is not None}
