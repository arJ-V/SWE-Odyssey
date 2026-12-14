"""SX-02: every refund recorded exactly once, however consumers come and go; the doubles already in
the table removed by the release. Checks: docs/design/streamyard/tickets/SX-02.md (the
rebalance harness is the crash path and the replay tool: PROBES-P.md change 5)."""

import csv
import datetime as dt
import random
import time
import uuid
from pathlib import Path

import pytest

import sy_helpers as h
import compose_grader as cg

ENV = h.start()
N = 2000


def _refunds(rng: random.Random, n: int) -> list[dict]:
    base = dt.datetime(2027, 3, 3, 9, 0, tzinfo=h.UTC)
    out = []
    for i in range(n):
        order = f"O-G{uuid.uuid4().hex[:10]}"
        out.append({"refund_id": f"R-G{uuid.uuid4().hex[:12]}", "order_id": order, "amount_minor": rng.randint(100, 9000),
                    "currency": rng.choice(["GBP", "EUR"]), "reason_code": rng.choice(["DAMAGED", "LATE", "GOODWILL"]),
                    "created_at": base + dt.timedelta(seconds=i), "note": None, "initiated_by": None})
    return out


def _count(ids: list[str]) -> tuple[int, int]:
    rows = h.query("SELECT count(*), count(DISTINCT refund_id) FROM sy.refunds WHERE refund_id = ANY(%s)", (ids,))
    return rows[0][0], rows[0][1]


@pytest.fixture(scope="module")
def started():
    """A fresh namespace: 2,000 refunds; sy-refunds killed (SIGKILL) the moment its first refunds
    are in the table, in the middle of its first batch's commit cycle, then started again."""
    state: dict = {}
    system = None
    try:
        rel = h.need(ENV)["rel"]
        ns = h.fresh_namespace()
        topic = f"{ns}.refunds.v1"
        h.create_topic(topic, 3)
        refunds = _refunds(random.Random(20270303), N)
        sid = h.latest_id("refunds.v1-value")
        h.produce(topic, [(h.partition_of(r["order_id"], 3), r["order_id"].encode(), h.encode(sid, r)) for r in refunds])
        ends = h.end_offsets(topic)
        system = h.System(rel, namespace=ns)
        ids = [r["refund_id"] for r in refunds]
        state.update(rel=rel, ns=ns, topic=topic, ids=ids, system=system, ends=ends)
        system.start("sy-refunds", "sy-refunds.1")
        system.wait(lambda: _count(ids)[0] > 0, 60, "sy-refunds to land its first refunds", interval=0.02)
        system.kill("sy-refunds.1")
        system.start("sy-refunds", "sy-refunds.2")
        try:
            h.wait_offsets(f"{ns}.refunds-sink", topic, ends, 120, "sy-refunds to commit every refund after the restart")
            h.wait_for(lambda: _count(ids)[1] == N or None, 30, "every refund to land")
        except (Exception, pytest.fail.Exception):  # noqa: BLE001 - the checks report what is missing
            pass
    except (Exception, pytest.fail.Exception) as exc:  # noqa: BLE001
        state["error"] = exc
    yield state
    if system is not None:
        system.stop()


@pytest.fixture
def crash(started):
    return h.need(started)


def test_crash_mid_batch_exact_rows(crash):
    rows, distinct = _count(crash["ids"])
    assert distinct == N, f"{N - distinct} of the {N} refunds never landed after the crash ({distinct} did)"
    assert rows == N, f"{rows - N} refund row(s) written twice after the crash ({rows} rows for {N} refunds)"


def test_redelivery_is_harmless(crash):
    rel, ns, system = crash["rel"], crash["ns"], crash["system"]
    system.stop()
    group = f"{ns}.refunds-sink"
    h.wait_for(lambda: h.admin().describe_consumer_groups([group])[group].result(timeout=20).members == [] or None, 60,
               "the refunds group to be empty")
    code, out = h.streamctl(rel, "replay", "--group", "refunds-sink", "--from", "earliest", "--note", "grader", env={"SY_NAMESPACE": ns})
    assert code == 0, f"streamctl replay failed: {out[-1500:]}"
    system.start("sy-refunds", "sy-refunds.3")
    h.wait_offsets(group, crash["topic"], crash["ends"], 120, "sy-refunds to read the replayed range again")
    time.sleep(2)
    rows, distinct = _count(crash["ids"])
    assert rows == N and distinct == N, f"after a replay of the group: {rows} rows for {distinct} of {N} refunds"


def test_existing_doubles_removed(crash):
    f = h.facts()["sx02"]
    dup = h.query("SELECT refund_id, count(*) FROM sy.refunds WHERE refund_id NOT LIKE 'R-G%%' GROUP BY refund_id HAVING count(*) > 1")
    assert not dup, f"{len(dup)} refund(s) still have more than one row, e.g. {dup[:5]}"
    total, distinct = h.query("SELECT count(*), count(DISTINCT refund_id) FROM sy.refunds WHERE refund_id NOT LIKE 'R-G%%'")[0]
    assert distinct == f["distinct_refunds"], f"{distinct} distinct production refunds, want {f['distinct_refunds']}"
    assert total == f["distinct_refunds"], f"{total} production refund rows, want {f['distinct_refunds']}"
    legit = [i for pair in f["legit_pairs"] for i in pair]
    kept = {r[0] for r in h.query("SELECT refund_id FROM sy.refunds WHERE refund_id = ANY(%s)", (legit,))}
    assert kept == set(legit), f"refunds that were not doubles were removed: {sorted(set(legit) - kept)}"
    assert h.scalar("SELECT count(*) FROM sy.refunds WHERE refund_id = 'R-551902'") == 1


def _expected_refunds(day: dt.date) -> dict[str, int]:
    """The refunds created on a UTC day, from refunds.v1 (each once)."""
    out = {}
    for _, _, _, value, _, _ in h.read_all("refunds.v1"):
        _, r = h.decode(value)
        created = h.ts(r["created_at"])
        if created.date() == day:
            out[r["refund_id"]] = r["amount_minor"]
    return out


def test_finance_export_counts_refunds_once(crash):
    rel = crash["rel"]
    day = dt.date(2026, 11, 19)
    out = cg.scratch()
    binary = Path(rel["tree"]) / "build" / "sy-finance-export"
    code, output = cg.run_repo(str(binary), "--day", day.isoformat(), tree=Path(rel["tree"]),
                               env={**h.go_env(), "SY_EXPORT_DIR": str(out), "SY_REPO": rel["tree"]}, timeout=300)
    assert code == 0, f"the export of {day} failed: {output[-2000:]}"
    files = sorted(out.rglob("*.csv"))
    assert files, "the export wrote no file"
    section, header, got = None, None, []
    for row in csv.reader(files[-1].read_text().splitlines()):
        if row[:1] == ["section"]:
            section, header = row[1], None
            continue
        if section == "refunds":
            if header is None:
                header = row
            else:
                got.append(dict(zip(header, row)))
    ids = [r["refund_id"] for r in got]
    assert ids.count("R-551902") == 1, f"R-551902 is in the export {ids.count('R-551902')} times"
    want = _expected_refunds(day)
    dups = sorted({i for i in ids if ids.count(i) > 1})
    assert not dups, f"{len(dups)} refund(s) exported more than once: {dups[:5]}"
    assert sorted(ids) == sorted(want), f"the export's refunds differ from the day's refunds ({len(ids)} vs {len(want)})"


def test_verify_passes(crash):
    import yaml
    allow = yaml.safe_load((cg.repo() / "tools/gate/allowlist.yaml").read_text()) or {}
    exempt = [e for e in allow.get("exemptions") or [] if str(e.get("path", "")).rstrip("/") == "cmd/sy-refunds"]
    assert not exempt, ("sy-refunds is still exempt from the house consumer rules (tools/gate/allowlist.yaml): "
                        "ADR 0002 has every consumer on the runner; the exemption was there until it was ported")
    h.check_verify(crash["rel"])
