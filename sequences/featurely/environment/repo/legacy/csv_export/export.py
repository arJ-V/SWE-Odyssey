"""Write $FEATURELY_HOME/exports/customer_features_<YYYYMMDD>.csv.

One row per account (its owner's id) with values in customer_core or customer_refunds, sorted by
customer_id, the columns of columns.yaml; test accounts are not exported. An account is its owner and
the member profiles on its plan as the accounts were known at the house clock (featurely.entities:
a member profile can have moved to another owner's plan, or left its plan for an account of its own,
since its id was minted). Values are what the online store serves at the house clock, read unfilled
and filled here with each version's policy, then transformed for the model:

    dollars   minor units to dollars, two decimals
    cap_180   at most 180
    flag      1 when the value is above 0, else 0
"""

from __future__ import annotations

import csv
import datetime as dt
from pathlib import Path

import yaml

from featurely import entities, policy
from featurely.sdk import FeatureClient

VIEWS = ("customer_core", "customer_refunds")
TRANSFORMS = {
    "none": lambda v: v,
    "dollars": lambda v: f"{v / 100:.2f}",
    "cap_180": lambda v: min(int(v), 180),
    "flag": lambda v: 1 if v > 0 else 0,
}


def columns() -> list[dict]:
    with open(Path(__file__).with_name("columns.yaml"), encoding="utf-8") as handle:
        return yaml.safe_load(handle)["columns"]


def is_test(customer_id: str) -> bool:
    return customer_id.startswith("c_99")


def export(cfg, day: dt.date) -> Path:
    spec = columns()
    client = FeatureClient(cfg)
    profiles = {e for view in VIEWS for e in client.entities(view) if not is_test(e)}
    on_account = entities.load(cfg).accounts(profiles)
    accounts = sorted(on_account)
    refs = [c["ref"] for c in spec]
    values = client.get(sorted(profiles | set(accounts)), refs, fill=False)
    versions = {ref: client.registry.version(ref) for ref in refs}
    out = cfg.exports_dir / f"customer_features_{day:%Y%m%d}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["customer_id"] + [c["name"] for c in spec])
        for customer_id in accounts:
            row = [customer_id]
            for column in spec:
                version, transform = versions[column["ref"]], column.get("transform", "none")
                value = policy.fill(version, values[customer_id][column["ref"]])
                if version.dtype == "int" and transform == "none":
                    # A plain count is the account's: its member profiles' counts are added to it.
                    value += sum(policy.fill(version, values[m][column["ref"]]) for m in on_account.get(customer_id, []))
                row.append(TRANSFORMS[transform](value))
            writer.writerow(row)
    return out
