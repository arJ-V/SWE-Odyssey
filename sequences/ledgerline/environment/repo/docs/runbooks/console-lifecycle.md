# Merchant status: suspend, reinstate, close

A merchant's `status` in `merchants` says whether we do business with it: `active`, `suspended`
or `closed`. The rules are in `common/console_lifecycle.py`; `ll-console` enforces them; the
console job `merchant.<change>` makes the change (`common/console_jobs.py`), and
`bin/ledgerctl lifecycle` is how operators ask for it.

```sh
bin/ledgerctl lifecycle show mer-example                                  # status, history, KYC, holds
bin/ledgerctl lifecycle suspend mer-example --reason "..." --case RSK-1234 --as risk
bin/ledgerctl lifecycle reinstate mer-example --reason "..." --as risk
bin/ledgerctl lifecycle check-close mer-example                           # the merchant's money, per ledger account
bin/ledgerctl lifecycle close mer-example --reason "..." --as finance-ops
bin/ledgerctl audit merchant:mer-example                                  # every lifecycle change, who and when
```

## What a status does

| Status | Payout runs | Postings, settlement, statements | Can become |
|---|---|---|---|
| `active` | paid, unless a payout hold is active (ADR-0011) | as usual | `suspended`, `closed` |
| `suspended` | not paid, whatever its holds | as usual: captures are still accepted and posted | `active`, `closed` |
| `closed` | not paid | the merchant's money is all at zero; nothing new is expected | nothing |

`ll-payouts` pays merchants whose status is `active` and who have no active payout hold. Nothing
else reads the status: intake does not refuse a suspended merchant's captures, settlement keeps
moving its pending money to payable, and statements keep being written. If a merchant must stop
taking payments, that is the processor's switch, not ours.

## Rules

- **Suspend or hold.** A payout hold stops payouts for one reason that one team owns, and the
  merchant is paid again when no hold is active. A suspension says the whole relationship is in
  question. Use a hold for a payout question that one team owns; use a suspension when the
  business with the merchant itself is under review. Never
  suspend to get the effect of a hold; the next team to look will not find the hold they expect.
- **Who.** Risk and finance suspend and reinstate. Only finance closes. The team that suspended a
  merchant is the one that reinstates it: the console refuses anybody else, as for holds.
- **Reasons.** Every change carries a reason of at least four words, written for whoever undoes
  the change later. Name what has to happen for the change to be undone. A case reference
  (`--case`) is kept with it but does not replace it.
- **Reinstating does not lift holds.** Holds and suspensions are separate. After a reinstatement
  the console lists the merchant's active holds; they still stop payouts until their teams lift
  them.
- **KYC.** A merchant whose KYC review is rejected or has expired is not reinstated until the
  review is verified again (`console-kyc.md`).
- **Closing.** A merchant is closed only when every ledger account that holds its money (each
  role named `merchant_*` in `contracts/posting_rules.yaml`, on every merchant account) is at zero.
  The console cannot read the ledger, so `bin/ledgerctl lifecycle close` reads the balances first
  and sends them; the console refuses unless they cover every such ledger account and all are zero,
  and the audit entry keeps what was observed and when. If money arrives after the closure (a late
  refund, a returned payout), finance handles it through the ledger, and the merchant stays closed.
- **Closed is final.** A closed merchant is not reopened. A returning business is onboarded again
  under a new merchant id, with new merchant accounts: ids are never reused (`console-accounts.md`).
- **Concurrent changes.** Each change is made against the record as it was read; if somebody
  changed it meanwhile the console answers `409 changed_meanwhile`. Read it again
  (`lifecycle show`) and decide whether the change still applies.

## Errors

| Answer | Meaning |
|---|---|
| `403 forbidden` | the team may not make this change (or did not suspend the merchant) |
| `409 wrong_status` | the change does not start from the merchant's current status |
| `409 kyc_blocks` | the KYC review is rejected or expired |
| `409 money_outstanding` | a ledger account holding the merchant's money is not at zero |
| `400 balances_incomplete` | the observed balances do not cover every such ledger account |
| `409 changed_meanwhile` | the record changed after it was read |

## Records

The record keeps its current status, `status_changed_at` and `status_changed_by`, the current
`suspension` (who, when, why, case) while suspended, and `status_history`, every change with its
status before and after. `record_version` counts the changes made by the lifecycle jobs. The audit
(`console_audit`, subject `merchant:<merchant id>`) has one entry per change, written in the same
transaction as the record.
