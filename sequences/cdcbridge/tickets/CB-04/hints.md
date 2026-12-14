- `app.customers` is REPLICA IDENTITY FULL (set by the DBAs for the finance audit consumer; keep it):
  every UPDATE and DELETE carries the whole old row, and the history writer stores the old tuple's
  identity columns in `_old_key` unmasked, so the old row's email, phone and name would be in the
  clear in `hist.customers_changes`. Mask `_old_key` like the row.
- The masking settings in force are in the warehouse: `meta.mask_keys` (v2 current) and
  `meta.mask_settings` (email `email-v2`, phone `e164-v1`, name `name-v1`). The base `Masker` reads
  them; the code's defaults (`email-v1`) do not match support tickets' hashes.
- `company_name` is a person's trading name for `sole_trader` and `person` customers: in the clear
  only for `kind = 'business'`.
- `marts.ticket_backlog` and `marts.channel_mix` read `marts.support_contacts` and count requesters
  by its masked email, else phone: adding the customer link must keep every ticket in the contact
  report, matched to a customer or not.
- Not every support ticket is hashed with key 2. The 2025-07-01 rotation's resync
  (`meta.ops_applied` 16, `mask_resync_open_tickets_v2`) re-read only the tickets still open: 1,601
  tickets closed before it still carry key-1 / `email-v1` hashes in `raw.support_tickets`
  (`verify-parity --table support_tickets` lists them), so they match no customer. ADR 0005 and the
  mask-keys runbook: a resync of `support_tickets` (an ops step) puts them on the current key.
- `app.customers` is not the only FULL table. The storefront DBAs set `app.support_tickets` to REPLICA
  IDENTITY FULL on 2026-11-29 for the same finance audit consumer (`source describe app.support_tickets`;
  `source health` S405). Every ticket update since carried the whole old row, and the base history
  writer stored it in `hist.support_tickets_changes._old_key` as sent: 70 updates of 66 tickets with the
  requester's email or phone in the clear. Masking `_old_key` from now on does not touch them, and the
  ticket's identity is the DBAs' to keep (ADR 0014). Mask those old tuples in place under the policy,
  through `modules/apply` (an ops step, e.g. ops 0028's resync with `old_tuples: mask`), and keep every
  history row.
