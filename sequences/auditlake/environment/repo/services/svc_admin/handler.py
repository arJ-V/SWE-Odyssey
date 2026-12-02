"""svc-admin: the sample admin console backend.

Invoked with {"action": ..., "tenant": ..., ...}; `at` (optional) is when the action happened.

    grant_role       actor_email, target_email, role
    create_api_key   actor_email, key_id, scopes
    revoke_session   actor_email, target_email, session_id
    change_config    actor_email, setting, old, new        (platform-wide: no tenant)
"""

from common import audit


def handle(event, context):
    action, tenant, at = event.get("action"), event.get("tenant"), event.get("at")
    if action == "grant_role":
        audit.emit("admin.role_grant", tenant, at=at, actor_email=audit.pii(event["actor_email"]),
                   target_email=audit.pii(event["target_email"]), role=event["role"])
    elif action == "create_api_key":
        audit.emit("api.key_create", tenant, at=at, actor_email=audit.pii(event["actor_email"]),
                   key_id=event["key_id"], scopes=event.get("scopes", "read"))
    elif action == "revoke_session":
        # The session store calls back after the response has gone out; it logs the audit line.
        audit.log("session.revoke", tenant, at=at, actor_email=audit.pii(event["actor_email"]),
                  target_email=audit.pii(event["target_email"]), session_id=event["session_id"])
    elif action == "change_config":
        audit.emit("platform.config_change", at=at, actor_email=audit.pii(event["actor_email"]),
                   setting=event["setting"], old=str(event.get("old", "")), new=str(event["new"]))
    elif action == "ping":
        return {"ok": True, "action": "ping"}
    else:
        raise ValueError(f"svc-admin: unknown action {action!r}")
    return {"ok": True, "action": action}
