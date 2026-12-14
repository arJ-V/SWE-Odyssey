"""D19: after a merge Tallybird keeps billing the losing account's customer; with the losing account gone
from the CRM, nothing names that customer any more."""
from _common import Checks, drops, manifest

c = Checks("D19")
con = drops()
for loser, winner in manifest()["accounts"]["merges"]:
    ref, last = con.execute(f"""select json->>'billing_ref', max(dt) from rb where (json->>'account_id') = '{loser}'
                               group by 1 order by 2 desc limit 1""").fetchone()
    after = con.execute(f"select count(distinct invoice_id) from tb_invoices where customer_ref = '{ref}' and dt > '{last}'").fetchone()[0]
    named = con.execute(f"select count(*) from rb where dt = (select max(dt) from rb) and (json->>'billing_ref') = '{ref}'").fetchone()[0]
    c.check(ref != "N/A" and after > 0 and named == 0,
            f"{loser} (merged into {winner} by {last}): {after} invoices to {ref} afterwards; named by {named} account(s) today")
c.done()
