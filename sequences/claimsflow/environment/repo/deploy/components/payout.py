"""Payouts: queue payouts.fifo (one message group per policy), its dead-letter queue, cf-payout."""

import support

ORDER = 20

QUEUE = "payouts.fifo"
DEAD_LETTERS = "payouts-dlq"
VISIBILITY_TIMEOUT = 5
FUNCTION_TIMEOUT = 30
MAX_RECEIVES = 3


def deploy() -> None:
    _, dlq_arn, _ = support.ensure_queue(DEAD_LETTERS, {"MessageRetentionPeriod": "1209600"})
    url, arn, _ = support.ensure_queue(QUEUE, {"FifoQueue": "true", "ContentBasedDeduplication": "false",
                                               "VisibilityTimeout": str(VISIBILITY_TIMEOUT)})
    support.ensure_redrive(url, dlq_arn, MAX_RECEIVES)
    support.service_function("cf-payout", "payout", timeout=FUNCTION_TIMEOUT)
    support.ensure_mapping("cf-payout", arn, batch_size=1)
    support.log("payouts ready")
