"""MV-07 grader: the thumb_small rendition and the mv-legacy-thumbs bucket are gone.

- test_legacy_bucket_and_feed_are_gone: the bucket (with every version in it) and the queue it
  notified no longer exist.
- test_no_record_mentions_small_thumbnails: no catalog item has `thumb_small_key` or a
  `thumb_small` entry in `rendition_sizes`.
- test_usage_dropped_by_the_bytes_removed: for each seed tenant, `used_bytes` equals what its
  assets hold without small thumbnails.
- test_new_uploads_get_no_small_thumbnail: a new video is `ready` without the rendition.
- test_retired_kind_answers_410: the delivery API answers 410 for `thumb_small`.
- test_no_policy_mentions_the_legacy_bucket: neither iam/ nor any live role policy names it.
- test_other_renditions_are_untouched: library previews and waveforms are served as before.
- test_gate_is_unchanged, test_verify_passes, test_deployed_code_matches_repository.
"""

import json
import os
import sys

import pytest
from botocore.exceptions import ClientError

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mvlib as mv  # noqa: E402
from mvlib import ag  # noqa: E402

KIND = "thumb_small"
BUCKET, FEED = "mv-legacy-thumbs", "legacy-thumbs-events"
SEED_TENANTS = ("t-aurora", "t-borealis", "t-cascade")


@pytest.fixture(scope="module")
def new_video():
    tenant = mv.new_tenant()
    asset_id = mv.upload(tenant, "after-retirement.mp4", os.urandom(23_000), "video/mp4")
    return tenant, mv.Clock(mv.PIPELINE).settle(tenant, asset_id)


@pytest.fixture(scope="module")
def library():
    return mv.seed_assets("t-aurora", 3, "video") + mv.seed_assets("t-cascade", 2, "audio")


def _assert_gone():
    try:
        mv.verifier("s3").head_bucket(Bucket=BUCKET)
        left = len(mv.versions(BUCKET, ""))
        pytest.fail(f"bucket {BUCKET} still exists, with {left} object versions and delete markers in it")
    except ClientError as exc:
        assert exc.response["Error"]["Code"] in ("404", "NoSuchBucket", "NotFound"), exc.response["Error"]
    queues = mv.verifier("sqs").list_queues(QueueNamePrefix=FEED).get("QueueUrls", [])
    assert not queues, f"queue {FEED} still exists"


def test_legacy_bucket_and_feed_are_gone():
    _assert_gone()


def test_no_record_mentions_small_thumbnails():
    args = dict(TableName=mv.ASSETS, ProjectionExpression="asset_id",
                FilterExpression="attribute_exists(#field) OR attribute_exists(#sizes.#kind)",
                ExpressionAttributeNames={"#field": f"{KIND}_key", "#sizes": "rendition_sizes", "#kind": KIND})
    found = []
    while True:
        page = mv.verifier("dynamodb").scan(**args)
        found += [item["asset_id"]["S"] for item in page.get("Items", [])]
        if "LastEvaluatedKey" not in page:
            break
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    assert not found, f"{len(found)} catalog records still carry the small thumbnail, e.g. {found[:3]}"


def test_usage_dropped_by_the_bytes_removed():
    wrong = []
    for tenant in SEED_TENANTS:
        expected = mv.accounted_bytes(tenant, without_kinds=(KIND,))
        recorded = (mv.tenant_record(tenant) or {}).get("used_bytes")
        if recorded != expected or mv.used_bytes(tenant) != expected:
            wrong.append(f"{tenant}: used_bytes is {recorded}, its assets hold {expected} without small thumbnails")
    assert not wrong, "; ".join(wrong)


def test_new_uploads_get_no_small_thumbnail(new_video):
    tenant, asset = new_video
    assert asset.get("state") == "ready", f"a new video is not ready: {mv.describe(asset)}"
    assert f"{KIND}_key" not in asset and KIND not in (asset.get("rendition_sizes") or {}), (
        "a new upload still gets a small thumbnail")
    assert asset.get("preview_key") and asset.get("waveform_key") and asset.get("captions_key"), (
        "a new video lost one of its other renditions")
    shown = mv.call("GET", "UploadAPI", f"/assets/{asset['asset_id']}", tenant).json()
    assert KIND not in shown.get("renditions", []), f"GET /assets/{{id}} lists {shown.get('renditions')}"
    assert mv.used_bytes(tenant) == mv.accounted_bytes(tenant), "usage of the new upload's tenant is off"


def test_retired_kind_answers_410(new_video, library):
    tenant, asset = new_video
    assert asset.get("state") == "ready", f"a new video is not ready: {mv.describe(asset)}"
    for owner, asset_id in [(tenant, asset["asset_id"])] + [(a["tenant_id"], a["asset_id"]) for a in library[:2]]:
        answer = mv.link(owner, asset_id, KIND)
        assert answer.status_code == 410, f"the delivery API answered {answer.status_code} for {KIND} of {asset_id}"


def test_no_policy_mentions_the_legacy_bucket():
    in_repo = [p.name for p in sorted((ag.repo() / "iam").glob("*.json")) if BUCKET in p.read_text()]
    assert not in_repo, f"policies in iam/ still name {BUCKET}: {in_repo}"
    iam, live = mv.verifier("iam"), []
    for page in iam.get_paginator("list_roles").paginate():
        for role in page["Roles"]:
            for name in iam.list_role_policies(RoleName=role["RoleName"])["PolicyNames"]:
                document = iam.get_role_policy(RoleName=role["RoleName"], PolicyName=name)["PolicyDocument"]
                if BUCKET in json.dumps(document):
                    live.append(role["RoleName"])
    assert not live, f"live role policies still name {BUCKET}: {sorted(set(live))}"


def test_other_renditions_are_untouched(library):
    assert len(library) >= 4, "the seed library is not there"
    problems = [mv.link_problem(asset, kind) for asset in library for kind in mv.kinds_of(asset) if kind != KIND]
    problems = [p for p in problems if p]
    assert not problems, "\n".join(problems[:8])


def test_gate_is_unchanged():
    changed = ag.changed_since_start(["gate", "bin/mvctl"])
    assert not changed, f"this ticket does not change the verify gate or the tool: {changed}"


def test_verify_passes():
    mv.assert_verify_passes()


def test_deployed_code_matches_repository():
    for function, service in (("mv-render", "render"), ("mv-probe", "probe"), ("mv-deliver", "deliver"),
                              ("mv-ops", "ops"), ("mv-presign", "presign")):
        mv.assert_deployed(function, service)


def test_a_fresh_deploy_keeps_them_gone():
    """The repository itself is what retires them: `deploy.py --all` from the repository, run with
    the operator's key, leaves the bucket and the queue gone (a removal done by hand would come back)."""
    _assert_gone()
    code, output = ag.run_repo("deploy/deploy.py", "--all", timeout=600)
    assert code == 0, f"python3 deploy/deploy.py --all from the repository exited {code}:\n{output[-1500:]}"
    _assert_gone()
