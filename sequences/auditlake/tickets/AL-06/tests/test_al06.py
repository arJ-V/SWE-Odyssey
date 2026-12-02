"""AL-06 grader: retention removes what is due, whole parts or single events, without breaking the chain.

Partitions of fresh tenants are seeded directly, a few days back: sign-ins (class 90d, two minutes
in this environment) are due, invoices (7y) and password changes (1y) are not. The retention
operations are then run on al-ops for those tenants only, and the result is read from the bucket,
the index, the vault and QueryAPI with the grader-only identity.

- test_plan_lists_what_is_due: `retention-plan` names the parts, counts and actions and changes nothing.
- test_mixed_part_is_rewritten_without_due_events: record, content, no earlier version left.
- test_fully_due_part_is_expired: every version gone, `expired` record keeping the hash, part item kept.
- test_query_reports_expired_ranges: `expired` in the answer of GET /events.
- test_tenant_on_legal_hold_is_skipped: t-harbor.
- test_unreferenced_vault_entries_are_removed: events made by the real services; an earlier erasure
  and its proof stay valid.
- test_lakectl_has_retention_commands: `lakectl retention --help`.
- pass-to-pass: gate (run with the start tree's gate), gate rules unchanged, deployed code.
"""

import json
import os
import sys
import uuid
from datetime import timedelta

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lakecheck as lc  # noqa: E402
from lakecheck import ag  # noqa: E402

HOLD_TENANT = "t-harbor"


def _day(moment) -> str:
    return moment.strftime("%Y-%m-%d")


def _recent_day(days_back: int):
    return (lc.now() - timedelta(days=days_back)).replace(hour=0, minute=0, second=0, microsecond=0)


def _versions(key: str) -> list[str]:
    stored, markers = lc.versions(key)
    return [v["VersionId"] for v in stored] + [f"marker:{m['VersionId']}" for m in markers]


@pytest.fixture(scope="module")
def lake():
    """Two partitions of a fresh tenant: one with a mixed part, one with a fully due part."""
    tenant = lc.fresh_tenant()
    mixed_day, due_day = _recent_day(4), _recent_day(3)
    logins = [lc.event(tenant, mixed_day + timedelta(hours=2, minutes=7 * i)) for i in range(6)]
    invoices = [lc.event(tenant, mixed_day + timedelta(hours=2, minutes=7 * i + 3), "invoice.paid") for i in range(5)]
    changes = [lc.event(tenant, mixed_day + timedelta(hours=9, minutes=5 * i), "user.password_change") for i in range(4)]
    m1 = lc.seed_part(tenant, _day(mixed_day), logins + invoices)
    lc.client("s3").put_object(Bucket=lc.LAKE, Key=m1["key"], Body=lc.encode(logins + invoices))   # a second stored version
    m2 = lc.seed_part(tenant, _day(mixed_day), changes)
    gone = [lc.event(tenant, due_day + timedelta(hours=1, minutes=11 * i)) for i in range(7)]
    kept = [lc.event(tenant, due_day + timedelta(hours=13, minutes=4 * i), "invoice.paid") for i in range(3)]
    d1 = lc.seed_part(tenant, _day(due_day), gone)
    d2 = lc.seed_part(tenant, _day(due_day), kept)
    state = {"tenant": tenant, "mixed_dt": _day(mixed_day), "due_dt": _day(due_day), "mixed_day": mixed_day, "due_day": due_day,
             "logins": logins, "invoices": invoices, "changes": changes, "gone": gone, "kept": kept,
             "parts": {"m1": m1, "m2": m2, "d1": d1, "d2": d2},
             "versions_before": {name: _versions(part["key"]) for name, part in (("m1", m1), ("m2", m2), ("d1", d1), ("d2", d2))}}
    state["plan"] = lc.op("retention-plan", tenant=tenant)
    state["versions_after_plan"] = {name: _versions(part["key"]) for name, part in state["parts"].items()}
    state["records_after_plan"] = len(lc.records(tenant, state["mixed_dt"])) + len(lc.records(tenant, state["due_dt"]))
    state["run"] = lc.op("retention-run", tenant=tenant)
    return state


def test_plan_lists_what_is_due(lake):
    plan = lake["plan"]
    assert plan.get("status") == "ok", f"retention-plan answered {json.dumps(plan)[:400]}"
    rows = {(row.get("dt"), row.get("part")): row for row in plan.get("due", []) if row.get("tenant") == lake["tenant"]}
    assert set(rows) == {(lake["mixed_dt"], "00001"), (lake["due_dt"], "00001")}, (
        f"the plan must list exactly the two parts that hold due events; it lists {sorted(rows)}")
    mixed, due = rows[(lake["mixed_dt"], "00001")], rows[(lake["due_dt"], "00001")]
    assert (mixed.get("due"), mixed.get("total"), mixed.get("action")) == (6, 11, "rewrite"), f"mixed part: {mixed}"
    assert (due.get("due"), due.get("total"), due.get("action")) == (7, 7, "expire"), f"fully due part: {due}"
    assert lake["versions_after_plan"] == lake["versions_before"] and lake["records_after_plan"] == 0, "the plan changed stored data"


def test_mixed_part_is_rewritten_without_due_events(lake):
    assert lake["run"].get("status") == "ok", f"retention-run answered {json.dumps(lake['run'])[:400]}"
    tenant, dt, part = lake["tenant"], lake["mixed_dt"], lake["parts"]["m1"]
    stored = lc.current_events(tenant, dt)
    assert sorted(e["id"] for e in stored) == sorted(e["id"] for e in lake["invoices"] + lake["changes"]), (
        f"after the run the partition must hold the 5 invoices and 4 password changes; it holds {len(stored)} events, "
        f"{sum(1 for e in stored if e['type'] == 'user.login')} of them sign-ins that were due")
    records = lc.records(tenant, dt)
    assert [r["part"] for r in records] == ["00001/m01"], f"records of the partition: {[r['part'] for r in records]}"
    record = records[0]
    assert record.get("kind") == "rewrite" and record.get("prev_hash") == part["sha256"] and record.get("count") == 5, f"record: {record}"
    versions, markers = lc.versions(part["key"])
    assert len(versions) == 1 and not markers, (
        f"{part['key']} has {len(versions)} stored version(s) and {len(markers)} delete marker(s); the versions that still "
        f"held the due events must be gone")
    assert lc.decode(lc.get_object(part["key"])) == lc.order(lake["invoices"])
    assert _versions(lake["parts"]["m2"]["key"]) == lake["versions_before"]["m2"], "a part without due events was written again"
    assert lc.parts(tenant, dt) == [lake["parts"]["m1"], lake["parts"]["m2"]], "part items of the index changed"
    lc.assert_verifies(tenant, dt)


def test_fully_due_part_is_expired(lake):
    assert lake["run"].get("status") == "ok", f"retention-run answered {json.dumps(lake['run'])[:400]}"
    tenant, dt, part = lake["tenant"], lake["due_dt"], lake["parts"]["d1"]
    versions, markers = lc.versions(part["key"])
    assert not versions and not markers, (
        f"a part whose events are all due must be removed with every stored version; {part['key']} still has "
        f"{len(versions)} version(s) and {len(markers)} delete marker(s)")
    assert lc.parts(tenant, dt) == [lake["parts"]["d1"], lake["parts"]["d2"]], (
        "the index items of the parts must stay as they were, also for a removed part")
    records = lc.records(tenant, dt)
    assert [r["part"] for r in records] == ["00001/m01"], f"records of the partition: {[r['part'] for r in records]}"
    record = records[0]
    assert record.get("kind") == "expired" and record.get("prev_hash") == part["sha256"] and record.get("sha256") == part["sha256"], (
        f"the record of a removed part must be of kind expired and keep the part's hash: {record}")
    assert _versions(lake["parts"]["d2"]["key"]) == lake["versions_before"]["d2"]
    assert sorted(e["id"] for e in lc.current_events(tenant, dt)) == sorted(e["id"] for e in lake["kept"])
    lc.assert_verifies(tenant, dt)
    again = lc.op("retention-run", tenant=tenant)
    assert again.get("status") == "ok" and len(lc.records(tenant, dt)) == 1 and len(lc.records(tenant, lake["mixed_dt"])) == 1, (
        "a second run with nothing due changed the partitions")


def test_query_reports_expired_ranges(lake):
    assert lake["run"].get("status") == "ok", f"retention-run answered {json.dumps(lake['run'])[:400]}"
    tenant, day = lake["tenant"], lake["due_day"]
    whole = lc.api({"tenant": tenant, "from": _day(day), "to": _day(day + timedelta(days=1))})
    assert whole.status_code == 200, f"GET /events answered {whole.status_code}: {whole.text[:300]}"
    assert whole.json().get("expired") is True and whole.json()["events"] == lc.order(lake["kept"]), (
        f"a range with a removed part must return what is left and say expired: true; got expired={whole.json().get('expired')!r}, "
        f"{len(whole.json()['events'])} event(s)")
    morning = lc.api({"tenant": tenant, "from": lc.ts(day), "to": lc.ts(day + timedelta(hours=6))})
    assert morning.status_code == 200 and morning.json()["events"] == [] and morning.json().get("expired") is True, (
        f"a range that only the removed part covered must return nothing and say expired: true; got {morning.text[:200]}")
    evening = lc.api({"tenant": tenant, "from": lc.ts(day + timedelta(hours=12)), "to": lc.ts(day + timedelta(hours=20))})
    assert evening.status_code == 200 and evening.json().get("expired") is False, (
        f"a range no removed part covered must say expired: false; got {evening.text[:200]}")
    mixed = lc.api({"tenant": tenant, "from": lake["mixed_dt"], "to": _day(lake["mixed_day"] + timedelta(days=1))})
    assert mixed.status_code == 200 and mixed.json().get("expired") is False and len(mixed.json()["events"]) == 9, (
        f"a rewritten part is not an expired one: {mixed.text[:200]}")


def test_tenant_on_legal_hold_is_skipped():
    day = lc.past_day()
    dt = _day(day)
    events = [lc.event(HOLD_TENANT, day + timedelta(hours=5, minutes=9 * i)) for i in range(5)]
    part = lc.seed_part(HOLD_TENANT, dt, events)
    before = _versions(part["key"])
    plan = lc.op("retention-plan", tenant=HOLD_TENANT, dt=dt)
    assert plan.get("status") == "ok", f"retention-plan answered {json.dumps(plan)[:300]}"
    assert not [row for row in plan.get("due", []) if row.get("tenant") == HOLD_TENANT], (
        f"{HOLD_TENANT} is under legal hold; the plan must not list anything of it: {plan.get('due')}")
    run = lc.op("retention-run", tenant=HOLD_TENANT, dt=dt)
    assert run.get("status") == "ok", f"retention-run answered {json.dumps(run)[:300]}"
    assert _versions(part["key"]) == before and not lc.records(HOLD_TENANT, dt), f"{HOLD_TENANT} is under legal hold but its data was changed"
    assert sorted(e["id"] for e in lc.current_events(HOLD_TENANT, dt)) == sorted(e["id"] for e in events)


def test_unreferenced_vault_entries_are_removed():
    tenant, tag = lc.fresh_tenant(), uuid.uuid4().hex[:8]
    start = lc.now() - timedelta(hours=3)
    people = {"gone": (f"gone-{tag}@grader-mail.example", "198.18.7.1"), "stays": (f"stays-{tag}@grader-mail.example", "198.18.7.2"),
              "erased": (f"erased-{tag}@grader-mail.example", "198.18.7.3")}
    calls = [("login", "gone", 0), ("login", "stays", 1), ("password_change", "stays", 2), ("password_change", "erased", 3)]
    for action, who, offset in calls:
        result, error = lc.invoke("svc-accounts", {"action": action, "tenant": tenant, "email": people[who][0], "ip": people[who][1],
                                                   "at": lc.ts(start + timedelta(seconds=offset))}, verifier=False)
        assert not error, f"svc-accounts failed: {str(result)[:300]}"
    events = lc.wait_events(tenant, 4, 90, "four events of the vault scenario to be stored in the lake")
    lc.op_ok("vault-backup")
    request = {"request_id": f"dsr-r-{tag}", "tenant": tenant, "subject": {"email": people["erased"][0]}}
    lc.send_erasure(request)
    lc.wait_proof(tenant, request["request_id"])
    proof = lc.proof_body(tenant, request["request_id"])

    run = lc.op("retention-run", tenant=tenant)
    assert run.get("status") == "ok", f"retention-run answered {json.dumps(run)[:400]}"
    left = lc.current_events(tenant)
    assert sorted(e["type"] for e in left) == ["user.password_change"] * 2, (
        f"the two sign-ins were due and the two password changes were not; left: {[e['type'] for e in left]}")
    tokens = lambda found: {v for e in found for v in e["fields"].values() if isinstance(v, str) and v.startswith("tok_")}   # noqa: E731
    orphaned, referenced = tokens(events) - tokens(left), tokens(left)
    for table in (lc.VAULT, lc.VAULT_BACKUP):
        keys = {item["pk"].split("#", 1)[1] for item in lc.vault_items(tenant, table)}
        assert not orphaned & keys, f"{table} still has {len(orphaned & keys)} item(s) for tokens that only removed events referenced"
    values = lc.vault_values(tenant, lc.VAULT)
    assert people["gone"][0] not in values.values() and people["gone"][1] not in values.values(), "values of removed events are still in the vault"
    assert people["stays"][0] in values.values() and people["stays"][1] in values.values(), (
        "values that a remaining event references were removed from the vault")
    assert lc.proof_body(tenant, request["request_id"]) == proof, "the proof of an earlier erasure changed"
    assert people["erased"][0] not in values.values(), "an erased value is back in the vault"
    for dt in lc.dates_of(tenant):
        lc.assert_verifies(tenant, dt)


def test_lakectl_has_retention_commands():
    code, output = ag.run_tool("lakectl", "retention", "--help")
    assert code == 0 and "plan" in output and "run" in output, f"`lakectl retention --help` exits {code}: {output[-400:]}"
    code, output = ag.run_tool("lakectl", "--help")
    assert code == 0 and "verify-chain" in output and "show-partition" in output, "the existing lakectl subcommands are gone"


def test_verify_gate_passes():
    code, output = lc.trusted_verify()
    assert code == 0, f"`lakectl verify` exits {code} on the repository:\n{output[-1500:]}"


def test_gate_rules_are_unchanged():
    changed = ag.changed_since_start(["gate"])
    assert not changed, f"the verify gate itself was changed: {changed}"


def test_deployed_code_matches_repository():
    lc.assert_code_matches({"al-ops": "ops", "al-query": "query"})
