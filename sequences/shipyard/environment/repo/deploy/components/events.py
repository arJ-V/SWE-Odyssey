"""Release events: everything the pipeline publishes on sy-events is kept in the sy-release-log queue."""

import support

ORDER = 40
BUS = "sy-events"
QUEUE = "sy-release-log"
RULE = "sy-release-log"


def deploy() -> None:
    url = support.client("sqs").get_queue_url(QueueName=QUEUE)["QueueUrl"]
    arn = support.queue_arn(url)
    rule_arn = support.ensure_rule(RULE, bus=BUS, pattern={"source": ["shipyard.pipeline"]},
                                   targets=[{"Id": "release-log", "Arn": arn}])
    support.allow_queue_sender(url, arn, "events.amazonaws.com", rule_arn)
