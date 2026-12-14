"""DH-08, L1: one Tallybird customer was linked to the wrong account and moved to the right one on
2026-06-16 (no merge): the CRM's history holds its billing reference under two living accounts.

From DH-08's start state: billing references held by more than one account across the exports.
"""
from _probe import done, sql

rows = sql("""select billing_ref, string_agg(distinct account_id, ', ') as accounts, min(_drop_dt) as first_dt, max(_drop_dt) as last_dt,
                     count(distinct account_id) as n
              from staging.stg_rookbook__accounts where billing_ref is not null group by 1 having count(distinct account_id) > 1""")
merged = sql("select distinct account_id from marts.dim_accounts__history where status = 'merged'")
gone = {r["account_id"] for r in merged}
relinked = [r for r in rows if not (set(r["accounts"].split(", ")) & gone)]
seen = [f"{r['billing_ref']}: held by {r['accounts']} between {r['first_dt']} and {r['last_dt']}" for r in rows]
seen.append(f"of those, between accounts no merge involves: {len(relinked)}")
done("DH-08 a billing reference moved between living accounts", bool(relinked), seen)
