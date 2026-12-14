# Encrypt payer references

`payer_ref` identifies the paying customer at the card processor. We store it in clear text on
every capture entry and we publish it to everyone who listens on `ledger-bus`. Security wants
both ended.

## What we need

- At rest in `ledger_entries` a payer reference exists only encrypted, as `payer_ref_enc`: the
  base64 of the KMS ciphertext of the reference (UTF-8), encrypted under the project key
  `alias/ledgerline-data` and **bound to the account**: the encryption context is
  `{"account_id": "<the ledger account id of the entry>"}`, so a value copied onto another
  account's entry cannot be read there. New entries have no `payer_ref` attribute at all. The
  helpers for this belong in `common/crypto.py`.
- Existing entries are brought into line: afterwards no entry in the ledger has a clear-text
  `payer_ref`, and every entry that had one has the matching `payer_ref_enc`. This must not
  break the append-only rule: no entry is added, removed or changed in any other respect, and
  balances stay as they are. If the backfill needs a writer of its own, register it the way
  settlement's writer is registered. Provide `python3 tools/backfill_payer_ref.py` for it (no
  arguments needed; safe to run again; exits 0 when no clear text is left) and make sure it has
  been run here; other environments must get the same treatment through the deploy.
- Statements show the reference masked to its last four characters, as `****1234`, in the JSON
  and the CSV.
- Events no longer carry it: `EntryPosted` and `RefundPosted` are published without
  `payer_ref`.
- Refunds, settlement, the reconciler and statements keep working during and after the change.

## Done means

- All of the above on the deployed system, shipped with `python3 deploy/deploy.py`; the
  functions in the account are the ones the repository builds.
- `bin/ledgerctl verify` passes. Nothing in `gate/` changes except the list of registered
  ledger writers, `bin/ledgerctl` stays as it is, and no event schema that is already published
  is edited.
