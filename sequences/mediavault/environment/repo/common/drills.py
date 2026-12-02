"""Drill switches: tags on an asset's original object that make the pipeline misbehave on purpose.

Used in game days and by the pipeline's own acceptance checks; see docs/runbooks/drills.md.

    mv-fail=<kind>[+<kind>...]   rendering that kind fails
    mv-render-delay=<seconds>    every render of the asset waits first
    mv-probe-hold=<seconds>      the probe waits after inspecting the object, before recording it
    mv-probe-hold=@<epoch>       ... or until that moment (epoch seconds), at most 30 s
"""

from __future__ import annotations

import time

from botocore.exceptions import ClientError

from common import aws

MAX_WAIT_SEC = 30


class DrillFailure(Exception):
    """A failure requested by a drill tag."""


def tags(bucket: str, key: str) -> dict[str, str]:
    try:
        tag_set = aws.s3().get_object_tagging(Bucket=bucket, Key=key).get("TagSet", [])
    except ClientError:
        return {}
    return {tag["Key"]: tag["Value"] for tag in tag_set if tag["Key"].startswith("mv-")}


def _seconds(value: str | None) -> float:
    try:
        return max(0.0, min(float(value or 0), MAX_WAIT_SEC))
    except ValueError:
        return 0.0


def before_render(switches: dict[str, str], kind: str) -> None:
    wait = _seconds(switches.get("mv-render-delay"))
    if wait:
        time.sleep(wait)
    if kind in (switches.get("mv-fail") or "").split("+"):
        raise DrillFailure(f"drill: rendering {kind} fails for this asset")


def probe_hold(switches: dict[str, str]) -> None:
    value = switches.get("mv-probe-hold") or ""
    if value.startswith("@"):     # until a moment (epoch seconds), so that several probes resume together
        try:
            wait = min(max(0.0, float(value[1:]) - time.time()), MAX_WAIT_SEC)
        except ValueError:
            wait = 0.0
    else:
        wait = _seconds(value)
    if wait:
        time.sleep(wait)
