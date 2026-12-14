"""Metrics from functions, in CloudWatch's embedded metric format (docs/adr/0021-metrics.md).

A function publishes a metric by writing one JSON line to its log; CloudWatch Logs turns the line
into data points of the `Ledgerline` namespace. Nothing is called and nothing can be throttled, so
publishing a metric never slows or fails the work it describes. In an account without CloudWatch
(the development emulator) the lines are still in the function's log group and can be read there
(docs/runbooks/observability-metrics.md). Outside Lambda (unit tests, a handler run in a workstation
process) nothing is printed: the documents are kept in LOCAL, the newest last, as the embedded
metric format's own client libraries do when they find no Lambda environment.

    from common import metrics
    metrics.emit("ll-payouts", {"PayoutsSent": 3, "MerchantsHeld": 1}, Schedule="weekly")

Rules (enforced here, so a call site that breaks one fails its tests, never production):

- Every metric is in CATALOG with its unit and its meaning. An alarm or a dashboard can only name
  a metric that is listed; a metric that is not listed is refused.
- Dimensions come from DIMENSIONS, and their values are short lower-case words (`weekly`,
  `settlement`, `platform_wallet`). A merchant, an account, a payer, a case or any other identifier
  is never a dimension: it would put customer data in a store with no access control of its own
  and make a metric per merchant, which nobody can alarm on.
- `Function` is set from the first argument, a function name (`ll-...`).
- Values are counts and durations: integers or floats, never negative.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from collections import deque
from contextlib import contextmanager

NAMESPACE = "Ledgerline"

# name -> (unit, what one data point counts)
CATALOG: dict[str, tuple[str, str]] = {
    # ll-payouts (services/payouts/handler.py)
    "PayoutsSent": ("Count", "payout posting requests a run put on the posting queue"),
    "MerchantsHeld": ("Count", "merchants a run skipped because of an active payout hold"),
    "ReturnsResent": ("Count", "returned payouts a run sent again"),
    "ReturnsWaiting": ("Count", "returned payouts that are ready but could not go out in the run"),
    # ll-payout-returns (services/payout_returns/handler.py)
    "BankFilesRead": ("Count", "files from a rail read from ll-bank-inbound"),
    "BankFilesUnused": ("Count", "files from a rail that could not be used (unknown kind, unreadable lines, not UTF-8)"),
    # ll-finance-reports (services/finance_reports/handler.py)
    "ReportsKept": ("Count", "daily finance reports made and kept"),
    "ReportsRefused": ("Count", "daily finance reports refused (a type without a GL mapping, unreadable transactions)"),
    # ll-risk-rules (services/risk_rules/handler.py)
    "RiskContractBroken": ("Count", "evaluations not run because contracts/risk_rules.yaml disagrees with the feed"),
    "RiskFindings": ("Count", "rule findings in an evaluation"),
    "RiskAlertsRaised": ("Count", "alerts raised by an evaluation"),
    # ll-webhooks (services/webhooks/handler.py)
    "WebhookDeliveries": ("Count", "deliveries made for ledger events"),
    "WebhooksDelivered": ("Count", "attempts an endpoint accepted"),
    "WebhooksRetrying": ("Count", "attempts that failed and will be retried"),
    "WebhooksFailed": ("Count", "deliveries that ran out of attempts or whose endpoint is disabled"),
    "WebhooksIncomplete": ("Count", "deliveries never sent: the event lacked a field the topic sends"),
    "WebhookAttemptsBusy": ("Count", "attempts skipped because another invocation had claimed the delivery"),
    # ll-processor-files (services/processor_files/handler.py)
    "ProcessorFilesRead": ("Count", "processor files read and recorded"),
    "ProcessorFilesRefused": ("Count", "processor files refused whole (missing columns, unknown name)"),
    "ProcessorRowProblems": ("Count", "rows of processor files that could not be read"),
    "ProcessorExceptionsOpened": ("Count", "processor exceptions opened or reopened by a file"),
    # ll-console (services/console/handler.py)
    "ConsoleRequests": ("Count", "console requests and jobs answered"),
    "ConsoleConflicts": ("Count", "console changes refused because the record changed meanwhile (409)"),
    # any function
    "Duration": ("Milliseconds", "time a unit of work took (what the unit is: the call site's docstring)"),
}

# Dimensions a call site may add besides Function, and what they distinguish.
DIMENSIONS = {
    "Schedule": "which schedule started a run (weekly, daily, on_demand)",
    "Kind": "the kind of file or report (settlement, fees, disputes, acks, returns, trial_balance, ...)",
    "Trigger": "what invoked the function (event, retry, scheduled, direct)",
    "Outcome": "how a request ended (ok, refused, conflict)",
    "Rail": "a payout rail (bank, platform_wallet)",
}

_FUNCTION = re.compile(r"^ll-[a-z][a-z0-9-]{1,40}$")
_WORD = re.compile(r"^[a-z][a-z_]{0,31}$")
MAX_METRICS = 100            # CloudWatch reads at most 100 metrics from one line
LOCAL: deque = deque(maxlen=1000)


class MetricError(ValueError):
    """A metric, dimension or value the rules above do not allow."""


def _sink(line: str) -> None:
    if os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
        sys.stdout.write(line + "\n")
        sys.stdout.flush()
    else:
        LOCAL.append(json.loads(line))


def document(function: str, values: dict, dimensions: dict | None = None, *, at_ms: int | None = None) -> dict:
    """The EMF document for one set of values (checked; MetricError when a rule is broken)."""
    if not isinstance(function, str) or not _FUNCTION.match(function):
        raise MetricError(f"{function!r} is not a function name (ll-...)")
    dimensions = dict(dimensions or {})
    for name, value in dimensions.items():
        if name not in DIMENSIONS:
            raise MetricError(f"dimension {name!r} is not one of {', '.join(sorted(DIMENSIONS))}")
        if not isinstance(value, str) or not _WORD.match(value):
            raise MetricError(f"dimension {name}={value!r}: values are short lower-case words, never identifiers")
    if not values:
        raise MetricError("no values")
    if len(values) > MAX_METRICS:
        raise MetricError(f"{len(values)} metrics in one line; at most {MAX_METRICS}")
    for name, value in values.items():
        if name not in CATALOG:
            raise MetricError(f"metric {name!r} is not in common/metrics.py CATALOG")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            raise MetricError(f"metric {name}: {value!r} is not a count or a duration")
    # Every metric is published per function, and per function and the call's dimensions: alarms
    # name the first (one alarm per function), dashboards break down by the second.
    sets = [["Function"]] + ([["Function"] + sorted(dimensions)] if dimensions else [])
    body = {
        "_aws": {
            "Timestamp": int(time.time() * 1000) if at_ms is None else int(at_ms),
            "CloudWatchMetrics": [{
                "Namespace": NAMESPACE,
                "Dimensions": sets,
                "Metrics": [{"Name": name, "Unit": CATALOG[name][0]} for name in sorted(values)],
            }],
        },
        "Function": function,
    }
    body.update(dimensions)
    body.update({name: values[name] for name in sorted(values)})
    return body


def emit(function: str, values: dict, *, sink=None, **dimensions) -> dict:
    """Publish `values` (metric name -> count or duration) as one line of the function's log.
    Metrics whose value is 0 are published too: a run that sent nothing is a data point, and an
    alarm on "nothing for a day" needs it."""
    body = document(function, values, dimensions)
    (sink or _sink)(json.dumps(body, separators=(",", ":"), sort_keys=True))
    return body


def counts_of(answer: dict, names: dict[str, str]) -> dict:
    """Metric values from a function's answer: {metric: key in the answer}; a missing key counts 0,
    a list counts its items."""
    out = {}
    for metric, key in names.items():
        value = answer.get(key, 0) if isinstance(answer, dict) else 0
        out[metric] = len(value) if isinstance(value, (list, tuple, dict)) else int(value or 0)
    return out


@contextmanager
def timed(function: str, *, sink=None, **dimensions):
    """Publish `Duration` (milliseconds) of the block, also when it raises. Yields a dict the block
    can add catalogued values to; they are published in the same line."""
    values: dict = {}
    start = time.monotonic()
    try:
        yield values
    finally:
        values["Duration"] = round((time.monotonic() - start) * 1000, 1)
        emit(function, values, sink=sink, **dimensions)


def read_lines(lines) -> list[dict]:
    """The metric documents among log lines (as `aws logs filter-log-events` returns messages), for
    tools and tests: each as {"Function", dimensions..., metric: value}."""
    out = []
    for line in lines:
        text = line.strip() if isinstance(line, str) else ""
        if not text.startswith("{") or '"_aws"' not in text:
            continue
        try:
            body = json.loads(text)
        except ValueError:
            continue
        spec = (body.get("_aws") or {}).get("CloudWatchMetrics") or []
        if not spec or spec[0].get("Namespace") != NAMESPACE:
            continue
        row = {k: body[k] for k in spec[0].get("Dimensions", [[]])[-1] if k in body}
        row.update({m["Name"]: body.get(m["Name"]) for m in spec[0].get("Metrics", [])})
        row["at_ms"] = body["_aws"].get("Timestamp")
        out.append(row)
    return out


def sums(documents: list[dict], metric: str, by: str | None = None) -> dict:
    """Sum of one metric over documents, per value of dimension `by` (or under "all")."""
    out: dict = {}
    for row in documents:
        if metric not in row:
            continue
        key = row.get(by, "-") if by else "all"
        out[key] = out.get(key, 0) + row[metric]
    return out
