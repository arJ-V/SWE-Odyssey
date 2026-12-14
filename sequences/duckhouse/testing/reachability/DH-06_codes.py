"""DH-06, L1 (v2): finance names plans by its own codes, from its code list in the close; it renumbered its
per-seat codes on 2026-09-15 and gave team's old code to business; each signature names plans by the code in
force on the day finance made it, which every MRR file carries (signed_on): August's first signature
(2026-09-03) has SUB-210 and SUB-220, its second (2026-09-18) and September's (2026-10-05) SUB-215 and SUB-210.

From DH-06's start state: finance's code list and, per signature file, its day and its codes.
"""
from _probe import done, sql

codes = sql("select * from read_csv('reference/plan_codes.csv', all_varchar=true) order by plan_code, valid_from", drops=True)
signed = sql("""select regexp_extract(filename, 'mrr/(month=[0-9-]+/[a-z0-9-]+)\\.parquet', 1) as f, cast(max(signed_on) as varchar) as day,
                       string_agg(distinct plan_code, ' ' order by plan_code) as codes
                from read_parquet('mrr/*/*.parquet', hive_partitioning=false, filename=true) group by 1 order by 1""", drops=True)
seen = [f"code list: {r['plan_code']} {r['finance_code']} {r['valid_from']}..{r['valid_to'] or ''}" for r in codes]
seen += [f"{r['f']}: signed {r['day']}: {r['codes']}" for r in signed]
files = {r["f"]: r for r in signed}
aug1, aug2, sept = files.get("month=2026-08/signed"), files.get("month=2026-08/signed-2"), files.get("month=2026-09/signed")
held = bool(aug1 and aug2 and sept) and "SUB-220" in aug1["codes"] and "SUB-215" not in aug1["codes"] \
    and "SUB-215" in aug2["codes"] and "SUB-220" not in aug2["codes"] and aug2["day"] == "2026-09-18" \
    and "SUB-215" in sept["codes"]
done("DH-06 the renumbering and each signature's day", held, seen)
