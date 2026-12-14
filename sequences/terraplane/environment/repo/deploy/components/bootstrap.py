"""Bootstrap: the OpenTofu state bucket and lock table, and the apply journal (not managed by OpenTofu)."""

from support import ensure_bucket, ensure_queue, ensure_table, log, queue_exists

ORDER = 10

STATE_BUCKET = "tp-tfstate"
LOCK_TABLE = "tp-tflock"
JOURNAL = "tp-apply-journal"


def deploy() -> None:
    ensure_bucket(STATE_BUCKET, versioned=True)
    ensure_table(LOCK_TABLE, "LockID")
    # The deploy role may only send to the journal (security's audit trail): once the queue exists its
    # attributes are left alone.
    if not queue_exists(JOURNAL):
        ensure_queue(JOURNAL, {"MessageRetentionPeriod": "1209600", "VisibilityTimeout": "60"})
    log(f"state backend s3://{STATE_BUCKET} (lock table {LOCK_TABLE}) and journal {JOURNAL} ready")
