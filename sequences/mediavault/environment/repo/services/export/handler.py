"""mv-export: tenant exports (docs/adr/0018-export.md, docs/runbooks/export.md).

Called two ways, told apart by `action`:

- **Steps of ExportMachine** (`plan`, `copy`, `seal`, `abandon`; tasks.py). A step that cannot do its
  work raises, and the machine retries it or records the failure.
- **Operator actions** (`start`, `status`, `list`, `link`, `verify`; actions.py), invoked directly.
  They answer `{"ok": true, ...}` or `{"ok": false, "error": "<code>", "message": "..."}`.
"""

from __future__ import annotations

import actions
import layout
import tasks


def handler(event, context):
    action = (event or {}).get("action")
    if action in tasks.TASKS:
        return tasks.TASKS[action](event)
    if action not in actions.ACTIONS:
        return {"ok": False, "error": "unknown_action",
                "message": f"actions: {', '.join(sorted(actions.ACTIONS))} (and the machine's {', '.join(tasks.TASKS)})"}
    try:
        return dict(actions.ACTIONS[action](event), ok=True)
    except actions.OperatorError as exc:
        return {"ok": False, "error": exc.code, "message": str(exc)}
    except layout.BadName as exc:
        return {"ok": False, "error": "bad_request", "message": str(exc)}
