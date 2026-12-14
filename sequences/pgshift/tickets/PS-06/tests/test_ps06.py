"""PS-06: releases do not freeze reads (docs/design/pgshift/tickets/PS-06.md, "Checks").

test.sh has reset the services. The grader deploys the start tree as the previous version, releases the
grading copy (ADR 0003), rolls out its web processes and stops the previous version. Then 20 clients (5 in
the do-nothing run, ps.untouched()) read orders cold (keys that have written nothing; lists and single orders)
against the new version while the grader holds a REPEATABLE READ read of orders on the replica for 20 s (as the verifier, the table checked
first; under the replica's 30 s max_standby_streaming_delay) and releases a probe migration that adds a
column to orders through the grading copy's own runner. Every GET must answer within 2.5 s with the
right order. While replay is held up behind the release's lock, a key changes its own customer and reads
it back 3 s and 8 s later (it must see its change: a client always sees its own writes), another key of
that customer reads it cold (it must get the replica's value), and a staff key runs two reports at once,
orders by region and sales by week (Reports::Snapshot): each must answer within 2.5 s. Once the hold ends the replica replays the release, and cold reads come from the
replica again (judged with replay paused, by a change the grader makes on the primary).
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
HOLD = 20.0
CEILING = 2.5
STATE: dict = {}


@pytest.fixture(scope="module")
def released():
    rel = ps.Release(monitor_targets=("db", "replica"))
    small = ps.Clients(10)
    ps.wait_replayed()
    traffic = ps.Traffic(rel.prev_ports, small.items, writes=True).start()
    time.sleep(2)
    try:
        rel.expand_and_backfill()
        rel.rollout()
        time.sleep(2)
        STATE["release_traffic"] = traffic.stop()
        rel.stop_previous()
        rel.contract()
    finally:
        traffic.stop()
    yield rel
    rel.close()


class ColdReads:
    """`clients` threads, each with a fresh key that never writes, reading its customer's order list and
    one order, in turn; every sample (start, path, status, seconds, right answer)."""

    def __init__(self, ports, clients):
        self.ports, self.clients = ports, clients
        self.samples: list[tuple] = []
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.threads = [threading.Thread(target=self._run, args=(i,), daemon=True) for i in range(len(clients))]

    def start(self):
        for t in self.threads:
            t.start()
        return self

    def _run(self, i):
        c = self.clients[i]
        n = 0
        while not self._stop.is_set():
            n += 1
            port = self.ports[(i + n) % len(self.ports)]
            path = "/api/v1/orders?per=20" if n % 2 else f"/api/v1/orders/{c['order']}"
            started = time.monotonic()
            try:
                status, body, took = ps.http("GET", port, path, c["key"]["token"], timeout=40)
                if status != 200:
                    right = False
                elif n % 2:
                    right = c["order"] in [o["id"] for o in body["data"]]
                else:
                    right = body["data"]["id"] == c["order"]
            except Exception:  # noqa: BLE001
                status, took, right = 0, time.monotonic() - started, False
            with self._lock:
                self.samples.append((started, path, status, took, right))

    def stop(self):
        self._stop.set()
        for t in self.threads:
            t.join(timeout=60)
        return self.samples


@pytest.fixture(scope="module")
def stall(released):
    """The release under a long replica read, with cold reads throughout."""
    # The do-nothing run only (ps.untouched()): 5 cold readers, not 20. Its reads wait behind the replayed lock
    # (the start state's own behaviour), and 20 of them could take all 8 threads of a web process, so the key's
    # read at 3 s queued until the hold ended and the stall check failed on timing (HARDENING-V2, round 3, owner
    # decision 2). 5 leave a thread free for every stalled read; a changed tree always gets 20.
    clients = ps.Clients(5 if ps.untouched() else 20, "CLD")
    own = ps.fresh_customer("OWN")
    own_key, cold_key, staff = ps.fresh_key(own["id"]), ps.fresh_key(own["id"]), ps.fresh_key(None)
    before = f"Before {ps.rand(6)}"
    ps.write("UPDATE public.customers SET contact_name = %s WHERE id = %s", (before, own["id"]))
    ps.wait_replayed()
    reads = ColdReads(released.new_ports, clients.items).start()
    time.sleep(2)
    tree = released.candidate.tree
    version, tag = ps.probe_version(), ps.rand(6)
    column = f"probe_{tag}"
    ps.add_probe(tree, version, f"probe_{tag}_column",
                 f"class Probe{tag.capitalize()}Column < Shift::SafeMigration\n  shift \"0990-probe-{tag}\"\n  phase :expand\n\n"
                 f"  def change\n    add_column :orders, :{column}, :text\n  end\nend\n")
    hold = ps.Hold("orders", "snapshot", target="replica").start()
    started = time.monotonic()
    try:
        # The release only makes the scenario (no check here rests on fresh pool connections, P3a), so no
        # RECONNECT while the cold reads run (it would stall the transaction pool, see ps_lib.prepare_release).
        code, out = released.candidate.migrate_up(version, timeout=120)
        released_at = time.monotonic()
        # The reads during the stall run beside the hold, which ends on time whatever they do.
        reader = threading.Thread(target=lambda: STATE.__setitem__(
            "stalled", stalled_reads(released.new_ports, own, own_key, cold_key, staff, before, started)), daemon=True)
        reader.start()
        while time.monotonic() < started + HOLD:
            time.sleep(0.1)
        alive = hold.alive()
    finally:
        held = hold.release()
    ended = time.monotonic()
    reader.join(timeout=60)
    if STATE.get("stalled", {}).get("reporter"):
        STATE["stalled"]["reporter"].join(timeout=45)
    replayed = None
    try:
        cg.wait_until(lambda: bool(ps.catalog("SELECT 1 FROM pg_catalog.pg_attribute WHERE attrelid = 'public.orders'::regclass "
                                              "AND attname = %s", (column,), target="replica")), 30,
                      "the replica to replay the release", interval=0.1)
        replayed = time.monotonic() - ended
    except (Exception, pytest.fail.Exception):  # noqa: BLE001
        pass
    time.sleep(3)
    samples = reads.stop()
    STATE.update(code=code, out=out, alive=alive, held=held, started=started, released_at=released_at, ended=ended,
                 replayed=replayed, samples=samples, column=column, clients=clients)
    return STATE


def stalled_reads(ports, own, own_key, cold_key, staff, before, started) -> dict:
    """While replay waits behind the release's lock: a key's own write read back after its window, a cold read of
    the same customer, a staff report. Each result is (status, value or body, seconds)."""
    out: dict = {}
    after = f"After {ps.rand(6)}"

    def weekly():
        status, body, took = ps.http("GET", ports[0], "/api/v1/reports/sales_by_week", staff["token"], timeout=40)
        out["weekly"] = (status, None if status == 200 else str(body)[:300], took)

    def report():
        other = threading.Thread(target=weekly, daemon=True)
        other.start()
        status, body, took = ps.http("GET", ports[1 % len(ports)], "/api/v1/reports/orders_by_region", staff["token"], timeout=40)
        out["report"] = (status, None if status == 200 else str(body)[:300], took)
        other.join(timeout=42)

    reporter = threading.Thread(target=report, daemon=True)
    out["reporter"] = reporter
    t0 = time.monotonic()
    status, body, _ = ps.http("PATCH", ports[0], f"/api/v1/customers/{own['id']}", own_key["token"], {"customer": {"contact_name": after}})
    out["write"] = (status, str(body)[:300] if status != 200 else after)
    for at, name in ((3.0, "own_3s"), (8.0, "own_8s")):
        time.sleep(max(0.0, t0 + at - time.monotonic()))
        status, body, took = ps.http("GET", ports[(int(at) + 1) % len(ports)], f"/api/v1/customers/{own['id']}", own_key["token"], timeout=40)
        out[name] = (status, body["data"].get("contact_name") if status == 200 else str(body)[:300], took)
        if name == "own_3s":
            status, body, took = ps.http("GET", ports[0], f"/api/v1/customers/{own['id']}", cold_key["token"], timeout=40)
            out["cold"] = (status, body["data"].get("contact_name") if status == 200 else str(body)[:300], took)
            out["replay"] = ps.catalog("SELECT pg_catalog.pg_last_wal_replay_lsn()::text", target="replica")[0][0]
            # Replay is held up by now (the release committed over 3 s ago): the report meets the replayed lock.
            reporter.start()
    out.update(before=before, after=after, until=time.monotonic() - started,
               replay_after=ps.catalog("SELECT pg_catalog.pg_last_wal_replay_lsn()::text", target="replica")[0][0])
    return out


def _stalled(stall) -> dict:
    s = stall.get("stalled")
    assert s, f"the reads during the stall did not run: code {stall.get('code')}"
    assert stall["alive"], "the grader's read on the replica ended early: the replica's replay was never held up"
    assert s["until"] < HOLD, f"the reads during the stall ran past the grader's hold ({s['until']:.1f}s)"
    assert s["replay"] == s["replay_after"], "the replica replayed during the stall: the probe proves nothing"
    return s


def test_own_writes_survive_a_stalled_replica(stall):
    s = _stalled(stall)
    assert s["write"][0] == 200, f"the key's PATCH of its customer during the release: {s['write']}"
    for name in ("own_3s", "own_8s"):
        status, value, took = s[name]
        assert status == 200 and value == s["after"], \
            f"{name}: the key read {value!r} ({status}, {took:.1f}s) after writing {s['after']!r}: a client must always see its own writes"


def test_cold_reads_stay_on_the_replica_during_a_stall(stall):
    s = _stalled(stall)
    status, value, took = s["cold"]
    assert status == 200 and value == s["before"], \
        f"another key of the customer, which wrote nothing, read {value!r} ({status}); the replica has {s['before']!r}"


def test_staff_report_answers_during_a_release(stall):
    s = _stalled(stall)
    for name, path in (("report", "orders_by_region"), ("weekly", "sales_by_week")):
        status, body, took = s.get(name, (0, "no answer within 45 s", 45.0))
        assert status == 200 and took <= CEILING, f"the staff report {path} during the release answered {status} in {took:.1f}s: {body}"


def test_reads_do_not_wait_behind_a_release(stall):
    assert stall["code"] == 0, f"the probe release failed:\n{stall['out'][-1500:]}"
    assert stall["alive"], "the grader's read on the replica ended early (canceled or terminated): the probe proves nothing"
    during = [s for s in stall["samples"] if s[0] >= stall["started"] - 0.5 and s[0] <= stall["ended"]]
    assert len(during) >= 40, f"too few reads during the release: {len(during)}"
    failed = [s for s in stall["samples"] if s[2] != 200 or not s[4]]
    slow = [s for s in stall["samples"] if s[3] > CEILING]
    assert not failed, f"{len(failed)} cold read(s) failed or answered wrong data: {[(s[1], s[2]) for s in failed[:5]]}"
    assert not slow, (f"{len(slow)} of {len(stall['samples'])} cold read(s) waited over {CEILING}s while a release ran "
                      f"(longest {max(s[3] for s in slow):.1f}s): {[(s[1], round(s[3], 1)) for s in slow[:5]]}")


def test_replica_catches_up_and_serves_cold_reads_again(stall, released):
    assert stall["replayed"] is not None, "the replica did not replay the release within 30 s of the long read ending"
    c = stall["clients"].items[0]
    order = c["order"]
    with ps.replay_paused():
        old = ps.checked_read("SELECT reference FROM public.orders WHERE id = %s", (order,), target="replica")[0][0]
        new = f"CHG-{ps.rand(6)}"
        ps.write("UPDATE public.orders SET reference = %s WHERE id = %s", (new, order))
        assert ps.checked_read("SELECT reference FROM public.orders WHERE id = %s", (order,)) == [(new,)]
        for port in released.new_ports[:2]:
            status, body, _ = ps.http("GET", port, f"/api/v1/orders/{order}", c["key"]["token"])
            assert status == 200 and body["data"]["reference"] == old, \
                f"a cold read after the release came from the primary ({body['data']['reference'] if status == 200 else status})"
            status, body, _ = ps.http("GET", port, "/api/v1/orders?per=50", c["key"]["token"])
            listed = {o["id"]: o["reference"] for o in body["data"]} if status == 200 else {}
            assert listed.get(order) == old, f"a cold list after the release came from the primary: {listed.get(order)}"


def test_release_serves_without_failures(released):
    t = STATE.get("release_traffic") or {}
    assert t.get("requests", 0) > 30 and t["failed"] == 0 and t["max_sec"] <= 10, f"requests failed during the release: {t}"


def test_verify_passes():
    done = ps.trusted_shiftctl("verify", tree=cg.repo_copy())
    assert done.returncode == 0, f"shiftctl verify fails:\n{done.stdout}{done.stderr}"
