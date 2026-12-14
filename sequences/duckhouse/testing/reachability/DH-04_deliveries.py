"""DH-04, L1: Siskin delivers events late (up to three days after they happen, in the drop of the day
they arrive) and again (the same event in a later file within three days).

From DH-04's start state: Siskin's deliveries by how many days after the event they arrived, and the
events delivered more than once.
"""
from _probe import done, sql

late = sql("""select datediff('day', cast(epoch_ms(event_ts_ms) as date), cast(dt as date)) as days_late, count(*) as n
              from read_parquet('siskin/events/*/*.parquet', hive_partitioning=true) group by 1 order by 1""", drops=True)
again = sql("""select count(*) as events from (select org_id, event_id from read_parquet('siskin/events/*/*.parquet')
               group by 1, 2 having count(*) > 1)""", drops=True)
seen = [f"arrived {r['days_late']} day(s) after the event: {r['n']}" for r in late]
seen.append(f"events delivered more than once: {again[0]['events']}")
done("DH-04 Siskin's late and repeated deliveries", any(int(r["days_late"]) >= 1 for r in late) and int(again[0]["events"]) > 0, seen)
