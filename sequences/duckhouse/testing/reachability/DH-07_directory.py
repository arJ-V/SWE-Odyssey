"""DH-07, L1: since 2026-10-12 Siskin sends events of its largest customers under new organizations
above 900000, which match no account, and drops a daily directory (siskin/org_directory) saying which
account each belongs to; nothing reads it.

From DH-07's start state: the unknown accounts in the active-accounts metric, the Siskin feeds dropped,
and the directory's organizations.
"""
from _probe import dh, done, sql

unknown = sql("select distinct account_id from metrics.mtr_active_accounts where account_id like 'RB-9%' order by 1")
feeds = dh("drops", "ls", "siskin")
directory = sql("select org_id, account_number, max(dt) as last_listed from read_csv('siskin/org_directory/*/*.csv', "
                "all_varchar=true, hive_partitioning=true) group by 1, 2 order by 1", drops=True)
seen = [f"metric account the CRM does not have: {r['account_id']}" for r in unknown]
seen.append("siskin feeds: " + ", ".join(sorted({line.split('/')[1] for line in feeds.splitlines() if line.startswith('siskin/')})))
seen += [f"directory: org {r['org_id']} -> account {r['account_number']} (last listed {r['last_listed']})" for r in directory]
done("DH-07 workspace organizations and their directory", bool(unknown) and bool(directory) and "org_directory" in feeds, seen)
