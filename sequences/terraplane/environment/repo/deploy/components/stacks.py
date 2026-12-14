"""Stacks: pending state migrations, then plan, check and apply the OpenTofu stacks with planectl.

The first full deploy of an environment applies every stack (`planectl apply --all --fresh`: nothing
exists yet, so environments are applied side by side) and then creates the tp-deploy-events queue
(chat-ops notifications). Later deploys apply only the stacks a change since the repository's first
commit affects, environment by environment (`planectl apply --affected`; docs/runbooks/apply.md).
"""

import math
import time

from support import ensure_queue, log, planectl, queue_exists, send_event

ORDER = 50

JOURNAL = "tp-apply-journal"
DEPLOY_EVENTS = "tp-deploy-events"


def deploy() -> None:
    first = not queue_exists(DEPLOY_EVENTS)
    planectl("migrate")
    if first:
        planectl("apply", "--all", "--fresh", "--approve")
    else:
        planectl("apply", "--affected", "--approve")
    finished = time.time()
    if first:
        # Created in a later second than anything the applies made.
        time.sleep(max(0.0, math.floor(finished) + 1 - time.time()) + 0.05)
        ensure_queue(DEPLOY_EVENTS, {"MessageRetentionPeriod": "1209600"})
        log(f"created {DEPLOY_EVENTS}")
    send_event(JOURNAL, {"kind": "stacks-complete", "first_deploy": first, "time": time.time()})
