- Who carries chargebacks is in the contract clauses legal recorded (`bin/ledgerctl terms show all`),
  worded as each agreement words it. Three merchants' agreements put chargebacks on the platform:
  mer-quayside (`chargebacks: platform_absorbs`), mer-fernway (`dispute_liability: Platform`) and
  mer-tallow (`chargebacks_and_refund_losses: borne by platform ...`). Clauses that mention the
  platform but do not: mer-oakmere's `chargeback_fees` (the platform pays the processor's fee only;
  its dispute fee is 0), mer-hollin's offer that expired on 2025-12-31, mer-ashgrove's notice clause
  ("liability unchanged"), and the payout rails. Record it as data a release step sets.
- The inbox (`bin/ledgerctl disputes inbox`) has duplicates, a `dispute.won` queued before its
  `dispute.opened`, and two test-mode notifications.
- Settlement only moves the transaction types it lists; the refund limit lives on the capture's row;
  statements and the GL export need lines and mappings for new types.
- Finance's reports (`ll-finance-reports`) book every transaction of a day through the GL mapping and refuse a
  day with a type they cannot book; they package the posting rules, so they are deployed again with new types.
