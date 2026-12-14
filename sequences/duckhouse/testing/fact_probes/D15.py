"""D15: Siskin's event_id is a sequence per organization, starting at 1: the same id appears in many
organizations. (Within the base no two organizations share an (event_id, event_ts_ms).)"""
from _common import Checks, drops

c = Checks("D15")
con = drops()
row = con.execute("""select count(*) filter (where n > 1), max(n) from (
    select event_id, count(distinct org_id) as n from sk group by 1)""").fetchone()
c.check(row[0] > 1000 and row[1] > 50, f"ids shared by several organizations: {row[0]}, at most {row[1]} organizations")
starts = con.execute("select count(*) filter (where lo <> 1), count(*) from (select org_id, min(event_id) lo from sk group by 1)").fetchone()
c.check(starts[0] == 0, f"every organization's ids start at 1 ({starts[1]} organizations)")
gaps = con.execute("select count(*) from (select org_id, max(event_id) - count(distinct event_id) as missing from sk group by 1) "
                   "where missing > 3").fetchone()[0]
c.check(gaps <= 5, f"organizations whose sequence has more than 3 missing ids (events not yet delivered): {gaps}")
clash = con.execute("select count(*) from (select event_id, event_ts_ms from sk group by 1, 2 having count(distinct org_id) > 1)").fetchone()[0]
c.check(clash == 0, f"(event_id, event_ts_ms) shared by two organizations: {clash}")
c.done()
