# ADR 0004: Event time and windows

Status: accepted (2025-11). Changelog at the end.

## Context

Records arrive late, in bursts and out of order: a till that lost its connection uploads an
hour of sales at once, a consumer catching up reads a week in seconds, a replay reads the past
again. Anything computed from "now" or from when the broker received a record changes with how
and when it was read. Finance needs figures that do not.

## Decision

1. **An event's time is its payload's `occurred_at`**, in UTC, as the producer's contract
   defines it. Never the broker timestamp (when the broker received the record) and never the
   clock of the process reading it. `pkg/eventtime` is where event time is computed.
2. **Store-local days.** A store's day runs from local midnight to local midnight in the store's
   time zone (`pkg/stores`, from the stores table). Daily figures (`store_daily_totals`, the
   finance export) are by store-local day: `eventtime.DayOf(occurredAt, zone)`.
3. **Watermarks are per partition.** The watermark of a partition is the highest event time seen
   on it so far. Ordering across partitions is never assumed.
4. **Windows close on the watermark.** A window `[t, t + size)` of a partition closes when the
   partition's watermark reaches `t + size + grace`. A record whose window has closed is late: it
   does not change the window's figures, and goes to the consumer's dead letters with reason
   `late` (ADR 0003), never redriven.
5. **Grace is configuration**: `deploy/pipelines.yaml`, `grace: 120s`, per window if needed. It is
   sized for normal delivery jitter; it is not a tool for absorbing outages.

## Gate

`C1-time`: in consumer code (cmd/sy-*, internal/ sinks, pkg/eventtime) no `time.Now` or
`time.Since`, and no record `Timestamp` read.

## Changelog

- 2025-11: first version (points 1-3).
- 2026-04: windows and grace (points 4-5).
