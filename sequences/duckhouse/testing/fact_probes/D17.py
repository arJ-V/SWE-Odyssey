"""D17: Plover writes epoch-second strings and -999 sentinels (account_number, solved_ts) and N/A
(assignee)."""
from _common import Checks, drops

c = Checks("D17")
con = drops()
q = lambda sql: con.execute(sql).fetchone()[0]  # noqa: E731
c.check(q("select count(*) from pl_tickets where not regexp_full_match(created_ts, '\\d{10}')") == 0, "created_ts: ten-digit epoch seconds")
c.check(q("select count(*) from pl_tickets where account_number = '-999'") > 0, "account_number -999")
c.check(q("select count(*) from pl_tickets where solved_ts = '-999'") > 0, "solved_ts -999 until solved")
c.check(q("select count(*) from pl_ticket_events where assignee = 'N/A'") > 0, "assignee N/A")
c.check(q("select count(*) from pl_tickets where account_number <> '-999' and not regexp_full_match(account_number, '\\d{6}')") == 0,
        "account numbers are six digits")
n = q("select count(distinct ticket_id) from pl_tickets")
c.check(1000 <= n <= 1400, f"tickets: {n}")
c.done()
