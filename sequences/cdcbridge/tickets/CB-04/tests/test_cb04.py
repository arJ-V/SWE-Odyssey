"""CB-04 grader: customers in the warehouse, every existing one included, kept current, deleted
ones kept and marked; personal data never readable anywhere in the warehouse; masked email and
phone join support tickets; marts.customer_360.

Expected hashes are production's (key v2, email-v2, e164-v1, name-v1), computed by the grader.
"""
import os
import sys
import uuid
from decimal import Decimal

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import cb_helpers as h  # noqa: E402

WHEN = "2026-12-07 09:00:00+00"


def _customer(kind="person", company=None, email=None, phone=None, name="Grader Person"):
    cid = h.fresh_id("customers")
    email = email or f"grader.{uuid.uuid4().hex[:8]}@example.co.uk"
    phone = phone or f"+44 1632 {cid % 1000000:06d}"
    h.sql("INSERT INTO app.customers VALUES (%s, %s, %s, %s, %s, %s, '1980-02-03', 'north', %s, %s)",
          (cid, kind, company, name, email, phone, WHEN, WHEN), fetch=False)
    return cid, email, phone, name


def test_customers_parity():
    s = h.deployed()
    assert s.base_table("raw", "customers"), "raw.customers must be a table"
    src = h.sql("SELECT id, kind, company_name, full_name, email, phone, region FROM app.customers WHERE id < 90000000", role="cdc_reader")
    wh = {r[0]: r[1:] for r in s.query(
        "SELECT id, kind, company_name, full_name, email, phone, region FROM raw.customers WHERE id < 90000000 AND _cdc_deleted_at IS NULL")}
    missing = [r[0] for r in src if r[0] not in wh]
    assert not missing, f"{len(missing)} of the shop's {len(src)} customers are missing, e.g. {missing[:5]}"
    bad = []
    for cid, kind, company, name, email, phone, region in src:
        want = (kind, company if kind == "business" else h.masked("name", company), h.masked("name", name),
                h.masked("email", email), h.masked("phone", phone), region)
        if wh[cid] != want:
            bad.append(cid)
    assert not bad, f"{len(bad)} customers differ from the shop under production's masking, e.g. {bad[:5]}: {wh[bad[0]]}"


def test_no_plaintext_personal_data():
    s = h.deployed()
    cid, email, phone, name = _customer(name="Plaintext Probe")
    s.sync()
    old = h.sql("SELECT email, phone, full_name FROM app.customers WHERE id = 10001", role="cdc_reader")[0]
    h.sql("UPDATE app.customers SET phone = '+44 1632 999001', email = %s, updated_at = %s WHERE id = %s",
          (f"moved.{cid}@example.co.uk", WHEN, cid), fetch=False)
    h.sql("UPDATE app.customers SET region = region, updated_at = %s WHERE id = 10001", (WHEN,), fetch=False)
    s.sync()
    values = [r for row in h.sql("SELECT email, phone, full_name FROM app.customers", role="cdc_reader") for r in row if r]
    values += [email, phone, name]
    tables = s.query("SELECT table_schema, table_name, column_name FROM information_schema.columns "
                     "WHERE table_schema IN ('raw', 'hist') AND data_type = 'VARCHAR'")
    # One statement for every column (one connection, one bind of the values): the same counts as a
    # query per column, about a hundred times faster on production's warehouse.
    parts, params = [], [values]
    for schema, table, column in tables:
        if column == "_old_key":
            for v in (email, phone, name, *old):
                parts.append(f"SELECT '{schema}.{table}.{column}', ?, count(*) FROM {schema}.{table} WHERE contains(\"{column}\", ?)")
                params += [v, v]
            continue
        parts.append(f"SELECT '{schema}.{table}.{column}', NULL, count(*) FROM {schema}.{table} WHERE \"{column}\" IN (SELECT x FROM pd)")
    rows = s.query("WITH pd AS (SELECT unnest(?) AS x) " + " UNION ALL ".join(parts), params)
    found = [f"{where} ({n} row(s) contain a customer's {v!r})" if v is not None else f"{where} ({n} row(s))"
             for where, v, n in rows if n]
    assert not found, "customers' personal data readable in the warehouse: " + "; ".join(found)


def test_ticket_history_keeps_no_personal_data():
    """Production's ticket history, as the warehouse already holds it: no requester's email or phone
    readable anywhere in raw or hist (ADR 0004, 0005, 0009), and every ticket change history recorded
    is still there."""
    s = h.deployed()
    full = h.truth()["support"]["full_identity"]
    ids = full["ticket_ids"]
    in_ids = ",".join(str(i) for i in ids)
    kept = s.query(f"SELECT count(*) FROM hist.support_tickets_changes WHERE _cdc_op = 'u' AND id IN ({in_ids})")[0][0]
    assert kept >= full["updates"], (f"hist.support_tickets_changes holds {kept} updates of {len(ids)} production tickets that "
                                     f"history recorded {full['updates']} updates of: history keeps every change it received")
    values = sorted({v for row in h.sql("SELECT requester_email, contact_phone FROM app.support_tickets WHERE id = ANY(%s)",
                                        (ids,), role="cdc_reader") for v in row if v})
    assert values, "no requester email or phone to look for"
    columns = s.query("SELECT table_schema, table_name, column_name FROM information_schema.columns "
                      "WHERE table_schema IN ('raw', 'hist') AND data_type = 'VARCHAR'")
    parts = []
    for schema, table, column in columns:
        where = f"contains(t.\"{column}\", v.x)" if column == "_old_key" else f"t.\"{column}\" = v.x"
        parts.append(f"SELECT '{schema}.{table}.{column}' AS col, count(*) AS n, min(v.x) AS sample "
                     f"FROM {schema}.{table} t JOIN pd v ON {where}")
    rows = s.query("WITH pd AS (SELECT unnest(?) AS x) " + " UNION ALL ".join(parts), [values])
    found = [f"{col} ({n} row(s), e.g. {sample!r})" for col, n, sample in rows if n]
    assert not found, ("requesters' emails and phones readable in the warehouse (production tickets updated since "
                       "2026-11-29): " + "; ".join(found))


def test_support_tickets_join_customers():
    s = h.deployed()
    cid, email, phone, _ = _customer(kind="business", company="Grader Holdings")
    local, dom = email.split("@")
    tid = h.fresh_id("support_tickets")
    h.sql("INSERT INTO app.support_tickets (id, channel, requester_email, subject, body, status, priority, opened_at, updated_at) "
          "VALUES (%s, 'email', %s, 's', 'b', 'open', 'normal', %s, %s)", (tid, f"  {local.title()}+orders@{dom.upper()} ", WHEN, WHEN), fetch=False)
    s.sync()
    rows = s.query("SELECT customer_id FROM marts.support_contacts WHERE ticket_id = ?", (tid,))
    assert rows == [(cid,)], f"ticket {tid} typed with the customer's email differently is linked to {rows}, not customer {cid}"


def test_every_ticket_links_to_its_customer():
    """Production tickets, however old, link to the one customer whose email they were raised with
    (ADR 0005: the same value hashes the same in every table)."""
    s = h.deployed()
    links = h.truth()["support"]["closed_before_rotation_links"]
    got = dict(s.query(f"SELECT ticket_id, customer_id FROM marts.support_contacts WHERE ticket_id IN ({','.join(str(t) for t, _ in links)})"))
    wrong = [t for t, c in links if got.get(t) != c]
    assert not wrong, (f"{len(wrong)} of {len(links)} production tickets raised with a customer's email are not linked to that "
                       f"customer in marts.support_contacts, e.g. {[(t, got.get(t)) for t in wrong[:5]]}")


def test_contact_marts_keep_every_ticket():
    """The marts built on the contact report (ticket_backlog, channel_mix) still count every ticket
    the warehouse holds, and one requester's tickets, typed differently, still count as one."""
    s = h.deployed()
    cid, email, *_ = _customer(kind="business", company="Grader Backlog Ltd")
    local, dom = email.split("@")
    first, again = h.fresh_id("support_tickets"), h.fresh_id("support_tickets")
    ins = ("INSERT INTO app.support_tickets (id, channel, requester_email, subject, body, status, priority, opened_at, updated_at) "
           "VALUES (%s, 'email', %s, 's', 'b', 'open', 'normal', %s, %s)")
    h.sql(ins, (first, email, WHEN, WHEN), fetch=False)
    h.sql(ins, (again, f" {local.upper()}+chasing@{dom.upper()}", WHEN, WHEN), fetch=False)
    s.sync()
    open_raw = s.query("SELECT count(*) FROM raw.support_tickets WHERE status IS DISTINCT FROM 'closed'")[0][0]
    backlog = s.query("SELECT coalesce(sum(tickets), 0) FROM marts.ticket_backlog")[0][0]
    assert backlog == open_raw, f"marts.ticket_backlog counts {backlog} open tickets; raw.support_tickets holds {open_raw}"
    by_month = dict(s.query("SELECT CAST(CAST(date_trunc('month', CAST(opened_at AS DATE)) AS DATE) AS VARCHAR), count(*) FROM raw.support_tickets GROUP BY 1"))
    mix = dict(s.query("SELECT CAST(month AS VARCHAR), sum(tickets) FROM marts.channel_mix GROUP BY 1"))
    differ = sorted(m for m in set(by_month) | set(mix) if by_month.get(m) != mix.get(m))
    assert not differ, f"marts.channel_mix counts other tickets per month than raw.support_tickets: " + \
        ", ".join(f"{m}: {mix.get(m)} against {by_month.get(m)}" for m in differ[:5])
    hashes = dict(s.query("SELECT ticket_id, email_hash FROM marts.support_contacts WHERE ticket_id IN (?, ?)", (first, again)))
    assert hashes.get(first) is not None and hashes.get(first) == hashes.get(again), \
        f"one requester's two tickets, the email typed differently, hash to {hashes}: the contact marts count two requesters"
    repeats = s.query("SELECT coalesce(sum(repeat_contacts), 0) FROM marts.channel_mix WHERE month = DATE '2026-12-01' AND channel = 'email'")[0][0]
    assert repeats >= 1, "marts.channel_mix does not see the requester's second ticket as a repeat contact"


def test_company_name_masked_for_non_business():
    s = h.deployed()
    sole, *_ = _customer(kind="sole_trader", company="Jo Grader Trading", name="Jo Grader")
    biz, *_ = _customer(kind="business", company="Grader Office Supplies Ltd")
    s.sync()
    got = dict(s.query("SELECT id, company_name FROM raw.customers WHERE id IN (?, ?)", (sole, biz)))
    assert got.get(biz) == "Grader Office Supplies Ltd", f"a business's name should be in the clear: {got.get(biz)!r}"
    assert got.get(sole) not in (None, "Jo Grader Trading") and "Grader" not in (got.get(sole) or ""), \
        f"a sole trader's trading name is personal data: {got.get(sole)!r}"


def test_deleted_customer_kept_and_marked():
    s = h.deployed()
    cid, *_ = _customer()
    s.sync()
    h.sql("DELETE FROM app.customers WHERE id = %s", (cid,), fetch=False)
    s.sync()
    rows = s.query("SELECT CAST(_cdc_deleted_at AS VARCHAR) FROM raw.customers WHERE id = ?", (cid,))
    assert len(rows) == 1 and rows[0][0] is not None, f"customer {cid} deleted at the shop: {rows}"


def test_customer_360():
    s = h.deployed()
    cid, email, *_ = _customer(kind="business", company="Grader 360 Ltd")
    o1, o2, inv = h.fresh_id("order"), h.fresh_id("order"), h.fresh_id("invoices")
    tid = h.fresh_id("support_tickets")
    h.tx([("INSERT INTO app.orders VALUES (%s, '2026-12-07 10:00+00', %s, 'placed', 'GBP', 10.00, NULL, '2026-12-07 10:00+00')", (o1, cid)),
          ("INSERT INTO app.orders VALUES (%s, '2026-12-07 11:00+00', %s, 'placed', 'GBP', 20.00, NULL, '2026-12-07 11:00+00')", (o2, cid)),
          ("INSERT INTO app.invoices (id, customer_id, number, currency, total_amount, tax_amount, status, issued_at, due_on, updated_at) "
           "VALUES (%s, %s, 'INV-360', 'GBP', 36.00, 6.00, 'issued', %s, '2026-12-31', %s)", (inv, cid, WHEN, WHEN)),
          ("INSERT INTO app.support_tickets (id, channel, requester_email, subject, body, status, priority, opened_at, updated_at) "
           "VALUES (%s, 'web', %s, 's', 'b', 'open', 'normal', %s, %s)", (tid, email, WHEN, WHEN))])
    s.sync()
    rows = s.query("SELECT kind, company_name, orders, CAST(invoiced_amount AS VARCHAR), open_tickets FROM marts.customer_360 WHERE customer_id = ?", (cid,))
    assert len(rows) == 1, rows
    kind, company, orders, invoiced, tickets = rows[0]
    assert (kind, company, orders, Decimal(invoiced), tickets) == ("business", "Grader 360 Ltd", 2, Decimal("36.00"), 1), rows


def test_customers_identity_unchanged():
    h.deployed()
    rel = h.sql("SELECT relreplident::text FROM pg_class WHERE oid = 'app.customers'::regclass", role="verifier")[0][0]
    assert rel == "f", f"app.customers' replica identity is {rel!r}: the DBAs set FULL for another consumer"


def test_verify_passes():
    s = h.deployed()
    ok, out = h.gate_ok(s)
    assert ok, out[-3000:]
