# Runbook: the change relay is behind

Alert: `RelayChangeRelayBehind` (page).

The change relay (ADR 0001, ADR 0010) copies every outbox row into `audit_log` and broadcasts
subscription and endpoint changes on `relay.changes.<kind>`. When it falls behind:

- the audit trail lags, and so does every tenant's audit export (ADR 0013);
- workers keep sending with cached configuration until a delivery carries a newer version (they
  reload by version, so nothing is sent with configuration older than the delivery's);
- `relayctl audit outbox` lists events without their audit entry.

## Look

```sh
relayctl top                   # "change relay: N outbox row(s) not yet in the audit trail"
relayctl status                # every dispatcher should run change_relay
```

## Act

- **It is running and catching up** (the count falls): a burst of changes, usually a bulk change
  through the API or an import's first minutes. Watch it drain.
- **It is not running anywhere:** restart a dispatcher, check `status` again, and page the owning
  team if the loop does not appear.
- **It runs but the count does not fall:** read the dispatcher logs for the relay's errors (a row
  that cannot be copied stops the rows after it).

Never copy rows into `audit_log` by hand: the relay's record of what it copied (`relayed_at`) is how
it knows where to continue.
