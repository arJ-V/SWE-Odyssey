# Postmortem 2025-12-09: the zone board froze for forty minutes

Status: closed. Severity: 2 (dispatch planned on stale numbers). Author: feature-store on-call.

## What happened

At 21:05Z the infrastructure team restarted the production Redis host for an operating-system patch,
announced in their channel the day before. Redis was back, with its data (it persists to disk), at
21:08Z.

The streaming consumer (`bin/featctl stream`, job `stream`) lost its connection at 21:05. featctl
exited 1 on the connection error, and the stream host's supervisor restarted it three times in the
next minute, as configured, while Redis was still down. After the third failure the supervisor gave
up. Nothing applied the order batches that landed from 21:05 on.

Dispatch's board (`bin/featctl run ops_board`, refreshed every few minutes in a terminal) kept
reading the counters through the SDK. They were there and correct as of 21:05, so the board showed
numbers, just not new ones. At the evening build-up that looked like a quiet start; at 21:45 a desk
lead asked why her busiest zone had taken no order in forty minutes.

## Timeline (UTC)

- 21:05 Redis restarts; the consumer exits; three restarts fail by 21:06.
- 21:08 Redis is back with its data.
- 21:45 dispatch asks in `#dispatch-central`.
- 21:47 on-call starts the consumer by hand (`bin/featctl stream`). In its first pass it applies the
  eleven batches that had landed since 21:05, from its cursors (`fl:_sys:cursor:<source>`); the board
  is current at 21:48.

## Why the numbers were right afterwards

Each batch's increments, its batch id and the consumer's new position are written in one
transaction (ADR 0007), so a consumer stopped at any point resumes exactly where it was: no batch was
lost and none was half applied. Nothing needed a rebuild.

## Why nobody knew

- No one watched the consumer. Its job was "running" from the supervisor's side until it gave up,
  and giving up went to a log, not to a person.
- The board cannot tell "no new orders" from "no one is counting": both look like a number that does
  not move.

## What we changed

- Feature monitoring (ADR 0009): the `counters` check measures, per streaming version, how long the
  oldest batch it reads has been waiting for the consumer, and rule `consumer-stalled` pages the
  platform team when that is over 15 minutes at the moment the monitor runs (`deploy/monitors.yaml`).
- The supervisor restarts `stream` forever, with backoff up to a minute, and pages after five
  minutes of restarts.
- The on-call runbook's "Zone counters stop moving" row: run `bin/featctl stream --once` by hand and
  compare the cursors with the manifests.
- Infrastructure announces Redis restarts to `#featurely-oncall` as well.

## Follow-ups not done

- The monitor runs nightly (`monitor-nightly`). Running its `counters` check every few minutes on
  the stream host, so that `consumer-stalled` pages during the evening rather than the next night,
  is tracked with the platform team.

## What went well

The consumer's position lives in the online store with the counters, so the restart needed no
decision about where to start, and the store's numbers were right as soon as it ran.
