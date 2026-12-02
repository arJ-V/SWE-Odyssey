# ADR 0007: Status fan-out over a topic

Status: accepted (replaces the direct calls from the projector to the notice and billing systems)

## Context

The projector used to call the notice system and the billing system itself. Every new consumer
meant a change to the projector, and one slow consumer held up the others.

## Decision

- The projector publishes one **status message** per parcel state to the SNS topic
  `parcel-status` (`common/publisher.py`; the message is described in `architecture.md`).
- Each consumer has its own SQS queue subscribed to the topic and its own function on that
  queue: `notify-queue` and pg-notifier, `billing-queue` and pg-billing.
- Which queue receives what is **data**: `config/subscriptions.yaml` lists, per topic and queue,
  whether the message is delivered raw and which filter policy applies. The `status_topic`
  component makes the subscriptions in the account match that file. Nobody edits a subscription
  in the account.

## Consequences

- A new consumer is a queue, a function and an entry in `config/subscriptions.yaml`.
- SQS delivers at least once. A consumer can see the same message again.
