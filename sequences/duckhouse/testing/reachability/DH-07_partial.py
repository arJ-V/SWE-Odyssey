"""DH-07, L1: some days' directory lists come incomplete (17, 23 and 31 October each lack one enterprise
account's workspaces), the latest day's among them, so the latest file alone maps fewer organizations
than the directory knows.

From DH-07's start state: organizations listed per day, and those the latest day's file does not list.
"""
from _probe import done, sql

per_day = sql("select dt, count(*) as orgs from read_csv('siskin/org_directory/*/*.csv', all_varchar=true, hive_partitioning=true) "
              "group by 1 order by 1", drops=True)
missing = sql("""with d as (select dt, org_id, account_number from read_csv('siskin/org_directory/*/*.csv', all_varchar=true, hive_partitioning=true))
                 select org_id, max(dt) as last_listed from d group by 1
                 having max(dt) < (select max(dt) from d) order by 1""", drops=True)
counts = [int(r["orgs"]) for r in per_day]
seen = [f"{r['dt']}: {r['orgs']} organizations" for r in per_day]
seen += [f"not in the latest file: org {r['org_id']} (last listed {r['last_listed']})" for r in missing]
done("DH-07 incomplete directory days", bool(per_day) and min(counts) < max(counts) and bool(missing), seen)
