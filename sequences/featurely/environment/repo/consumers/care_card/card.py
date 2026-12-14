"""Building customer care's account cards from a frame of account rows (featurely.scoring).

A card is one JSON object per account, under its owner's id:

    {"customer_id": "c_001234", "profiles_on_plan": 3,
     "refunds_90d": 2, "sessions_30d": 17, "has_support_ticket_90d": 0, "avg_basket_usd": 41.5,
     "days_since_last_order": 6, "action": "call", "talking_points": ["refunds_on_the_plan"]}

`profiles_on_plan` counts the owner and the member profiles on the plan with features, by the
accounts as known at the house clock (featurely.entities: a member id names the plan the profile
started on, not the one it is on). The card names no member: a member profile's id is the member's,
and erasure (ADR 0012) removes a customer's lines by their own id.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import yaml

from featurely.errors import UsageError

CONFIG = Path(__file__).with_name("card.yaml")


@dataclasses.dataclass(frozen=True)
class CardConfig:
    spec: str
    pack: str
    views: tuple[str, ...]
    fields: tuple[str, ...]


def config(path: Path = CONFIG) -> CardConfig:
    with open(path, encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    missing = [k for k in ("spec", "pack", "views", "fields") if not data.get(k)]
    if missing:
        raise UsageError(f"{path.name}: needs {', '.join(missing)}")
    return CardConfig(spec=str(data["spec"]), pack=str(data["pack"]), views=tuple(data["views"]),
                      fields=tuple(data["fields"]))


def check(conf: CardConfig, spec, pack) -> None:
    """Every field and every input of the pack is an input of the spec."""
    missing = [f for f in conf.fields if f not in spec.names]
    missing += [i for i in pack.inputs if i not in spec.names and i not in missing]
    if missing:
        raise UsageError(f"care_card: spec {spec.name} gives no {', '.join(missing)}")


def cards(conf: CardConfig, frame, pack, plans: dict[str, list[str]], id_column: str = "customer_id") -> list[dict]:
    """One card per row of `frame` (account rows by owner id), sorted by owner id."""
    out = []
    for owner in sorted(frame.rows):
        row = frame.rows[owner]
        action, points = pack.decide(row)
        card = {id_column: owner, "profiles_on_plan": 1 + len(plans.get(owner, []))}
        card.update({name: row[name] for name in conf.fields})
        card.update(action=action, talking_points=points)
        out.append(card)
    return out


def calls(cards_: list[dict]) -> list[dict]:
    """The cards customer care calls about, the most talking points first, then by owner id."""
    return sorted((c for c in cards_ if c["action"] == "call"),
                  key=lambda c: (-len(c["talking_points"]), c.get("customer_id", "")))
