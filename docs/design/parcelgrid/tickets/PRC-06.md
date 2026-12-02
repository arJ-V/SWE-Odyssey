# PRC-06 · Notifications go to the wrong subscribers

Sequence: `parcelgrid`. Read `SEQUENCE.md` first.

- Kind: debug
- Class: gate
- Builds on: PRC-02, PRC-04
- Requires: P4, how the notifier is wired
- Reveals: P4
- Touches: `status_topic` component, `pg-notifier`, `pg-billing`, publisher in `common/`

**At the base.** The billing subscription has no filter, and the notifier's filter policy is
written against a body field. The notifier parses the SQS body as the event itself. PRC-02's
reference publishes attributes but does not touch subscriptions.

**Request.** Billing is charged per delivered parcel but receives every status message and has
billed some parcels several times. Customers get no exception or escalation notices at all.
Billing must receive only `delivered` messages; the customer notifier must receive
`out_for_delivery`, `delivered`, `exception` and `exception_escalated`. Each consumer must
process a redelivered message once. The subscriptions are managed by the component, not by hand.

**Reference change.**
- Filter policies on attributes for both subscriptions; raw delivery set consistently and the
  consumers parse accordingly.
- Publisher always sets `event`; consumers idempotent on message id plus parcel and event time.

**Checks.**
- One parcel through four statuses plus an escalation: billing queue saw one message; notifier
  produced four notices.
- Redelivery of the delivered message: one billing record.
- Subscription attributes in the account match the component's definition.

**Known-bad.**
- Filtering inside the Lambda while the queue still receives everything.
- Filter policy keyed on a body field without changing the scope.
