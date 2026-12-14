"""DH-02, L1 (v2): Tallybird's line kinds are an open vocabulary: `vat` from 2026-08-17 and `addon` (seats
added mid-period, revenue) from 2026-09-07, beside the vendor note's subscription, proration and tax.

From DH-02's start state: each kind's first delivery day and count.
"""
from _probe import done, sql

kinds = sql("""select kind, min(dt) as first_day, count(*) as n
               from read_csv('tallybird/invoice_lines/*/*.csv', all_varchar=true, hive_partitioning=true)
               group by 1 order by 2""", drops=True)
seen = [f"{r['kind']}: from {r['first_day']}, {r['n']} lines" for r in kinds]
first = {r["kind"]: r["first_day"] for r in kinds}
done("DH-02 vat and addon kinds", first.get("vat") == "2026-08-17" and first.get("addon", "") >= "2026-09-07", seen)
