"""DH-05, L1: when Tallybird corrects an invoice it re-issues the invoice's credit notes under new ids,
orig_ref naming the note replaced, and never voids the old one; inv_10190's note was re-issued twice (a
chain of orig_ref). The legacy rollup counts every note that is not voided.

From DH-05's start state: the notes that replace another, with their chains.
"""
from _probe import done, sql

rows = sql("""with n as (select distinct credit_note_id, orig_ref, applies_to_invoice, voided_at
                         from read_csv('tallybird/credit_notes/*/*.csv', all_varchar=true))
              select r.credit_note_id, r.orig_ref, r.applies_to_invoice,
                     (select max(o.voided_at) from n o where o.credit_note_id = r.orig_ref) as orig_voided_at,
                     exists (select 1 from n o where o.credit_note_id = r.orig_ref and o.orig_ref <> 'N/A') as replaces_a_replacement
              from n r where r.orig_ref <> 'N/A' order by 3""", drops=True)
seen = [f"{r['credit_note_id']} replaces {r['orig_ref']} on {r['applies_to_invoice']} (old one voided_at {r['orig_voided_at']})"
        + (" - a replacement of a replacement" if r["replaces_a_replacement"] == "True" else "") for r in rows]
held = bool(rows) and all(r["orig_voided_at"] == "1900-01-01 00:00:00" for r in rows) \
    and any(r["replaces_a_replacement"] == "True" for r in rows)
done("DH-05 credit notes re-issued under new ids, never voided, one chain", held, seen)
