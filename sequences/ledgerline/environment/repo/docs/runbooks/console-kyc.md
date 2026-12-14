# KYC reviews in the console

Onboarding collects a merchant's documents, risk reviews them. The console records where each
merchant's review is, under `kyc` on its record in `merchants` (`common/console_kyc.py`), through
the console job `kyc.move`. The documents themselves stay in onboarding's document store; the
console keeps their kind and dates.

```sh
bin/ledgerctl kyc show mer-example
bin/ledgerctl kyc request mer-example --as onboarding
bin/ledgerctl kyc submitted mer-example --document company_registration:2026-01-08 \
    --document director_identity:2026-01-08:2028-09-30 --document bank_account:2026-01-13 --as onboarding
bin/ledgerctl kyc review mer-example --as risk
bin/ledgerctl kyc verify mer-example --as risk
bin/ledgerctl kyc reject mer-example --note "..." --as risk
bin/ledgerctl kyc due --within 60                    # reviews that expire within 60 days, or have expired
bin/ledgerctl kyc summary                            # merchants per state
```

## States

```
(none) ──request──▶ requested ──submitted──▶ submitted ──review──▶ in_review ──verify──▶ verified
                        ▲                        │                    │  └──reject──▶ rejected
                        └────────request─────────┴────────────────────┴───────────────────┘
```

| State | Meaning | Moved there by |
|---|---|---|
| `requested` | the merchant has been asked for documents | onboarding, risk |
| `submitted` | the documents arrived; their kinds and dates are recorded | onboarding, support |
| `in_review` | risk is reviewing | risk |
| `verified` | accepted; valid until `expires_on` | risk |
| `rejected` | not accepted; the note says why | risk |
| `expired` | a verified review past its `expires_on` (never stored: derived from the date) | nobody |
| `unrecorded` | the console has no review for the merchant | nobody |

## Rules

- **Documents by channel.** A sales merchant sends `company_registration`, `director_identity`
  and `bank_account`; a self-serve merchant also `proof_of_address`. A submission that lacks one
  is refused (`documents_missing`). Every document has the day it was received and, when it has
  one, the day it expires.
- **Validity.** A verified review is valid for three years, or until the first of its documents
  expires, whichever is sooner. `kyc due` is the re-verification queue: start the next review
  (`request`) well before the date.
- **Going back.** Sending a review back to `requested` from a later state, or rejecting it, needs
  a note: the merchant is told what is missing.
- **What a review blocks.** A rejected or expired review stops the merchant from being reinstated
  after a suspension and from opening new merchant accounts. It does not stop postings or
  payouts by itself: if the merchant must not be paid, risk suspends it or places a hold, and says
  why.
- **No review recorded** (`unrecorded`) blocks nothing. Onboarding records a review when the
  merchant is next asked for documents.

## Records

`kyc` holds `state`, `updated_at`, `updated_by`, the `documents` of the last submission,
`verified_at` and `expires_on` (verified), `rejected_at` (rejected), and `history`, every move
with its note. Each move is also an audit entry (`merchant:<merchant id>`, action `kyc.<state>`),
written in the same transaction.
