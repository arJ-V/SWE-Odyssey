# ADR 0006: the queue name cooldown

Status: accepted

## Context

After a queue is deleted, SQS refuses to create a queue with the same name for 60 seconds. The
emulated account we develop and test against accepts the name at once. Code that only ever ran
there would meet the rule for the first time in production.

## Decision

`tenancy/sqs_cooldown.py` keeps the rule for us. `delete_queue()` deletes the queue and writes a
tombstone parameter (`/tf/tombstones/queues/<queue name>`) holding the time; `create_queue()`
raises `QueueDeletedRecently` while a tombstone for the name is younger than 60 seconds.

All queue creation and deletion in services, tools and handlers goes through these two functions.
`tfctl verify` fails on a direct `create_queue` or `delete_queue` call anywhere else.
