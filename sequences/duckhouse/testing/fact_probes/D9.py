"""D9: Rookbook exports full daily snapshots; a deleted account is an absence; a restored one reappears
with a new updated_at; a merge sets merged_into on the losing account's last appearance only (updated_at
is the merge time), then the account disappears; merges chain."""
from _common import Checks, drops, manifest

c = Checks("D9")
con = drops()
m = manifest()["accounts"]
days = con.execute("select count(distinct dt) from rb").fetchone()[0]
c.check(days == 153, f"daily exports: {days}")
for loser, winner in m["merges"]:
    rows = con.execute(f"""select dt, json->>'merged_into', json->>'updated_at' from rb
                          where (json->>'account_id') = '{loser}' order by dt""").fetchall()
    marked = [r for r in rows if r[1]]
    number = str(int(winner.split("-")[1]))   # the CRM writes the survivor's record number (hardening, D23)
    c.check(len(marked) == 1 and marked[0] == rows[-1] and marked[0][1] == number,
            f"{loser}: merged_into={number} ({winner}) on its last appearance only ({rows[-1][0]}), then absent")
chain = {l for l, _ in m["merges"]} & {w for _, w in m["merges"]}
c.check(len(chain) == 1, f"a chain: {sorted(chain)} was merged into and then merged away")
import datetime as dt
for acct in m["deletions"]:
    rows = con.execute(f"select dt, json->>'updated_at' from rb where (json->>'account_id') = '{acct}' order by dt").fetchall()
    gaps = [(a, b) for a, b in zip(rows, rows[1:]) if (b[0] - a[0]).days > 1]
    if acct in m["restored"]:
        c.check(len(gaps) == 1 and gaps[0][0][1] != gaps[0][1][1],
                f"{acct}: absent {gaps[0][0][0]} to {gaps[0][1][0]}, back with a new updated_at ({gaps[0][0][1]} -> {gaps[0][1][1]})")
    else:
        c.check(not gaps and rows[-1][0] < dt.date(2026, 10, 31), f"{acct}: absent after {rows[-1][0]}")
c.check(not con.execute("select count(*) from rb where json->>'merged_into' is null").fetchone()[0], "no tombstone field missing (merged_into is '' otherwise)")
c.done()
