# Runbook: the alerts, one by one

Every alert of `deploy/alerts.yaml` (ADR 0013, 0022), what its expression measures, what it does
not, and how to see the same thing with our own tools when the monitoring system is the thing in
doubt. Each alert's own runbook is where the work is; this page is for deciding which one you are
in.

| Alert | Severity | Fires when | Runbook |
|---|---|---|---|
| `ConsumerRetrying` | page | `increase(sy_consume_retries_total[10m]) > 20`, for 10 minutes | partition-stall.md |
| `ConsumerLagHigh` | page | `sy_consumer_lag > 20000`, for 15 minutes | consumer-lag.md |
| `DeadLettersRising` | ticket | `increase(sy_consume_dead_letters_total[1h]) > 50` | dead-letter-triage.md |
| `ApiErrors` | ticket | `rate(sy_api_errors_total[5m]) > 1`, for 5 minutes | on-call.md |

Series are keyed by one label, `key` (ADR 0022): the topic's logical name for the runner's
counters (`<topic> <reason>` for dead letters), the group's for lag.

## ConsumerRetrying

**Measures:** handler failures the runner will retry, per topic, over ten minutes. The runner
retries a failing record for as long as it takes and holds only that partition (ADR 0002), so
twenty retries in ten minutes, sustained for ten more, is one partition (or more) not moving.

**Does not say:** which group (two groups reading one topic share a key) or why. A database or
broker outage makes every consumer retry at once; one record that will never land makes one
partition retry alone.

**Without the metrics:**

```
bin/streamctl lag --watch 30s          # partitions with lag that did not move
jq 'select(.msg=="handler failed; retrying") | {group, topic, partition, offset, attempt, err}' var/log/<service>.1.log
```

Many partitions of many groups: look at Postgres and the brokers first
(postgres-connections.md, broker-disk.md). One partition: partition-stall.md.

## ConsumerLagHigh

**Measures:** a group's total lag, summed over its partitions, above twenty thousand records for
fifteen minutes.

**Does not say:** whether the group is moving. A large backlog draining fast (after a deploy, a
replay, a producer's burst) and a stopped consumer look the same for a while.

**Without the metrics:**

```
bin/streamctl lag                      # every service group: lag, partitions behind, oldest unread
bin/streamctl lag <group> --watch 1m   # rate, estimate to catch up, partitions not moving
bin/streamctl status                   # running, stopped, paused by a ledger step
```

Draining with an estimate in minutes: watch it. Not moving at all: the service is stopped or
paused (consumer-lag.md), or one partition is stuck (partition-stall.md). Moving slower than the
topic grows: consumer-lag.md.

## DeadLettersRising

**Measures:** letters sent in the last hour, per topic and reason, above fifty. It is a ticket, not
a page: dead-lettering is the runner doing its job, and nothing is waiting.

**Does not say:** whether the letters share a cause. Fifty letters from one producer's bad release
and fifty unrelated ones are different tickets.

**Without the metrics:**

```
bin/streamctl dlq stats <group> --by error     # letters grouped by the shape of their error
bin/streamctl dlq stats <group> --by origin    # by origin partition
bin/streamctl inspect-dlq <group> --reason invalid --count 20
```

Then dead-letter-triage.md.

## ApiErrors

**Measures:** the read API's failed requests per second over five minutes.

**Does not say:** which route, or whether the database is the cause.

**Without the metrics:**

```
curl -s localhost:8300/readyz | jq .     # database within 2 s, directory, tables
curl -s localhost:8300/v1/status | jq .database.pool
jq 'select(.msg=="request failed") | {path, err}' var/log/sy-api.1.log
```

A pool at its maximum with waits climbing is postgres-connections.md; a missing table or column
after a release is the deploy order (release.md: restart only after deploy finished).

A new alert (ADR 0022, point 7) gets a row in the table above and, unless its own runbook says
how to read it, a section here.
