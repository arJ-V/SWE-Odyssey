"""mv-ops: operator actions, invoked by `mvctl` (never by the pipeline).

    {"action": "rerender", "asset_id": "..."}                  render an asset's renditions again
    {"action": "drill", "asset_id": "...", "tags": {...}}      replace the asset's drill tags
    {"action": "dev-seed", "tenant_id": "t-dev..."}            create a development tenant

Each action answers {"ok": true, ...} or {"ok": false, "error": "<code>", "message": "..."}.
"""

from __future__ import annotations

import devseed
import drill
import rerender

ACTIONS = {"rerender": rerender.run, "drill": drill.run, "dev-seed": devseed.run}


class OpsError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code, self.message = code, message or code


def handler(event, context):
    action = ACTIONS.get(event.get("action"))
    if action is None:
        return {"ok": False, "error": "unknown_action", "message": f"actions: {', '.join(sorted(ACTIONS))}"}
    try:
        return dict(action(event), ok=True)
    except Exception as exc:  # noqa: BLE001 - operators get the reason, not a stack trace
        return {"ok": False, "error": getattr(exc, "code", type(exc).__name__), "message": str(exc)}
