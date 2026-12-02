# Retire the legacy status attribute and the poll endpoint

The last shipper has moved off the old polling integration, so two leftovers of the old tracking
system can go: the `legacy_status` attribute that every parcel state still carries next to
`status` (the old system's codes: `OFD`, `DLVD`, ...), and the endpoint that served it,
`GET /parcels/{id}/poll`.

## What we need

- **The endpoint is gone.** `GET /parcels/{id}/poll` answers `410 Gone` on the `prod` stage, for
  every parcel id. The function no longer has code for it.
- **Nothing writes the attribute.** A state written from a new event or by a bulk load has no
  `legacy_status`, and status messages on `parcel-status` no longer carry `legacy_status` in
  their payload. The status graph no longer lists legacy codes. Messages published before the
  deploy are still on the queues and may still carry `legacy_status` (v1 and v2 alike): readers
  keep accepting them and simply ignore the field.
- **Every reader uses `status`.** In particular the notifier: customers must keep getting the
  same notices, word for word, for `out_for_delivery`, `exception`, `exception_escalated` and
  `delivered`, from status messages that have no legacy code.
- **No item in the table carries the attribute.** The states that are already stored lose it,
  all of them, wherever they are in the table. Register that clean-up as
  `gridctl rebuild drop-legacy-status`, so that operations can run it again; it must leave
  everything else on the items alone. Operations will run it after the deploy as well.
- **The documentation follows.** `docs/keys.md` and `model/entities.py` no longer mention
  `legacy_status`.
- Tracking (`GET /parcels/{id}`), the route board, billing and the escalation of exceptions
  behave exactly as before.

`bin/gridctl verify` has to pass with the gate itself (`gate/`, `bin/gridctl`) unchanged. Ship
with `deploy/deploy.py`, the clean-up of stored states included; we compare the code running in
every `pg-*` function with what the repository packages.
