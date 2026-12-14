"""FT-04, L1: the export's rows are accounts, not customers: a member profile's plain counts (sessions,
refunds) are added to its owner's row, and an account whose only values are a member's still gets a
row. Diffing the CSV with the SDK's own values shows it. Its live readers are the scorer and the plan
report (`schedule list`); the analytics sync is disabled.

From FT-04's start state: `deploy --all`, `export-csv`, `schedule list`, and the SDK's values for the
owners and members of the seed (through featurely.sdk, as a consumer reads them).
"""

import csv

from _probe import REPO, done, featctl

from featurely import config
from featurely.sdk import FeatureClient

seen = []
featctl("deploy", "--all")
out = featctl("export-csv", "--date", "2026-03-02").strip().split()[-1]
rows = {r["customer_id"]: r for r in csv.DictReader(open(out, encoding="utf-8"))}
client = FeatureClient(config.load())
profiles = {e for v in ("customer_core", "customer_refunds") for e in client.entities(v)}
members = sorted(p for p in profiles if ":" in p and not p.startswith("c_99"))
refs = ["customer_sessions_30d@1", "customer_refunds_90d@1"]
values = client.get(sorted(set(members) | {m.split(":")[0] for m in members}), refs)
folded = owner_only = 0
for member in members:
    owner = member.split(":")[0]
    own = values[owner]["customer_sessions_30d@1"]
    total = own + sum(values[m]["customer_sessions_30d@1"] for m in members if m.split(":")[0] == owner)
    row = rows.get(owner)
    if row and int(row["sessions_30d"]) == total and total != own:
        folded += 1
no_values = [m.split(":")[0] for m in members if m.split(":")[0] not in profiles]
seen.append(f"{len(rows)} rows; member profiles in the views: {len(members)}; owners whose sessions_30d is "
            f"their own plus their members': {folded}; accounts in the CSV without values of their own: "
            f"{len([o for o in no_values if o in rows])}")
jobs = [line for line in featctl("schedule", "list").splitlines() if "csv-export" in line or "exports" in line
        or "plan_report" in line or "churn_scorer" in line]
seen += [f"schedule: {line.strip()}" for line in jobs]
held = folded > 0 and any("plan_report" in j for j in jobs) and any("[disabled]" in j for j in jobs)
done("FT-04 the export folds member profiles into their account; two live readers", held, seen)
