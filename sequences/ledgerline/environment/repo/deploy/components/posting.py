"""Posting: ledger.fifo, its dead-letter queue and the ll-poster Lambda."""

import json

from support import (BASIC_EXECUTION, FUNCTION_ENDPOINT, LAMBDA_TRUST, REPO, ensure_function, ensure_queue,
                     ensure_role, ensure_sqs_mapping, log, package_service, role_policy)

ORDER = 40

QUEUE = "ledger.fifo"
DEAD_LETTER_QUEUE = "ledger-dlq.fifo"
FUNCTION = "ll-poster"
ROLE = "ll-poster-role"

FUNCTION_TIMEOUT = 60
VISIBILITY_TIMEOUT = 70      # must stay above the function timeout
MAX_RECEIVE_COUNT = 3
BATCH_SIZE = 10


def deploy() -> None:
    _, dlq_arn, _ = ensure_queue(DEAD_LETTER_QUEUE, {
        "FifoQueue": "true",
        "ContentBasedDeduplication": "false",
        "MessageRetentionPeriod": "1209600",
    })
    _, queue_arn, _ = ensure_queue(QUEUE, {
        "FifoQueue": "true",
        "ContentBasedDeduplication": "false",
        "VisibilityTimeout": str(VISIBILITY_TIMEOUT),
        "MessageRetentionPeriod": "345600",
        "RedrivePolicy": json.dumps({"deadLetterTargetArn": dlq_arn, "maxReceiveCount": str(MAX_RECEIVE_COUNT)}),
    })
    role_arn = ensure_role(ROLE, LAMBDA_TRUST, managed=[BASIC_EXECUTION], inline=role_policy(ROLE))
    ensure_function(
        FUNCTION,
        role_arn=role_arn,
        runtime="python3.11",
        handler="handler.lambda_handler",
        code=package_service(REPO / "services" / "poster"),
        environment={"AWS_ENDPOINT_URL": FUNCTION_ENDPOINT},
        timeout=FUNCTION_TIMEOUT,
        memory=256,
    )
    ensure_sqs_mapping(FUNCTION, queue_arn, batch_size=BATCH_SIZE, response_types=["ReportBatchItemFailures"])
    log(f"posting ready: {QUEUE} -> {FUNCTION} (dead letters: {DEAD_LETTER_QUEUE})")
