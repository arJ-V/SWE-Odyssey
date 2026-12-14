"""planectl: the platform team's wrapper around OpenTofu and conftest.

Every change to a stack goes through the same steps: OpenTofu plans it with the backend planectl
computes, conftest checks the plan against policies/, a protected environment refuses deletes and
replacements without a waiver, and only then is the saved plan applied. See docs/architecture.md.
"""

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

STATE_BUCKET = "tp-tfstate"
LOCK_TABLE = "tp-tflock"
REGION = "us-east-1"
JOURNAL_QUEUE = "tp-apply-journal"
HISTORY_KEY = "_migrations/history.json"
PROVENANCE_PREFIX = "_planectl/provenance/"

# Stacks planned or applied at the same time (provider schema loading is CPU-bound).
MAX_PARALLEL = 3
# On an environment's first deploy (apply --all --fresh) most of the time is spent waiting on AWS,
# so more stacks run at once.
FRESH_PARALLEL = 8
