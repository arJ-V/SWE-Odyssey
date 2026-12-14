- On 2026-11-24 the shop added `invoices.payment_terms_days int NOT NULL DEFAULT 30` (catalog-only:
  no existing row streamed a value) and `invoices.billing_contact_email` (personal: redact).
- The same day it added `support_tickets.contact_phone` (E.164), copied `requester_phone` into it,
  and then dropped `requester_phone`: not a rename (a new column). Since then the warehouse's
  `requester_phone` is stale, and three consumers read it: `marts.support_contacts`, the
  `helpdesk-sla` export and the dq rule `support_phone_hash_format`; `marts.ticket_backlog` and
  `marts.channel_mix` read it through the contact report (`cdcctl marts consumers
  raw.support_tickets --column requester_phone`). Keep the warehouse column and
  feed it from `contact_phone` (hashed as `phone`, `e164-v1`), then backfill existing rows.
- The base bridge drops source columns the warehouse does not have (`cdcctl status` lists them).
