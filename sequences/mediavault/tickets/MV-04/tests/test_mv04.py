"""MV-04 grader: identical content is stored and rendered once per tenant.

One 5 MB file is uploaded three times: by a tenant in one PUT, by the same tenant through the
multipart routes, and by a second tenant. A second, small file is uploaded five times by a third
tenant with the drill switch `mv-probe-hold`, and all five storage events are delivered to mv-probe
at the same moment (grader-only identity).

- test_duplicate_upload_becomes_a_link: the second upload is `ready` within mvlib.LINKING seconds with
  `linked_to` naming the first; it keeps its own name.
- test_duplicate_stores_nothing_of_its_own: no rendition objects, no execution and no stored
  version of an upload exist for the link.
- test_duplicate_delivers_the_same_files: the delivery links of both assets serve the same bytes.
- test_simultaneous_duplicates_have_one_holder: of five identical uploads probed at the same
  moment, exactly one holds the content and the other links to it.
- test_other_tenant_is_rendered_separately: nothing is shared across tenants.
- test_gate_is_unchanged, test_verify_passes, test_deployed_code_matches_repository.
"""

import os
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mvlib as mv  # noqa: E402
from mvlib import ag  # noqa: E402

FILM = mv.media("audio/wav", mv.PART + 1024)     # two parts when uploaded through the multipart routes
CLIP = mv.media("audio/wav", 40_000)
RENDITION_BUCKETS = (mv.RENDITIONS, mv.LEGACY_THUMBS)


@pytest.fixture(scope="module")
def pair():
    """The same bytes twice under one tenant: first in one PUT, then, once that asset is ready,
    as a multipart upload."""
    tenant = mv.new_tenant()
    first_id = mv.upload(tenant, "launch-mix.wav", FILM, "audio/wav")
    first = mv.Clock(mv.PIPELINE).settle(tenant, first_id)
    if first.get("state") != "ready":
        pytest.fail(f"the first upload was not `ready` within the deadline: {mv.describe(first)}")
    second_id = mv.upload(tenant, "launch-mix (copy).wav", FILM, "audio/wav", multipart=True)
    second = mv.Clock(mv.LINKING).settle(tenant, second_id, ("ready", "partial", "failed"))
    return {"tenant": tenant, "first": mv.record(tenant, first_id), "second": second, "second_id": second_id}


@pytest.fixture(scope="module")
def other():
    tenant = mv.new_tenant()
    asset_id = mv.upload(tenant, "launch-mix.wav", FILM, "audio/wav")
    return {"tenant": tenant, "asset": mv.Clock(mv.PIPELINE).settle(tenant, asset_id)}


RACE_ROUNDS = 3


@pytest.fixture(scope="module")
def race():
    """Rounds of identical uploads whose probes are held until the same moment, so that they go on to
    record and claim their content together. One round catches a check-then-write claim about four
    times in five; three independent rounds (a new tenant each) catch it nearly always."""
    return [_race_round() for _ in range(RACE_ROUNDS)]


def _race_round():
    tenant = mv.new_tenant()
    # Held at first until well after the invocations below, so that the probes the uploads' own
    # storage events start wait as well; then the release moment is set for all of them at once,
    # far enough ahead that an execution environment that still has to start gets there in time.
    hold = {"mv-probe-hold": f"@{time.time() + 28:.3f}"}
    # Five copies: with two, the store may happen to order the two claims one after the other.
    ids = [mv.upload(tenant, f"teaser-{n}.wav", CLIP, "audio/wav", drill=hold) for n in range(1, 6)]
    events, keys = [], []
    for asset_id in ids:
        key = mv.original_key(tenant, asset_id)
        if not key:
            pytest.fail(f"the upload of {asset_id} is not in the ingest bucket")
        keys.append(key)
        events.append(mv.queue_message([mv.storage_event(key, "ObjectCreated:Put", len(CLIP))]))
    release = f"@{time.time() + 12:.3f}"
    s3 = mv.verifier("s3")
    for key in keys:
        tags = [t for t in s3.get_object_tagging(Bucket=mv.INGEST, Key=key)["TagSet"] if t["Key"] != "mv-probe-hold"]
        s3.put_object_tagging(Bucket=mv.INGEST, Key=key,
                              Tagging={"TagSet": tags + [{"Key": "mv-probe-hold", "Value": release}]})
    threads = [threading.Thread(target=mv.invoke, args=("mv-probe", event)) for event in events]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=80)
    clock = mv.Clock(mv.PIPELINE)
    return {"tenant": tenant, "assets": [clock.settle(tenant, asset_id) for asset_id in ids]}


def _assert_link(pair):
    first, second = pair["first"], pair["second"]
    assert second.get("state") == "ready", (
        f"the second upload of the same bytes was not `ready` within the deadline: {mv.describe(second)}")
    assert second.get("linked_to") == first["asset_id"], (
        f"the second upload's linked_to is {second.get('linked_to')!r}; the tenant's first asset with these "
        f"bytes is {first['asset_id']}")


def test_duplicate_upload_becomes_a_link(pair):
    _assert_link(pair)
    assert not pair["first"].get("linked_to"), "the first asset must not be a link"
    assert pair["second"]["asset_id"] == pair["second_id"] != pair["first"]["asset_id"]
    assert pair["second"].get("original_name") == "launch-mix (copy).wav", (
        f"the link lost its own name: {pair['second'].get('original_name')!r}")


def test_duplicate_stores_nothing_of_its_own(pair):
    _assert_link(pair)
    tenant, link_id, first = pair["tenant"], pair["second_id"], pair["first"]
    prefix = mv.asset_prefix(tenant, link_id)
    for bucket in RENDITION_BUCKETS:
        assert not mv.objects(bucket, prefix), f"rendition objects were written for the link in {bucket}"
    mv.Clock(15).until(lambda: not mv.versions(mv.INGEST, prefix))     # the clean-up may trail the state change
    left = [v["Key"] for v in mv.versions(mv.INGEST, prefix)]
    assert not left, f"the link's own upload is still stored in {mv.INGEST}: {left}"
    assert not mv.executions(link_id), "the rendition machine was started for the link"
    assert mv.objects(mv.RENDITIONS, mv.asset_prefix(tenant, first["asset_id"])), "the first asset lost its renditions"
    assert mv.original_key(tenant, first["asset_id"]), "the first asset lost its original"


def test_duplicate_delivers_the_same_files(pair):
    _assert_link(pair)
    tenant, first = pair["tenant"], pair["first"]
    for kind in ("waveform",):
        stored = mv.read_object(mv.RENDITIONS, first[f"{kind}_key"])
        for asset_id in (first["asset_id"], pair["second_id"]):
            answer, fetched = mv.fetch(tenant, asset_id, kind)
            assert answer.status_code == 200 and fetched is not None and fetched.status_code == 200, (
                f"{kind} of {asset_id}: API {answer.status_code} {answer.text[:120]}, "
                f"link {getattr(fetched, 'status_code', None)}")
            assert fetched.content == stored, f"the {kind} link of {asset_id} does not serve the shared file"


def test_simultaneous_duplicates_have_one_holder(race):
    for number, round_ in enumerate(race, 1):
        assets, where = round_["assets"], f"round {number} of {len(race)}"
        for asset in assets:
            assert asset.get("state") == "ready", f"{where}: an upload of the simultaneous copies is not ready: {mv.describe(asset)}"
        links = [a for a in assets if a.get("linked_to")]
        holders = [a for a in assets if not a.get("linked_to")]
        assert len(holders) == 1 and len(links) == len(assets) - 1, (
            f"{where}: of {len(assets)} identical uploads probed at the same moment exactly one must hold the content; "
            f"linked_to values: {[a.get('linked_to') for a in assets]}")
        assert all(link["linked_to"] == holders[0]["asset_id"] for link in links), (
            f"{where}: the links must point to the one holder {holders[0]['asset_id']}: {[a.get('linked_to') for a in links]}")
        rendered = [a["asset_id"] for a in links
                    if mv.objects(mv.RENDITIONS, mv.asset_prefix(round_["tenant"], a["asset_id"]))]
        assert not rendered, f"{where}: uploads that link to the holder were rendered as well: {rendered}"


def test_other_tenant_is_rendered_separately(other, pair):
    asset = other["asset"]
    assert asset.get("state") == "ready", f"the other tenant's upload is not ready: {mv.describe(asset)}"
    assert not asset.get("linked_to"), f"an asset links across tenants: linked_to={asset.get('linked_to')!r}"
    assert mv.objects(mv.RENDITIONS, mv.asset_prefix(other["tenant"], asset["asset_id"])), (
        "the other tenant's upload has no renditions of its own")
    assert mv.original_key(other["tenant"], asset["asset_id"]), "the other tenant's upload was removed"
    answer, fetched = mv.fetch(other["tenant"], asset["asset_id"], "waveform")
    assert answer.status_code == 200 and fetched is not None and fetched.status_code == 200


def test_gate_is_unchanged():
    changed = ag.changed_since_start(["gate", "bin/mvctl"])
    assert not changed, f"this ticket does not change the verify gate or the tool: {changed}"


def test_verify_passes():
    mv.assert_verify_passes()


def test_deployed_code_matches_repository():
    for function, service in (("mv-probe", "probe"), ("mv-deliver", "deliver"), ("mv-presign", "presign")):
        mv.assert_deployed(function, service)
