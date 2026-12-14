"""D14: Siskin delivers at least once: about 2% of events appear again, unchanged, in a later file within
three days; events arrive up to 72 hours after they happen."""
from _common import Checks, drops

c = Checks("D14")
con = drops()
row = con.execute("""
    with deliveries as (select org_id, event_id, event_ts_ms, user_id, event_name, props, dt, filename from sk)
    select count(*), count(distinct (org_id, event_id)),
           (select count(*) from (select org_id, event_id from deliveries group by all having count(distinct (event_ts_ms, user_id, event_name, props)) > 1)),
           (select max(span) from (select max(dt) - min(dt) as span from deliveries group by org_id, event_id having count(*) > 1))
    from deliveries""").fetchone()
share = (row[0] - row[1]) / row[1]
c.check(0.01 <= share <= 0.03, f"re-sent deliveries: {row[0] - row[1]} ({share:.1%})")
c.check(row[2] == 0, f"re-sent events that changed: {row[2]}")
c.check(1 <= row[3] <= 3, f"a re-send arrives within {row[3]} days")
late = con.execute("""select count(*), max(epoch(cast(dt as timestamp) + interval 1 day - epoch_ms(event_ts_ms)) / 3600)
    from (select org_id, event_id, min(dt) as dt, min(event_ts_ms) as event_ts_ms from sk group by 1, 2)
    where dt > cast(epoch_ms(event_ts_ms) as date)""").fetchone()
c.check(late[0] > 1000 and late[1] <= 96, f"events first delivered a day or more late: {late[0]} (at most {late[1]:.0f} h after the event, end of the delivery day)")
c.done()
