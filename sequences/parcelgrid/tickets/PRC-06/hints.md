# What a teammate would tell you first

- **How the fan-out is wired.** `common/publisher.py` publishes every status message to the SNS
  topic `parcel-status` with two message attributes, `event` and `severity`. `notify-queue` and
  `billing-queue` are subscribed to the topic; `config/subscriptions.yaml` says, per queue,
  whether delivery is raw and which filter policy applies, and the `status_topic` component
  applies that file to the account when it is deployed. pg-notifier and pg-billing read their
  queue through an SQS mapping.
- **Filter policies match message attributes, not the body**, unless the subscription's
  `FilterPolicyScope` is `MessageBody`. A policy keyed on a field that only exists in the body
  matches nothing, silently: the queue just stays empty.
- **Raw delivery.** Without `RawMessageDelivery`, the SQS body is an SNS notification (a JSON
  object with `Type`, `Message`, `MessageAttributes`, ...) and the status message is the string
  in `Message`. With it, the body is the status message itself. A consumer has to parse what its
  subscription actually delivers.
- SQS delivers at least once. Notice and Charge items are written through their entity classes
  in `model/entities.py`; that is the place to make "the same message again" a no-op.
- `model/` and `config/` are packaged into every function: deploy every component.
