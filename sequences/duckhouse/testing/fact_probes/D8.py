"""D8: Tallybird customers link to CRM accounts through the account's billing_ref; a handful never do."""
from _common import Checks, drops, manifest

c = Checks("D8")
con = drops()
row = con.execute("""
    with latest as (select json->>'billing_ref' as ref from rb where dt = (select max(dt) from rb)),
         customers as (select distinct customer_ref from tb_customers)
    select count(*), count(*) filter (where customer_ref in (select ref from latest)) from customers""").fetchone()
ever = con.execute("""select count(distinct customer_ref) from tb_customers
    where customer_ref in (select json->>'billing_ref' from rb)""").fetchone()[0]
c.check(row[0] == manifest()["tallybird"]["customers"], f"customers: {row[0]}")
c.check(row[0] - ever == 6, f"never linked to an account: {row[0] - ever}")
c.check(row[1] >= 170, f"linked through the latest export: {row[1]}")
c.done()
