# ADR-0025: Merchant webhooks

Status: accepted (2025-09)

## Context

Merchants polled the portal to learn that a payment was captured or a payout sent, and asked for
notifications.

## Decision

- `ll-webhooks` reads `ledger-bus` and sends merchants signed HTTPS requests, or keeps them for
  merchants that pull. Topics and the fields each sends are a contract,
  `contracts/webhooks/topics.yaml`, checked against the event catalog (ADR-0004).
- A payload is made only of fields the contract lists, copied from the event. An event missing a
  listed field makes an `incomplete` delivery that is never sent.
- One delivery per event and endpoint, whatever the bus repeats. Every change of a delivery is
  conditional on its `record_version`, so no attempt is sent twice.
- Delivery is at least once. Each attempt is signed with HMAC-SHA256 under the endpoint's secrets
  (SSM SecureString, an overlap after rotation) and carries the event id for the merchant to
  deduplicate (`clients/python/ledgerline_client/webhooks.py`).
- A delivered body is dropped; its digest is kept.

## Consequences

A change to an event that drops a field a topic sends is a change to the contract too. Support and
onboarding manage endpoints; a merchant's endpoints get that merchant's events only.
