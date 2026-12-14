- `shipments.v1` belongs to the WMS team: declare it in `topics/topics.yaml` with `managed: false`
  and its owner, so a deploy never touches it, and read it through a reader schema of ours in
  `schemas/consumers/`, checked against every version they registered
  (`streamctl check-schemas --reader`).
- The kickoff note in `docs/integrations/` is the WMS's v1. The registry has three versions of
  `shipments.v1-value` (`streamctl schemas show shipments.v1-value --versions`), and records of
  every version are on the topic. From v2 (2026-10-20 09:00 UTC) the WMS no longer fills `weight`
  and carries the parcel's weight another way; read what the registry says about it, and check
  decoded records (`streamctl inspect shipments.v1 --decode`) across the topic, not only the
  request's example, before converting to grams.
- The WMS re-sent 1,906 events on 3 November (same `shipment_id` and `event_seq`, new offsets): a
  shipment's status is its event with the highest `event_seq`.
- A new group starts at the beginning of the topic; the house runner, idempotent sinks, the
  dead-letter registry (`deploy/dlq.yaml`) and `internal/verifysink` specs are the patterns.
- `streamctl schemas diff shipments.v1-value@1 shipments.v1-value@2` shows a registered version's changes field by field, with whether each version can read the other's data; a reader file (`schemas/consumers/...avsc`) can be one side of the diff.
