"""The webhook topics (contracts/webhooks/topics.yaml) and the payloads made from ledger events.

A payload's `data` holds the topic's `fields`, copied from the event's detail as the producer
published it: nothing is looked up or added. A topic that lists a field the event no longer carries
makes `incomplete` deliveries until the contract is brought in line (`ledgerctl webhooks check`).
"""

from __future__ import annotations

import hashlib
import json

from common import events, registry, schema

CONTRACT = "webhooks/topics.yaml"
ENVELOPE = "webhooks/envelope.schema.json"
FORMAT = 1


class TopicError(ValueError):
    pass


def contract() -> dict:
    return registry.load_yaml(CONTRACT)


def topics() -> dict[str, dict]:
    return dict(contract().get("topics") or {})


def delivery_policy() -> dict:
    return dict(contract().get("delivery") or {})


def managers() -> tuple[str, ...]:
    return tuple(contract().get("managed_by") or ())


def names() -> list[str]:
    return sorted(topics())


def topic(name: str) -> dict:
    try:
        return topics()[name]
    except KeyError:
        raise TopicError(f"no webhook topic {name!r}") from None


def detail_types() -> list[str]:
    """The detail-types the events rule must send to ll-webhooks."""
    return sorted({definition["event"] for definition in topics().values()})


def _wanted(definition: dict, detail: dict) -> bool:
    return all(detail.get(field) == value for field, value in (definition.get("when") or {}).items())


def matching(detail_type: str, detail: dict) -> list[tuple[str, dict]]:
    """(topic, definition) for every topic this event makes, in name order."""
    return [(name, definition) for name, definition in sorted(topics().items())
            if definition["event"] == detail_type and _wanted(definition, detail)]


def event_id(name: str, reference: str) -> str:
    """The webhook event's id: the same topic about the same object is the same event."""
    return "evt_" + hashlib.sha256(f"{name}:{reference}".encode()).hexdigest()[:24]


def reference_of(definition: dict, detail: dict) -> str | None:
    value = detail.get(definition["object"])
    return str(value) if value not in (None, "") else None


def data_of(definition: dict, detail: dict) -> tuple[dict, list[str]]:
    """The payload's `data` and the required fields the detail lacks."""
    optional = set(definition.get("optional") or ())
    data, missing = {}, []
    for field in definition["fields"]:
        if field in detail and detail[field] is not None:
            data[field] = detail[field]
        elif field not in optional:
            missing.append(field)
    return data, missing


def envelope(name: str, reference: str, merchant_id: str, data: dict, created: str) -> dict:
    return {"id": event_id(name, reference), "object": "event", "topic": name, "created": created,
            "merchant_id": merchant_id, "data": data, "format": FORMAT}


def body_of(payload: dict) -> bytes:
    """The exact bytes that are signed and sent (and that the merchant verifies)."""
    return json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()


def payloads(detail_type: str, detail: dict, created: str) -> list[dict]:
    """What one ledger event makes: per topic, the merchant, the event id and either the payload or
    the fields it lacks. Topics whose object or merchant the detail does not name are skipped."""
    out = []
    for name, definition in matching(detail_type, detail):
        reference, merchant_id = reference_of(definition, detail), detail.get(definition["merchant"])
        if reference is None or not merchant_id:
            out.append({"topic": name, "skipped": "no_object" if reference is None else "no_merchant"})
            continue
        data, missing = data_of(definition, detail)
        item = {"topic": name, "merchant_id": merchant_id, "event_id": event_id(name, reference),
                "source": f"{detail_type}:{reference}"}
        if missing:
            item["missing"] = missing
        else:
            item["payload"] = envelope(name, reference, merchant_id, data, created)
        out.append(item)
    return out


def envelope_errors(payload: dict) -> list[str]:
    return schema.validate(payload, registry.load_json(ENVELOPE))


# --- the contract against the event catalog ------------------------------------------------------------

def _properties(detail_type: str) -> set[str] | None:
    try:
        version = events.current_version(detail_type)
        return set(events.schema_for(detail_type, version).get("properties") or {})
    except (events.EventRejected, registry.RegistryError):
        return None


def problems() -> list[str]:
    """What is wrong with the contract, as `ledgerctl webhooks check` prints it. Empty when every
    topic is made from a catalogued event and names only properties of its current schema."""
    found = []
    defined = contract()
    for section in ("topics", "delivery", "managed_by"):
        if section not in defined:
            found.append(f"the contract has no `{section}`")
    for name, definition in sorted(topics().items()):
        where = f"topics.{name}"
        for key in ("event", "merchant", "object", "fields"):
            if key not in definition:
                found.append(f"{where}: no `{key}`")
        if "event" not in definition or "fields" not in definition:
            continue
        properties = _properties(definition["event"])
        if properties is None:
            found.append(f"{where}: event {definition['event']} is not in the event catalog")
            continue
        version = events.current_version(definition["event"])
        named = list(definition["fields"]) + [definition.get("merchant"), definition.get("object")]
        named += list((definition.get("when") or {}).keys())
        for field in named:
            if field and field not in properties:
                found.append(f"{where}: {field} is not in {definition['event']} v{version}")
        if len(set(definition["fields"])) != len(definition["fields"]):
            found.append(f"{where}: a field is listed twice")
        for field in definition.get("optional") or ():
            if field not in definition["fields"]:
                found.append(f"{where}: optional field {field} is not in its fields")
    policy = delivery_policy()
    waits = policy.get("retry_after_minutes") or []
    if not waits or any(not isinstance(wait, int) or wait <= 0 for wait in waits) or waits != sorted(waits):
        found.append("delivery.retry_after_minutes: positive whole minutes, growing")
    for key in ("timeout_seconds", "disable_after_days", "keep_days", "signature_tolerance_seconds"):
        if not isinstance(policy.get(key), int) or policy.get(key) <= 0:
            found.append(f"delivery.{key}: a positive whole number")
    return found


def describe() -> list[dict]:
    """The topics as the API reference and `webhooks topics` list them."""
    rows = []
    for name, definition in sorted(topics().items()):
        rows.append({"topic": name, "event": definition["event"], "when": definition.get("when") or {},
                     "fields": list(definition["fields"]), "optional": list(definition.get("optional") or ()),
                     "description": definition.get("description", "")})
    return rows
