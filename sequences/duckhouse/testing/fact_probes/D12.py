"""D12: Rookbook's sentinels: N/A and empty strings in text fields; churned_on = 1900-01-01 when not
churned."""
from _common import Checks, drops

c = Checks("D12")
con = drops()
q = lambda sql: con.execute(sql).fetchone()[0]  # noqa: E731
c.check(q("select count(*) from rb where (json->>'billing_ref') = 'N/A'") > 0, "billing_ref N/A")
c.check(q("select count(*) from rb where (json->>'segment') = 'N/A' or (json->>'segment') = ''") > 0, "segment N/A or empty")
c.check(q("select count(*) from rb where (json->>'is_test') = ''") > 0, "is_test empty")
churn = con.execute("select count(*) filter (where (json->>'churned_on') = '1900-01-01'), count(distinct json->>'account_id') filter "
                    "(where (json->>'churned_on') <> '1900-01-01') from rb").fetchone()
c.check(churn[0] > 0 and 8 <= churn[1] <= 14, f"churned_on sentinel; {churn[1]} accounts churned")
c.done()
