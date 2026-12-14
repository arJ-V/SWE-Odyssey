# Capacity

Numbers measured on the staging system (8 vCPU database, 4 vCPU per process host), with receivers
answering in about 50 ms. Use them for planning, not as guarantees.

## Where the limits are

| Part | Handles | Grows with |
|---|---|---|
| relay-api | ~2,500 `Ingest` calls/s per process | producers' rate; add processes behind the balancer |
| fan-out | ~8,000 deliveries/s | subscriptions per event × events/s |
| dispatcher | `RELAY_MAX_IN_FLIGHT` per process; ~1,200 dispatches/s per process at 50 ms receivers | receivers' latency |
| relay-worker | `RELAY_WORKER_GOROUTINES` × receivers' rate | receivers' latency |
| Postgres | the write rate of deliveries, attempts and the log | everything above |

The dispatcher's throughput is bounded by in-flight capacity divided by receivers' latency: 64 in
flight at 50 ms is 1,280 a second; at 2 s (receivers timing out) it is 32 a second. A slow receiver
costs throughput, which is why the breaker and the per-tenant shares exist (ADR 0002, ADR 0004).

## Scaling out

- **relay-api, relay-worker:** stateless; add replicas in `deploy/services.yaml`.
- **relay-dispatcher:** every loop must be safe in several processes before you add one (ADR 0010):
  a loop that only one process may run takes a lease. Check `relayctl status` after the change:
  every process should list every loop it is meant to run.
- **relay-portal:** stateless; its rate limits are per process.
- **relay-jobs, relay-meter, relay-audit-export:** one process does the work under a lease; more
  replicas are standbys, not more throughput.

## Database growth

Per million deliveries, roughly:

| Table | Rows | Size |
|---|---|---|
| `deliveries` | 1M | 450 MB with indexes |
| `delivery_attempts` | 1.1-1.6M | 300 MB |
| `dispatch_log` | 1.1-1.6M | 180 MB |
| `events` | depends on fan-out | payload size × events |
| `audit_log` | per change, not per delivery | small |

Deliveries, attempts and the dispatch log are kept indefinitely today. Moving rows older than 13
months to cold storage is planned work; until then, size the database for the whole history.

## Soak testing

`tools/loadgen` ingests synthetic events for named tenants at given rates (one tenant skewed to
stand for a large customer) and reports latency. Run it against staging only, with tenants made for
it, and watch `relayctl top` and `relayctl fairness-report` while it runs.
