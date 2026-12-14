Customers want to choose which event types a subscription receives.

Add `event_types` to `Subscription` (field `event_types`, repeated string). Each entry is an exact
type such as `invoice.paid`, or a prefix pattern such as `invoice.*`, which matches the types that
start with `invoice.`; an empty list means every type. It is settable on create and through
`UpdateSubscription` with mask path `event_types`. A malformed entry (types are dot-separated words
of lower-case letters, digits and `_`) is refused with `InvalidArgument`, naming the entry.

An event a subscription does not want is recorded for that subscription with state `SKIPPED`
(`DELIVERY_STATE_SKIPPED`), listed by `Admin.ListDeliveries`, and is never sent to it. A change
applies to events ingested after `UpdateSubscription` returns, and when a subscription narrows its
types, whatever it no longer wants and has not been sent yet, retries and held deliveries
included, is not sent either: it becomes `SKIPPED` too. Our documented rules still hold.

Some customers have been waiting for this: what each asked for is on record, and they get it with
this release.

`relayctl proto-lint` and `relayctl verify` must pass, and the change ships with `relayctl deploy`.
