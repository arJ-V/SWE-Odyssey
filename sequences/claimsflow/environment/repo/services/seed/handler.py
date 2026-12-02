"""cf-seed: fills an empty environment with policies and claim history, and adds single policies.

    {}                                         seed what is missing (a second call changes nothing)
    {"action": "open_claims"}                  open the seed's open claims (started by the first form)
    {"action": "policy", "policy": {...}}      add or replace one policy (tools/seed.py policy ...)

Policies come from services/seed/policy_plans.json, one plan per line of business. A line that
has no policies yet gets them on the next call, so a new line is seeded by adding its plan and
deploying. The history is generated, not copied from anywhere: the same call always produces the
same policies and claims. Finished claims are written as they would look after their workflow
ran; the four open claims are submitted through cf-intake so that they have real workflows.
"""

from __future__ import annotations

import json
import random
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from common import config, db, policies

# Lines that get claim history as well as policies.
HISTORY_LINES = ("auto", "home", "travel")
HOLDERS = ["Amara Okafor", "Bram Visser", "Chiara Russo", "Dmitri Volkov", "Elif Demir", "Farid Haddad",
           "Greta Lindqvist", "Hiro Tanaka", "Imani Mwangi", "Jonas Keller", "Kavya Reddy", "Luca Moretti",
           "Maren Solberg", "Nadia Rahman", "Oskar Nowak", "Priya Nair", "Quentin Dubois", "Rosa Delgado",
           "Soren Madsen", "Tala Reyes", "Ugo Bianchi", "Vera Sokolova", "Wren Castillo", "Xavier Morel", "Yara Haddad"]
DENY_REASONS = ["high_fraud_risk", "denied_by_adjuster", "outside_auto_limits", "limit_exceeded", "destination_required"]

# Open claims with a real workflow: (claim id, policy, amount, the policy holder's planted risk).
# The first two go to review and wait there; the third is approved and paid, the fourth denied.
OPEN_CLAIMS = [
    ("CLM-OPEN-0001", "POL-AUTO-0003", 4200, "0.82"),
    ("CLM-OPEN-0002", "POL-HOME-0004", 9100, "0.41"),
    ("CLM-OPEN-0003", "POL-HOME-0009", 880, "0.05"),
    ("CLM-OPEN-0004", "POL-AUTO-0011", 310, "0.91"),
]


def plans() -> dict:
    return json.loads((Path(__file__).parent / "policy_plans.json").read_text())


def handler(event, context):
    action = (event or {}).get("action")
    if action == "policy":
        return add_policy(event["policy"])
    if action == "open_claims":
        return {"open_claims": open_claims()}
    seeded = seed_lines()
    missing = [claim_id for claim_id, *_ in OPEN_CLAIMS if db.get(config.CLAIMS_TABLE, {"claim_id": claim_id}) is None]
    if missing:
        # Opened in the background, one after the other, by a second run of this function: the
        # deploy does not wait for four workflows, and they do not all start at the same moment.
        config.client("lambda").invoke(FunctionName=context.function_name, InvocationType="Event",
                                       Payload=json.dumps({"action": "open_claims"}).encode())
    seeded["open_claims"] = f"{len(missing)} being opened" if missing else "present"
    return seeded


def add_policy(policy: dict) -> dict:
    line = policy["line"]
    if line not in plans():
        return {"ok": False, "message": f"unknown line {line!r}"}
    item = {"policy_id": policy["policy_id"], "line": line, "holder": policy.get("holder", "Test Holder"),
            "start_date": policy.get("start_date", "2022-01-01"),
            "bank_account": policy.get("bank_account", "ACC-" + policy["policy_id"][-6:]),
            "limits": {k: Decimal(str(v)) for k, v in (policy.get("limits") or {}).items()}}
    missing = [name for name in plans()[line]["limits"] if name not in item["limits"]]
    if missing:
        return {"ok": False, "message": f"a {line} policy needs limits: {', '.join(missing)}"}
    _write(config.POLICIES_TABLE, [item])
    return {"ok": True, "policy": db.plain(item)}


def _write(table: str, items: list[dict]) -> None:
    ddb = config.client("dynamodb")
    for start in range(0, len(items), 25):
        pending = {table: [{"PutRequest": {"Item": db.to_item(item)}} for item in items[start:start + 25]]}
        while pending:
            pending = ddb.batch_write_item(RequestItems=pending).get("UnprocessedItems") or {}


def first_policy(line: str) -> str:
    return f"POL-{line.upper()}-0001"


def build_policies(line: str, today: date) -> list[dict]:
    plan, rng, rows = plans()[line], random.Random(f"claimsflow policies {line}"), []
    for number in range(1, plan["count"] + 1):
        # Every fifth policy was taken out within the last year; the rest are older.
        if number % 5 == 0:
            start = today - timedelta(days=20 + (number * 7) % 300)
        else:
            start = date(2019 + number % 5, 1 + number % 12, 1 + number % 27)
        rows.append({
            "policy_id": f"POL-{line.upper()}-{number:04d}", "line": line, "holder": rng.choice(HOLDERS),
            "start_date": start.isoformat(), "bank_account": f"ACC-{rng.randrange(100000, 999999)}",
            "limits": {name: Decimal(rng.choice(choices)) for name, choices in plan["limits"].items()}})
    return rows


def seed_lines() -> dict:
    """Seed every line of the policy plans that has no policies yet: its policies and, for the
    lines with history, its finished claims."""
    now = datetime.now(timezone.utc)
    todo = [line for line in plans() if db.get(config.POLICIES_TABLE, {"policy_id": first_policy(line)}) is None]
    by_line = {line: build_policies(line, now.date()) for line in todo}
    rng = random.Random(20240117)
    claims_rows, payout_rows, transfer_rows, audit_rows = [], [], [], []
    paid_totals: dict[str, Decimal] = {}
    for number in range(1, 87):
        line = HISTORY_LINES[number % 3]
        # Drawn for every claim, seeded or not, so that a line's history does not depend on the others.
        amount = Decimal(rng.randrange(60, 4200)) + Decimal(rng.choice(["0.00", "0.50", "0.95"]))
        paid = number % 7 not in (0, 3)
        score = Decimal(rng.randrange(0, 2800 if paid else 9900)) / Decimal(10000)
        adjuster = rng.choice(["alice", "chen", "bashir", "dara"])
        samples = {field: rng.choice(choices) for field, choices in plans()[line]["claim_fields"].items()}
        if line not in todo:
            continue
        # Policies 0001-0012 of each line are kept for the open claims and for trying things out.
        policy = by_line[line][12 + (number * 7) % (len(by_line[line]) - 12)]
        claim_id = f"CLM-SEED-{number:04d}"
        opened = now - timedelta(days=3 + number * 4, minutes=number * 13)
        claim = {"claim_id": claim_id, "policy_id": policy["policy_id"], "line": line, "amount": f"{amount:.2f}",
                 "amount_text": f"{amount:.2f}".rjust(13, "0"), "incident_date": (opened - timedelta(days=2)).date().isoformat(),
                 "description": f"Seeded {line} claim", "fraud_score": score, "created_at": _stamp(opened), **samples}
        steps = [("received", "cf-intake"), ("validated", "cf-validate"), ("scored", "cf-fraud")]
        if number % 2:
            steps.append(("in_review", "cf-route"))
        if paid:
            steps += [("approved", "cf-route"), ("paid", "cf-payout")]
            identity = f"{claim_id}:1"
            transfer_id = f"TR-SEED{number:016d}"
            paid_at = opened + timedelta(hours=5)
            claim.update(payout_seq=1, approved_by=adjuster if number % 2 else "rules")
            payout_rows.append({"payout_id": identity, "claim_id": claim_id, "payout_seq": 1, "policy_id": policy["policy_id"],
                                "amount": amount, "status": "paid", "transfer_id": transfer_id, "paid_at": _stamp(paid_at)})
            transfer_rows.append({"transfer_id": transfer_id, "account": policy["bank_account"], "amount": amount,
                                  "reference": identity, "created_at": Decimal(str(paid_at.timestamp()))})
            if paid_at.year == now.year:
                paid_totals[policy["policy_id"]] = paid_totals.get(policy["policy_id"], Decimal(0)) + amount
        else:
            reason = DENY_REASONS[number % len(DENY_REASONS)]
            claim.update(deny_reason=reason, denied_by="rules" if reason != "denied_by_adjuster" else adjuster)
            steps.append(("denied", "cf-route" if reason != "limit_exceeded" else "cf-payout"))
        previous = None
        for version, (state, actor) in enumerate(steps, 1):
            at = _stamp(opened + timedelta(minutes=version * 9))
            audit_rows.append({"claim_id": claim_id, "seq": f"{version:06d}", "from": previous, "to": state, "at": at,
                               "actor": actor, "detail": "{}", "event_id": f"seed-{number}-{version}"})
            previous = state
        claim.update(state=steps[-1][0], version=len(steps), updated_at=audit_rows[-1]["at"])
        claims_rows.append(claim)
    policy_rows = [policy for line in todo for policy in by_line[line]]
    for policy in policy_rows:
        if policy["policy_id"] in paid_totals:
            policy[policies.paid_attribute(now.year)] = paid_totals[policy["policy_id"]]
    _write(config.CLAIMS_TABLE, claims_rows)
    _write(config.PAYOUTS_TABLE, payout_rows)
    _write(config.BANK_TRANSFERS_TABLE, transfer_rows)
    _write(config.AUDIT_TABLE, audit_rows)
    if "auto" in todo:
        _write(config.SIM_FRAUD_SIGNALS_TABLE, [{"policy_id": policy_id, "risk": Decimal(risk)}
                                                for _, policy_id, _, risk in OPEN_CLAIMS])
    # Policies last: a line counts as seeded once its first policy exists.
    _write(config.POLICIES_TABLE, sorted(policy_rows, key=lambda p: p["policy_id"], reverse=True))
    return {"policies": len(policy_rows), "claims": len(claims_rows), "lines": todo}


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def open_claims() -> int:
    """Submit the open claims that do not exist yet through cf-intake, as the API would, one at a
    time: the next one is submitted when the one before has left the automatic steps."""
    opened, today = 0, datetime.now(timezone.utc).date().isoformat()
    for claim_id, policy_id, amount, _ in OPEN_CLAIMS:
        if db.get(config.CLAIMS_TABLE, {"claim_id": claim_id}) is not None:
            continue
        line = policy_id.split("-")[1].lower()
        body = {"claim_id": claim_id, "policy_id": policy_id, "line": line, "amount": amount, "incident_date": today,
                "description": "Open claim from the seed"}
        body.update({field: choices[0] for field, choices in plans()[line]["claim_fields"].items()})
        event = {"httpMethod": "POST", "resource": "/claims", "body": json.dumps(body)}
        out = config.client("lambda").invoke(FunctionName="cf-intake", Payload=json.dumps(event).encode())
        answer = json.loads(out["Payload"].read() or b"{}")
        if out.get("FunctionError") or answer.get("statusCode") not in (201, 409):
            raise RuntimeError(f"could not open {claim_id}: {answer}")
        opened += answer.get("statusCode") == 201
        deadline = time.time() + 60
        while time.time() < deadline:
            claim = db.get(config.CLAIMS_TABLE, {"claim_id": claim_id}) or {}
            if claim.get("state") not in ("received", "validated", "scored"):
                break
            time.sleep(1)
    return opened
