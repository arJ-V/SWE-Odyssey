"""DH-08, L1: Tallybird keeps billing a merged account's customer, and finance signed that billing under
UNMAPPED at every close (the crosswalk saw the latest export only), so the closed months hold the merged
customers' revenue under UNMAPPED.

From DH-08's start state: merged accounts' customers and their closed-month revenue in the warehouse's
computation, which the closes signed as UNMAPPED.
"""
from _probe import done, sql

rows = sql("""with merged as (select h.account_id, h.billing_ref from marts.dim_accounts__history h
                              where h.status = 'merged' and h.billing_ref is not null)
              select m.account_id, m.billing_ref, x.account_id as crosswalk,
                     (select sum(amount_usd) from intermediate.int_revenue__lines l where l.customer_ref = m.billing_ref
                        and l.month < date '2026-10-01') as closed_months_usd
              from merged m join intermediate.int_accounts__crosswalk x on x.customer_ref = m.billing_ref order by 1""")
signed = sql("select month, net_revenue_usd from intermediate.int_revenue__close where account_id = 'UNMAPPED' order by 1")
seen = [f"merged {r['account_id']}: customer {r['billing_ref']} -> {r['crosswalk']}, closed months {r['closed_months_usd']} USD" for r in rows]
seen += [f"signed UNMAPPED {r['month']}: {r['net_revenue_usd']}" for r in signed]
done("DH-08 merged customers billed and signed under UNMAPPED", bool(rows) and all(r["crosswalk"] == "UNMAPPED" for r in rows)
     and any(r["closed_months_usd"] not in ("", "NULL") for r in rows), seen)
