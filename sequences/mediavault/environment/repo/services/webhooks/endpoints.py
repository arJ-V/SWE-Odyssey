"""What a tenant may register as an endpoint, and how an endpoint is shown to it.

- `url`: `https://` or `http://`, a host, at most MAX_URL characters, no user name or password in
  it (they would be sent with every delivery and shown in the portal) and no fragment. A host that is
  an address literal in a refused range (transport.refused_address) is refused here already; a name
  is checked when it is resolved, at every attempt.
- `events`: event types from events.TYPES; absent means all of them. `webhook.test` is not one: a
  test is asked for, not subscribed to.
- `description`: free text for the tenant, at most MAX_DESCRIPTION characters.

A tenant has at most MAX_ENDPOINTS endpoints. The view never contains a secret, sealed or not.
"""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

import events
import transport
from common import http

MAX_URL = 2048
MAX_DESCRIPTION = 200
MAX_ENDPOINTS = 10
FIELDS = ("url", "events", "description")
SHOWN = ("endpoint_id", "url", "events", "description", "status", "disabled_reason", "created_at", "updated_at",
         "secret_set_at", "consecutive_failures", "failing_since", "last_success_at", "last_failure_at")


def url(value) -> str:
    if not isinstance(value, str) or not value or len(value) > MAX_URL or not value.isprintable() or " " in value:
        raise http.ApiError(400, "bad_url", f"url: a URL of at most {MAX_URL} characters")
    parts = urlsplit(value)
    if parts.scheme not in ("https", "http") or not parts.hostname:
        raise http.ApiError(400, "bad_url", "url: an https:// (or http://) URL with a host")
    if parts.username or parts.password or "@" in parts.netloc:
        raise http.ApiError(400, "bad_url", "url: no user name or password in the URL")
    if parts.fragment:
        raise http.ApiError(400, "bad_url", "url: no #fragment")
    try:
        parts.port
    except ValueError as exc:
        raise http.ApiError(400, "bad_url", "url: the port is not a number from 1 to 65535") from exc
    try:
        literal = ipaddress.ip_address(parts.hostname)
    except ValueError:
        literal = None
    if literal is not None and transport.refused_address(str(literal)):
        raise http.ApiError(400, "bad_url", "url: this address cannot receive deliveries")
    return value


def event_types(value) -> list[str]:
    if value is None:
        return list(events.TYPES)
    if not isinstance(value, list) or not value or not all(isinstance(v, str) for v in value):
        raise http.ApiError(400, "bad_events", "events: a non-empty list of event types")
    unknown = sorted(set(value) - set(events.TYPES))
    if unknown:
        raise http.ApiError(400, "bad_events", f"events: unknown type(s) {', '.join(unknown)}; "
                                               f"known: {', '.join(events.TYPES)}")
    return [t for t in events.TYPES if t in value]


def description(value) -> str:
    if value is None:
        return ""
    if not isinstance(value, str) or len(value) > MAX_DESCRIPTION or not value.isprintable():
        raise http.ApiError(400, "bad_request", f"description: text of at most {MAX_DESCRIPTION} characters")
    return value


def view(endpoint: dict, at: int) -> dict:
    shown = {name: endpoint[name] for name in SHOWN if name in endpoint}
    until = int(endpoint.get("previous_until") or 0)
    if endpoint.get("previous_secret") is not None and until > at:
        shown["previous_secret_valid_until"] = until
    return shown
