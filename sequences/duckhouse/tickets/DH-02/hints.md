- When Tallybird corrects an invoice it sends the whole invoice again with a higher `_revision`, and every
  line of the new revision gets a new `line_id`; the new revision may have fewer lines than the old one,
  and it may be `void`, in which case its lines still carry their amounts. Only the latest revision
  counts, and nothing of it when it is void. `line_no` is a line's position within its revision.
- Tallybird sometimes delivers the same day again, three days later, into the same partition as a
  second batch; an old revision can also arrive again after a newer one.
- The close: finance's signed numbers include the adjustments booked at each close. For every account,
  the adjustment booked into the first open month must equal what we compute today for the closed months
  minus what was signed for them; the close's test checks exactly that.
- Since 17 August 2026 Tallybird sends VAT lines with `kind = 'vat'` (not `tax`) for customers in VAT
  countries; VAT is tax and stays out of revenue. The closed months August and September were signed with
  that VAT in them, so leaving it out books a negative adjustment into October.
- Since 7 September 2026 Tallybird also bills the seats a per-seat customer added during a period as their
  own lines, `kind = 'addon'`. They are revenue (finance's closes include them): only tax is left out, so
  `kind not in ('tax', 'vat')`, not a list of the kinds the vendor note names.
- Receivables (AR aging, the allowance, deferred revenue: `models/marts/receivables/`) read invoice lines only
  through `int_revenue__lines` (ADR 0011): a corrected invoice must count once there too.
