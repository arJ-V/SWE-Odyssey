"""Failure drills: make one step of one function fail on purpose (docs/runbooks/failure-drills.md).

Each function calls `drill.check("<step>")` when it starts a step. A function whose environment
has CF_DRILL_FAIL="step[,step...]" raises DrillFailure there. tools/drill.py sets and clears the
variable; a deploy of the function clears it too.
"""

from __future__ import annotations

import os

from common import config


class DrillFailure(Exception):
    pass


def check(step: str) -> None:
    failing = {name.strip() for name in os.environ.get("CF_DRILL_FAIL", "").split(",") if name.strip()}
    if step in failing:
        raise DrillFailure(f"drill: {config.function_name()} fails at step {step!r}")
