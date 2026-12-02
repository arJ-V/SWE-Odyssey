"""Hourly aggregates: table readings_1h and fp-rollup on a one-minute schedule."""

import support

ORDER = 40
RULE = "fp-rollup-every-minute"


def deploy() -> None:
    support.ensure_table("readings_1h", "pk", sort="sk")
    arn = support.deploy_service("fp-rollup", "rollup", timeout=300)
    support.ensure_rule(RULE, schedule="rate(1 minute)", targets=[{"Id": "rollup", "Arn": arn}])
