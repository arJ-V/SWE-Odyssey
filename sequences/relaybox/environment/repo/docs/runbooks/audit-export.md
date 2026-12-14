# Runbook: a tenant's SIEM stopped acknowledging

Alert: `RelayAuditSinkFailing` (ticket, after 1 h).

`relay-audit-export` ships each tenant's audit trail to its sinks, in seq order, and moves a sink's
acknowledged seq only on a 2xx answer (ADR 0013). A failing sink does not lose anything: the entries
wait.

## Look

```sh
relayctl audit-export sinks --tenant T     # each sink: acknowledged seq, failing or ok
relayctl audit-export show SINK            # last error, last try, how many entries are waiting
relayctl audit-export batches SINK         # the latest batches and what the SIEM answered
```

## Act

- `client_error 401/403`: the SIEM rejects our signature or our token. The customer rotated or
  mistyped the token on their side. Tokens are shown once, so the fix is a new sink: create it with
  `--from beginning` only if they want the whole trail again (usually not), give them the new token,
  then delete the old sink.
- `client_error 413`: their ingest limit is smaller than our batches. Lower
  `RELAY_AUDIT_EXPORT_BATCH` only for a short while; ask the customer to raise their limit.
- `server_error` or `transport_error`: their SIEM is down or unreachable. It is retried with backoff
  (at most every 10 minutes). Tell the tenant's security contact (`relayctl tenants show T`).

## Nothing ships for any sink

`relay-audit-export` is not running, or no instance holds the `audit_export` lease
(docs/runbooks/singletons.md). Or the change relay is behind, so there is nothing new in `audit_log`
(docs/runbooks/change-relay.md).

## Do not

- Move a sink's acknowledged seq by hand to "skip" entries. The customer's trail would have a hole
  they cannot see.
