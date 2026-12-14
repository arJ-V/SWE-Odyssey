# Runbook: receivers and the clock in development

Customers' endpoints are their own servers; what we know of them is what relaybox records
(attempts, answers, `relayctl deliveries show`). To try things, point an endpoint at the
development receiver, `relay-mockrx`: `http://127.0.0.1:9090/rx/<endpoint key>`. `relayctl up`
starts it (it is `dev_only`). `relayctl dev seed` adds a development tenant, `t-dev`, with two
endpoints on it (`db/seed/dev/`: keys `dev-orders` and `dev-slow`). The receiver answers 200 to
anything not scripted and records every request.

## Scripting answers

```sh
# the next three requests to this key get 503, then 200 again
relayctl mock-receiver script dev-orders --status 503,503,503
# 429 with Retry-After (seconds, or an HTTP date), then 200
relayctl mock-receiver script dev-orders --status 429 --retry-after 120
# only for one event type; every request of it, forever
relayctl mock-receiver script dev-orders --event-type invoice.paid --then 422
# slow answers, or dropped connections
relayctl mock-receiver script dev-orders --status 200 --delay 6s
relayctl mock-receiver script dev-orders --status 0 --drop
# anything else: the answers as JSON
relayctl mock-receiver script dev-orders --responses '[{"status": 503}, {"drop": true}]'
```

A script replaces the previous one for the same key (and event type). `relayctl mock-receiver clear
[key]` removes scripts and recorded requests.

## Reading what arrived

```sh
relayctl mock-receiver requests dev-orders          # in arrival order: attempt, answer, delivery
relayctl mock-receiver requests dev-orders --json   # with headers and bodies
relayctl verify-trace <delivery id>                    # check the signatures with the customer SDK
```

## Moving time

Retries, cooldowns and windows run on the platform clock (ADR 0007), which moves only when you move
it:

```sh
relayctl clock show
relayctl clock advance 90s         # also 30m, 6h, 2d, 1d12h
```

A retry is due when the clock reaches its `next_attempt_at` (`relayctl deliveries show <id>`); the
sweep sends it within a second of the advance.

## Sending events

```sh
relayctl emit --tenant t-dev --type order.created --data '{"order": "o-1"}' --count 3
```
