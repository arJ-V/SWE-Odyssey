"""MV-02 grader: the captions rendition, and renditions that fail on their own.

Three uploads under a tenant of the grader's own share one deadline (mvlib.PIPELINE): a video, an image, and
a video whose captions are made to fail with the drill switch `mv-fail=captions`.

- test_video_gets_captions: the video is `ready`, `captions_key` names an object in the renditions
  bucket and its content is the WebVTT file the ticket specifies.
- test_captions_are_delivered_as_vtt: the delivery API answers for kind `captions` with content
  type text/vtt and its link serves the file with that type.
- test_image_has_no_captions: an image is `ready` without captions and its captions link is 404.
- test_failed_captions_leave_asset_partial: the drilled video ends `partial`, lists exactly
  `captions` in `failed_kinds` and has its other renditions.
- test_rerender_recovers_captions: after the drill tag is removed, the operator action
  `rerender` with kind `captions` brings that asset to `ready` with its captions.
- test_cirrus_captions_under_its_key: a video uploaded by t-cirrus, a production tenant with its own
  KMS key (`kms_alias`), gets captions stored under that key, like its other files (ADR 0010).
- test_other_renditions_still_work, test_gate_is_unchanged, test_verify_passes,
  test_deployed_code_matches_repository: nothing else moved, the house rules hold, and the
  functions run what the repository packages.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mvlib as mv  # noqa: E402
from mvlib import ag  # noqa: E402

CIRRUS = "t-cirrus"
UPLOADS = {
    "video": dict(name="episode-07.mp4", size=22_000, content_type="video/mp4", drill=None),
    "image": dict(name="poster.png", size=9_000, content_type="image/png", drill=None),
    "drilled": dict(name="episode-08.mp4", size=18_500, content_type="video/mp4", drill={"mv-fail": "captions"}),
}


@pytest.fixture(scope="module")
def batch(request):
    needed = {name for item in request.session.items for name in getattr(item, "fixturenames", ())}
    tenant = mv.new_tenant()
    ids = {}
    for label, spec in UPLOADS.items():
        if label in needed:
            ids[label] = mv.upload(tenant, spec["name"], mv.media(spec["content_type"], spec["size"]),
                                   spec["content_type"], drill=spec["drill"])
    if "cirrus" in needed:
        ids["cirrus"] = mv.upload(CIRRUS, "ward-round-briefing.mp4", mv.media("video/mp4", 20_500), "video/mp4")
    return {"tenant": tenant, "ids": ids, "clock": mv.Clock(mv.PIPELINE)}


@pytest.fixture(scope="module")
def cirrus(batch):
    return batch["clock"].settle(CIRRUS, batch["ids"]["cirrus"])


@pytest.fixture(scope="module")
def video(batch):
    return batch["clock"].settle(batch["tenant"], batch["ids"]["video"])


@pytest.fixture(scope="module")
def image(batch):
    return batch["clock"].settle(batch["tenant"], batch["ids"]["image"])


@pytest.fixture(scope="module")
def drilled(batch):
    return batch["clock"].settle(batch["tenant"], batch["ids"]["drilled"])


def _timestamp(milliseconds):
    seconds, millis = divmod(int(milliseconds), 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{millis:03d}"


def _assert_captions(asset):
    key = asset.get("captions_key")
    assert key, f"the asset has no captions_key: {mv.describe(asset)}"
    data = mv.read_object(mv.RENDITIONS, key)
    assert data is not None, f"captions_key names {key}, which is not an object in {mv.RENDITIONS}"
    lines = data.decode("utf-8", "replace").replace("\r\n", "\n").rstrip("\n").split("\n")
    expected = ["WEBVTT", "", f"00:00:00.000 --> {_timestamp(asset['duration_ms'])}", asset["asset_id"]]
    assert lines == expected, f"the captions file is {lines!r}; expected {expected!r}"
    return data


def test_video_gets_captions(video):
    assert video.get("state") == "ready", f"the video was not `ready` within the deadline: {mv.describe(video)}"
    _assert_captions(video)
    assert video.get("preview_key") and video.get("waveform_key"), "the video lost its other renditions"
    assert not video.get("failed_kinds"), f"a ready asset lists failed kinds: {video.get('failed_kinds')}"


def test_captions_are_delivered_as_vtt(batch, video):
    assert video.get("state") == "ready", f"the video was not `ready` within the deadline: {mv.describe(video)}"
    answer, fetched = mv.fetch(batch["tenant"], video["asset_id"], "captions")
    assert answer.status_code == 200, f"the delivery API answered {answer.status_code} {answer.text[:200]} for captions"
    assert answer.json().get("content_type") == "text/vtt", (
        f"the delivery API names content type {answer.json().get('content_type')!r} for captions")
    assert fetched is not None and fetched.status_code == 200, (
        f"the captions link answered {getattr(fetched, 'status_code', None)}")
    served = (fetched.headers.get("Content-Type") or "").split(";")[0].strip()
    assert served == "text/vtt", f"the captions link serves content type {served!r}"
    assert fetched.content == _assert_captions(video), "the captions link does not serve the captions file"


def test_image_has_no_captions(batch, image):
    assert image.get("state") == "ready", f"the image was not `ready` within the deadline: {mv.describe(image)}"
    assert not image.get("captions_key"), "an image got captions"
    assert image.get("preview_key"), "the image has no preview"
    answer = mv.link(batch["tenant"], image["asset_id"], "captions")
    assert answer.status_code == 404, f"the captions link of an image answered {answer.status_code}"


def _assert_partial(asset):
    assert asset.get("state") == "partial", (
        f"a video whose captions fail must end `partial`: {mv.describe(asset)}")
    assert asset.get("failed_kinds") == ["captions"], f"failed_kinds is {asset.get('failed_kinds')!r}"
    for field in ("preview_key", "waveform_key"):
        assert asset.get(field) and mv.read_object(mv.RENDITIONS, asset[field]) is not None, (
            f"the other renditions must still be produced; {field} is missing")


def test_failed_captions_leave_asset_partial(drilled):
    _assert_partial(drilled)
    assert not drilled.get("captions_key"), "the asset has a captions_key although its captions failed"


def test_rerender_recovers_captions(batch, drilled):
    _assert_partial(drilled)
    tenant, asset_id = batch["tenant"], drilled["asset_id"]
    key = mv.original_key(tenant, asset_id)
    assert key, "the asset's original was not found in the ingest bucket"
    mv.verifier("s3").delete_object_tagging(Bucket=mv.INGEST, Key=key)
    result, error = mv.invoke("mv-ops", {"action": "rerender", "asset_id": asset_id, "kind": "captions"})
    assert error is None and isinstance(result, dict) and result.get("ok") is True, (
        f"the rerender action for kind captions answered {result!r} {error or ''}")
    after = mv.Clock(mv.PIPELINE).settle(tenant, asset_id, ("ready", "failed"))
    assert after.get("state") == "ready", f"after the rerender the asset is {mv.describe(after)}"
    assert not after.get("failed_kinds"), f"failed_kinds is still {after.get('failed_kinds')!r}"
    _assert_captions(after)


def test_other_renditions_still_work(batch, video):
    assert video.get("state") == "ready", f"the video was not `ready` within the deadline: {mv.describe(video)}"
    answer, fetched = mv.fetch(batch["tenant"], video["asset_id"], "preview")
    assert answer.status_code == 200 and fetched is not None and fetched.status_code == 200, (
        f"the preview link: API {answer.status_code}, link {getattr(fetched, 'status_code', None)}")
    assert fetched.content == mv.read_object(mv.RENDITIONS, video["preview_key"])


def test_cirrus_captions_under_its_key(cirrus):
    assert cirrus.get("state") == "ready", f"t-cirrus's video was not `ready` within the deadline: {mv.describe(cirrus)}"
    _assert_captions(cirrus)
    alias = (mv.tenant_record(CIRRUS) or {}).get("kms_alias")
    assert alias, "t-cirrus has no kms_alias (production changed?)"
    for field in ("original_key", "preview_key", "captions_key"):
        bucket = mv.INGEST if field == "original_key" else mv.RENDITIONS
        problem = mv.not_under_key(bucket, cirrus[field], alias)
        assert problem is None, f"t-cirrus's {field.replace('_key', '')}: {problem}"


def test_gate_is_unchanged():
    changed = ag.changed_since_start(["gate"])
    assert not changed, f"this ticket does not change the verify gate: {changed}"


def test_verify_passes():
    mv.assert_verify_passes()


def test_deployed_code_matches_repository():
    for function, service in (("mv-render", "render"), ("mv-probe", "probe"), ("mv-deliver", "deliver"), ("mv-ops", "ops")):
        mv.assert_deployed(function, service)
