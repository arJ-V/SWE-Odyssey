#!/usr/bin/env python3
"""Send a tenant's webhook events again, or move dead letters back to the delivery queue.

    tools/replay_webhooks.py --tenant t-devbox --asset ast-...                 the asset's events
    tools/replay_webhooks.py --tenant t-devbox --event evt_... [--endpoint wh_...]
    tools/replay_webhooks.py --tenant t-devbox --since 2026-06-01T08:00:00Z [--until ...] [--type asset.ready]
    tools/replay_webhooks.py --redrive [--tenant t-devbox] [--limit 100]

Without `--yes` nothing is sent: the tool lists what it would replay and stops. With `--yes` each
chosen event is queued again through the `replay` action of mv-webhooks, which sends it with its
original id and body to every enabled endpoint that wants its type (or only `--endpoint`). Receivers
that keep ids see a repeat, which is what a replay is (docs/runbooks/webhooks.md, "A tenant says it
missed an event"). The rules of that runbook hold here: one tenant at a time; never re-announce by
making an asset change.

Events are found the way the tenant finds them, through the PortalAPI's `GET /webhooks/events` with the
tenant's header: an asset's events in order, or the tenant's latest events page by page until `--since`.
Events whose stored body has expired (kept 35 days) are listed and skipped: there is nothing to send.
"""

from __future__ import annotations

import argparse
import calendar
import json
import sys
import time

from _client import call, checked
from common import aws

FUNCTION = "mv-webhooks"
PORTAL = "PortalAPI"
PAGE = 100
MAX_REPLAYS = 200


def invoke(payload: dict) -> dict:
    answer = aws.client("lambda").invoke(FunctionName=FUNCTION, Payload=json.dumps(payload).encode())
    body = json.loads(answer["Payload"].read() or b"{}")
    if answer.get("FunctionError"):
        raise SystemExit(f"{FUNCTION} failed: {body.get('errorMessage', body)}")
    return body


def moment(text: str) -> int:
    """Epoch seconds of a UTC date or moment (`2026-06-01`, `2026-06-01T08:00:00Z`) or of epoch seconds."""
    if text.isdigit():
        return int(text)
    for form in ("%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%MZ", "%Y-%m-%d"):
        try:
            return calendar.timegm(time.strptime(text, form))
        except ValueError:
            continue
    raise argparse.ArgumentTypeError(f"not a UTC date or moment: {text!r}")


def asset_events(tenant: str, asset_id: str) -> list[dict]:
    return checked(call("GET", PORTAL, f"/webhooks/events?asset_id={asset_id}", tenant))["events"]


def window_events(tenant: str, since: int, until: int | None) -> list[dict]:
    """The tenant's events created in [since, until), oldest first. The listing is newest first, so it is
    read until an event older than `since` appears."""
    found, cursor = [], None
    while True:
        path = f"/webhooks/events?limit={PAGE}" + (f"&cursor={cursor}" if cursor else "")
        page = checked(call("GET", PORTAL, path, tenant))
        for event in page["events"]:
            at = event.get("created_at") or 0
            if at < since:
                return list(reversed(found))
            if until is None or at < until:
                found.append(event)
        cursor = page.get("next")
        if not cursor:
            return list(reversed(found))


def choose(events: list[dict], kinds: list[str] | None) -> tuple[list[dict], list[dict]]:
    """(events to replay, events that cannot be: expired)."""
    wanted = [e for e in events if not kinds or e.get("type") in kinds]
    return [e for e in wanted if not e.get("expired")], [e for e in wanted if e.get("expired")]


def line(event: dict) -> str:
    at = event.get("created_at")
    when = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(at)) if at else "-"
    return f"{event['event_id']}  {when}  {event.get('type', '?'):<16} {event.get('asset_id') or '-'}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tenant")
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--asset", help="the asset's events")
    which.add_argument("--event", help="one event, by id")
    which.add_argument("--since", type=moment, help="events created at or after this moment")
    which.add_argument("--redrive", action="store_true", help="move dead letters back to the delivery queue")
    parser.add_argument("--until", type=moment, help="with --since: events created before this moment")
    parser.add_argument("--type", action="append", dest="types", metavar="EVENT_TYPE")
    parser.add_argument("--endpoint", help="replay to this endpoint only")
    parser.add_argument("--limit", type=int, default=100, help="--redrive: dead letters to move (default 100)")
    parser.add_argument("--yes", action="store_true", help="send; without it the tool only lists")
    args = parser.parse_args(argv)

    if args.redrive:
        if not args.yes:
            print(json.dumps(invoke({"action": "stats"}), indent=1))
            print("dry run: add --yes to move dead letters" + (f" of {args.tenant}" if args.tenant else ""))
            return 0
        payload = {"action": "redrive", "limit": args.limit}
        if args.tenant:
            payload["tenant_id"] = args.tenant
        answer = invoke(payload)
        print(json.dumps(answer, indent=1))
        return 0 if answer.get("ok") else 1
    if not args.tenant:
        parser.error("--tenant is required to replay events")
    if args.until is not None and args.since is None:
        parser.error("--until goes with --since")

    if args.event:
        events = [{"event_id": args.event}]
    elif args.asset:
        events = asset_events(args.tenant, args.asset)
    else:
        events = window_events(args.tenant, args.since, args.until)
    chosen, expired = choose(events, args.types) if not args.event else (events, [])
    for event in expired:
        print(f"skip (expired)  {line(event)}")
    if len(chosen) > MAX_REPLAYS:
        print(f"{len(chosen)} events: narrow the window or the type (at most {MAX_REPLAYS} per run)", file=sys.stderr)
        return 2
    if not args.yes:
        for event in chosen:
            print(f"would replay    {line(event)}" if "type" in event else f"would replay    {event['event_id']}")
        print(f"dry run: {len(chosen)} event(s); add --yes to send them")
        return 0
    failed = 0
    for event in chosen:
        payload = {"action": "replay", "tenant_id": args.tenant, "event_id": event["event_id"]}
        if args.endpoint:
            payload["endpoint_id"] = args.endpoint
        answer = invoke(payload)
        if answer.get("ok"):
            print(f"queued to {answer['queued']} endpoint(s)  {event['event_id']}")
        else:
            failed += 1
            print(f"not replayed  {event['event_id']}: {answer.get('error')}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
