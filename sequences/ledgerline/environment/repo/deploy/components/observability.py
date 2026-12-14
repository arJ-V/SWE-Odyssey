"""Observability: CloudWatch alarms on the posting queues, on every function and on the metrics the
functions publish (common/metrics.py), notifying the SNS topic ll-alarms (docs/adr/0022-alarms.md,
docs/runbooks/observability-alarms.md). After every component that makes a function, so the alarms
cover the functions that exist; alarms of functions that are gone are removed.

An account whose endpoint offers no CloudWatch or no SNS (a development emulator started without
them) gets no alarms: the component says so and the deploy carries on. Nothing else depends on the
alarms existing.
"""

from __future__ import annotations

from botocore.exceptions import ClientError

from support import client, log

ORDER = 90

TOPIC = "ll-alarms"
PREFIX = "ll-alarm-"
NAMESPACE = "Ledgerline"          # common/metrics.py NAMESPACE
RUNBOOK = "docs/runbooks/observability-alarms.md"
POSTING_QUEUE = "ledger.fifo"
DEAD_LETTERS = "ledger-dlq.fifo"
FIVE_MINUTES, HOUR = 300, 3600

# Alarms on the functions' own metrics: (alarm suffix, function, metric, statistic, period,
# threshold, section of the runbook, what it means). Each metric is in common/metrics.py CATALOG.
METRIC_ALARMS = [
    ("finance-report-refused", "ll-finance-reports", "ReportsRefused", "Sum", HOUR, 1, "finance-report-refused",
     "a daily finance report was refused"),
    ("risk-contract-broken", "ll-risk-rules", "RiskContractBroken", "Maximum", HOUR, 1, "risk-contract-broken",
     "risk rules did not run: their contract disagrees with what the feed stores"),
    ("webhooks-incomplete", "ll-webhooks", "WebhooksIncomplete", "Sum", HOUR, 1, "webhooks-incomplete",
     "webhooks were not sent because events lack a field their topic sends"),
    ("webhooks-failing", "ll-webhooks", "WebhooksFailed", "Sum", HOUR, 25, "webhooks-failing",
     "many webhook deliveries ran out of attempts within an hour"),
    ("processor-file-refused", "ll-processor-files", "ProcessorFilesRefused", "Sum", HOUR, 1, "processor-file-refused",
     "a processor file was refused whole"),
    ("bank-file-unused", "ll-payout-returns", "BankFilesUnused", "Sum", HOUR, 1, "bank-file-unused",
     "a file from a payout rail could not be used"),
]


def _alarm(name: str, description: str, section: str, *, namespace: str, metric: str, dimensions: dict,
           statistic: str, period: int, evaluations: int, threshold: float, topic_arn: str | None) -> dict:
    alarm = {
        "AlarmName": PREFIX + name,
        "AlarmDescription": f"{description}. Runbook: {RUNBOOK}, section {section}.",
        "Namespace": namespace, "MetricName": metric,
        "Dimensions": [{"Name": k, "Value": v} for k, v in sorted(dimensions.items())],
        "Statistic": statistic, "Period": period, "EvaluationPeriods": evaluations, "DatapointsToAlarm": evaluations,
        "Threshold": float(threshold), "ComparisonOperator": "GreaterThanOrEqualToThreshold",
        # A metric that is not published (nothing happened, or the function did not run) is not a fault.
        "TreatMissingData": "notBreaching",
    }
    if topic_arn:
        alarm["AlarmActions"] = [topic_arn]
        alarm["OKActions"] = [topic_arn]
    return alarm


def definitions(functions: list[str], topic_arn: str | None = None) -> list[dict]:
    """Every alarm this component keeps, for the given function names (PutMetricAlarm arguments)."""
    alarms = [
        _alarm("posting-dead-letters", "posting requests are on the dead-letter queue", "posting-dead-letters",
               namespace="AWS/SQS", metric="ApproximateNumberOfMessagesVisible", dimensions={"QueueName": DEAD_LETTERS},
               statistic="Maximum", period=FIVE_MINUTES, evaluations=1, threshold=1, topic_arn=topic_arn),
        _alarm("posting-queue-behind", "the oldest posting request has waited ten minutes", "posting-queue-behind",
               namespace="AWS/SQS", metric="ApproximateAgeOfOldestMessage", dimensions={"QueueName": POSTING_QUEUE},
               statistic="Maximum", period=FIVE_MINUTES, evaluations=2, threshold=600, topic_arn=topic_arn),
    ]
    for function in sorted(set(functions)):
        alarms.append(_alarm(f"{function}-errors", f"{function} failed invocations", "function-errors",
                             namespace="AWS/Lambda", metric="Errors", dimensions={"FunctionName": function},
                             statistic="Sum", period=FIVE_MINUTES, evaluations=1, threshold=1, topic_arn=topic_arn))
        alarms.append(_alarm(f"{function}-throttles", f"{function} invocations throttled", "function-throttles",
                             namespace="AWS/Lambda", metric="Throttles", dimensions={"FunctionName": function},
                             statistic="Sum", period=FIVE_MINUTES, evaluations=2, threshold=1, topic_arn=topic_arn))
    present = set(functions)
    for suffix, function, metric, statistic, period, threshold, section, meaning in METRIC_ALARMS:
        if function not in present:
            continue
        alarms.append(_alarm(suffix, meaning, section, namespace=NAMESPACE, metric=metric,
                             dimensions={"Function": function}, statistic=statistic, period=period, evaluations=1,
                             threshold=threshold, topic_arn=topic_arn))
    return alarms


def _offered(service: str, probe) -> bool:
    """False when the endpoint answers that it does not offer the service at all."""
    try:
        probe()
        return True
    except ClientError as exc:
        if "not enabled" in str(exc.response.get("Error", {}).get("Message", "")):
            return False
        raise


def functions() -> list[str]:
    names = []
    for page in client("lambda").get_paginator("list_functions").paginate():
        names += [f["FunctionName"] for f in page.get("Functions", []) if f["FunctionName"].startswith("ll-")]
    return sorted(names)


def existing() -> set[str]:
    names = set()
    for page in client("cloudwatch").get_paginator("describe_alarms").paginate(AlarmNamePrefix=PREFIX):
        names |= {a["AlarmName"] for a in page.get("MetricAlarms", [])}
    return names


def deploy() -> None:
    cloudwatch = client("cloudwatch")
    if not (_offered("cloudwatch", lambda: cloudwatch.describe_alarms(MaxRecords=1))
            and _offered("sns", lambda: client("sns").list_topics())):
        log(f"observability: this endpoint offers no CloudWatch or SNS; no alarms ({len(definitions(functions()))} defined)")
        return
    topic_arn = client("sns").create_topic(Name=TOPIC)["TopicArn"]
    wanted = definitions(functions(), topic_arn)
    for alarm in wanted:
        cloudwatch.put_metric_alarm(**alarm)
    stale = sorted(existing() - {a["AlarmName"] for a in wanted})
    for start in range(0, len(stale), 100):
        cloudwatch.delete_alarms(AlarmNames=stale[start:start + 100])
    log(f"observability ready: {len(wanted)} alarms on {TOPIC}" + (f", {len(stale)} removed" if stale else ""))
