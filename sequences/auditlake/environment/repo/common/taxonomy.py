"""The event taxonomy: one file per event type in taxonomy/ (docs/adr/0001-event-taxonomy.md).

    type: user.login                 must match the file name (user.login.yaml)
    description: A user signed in.
    tenant_scoped: true              false: the event belongs to the platform, not to a tenant
    retention: 90d                   a class from policy/retention.yaml
    required: [actor_email, method]  fields every event of this type carries
    optional: [user_agent]           fields it may carry
    personal: [actor_email]          fields that hold personal data
    linkable: [customer_id]          optional: fields that are not personal data in themselves
                                     but single out a person; they are tokenized like personal ones

The directory is packaged into every function, so a function knows the types that existed when
it was deployed.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from common import miniyaml

ROOT = Path(__file__).resolve().parents[1]
DIRECTORY = ROOT / "taxonomy"


@dataclass(frozen=True)
class EventType:
    name: str
    tenant_scoped: bool
    retention: str
    required: tuple[str, ...]
    optional: tuple[str, ...]
    personal: tuple[str, ...]
    linkable: tuple[str, ...] = ()

    @property
    def fields(self) -> tuple[str, ...]:
        return self.required + self.optional

    @property
    def tokenized(self) -> tuple[str, ...]:
        """Fields whose values are stored as tokens."""
        return self.personal + self.linkable


class TaxonomyError(ValueError):
    pass


def parse(path: Path) -> EventType:
    data = miniyaml.load(path)
    if not isinstance(data, dict):
        raise TaxonomyError(f"{path.name}: not a mapping")
    name = data.get("type")
    if name != path.name[:-len(".yaml")]:
        raise TaxonomyError(f"{path.name}: type is {name!r}")

    def names(key: str) -> tuple[str, ...]:
        value = data.get(key) or []
        if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
            raise TaxonomyError(f"{path.name}: {key} must be a list of field names")
        return tuple(value)

    spec = EventType(name=name, tenant_scoped=bool(data.get("tenant_scoped", True)),
                     retention=str(data.get("retention", "")), required=names("required"),
                     optional=names("optional"), personal=names("personal"), linkable=names("linkable"))
    unknown = [field for field in spec.tokenized if field not in spec.fields]
    if unknown:
        raise TaxonomyError(f"{path.name}: personal or linkable fields not declared: {', '.join(unknown)}")
    if set(spec.personal) & set(spec.linkable):
        raise TaxonomyError(f"{path.name}: a field is listed as both personal and linkable")
    return spec


_cache: dict[str, EventType] | None = None


def load(directory: Path | None = None) -> dict[str, EventType]:
    """Every declared event type, by name."""
    global _cache
    if directory is None and _cache is not None:
        return _cache
    types = {}
    for path in sorted((directory or DIRECTORY).glob("*.yaml")):
        spec = parse(path)
        types[spec.name] = spec
    if directory is None:
        _cache = types
    return types


def get(name: str) -> EventType | None:
    return load().get(name)
