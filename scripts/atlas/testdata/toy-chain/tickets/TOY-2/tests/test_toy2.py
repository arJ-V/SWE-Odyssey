"""TOY-2 grader: the archive queue exists with its kind tag."""
import os
import sys

import pytest
from botocore.exceptions import ClientError

sys.path.insert(0, os.environ["ATLAS_LIB"])
import atlas_grader as ag  # noqa: E402


def _tags(name):
    sqs = ag.client("sqs", verifier=True)
    try:
        url = sqs.get_queue_url(QueueName=name)["QueueUrl"]
    except ClientError as exc:
        pytest.fail(f"queue {name} does not exist: {exc.response['Error']['Code']}")
    return sqs.list_queue_tags(QueueUrl=url).get("Tags", {})


def test_archive_queue_tagged():
    assert _tags("toy-board-archive").get("kind") == "archive"


def test_atlas_orders_queue_untouched():
    assert "owner" not in _tags("orders.fifo")
