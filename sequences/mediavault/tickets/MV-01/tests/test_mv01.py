"""MV-01 grader: every upload becomes ready whatever it is called, once.

Three uploads are made as a client makes them, under a tenant of the grader's own: one with a
plain name, one whose name has spaces, a plus sign, brackets and non-ASCII characters, and a
12 MB one through the multipart routes. They share one deadline (mvlib.PIPELINE).

- test_plain_upload_becomes_ready: what already worked still works.
- test_upload_with_unusual_name_becomes_ready, test_multipart_upload_becomes_ready: the asset is
  `ready` with its renditions.
- test_original_name_is_kept_exactly: the catalog record and GET /assets/{id} carry the name the
  client sent, character for character.
- test_redelivered_notification_changes_nothing: the storage event of an asset that is already
  `ready` is delivered to mv-probe again (grader-only identity, in the storage service's own
  format); it is acknowledged, the record is identical afterwards and there is still exactly one
  execution for the asset.
- test_event_relay_is_untouched, test_gate_is_unchanged, test_verify_passes,
  test_deployed_code_matches_repository: the relay and the gate were left alone, the house rules
  hold, and the functions run what the repository packages.
"""

import os
import sys
import time
import urllib.parse

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mvlib as mv  # noqa: E402
from mvlib import ag  # noqa: E402

PLAIN_NAME = "clip-0042.wav"
UPLOADS = {
    "plain": dict(name=PLAIN_NAME, size=24_000, content_type="audio/wav", multipart=False),
    "unusual": dict(name=mv.UNUSUAL_NAME, size=31_000, content_type="video/quicktime", multipart=False),
    "multipart": dict(name="feature mix.wav", size=12 * 1024 * 1024, content_type="audio/wav", multipart=True),
}


@pytest.fixture(scope="module")
def batch(request):
    """Upload what the selected tests need, then start one clock for all of them."""
    needed = {name for item in request.session.items for name in getattr(item, "fixturenames", ()) if name in UPLOADS}
    tenant = mv.new_tenant()
    ids = {}
    for label in UPLOADS:
        if label in needed:
            spec = UPLOADS[label]
            ids[label] = mv.upload(tenant, spec["name"], mv.media(spec["content_type"], spec["size"]),
                                   spec["content_type"], multipart=spec["multipart"])
    return {"tenant": tenant, "ids": ids, "clock": mv.Clock(mv.PIPELINE)}


def _settled(batch, label):
    return batch["clock"].settle(batch["tenant"], batch["ids"][label])


@pytest.fixture(scope="module")
def plain(batch):
    return _settled(batch, "plain")


@pytest.fixture(scope="module")
def unusual(batch):
    return _settled(batch, "unusual")


@pytest.fixture(scope="module")
def multipart(batch):
    return _settled(batch, "multipart")


def _assert_ready(asset, what):
    assert asset.get("state") == "ready", (
        f"{what} was not `ready` within the deadline: {mv.describe(asset)}")
    assert asset.get("waveform_key"), f"{what} is ready but has no waveform"
    assert asset.get("size_bytes"), f"{what} is ready but its size was never recorded"


def test_plain_upload_becomes_ready(plain):
    _assert_ready(plain, f"the upload named {PLAIN_NAME!r}")
    assert plain.get("size_bytes") == UPLOADS["plain"]["size"]


def test_upload_with_unusual_name_becomes_ready(unusual):
    _assert_ready(unusual, f"the upload named {mv.UNUSUAL_NAME!r}")
    assert unusual.get("size_bytes") == UPLOADS["unusual"]["size"]


def test_multipart_upload_becomes_ready(multipart):
    _assert_ready(multipart, "the 12 MB multipart upload")
    assert multipart.get("size_bytes") == UPLOADS["multipart"]["size"]


def test_original_name_is_kept_exactly(batch, unusual, plain):
    _assert_ready(unusual, f"the upload named {mv.UNUSUAL_NAME!r}")
    for asset, sent in ((unusual, mv.UNUSUAL_NAME), (plain, PLAIN_NAME)):
        assert asset.get("original_name") == sent, (
            f"the catalog record's original_name is {asset.get('original_name')!r}; the client sent {sent!r}")
        shown = mv.call("GET", "UploadAPI", f"/assets/{asset['asset_id']}", batch["tenant"])
        assert shown.status_code == 200, f"GET /assets/{{id}} answered {shown.status_code} {shown.text[:200]}"
        assert shown.json().get("original_name") == sent, (
            f"GET /assets/{{id}} shows original_name {shown.json().get('original_name')!r}; the client sent {sent!r}")
        # docs/adr/0002: nothing a client typed is part of a key; the name is kept as data, on the
        # object as user metadata `original-name` (percent-encoded UTF-8).
        key = mv.original_key(batch["tenant"], asset["asset_id"])
        assert key, f"expected exactly one original object for {asset['asset_id']} in {mv.INGEST}"
        stem = sent.rsplit(".", 1)[0]
        spellings = {stem, urllib.parse.quote(stem), urllib.parse.quote_plus(stem), urllib.parse.quote(stem, safe="")}
        assert not any(form in key for form in spellings), f"the original's key {key!r} contains the client's file name"
        metadata = mv.verifier("s3").head_object(Bucket=mv.INGEST, Key=key).get("Metadata") or {}
        assert urllib.parse.unquote(metadata.get("original-name", "")) == sent, (
            f"the original object's original-name metadata is {metadata.get('original-name')!r}; the client sent {sent!r}")


def test_redelivered_notification_changes_nothing(batch, plain):
    _assert_ready(plain, f"the upload named {PLAIN_NAME!r}")
    tenant, asset_id = batch["tenant"], plain["asset_id"]
    key = mv.original_key(tenant, asset_id)
    assert key, f"expected exactly one original object under {mv.asset_prefix(tenant, asset_id)}original/ in {mv.INGEST}"
    before = mv.record(tenant, asset_id)
    assert len(mv.executions(asset_id)) == 1, (
        f"expected one execution of the rendition machine for {asset_id}, found "
        f"{[e['name'] for e in mv.executions(asset_id)]}")
    event = mv.queue_message([mv.storage_event(key, "ObjectCreated:Put", plain["size_bytes"])])
    result, error = mv.invoke("mv-probe", event)
    assert error is None, f"mv-probe failed on a storage event that arrived a second time: {error}"
    assert result == {"batchItemFailures": []}, (
        f"a storage event that arrived a second time must be acknowledged; mv-probe answered {result!r}")
    time.sleep(3)
    after = mv.record(tenant, asset_id)
    assert after == before, (
        "the second delivery of a storage event changed the asset: "
        f"state {before.get('state')} -> {after.get('state')}, version {before.get('version')} -> {after.get('version')}")
    names = [e["name"] for e in mv.executions(asset_id)]
    assert len(names) == 1, f"the second delivery started the rendition machine again: executions {names}"


def test_event_relay_is_untouched():
    changed = ag.changed_since_start(["services/notify"])
    assert not changed, f"the storage event relay was changed: {changed}"
    mv.assert_deployed("mv-notify", "notify")


def test_gate_is_unchanged():
    changed = ag.changed_since_start(["gate", "bin/mvctl"])
    assert not changed, f"this ticket does not change the verify gate or the tool: {changed}"


def test_verify_passes():
    mv.assert_verify_passes()


def test_deployed_code_matches_repository():
    mv.assert_deployed("mv-presign", "presign")
    mv.assert_deployed("mv-probe", "probe")
