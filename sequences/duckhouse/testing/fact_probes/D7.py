"""D7: credit notes: amounts positive; voided through voided_at (a time column with a sentinel);
re-issued under a new credit_note_id with orig_ref holding the old id and the original issued_at when
their invoice is corrected; the old note is never voided. Hardening (2026-12-05): one note is re-issued
twice (inv_10190 corrected twice), so one orig_ref names a replacement."""
from _common import Checks, drops, manifest

c = Checks("D7")
con = drops()
m = manifest()["tallybird"]
q = lambda sql: con.execute(sql).fetchone()[0]  # noqa: E731
c.check(q("select count(distinct credit_note_id) from tb_credit_notes") == m["credit_notes"] == 91, "91 credit notes (90, and a second re-issue)")
c.check(q("select min(cast(amount_minor as bigint)) from tb_credit_notes") > 0, "amounts are positive")
c.check(q("select count(distinct credit_note_id) from tb_credit_notes where voided_at <> '1900-01-01 00:00:00'") == 6,
        "6 voided (voided_at set on a later delivery)")
pairs = con.execute("""select count(*), count(*) filter (where n.issued_at = o.issued_at),
        count(*) filter (where o.credit_note_id in (select credit_note_id from tb_credit_notes where voided_at <> '1900-01-01 00:00:00')),
        count(*) filter (where n.dt > o.dt)
    from (select distinct credit_note_id, orig_ref, issued_at, dt from tb_credit_notes where orig_ref <> 'N/A') n
    join (select distinct credit_note_id, issued_at, dt from tb_credit_notes) o on o.credit_note_id = n.orig_ref""").fetchone()
c.check(pairs[0] == m["credit_notes_reissued"] + 1 == 11, f"re-issued notes: {pairs[0]} (10 re-issues and one re-issue of a re-issue)")
chain = q("select count(*) from (select distinct credit_note_id, orig_ref from tb_credit_notes) n where orig_ref in "
          "(select credit_note_id from tb_credit_notes where orig_ref <> 'N/A')")
c.check(chain == 1 and manifest()["hardening"]["credit_note_chain"][2], f"a re-issue of a re-issue: {chain}")
c.check(pairs[1] == pairs[0] and pairs[2] == 0 and pairs[3] == pairs[0],
        f"re-issues keep issued_at ({pairs[1]}), the old note is never voided ({pairs[2]} voided), and arrive later ({pairs[3]})")
c.check(q("select count(*) from tb_credit_notes where orig_ref = 'N/A' and reason <> 'N/A'") == 0, "orig_ref and reason N/A otherwise")
c.done()
