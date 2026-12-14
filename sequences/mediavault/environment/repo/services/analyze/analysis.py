"""What an analysis is: which analyses apply to an asset, running them on its original, and how the
result is stored and shown.

| Analysis | Media | What it finds |
|---|---|---|
| `scenes` | video | where the picture changes (scenes.py) |
| `loudness` | video, audio | programme loudness, range and peak (loudness.py) |

Images have nothing to analyse. An asset is analysed once it is `ready` or `partial`: its original
was accepted and kept, and the pipeline is no longer working on it. What the probe recorded on the
asset is not touched.

`ANALYZER` is raised whenever a change gives different results for the same original; an item made
by an older analyzer is answered as `stale`, like one made from another original.
"""

from __future__ import annotations

import time

import loudness
import scenes
import source
from common import analysis_store

ANALYZER = 1
ANALYSES = {"scenes": ("video",), "loudness": ("video", "audio")}
ANALYSABLE_STATES = ("ready", "partial")


class Refused(Exception):
    """The asset cannot be analysed as asked: `status`, `code` and a message for the API."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def applicable(media_type: str | None) -> list[str]:
    return [name for name, media in ANALYSES.items() if media_type in media]


def settings(body: dict) -> dict:
    """The settings of a request body: `scene_threshold`, `reference_lufs`. Raises Refused."""
    try:
        return {"scene_threshold": scenes.threshold(body.get("scene_threshold")),
                "reference_lufs": loudness.reference(body.get("reference_lufs"))}
    except (scenes.BadSetting, loudness.BadSetting) as exc:
        raise Refused(400, "bad_request", str(exc)) from exc


def wanted(record: dict, names) -> list[str]:
    """The analyses to run: those named (all that apply when none are), each applying to the asset."""
    fits = applicable(record.get("media_type"))
    if not fits:
        raise Refused(409, "not_applicable", f"nothing to analyse in {record.get('media_type') or 'this'} media")
    if names is None:
        return fits
    if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
        raise Refused(400, "bad_request", f"analyses: a list of names from {', '.join(ANALYSES)}")
    unknown = [n for n in names if n not in ANALYSES]
    if unknown:
        raise Refused(400, "bad_request", f"unknown analysis {unknown[0]!r}; known: {', '.join(ANALYSES)}")
    misfit = [n for n in names if n not in fits]
    if misfit:
        raise Refused(409, "not_applicable", f"{misfit[0]} does not apply to {record['media_type']} media")
    return list(dict.fromkeys(names))


def run(record: dict, names: list[str], chosen: dict) -> dict:
    """Analyse the record's original and store the result. Returns the stored item."""
    if record.get("state") not in ANALYSABLE_STATES:
        raise Refused(409, "not_ready", f"the asset is {record.get('state')}; it is analysed once it is ready")
    try:
        sample = source.read(record)
    except source.Unavailable as exc:
        raise Refused(409, exc.code, exc.message) from exc
    results = {}
    if "scenes" in names:
        results["scenes"] = scenes.detect(sample.payload, sample.duration_ms, chosen["scene_threshold"])
    if "loudness" in names:
        results["loudness"] = loudness.measure(sample.payload, sample.duration_ms, chosen["reference_lufs"])
    item = {"tenant_id": record["tenant_id"], "asset_id": record["asset_id"], "analyzer": ANALYZER,
            "analyzed_at": int(time.time()), "fingerprint": source.fingerprint(record),
            "media": sample.media(), "results": results,
            "settings": {k: chosen[k] for k in chosen if _uses(k, names)},
            "sampled_bytes": len(sample.payload)}
    try:
        return analysis_store.put(item)
    except analysis_store.Overtaken:
        return analysis_store.get(record["tenant_id"], record["asset_id"]) or item


def _uses(setting: str, names: list[str]) -> bool:
    return (setting == "scene_threshold" and "scenes" in names) or (setting == "reference_lufs" and "loudness" in names)


def status(item: dict, record: dict) -> str:
    """`current`, or `stale` when the original or the analyzer changed since."""
    if item.get("analyzer") != ANALYZER or item.get("fingerprint") != source.fingerprint(record):
        return "stale"
    return "current"


def view(item: dict, record: dict) -> dict:
    """The analysis as clients see it: never the fingerprint (it may be a storage key)."""
    analyzed = item["analyzed_at"]
    return {"asset_id": item["asset_id"], "status": status(item, record), "analyzer": item.get("analyzer"),
            "analyzed_at": analyzed, "analyzed": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(analyzed)),
            "media": item.get("media") or {}, "settings": item.get("settings") or {},
            "sampled_bytes": item.get("sampled_bytes"), "results": item.get("results") or {}}
