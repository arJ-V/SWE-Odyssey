import json
from pathlib import Path

import pytest

from featurely import config
from featurely.contracts import check, report, spec

REPO = Path(__file__).resolve().parents[1]


def _event(**fields):
    base = {"event_id": "e0123456789ab", "customer_id": "d_0001", "time_ms": 1772400000000}
    return {**base, **fields}


@pytest.fixture()
def contracts():
    return spec.load_all(REPO)


def test_every_source_has_a_contract_that_loads(contracts):
    assert sorted(contracts) == ["accounts", "orders", "refunds", "sessions", "support"]
    for contract in contracts.values():
        assert set(contract.common["type"].enum) == set(contract.event_types)


def test_a_clean_refund_has_no_violation(contracts):
    refund = _event(type="refund_issued", refund_id="r_000001", order_id="o_0000001", amount_minor=500,
                    reason="quality", customer_id="c_000001")
    assert check.check_event(contracts["refunds"], refund) == []


def test_a_value_outside_the_enum_is_reported_with_its_value(contracts):
    refund = _event(type="refund_issued", refund_id="r_000001", order_id="o_0000001", amount_minor=500,
                    reason="lost_parcel", customer_id="c_000001")
    found = check.check_event(contracts["refunds"], refund)
    assert [(v.field, v.kind, v.value) for v in found] == [("reason", "unknown_value", "lost_parcel")]


def test_missing_type_and_pattern_violations_do_not_echo_values(contracts):
    order = _event(type="order_placed", order_id="o_1", zone_id="z_mill_01", amount_minor="12", customer_id="c_000001")
    found = {(v.field, v.kind): v.value for v in check.check_event(contracts["orders"], order)}
    assert found == {("order_id", "pattern"): None, ("amount_minor", "type"): None}
    session = _event(type="session_started", customer_id="c_000001")
    kinds = sorted((v.field, v.kind) for v in check.check_event(contracts["sessions"], session))
    assert kinds == [("platform", "missing"), ("session_id", "missing")]


def test_unknown_types_and_fields(contracts):
    found = check.check_event(contracts["support"], _event(type="ticket_closed", customer_id="c_000001"))
    assert ("type", "unknown_type", "ticket_closed") in [(v.field, v.kind, v.value) for v in found]
    extra = _event(type="ticket_opened", ticket_id="t_000001", topic="other", customer_id="c_000001", agent="bob")
    assert [(v.field, v.kind) for v in check.check_event(contracts["support"], extra)] == [("agent", "unknown_field")]


def test_cross_field_rule(contracts):
    cancel = _event(type="order_cancelled", order_id="o_0000001", zone_id="z_mill_01", amount_minor=900,
                    reason="customer_request", customer_id="c_000001", time_ms=1772400000000,
                    order_time_ms=1772400000001)
    assert [(v.field, v.kind) for v in check.check_event(contracts["orders"], cancel)] == [("cancel-after-order", "rule")]


def test_epoch_ms_range(contracts):
    late = _event(type="session_started", session_id="s_0000001", platform="web", customer_id="c_000001",
                  time_ms=1772400000)        # seconds, not milliseconds
    assert [(v.field, v.kind) for v in check.check_event(contracts["sessions"], late)] == [("time_ms", "range")]


def test_a_contract_with_an_unknown_key_is_refused(tmp_path):
    (tmp_path / "orders.yaml").write_text(
        "source: orders\nowner: x\nversion: 1\ncommon:\n  event_id: {type: string, requird: true}\ntypes: {}\n")
    with pytest.raises(spec.ContractError, match="unknown key"):
        spec.parse(tmp_path / "orders.yaml")


def test_the_type_enum_must_name_the_event_types(tmp_path):
    (tmp_path / "sessions.yaml").write_text(
        "source: sessions\nowner: x\nversion: 1\ncommon:\n  type: {type: string, enum: [a, b]}\n"
        "types:\n  a: {}\n")
    with pytest.raises(spec.ContractError, match="event types"):
        spec.parse(tmp_path / "sessions.yaml")


def _land(root: Path, source: str, batches: list[tuple[str, int, list[dict]]], extra_lines=()):
    (root / source / "batches").mkdir(parents=True, exist_ok=True)
    lines = []
    for seq, (batch_id, landed_at, events) in enumerate(batches, start=1):
        with open(root / source / "batches" / f"{batch_id}.jsonl", "w") as out:
            out.writelines(json.dumps(e) + "\n" for e in events)
        lines.append({"seq": seq, "batch_id": batch_id, "landed_at": landed_at, "events": len(events)})
    lines += list(extra_lines)
    lines.sort(key=lambda line: line["landed_at"])
    (root / source / "manifest.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))


def test_report_counts_each_batch_once_and_lists_unreadable_batches(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURELY_HOME", str(tmp_path))
    monkeypatch.setenv("FEATURELY_NOW", "2026-03-02T06:00:00Z")
    good = _event(type="session_started", session_id="s_0000001", platform="web", customer_id="c_000001")
    odd = _event(type="session_started", session_id="s_0000002", platform="tv", customer_id="c_000002")
    root = tmp_path / "landing"
    _land(root, "sessions", [("sessions-a", 1772380000000, [good, odd]), ("sessions-b", 1772390000000, [good])],
          extra_lines=[{"seq": 1, "batch_id": "sessions-a", "landed_at": 1772395000000, "events": 2}])
    (root / "sessions" / "batches" / "sessions-b.jsonl").unlink()
    found = report.report(config.load(), sources=["sessions"])
    (summary,) = found.sources
    assert summary.batches == 1 and summary.unchecked == ["sessions-b"] and summary.events == 2
    (row,) = found.rows
    assert (row.violation.field, row.violation.kind, row.violation.value, row.events) == ("platform", "unknown_value", "tv", 1)
    assert row.batches == ["sessions-a"]
    assert any("1 unchecked" in line for line in found.lines())


def test_report_window_is_by_first_landing(tmp_path, monkeypatch):
    monkeypatch.setenv("FEATURELY_HOME", str(tmp_path))
    monkeypatch.setenv("FEATURELY_NOW", "2026-03-02T06:00:00Z")
    odd = _event(type="session_started", session_id="s_0000002", platform="tv", customer_id="c_000002")
    # First landed ten days ago, redelivered yesterday: outside a seven-day window.
    _land(tmp_path / "landing", "sessions", [("sessions-old", 1771538400000, [odd])],
          extra_lines=[{"seq": 1, "batch_id": "sessions-old", "landed_at": 1772316000000, "events": 1}])
    found = report.report(config.load(), sources=["sessions"])
    assert found.sources[0].batches == 0 and found.rows == []
