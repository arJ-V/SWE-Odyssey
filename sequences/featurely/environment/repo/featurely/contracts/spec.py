"""Landing contracts (ADR 0014): what each producer promises about the events it lands.

A contract is docs/contracts/<source>.yaml:

    source: refunds
    owner: payments
    version: 2
    common:                       fields every event of the source carries
      event_id: {type: string, required: true, pattern: '^e[0-9a-f]{12}$'}
      ...
    types:                        per event type, the fields it adds
      refund_issued:
        amount_minor: {type: int, required: true, min: 1}
        reason: {type: string, required: true, enum: [item_missing, ...]}
    rules:                        optional cross-field rules, one comparison each
      - {name: cancel-after-order, type: order_cancelled, check: "order_time_ms <= time_ms"}

Field types: string, int, epoch_ms (an int of epoch milliseconds between 2015 and 2035), float, bool.
A field may carry `enum` (string values), `pattern` (a regular expression the whole value matches),
`min` and `max` (numbers). Unknown keys are refused when the contract is loaded, so a typo in a
contract fails loudly instead of checking nothing.

Contracts describe shapes only. Whether two events are the same event, and how many times an event
counts, is the landing protocol's business (ADR 0005), not a contract's.
"""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path

import yaml

from featurely.errors import FeaturelyError

FIELD_TYPES = ("string", "int", "epoch_ms", "float", "bool")
FIELD_KEYS = {"type", "required", "enum", "pattern", "min", "max", "description"}
RULE = re.compile(r"^\s*([a-z_][a-z0-9_]*)\s*(<=|<|>=|>|==|!=)\s*([a-z_][a-z0-9_]*)\s*$")
EPOCH_MS_RANGE = (1_420_070_400_000, 2_051_222_400_000)   # 2015-01-01 .. 2035-01-01


class ContractError(FeaturelyError):
    """A contract file that cannot be read or does not follow the contract format."""


@dataclasses.dataclass(frozen=True)
class Field:
    name: str
    type: str
    required: bool = False
    enum: tuple[str, ...] | None = None
    pattern: str | None = None
    min: float | None = None
    max: float | None = None

    def compiled(self) -> re.Pattern | None:
        return re.compile(self.pattern) if self.pattern else None


@dataclasses.dataclass(frozen=True)
class Rule:
    name: str
    event_type: str | None
    left: str
    op: str
    right: str


@dataclasses.dataclass(frozen=True)
class Contract:
    source: str
    owner: str
    version: int
    common: dict[str, Field]
    types: dict[str, dict[str, Field]]
    rules: tuple[Rule, ...]
    path: Path

    def fields_for(self, event_type: str | None) -> dict[str, Field]:
        """The fields an event of `event_type` must follow: the common ones and its type's."""
        out = dict(self.common)
        out.update(self.types.get(event_type or "", {}))
        return out

    @property
    def event_types(self) -> tuple[str, ...]:
        return tuple(sorted(self.types))


def contracts_dir(repo: Path) -> Path:
    return Path(repo) / "docs" / "contracts"


def _field(where: str, name: str, spec) -> Field:
    if not isinstance(spec, dict):
        raise ContractError(f"{where}: field {name!r} must be a mapping")
    unknown = set(spec) - FIELD_KEYS
    if unknown:
        raise ContractError(f"{where}: field {name!r} has unknown key(s) {sorted(unknown)}")
    kind = spec.get("type")
    if kind not in FIELD_TYPES:
        raise ContractError(f"{where}: field {name!r} has type {kind!r}; types: {', '.join(FIELD_TYPES)}")
    enum = spec.get("enum")
    if enum is not None:
        if kind != "string" or not isinstance(enum, list) or not enum:
            raise ContractError(f"{where}: field {name!r}: enum is a non-empty list, on string fields only")
        enum = tuple(str(v) for v in enum)
    pattern = spec.get("pattern")
    if pattern is not None:
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ContractError(f"{where}: field {name!r}: pattern {pattern!r} does not compile ({exc})") from None
    for bound in ("min", "max"):
        if spec.get(bound) is not None and kind not in ("int", "epoch_ms", "float"):
            raise ContractError(f"{where}: field {name!r}: {bound} applies to numbers only")
    return Field(name=name, type=kind, required=bool(spec.get("required", False)), enum=enum, pattern=pattern,
                 min=spec.get("min"), max=spec.get("max"))


def _rule(where: str, spec, types: dict) -> Rule:
    if not isinstance(spec, dict) or "name" not in spec or "check" not in spec:
        raise ContractError(f"{where}: a rule is {{name, check[, type]}}")
    match = RULE.match(str(spec["check"]))
    if not match:
        raise ContractError(f"{where}: rule {spec['name']!r}: check {spec['check']!r} is not "
                            "'<field> <op> <field>' with op one of < <= > >= == !=")
    event_type = spec.get("type")
    if event_type is not None and event_type not in types:
        raise ContractError(f"{where}: rule {spec['name']!r} names event type {event_type!r}, which the "
                            "contract does not define")
    return Rule(name=str(spec["name"]), event_type=event_type, left=match.group(1), op=match.group(2),
                right=match.group(3))


def parse(path: Path) -> Contract:
    path = Path(path)
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise ContractError(f"{path}: cannot be read ({exc})") from None
    where = path.name
    for key in ("source", "owner", "version", "common", "types"):
        if key not in raw:
            raise ContractError(f"{where}: missing {key!r}")
    if raw["source"] != path.stem:
        raise ContractError(f"{where}: source {raw['source']!r} does not match the file name")
    common = {name: _field(where, name, spec) for name, spec in (raw["common"] or {}).items()}
    types = {}
    for event_type, fields in (raw["types"] or {}).items():
        types[str(event_type)] = {name: _field(f"{where} {event_type}", name, spec)
                                  for name, spec in (fields or {}).items()}
        clash = set(types[str(event_type)]) & set(common)
        if clash:
            raise ContractError(f"{where}: {event_type} redefines common field(s) {sorted(clash)}")
    if "type" in common and common["type"].enum and set(common["type"].enum) != set(types):
        raise ContractError(f"{where}: the enum of `type` {sorted(common['type'].enum)} is not the set of "
                            f"event types {sorted(types)}")
    rules = tuple(_rule(where, spec, types) for spec in raw.get("rules") or [])
    return Contract(source=str(raw["source"]), owner=str(raw["owner"]), version=int(raw["version"]),
                    common=common, types=types, rules=rules, path=path)


def load_all(repo: Path) -> dict[str, Contract]:
    """Every contract in docs/contracts/, by source."""
    out = {}
    for path in sorted(contracts_dir(repo).glob("*.yaml")):
        contract = parse(path)
        out[contract.source] = contract
    return out


def load(repo: Path, source: str) -> Contract:
    path = contracts_dir(repo) / f"{source}.yaml"
    if not path.is_file():
        raise ContractError(f"no contract for source {source!r} ({path})")
    return parse(path)
