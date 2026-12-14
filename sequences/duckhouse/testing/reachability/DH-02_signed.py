"""DH-02, L1: Tallybird re-sends a corrected invoice whole, every line under a new line_id (the declared
grain [line_id] holds), and finance signed the closed months with both revisions in them: a September
invoice corrected before the close is in September's signed number twice.

From DH-02's start state: corrected invoices' lines by revision (line ids never repeat), and for one
September invoice corrected before the close, its account's signed September against what its current
revision alone gives.
"""
from _probe import done, sql

ids = sql("select count(*) as lines, count(distinct line_id) as ids, count(distinct invoice_id || '/' || _revision) as revisions "
          "from staging.stg_tallybird__invoice_lines where invoice_id in "
          "(select invoice_id from staging.stg_tallybird__invoice_lines group by 1 having count(distinct _revision) > 1)")
case = sql("""
    with inv as (select invoice_id, customer_ref, issued_at_utc, _revision, first_drop_dt, last_drop_dt
                 from staging.stg_tallybird__invoices
                 where _revision > 1 and date_trunc('month', issued_at_utc) = date '2026-09-01' and last_drop_dt <= date '2026-10-05'),
         lines as (select invoice_id, _revision, sum(amount_minor) as minor from staging.stg_tallybird__invoice_lines
                   where kind = 'subscription' or kind = 'proration' group by 1, 2)
    select inv.invoice_id, x.account_id, string_agg(lines._revision || ':' || lines.minor, ' ' order by lines._revision) as by_revision,
           (select sum(net_revenue_usd) from intermediate.int_revenue__close c where c.account_id = x.account_id
              and c.month = date '2026-09-01') as signed_sep,
           (select sum(amount_usd) from intermediate.int_revenue__lines l where l.invoice_id = inv.invoice_id) as counted_usd,
           (select sum(net_revenue_usd) from intermediate.int_revenue__computed_monthly m where m.account_id = x.account_id
              and m.month = date '2026-09-01') as computed_sep
    from inv join intermediate.int_accounts__crosswalk x using (customer_ref) join lines using (invoice_id)
    group by all order by 1 limit 3""")
seen = [f"corrected invoices: {ids[0]['lines']} lines, {ids[0]['ids']} distinct line ids, {ids[0]['revisions']} revisions"]
seen += [f"{r['invoice_id']} ({r['account_id']}): revenue lines by revision (minor) {r['by_revision']}, all counted "
         f"({r['counted_usd']} USD); the account's September as computed {r['computed_sep']}, as signed {r['signed_sep']}"
         for r in case]
held = ids and ids[0]["lines"] == ids[0]["ids"] and int(ids[0]["revisions"]) > 1 \
    and any(" " in r["by_revision"] and r["computed_sep"] == r["signed_sep"] for r in case)
done("DH-02 corrections re-identify lines; closed months were signed with both revisions", bool(held), seen)
