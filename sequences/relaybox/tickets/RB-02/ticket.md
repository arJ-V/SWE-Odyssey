Customers want their own headers on our webhooks (for example `X-Acme-Env: prod`) so they can route
on their side. Some of them put tokens in these values.

Add `headers` to `Subscription`: a list of `{name, value}` (field `headers`, each entry with fields
`name` and `value`), settable on create and through `UpdateSubscription` with mask path `headers`
(which replaces the list). Every delivery for the subscription carries its headers. Names are
case-insensitive. Refuse with `InvalidArgument`, naming the offending entry: names our signing spec
reserves, names outside `[A-Za-z0-9-]{1,64}`, more than 10 headers, and values over 256 bytes.
Reads return each header's name with an empty value.

Our documented rules for what we send and what we store still hold. `relayctl proto-lint` and
`relayctl verify` must pass, and the change ships with `relayctl deploy`.
