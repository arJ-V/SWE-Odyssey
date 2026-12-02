"""Queue creation and deletion with the 60-second name cooldown.

SQS refuses to create a queue for 60 seconds after a queue of the same name was deleted. The
emulated account this control plane is developed against does not, so the rule is kept here: every
deletion leaves a tombstone parameter with the time, and create_queue() raises QueueDeletedRecently
while the tombstone is younger than the cooldown. See docs/adr/0006-queue-name-cooldown.md.
"""

from __future__ import annotations

import time

from common import aws
from tenancy import names

COOLDOWN_SECONDS = 60


class QueueDeletedRecently(Exception):
    def __init__(self, name: str, remaining: float):
        super().__init__(f"queue {name} was deleted {COOLDOWN_SECONDS - remaining:.0f}s ago; "
                         f"its name cannot be used for another {remaining:.0f}s")
        self.name, self.remaining = name, remaining


def cooldown_remaining(name: str) -> float:
    """Seconds until `name` may be used again (0 when it is free)."""
    try:
        deleted_at = float(aws.client("ssm").get_parameter(Name=names.queue_tombstone(name))["Parameter"]["Value"])
    except Exception as exc:
        if aws.error_code(exc) == "ParameterNotFound":
            return 0.0
        raise
    return max(0.0, deleted_at + COOLDOWN_SECONDS - time.time())


def create_queue(name: str, attributes: dict[str, str]) -> str:
    """sqs.create_queue, refused while the name is cooling down. Returns the queue URL."""
    remaining = cooldown_remaining(name)
    if remaining > 0:
        raise QueueDeletedRecently(name, remaining)
    return aws.client("sqs").create_queue(QueueName=name, Attributes=attributes)["QueueUrl"]


def delete_queue(url: str) -> None:
    """sqs.delete_queue, leaving the tombstone that starts the cooldown."""
    name = url.rstrip("/").rsplit("/", 1)[-1]
    aws.client("sqs").delete_queue(QueueUrl=url)
    aws.client("ssm").put_parameter(Name=names.queue_tombstone(name), Value=str(time.time()), Type="String",
                                    Overwrite=True)
