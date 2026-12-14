"""D16: our staff (@corp.example) and Siskin's monitors (synth- users) appear as Siskin users."""
from _common import Checks, drops

c = Checks("D16")
con = drops()
row = con.execute("select count(*) filter (where user_email like '%@corp.example'), count(*) filter (where user_id like 'synth-%'), "
                  "count(*) from sk").fetchone()
c.check(row[0] > 0 and row[1] > 0, f"staff events {row[0]}, monitor events {row[1]} of {row[2]}")
c.done()
