# Merchant webhooks

`ll-webhooks` (`services/webhooks/`) tells merchants' systems what happened to their money, as
signed HTTP calls. It is fed by rule `ll-webhooks-events` on `ledger-bus` and reads each event as
every consumer does (`common/events.parse`, ADR-0004).

## Topics

`contracts/webhooks/topics.yaml` says which ledger event makes which topic and which of the event's
fields the payload carries (`ledgerctl webhooks topics` lists them). The payload's fields are copied
from the event as its producer published it; nothing is looked up or added. Changing what an event
carries is therefore a change to the webhooks too: `ledgerctl webhooks check` compares the contract
with the event catalog, and a delivery whose event lacks a field the topic sends is recorded as
`incomplete` and not sent. A new topic reaches merchants once the `webhooks` component is deployed
(the events rule is made from the contract).

```json
{"id": "evt_3f0c...", "object": "event", "topic": "payout.sent", "created": "2027-04-12T06:00:05Z",
 "merchant_id": "mer-example", "format": 1,
 "data": {"txn_ref": "pay_...", "account_id": "example-main", "amount": 48250, "rail": "bank", "run_id": "...",
          "posted_at": "2027-04-12T06:00:02Z"}}
```

The envelope is `contracts/webhooks/envelope.schema.json`. `id` is the same for the same topic about
the same object, so an event the bus delivers twice is one webhook event.

## Endpoints

An endpoint belongs to one merchant and subscribes to topics. `https` endpoints are called (POST,
2xx within `timeout_seconds` is success; redirects are not followed); `http` only for the contract's
`development_hosts`, and never a private or internal address. `pull` endpoints are never called:
their deliveries wait until fetched and acknowledged, for merchants whose systems take no inbound
calls. Support and onboarding (`managed_by`) register and change endpoints for the merchant.

## Signatures

```
Ledgerline-Signature: t=1807000000,v1=5257a8...[,v1=...]
```

Each `v1` is the hex HMAC-SHA256 of `<t>.<body>` under one of the endpoint's secrets (`whsec_...`,
kept in SSM). After `rotate` the previous secret also signs for `rotation_overlap_hours`. Every
attempt is signed afresh. Receivers verify with `ledgerline_client.webhooks.verify` (five minutes'
tolerance), answer 2xx quickly, and keep the event ids they handled: delivery is at least once and in
no particular order. `Ledgerline-Event-Id`, `Ledgerline-Topic` and `Ledgerline-Delivery`
(`<delivery id>;attempt=<n>`) come with every attempt.

## Retries

A failed attempt is tried again after the contract's `retry_after_minutes` (rule `ll-webhooks-retry`
runs every five minutes); after the last, the delivery is `failed` and keeps its body for `webhooks
redeliver`. An endpoint whose every attempt has failed for `disable_after_days` is disabled, with the
reason in its history; enabling it again does not resend what failed meanwhile. Delivered bodies are
not kept, only their SHA-256; delivery rows expire after `keep_days`.

## Operating webhooks

`ledgerctl webhooks` (`bin/ledgerctl.d/webhooks.py`): `register`, `disable`, `enable`, `rotate`,
`reveal` and `redeliver` act as a team and are refused for teams outside `managed_by`; `endpoints`,
`show` and `deliveries` read; `pull ENDPOINT --ack` fetches a pull endpoint's deliveries, verifies
them with the client library and acknowledges what verified. Secrets are printed only by
`register`, `rotate` and `reveal`, and every reveal is kept in the endpoint's history.
