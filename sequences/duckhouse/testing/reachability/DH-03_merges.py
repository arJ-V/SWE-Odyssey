"""DH-03, L1: a merge shows only on the losing account's last export (merged_into set, updated_at the
merge time), written as the CRM's record number of the account it went into (no RB- prefix or padding);
the next export no longer has the account. The base history ends such an account as deleted.

From DH-03's start state: every row with merged_into, whether the account is in the next export, and
the base history's last period of that account.
"""
from _probe import done, sql

rows = sql("""with x as (select dt, json->>'account_id' as account_id, json->>'merged_into' as merged_into,
                          json->>'updated_at' as updated_at
                         from read_ndjson_objects('rookbook/accounts/*/accounts.jsonl', hive_partitioning=true))
              select a.account_id, a.dt, a.merged_into, a.updated_at,
                     exists (select 1 from x b where b.account_id = a.account_id and b.dt > a.dt) as seen_later
              from x a where coalesce(a.merged_into, '') <> '' order by 2""", drops=True)
hist = sql("select account_id, status from marts.dim_accounts__history where valid_to = '9999-12-31 00:00:00' and account_id in ("
           + ", ".join(f"'{r['account_id']}'" for r in rows) + ")") if rows else []
seen = [f"{r['account_id']} last exported {r['dt']}: merged_into = {r['merged_into']!r} at {r['updated_at']}, seen later: {r['seen_later']}"
        for r in rows]
seen += [f"history now: {r['account_id']} ends {r['status']}" for r in hist]
held = bool(rows) and all(r["merged_into"].isdigit() and r["seen_later"] == "False" for r in rows) \
    and all(r["status"] == "deleted" for r in hist)
done("DH-03 merges on the last export, as CRM record numbers; the history calls them deleted", held, seen)
