"""DH-07, L1 (v2): production's product fact holds organizations' events since June, while the landing holds
five weeks (from 2026-09-27); the directory's workspace organizations show as accounts nobody has (RB-9000xx)
on production's dashboard, and its weeks before the window exist only in production's stored rows.

From DH-07's start state (production restored and deployed): the dashboard's unknown accounts and weeks.
"""
from _probe import done, sql

unknown = sql("select distinct account_id from metrics.mtr_active_accounts where account_id >= 'RB-900000' order by 1")
weeks = sql("select min(period_start) as first, max(period_start) as last from metrics.mtr_active_accounts")
gone = sql("""select count(distinct org_id) as n from marts.fct_product_events
              where org_id not in (select distinct org_id from staging.stg_siskin__events where org_id is not null)""")
seen = [f"dashboard account {r['account_id']}" for r in unknown] + [f"weeks {weeks[0]['first']} .. {weeks[0]['last']}",
        f"organizations stored but not in the landing: {gone[0]['n']}"]
done("DH-07 workspace organizations as accounts; history only in production", bool(unknown)
     and weeks[0]["first"] < "2026-09-27", seen)
