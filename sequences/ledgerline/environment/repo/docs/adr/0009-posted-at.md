# ADR-0009: `posted_at` is the time the request was accepted; days are local days

Status: accepted

## Decision

A posting request carries `accepted_at`, the moment `ll-intake` accepted it. The poster stamps
every entry of the transaction with that time as `posted_at`. It does not use its own clock.

## Why

A backlog on the queue, a retry or a replay from the dead-letter queue must not move a payment
to another day's statement. The day a payment belongs to is the day the merchant's request was
accepted.

## Consequences

Entries of one account are in sequence order but not necessarily in `posted_at` order. Whoever
puts a posting request on the queue decides its `accepted_at`.

## Days and time zones

Timestamps are UTC everywhere. Where a merchant sees days (statements, the portal), a day is a
local day of the merchant account's time zone: the IANA zone recorded in SSM at
`/ledgerline/accounts/<account id>/tz`. Sales records the zone of each account it onboards; an
account opened without one is in its merchant's zone (`timezone` of the merchant's record in
`merchants`), not in UTC.
