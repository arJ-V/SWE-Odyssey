"""Fast track: cf-fast-track, which approves a claim without the workflow."""

import support

ORDER = 20


def deploy() -> None:
    support.service_function("cf-fast-track", "fast_track", timeout=20)
    support.log("fast track ready")
