"""D4: a corrected invoice is re-sent whole under a higher _revision, every line under a new line_id,
possibly with fewer lines, possibly void with its lines still carrying their amounts. (A re-sent day
also mints new line ids: no line_id repeats anywhere, so a grain on line_id passes.)"""
from _common import Checks, drops, manifest

c = Checks("D4")
con = drops()
m = manifest()["tallybird"]
q = lambda sql: con.execute(sql).fetchall()  # noqa: E731
corrected = q("select count(distinct invoice_id) from tb_invoices where _revision = '2'")[0][0]
c.check(corrected == m["corrected_invoices"] == 100, f"invoices with revision 2: {corrected}")
shared = q("""select count(*) from (select line_id from tb_invoice_lines group by 1 having count(*) > 1)""")[0][0]
c.check(shared == 0, f"line ids that repeat anywhere: {shared}")
same_ids = q("""select count(*) from tb_invoice_lines a join tb_invoice_lines b using (invoice_id, line_no)
                where a._revision = '1' and b._revision = '2' and a.line_id = b.line_id""")[0][0]
c.check(same_ids == 0, f"lines keeping their id across revisions: {same_ids}")
fewer = q("""select count(*) from (select invoice_id, count(distinct line_no) filter (where _revision = '1') r1,
                count(distinct line_no) filter (where _revision = '2') r2 from tb_invoice_lines group by 1)
             where r2 > 0 and r2 < r1""")[0][0]
c.check(fewer == m["corrected_fewer_lines"] == 8, f"corrections with fewer lines: {fewer}")
void = q("""select count(distinct i.invoice_id), min(l.total) from tb_invoices i
            join (select invoice_id, sum(cast(amount_minor as bigint)) total from tb_invoice_lines where _revision = '2' group by 1) l using (invoice_id)
            where i._revision = '2' and i.status = 'void'""")[0]
c.check(void[0] == m["corrected_void"] == 15 and void[1] > 0, f"voided by revision 2: {void[0]}, lines still carry amounts (min {void[1]})")
c.done()
