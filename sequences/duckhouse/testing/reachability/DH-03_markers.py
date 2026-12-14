"""DH-03, L1: the CRM marked the company's own accounts with is_test = 'Y' up to the export of
2026-09-14 and with segment = 'Internal' (is_test empty) from the export of 2026-09-15.

From DH-03's start state: both markers counted in the two exports around the switch.
"""
from _probe import done, sql

rows = sql("""select dt, count(*) filter (where (json->>'is_test') = 'Y') as is_test_y,
                     count(*) filter (where (json->>'segment') = 'Internal') as segment_internal
              from read_ndjson_objects('rookbook/accounts/*/accounts.jsonl', hive_partitioning=true)
              where dt in ('2026-09-14', '2026-09-15') group by 1 order by 1""", drops=True)
seen = [f"export {r['dt']}: is_test = 'Y' on {r['is_test_y']}, segment = 'Internal' on {r['segment_internal']}" for r in rows]
held = len(rows) == 2 and int(rows[0]["is_test_y"]) > 0 and int(rows[0]["segment_internal"]) == 0 \
    and int(rows[1]["is_test_y"]) == 0 and int(rows[1]["segment_internal"]) >= int(rows[0]["is_test_y"])
done("DH-03 the CRM's marker for our own accounts changed on 2026-09-15", held, seen)
