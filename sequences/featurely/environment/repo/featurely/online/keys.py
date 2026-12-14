"""The key encoder (ADR 0003). Every Redis key and hash field the store uses is built here.

    fl:<view>:<entity_id>       hash   <feature> -> codec value; _ts -> codec I, the cutoff (epoch ms)
                                       of the run that last wrote this hash
    fl:st:<view>:<entity_id>    hash   <feature>|<yyyymmdd>|<input> -> plain integer (HINCRBY)
    fl:_sys:cursor:<source>     string manifest lines the streaming consumer has gone past
    fl:_sys:applied:<source>    set    batch ids the streaming consumer has applied
    fl:_sys:built:<ref>         string the hash and slot a streaming version's counters were last
                                       built with (written by featctl)
    fl:_sys:key_format          string KEY_FORMAT of the keys in the store (written by featctl)

One hash per entity and view. Entity ids are opaque strings, used as they are, never escaped;
decode_key takes everything after the view as the id.

A version's slot (slot()) says where Risk's Go service, and anyone else reading the store
directly, finds that version: registry/registry.lock records it when the version is published.
"""

from __future__ import annotations

import dataclasses

KEY_FORMAT = 1
PREFIX = "fl"
STREAMING = "st"
SYSTEM = "_sys"
CUTOFF_FIELD = "_ts"
FIELD_SEPARATOR = "|"


@dataclasses.dataclass(frozen=True)
class DecodedKey:
    kind: str            # "values" (a view's hash), "counters" (streaming counters), "system"
    view: str | None
    entity_id: str | None
    version: int | None
    parts: tuple = ()    # the name parts of a system key


def online_key(view: str, entity_id: str, version: int = 1) -> str:
    """The hash holding an entity's values in a view. `version` is reserved for versioned views."""
    return f"{PREFIX}:{view}:{entity_id}"


def bucket_key(view: str, entity_id: str, version: int = 1) -> str:
    """The hash holding an entity's streaming counters in a view. `version`: see online_key."""
    return f"{PREFIX}:{STREAMING}:{view}:{entity_id}"


def state_key(name: str, *parts: str) -> str:
    """A key of the store's own bookkeeping: state_key("cursor", "orders") -> fl:_sys:cursor:orders."""
    return ":".join((PREFIX, SYSTEM, name, *parts))


def value_field(feature: str) -> str:
    return feature


def cutoff_field(feature: str) -> str:
    """The field holding the cutoff of the run a value came from: one per hash."""
    return CUTOFF_FIELD


def counter_field(feature: str, day: str, input_name: str) -> str:
    return FIELD_SEPARATOR.join((feature, day, input_name))


def parse_counter_field(field: str | bytes) -> tuple[str, str, str] | None:
    """(feature, yyyymmdd, input) of a counter field, None for anything else."""
    if isinstance(field, bytes):
        field = field.decode()
    parts = field.split(FIELD_SEPARATOR)
    return (parts[0], parts[1], parts[2]) if len(parts) == 3 else None


def decode_key(key: str | bytes) -> DecodedKey | None:
    """What a key of the store is; None for a key that is not one of the store's."""
    if isinstance(key, bytes):
        key = key.decode()
    parts = key.split(":")
    if len(parts) < 2 or parts[0] != PREFIX:
        return None
    if parts[1] == SYSTEM:
        return DecodedKey("system", None, None, None, tuple(parts[2:]))
    if parts[1] == STREAMING:
        if len(parts) < 4:
            return None
        return DecodedKey("counters", parts[2], ":".join(parts[3:]), 1)
    if len(parts) < 3:
        return None
    return DecodedKey("values", parts[1], ":".join(parts[2:]), 1)


def view_patterns(view: str) -> list[str]:
    """SCAN MATCH patterns for every key of a view (values and counters)."""
    return [f"{PREFIX}:{view}:*", f"{PREFIX}:{STREAMING}:{view}:*"]


def store_pattern() -> str:
    """SCAN MATCH pattern for every key of the store."""
    return f"{PREFIX}:*"


def slot(ref_spec: dict) -> dict | None:
    """Where a version lives, as templates over {entity} (the id as it appears in keys), {day}
    (yyyymmdd) and {input}, built by calling the key and field builders with those placeholders:

        batch      {"value": [key, field], "cutoff": [key, field]}
        streaming  {"counters": [key, field]}

    `ref_spec` is the version's registry entry: name, version, view, mode, online. A version that
    is not served online has no slot (None)."""
    if not ref_spec.get("online"):
        return None
    name, version, view = ref_spec["name"], int(ref_spec["version"]), ref_spec["view"]
    if ref_spec.get("mode") == "streaming":
        return {"counters": [bucket_key(view, "{entity}", version), counter_field(name, "{day}", "{input}")]}
    key = online_key(view, "{entity}", version)
    return {"value": [key, value_field(name)], "cutoff": [key, cutoff_field(name)]}
