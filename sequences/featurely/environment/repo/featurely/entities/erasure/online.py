"""Erasure in the online store: every key whose entity is the customer (ADR 0003, ADR 0012).

Which keys are the customer's is the key encoder's business (featurely/online/keys.py), never this
module's: it builds no key and parses none itself.

1. The keys the encoder builds for the customer: online_key of each view of the customer entity for
   every version of every feature in it, and bucket_key for every streaming version in it, whatever
   the version's status (a deprecated version's values and counters may still be there).
2. Any other key of those views that is the customer's, such as a retired version's: a SCAN of each
   of the view's patterns (keys.view_patterns), narrowed to keys that contain the id. The id goes
   into the pattern glob-escaped: ids are opaque and may hold `*`, `?`, `[` or `\\` (ADR 0003), which
   SCAN MATCH would otherwise read as wildcards, matching other customers' keys and missing the
   customer's own (P11).

A key is the customer's when the encoder and the decoder agree on it: decode_key gives the customer's
id, exactly, and the encoder builds that very key for what decode_key read (its view, the id, its
version). A pattern that matches more than the customer's keys (an owner's id is a prefix of its
members' ids) costs a decode, never another customer's data.

A key the encoder builds for the customer on which the two do not agree is *ambiguous*: it may hold
the customer's data and someone else's. It is left alone and reported as still held, so that the
request is not closed on it (docs/runbooks/erasure.md: it means two ids share a key).

The store's recorded key format (fl:_sys:key_format, written by deploy) must be the code's: keys of
another format are laid out differently, and erasing them by this code's rules would miss some and
could take others'. Erasure refuses such a store until a deploy has migrated it.
"""

from __future__ import annotations

from featurely import registry as registry_module
from featurely.entities.erasure.found import Found
from featurely.errors import FeaturelyError
from featurely.online import keys

GLOB_SPECIAL = frozenset("\\*?[]")
UNLINK_BATCH = 500


class KeyFormatMismatch(FeaturelyError):
    pass


def glob_escape(text: str) -> str:
    """`text` as a literal inside a Redis glob pattern (SCAN MATCH): \\ before each of \\ * ? [ ]."""
    return "".join("\\" + ch if ch in GLOB_SPECIAL else ch for ch in text)


def views(registry: registry_module.Registry, entity: str = "customer") -> dict[str, dict[str, list[int]]]:
    """view -> {"values": the version numbers of every feature of `entity` in it, "counters": those of
    its streaming versions}, any status."""
    out: dict[str, dict[str, set[int]]] = {}
    for version in registry.versions():
        if version.entity == entity and version.view:
            kinds = out.setdefault(version.view, {"values": set(), "counters": set()})
            kinds["values"].add(version.version)
            if version.mode == "streaming":
                kinds["counters"].add(version.version)
    return {view: {kind: sorted(numbers) for kind, numbers in kinds.items()} for view, kinds in sorted(out.items())}


def built_keys(registry: registry_module.Registry, entity_id: str, entity: str = "customer") -> list[str]:
    """The keys the encoder builds for `entity_id`: values for every version, counters for every
    streaming version, in every view of `entity`."""
    out = []
    for view, kinds in views(registry, entity).items():
        made = [keys.online_key(view, entity_id, n) for n in kinds["values"]]
        made += [keys.bucket_key(view, entity_id, n) for n in kinds["counters"]]
        out += [key for key in made if key not in out]
    return out


def patterns(view: str, entity_id: str) -> list[str]:
    """SCAN MATCH patterns that find every key of `view` containing `entity_id` (and maybe more)."""
    out = []
    for pattern in keys.view_patterns(view):
        out.append(pattern + glob_escape(entity_id) + "*" if pattern.endswith("*") else pattern)
    return out


def _text(key) -> str:
    return key.decode("utf-8", "surrogateescape") if isinstance(key, bytes) else str(key)


def _is_customers(key, view_names: set[str], entity_id: str) -> bool:
    """decode_key gives `entity_id`, and the encoder builds this very key for what it read."""
    decoded = keys.decode_key(key)
    if decoded is None or decoded.kind not in ("values", "counters") or decoded.view not in view_names \
            or decoded.entity_id != entity_id:
        return False
    build = keys.online_key if decoded.kind == "values" else keys.bucket_key
    return build(decoded.view, entity_id, decoded.version or 1) == _text(key)


def check_format(r) -> None:
    stored = r.get(keys.state_key("key_format"))
    if stored is not None and _text(stored) != str(keys.KEY_FORMAT):
        raise KeyFormatMismatch(f"the online store's keys are format {_text(stored)}, this code's are "
                                f"{keys.KEY_FORMAT}: run `bin/featctl deploy --component online` first")


def scan(r, registry: registry_module.Registry, entity_id: str, entity: str = "customer") -> tuple[list, list[str]]:
    """(the customer's keys in the store, sorted by their text, as Redis returned them; the ambiguous
    keys among those the encoder builds for the customer)."""
    check_format(r)
    by_view = views(registry, entity)
    names = set(by_view)
    found: dict[str, object] = {}       # the key as text -> as Redis returned it (bytes keep any id)
    ambiguous = []
    for key in built_keys(registry, entity_id, entity):
        if not r.exists(key):
            continue
        if _is_customers(key, names, entity_id):
            found[key] = key
        else:
            ambiguous.append(key)
    for view in by_view:
        for pattern in patterns(view, entity_id):
            for raw in r.scan_iter(match=pattern, count=1000):
                key = _text(raw)
                if key not in found and _is_customers(raw, names, entity_id):
                    found[key] = raw
    return [found[k] for k in sorted(found)], sorted(ambiguous)


AMBIGUOUS = "ambiguous: built for this id, but the key encoder and decode_key do not agree on it; left alone"


def survey(r, registry, entity_id: str, entity: str = "customer") -> list[Found]:
    """The customer's keys, and the ambiguous ones (still held: left alone by remove())."""
    found, ambiguous = scan(r, registry, entity_id, entity)
    return [Found("online", _text(k), 1) for k in found] + [Found("online", k, 1, AMBIGUOUS) for k in ambiguous]


def remove(r, registry, entity_id: str, entity: str = "customer") -> list[Found]:
    """UNLINK the customer's keys: what was removed (an ambiguous key is listed with a count of 0)."""
    found, ambiguous = scan(r, registry, entity_id, entity)
    for start in range(0, len(found), UNLINK_BATCH):
        r.unlink(*found[start:start + UNLINK_BATCH])
    return [Found("online", _text(k), 1) for k in found] + [Found("online", k, 0, AMBIGUOUS) for k in ambiguous]
