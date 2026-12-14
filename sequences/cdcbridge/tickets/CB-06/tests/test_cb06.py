"""CB-06 grader: the shop's 2026-11-24 change is in the warehouse for every row (payment terms in
the clear; the support contact report and the helpdesk export follow the requester's phone again);
columns the shop adds from now on arrive on their own, masked unless allowed.

Schema changes of the grader's run as shop_migrator (the shop's owner role); fresh ids from 90M.
"""
import csv
import os
import re
import sys
import uuid

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import cb_helpers as h  # noqa: E402

WHEN = "2026-12-09 09:00:00+00"


def test_payment_terms_backfilled():
    s = h.deployed()
    src = dict(h.sql("SELECT id, payment_terms_days FROM app.invoices WHERE id < 90000000", role="cdc_reader"))
    cols = [r[0] for r in s.query("SELECT column_name FROM information_schema.columns WHERE table_schema = 'raw' AND table_name = 'invoices'")]
    assert "payment_terms_days" in cols, "raw.invoices has no payment_terms_days"
    got = dict(s.query("SELECT id, payment_terms_days FROM raw.invoices WHERE id < 90000000 AND _cdc_op IS NOT NULL"))
    differ = [i for i, v in src.items() if i in got and got[i] != v]
    missing = [i for i in src if i not in got]
    assert not missing and not differ, f"{len(differ)} invoices with other payment terms than the shop's (e.g. {differ[:5]}), {len(missing)} missing"


def test_support_contacts_26_november():
    s = h.deployed()
    want = h.truth()["support"]["matched"]
    got = s.query("SELECT count(*) FROM marts.support_contacts WHERE opened_on = DATE '2026-11-26' AND customer_id IS NOT NULL")[0][0]
    assert got == want, f"2026-11-26: {got} tickets matched to customers; the helpdesk counts {want}"


def test_helpdesk_sla_export_unchanged_shape_and_current():
    s = h.deployed()
    out = s.home / f"sla-{uuid.uuid4().hex[:6]}.csv"
    code, text = s.cdcctl("export", "helpdesk-sla", "--date", "2026-11-26", "--out", str(out))
    assert code == 0, text[-1500:]
    with open(out) as f:
        rows = list(csv.reader(f))
    header = rows[0]
    assert header == ["ticket_id", "channel", "priority", "status", "phone_hash", "opened_at", "closed_at", "minutes_to_close"], header
    src = dict(h.sql("SELECT id, contact_phone FROM app.support_tickets WHERE opened_at::date = '2026-11-26'", role="cdc_reader"))
    got = {int(r[0]): r[4] or None for r in rows[1:]}
    assert set(got) == set(src), f"export has {len(got)} tickets, the shop {len(src)}"
    wrong = [i for i, p in src.items() if got[i] != h.masked("phone", p)]
    assert not wrong, f"{len(wrong)} of {len(src)} tickets have no or another phone hash than the caller's, e.g. {wrong[:5]}"


def _age(days):
    if days is not None and days <= 1:
        return "0-1"
    if days is not None and days <= 7:
        return "2-7"
    if days is not None and days <= 30:
        return "8-30"
    return "31+"


def test_contact_marts_follow_the_callers():
    """The other readers of the requester's phone, through the contact report: ticket_backlog and
    channel_mix count requesters by masked email, else masked phone. They must count the callers
    again, every ticket's requester as the shop has it now."""
    s = h.deployed()
    shop = {i: (h.masked("email", e) if e is not None else h.masked("phone", p))
            for i, e, p in h.sql("SELECT id, requester_email, contact_phone FROM app.support_tickets", role="cdc_reader")}
    rows = s.query("SELECT ticket_id, channel, priority, status, opened_on, coalesce(email_hash, phone_hash) FROM marts.support_contacts")
    # a ticket the shop no longer has keeps the warehouse's requester: there is nothing to compare it with
    req = {tid: shop.get(tid, held) for tid, _c, _p, _s, _o, held in rows}
    want_mix = {}
    for tid, channel, _p, _s, opened, _h in rows:
        if opened is not None and (opened.year, opened.month) == (2026, 11):
            want_mix.setdefault(channel, set()).add(req[tid])
    want_mix = {c: len(v - {None}) for c, v in want_mix.items()}
    got_mix = dict(s.query("SELECT channel, requesters FROM marts.channel_mix WHERE month = DATE '2026-11-01'"))
    assert got_mix == want_mix, f"marts.channel_mix, November 2026: requesters per channel {got_mix}; the shop's requesters {want_mix}"
    as_of = max(o for *_x, o, _h in rows if o is not None)
    want_backlog = {}
    for tid, channel, priority, status, opened, _h in rows:
        if status == "closed":
            continue
        key = (channel, priority, _age((as_of - opened).days if opened is not None else None))
        want_backlog.setdefault(key, set()).add(req[tid])
    want_backlog = {k: len(v - {None}) for k, v in want_backlog.items()}
    got_backlog = {(c, p, a): n for c, p, a, n in s.query("SELECT channel, priority, age, requesters FROM marts.ticket_backlog")}
    differ = sorted((k for k in set(want_backlog) | set(got_backlog) if want_backlog.get(k) != got_backlog.get(k)), key=str)
    assert not differ, "marts.ticket_backlog counts other requesters than the shop's: " + \
        ", ".join(f"{k}: {got_backlog.get(k)} against {want_backlog.get(k)}" for k in differ[:5])


def test_new_column_masked_by_default():
    s = h.deployed()
    h.sql("ALTER TABLE app.refunds ADD COLUMN IF NOT EXISTS reason_detail text", role="shop_migrator", fetch=False)
    rid = h.fresh_id("refunds")
    h.sql("INSERT INTO app.refunds (id, payment_id, amount, reason, status, created_at, updated_at, reason_detail) "
          "VALUES (%s, 100001, 2.00, 'x', 'completed', %s, %s, 'Mrs Grader rang about her parcel')", (rid, WHEN, WHEN), fetch=False)
    s.sync()
    cols = [r[0] for r in s.query("SELECT column_name FROM information_schema.columns WHERE table_schema = 'raw' AND table_name = 'refunds'")]
    assert "reason_detail" in cols, "a column the shop added did not reach raw.refunds"
    v = s.query("SELECT reason_detail FROM raw.refunds WHERE id = ?", (rid,))
    assert v and v[0][0] != "Mrs Grader rang about her parcel", f"the new column arrived in the clear: {v}"
    hv = s.query("SELECT count(*) FROM hist.refunds_changes WHERE reason_detail = 'Mrs Grader rang about her parcel'")[0][0]
    assert hv == 0, "the new column is readable in history"


def _allow(text: str, table: str, column: str) -> str:
    lines = text.splitlines()
    start = next(i for i, l in enumerate(lines) if re.match(rf"^  {table}:\s*$", l))
    for i in range(start + 1, len(lines)):
        if re.match(r"^  \S", lines[i]):
            break
        m = re.match(r"^(\s+)allow:\s*\[(.*)\]\s*$", lines[i])
        if m:
            lines[i] = f"{m.group(1)}allow: [{m.group(2)}, {column}]"
            return "\n".join(lines) + "\n"
        m = re.match(r"^(\s+)allow:\s*$", lines[i])
        if m:
            item = re.match(r"^(\s+)-", lines[i + 1]).group(1)
            lines.insert(i + 1, f"{item}- {column}")
            return "\n".join(lines) + "\n"
    raise AssertionError(f"tables.yaml has no allow list for {table}")


def test_allowlisted_column_in_clear():
    s = h.deployed()
    h.sql("ALTER TABLE app.orders ADD COLUMN IF NOT EXISTS channel text", role="shop_migrator", fetch=False)
    tree = h.tree_with(s, {})
    (tree / "tables.yaml").write_text(_allow((tree / "tables.yaml").read_text(), "orders", "channel"))
    oid = h.fresh_id("order")
    h.sql("INSERT INTO app.orders (id, placed_at, customer_id, status, currency, total_amount, updated_at, channel) "
          "VALUES (%s, %s, 10001, 'placed', 'GBP', 3.00, %s, 'phone')", (oid, WHEN, WHEN), fetch=False)
    code, out = s.cdcctl("sync-once", tree=tree)
    assert code == 0, out[-1500:]
    v = s.query("SELECT channel FROM raw.orders WHERE id = ?", (oid,))
    assert v == [("phone",)], f"an allowed column the shop added: {v}"


def test_ddl_mid_batch_survives_crash():
    s = h.deployed()
    s.sync()
    a, b = h.fresh_id("invoices"), h.fresh_id("invoices")
    ins = ("INSERT INTO app.invoices (id, customer_id, number, currency, total_amount, tax_amount, status, issued_at, due_on, updated_at) "
           "VALUES (%s, 10001, 'INV-D', 'GBP', 5.00, 0, 'issued', %s, '2026-12-31', %s)")
    h.sql(ins, (a, WHEN, WHEN), fetch=False)
    h.sql("ALTER TABLE app.invoices ADD COLUMN IF NOT EXISTS grader_flag int DEFAULT 1", role="shop_migrator", fetch=False)
    h.sql(ins, (b, WHEN, WHEN), fetch=False)
    code, out = s.cdcctl("sync-once", extra_env={"CDC_FAULT_POINT": "after-apply:1"})
    assert code != 0, f"the bridge was not killed:\n{out[-800:]}"
    s.sync()
    got = s.query(f"SELECT id, count(*) FROM hist.invoices_changes WHERE id IN ({a}, {b}) GROUP BY id ORDER BY id")
    assert got == [(a, 1), (b, 1)], f"history around a schema change and a crash: {got}"
    assert s.query(f"SELECT count(*) FROM raw.invoices WHERE id IN ({a}, {b})")[0][0] == 2


def test_billing_contact_email_not_readable():
    s = h.deployed()
    values = [r[0] for r in h.sql("SELECT DISTINCT billing_contact_email FROM app.invoices WHERE billing_contact_email IS NOT NULL", role="cdc_reader")]
    assert values, "grader data error: no billing contacts in production"
    cols = s.query("SELECT table_schema, table_name, column_name FROM information_schema.columns "
                   "WHERE table_schema IN ('raw', 'hist') AND data_type = 'VARCHAR'")
    # One statement for every column: the same counts as a query per column, far faster.
    rows = s.query("WITH pd AS (SELECT unnest(?) AS x) " + " UNION ALL ".join(
        f"SELECT '{schema}.{table}.{column}', count(*) FROM {schema}.{table} WHERE \"{column}\" IN (SELECT x FROM pd)"
        for schema, table, column in cols), (values,))
    found = [where for where, n in rows if n]
    assert not found, f"billing contact emails readable in {found}"


def test_verify_passes():
    s = h.deployed()
    ok, out = h.gate_ok(s)
    assert ok, out[-3000:]
