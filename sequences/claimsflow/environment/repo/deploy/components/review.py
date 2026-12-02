"""Human review: queue review-tasks (the adjusters' feed) and cf-complete-review."""

import support

ORDER = 20


def deploy() -> None:
    support.ensure_queue("review-tasks", {"MessageRetentionPeriod": "345600"})
    support.service_function("cf-complete-review", "complete_review", timeout=20)
    support.log("review ready")
