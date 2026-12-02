"""Render an asset again: back to `rendering`, then a new run of the rendition machine."""

from __future__ import annotations

from common import assets, profiles, sfn

RERENDERABLE = ("ready", "partial", "failed")


def run(event: dict) -> dict:
    asset = assets.find(event["asset_id"])
    if asset is None:
        raise LookupError(f"no asset {event['asset_id']}")
    if asset["state"] not in RERENDERABLE and not (asset["state"] == "rendering" and event.get("force")):
        raise ValueError(f"asset is {asset['state']}; rerender needs one of {', '.join(RERENDERABLE)}")
    if asset["state"] != "rendering":
        asset = assets.transition(asset, "rendering")
    execution = sfn.start_render(asset, profiles.applicable(asset["media_type"]))
    return {"asset_id": asset["asset_id"], "state": asset["state"], "execution": execution}
