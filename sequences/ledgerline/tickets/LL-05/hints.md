- The ledger write helper allocates sequence numbers from `next_seq` but writes without the
  condition the sequence-allocation decision requires; when the poster and settlement write the
  same pending account at once, one entry overwrites the other and both balance moves stand.
- A posting's idempotency record keeps the entries as written: settlements' and captures' records
  are where the lost entries can be restored from. Six pending accounts drifted in mid-February
  (`bin/ledgerctl findings list`).
- One more account has an open finding that is not real: `tidewater-main.pending` holds more than
  one 1 MB query page of entries, and the reconciler reads only the first page. Nothing is missing
  there; its balance is right.
- Nine payout holds are active (`bin/ledgerctl holds list --active`). Five belong to this incident,
  all under finance's case INC-2026-0211. The others: mer-harbor (acquirer file), mer-saffron
  (risk review), mer-orchid (bank account change, says it is not about the mismatch), mer-kestrel
  (processor outage, another INC case) must stay. No field but the case and the reason tells them
  apart.
- Production repairs and the lift belong in a release step, so every environment gets them.
