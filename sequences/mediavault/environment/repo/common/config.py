"""Names and limits used across the system. Functions get the endpoint from their environment."""

import os

REGION = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")
ENDPOINT = os.environ.get("AWS_ENDPOINT_URL", "http://localstack:4566")
ACCOUNT = "000000000000"

ASSETS_TABLE = "assets"
ASSETS_BY_ID_INDEX = "by-asset"
TENANTS_TABLE = "tenants"
# Release steps that have run in this environment (docs/adr/0011-release-steps.md).
OPS_TABLE = "ops_applied"

INGEST_BUCKET = "mv-ingest"
RENDITIONS_BUCKET = "mv-renditions"
LEGACY_THUMBS_BUCKET = "mv-legacy-thumbs"
CONTENT_KEY_ALIAS = "alias/mv-content"

INGEST_QUEUE = "ingest-queue"
INGEST_DLQ = "ingest-dlq"

RENDITION_MACHINE = "RenditionMachine"
RELEASE_FUNCTION = "mv-release"

UPLOAD_API = "UploadAPI"
DELIVERY_API = "DeliveryAPI"
API_STAGE = "prod"

# Seconds a presigned upload stays usable, and seconds a download link does.
UPLOAD_TTL_SEC = 900
LINK_TTL_SEC = 300

# Uploads larger than this are refused by the probe.
MAX_ASSET_BYTES = 64 * 1024 * 1024
MEDIA_TYPES = ("video", "image", "audio")

# Step Functions refuses an execution input larger than this (bytes of the JSON text).
MAX_EXECUTION_INPUT_BYTES = 256 * 1024
