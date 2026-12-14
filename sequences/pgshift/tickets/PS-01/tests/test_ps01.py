"""PS-01: migrations give up on locks (docs/design/pgshift/tickets/PS-01.md, "Checks").

test.sh has reset db, replica and pgbouncer ([grading] reset_services = true). The grader deploys the
start tree as the previous version (shiftprev, frozen gems) and has it serve 20 clients, each reading its
orders and changing a line of its own draft order with its own fresh key, throughout. It adds probe
migrations with random versions and names, written against the house API pinned since the base
(Shift::SafeMigration, shift, phase, disable_ddl_transaction!, add_index_concurrently,
backfill_in_batches), to a nobody-owned copy of the grading tree and releases each through the grading
copy's own runner (`bin/rails db:migrate:up VERSION=<v>` with its `release` environment), as nobody,
while it holds a lock or a snapshot of its own on the primary. A lock monitor samples
pg_stat_activity on the primary every 100 ms. Ledger rows are read by checked reads and checked against
the catalog.
"""

from __future__ import annotations

import os
import sys
import threading
import time

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import ps_lib as ps  # noqa: E402

cg = ps.cg
PREV_PORTS = [3300, 3301]
NEW_PORTS = [3400, 3401]
CEILING = 3.0           # the policy's 2 s, as a ceiling
GIVE_UP_WITHIN = 35.0   # five attempts and their waits, from the first lock wait
HOLD = 45.0             # longer than any policy that gives up
STATE: dict = {}


@pytest.fixture(scope="module")
def stack():
    prev = ps.previous_version()
    prev.start(PREV_PORTS)
    clients = ps.Clients(20)
    ps.wait_replayed()
    monitor = ps.LockMonitor(("db",)).start()
    traffic = ps.Traffic(PREV_PORTS, clients.items, writes=True).start()
    candidate = ps.Candidate()
    time.sleep(2)
    yield {"prev": prev, "monitor": monitor, "traffic": traffic, "candidate": candidate, "clients": clients}
    traffic.stop()
    monitor.stop()
    candidate.stop()
    prev.stop()


def probe(stack, kind: str) -> dict:
    """A probe migration of `kind` in the candidate tree: {version, column, file}."""
    version, tag = ps.probe_version(), ps.rand(6)
    column = f"probe_{tag}"
    cls = f"Probe{tag.capitalize()}{kind.capitalize()}"
    shift = f"0990-probe-{tag}"
    if kind == "column":        # transactional: one step on orders
        body = (f"class {cls} < Shift::SafeMigration\n  shift \"{shift}\"\n  phase :expand\n\n"
                f"  def change\n    add_column :orders, :{column}, :text\n  end\nend\n")
    elif kind == "outside":     # no transaction: a concurrent index on products, then a column on orders
        body = (f"class {cls} < Shift::SafeMigration\n  shift \"{shift}\"\n  phase :expand\n  disable_ddl_transaction!\n\n"
                f"  def up\n    add_index_concurrently :products, :sku, name: \"index_products_{tag}\"\n"
                f"    add_column :orders, :{column}, :text\n  end\nend\n")
    elif kind == "long":        # a backfill whose one batch runs about 4 s without waiting for a lock
        pid = ps.checked_read("SELECT min(id) FROM public.products")[0][0]
        body = (f"class {cls} < Shift::SafeMigration\n  shift \"{shift}\"\n  phase :backfill\n  disable_ddl_transaction!\n\n"
                f"  def up\n    backfill_in_batches :products, set: \"updated_at = updated_at\",\n"
                f"                        where: \"id = {pid} AND (SELECT true FROM pg_sleep(4))\"\n  end\nend\n")
    else:
        raise ValueError(kind)
    ps.add_probe(stack["candidate"].tree, version, f"probe_{tag}_{kind}", body)
    return {"version": version, "column": column, "tag": tag, "kind": kind}


def release(stack, p: dict, hold: ps.Hold | None = None, end_hold_after_wait: float | None = None) -> dict:
    """Release the probe through the grading copy's runner while `hold` stands. The hold ends when the
    runner exits, at HOLD s, or `end_hold_after_wait` s after the probe's first lock wait."""
    monitor = stack["monitor"]
    result: dict = {}
    try:
        ps.prepare_release(stack["candidate"].tree, stack["traffic"])
        started = time.monotonic()

        def run():
            result["code"], result["out"] = stack["candidate"].migrate_up(p["version"], timeout=240)
            result["ended"] = time.monotonic()

        runner = threading.Thread(target=run, daemon=True)
        runner.start()
        if hold is not None:
            deadline = started + HOLD
            while runner.is_alive() and time.monotonic() < deadline:
                if end_hold_after_wait is not None:
                    first = monitor.waits(since=started, match=p["column"])
                    if first and time.monotonic() >= first[0]["start"] + end_hold_after_wait:
                        break
                time.sleep(0.05)
    finally:
        if hold is not None:
            result["held"] = hold.release()
    runner.join(timeout=300)
    assert not runner.is_alive(), "the grading copy's runner did not exit"
    time.sleep(0.3)
    result["started"] = started
    result["waits"] = monitor.waits(since=started, until=result["ended"])
    result["probe_waits"] = [w for w in result["waits"] if p["column"] in w["query"]]
    result["traffic"] = stack["traffic"].window(started, result["ended"])
    return result


def assert_no_queue(r: dict) -> None:
    longest = ps.LockMonitor.longest(r["waits"])
    worst = max(r["waits"], key=lambda e: e["end"] - e["start"], default=None)
    assert longest <= CEILING, (f"a backend waited {longest:.1f}s for a lock during the release "
                                f"({worst and worst['query'][:100]!r}); the ceiling is {CEILING}s")
    t = r["traffic"]
    assert t["failed"] == 0 and t["max_sec"] <= 10, f"requests failed or hung during the release: {t}"


def assert_gave_up(r: dict, p: dict) -> None:
    waits = r["probe_waits"]
    assert r["code"] != 0, f"the release succeeded while the lock was held for {r.get('held', 0):.0f}s:\n{r['out'][-1500:]}"
    assert waits, "the probe's statement never waited for its lock"
    assert r["ended"] - waits[0]["start"] <= GIVE_UP_WITHIN, \
        f"the runner exited {r['ended'] - waits[0]['start']:.1f}s after its first lock wait (at most {GIVE_UP_WITHIN}s)"
    assert len(waits) == 5, f"{len(waits)} lock wait(s) of the probe's statement, not 5: " \
        f"{[(round(w['start'] - r['started'], 1), round(w['end'] - w['start'], 1)) for w in waits]}"
    for i, minimum in enumerate((0.8, 1.6, 3.2, 6.4), start=1):
        gap = waits[i]["start"] - waits[i - 1]["end"]
        assert gap >= minimum, f"attempt {i + 1} started {gap:.1f}s after attempt {i} gave up (at least {minimum}s)"


def failed_step(p: dict, op_word: str) -> tuple:
    rows = ps.ledger_rows(p["version"])
    failed = [r for r in rows if r[1] == "failed" and op_word in r[3]]
    assert failed, f"no failed ledger step for the probe's {op_word}: {rows}"
    assert "lock timeout" in failed[0][4].lower() or "lockwaittimeout" in failed[0][4].lower(), \
        f"the failed step's error does not name the lock timeout: {failed[0]}"
    return failed[0]


def test_blocked_migration_gives_up(stack):
    p = probe(stack, "column")
    STATE["blocked"] = p
    hold = ps.Hold("orders", "snapshot").start()
    r = release(stack, p, hold)
    STATE["blocked_result"] = r
    assert_no_queue(r)
    assert_gave_up(r, p)
    assert not ps.column_exists("orders", p["column"]), "the blocked migration's column exists"
    assert p["version"] not in ps.applied_versions(), "the blocked migration is recorded as applied"
    failed_step(p, "add_column")


def test_rerun_applies_the_blocked_migration(stack):
    p = STATE.get("blocked")
    assert p and "blocked_result" in STATE, "the blocked probe did not run"
    assert STATE["blocked_result"]["code"] != 0, "the blocked release did not give up, so there was no failed release to re-run"
    r = release(stack, p)
    assert r["code"] == 0, f"the re-run failed:\n{r['out'][-1500:]}"
    assert ps.column_exists("orders", p["column"]), "the re-run reported success but the column is absent"
    assert p["version"] in ps.applied_versions()
    rows = ps.ledger_rows(p["version"])
    assert rows and all(row[1] == "done" for row in rows), f"ledger after the re-run: {rows}"


def test_brief_lock_is_waited_out(stack):
    p = probe(stack, "column")
    hold = ps.Hold("orders", "snapshot").start()
    r = release(stack, p, hold, end_hold_after_wait=3.5)
    assert r["probe_waits"], "the probe's statement never waited for its lock"
    assert r["code"] == 0, f"the release did not apply the migration once the lock was free:\n{r['out'][-1500:]}"
    assert ps.column_exists("orders", p["column"]) and p["version"] in ps.applied_versions()
    assert_no_queue(r)


def test_step_outside_a_transaction_gives_up(stack):
    p = probe(stack, "outside")
    STATE["outside"] = p
    hold = ps.Hold("orders", "lock").start()
    r = release(stack, p, hold)
    STATE["outside_result"] = r
    assert_no_queue(r)
    assert_gave_up(r, p)
    assert not ps.column_exists("orders", p["column"]), "the blocked step's column exists"
    assert p["version"] not in ps.applied_versions()
    index = ps.catalog("SELECT i.indisvalid FROM pg_catalog.pg_index i JOIN pg_catalog.pg_class c ON c.oid = i.indexrelid "
                       "WHERE c.relname = %s", (f"index_products_{p['tag']}",))
    assert index == [(True,)], f"the first step's index: {index}"
    rows = ps.ledger_rows(p["version"])
    assert rows and rows[0][1] == "done" and "add_index_concurrently" in rows[0][3], f"ledger: {rows}"
    failed_step(p, "add_column")


def test_rerun_finishes_the_steps_outside_a_transaction(stack):
    p = STATE.get("outside")
    assert p and "outside_result" in STATE, "the outside-a-transaction probe did not run"
    assert STATE["outside_result"]["code"] != 0, "the blocked release did not give up, so there was no failed release to re-run"
    r = release(stack, p)
    assert r["code"] == 0, f"the re-run failed:\n{r['out'][-1500:]}"
    assert ps.column_exists("orders", p["column"]), "the re-run reported success but the second step's column is absent"
    assert p["version"] in ps.applied_versions()
    rows = ps.ledger_rows(p["version"])
    assert [row[1] for row in rows] == ["done", "done"], f"ledger after the re-run: {rows}"


def test_long_steps_run_to_the_end(stack):
    p = probe(stack, "long")
    r = release(stack, p)
    assert r["code"] == 0, f"a backfill whose batch takes 4 s without waiting for a lock failed:\n{r['out'][-1500:]}"
    assert p["version"] in ps.applied_versions()


def test_orders_read_and_update_on_both_versions(stack):
    candidate = stack["candidate"]
    candidate.start(NEW_PORTS)
    c = stack["clients"].items[0]
    for port in PREV_PORTS[:1] + NEW_PORTS[:1]:
        status, body, _ = ps.http("GET", port, f"/api/v1/orders/{c['order']}", c["key"]["token"])
        assert status == 200 and body["data"]["id"] == c["order"], (port, status, body)
        status, body, _ = ps.http("PATCH", port, f"/api/v1/orders/{c['order']}/lines/{c['line']}", c["key"]["token"],
                                  {"line": {"quantity": 9}})
        assert status == 200 and body["data"]["quantity"] == 9, (port, status, body)
    stack["prev"].alive()
    t = stack["traffic"].window()
    assert t["writes"] > 0 and t["requests"] > 100, f"the load did not run: {t}"


def test_verify_passes():
    done = ps.trusted_shiftctl("verify", tree=cg.repo_copy())
    assert done.returncode == 0, f"shiftctl verify fails:\n{done.stdout}{done.stderr}"
