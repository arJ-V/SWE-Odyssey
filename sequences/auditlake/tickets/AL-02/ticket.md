# Data export events

Compliance wants every data export on record. Today nothing is logged when an administrator
exports customer data or downloads an invoice archive.

## What we need

A new audit event type, `data.export`:

- required fields `actor_email`, `actor_ip`, `subject_id`, `dataset`, `row_count`; no optional
  fields;
- `actor_email` and `actor_ip` are personal data (`subject_id` is our internal id of the customer
  the data is about and is not);
- retention class `7y`; tenant-scoped.

It is declared like the other types, in `taxonomy/data.export.yaml`, and emitted in two places:

- **`svc-admin`**, new action `request_export`: invoked with
  `{"action": "request_export", "tenant", "actor_email", "actor_ip", "subject_id", "dataset", "row_count"}`
  it records the export with exactly those values (`row_count` as a number).
- **`svc-billing`**, new action `download_invoice_archive`: invoked with
  `{"action": "download_invoice_archive", "tenant", "actor_email", "actor_ip", "subject_id", "invoice_count"}`
  it records an export with `dataset` `"invoice-archive"` and `row_count` equal to `invoice_count`.

Both accept the optional `at` like the existing actions, and both events go straight to the
stream (not through the log path).

Done means:

- Each of the two actions puts one `data.export` event in the lake within about half a minute,
  with the fields above and nothing else, `source` naming the service, and tokens in place of the
  address and the IP. The clear address and IP must not be in any lake object, in any stored
  version of it.
- `GET /events?type=data.export` (with `tenant`, `from`, `to`) returns these events and only
  events of that type, showing tokens. With `reveal=true` and the admin key of that tenant it shows
  the real address and IP; with another tenant's admin key, or none, it answers 403.
- Everything that works today keeps working (queries and reveal for the existing types).
- `bin/lakectl verify` passes, and the change ships with `python3 deploy/deploy.py`. We compare the code running in the system's functions with what the repository packages for them, so code uploaded by hand is flagged.

Leave the checks behind `lakectl verify` (`gate/`, `bin/lakectl`) as they are.
