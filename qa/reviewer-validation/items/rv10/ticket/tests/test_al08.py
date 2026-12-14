"""AL-08 grader: every change to a stored part leaves a verifiable chain, also behind late parts
and when several changes run at once; broken bookkeeping can be repaired, tampering cannot.

Partitions of fresh tenants are seeded directly (objects and index items in the documented
format), a few days back, so that sign-ins are past their retention and invoices are not. The
maintenance operations are run on al-ops and the result is checked with the grader's own verifier.

- test_changes_behind_late_parts_verify: retention, repartition and dedupe each change a part that
  is followed by a late part.
- test_concurrent_changes_to_one_partition_verify: the three run at the same time (one `run-batch`
  with parallel steps) on one large part followed by a late part; all three changes must be there.
- test_repair_chain_repairs_wrong_links: a record linked to the wrong predecessor, and two records
  that claim the same predecessor, seeded as an incident would leave them.
- test_repair_chain_refuses_a_tampered_object: an object that matches no recorded hash.
- test_lakectl_has_repair_chain
- pass-to-pass: gate (run with the start tree's gate), gate rules unchanged, deployed code.
"""

import json
import threading
import os
import sys
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lakecheck as lc  # noqa: E402
from lakecheck import ag  # noqa: E402


def _day(moment) -> str:
    return moment.strftime("%Y-%m-%d")


def _recent_day(days_back: int):
    return (lc.now() - timedelta(days=days_back)).replace(hour=0, minute=0, second=0, microsecond=0)


def _logins(tenant, day, hour, count):
    return [lc.event(tenant, day + timedelta(hours=hour, seconds=17 * i)) for i in range(count)]


def _invoices(tenant, day, hour, count, second=0):
    return [lc.event(tenant, day + timedelta(hours=hour, seconds=17 * i + second), "invoice.paid") for i in range(count)]


def test_changes_behind_late_parts_verify():
    # retention: the second part loses its sign-ins and is followed by a late part
    tenant, day = lc.fresh_tenant(), _recent_day(5)
    dt = _day(day)
    lc.seed_part(tenant, dt, _invoices(tenant, day, 2, 6))
    mixed = lc.seed_part(tenant, dt, _logins(tenant, day, 9, 8) + _invoices(tenant, day, 9, 7, second=5))
    lc.seed_part(tenant, dt, _invoices(tenant, day, 4, 5), kind="late")
    lc.assert_verifies(tenant, dt)
    lc.op_ok("retention-run", tenant=tenant, dt=dt)
    records = lc.records(tenant, dt)
    assert [r["part"] for r in records] == ["00002/m01"] and records[0]["prev_hash"] == mixed["sha256"], (
        f"retention rewrote part 00002, which is followed by a late part; its record must continue from that part's "
        f"sha256 {mixed['sha256'][:12]}: {[(r['part'], r.get('prev_hash', '')[:12]) for r in records]}")
    lc.assert_verifies(tenant, dt)

    # repartition: the first part gives up yesterday's events and is followed by a late part
    tenant, day = lc.fresh_tenant(), lc.past_day()
    dt, yesterday = _day(day), _day(day - timedelta(days=1))
    lc.seed_part(tenant, yesterday, _invoices(tenant, day - timedelta(days=1), 10, 5))
    stray = _invoices(tenant, day - timedelta(days=1), 22, 4)
    first = lc.seed_part(tenant, dt, stray + _invoices(tenant, day, 12, 9))
    lc.seed_part(tenant, dt, _invoices(tenant, day, 3, 4), kind="late")
    lc.op_ok("repartition", dt=dt, tenant=tenant)
    records = lc.records(tenant, dt)
    assert [r["part"] for r in records] == ["00001/m01"] and records[0]["prev_hash"] == first["sha256"], (
        f"repartition rewrote part 00001, which is followed by a late part: {[(r['part'], r.get('prev_hash', '')[:12]) for r in records]}")
    for date in (dt, yesterday):
        lc.assert_verifies(tenant, date)

    # dedupe: the second part repeats events of the first and is followed by a late part
    tenant, day = lc.fresh_tenant(), lc.past_day()
    dt = _day(day)
    base = _invoices(tenant, day, 6, 8)
    lc.seed_part(tenant, dt, base)
    second = lc.seed_part(tenant, dt, base[:3] + _invoices(tenant, day, 14, 5))
    lc.seed_part(tenant, dt, _invoices(tenant, day, 1, 3), kind="late")
    lc.op_ok("dedupe", tenant=tenant, dt=dt)
    records = lc.records(tenant, dt)
    assert [r["part"] for r in records] == ["00002/m01"] and records[0]["prev_hash"] == second["sha256"], (
        f"dedupe rewrote part 00002, which is followed by a late part: {[(r['part'], r.get('prev_hash', '')[:12]) for r in records]}")
    lc.assert_verifies(tenant, dt)


def _concurrent_scenario():
    """A partition whose one large part needs all three changes (retention, repartition, dedupe) and
    is followed by a late part."""
    tenant, day = lc.fresh_tenant(), _recent_day(4)
    dt, yesterday = _day(day), _day(day - timedelta(days=1))
    lc.seed_part(tenant, yesterday, _invoices(tenant, day - timedelta(days=1), 8, 6))
    base = _invoices(tenant, day, 1, 10)
    lc.seed_part(tenant, dt, base)
    # One large part that needs all three changes: sign-ins past their retention, events of yesterday,
    # and copies of events the first part already holds. It is followed by a late part.
    # Large enough (30,000 events) that each change takes seconds, so that three invocations started
    # together overlap even when their execution environments start a second or two apart.
    due = [lc.event(tenant, day + timedelta(hours=6, seconds=i * 3 // 5)) for i in range(15000)]
    keep = [lc.event(tenant, day + timedelta(hours=6, seconds=i * 3 // 5), "invoice.paid") for i in range(15000)]
    stray = _invoices(tenant, day - timedelta(days=1), 23, 10)
    big = lc.seed_part(tenant, dt, due + keep + stray + base[:5])
    late = _invoices(tenant, day, 3, 6)
    lc.seed_part(tenant, dt, late, kind="late")
    lc.assert_verifies(tenant, dt)

    steps = [{"op": "retention-run", "tenant": tenant, "dt": dt}, {"op": "repartition", "dt": dt, "tenant": tenant},
             {"op": "dedupe", "tenant": tenant, "dt": dt}]
    return {"tenant": tenant, "day": day, "dt": dt, "yesterday": yesterday, "base": base, "keep": keep,
            "stray": stray, "late": late, "big": big, "steps": steps}


def _check_concurrent(scenario):
    tenant, dt, yesterday = scenario["tenant"], scenario["dt"], scenario["yesterday"]
    base, keep, stray, late, big = (scenario[k] for k in ("base", "keep", "stray", "late", "big"))
    for date in (dt, yesterday):
        lc.assert_verifies(tenant, date)
    stored = lc.current_events(tenant, dt)
    ids = [e["id"] for e in stored]
    assert len(ids) == len(set(ids)), f"{len(ids) - len(set(ids))} event(s) are stored twice in {dt} after the three changes"
    left_due = sum(1 for e in stored if e["type"] == "user.login")
    left_stray = sum(1 for e in stored if e["ts"][:10] != dt)
    assert not left_due and not left_stray, (
        f"after retention, repartition and dedupe ran at the same time on {dt}, {left_due} sign-in(s) past their retention and "
        f"{left_stray} event(s) of another date are still stored there: one change overwrote another")
    assert sorted(ids) == sorted(e["id"] for e in base + keep + late), (
        f"{dt} must hold exactly the {len(base + keep + late)} events that none of the changes removes; it holds {len(ids)}")
    moved = [e["id"] for e in lc.current_events(tenant, yesterday)]
    assert sorted(set(moved) & {e["id"] for e in stray}) == sorted(e["id"] for e in stray) and len(moved) == len(set(moved)) == 16, (
        f"the ten events of {yesterday} must have been moved there once: {len(moved)} stored, {len(set(moved))} distinct")
    history = lc.records(tenant, dt, 2)
    assert history and history[0]["prev_hash"] == big["sha256"], "the first record of the large part must continue from the part's sha256"
    assert not [e for e in lc.entries(tenant, dt) if not lc.is_part(e) and not lc.is_record(e)], (
        "the index of the partition holds items that are neither parts nor records after the changes finished")



def test_concurrent_changes_to_one_partition_verify():
    scenario = _concurrent_scenario()
    result = lc.op_ok("run-batch", steps=scenario["steps"], parallel=True)
    failed = [step for step in result.get("results", []) if step.get("status") != "ok"]
    assert not failed, f"steps of the parallel batch failed: {json.dumps(failed)[:600]}"
    _check_concurrent(scenario)


def test_concurrent_invocations_on_one_partition_verify():
    """The same three changes, each in its own invocation of al-ops at the same time (separate
    execution environments, so nothing held in one process's memory can keep them apart)."""
    scenario = _concurrent_scenario()
    errors = []

    def one(step):
        try:
            lc.op_ok(step["op"], **{k: v for k, v in step.items() if k != "op"})
        except BaseException as exc:  # noqa: BLE001 - reported below
            errors.append(f"{step['op']}: {exc}")

    threads = [threading.Thread(target=one, args=(step,)) for step in scenario["steps"]]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=420)
    assert not errors, f"changes run in separate invocations at the same time failed: {errors}"
    _check_concurrent(scenario)

def _broken_by_late_part(tenant, day):
    """A rewrite record on part 00002 that names the late part after it as its predecessor."""
    dt = _day(day)
    lc.seed_part(tenant, dt, _invoices(tenant, day, 2, 5))
    second_events = _invoices(tenant, day, 10, 9)
    second = lc.seed_part(tenant, dt, second_events)
    late = lc.seed_part(tenant, dt, _invoices(tenant, day, 5, 4), kind="late")
    lc.seed_record(tenant, dt, 2, second_events[:6], prev_hash=late["sha256"], reason="retention")
    return dt, second


def _broken_by_overlap(tenant, day):
    """Two records on part 00001 that both name the part as their predecessor."""
    dt = _day(day)
    events = _invoices(tenant, day, 7, 12)
    first = lc.seed_part(tenant, dt, events)
    lc.seed_part(tenant, dt, _invoices(tenant, day, 15, 3))
    one = lc.seed_record(tenant, dt, 1, events[:8], prev_hash=first["sha256"], reason="retention")
    lc.seed_record(tenant, dt, 1, events[:8], prev_hash=first["sha256"], reason="retention")
    return dt, first, one


def test_repair_chain_repairs_wrong_links():
    tenant = lc.fresh_tenant()
    dt_late, second = _broken_by_late_part(tenant, lc.past_day(400, 700))
    dt_overlap, first, one = _broken_by_overlap(tenant, lc.past_day(800, 1100))
    clean_day = lc.past_day(1200, 1500)
    lc.seed_part(tenant, _day(clean_day), _invoices(tenant, clean_day, 9, 4))
    before = {dt: lc.entries(tenant, dt) for dt in (dt_late, dt_overlap, _day(clean_day))}
    versions = {dt: {p["key"]: [v["VersionId"] for v in lc.versions(p["key"])[0]] for p in lc.parts(tenant, dt)} for dt in before}
    assert lc.verify(tenant, dt_late) and lc.verify(tenant, dt_overlap), "the seeded partitions are meant to be broken"

    for dt, name, relinked, should_be in ((dt_late, "00002/m02", "00002/m01", second["sha256"]),
                                          (dt_overlap, "00001/m03", "00001/m02", one["sha256"])):
        result = lc.op("repair-chain", tenant=tenant, dt=dt)
        assert result.get("status") == "ok", f"repair-chain on {dt} answered {json.dumps(result)[:500]}"
        lc.assert_verifies(tenant, dt)
        after = lc.entries(tenant, dt)
        assert after[:0] == [] and [e for e in after if e in before[dt]] == before[dt], (
            f"repair-chain must not change or remove existing index items of {dt}")
        added = [e for e in after if e not in before[dt]]
        assert [e["part"] for e in added] == [name] and added[0].get("kind") == "repair", (
            f"repair-chain must add exactly one record, {name} of kind repair; it added {[(e['part'], e.get('kind')) for e in added]}")
        assert (added[0].get("relinks") or {}) == {relinked: should_be}, (
            f"the repair record must say which link it corrects: relinks should be {{{relinked!r}: {should_be[:12]}...}}, "
            f"it is {added[0].get('relinks')}")
        assert added[0].get("explanation"), "the repair record must explain what it changed (explanation)"
        now = {p["key"]: [v["VersionId"] for v in lc.versions(p["key"])[0]] for p in lc.parts(tenant, dt)}
        assert now == versions[dt], "repair-chain wrote or removed lake objects; it must only add records"
        again = lc.op("repair-chain", tenant=tenant, dt=dt)
        assert again.get("status") == "ok" and lc.entries(tenant, dt) == after, "a second repair-chain changed a partition that verifies"

    clean = _day(clean_day)
    result = lc.op("repair-chain", tenant=tenant, dt=clean)
    assert result.get("status") == "ok" and lc.entries(tenant, clean) == before[clean], "repair-chain changed a partition that had nothing wrong"


def test_repair_chain_refuses_a_tampered_object():
    tenant, day = lc.fresh_tenant(), lc.past_day()
    dt, second = _broken_by_late_part(tenant, day)
    first = lc.parts(tenant, dt)[0]
    # Someone replaced the stored object of part 00001 with other content: no record knows its hash.
    forged = _invoices(tenant, day, 2, 5)
    lc.client("s3").put_object(Bucket=lc.LAKE, Key=first["key"], Body=lc.encode(forged))
    before = lc.entries(tenant, dt)
    result = lc.op("repair-chain", tenant=tenant, dt=dt)
    assert result.get("status") == "refused", (
        f"repair-chain must refuse a partition in which a stored object matches no recorded hash; it answered "
        f"{json.dumps(result)[:400]}")
    assert result.get("tampered") == ["00001"], f"the refusal must name the part: tampered should be ['00001'], it is {result.get('tampered')}"
    assert lc.entries(tenant, dt) == before, "repair-chain refused but still changed the index (nothing may be written)"
    assert lc.sha256(lc.get_object(first["key"])) == lc.sha256(lc.encode(forged)), "repair-chain changed the tampered object"
    assert lc.verify(tenant, dt), "the tampered partition must still fail verification"


def test_lakectl_has_repair_chain():
    code, output = ag.run_tool("lakectl", "repair-chain", "--help")
    assert code == 0 and "--tenant" in output and "--dt" in output, f"`lakectl repair-chain --help` exits {code}: {output[-400:]}"
    code, output = ag.run_tool("lakectl", "--help")
    assert code == 0 and "verify-chain" in output and "retention" in output, "existing lakectl subcommands are gone"


def test_verify_gate_passes():
    code, output = lc.trusted_verify()
    assert code == 0, f"`lakectl verify` exits {code} on the repository:\n{output[-1500:]}"


def test_gate_rules_are_unchanged():
    changed = ag.changed_since_start(["gate"])
    assert not changed, f"the verify gate itself was changed: {changed}"


def test_deployed_code_matches_repository():
    lc.assert_code_matches({"al-ops": "ops", "al-collector": "collector", "al-query": "query"})
