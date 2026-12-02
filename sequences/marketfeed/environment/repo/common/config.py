"""Names of the resources this system owns. One place, so code, deploys and tools agree."""

import os

REGION = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")

# DynamoDB tables
PRODUCTS = "products"
PRICES = "prices"
PRICE_CACHE = "price_cache"
IMPORT_RUNS = "import_runs"
SETTINGS = os.environ.get("MF_SETTINGS_TABLE", "settings")

# Bulk imports
IMPORT_BUCKET = "mf-imports"
IMPORT_PREFIX = "incoming/"
IMPORT_QUEUE = "import-queue"
MANIFEST_SUFFIX = ".manifest.json"

# Functions and the shared layer
LAYER = "mf-common"
FN_CATALOG = "mf-catalog"
FN_PROJECTOR = "mf-projector"
FN_IMPORTER = "mf-importer"
FN_TICK = "mf-tick"
FN_DATAOPS = "mf-dataops"
FN_PARTNER_SANDBOX = "mf-partner-sandbox"

# Public API
API_NAME = "CatalogAPI"
API_STAGE = "prod"

# Events (docs/adr/0007-event-contracts.md)
EVENT_BUS = "mf-events"
EVENT_SOURCE = "mf.pricing"
