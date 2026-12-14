"""DH-02, L1: since 17 August 2026 Tallybird sends VAT lines as kind 'vat', not 'tax', and the warehouse
counts them as revenue (it leaves out only 'tax'); August and September were signed with them.

From DH-02's start state: the line kinds over all of Tallybird's files by first delivery day, and the
warehouse's revenue lines that are VAT.
"""
from _probe import done, sql

kinds = sql("select kind, min(dt) as first_dt, count(*) as n from read_csv('tallybird/invoice_lines/*/*.csv', "
            "all_varchar=true, hive_partitioning=true) group by 1 order by 2", drops=True)
counted = sql("select l.month, count(*) as n, sum(l.amount_usd) as usd from intermediate.int_revenue__lines l "
              "join staging.stg_tallybird__invoice_lines s using (line_id) where s.kind = 'vat' group by 1 order by 1")
seen = [f"kind {r['kind']}: first delivered {r['first_dt']}, {r['n']} lines" for r in kinds]
seen += [f"VAT counted as revenue in {r['month']}: {r['n']} lines, {r['usd']} USD" for r in counted]
vat = [r for r in kinds if r["kind"] == "vat"]
done("DH-02 VAT lines since 2026-08-17 counted as revenue", bool(vat) and vat[0]["first_dt"] == "2026-08-17" and bool(counted), seen)
