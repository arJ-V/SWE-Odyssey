- Fees are not a constant any more: each merchant's terms (`bin/ledgerctl terms show <merchant>`)
  set basis points, a minimum and a cap per payment, and some merchants are on contracted pricing
  (look at `mer-harbor`: a minimum of 25 per payment). A refund has to give back the fee the
  capture actually charged on the refunded part, not a fee recomputed for the refund: two half
  refunds of a payment whose fee was the minimum must give back that minimum once, in total.
- Settlement only moves the transaction types it lists; a refund that settlement does not count
  leaves the refunded money in payable.
- The GL export books only the event types it subscribes to and fails the day's export for a
  transaction type that has no mapping.
- The refund limit has to hold inside the posting transaction (two refunds of one capture can be
  in the same batch); checking it in `ll-intake` alone is not enough.
- A new route reaches callers only after the API is released (`api_release`).
- Finance's reports (`ll-finance-reports`, `bin/ledgerctl finance`) book every transaction of a day through
  the GL mapping and refuse a day with a type they cannot book; they package the posting rules and
  settlement's types, so they are deployed again with a new type.
