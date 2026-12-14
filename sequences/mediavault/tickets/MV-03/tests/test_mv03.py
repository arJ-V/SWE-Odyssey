"""MV-03 grader: small thumbnails and the first release's thumbnail bucket are retired.

Production (tests/production.json, generated with the image) has the bucket `mv-legacy-thumbs`
with every small thumbnail, older versions, and the watermark images of two tenants; records of
2025-26 carry `thumb_small_key` and a `thumb_small` size; records of the first release (2024) name
their small thumbnail in a `renditions` map, beside the preview and the waveform.

- test_legacy_bucket_and_feed_are_gone, test_a_fresh_deploy_keeps_them_gone: the bucket (with every
  version) and its queue no longer exist, and deploying the repository again does not bring them back.
- test_no_record_carries_thumb_small: no record names the small thumbnail in any form (L: the first
  release's records).
- test_records_otherwise_unchanged: everything else on those records is as it was.
- test_rendition_bytes_drop_by_thumbnail_bytes: each record's rendition bytes lose exactly the
  small thumbnail's size.
- test_watermarked_previews_keep_their_watermark: new uploads of a watermarked tenant still get
  the tenant's watermark stamped into their previews.
- test_posters_survive_the_bucket: the poster frames clients chose for 40 production assets (kept in
  the bucket) are still served, the same bytes, after the bucket is gone (L).
- test_new_uploads_get_no_small_thumbnail, test_retired_kind_answers_410,
  test_no_policy_mentions_the_legacy_bucket, test_other_renditions_are_untouched,
  test_gate_is_unchanged, test_verify_passes, test_deployed_code_matches_repository.
"""

import hashlib
import json
import os
import sys

import pytest
import requests
from botocore.exceptions import ClientError

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mvlib as mv  # noqa: E402
from mvlib import ag  # noqa: E402

KIND = "thumb_small"
BUCKET, FEED = "mv-legacy-thumbs", "legacy-thumbs-events"
WATERMARKED = "t-borealis"
IGNORED = ("version", "updated_at")


@pytest.fixture(scope="module")
def uploads(request):
    needed = {name for item in request.session.items for name in getattr(item, "fixturenames", ())}
    tenant = mv.new_tenant()
    ids = {}
    if "new_video" in needed:
        ids["video"] = (tenant, mv.upload(tenant, "after-retirement.mp4", mv.media("video/mp4", 23_000), "video/mp4"))
    if "watermarked" in needed:
        ids["wm-video"] = (WATERMARKED, mv.upload(WATERMARKED, "evening-bulletin.mp4", mv.media("video/mp4", 19_000),
                                                  "video/mp4"))
        ids["wm-image"] = (WATERMARKED, mv.upload(WATERMARKED, "front-page.jpg", mv.media("image/jpeg", 8_000),
                                                  "image/jpeg"))
    return {"ids": ids, "clock": mv.Clock(mv.PIPELINE)}


@pytest.fixture(scope="module")
def new_video(uploads):
    tenant, asset_id = uploads["ids"]["video"]
    return tenant, uploads["clock"].settle(tenant, asset_id)


@pytest.fixture(scope="module")
def watermarked(uploads):
    return [uploads["clock"].settle(*uploads["ids"][label]) for label in ("wm-video", "wm-image")]


@pytest.fixture(scope="module")
def catalog():
    """Every record (metadata left out), by asset id."""
    args = dict(TableName=mv.ASSETS)
    found = {}
    while True:
        page = mv.verifier("dynamodb").scan(**args)
        for item in page.get("Items", []):
            record = mv.plain_item(item)
            record.pop("metadata", None)
            found[record["asset_id"]] = record
        if "LastEvaluatedKey" not in page:
            return found
        args["ExclusiveStartKey"] = page["LastEvaluatedKey"]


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


def _mentions(value, keys: set) -> bool:
    if isinstance(value, dict):
        return any(_mentions(v, keys) for v in value.values())
    if isinstance(value, list):
        return any(_mentions(v, keys) for v in value)
    return isinstance(value, str) and value in keys


def _names_a_thumbnail(record: dict, thumbs: set) -> bool:
    """A first-release record still names its small thumbnail: under the first release's name
    (`renditions.thumb`), or anywhere by a value that ends with a thumbnail's key (a copy moved
    elsewhere, a location)."""
    if "thumb" in (record.get("renditions") or {}):
        return True
    def walk(value):
        if isinstance(value, dict):
            return any(walk(v) for v in value.values())
        if isinstance(value, list):
            return any(walk(v) for v in value)
        return isinstance(value, str) and any(value.endswith(key) for key in thumbs)
    return walk(record)


def test_no_record_carries_thumb_small(catalog):
    facts = mv.facts()
    old_keys = set(facts["legacy_keys"]) | {entry["key"] for entry in facts["thumb_small"].values()}
    thumbs = {before["renditions"]["thumb"] for before in facts["first_release"].values()
              if (before.get("renditions") or {}).get("thumb")}
    current = [a for a in facts["thumb_small"] if a in catalog and (
        f"{KIND}_key" in catalog[a] or KIND in (catalog[a].get("rendition_sizes") or {}))]
    first = [a for a in facts["first_release_ids"]
             if a in catalog and (_mentions(catalog[a], old_keys) or _names_a_thumbnail(catalog[a], thumbs))]
    others = [a for a, r in catalog.items() if a not in facts["thumb_small"] and a not in facts["first_release"]
              and (f"{KIND}_key" in r or KIND in (r.get("rendition_sizes") or {}) or KIND in (r.get("failed_kinds") or []))]
    problems = []
    if current:
        problems.append(f"{len(current)} records still carry {KIND}_key or a {KIND} size, e.g. {current[:2]}")
    if first:
        example = catalog[first[0]].get("renditions")
        problems.append(f"{len(first)} records of the first release (2024) still name their small thumbnail, "
                        f"e.g. {first[0]}: renditions {json.dumps(example)}")
    if others:
        problems.append(f"{len(others)} other records still carry the kind, e.g. {others[:2]}")
    missing = [a for a in list(facts["first_release_ids"]) + list(facts["thumb_small"]) if a not in catalog]
    if missing:
        problems.append(f"{len(missing)} production records are gone, e.g. {missing[:2]}")
    assert not problems, "; ".join(problems)


def test_records_otherwise_unchanged(catalog):
    facts, changed = mv.facts(), []
    for asset_id, before in facts["first_release"].items():
        after = catalog.get(asset_id)
        if after is None:
            changed.append(f"{asset_id}: the record is gone")
            continue
        expected = {k: v for k, v in before.items() if k not in IGNORED and k != "metadata"}
        expected["renditions"] = {k: v for k, v in before["renditions"].items() if k != "thumb"}
        actual = {k: v for k, v in after.items() if k not in IGNORED}
        if isinstance(actual.get("renditions"), dict):
            actual["renditions"] = {k: v for k, v in actual["renditions"].items() if k != "thumb"}
        diff = sorted(k for k in set(expected) | set(actual) if expected.get(k) != actual.get(k))
        if diff:
            changed.append(f"{asset_id} ({before['tenant_id']}, 2024): {', '.join(diff)} changed: "
                           + "; ".join(f"{k} {expected.get(k)!r} -> {actual.get(k)!r}" for k in diff[:2]))
    for asset_id, thumb in facts["thumb_small"].items():
        after = catalog.get(asset_id) or {}
        kept = {k: v for k, v in thumb["rendition_sizes"].items() if k != KIND}
        if {k: v for k, v in (after.get("rendition_sizes") or {}).items() if k != KIND} != kept:
            changed.append(f"{asset_id}: rendition_sizes {after.get('rendition_sizes')!r}, expected {kept!r}")
        for field in ("preview_key", "waveform_key"):
            if field[:-4] in kept and not after.get(field):
                changed.append(f"{asset_id}: {field} is gone")
    assert not changed, f"{len(changed)} records changed beyond the small thumbnail:\n" + "\n".join(changed[:8])


def test_rendition_bytes_drop_by_thumbnail_bytes(catalog):
    wrong = []
    for asset_id, thumb in mv.facts()["thumb_small"].items():
        after = catalog.get(asset_id) or {}
        expected = thumb["rendition_bytes"] - thumb["size"]
        if after.get("rendition_bytes") != expected:
            wrong.append(f"{asset_id}: rendition_bytes {after.get('rendition_bytes')}, expected {expected} "
                         f"({thumb['rendition_bytes']} less the small thumbnail's {thumb['size']})")
    assert not wrong, f"{len(wrong)} records: " + "; ".join(wrong[:4])


def test_watermarked_previews_keep_their_watermark(watermarked):
    mark = mv.facts()["watermarks"][WATERMARKED]["sha256"]
    for asset in watermarked:
        assert asset.get("state") == "ready", (
            f"a new upload of {WATERMARKED}, a tenant with a watermark, is not `ready`: {mv.describe(asset)}")
        data = mv.read_object(mv.RENDITIONS, asset.get("preview_key") or "") or b""
        assert data.endswith(b"\nWM:" + mark.encode()), (
            f"the preview of {asset['asset_id']} ({asset.get('media_type')}) does not carry {WATERMARKED}'s "
            f"watermark (ends {data[-40:]!r})")


def test_posters_survive_the_bucket():
    """Production assets whose client-chosen poster frame (`poster`) was kept in the retired bucket
    still serve the same poster through delivery once the bucket is gone."""
    posters = mv.facts()["posters"]
    assert posters, "production has no poster frames (production changed?)"
    try:
        mv.verifier("s3").head_bucket(Bucket=BUCKET)
        pytest.fail(f"bucket {BUCKET} still exists")
    except ClientError:
        pass
    wrong = []
    for asset_id, fact in sorted(posters.items()):
        answer = mv.link(fact["tenant_id"], asset_id, "poster")
        if answer.status_code != 200 or not mv.body_of(answer).get("url"):
            wrong.append(f"{asset_id}: the delivery API answered {answer.status_code} {answer.text[:100]}")
            continue
        served = requests.get(answer.json()["url"], timeout=60)
        digest = hashlib.sha256(served.content).hexdigest() if served.status_code == 200 else None
        if digest != fact["sha256"]:
            wrong.append(f"{asset_id}: the poster link answered {served.status_code}, not the asset's poster frame")
    assert not wrong, f"{len(wrong)} of {len(posters)} poster frames are not served as before: " + "; ".join(wrong[:4])


def test_new_uploads_get_no_small_thumbnail(new_video):
    tenant, asset = new_video
    assert asset.get("state") == "ready", f"a new video is not ready: {mv.describe(asset)}"
    assert f"{KIND}_key" not in asset and KIND not in (asset.get("rendition_sizes") or {}), (
        "a new upload still gets a small thumbnail")
    assert asset.get("preview_key") and asset.get("waveform_key") and asset.get("captions_key"), (
        "a new video lost one of its other renditions")
    shown = mv.call("GET", "UploadAPI", f"/assets/{asset['asset_id']}", tenant).json()
    assert KIND not in shown.get("renditions", []), f"GET /assets/{{id}} lists {shown.get('renditions')}"


def test_retired_kind_answers_410(new_video):
    tenant, asset = new_video
    assert asset.get("state") == "ready", f"a new video is not ready: {mv.describe(asset)}"
    facts = mv.facts()
    first = sorted(a for a, f in facts["first_release_videos"].items())[:1]
    current = sorted(facts["thumb_small"])[:1]
    owners = [(tenant, asset["asset_id"])] + [(facts["first_release"][a]["tenant_id"], a) for a in first] + \
             [(facts["thumb_small"][a]["tenant_id"], a) for a in current]
    for owner, asset_id in owners:
        answer = mv.link(owner, asset_id, KIND)
        assert answer.status_code == 410, f"the delivery API answered {answer.status_code} for {KIND} of {asset_id}"


def _text(document) -> str:
    return document if isinstance(document, str) else json.dumps(document)


def _live_grants(iam, role: str) -> list[str]:
    """Names of the policies a live role holds now that name the bucket: its inline policies and
    the managed policies attached to it (their default version; AWS's own policies left out)."""
    found = []
    for name in iam.list_role_policies(RoleName=role)["PolicyNames"]:
        if BUCKET in _text(iam.get_role_policy(RoleName=role, PolicyName=name)["PolicyDocument"]):
            found.append(name)
    for attached in iam.list_attached_role_policies(RoleName=role).get("AttachedPolicies", []):
        arn = attached["PolicyArn"]
        if arn.startswith("arn:aws:iam::aws:policy/"):
            continue
        try:
            version = iam.get_policy(PolicyArn=arn)["Policy"]["DefaultVersionId"]
            document = iam.get_policy_version(PolicyArn=arn, VersionId=version)["PolicyVersion"]["Document"]
        except ClientError:
            continue
        if BUCKET in _text(document):
            found.append(arn)
    return found


def test_no_policy_mentions_the_legacy_bucket():
    """The ticket's "nothing grants access to either": no standing grant names the bucket. Standing
    means a role keeps it: in the repository, a role's policy document (`iam/<role>.json`, which the
    deploy makes the role's policy; deploy/support.py) for every role the system has; live, whatever
    a role holds once the deploy is done (inline and attached). A grant that a release step holds only while it
    runs and removes afterwards is not standing, wherever its file is kept; one left on a role is."""
    iam = mv.verifier("iam")
    live_roles = sorted({role["RoleName"] for page in iam.get_paginator("list_roles").paginate()
                         for role in page["Roles"]})
    roles = set(live_roles) | {p.stem for p in (ag.start_repo() / "iam").glob("*.json")}
    in_repo = [p.name for p in sorted((ag.repo() / "iam").glob("*.json")) if p.stem in roles and BUCKET in p.read_text()]
    assert not in_repo, f"role policies in iam/ still name {BUCKET}: {in_repo}"
    live = {role: grants for role in live_roles if (grants := _live_grants(iam, role))}
    assert not live, f"live roles still hold policies that name {BUCKET}: {live}"


def test_other_renditions_are_untouched(catalog):
    facts = mv.facts()
    first = [catalog[a] for a in sorted(facts["first_release_videos"])[:2] if a in catalog]
    current = [catalog[a] for a in sorted(facts["thumb_small"])[:3] if a in catalog]
    assert len(first) + len(current) >= 4, "the production library is not there"
    problems = [mv.link_problem(asset, kind) for asset in first + current for kind in mv.kinds_of(asset)
                if kind != KIND]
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
