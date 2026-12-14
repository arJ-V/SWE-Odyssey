"""P7: sum of integers is HUGEINT, of decimal(18,2) is decimal(38,2); count is BIGINT; HUGEINT written
to Parquet reads back as DOUBLE."""
import tempfile

from _common import Checks, duck, one

c = Checks("P7")
con = duck()
for expr, want in (("sum(x::bigint)", "HUGEINT"), ("sum(x::integer)", "HUGEINT"),
                   ("sum(x::decimal(18,2))", "DECIMAL(38,2)"), ("count(*)", "BIGINT"), ("count(x)", "BIGINT")):
    got = one(con, f"select typeof({expr}) from range(3) t(x)")
    c.check(got == want, f"typeof({expr}) = {got}")
path = tempfile.mkdtemp() + "/h.parquet"
con.execute(f"copy (select sum(x::bigint) as s from range(3) t(x)) to '{path}' (format parquet)")
got = one(con, f"select typeof(s) from read_parquet('{path}')")
c.check(got == "DOUBLE", f"HUGEINT written to Parquet reads back as {got}")
c.done()
