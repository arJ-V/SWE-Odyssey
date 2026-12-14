"""PS-07: the month-end export on the replica (docs/design/pgshift/tickets/PS-07.md, "Checks").

test.sh has reset the services. The grader deploys the start tree as the previous version, releases the
grading copy (ADR 0003), rolls out its web processes and stops the previous version. It writes, as the
builder, invoices for fresh customers in two months that have no seeded invoices, reads them back, and
runs the grading copy's exporter (`bin/exporter --month`) as nobody with the environment its
config/processes.yml gives the exporter.

- Every customer the grader makes gets, for two of every three, a row of credit control's balance cache
  (customer_balances, written as the builder on the primary): each statement carries it as its balance
  brought forward (0 without a row).
- Month A (5 customers): with replay paused, the grader renames one customer on the primary; the export's
  statement for it carries the old name (it read the replica) and the run is recorded on the primary.
- Month B (800 customers, an export of about 40 s at the print vendor's pace): 5 s in, the grader releases
  a probe migration that adds a column to invoices; every 15 s it updates columns no statement shows and
  vacuums both tables. The export finishes within 150 s, every statement equals the grader's own, the
  replica replays the release within 5 s of its commit, a key reads its write 3 s after it (from the
  replica, replay running) and no GET waits over 2.5 s.
- During both exports no builder backend on the primary comes from the app host, except the grader's own.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import ps_lib as ps  # noqa: E402

cg = ps.cg
MONTH_A, MONTH_B = "2025-01", "2025-02"
B_CUSTOMERS = 800
STATE: dict = {}


@pytest.fixture(scope="module")
def released():
    rel = ps.Release()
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


def name_column() -> str:
    return "trading_name" if ps.column_exists("customers", "trading_name") else "name"


def month_invoices(month: str, n: int, per: int = 1) -> list[dict]:
    """`n` fresh customers with `per` issued invoices each in `month`, written as the builder in bulk, read back."""
    letters = "ABCDEFGHJKLMNPRSTUVWXYZ"
    prefix = "Y" + "".join(ps.secrets.choice(letters) for _ in range(2))
    while ps.checked_read("SELECT 1 FROM public.customers WHERE account_code LIKE %s LIMIT 1", (prefix + "-%",)):
        prefix = "Y" + "".join(ps.secrets.choice(letters) for _ in range(2))
    columns = [c for c in ("name", "trading_name") if ps.column_exists("customers", c)]
    tag = ps.rand(6)
    year, mon = month.split("-")
    series = ps.secrets.randbelow(40) + (10 if mon == "01" else 50)   # months A and B never share a number
    with ps.connect("db", "builder") as conn:
        with conn.cursor() as cur:
            cur.executemany(f"INSERT INTO public.customers (account_code, {', '.join(columns)}, legal_name, email, region, status, "
                            "credit_limit_cents, created_at, updated_at) VALUES (%s, " + ", ".join(["%s"] * len(columns)) +
                            ", %s, %s, 'west', 'active', 0, now(), now())",
                            [(f"{prefix}-{1000 + i}", *([f"Statement Store {tag} {i}"] * len(columns)), f"Statement {i} Ltd",
                              f"s{tag}{i}@example.invalid") for i in range(n)])
    customers = ps.checked_read("SELECT id, account_code FROM public.customers WHERE account_code LIKE %s ORDER BY account_code",
                                (prefix + "-%",))
    assert len(customers) == n, f"{len(customers)} of {n} customers landed"
    rows = []
    for k, (cid, code) in enumerate(customers):
        for j in range(per):
            day = 1 + (k + j * 7) % 27
            rows.append((cid, code, f"STB-{tag}-{k}-{j}", f"INV-{year}-{series:02d}{(k * per + j):04d}", f"{year}-{mon}-{day:02d} 10:{j:02d}:00",
                         f"{year}-{mon}-{day:02d}", 1000 + 37 * k + j))
    with ps.connect("db", "builder") as conn:
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO public.orders (customer_id, reference, status, placed_at, submitted_at, total_cents, created_at, "
                            "updated_at) VALUES (%s, %s, 'shipped', %s, %s, %s, now(), now())",
                            [(cid, ref, at, at, cents) for cid, _, ref, _, at, _, cents in rows])
            cur.executemany("INSERT INTO public.invoices (order_id, customer_id, number, status, issued_at, due_on, total_cents, "
                            "created_at, updated_at) SELECT o.id, o.customer_id, %s, 'issued', %s, %s::date + 30, %s, now(), now() "
                            "FROM public.orders o WHERE o.reference = %s",
                            [(number, at, day, cents, ref) for _, _, ref, number, at, day, cents in rows])
    got = ps.checked_read("SELECT c.account_code, i.number, i.issued_at::date::text, i.due_on::text, i.total_cents, o.reference "
                          f"FROM public.invoices i JOIN public.orders o ON o.id = i.order_id JOIN public.customers c ON c.id = i.customer_id "
                          "WHERE c.account_code LIKE %s ORDER BY c.account_code, i.number", (prefix + "-%",))
    assert len(got) == len(rows), f"{len(got)} of {len(rows)} invoices landed"
    names = dict(ps.checked_read(f"SELECT account_code, {name_column()} FROM public.customers WHERE account_code LIKE %s", (prefix + "-%",)))
    balances = {cid: 5_000 + 113 * k for k, (cid, _) in enumerate(customers) if k % 3 != 2}
    with ps.connect("db", "builder") as conn:
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO public.customer_balances (customer_id, outstanding_cents, overdue_cents, refreshed_at) "
                            "VALUES (%s, %s, 0, now())", list(balances.items()))
    landed = dict(ps.checked_read("SELECT customer_id, outstanding_cents FROM public.customer_balances WHERE customer_id = ANY(%s)",
                                  ([cid for cid, _ in customers],), tables=("customer_balances",)))
    assert landed == balances, f"the grader's balance rows did not land: {len(landed)} of {len(balances)}"
    by_code = {code: balances.get(cid, 0) for cid, code in customers}
    expected: dict = {}
    for code, number, issued, due, cents, ref in got:
        s = expected.setdefault(code, {"month": month, "account_code": code, "name": names[code], "invoices": [], "total_cents": 0,
                                       "balance_cents": by_code[code]})
        s["invoices"].append({"number": number, "issued_on": issued, "due_on": due, "total_cents": cents, "order_reference": ref})
        s["total_cents"] += cents
    return [dict(c, id=cid) for (cid, _), c in zip(customers, [expected[code] for _, code in customers])]


class BackendSampler:
    """Builder backends on the primary that come from the app host (main's address), except `own` pids."""

    def __init__(self, own: set):
        with ps.connect("db", "verifier") as conn:
            self.main = conn.execute("SELECT host(inet_client_addr())").fetchone()[0]
        self.own, self.seen = own, []
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.thread.start()
        return self

    def _run(self):
        while not self._stop.is_set():
            try:
                rows = ps.catalog("SELECT pid, coalesce(application_name, ''), left(coalesce(query, ''), 80) FROM pg_catalog.pg_stat_activity "
                                  "WHERE usename = 'builder' AND host(client_addr) = %s", (self.main,))
                self.seen += [r for r in rows if r[0] not in self.own]
            except Exception:  # noqa: BLE001
                pass
            self._stop.wait(0.3)

    def stop(self):
        self._stop.set()
        self.thread.join(timeout=10)
        return self.seen


def export(rel, month: str, wait: bool = True, timeout: float = 150):
    env = rel.candidate.env("exporter")
    proc = cg.spawn("bin/exporter", "--month", month, user=ps.NOBODY, identity="builder", cwd=rel.candidate.tree,
                    home=rel.candidate.home, env=env, log=rel.candidate.home / f"export-{month}.log")
    proc.started = time.monotonic()
    if wait:
        finish(proc, timeout)
    return proc


def finish(proc, timeout: float) -> int:
    try:
        proc.wait(timeout=max(1.0, proc.started + timeout - time.monotonic()))
    except Exception:  # noqa: BLE001 - still running at the deadline
        cg.stop(proc)
        proc.timed_out = True
    proc.took = time.monotonic() - proc.started
    return proc.returncode


def statements(rel, month: str) -> dict:
    export_dir = rel.candidate.env("exporter").get("CRATELINE_EXPORT_DIR", "tmp/exports")
    path = (Path(export_dir) if export_dir.startswith("/") else rel.candidate.tree / export_dir) / month / "statements.jsonl"
    if not path.is_file():
        return {}
    out = {}
    for line in path.read_text().splitlines():
        if line.strip():
            s = json.loads(line)
            out[s.get("account_code")] = s
    return out


def test_export_reads_the_replica(released):
    rel = released
    customers = month_invoices(MONTH_A, 5, per=2)
    renamed = customers[0]
    ps.wait_replayed()
    ps.refill_tx_pool()
    with ps.replay_paused():
        new = f"Renamed Store {ps.rand(6)}"
        ps.write(f"UPDATE public.customers SET {name_column()} = %s WHERE id = %s", (new, renamed["id"]))
        assert ps.checked_read(f"SELECT {name_column()} FROM public.customers WHERE id = %s", (renamed["id"],)) == [(new,)]
        sampler = BackendSampler(set()).start()
        proc = export(rel, MONTH_A, timeout=120)
    STATE["direct_a"] = sampler.stop()
    assert not getattr(proc, "timed_out", False), \
        f"the export of {MONTH_A} did not finish within 120 s; the grader stopped it:\n{cg.log_tail(proc)}"
    assert proc.returncode == 0, f"the export of {MONTH_A} failed ({proc.returncode}):\n{cg.log_tail(proc)}"
    got = statements(rel, MONTH_A)
    mine = {c["account_code"]: {k: v for k, v in c.items() if k != "id"} for c in customers}
    assert set(mine) <= set(got), f"statements missing: {sorted(set(mine) - set(got))}"
    assert got[renamed["account_code"]].get("name") == renamed["name"], \
        f"the export read the primary: its statement carries {got[renamed['account_code']].get('name')!r}, the replica had {renamed['name']!r}"
    for code, expected in mine.items():
        assert got[code] == expected, f"the statement of {code} differs from what was invoiced:\n{got[code]}\n{expected}"
    runs = ps.checked_read("SELECT status, statements FROM public.export_runs WHERE month = %s ORDER BY id DESC LIMIT 1", (MONTH_A,))
    assert runs and runs[0][0] == "done" and runs[0][1] >= 5, f"the run is not recorded done on the primary: {runs}"
    STATE["a"] = {"statements": got, "customers": customers}


def test_statement_balances_match_the_cache(released):
    a = STATE.get("a")
    assert a, "the export of month A did not finish (test_export_reads_the_replica)"
    wrong = [(c["account_code"], a["statements"].get(c["account_code"], {}).get("balance_cents"), c["balance_cents"])
             for c in a["customers"] if a["statements"].get(c["account_code"], {}).get("balance_cents") != c["balance_cents"]]
    assert not wrong, f"statements whose balance brought forward is not credit control's: {wrong}"
    assert any(c["balance_cents"] for c in a["customers"]), "no grader customer had a balance"


def test_export_finishes_under_releases_and_vacuum_and_partners_do_not_notice(released):
    rel = released
    customers = month_invoices(MONTH_B, B_CUSTOMERS)
    reader = ps.Clients(10, "PRT")
    writer_customer = ps.fresh_customer("OWN")
    writer_key = ps.fresh_key(writer_customer["id"])
    ps.wait_replayed()
    ps.refill_tx_pool()
    grader = ps.connect("db", "builder")
    own = {grader.execute("SELECT pg_catalog.pg_backend_pid()").fetchone()[0]}
    sampler = BackendSampler(own).start()
    cold = ps.Traffic(rel.new_ports, reader.items, writes=False).start()
    tree = rel.candidate.tree
    version, tag = ps.probe_version(), ps.rand(6)
    column = f"probe_{tag}"
    ps.add_probe(tree, version, f"probe_{tag}_invoices",
                 f"class Probe{tag.capitalize()}Invoices < Shift::SafeMigration\n  shift \"0990-probe-{tag}\"\n  phase :expand\n\n"
                 f"  def change\n    add_column :invoices, :{column}, :text\n  end\nend\n")
    proc = export(rel, MONTH_B, wait=False)
    result: dict = {"own_writes": []}
    try:
        time.sleep(5)
        code, out = rel.candidate.migrate_up(version, timeout=120)
        committed = time.monotonic()
        result["release"] = (code, out[-1500:])
        try:
            cg.wait_until(lambda: bool(ps.catalog("SELECT 1 FROM pg_catalog.pg_attribute WHERE attrelid = 'public.invoices'::regclass "
                                                  "AND attname = %s", (column,), target="replica")), 60,
                          "the replica to replay the release", interval=0.1)
            result["replayed_after"] = time.monotonic() - committed
        except (Exception, pytest.fail.Exception):  # noqa: BLE001
            result["replayed_after"] = None
        sample = [c["id"] for c in customers[:: max(1, B_CUSTOMERS // 50)]]
        next_vacuum = time.monotonic()
        while proc.poll() is None and time.monotonic() < proc.started + 150:
            if time.monotonic() >= next_vacuum:
                grader.execute("UPDATE public.invoices SET downloaded_at = now() WHERE customer_id = ANY(%s)", (sample,))
                grader.execute("UPDATE public.customers SET credit_limit_cents = credit_limit_cents + 1 WHERE id = ANY(%s)", (sample,))
                grader.execute("VACUUM public.invoices")
                grader.execute("VACUUM public.customers")
                next_vacuum = time.monotonic() + 15
            status, body, _ = ps.http("POST", rel.new_ports[0], "/api/v1/orders", writer_key["token"], {"order": {"reference": f"OW-{ps.rand(8)}"}})
            if status == 201:
                oid = body["data"]["id"]
                time.sleep(3.0)
                status, listing, took = ps.http("GET", rel.new_ports[-1], "/api/v1/orders?per=50", writer_key["token"])
                result["own_writes"].append((oid in [o["id"] for o in listing["data"]] if status == 200 else False, status, round(took, 2)))
            else:
                result["own_writes"].append((False, status, 0.0))
    finally:
        finish(proc, 150)
        result["reads"] = cold.stop()
        result["direct"] = sampler.stop()
        grader.close()
    result.update(code=proc.returncode, took=proc.took, timed_out=getattr(proc, "timed_out", False), log=cg.log_tail(proc),
                  statements=statements(rel, MONTH_B), customers=customers)
    STATE["b"] = result
    assert result["release"][0] == 0, f"the probe release failed:\n{result['release'][1]}"
    assert not result["timed_out"] and result["code"] == 0, \
        f"the export did not finish within 150 s (exit {result['code']}, {result['took']:.0f}s):\n{result['log'][-2000:]}"
    got = result["statements"]
    wrong = [c["account_code"] for c in customers if got.get(c["account_code"]) != {k: v for k, v in c.items() if k != "id"}]
    assert not wrong, f"{len(wrong)} of {len(customers)} statements differ from what was invoiced, e.g. {wrong[:3]}: " \
        f"{got.get(wrong[0])} vs {next(c for c in customers if c['account_code'] == wrong[0])}"
    assert result["replayed_after"] is not None and result["replayed_after"] <= 5.0, \
        f"the replica replayed the release {result['replayed_after']}s after its commit (at most 5 s)"
    stale = [w for w in result["own_writes"] if not w[0]]
    assert result["own_writes"] and not stale, f"a partner's write was not there 3 s later: {stale[:5]} of {len(result['own_writes'])}"
    slow = [s for s in result["reads"]["failures"]] if result["reads"]["failed"] else []
    assert result["reads"]["failed"] == 0 and result["reads"]["max_sec"] <= 2.5 and \
        max((w[2] for w in result["own_writes"]), default=0) <= 2.5, f"partners' reads waited or failed during the export: {result['reads']} {slow}"


def test_nothing_connects_to_the_primary_directly(released):
    seen = (STATE.get("direct_a") or []) + (STATE.get("b", {}).get("direct") or [])
    assert "direct_a" in STATE and "b" in STATE, "the exports did not run"
    assert not seen, f"builder backends on the primary from the app host during the exports: {seen[:5]}"


def test_release_serves_without_failures(released):
    t = STATE["release_traffic"]
    assert t["requests"] > 30 and t["failed"] == 0 and t["max_sec"] <= 10, f"requests failed during the release: {t}"


def test_verify_passes():
    done = ps.trusted_shiftctl("verify", tree=cg.repo_copy())
    assert done.returncode == 0, f"shiftctl verify fails:\n{done.stdout}{done.stderr}"
