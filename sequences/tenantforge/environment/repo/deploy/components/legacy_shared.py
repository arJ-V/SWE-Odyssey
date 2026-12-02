"""The shared jobs queue tf-shared-jobs of the early tenants, mapped to tf-worker."""

import support

ORDER = 35


def deploy():
    _, arn, _ = support.ensure_queue("tf-shared-jobs", {"VisibilityTimeout": "20"})
    support.ensure_sqs_mapping("tf-worker", arn, batch_size=10, response_types=["ReportBatchItemFailures"])
