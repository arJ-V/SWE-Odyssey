# Notifications go to the wrong subscribers

Two complaints landed on the same day and they turn out to be about the same piece of plumbing,
the fan-out from the `parcel-status` topic.

**Billing.** Billing charges the shipper once per delivered parcel. Its queue, however, receives
every status message of every parcel, and finance found shippers that were charged several
times for one delivery.

**Customers.** Customers get no notices: not for "out for delivery", not for "delivered", and
none for the delivery exceptions and escalations we introduced. `pg-notifier` has not written
a single notice.

## What we need

- `billing-queue` receives **only** the `delivered` status messages. Other messages must not
  reach the queue at all; dropping them inside `pg-billing` is not enough.
- `notify-queue` receives exactly the messages for the events customers are told about:
  `out_for_delivery`, `delivered`, `exception` and `exception_escalated`.
- Each consumer processes a status message **once**, also when the same message (same parcel,
  event and event time) is delivered to it again: one charge per delivered parcel (a `Charge`
  item), one notice per event (a `Notice` item whose `event` attribute is the message's
  `payload.event`).
- For a parcel that goes through in_transit, out_for_delivery, an exception, an escalation and
  delivered that means: one charge and four notices.
- Notices keep the wording of the notifier's templates, and charges the amounts of the tariff.
- The subscriptions are managed by the `status_topic` component from `config/subscriptions.yaml`,
  not by hand: the subscriptions in the account must be exactly what that file says. Both
  queues get the status message raw (the SQS message body is the status message itself), and the
  consumers read it that way.
- Status messages keep their body and their message attributes `event` and `severity`.

`bin/gridctl verify` has to pass with the gate itself (`gate/`, `bin/gridctl`) unchanged. Ship
with `deploy/deploy.py`; we compare the code running in every `pg-*` function with what the
repository packages.
