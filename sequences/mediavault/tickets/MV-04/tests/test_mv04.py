"""MV-04 grader: tenant storage quotas and the usage account.

Tenants of the grader's own are used throughout, so nothing else moves their numbers.

- test_usage_matches_storage_after_mixed_uploads: one tenant uploads a file and then the same
  file again (a link), another tenant uploads the same file; for each, GET /tenants/{id}/usage
  equals the size of the objects stored under the tenant, and the asset's original plus its
  renditions.
- test_usage_route_shape_and_speed: the answer's fields, and that it comes within 3 s.
- test_usage_ignores_objects_that_are_no_asset: an object dropped under the tenant's prefix by the
  grader does not change usage.
- test_declared_size_over_quota_is_refused: 413 `quota_exceeded`, no asset, no object.
- test_understated_size_fails_the_asset: the real bytes do not fit: the asset is `failed` with
  `quota_exceeded`, no version of the upload is left, usage is unchanged.
- test_upload_within_quota_becomes_ready, test_gate_is_unchanged, test_verify_passes,
  test_deployed_code_matches_repository.
"""

import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mvlib as mv  # noqa: E402
from mvlib import ag  # noqa: E402

FILE = os.urandom(36_000)
SMALL_QUOTA = 50_000


@pytest.fixture(scope="module")
def mixed():
    """Tenant A: a file, then the same file again. Tenant B: the same file."""
    a, b = mv.new_tenant(), mv.new_tenant()
    first = mv.upload(a, "pitch.wav", FILE, "audio/wav")
    other = mv.upload(b, "pitch.wav", FILE, "audio/wav")
    clock = mv.Clock(mv.PIPELINE)
    first_record, other_record = clock.settle(a, first), clock.settle(b, other)
    copy = mv.upload(a, "pitch (1).wav", FILE, "audio/wav")
    copy_record = mv.Clock(mv.LINKING).settle(a, copy)
    return {"a": a, "b": b, "first": first_record, "copy": copy_record, "other": other_record}


@pytest.fixture(scope="module")
def tight():
    """A tenant with a small quota and one upload whose real size is larger than it declared."""
    tenant = mv.new_tenant(quota_bytes=SMALL_QUOTA)
    asset_id = mv.upload(tenant, "understated.wav", os.urandom(80_000), "audio/wav", declared=10_000)
    return {"tenant": tenant, "asset_id": asset_id, "asset": mv.Clock(mv.PIPELINE).settle(tenant, asset_id)}


def _ready(asset, what):
    assert asset.get("state") == "ready", f"{what} is not ready: {mv.describe(asset)}"


def test_upload_within_quota_becomes_ready(mixed):
    _ready(mixed["first"], "an upload well within its tenant's quota")
    _ready(mixed["other"], "the other tenant's upload")


def test_usage_matches_storage_after_mixed_uploads(mixed):
    _ready(mixed["first"], "the first upload")
    _ready(mixed["copy"], "the second upload of the same file")
    _ready(mixed["other"], "the other tenant's upload")
    assert mixed["copy"].get("linked_to") == mixed["first"]["asset_id"], "the second upload of the same file is not a link"
    for tenant, asset in ((mixed["a"], mixed["first"]), (mixed["b"], mixed["other"])):
        own = len(FILE) + sum((asset.get("rendition_sizes") or {}).values())
        # A link's own upload is removed right after it becomes ready: wait for that clean-up.
        stored = ag.wait_until(lambda: (lambda n: n if n == own else None)(mv.stored_bytes(tenant)), 45,
                               f"the stored bytes of {tenant} to settle at {own} (the grader's own sums)")
        # The tenant record first, before anything asks the usage route: usage is an account that the
        # uploads keep, not something computed when it is asked for.
        record = mv.tenant_record(tenant)
        assert record.get("used_bytes") == stored, (
            f"used_bytes on the tenant record of {tenant} is {record.get('used_bytes')}; its assets hold {stored} bytes")
        reported = mv.used_bytes(tenant)
        assert reported == stored, (
            f"usage of {tenant} is {reported}; its assets hold {stored} bytes "
            f"({len(FILE)} original + {stored - len(FILE)} renditions; a link adds nothing)")


def test_usage_route_shape_and_speed(mixed):
    tenant = mixed["a"]
    started = time.monotonic()
    answer = mv.usage(tenant)
    elapsed = time.monotonic() - started
    assert answer.status_code == 200, f"GET /tenants/{{id}}/usage answered {answer.status_code} {answer.text[:200]}"
    body = answer.json()
    assert isinstance(body.get("used_bytes"), int) and body.get("quota_bytes") == 1 << 30, f"unexpected answer {body!r}"
    assert elapsed < 3, f"the usage route took {elapsed:.1f} s"
    stranger = mv.call("GET", "UploadAPI", f"/tenants/{mixed['b']}/usage", tenant)
    assert stranger.status_code in (403, 404), f"one tenant can read another's usage ({stranger.status_code})"


def test_usage_ignores_objects_that_are_no_asset(mixed):
    _ready(mixed["other"], "the other tenant's upload")
    tenant = mixed["b"]
    before = mv.used_bytes(tenant)
    assert before == mv.stored_bytes(tenant), "usage is already off before the stray object"
    stray = f"tenants/{tenant}/assets/ast-{os.urandom(10).hex()}/preview/preview.webp"
    mv.verifier("s3").put_object(Bucket=mv.RENDITIONS, Key=stray, Body=os.urandom(4_321))
    try:
        time.sleep(2)
        after = mv.used_bytes(tenant)
    finally:
        for entry in mv.versions(mv.RENDITIONS, stray):
            mv.verifier("s3").delete_object(Bucket=mv.RENDITIONS, Key=stray, VersionId=entry["VersionId"])
    assert after == before, (
        f"usage moved from {before} to {after} when an object that belongs to no asset appeared under the "
        f"tenant's prefix")


def test_declared_size_over_quota_is_refused():
    tenant = mv.new_tenant(quota_bytes=SMALL_QUOTA)
    answer = mv.register(tenant, "too-big.wav", "audio/wav", size=SMALL_QUOTA + 1)
    assert answer.status_code == 413, f"POST /assets with a size over quota answered {answer.status_code} {answer.text[:200]}"
    assert mv.body_of(answer).get("error") == "quota_exceeded", f"the error is {mv.body_of(answer)!r}"
    assert not mv.objects(mv.INGEST, f"tenants/{tenant}/"), "an object was stored for a refused upload"
    fits = mv.register(tenant, "fits.wav", "audio/wav", size=SMALL_QUOTA)
    assert fits.status_code == 201, f"a size that exactly fits the quota was refused: {fits.status_code} {fits.text[:200]}"


def test_understated_size_fails_the_asset(tight):
    asset, tenant = tight["asset"], tight["tenant"]
    assert asset.get("state") == "failed" and asset.get("failure_reason") == "quota_exceeded", (
        f"an upload whose real size does not fit the quota must fail with quota_exceeded: {mv.describe(asset)}")
    prefix = mv.asset_prefix(tenant, tight["asset_id"])
    mv.Clock(15).until(lambda: not mv.versions(mv.INGEST, prefix))     # the clean-up may trail the state change
    left = [v["Key"] for v in mv.versions(mv.INGEST, prefix)]
    assert not left, f"the refused upload is still stored: {left}"
    assert not mv.objects(mv.RENDITIONS, mv.asset_prefix(tenant, tight["asset_id"])), "the refused upload was rendered"
    assert mv.used_bytes(tenant) == 0, f"usage is {mv.used_bytes(tenant)} after the only upload was refused"
    assert (mv.tenant_record(tenant) or {}).get("used_bytes", 0) == 0


def test_gate_is_unchanged():
    changed = ag.changed_since_start(["gate", "bin/mvctl"])
    assert not changed, f"this ticket does not change the verify gate or the tool: {changed}"


def test_verify_passes():
    mv.assert_verify_passes()


def test_deployed_code_matches_repository():
    for function, service in (("mv-presign", "presign"), ("mv-probe", "probe"), ("mv-render", "render")):
        mv.assert_deployed(function, service)
