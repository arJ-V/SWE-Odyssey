# Runbook: API keys

Keys are issued, rotated and revoked by staff in the console (`/api/v1/staff/keys`, ADR 0011), or with rake
tasks when the console is unavailable. Every change is in the key log (`api_key_events`) with the actor and a
note. A token is shown once, in the response that creates it; it is stored only as a digest.

## Issue

- Customer key: `POST /staff/customers/:id/keys` `{"key": {"label", "note"}}`.
- Staff key: `POST /staff/keys` `{"key": {"kind": "staff", "label", "note"}}`.
- By rake: `bin/rails 'keys:issue[LABEL,ACCOUNT_CODE]'` (no account code: a staff key).

Labels say where the key lives (`ALD-0001-till-2`), so a rotation later knows what to update. The key works on
the very next request, from any web process.

## Rotate

When a token may have leaked (pasted into a ticket, a till replaced, someone left):
`POST /staff/keys/:id/rotate` `{"note": "why"}` or `bin/rails 'keys:rotate[LABEL,NOTE]'`. The old token stops at
once and the new one is printed once. Send it to the customer through their account manager.

## Revoke

`DELETE /staff/keys/:id` `{"note": "why"}` or `bin/rails 'keys:revoke[LABEL,NOTE]'`. Closing a customer's
account revokes all of its keys (runbook `customer-accounts.md`).

## Who did what

`GET /staff/keys/:id` (the key and its log), `GET /staff/keys/events`, or `bin/rails 'keys:log[LABEL_OR_ACCOUNT_CODE]'`.

## Never

- Never put a token in a ticket, a chat or a log. If one is, rotate it.
- Never copy a key's digest between keys or edit `api_keys` by hand: the key log would no longer explain it.
