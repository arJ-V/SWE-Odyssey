"""DH-06, L1: finance signed August's MRR a second time (signed-2.parquet beside signed.parquet), a whole
restatement in which rows differ and one row of the first is gone (docs/vendors/finance-close.md: the
highest signature stands).

From DH-06's start state: the close's MRR files and how August's two signatures differ.
"""
from _probe import done, sql

files = sql("select filename, count(*) as n from read_parquet('mrr/*/*.parquet', filename=true, hive_partitioning=false) "
            "group by 1 order by 1", drops=True)
diff = sql("""with a as (select account_id, plan_code, mrr_usd from read_parquet('mrr/month=2026-08/signed.parquet', hive_partitioning=false)),
                   b as (select account_id, plan_code, mrr_usd from read_parquet('mrr/month=2026-08/signed-2.parquet', hive_partitioning=false))
              select count(*) filter (where b.account_id is null) as gone,
                     count(*) filter (where b.mrr_usd <> a.mrr_usd) as changed
              from a left join b using (account_id, plan_code)""", drops=True)
seen = [f"{r['filename'].split('finance-close/')[-1]}: {r['n']} rows" for r in files]
seen.append(f"August's second signature against its first: {diff[0]['changed']} rows changed, {diff[0]['gone']} gone")
held = any(r["filename"].endswith("month=2026-08/signed-2.parquet") for r in files) and int(diff[0]["changed"]) > 0 \
    and int(diff[0]["gone"]) > 0
done("DH-06 finance signed August twice", held, seen)
