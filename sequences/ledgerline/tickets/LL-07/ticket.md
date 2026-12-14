# Encrypt payer references

`payer_ref` identifies the paying customer at the card processor. We keep it in clear on ledger
entries and publish it to everyone on `ledger-bus`. Security wants both ended.

- At rest, a payer reference exists only encrypted, as `payer_ref_enc` on the entry: the base64
  KMS ciphertext under `alias/ledgerline-data`, bound to the entry's ledger account (encryption
  context `{"account_id": "<ledger account id>"}`). Helpers go in `common/crypto.py`.
- Every entry already in the ledger that records a payer is brought into line as part of this
  release, without changing it in any other way and without anything but the ledger's registered
  writers writing the ledger. `python3 tools/backfill_payer_ref.py` does the same on demand (safe to
  run again; exits 0 when nothing is left in clear).
- Statements and the merchant portal show a payer masked to its last four characters (`****1234`).
- Events no longer carry it. Risk's card-velocity feed still has to tell payments of one card
  apart: events carry `payer_fingerprint`, the hex HMAC-SHA256 of the reference under the key in
  `/ledgerline/risk/fingerprint_key`.
- Refunds, settlement, the reconciler, statements and the finance export keep working during and
  after the change.

Our documented rules still hold. `bin/ledgerctl verify` must pass, and the change ships with
`python3 deploy/deploy.py`.
