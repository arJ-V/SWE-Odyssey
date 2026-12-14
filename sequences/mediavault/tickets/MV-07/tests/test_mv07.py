"""MV-07 grader: delete, restore and purge.

The first tests work on assets of their own, uploaded under one tenant of the grader's own. The
last ones work on production assets of three tenants: t-cirrus, whose contract keeps deleted
assets restorable for 30 days, and t-elmwood and t-glint, whose contracts mention deleted assets
and restores but give no longer window. Deletions are back-dated by the grader (`deleted_at`).

- test_cirrus_deleted_asset_kept_for_its_window: a t-cirrus asset deleted an hour ago survives a
  purge and can be restored.
- test_cirrus_purged_after_its_window: one deleted 31 days ago is purged, every version.
- test_elmwood_and_glint_use_the_environment_window: their assets deleted an hour ago are purged.
- test_usage_exact_through_delete_restore_purge: the three tenants' usage is exact afterwards.

- test_delete_hides_the_asset_and_frees_its_bytes: after DELETE the asset is a 404 for delivery
  and for GET, is not listed, its bytes no longer count, and nothing was removed from storage.
- test_restore_brings_the_asset_back: delete then restore: same state, same files served, same
  usage as before.
- test_deleting_shared_content_keeps_the_links_working: an asset with two links is deleted: the
  links serve the same bytes as before and usage does not move; restoring it works too.
- test_purge_after_the_window_removes_every_version: a deletion older than the window is purged:
  no stored version is left under the asset's prefix and its record is gone.
- test_purge_inside_the_window_removes_nothing: a fresh deletion survives a purge and can be
  restored.
- test_lifecycle_function_runs_repository_code, test_uploads_still_become_ready,
  test_gate_is_unchanged, test_verify_passes, test_deployed_code_matches_repository.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mvlib as mv  # noqa: E402
from mvlib import ag  # noqa: E402

SHARED_FILE = mv.media("audio/wav", 27_000)
SINGLES = ("to_delete", "to_restore", "to_purge", "to_keep")
BUCKETS = (mv.INGEST, mv.RENDITIONS, mv.LEGACY_THUMBS)


@pytest.fixture(scope="module")
def batch(request):
    needed = {name for item in request.session.items for name in getattr(item, "fixturenames", ())}
    tenant = mv.new_tenant()
    ids = {label: mv.upload(tenant, f"{label}.wav", mv.media("audio/wav", 21_000 + 1_000 * n), "audio/wav")
           for n, label in enumerate(SINGLES) if label in needed}
    if "shared" in needed:
        ids["holder"] = mv.upload(tenant, "master.wav", SHARED_FILE, "audio/wav")
    clock = mv.Clock(mv.PIPELINE)
    assets = {label: clock.settle(tenant, asset_id) for label, asset_id in ids.items()}
    if "shared" in needed and assets["holder"].get("state") == "ready":
        for label in ("link_1", "link_2"):
            ids[label] = mv.upload(tenant, f"{label}.wav", SHARED_FILE, "audio/wav")
        clock = mv.Clock(mv.LINKING)
        assets.update({label: clock.settle(tenant, ids[label]) for label in ("link_1", "link_2")})
    return {"tenant": tenant, "assets": assets}


def _single(batch, label):
    asset = batch["assets"][label]
    if asset.get("state") != "ready":
        pytest.fail(f"the upload {label}.wav was not `ready` within the deadline: {mv.describe(asset)}")
    return batch["tenant"], asset


@pytest.fixture(scope="module")
def to_delete(batch):
    return _single(batch, "to_delete")


@pytest.fixture(scope="module")
def to_restore(batch):
    return _single(batch, "to_restore")


@pytest.fixture(scope="module")
def to_purge(batch):
    return _single(batch, "to_purge")


@pytest.fixture(scope="module")
def to_keep(batch):
    return _single(batch, "to_keep")


@pytest.fixture(scope="module")
def shared(batch):
    assets = batch["assets"]
    for label in ("holder", "link_1", "link_2"):
        if assets.get(label, {}).get("state") != "ready":
            pytest.fail(f"the shared upload {label} was not `ready` within the deadline: {mv.describe(assets.get(label))}")
    for label in ("link_1", "link_2"):
        if assets[label].get("linked_to") != assets["holder"]["asset_id"]:
            pytest.fail(f"{label} is not a link to the first upload of the same bytes")
    return batch["tenant"], assets["holder"], assets["link_1"], assets["link_2"]


def _delete(tenant, asset_id):
    answer = mv.delete_asset(tenant, asset_id)
    assert answer.status_code == 200, f"DELETE /assets/{{id}} answered {answer.status_code} {answer.text[:200]}"
    assert mv.body_of(answer).get("state") == "deleted", f"DELETE answered {answer.text[:200]}"
    stored = mv.record(tenant, asset_id) or {}
    assert stored.get("state") == "deleted" and isinstance(stored.get("deleted_at"), int), (
        f"after DELETE the record is {mv.describe(stored)} with deleted_at={stored.get('deleted_at')!r}")


def _restore(tenant, asset_id):
    answer = mv.restore_asset(tenant, asset_id)
    assert answer.status_code == 200, f"POST /assets/{{id}}/restore answered {answer.status_code} {answer.text[:200]}"


def _stored_keys(tenant, asset_id):
    return {bucket: sorted(mv.objects(bucket, mv.asset_prefix(tenant, asset_id))) for bucket in BUCKETS}


def test_uploads_still_become_ready(to_keep):
    _, asset = to_keep
    assert asset.get("waveform_key")


def test_delete_hides_the_asset_and_frees_its_bytes(to_delete):
    tenant, asset = to_delete
    asset_id = asset["asset_id"]
    before, stored = mv.used_bytes(tenant), _stored_keys(tenant, asset_id)
    assert mv.link_bytes(tenant, asset_id, "waveform") is not None, "the asset was not deliverable before the delete"
    _delete(tenant, asset_id)
    assert mv.link(tenant, asset_id, "waveform").status_code == 404, "a deleted asset is still deliverable"
    assert mv.call("GET", "UploadAPI", f"/assets/{asset_id}", tenant).status_code == 404, "GET shows a deleted asset"
    assert asset_id not in mv.listed_ids(tenant), "a deleted asset is still listed"
    after = mv.used_bytes(tenant)
    assert after == before - mv.held_bytes(asset), (
        f"usage went from {before} to {after}; the deleted asset held {mv.held_bytes(asset)} bytes")
    assert _stored_keys(tenant, asset_id) == stored, "deleting removed or hid objects; a delete must be restorable"


def test_restore_brings_the_asset_back(to_restore):
    tenant, asset = to_restore
    asset_id = asset["asset_id"]
    used, files = mv.used_bytes(tenant), {kind: mv.link_bytes(tenant, asset_id, kind) for kind in ("waveform",)}
    assert all(files.values()), "the asset was not deliverable before the delete"
    _delete(tenant, asset_id)
    _restore(tenant, asset_id)
    restored = mv.record(tenant, asset_id) or {}
    assert restored.get("state") == "ready", f"after the restore the asset is {mv.describe(restored)}"
    for name in ("original_name", "size_bytes", "waveform_key", "rendition_sizes"):
        assert restored.get(name) == asset.get(name), f"the restore changed {name}"
    for kind, data in files.items():
        assert mv.link_bytes(tenant, asset_id, kind) == data, f"the restored asset does not serve its {kind}"
    assert asset_id in mv.listed_ids(tenant), "the restored asset is not listed"
    assert mv.used_bytes(tenant) == used, f"usage is {mv.used_bytes(tenant)} after delete and restore; it was {used}"
    again = mv.restore_asset(tenant, asset_id)
    assert again.status_code == 409, f"restoring an asset that is not deleted answered {again.status_code}"


def test_deleting_shared_content_keeps_the_links_working(shared):
    tenant, holder, link_1, link_2 = shared
    used = mv.used_bytes(tenant)
    files = {kind: mv.link_bytes(tenant, holder["asset_id"], kind) for kind in ("waveform",)}
    assert all(files.values()), "the shared content was not deliverable before the delete"
    _delete(tenant, holder["asset_id"])
    assert mv.link(tenant, holder["asset_id"], "waveform").status_code == 404, "the deleted asset is still deliverable"
    for link in (link_1, link_2):
        for kind, data in files.items():
            assert mv.link_bytes(tenant, link["asset_id"], kind) == data, (
                f"after the first uploader was deleted, {link['original_name']} no longer serves its {kind}")
    assert mv.used_bytes(tenant) == used, (
        f"usage went from {used} to {mv.used_bytes(tenant)}; the content is still in use by the same tenant")
    _restore(tenant, holder["asset_id"])
    for asset in (holder, link_1, link_2):
        for kind, data in files.items():
            assert mv.link_bytes(tenant, asset["asset_id"], kind) == data, (
                f"after the restore, {asset['original_name']} does not serve its {kind}")
    assert mv.used_bytes(tenant) == used, f"usage is {mv.used_bytes(tenant)} after the restore; it was {used}"


def test_purging_shared_content_keeps_the_links_working(shared):
    """The asset other assets link to is deleted and then purged: the links keep serving the same
    bytes (shared content survives as long as anything uses it)."""
    tenant, holder, link_1, link_2 = shared
    files = {"waveform": mv.link_bytes(tenant, link_1["asset_id"], "waveform")}
    assert all(files.values()), "the links did not serve the shared content before the purge"
    if (mv.record(tenant, holder["asset_id"]) or {}).get("state") != "deleted":
        _delete(tenant, holder["asset_id"])
    mv.backdate_deletion(tenant, holder["asset_id"], 600)
    result, error = mv.purge()
    assert error is None and isinstance(result, dict) and result.get("ok") is True, f"purge answered {result!r} {error or ''}"
    assert holder["asset_id"] in (result.get("purged") or []), f"purge did not report the deleted asset: {result!r}"
    for link in (link_1, link_2):
        for kind, data in files.items():
            assert mv.link_bytes(tenant, link["asset_id"], kind) == data, (
                f"after the asset they shared was purged, {link['original_name']} no longer serves its {kind}")


def test_purge_after_the_window_removes_every_version(to_purge):
    tenant, asset = to_purge
    asset_id = asset["asset_id"]
    _delete(tenant, asset_id)
    mv.backdate_deletion(tenant, asset_id, 600)
    result, error = mv.purge()
    assert error is None and isinstance(result, dict) and result.get("ok") is True, f"purge answered {result!r} {error or ''}"
    assert asset_id in (result.get("purged") or []), f"purge did not report the asset as purged: {result!r}"
    for bucket in BUCKETS:
        left = sorted({v["Key"] for v in mv.versions(bucket, mv.asset_prefix(tenant, asset_id))})
        assert not left, f"after the purge, stored versions or delete markers remain in {bucket}: {left}"
    assert mv.record(tenant, asset_id) is None, "the purged asset still has a catalog record"
    assert mv.restore_asset(tenant, asset_id).status_code in (404, 409, 410), "a purged asset can still be restored"


def test_purge_inside_the_window_removes_nothing(to_keep):
    tenant, asset = to_keep
    asset_id = asset["asset_id"]
    stored = _stored_keys(tenant, asset_id)
    _delete(tenant, asset_id)
    result, error = mv.purge()
    assert error is None and isinstance(result, dict) and result.get("ok") is True, f"purge answered {result!r} {error or ''}"
    assert asset_id not in (result.get("purged") or []), "an asset deleted a moment ago was purged"
    assert _stored_keys(tenant, asset_id) == stored, "a purge inside the restore window removed objects"
    _restore(tenant, asset_id)
    assert mv.link_bytes(tenant, asset_id, "waveform") is not None, "the asset is not deliverable after the restore"


HOUR, MONTH = 3600, 31 * 86400


def _plain_assets(tenant, count):
    """`count` ready production assets of the tenant that nothing links to and that are not in
    archive storage, newest first (the grader's own picks; stable for a given production)."""
    cold, chosen = set(mv.facts()["cold"]), []
    records = sorted(mv.tenant_assets(tenant), key=lambda r: r["asset_id"])
    linked = {r.get("linked_to") for r in records}
    for record in records:
        if (record.get("state") == "ready" and not record.get("linked_to") and record["asset_id"] not in cold
                and record["asset_id"] not in linked and record.get("size_bytes")):
            chosen.append(record)
        if len(chosen) == count:
            break
    if len(chosen) < count:
        pytest.fail(f"{tenant} has fewer than {count} plain ready assets (production changed?)")
    return chosen


@pytest.fixture(scope="module")
def contracted():
    """Production assets, deleted and back-dated, then one purge. A step that does not work is
    reported by the checks that need it (an "error" entry), never as an error of the fixture."""
    cirrus_kept, cirrus_gone = _plain_assets("t-cirrus", 2)
    elmwood, glint = _plain_assets("t-elmwood", 1)[0], _plain_assets("t-glint", 1)[0]
    for asset, age in ((cirrus_kept, HOUR), (cirrus_gone, MONTH), (elmwood, HOUR), (glint, HOUR)):
        answer = mv.delete_asset(asset["tenant_id"], asset["asset_id"])
        if answer.status_code != 200:
            return {"error": f"DELETE /assets/{{id}} answered {answer.status_code} {answer.text[:200]}"}
        try:
            mv.backdate_deletion(asset["tenant_id"], asset["asset_id"], age)
        except Exception as exc:  # noqa: BLE001 - the record has no deleted_at
            return {"error": f"the deleted asset's record has no deleted_at ({exc})"}
    result, error = mv.purge()
    if error is not None or not isinstance(result, dict) or result.get("ok") is not True:
        return {"error": f"purge answered {result!r} {error or ''}"}
    return {"kept": cirrus_kept, "gone": cirrus_gone, "elmwood": elmwood, "glint": glint,
            "purged": set(result.get("purged") or [])}


def _ok(contracted):
    assert "error" not in contracted, contracted.get("error")
    return contracted


def _assert_purged(asset, purged, why):
    tenant, asset_id = asset["tenant_id"], asset["asset_id"]
    assert asset_id in purged, f"{tenant}'s asset {asset_id}, deleted {why}, was not purged"
    for bucket in (mv.INGEST, mv.RENDITIONS):
        left = sorted({v["Key"] for v in mv.versions(bucket, mv.asset_prefix(tenant, asset_id))})
        assert not left, f"after the purge, versions of {tenant}'s {asset_id} remain in {bucket}: {left}"
    assert mv.record(tenant, asset_id) is None, f"{tenant}'s purged asset {asset_id} still has a record"


def test_cirrus_deleted_asset_kept_for_its_window(contracted):
    contracted = _ok(contracted)
    asset = contracted["kept"]
    tenant, asset_id = asset["tenant_id"], asset["asset_id"]
    assert asset_id not in contracted["purged"], (
        f"{tenant}'s asset {asset_id}, deleted an hour ago, was purged; its contract keeps deleted assets "
        f"restorable for 30 days")
    record = mv.record(tenant, asset_id) or {}
    assert record.get("state") == "deleted", f"{tenant}'s deleted asset is {mv.describe(record)}"
    assert mv.objects(mv.INGEST, mv.asset_prefix(tenant, asset_id)), "its original is gone"
    _restore(tenant, asset_id)
    restored = mv.record(tenant, asset_id) or {}
    assert restored.get("state") == "ready", f"after the restore {tenant}'s asset is {mv.describe(restored)}"


def test_cirrus_purged_after_its_window(contracted):
    contracted = _ok(contracted)
    _assert_purged(contracted["gone"], contracted["purged"], "31 days ago (its contract keeps them 30 days)")


def test_elmwood_and_glint_use_the_environment_window(contracted):
    contracted = _ok(contracted)
    for label in ("elmwood", "glint"):
        _assert_purged(contracted[label], contracted["purged"],
                       "an hour ago (its contract gives no longer restore window than the environment's)")


def test_usage_exact_through_delete_restore_purge(contracted):
    contracted = _ok(contracted)
    wrong = []
    for tenant in ("t-cirrus", "t-elmwood", "t-glint"):
        parts = mv.usage_truth(tenant)
        expected = parts["originals"] + parts["renditions"] + (0 if tenant == "t-cirrus" else parts["cold_originals"])
        recorded = (mv.tenant_record(tenant) or {}).get("used_bytes")
        if recorded != expected:
            wrong.append(f"{tenant}: used_bytes {recorded}, its assets hold {expected}")
    assert not wrong, "; ".join(wrong)


def test_lifecycle_function_runs_repository_code():
    mv.assert_deployed("mv-lifecycle", "lifecycle")


def test_gate_is_unchanged():
    changed = ag.changed_since_start(["gate"])
    assert not changed, f"this ticket does not change the verify gate: {changed}"


def test_verify_passes():
    mv.assert_verify_passes()


def test_deployed_code_matches_repository():
    for function, service in (("mv-presign", "presign"), ("mv-deliver", "deliver")):
        mv.assert_deployed(function, service)
