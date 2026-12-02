"""Names of the deployed resources. Components create them; functions and tools look them up here."""

import os

REGION = os.environ.get("AWS_DEFAULT_REGION") or os.environ.get("AWS_REGION") or "us-east-1"
ACCOUNT = "000000000000"

TABLE = "parcelgrid"
INDEX = "GSI1"
STREAM = "scan-events"
TOPIC = "parcel-status"
NOTIFY_QUEUE = "notify-queue"
BILLING_QUEUE = "billing-queue"
QUARANTINE_QUEUE = "quarantine-queue"
LABEL_BUCKET = "pg-labels"
API = "TrackingAPI"
STAGE = "prod"

ENRICHER = "pg-enricher"
PROJECTOR = "pg-projector"
REBUILDER = "pg-rebuilder"
NOTIFIER = "pg-notifier"
BILLING = "pg-billing"
TRACKING = "pg-tracking"
JANITOR = "pg-janitor"
SEEDER = "pg-seeder"


def topic_arn(name: str = TOPIC) -> str:
    return f"arn:aws:sns:{REGION}:{ACCOUNT}:{name}"


def queue_arn(name: str) -> str:
    return f"arn:aws:sqs:{REGION}:{ACCOUNT}:{name}"


def stream_arn(name: str = STREAM) -> str:
    return f"arn:aws:kinesis:{REGION}:{ACCOUNT}:stream/{name}"
