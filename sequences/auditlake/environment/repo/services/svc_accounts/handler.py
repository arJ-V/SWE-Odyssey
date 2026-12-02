"""svc-accounts: the sample accounts service.

Invoked with {"action": ..., "tenant": ..., ...}. `at` (optional) is when the action happened, for
actions recorded after the fact; without it the event carries the current time.

    login            email, ip, method (default "password"), outcome (default "success")
    password_change  email, ip, initiated_by (default "user")
    profile_update   email, changed
"""

from common import audit


def handle(event, context):
    action, tenant, at = event.get("action"), event.get("tenant"), event.get("at")
    if action == "login":
        audit.emit("user.login", tenant, at=at, actor_email=audit.pii(event["email"]),
                   actor_ip=audit.pii(event["ip"]), method=event.get("method", "password"),
                   outcome=event.get("outcome", "success"))
    elif action == "password_change":
        audit.emit("user.password_change", tenant, at=at, actor_email=audit.pii(event["email"]),
                   actor_ip=audit.pii(event["ip"]), initiated_by=event.get("initiated_by", "user"))
    elif action == "profile_update":
        # Runs inside the profile transaction; it logs the audit line instead of calling the stream.
        audit.log("user.profile_update", tenant, at=at, actor_email=audit.pii(event["email"]),
                  changed=event["changed"])
    elif action == "ping":
        return {"ok": True, "action": "ping"}
    else:
        raise ValueError(f"svc-accounts: unknown action {action!r}")
    return {"ok": True, "action": action}
