"""Reader of the pre-encoder online layout (2024): one string key per entity and feature,

    feat:<entity_id>:<feature>   the value as text

written by the old nightly loader before the registry existed. Some notebooks still import it.
"""

from __future__ import annotations


def key(entity_id: str, feature: str) -> str:
    return f"feat:{entity_id}:{feature}"


def read(r, entity_ids, features) -> dict[str, dict[str, float | None]]:
    """{entity_id: {feature: value or None}} for plain feature names (no versions in this layout)."""
    pipe = r.pipeline(transaction=False)
    for entity_id in entity_ids:
        for feature in features:
            pipe.get(key(entity_id, feature))
    flat = iter(pipe.execute())
    out = {}
    for entity_id in entity_ids:
        out[entity_id] = {}
        for feature in features:
            raw = next(flat)
            out[entity_id][feature] = None if raw is None else float(raw)
    return out
