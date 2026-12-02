# Runbook: queues and dead-letter queues

| Queue | Consumer | DLQ |
|---|---|---|
| `render-queue` | `nd-renderer` | `render-dlq` |
| `search-queue` | `nd-indexer` | `search-dlq` |
| `newsletter-queue` | `nd-mailer` | `newsletter-dlq` |

Queue settings (visibility timeout, receives before the DLQ) are in
`deploy/components/events.py`; subscriptions are in `contracts/events/subscriptions.yaml`.

A consumer that raises leaves its messages on the queue; they come back after the visibility
timeout and move to the DLQ after the configured number of receives.

```sh
for q in render search newsletter; do
  aws sqs get-queue-attributes --queue-url http://localstack:4566/000000000000/$q-dlq \
      --attribute-names ApproximateNumberOfMessages --query Attributes.ApproximateNumberOfMessages
done
aws sns list-subscriptions-by-topic --topic-arn arn:aws:sns:us-east-1:000000000000:content-events
aws sns get-subscription-attributes --subscription-arn <arn>
```

The operator identity cannot send to the consumer queues or publish to the topic
(`docs/adr/0006-operator-access.md`); to reproduce a delivery, use `tools/replay_event.py`.
