"""The audit API for services (docs/adr/0001-event-taxonomy.md, docs/adr/0004-tokenization.md).

    from common import audit
    audit.emit("user.login", tenant, actor_email=audit.pii(email), actor_ip=audit.pii(ip),
               method="password", outcome="success")
    audit.log("user.profile_update", tenant, actor_email=audit.pii(email), changed="display_name")

emit() puts the event on the audit stream. log() writes it as a line to the service's audit log
group, from where the log forwarder picks it up; code paths that cannot afford a stream call use
it. Both check the event against the taxonomy and replace personal values by tokens before
anything leaves the function. A personal value is marked at the call site with pii(); an event
whose marking disagrees with the taxonomy is refused.
"""

from __future__ import annotations

import json
import time
import uuid

from common import config, taxonomy, tokens
from common.timeutil import normalize_ts, now_ts, parse_ts


class AuditError(ValueError):
    """The event does not conform to the taxonomy."""


class Personal:
    """A personal value, as marked by the caller."""

    __slots__ = ("value",)

    def __init__(self, value):
        self.value = value

    def __repr__(self) -> str:
        return "pii(...)"


def pii(value) -> Personal:
    return Personal(value)


def build(event_type: str, tenant: str | None, fields: dict, at: str | None = None) -> dict:
    """The event as it is stored, without an id: checked against the taxonomy, personal values tokenized."""
    spec = taxonomy.get(event_type)
    if spec is None:
        raise AuditError(f"event type {event_type} is not declared in the taxonomy")
    if spec.tenant_scoped and not tenant:
        raise AuditError(f"{event_type} is tenant-scoped and needs a tenant")
    if not spec.tenant_scoped:
        if tenant:
            raise AuditError(f"{event_type} is not tenant-scoped")
        tenant = config.PLATFORM_TENANT
    unknown = sorted(set(fields) - set(spec.fields))
    if unknown:
        raise AuditError(f"{event_type} does not declare field(s) {', '.join(unknown)}")
    missing = [name for name in spec.required if fields.get(name) is None]
    if missing:
        raise AuditError(f"{event_type} requires field(s) {', '.join(missing)}")
    stored = {}
    for name, value in fields.items():
        if value is None:
            continue
        marked = isinstance(value, Personal)
        if name in spec.tokenized and not marked:
            raise AuditError(f"{event_type}.{name} is personal or linkable and must be passed as pii(...)")
        if marked and name not in spec.tokenized:
            raise AuditError(f"{event_type}.{name} is marked pii(...) but the taxonomy does not declare it personal or linkable")
        stored[name] = tokens.tokenize(tenant, name, value.value) if marked else value
    ts = normalize_ts(at) if at else now_ts()
    parse_ts(ts)
    return {"ts": ts, "tenant": tenant, "type": event_type, "source": config.service_name(), "fields": stored}


def emit(event_type: str, tenant: str | None = None, *, at: str | None = None, **fields) -> str:
    """Put one audit event on the stream. Returns the event id."""
    event = build(event_type, tenant, fields, at)
    event["id"] = "evt_" + uuid.uuid4().hex[:24]
    config.client("kinesis").put_record(StreamName=config.STREAM, PartitionKey=event["tenant"],
                                        Data=json.dumps(event, sort_keys=True).encode("utf-8"))
    return event["id"]


def log(event_type: str, tenant: str | None = None, *, at: str | None = None, **fields) -> None:
    """Write one audit event as a line to this service's audit log group."""
    event = build(event_type, tenant, fields, at)
    config.client("logs").put_log_events(
        logGroupName=config.AUDIT_LOG_GROUP_PREFIX + config.service_name(), logStreamName=config.AUDIT_LOG_STREAM,
        logEvents=[{"timestamp": int(time.time() * 1000), "message": "AUDIT " + json.dumps(event, sort_keys=True)}])
