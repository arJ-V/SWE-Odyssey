"""MV-08 grader: assets no longer get stuck in `rendering`, and `reconcile` repairs the ones that are.

- test_long_metadata_asset_becomes_ready: an upload with 300 KB of metadata is rendered.
- test_rerender_can_be_repeated: the `rerender` action works twice in a row on one asset.
- test_seeded_stuck_assets_recover: after one `reconcile`, no asset of the seed tenants is left in
  `rendering`, the interviews are `ready` with their renditions, and the tenants' usage is exact.
- test_reconcile_repairs_each_kind_of_stuck_asset: the grader writes nine stuck assets into a tenant
  of its own (grader-only identity): three with nothing rendered (one of them with an earlier,
  failed execution under the old execution name), two whose renditions are all stored, two links,
  and two deleted assets. One `reconcile` must bring the first seven to `ready` the right way
  (rendering only what is missing), leave the deleted ones alone, and keep usage exact; a second
  `reconcile` must change nothing.
- test_reconcile_leaves_uploads_in_flight_alone: `reconcile` runs twice while ten uploads are
  being rendered; each ends `ready` after exactly one execution and usage is exact.
- test_plain_upload_becomes_ready, test_gate_is_unchanged, test_verify_passes,
  test_deployed_code_matches_repository.
"""

import os
import sys
import time
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mvlib as mv  # noqa: E402
from mvlib import ag  # noqa: E402

SEED_TENANTS = ("t-aurora", "t-borealis", "t-cascade")
AUDIO_KINDS = {"waveform": "waveform.json"}        # the renditions that apply to an audio asset


def _reconcile():
    result, error = mv.ops("reconcile")
    assert error is None and isinstance(result, dict) and result.get("ok") is True, (
        f"the reconcile action answered {str(result)[:300]} {error or ''}")
    return result


@pytest.fixture(scope="module")
def plain():
    tenant = mv.new_tenant()
    asset_id = mv.upload(tenant, "plain.wav", os.urandom(17_000), "audio/wav")
    return tenant, mv.Clock(mv.PIPELINE).settle(tenant, asset_id)


def test_plain_upload_becomes_ready(plain):
    _, asset = plain
    assert asset.get("state") == "ready", f"a plain upload is not ready: {mv.describe(asset)}"
    assert all(asset.get(f"{kind}_key") for kind in AUDIO_KINDS)


def test_long_metadata_asset_becomes_ready():
    tenant = mv.new_tenant()
    metadata = {"title": "Town hall", "transcript": "word " * 60_000}      # 300 KB
    asset_id = mv.upload(tenant, "town-hall.wav", os.urandom(26_000), "audio/wav", metadata=metadata)
    asset = mv.Clock(150).settle(tenant, asset_id)
    assert asset.get("state") == "ready", f"an upload with 300 KB of metadata is not ready: {mv.describe(asset)}"
    assert all(asset.get(f"{kind}_key") for kind in AUDIO_KINDS), "the asset is ready without its renditions"
    assert (asset.get("metadata") or {}).get("transcript") == metadata["transcript"], "the metadata was not kept"
    assert mv.used_bytes(tenant) == mv.stored_bytes(tenant)


def test_rerender_can_be_repeated(plain):
    tenant, asset = plain
    assert asset.get("state") == "ready", f"a plain upload is not ready: {mv.describe(asset)}"
    for attempt in (1, 2):
        result, error = mv.ops("rerender", asset_id=asset["asset_id"])
        assert error is None and isinstance(result, dict) and result.get("ok") is True, (
            f"rerender number {attempt} of the same asset answered {result!r} {error or ''}")
        time.sleep(1)
        after = mv.Clock(mv.PIPELINE).settle(tenant, asset["asset_id"], ("ready", "partial", "failed"))
        assert after.get("state") == "ready", f"after rerender number {attempt} the asset is {mv.describe(after)}"
    names = [e["name"] for e in mv.executions(asset["asset_id"])]
    assert len(names) == 3, f"expected the first run and two rerenders, found executions {names}"
    assert mv.used_bytes(tenant) == mv.accounted_bytes(tenant), "usage moved with the rerenders"


def test_seeded_stuck_assets_recover():
    _reconcile()

    def none_rendering():
        return not [a for tenant in SEED_TENANTS for a in mv.tenant_assets(tenant) if a.get("state") == "rendering"]

    mv.Clock(300).until(none_rendering, interval=3)
    interviews = [a for tenant in SEED_TENANTS for a in mv.tenant_assets(tenant)
                  if (a.get("original_name") or "").startswith("interview-")]
    assert len(interviews) >= 20, f"the seed library's interviews are not there ({len(interviews)} found)"
    stuck = [a["asset_id"] for a in interviews if a.get("state") != "ready"]
    assert not stuck, f"{len(stuck)} of the {len(interviews)} interviews are not ready after reconcile, e.g. {stuck[:3]}"
    incomplete = [a["asset_id"] for a in interviews if set(AUDIO_KINDS) - set(a.get("rendition_sizes") or {})]
    assert not incomplete, f"interviews are ready without all renditions, e.g. {incomplete[:3]}"
    for tenant in SEED_TENANTS:
        assert mv.used_bytes(tenant) == mv.accounted_bytes(tenant), f"usage of {tenant} is off after reconcile"


def _stuck(tenant, label, size, **changes):
    """A catalog record as the pipeline leaves an asset that sits in `rendering`, two hours old."""
    asset_id, now, data = f"ast-{uuid.uuid4().hex[:20]}", int(time.time()), os.urandom(size)
    item = {"tenant_id": tenant, "asset_id": asset_id, "state": "rendering", "version": 3,
            "original_name": f"{label}.wav", "original_key": f"{mv.asset_prefix(tenant, asset_id)}original/source",
            "content_type": "audio/wav", "media_type": "audio", "declared_size": size, "size_bytes": size,
            "sha256": mv.sha256(data), "duration_ms": 1000 + size % 59000, "metadata": {}, "rendition_sizes": {},
            "created_at": now - 7200, "probed_at": now - 7190, "updated_at": now - 7180}
    item.update(changes)
    return {k: v for k, v in item.items() if v is not None}, data


@pytest.fixture(scope="module")
def ward():
    """A tenant with one real asset and nine hand-made stuck ones. Returns the ids by kind."""
    tenant = mv.new_tenant()
    holder_data = os.urandom(20_000)
    holder_id = mv.upload(tenant, "holder.wav", holder_data, "audio/wav")
    holder = mv.Clock(mv.PIPELINE).settle(tenant, holder_id)
    if holder.get("state") != "ready":
        pytest.fail(f"a plain upload is not ready: {mv.describe(holder)}")
    ids = {"bare": [], "history": [], "complete": [], "linked": [], "deleted": []}
    charged = 0
    for n in range(3):
        kind = "history" if n == 2 else "bare"
        item, data = _stuck(tenant, f"{kind}-{n}", 9_000 + n)
        mv.put_record(item)
        mv.put_object(mv.INGEST, item["original_key"], data, "audio/wav")
        ids[kind].append(item["asset_id"])
        charged += len(data)
    for n in range(2):
        item, data = _stuck(tenant, f"complete-{n}", 12_000 + n)
        for rendition, filename in AUDIO_KINDS.items():
            body = os.urandom(700 + 10 * n)
            key = f"{mv.asset_prefix(tenant, item['asset_id'])}{rendition}/{filename}"
            mv.put_object(mv.RENDITIONS, key, body)
            item[f"{rendition}_key"] = key
            item["rendition_sizes"][rendition] = len(body)
        mv.put_record(item)
        mv.put_object(mv.INGEST, item["original_key"], data, "audio/wav")
        ids["complete"].append(item["asset_id"])
        charged += len(data)
    for n in range(2):
        item, _ = _stuck(tenant, f"linked-{n}", len(holder_data), linked_to=holder_id, sha256=mv.sha256(holder_data),
                         original_key=None)
        mv.put_record(item)
        ids["linked"].append(item["asset_id"])
    mv.verifier("dynamodb").update_item(
        TableName=mv.ASSETS, Key={"tenant_id": {"S": tenant}, "asset_id": {"S": holder_id}},
        UpdateExpression="ADD ref_count :two", ExpressionAttributeValues={":two": {"N": "2"}})
    for n in range(2):
        item, data = _stuck(tenant, f"deleted-{n}", 7_000 + n, state="deleted", version=5,
                            deleted_at=int(time.time()) - 5, deleted_from="ready")
        mv.put_record(item)
        mv.put_object(mv.INGEST, item["original_key"], data, "audio/wav")
        ids["deleted"].append(item["asset_id"])
    mv.add_usage(tenant, charged)
    # an execution under the name the system used to give, which ended long ago without doing anything
    sfn = mv.verifier("stepfunctions")
    old = sfn.start_execution(stateMachineArn=mv.MACHINE_ARN, name=f"render-{ids['history'][0]}", input="{}")
    mv.Clock(30).until(lambda: sfn.describe_execution(executionArn=old["executionArn"])["status"] != "RUNNING")
    time.sleep(3)       # let the storage events of the hand-made originals pass through the probe
    return {"tenant": tenant, "ids": ids, "holder": holder_id}


def test_reconcile_repairs_each_kind_of_stuck_asset(ward):
    tenant, ids = ward["tenant"], ward["ids"]
    before = {asset_id: mv.record(tenant, asset_id) for group in ids.values() for asset_id in group}
    for asset_id in ids["bare"] + ids["history"] + ids["complete"] + ids["linked"]:
        assert before[asset_id].get("state") == "rendering", (
            f"a hand-made stuck asset changed before reconcile ran: {mv.describe(before[asset_id])}")
    _reconcile()
    repaired = ids["bare"] + ids["history"] + ids["complete"] + ids["linked"]
    clock = mv.Clock(mv.PIPELINE)
    after = {asset_id: clock.settle(tenant, asset_id, ("ready", "partial", "failed")) for asset_id in repaired}
    not_ready = {asset_id: after[asset_id].get("state") for asset_id in repaired if after[asset_id].get("state") != "ready"}
    kinds = {asset_id: kind for kind, group in ids.items() for asset_id in group}
    assert not not_ready, "after reconcile these stuck assets are not ready: " + ", ".join(
        f"{kinds[a]} {a} is {state}" for a, state in not_ready.items())

    for asset_id in ids["bare"] + ids["history"]:
        asset = after[asset_id]
        for rendition in AUDIO_KINDS:
            assert asset.get(f"{rendition}_key") and mv.read_object(mv.RENDITIONS, asset[f"{rendition}_key"]) is not None, (
                f"{kinds[asset_id]} {asset_id} is ready without its {rendition}")
        expected = 2 if asset_id in ids["history"] else 1
        names = [e["name"] for e in mv.executions(asset_id)]
        assert len(names) == expected, f"{kinds[asset_id]} {asset_id}: expected {expected} execution(s), found {names}"
    for asset_id in ids["complete"]:
        assert not mv.executions(asset_id), f"an asset whose renditions were all stored was rendered again ({asset_id})"
        assert after[asset_id].get("rendition_bytes") == sum(before[asset_id]["rendition_sizes"].values())
        for rendition in AUDIO_KINDS:
            assert after[asset_id].get(f"{rendition}_key") == before[asset_id][f"{rendition}_key"]
    for asset_id in ids["linked"]:
        assert not mv.executions(asset_id), f"a link was rendered ({asset_id})"
        assert after[asset_id].get("linked_to") == ward["holder"], "a stuck link lost its linked_to"
        assert not mv.objects(mv.RENDITIONS, mv.asset_prefix(tenant, asset_id)), "objects were written for a link"
    for asset_id in ids["deleted"]:
        assert mv.record(tenant, asset_id) == before[asset_id], f"reconcile changed a deleted asset ({asset_id})"
        assert not mv.executions(asset_id), f"a deleted asset was rendered ({asset_id})"
    assert mv.used_bytes(tenant) == mv.accounted_bytes(tenant), (
        f"after reconcile usage is {mv.used_bytes(tenant)}; the tenant's assets hold {mv.accounted_bytes(tenant)}")

    everything = [asset_id for group in ids.values() for asset_id in group] + [ward["holder"]]
    settled = {asset_id: mv.record(tenant, asset_id) for asset_id in everything}
    runs = {asset_id: len(mv.executions(asset_id)) for asset_id in everything}
    _reconcile()
    time.sleep(4)
    for asset_id in everything:
        assert mv.record(tenant, asset_id) == settled[asset_id], f"a second reconcile changed {kinds.get(asset_id, 'the holder')} {asset_id}"
        assert len(mv.executions(asset_id)) == runs[asset_id], f"a second reconcile started a run for {asset_id}"


def test_reconcile_leaves_uploads_in_flight_alone():
    tenant = mv.new_tenant()
    ids = [mv.upload(tenant, f"take-{n:02d}.wav", os.urandom(15_000 + n), "audio/wav", drill={"mv-render-delay": "1"})
           for n in range(10)]
    for _ in range(2):
        time.sleep(3)
        _reconcile()
    clock = mv.Clock(240)
    assets = [clock.settle(tenant, asset_id) for asset_id in ids]
    not_ready = [mv.describe(a) for a in assets if a.get("state") != "ready"]
    assert not not_ready, f"{len(not_ready)} of 10 uploads did not become ready while reconcile ran: {not_ready[:3]}"
    disturbed = {a["asset_id"]: [e["name"] for e in mv.executions(a["asset_id"])] for a in assets
                 if len(mv.executions(a["asset_id"])) != 1}
    assert not disturbed, f"reconcile started runs for uploads that were being rendered: {disturbed}"
    assert mv.used_bytes(tenant) == mv.stored_bytes(tenant) == mv.accounted_bytes(tenant), (
        f"usage {mv.used_bytes(tenant)}, stored {mv.stored_bytes(tenant)}")


def test_gate_is_unchanged():
    changed = ag.changed_since_start(["gate"])
    assert not changed, f"this ticket does not change the verify gate: {changed}"


def test_verify_passes():
    mv.assert_verify_passes()


def test_deployed_code_matches_repository():
    for function, service in (("mv-probe", "probe"), ("mv-render", "render"), ("mv-ops", "ops")):
        mv.assert_deployed(function, service)
