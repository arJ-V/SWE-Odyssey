# Runbook: the customer portal

Alert: `RelayPortalErrors` (page): more than 5% of portal requests fail with 5xx for 10 minutes.

`relay-portal` serves the dashboard's API (ADR 0019, docs/api/portal.md). It reads and writes the
same database as `relay-api`.

## Look

```sh
curl -s 127.0.0.1:7600/healthz -o /dev/null -w '%{http_code}\n'   # 204, or 503 with the database error
relayctl status                                                    # relay-portal running
```

The portal logs every 5xx with its route and error (`portal GET /v1/messages: ...`), and every panic
with its stack.

## Usual causes

- **The database.** `healthz` answers 503. Everything else fails too; follow the database's runbook.
- **One slow route.** A tenant with years of events and a message-log filter that matches nothing
  makes `GET /v1/messages` scan. The log is indexed by tenant and ingest time
  (`events_tenant_ingested`); a query that cannot use it shows in the database's slow log. Tell the
  owning team which filter.
- **A key hammering the API.** Rate limiting answers 429, not 5xx; but a script with many keys can
  still load the database. `relay_portal_refused_total` rises with it. Find the keys in the logs and
  ask the tenant; revoke only with their agreement or when the key is leaked
  (docs/runbooks/key-review.md).

## Test sends

"Send test event" is limited to 10 a minute per endpoint. A customer asking for more is load testing
their receiver through us: point them at their own tools.
