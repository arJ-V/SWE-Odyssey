"""Scheduler: function mf-tick, run every minute by an EventBridge rule."""

import functions
import support

ORDER = 60
RULE = "mf-tick-every-minute"


def deploy() -> None:
    arn = None
    for name in functions.of_component("scheduler"):
        arn = functions.deploy(name)
    support.ensure_rule(RULE, schedule="rate(1 minute)", targets=[{"Id": "mf-tick", "Arn": arn}])
