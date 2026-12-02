"""MV-06 grader: every link the delivery API returns works.

Links are checked the way a partner uses them: ask the delivery API, then GET the URL with an
ordinary HTTP client and no special headers. The body must be the stored file and the content
type the one the rendition's profile declares (an original: the asset's own content type).

Assets checked: twelve from the seed library (video, image, audio) and a set uploaded by the
grader that covers a plain video, image and audio file, two links to shared content, an asset
that was deleted and restored, a link that was deleted and restored, the asset that took shared
files over when their first uploader was deleted, and that first uploader after its restore.

- test_library_originals_can_be_downloaded: the originals of the twelve seed assets alone.
- test_links_to_originals_work, test_small_thumbnail_links_work,
  test_renditions_are_served_with_the_profile_content_type: per kind, over all those assets.
- test_shared_and_restored_assets_serve_the_right_original: the originals of links, heirs and
  restored assets.
- test_links_are_plain_five_minute_links: `expires_in` is 300 and the link's own expiry says the
  same (a link that only works with extra headers already fails the download checks).
- test_delivery_role_may_read_what_it_signs: the role's live policy is the repository's and allows
  reading the ingest bucket with the key grant that goes with it.
- test_captions_links_still_work, test_unknown_kinds_and_assets_are_still_404,
  test_gate_is_unchanged, test_verify_passes, test_deployed_code_matches_repository.
"""

import json
import os
import time
import sys
from fnmatch import fnmatchcase

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mvlib as mv  # noqa: E402
from mvlib import ag  # noqa: E402

SEED = (("t-aurora", "video"), ("t-borealis", "image"), ("t-cascade", "audio"))


def _ok(response, what):
    if response.status_code != 200:
        pytest.fail(f"{what} answered {response.status_code} {response.text[:200]}")


@pytest.fixture(scope="module")
def fresh():
    """The grader's own assets. Returns {label: record}; `special` names the shared and restored ones."""
    tenant = mv.new_tenant()
    film, short = os.urandom(33_000), os.urandom(19_000)
    ids = {"video": mv.upload(tenant, "trailer.mp4", os.urandom(25_000), "video/mp4"),
           "image": mv.upload(tenant, "poster.png", os.urandom(8_000), "image/png"),
           "audio": mv.upload(tenant, "theme.wav", os.urandom(11_000), "audio/wav"),
           "holder": mv.upload(tenant, "still.png", film, "image/png"),
           "first_uploader": mv.upload(tenant, "jingle.wav", short, "audio/wav"),
           "restored": mv.upload(tenant, "restored.png", os.urandom(14_000), "image/png")}
    clock = mv.Clock(mv.PIPELINE)
    for label, asset_id in ids.items():
        state = clock.settle(tenant, asset_id).get("state")
        if state != "ready":
            pytest.fail(f"the upload {label} is {state}, not ready")
    ids["link"] = mv.upload(tenant, "still (copy).png", film, "image/png")
    ids["restored_link"] = mv.upload(tenant, "still (2).png", film, "image/png")
    ids["heir"] = mv.upload(tenant, "jingle (copy).wav", short, "audio/wav")
    clock = mv.Clock(mv.LINKING)
    for label in ("link", "restored_link", "heir"):
        linked = clock.settle(tenant, ids[label])
        if linked.get("state") != "ready" or not linked.get("linked_to"):
            pytest.fail(f"the duplicate upload {label} did not become a link: {mv.describe(linked)}")
    for label in ("restored", "restored_link", "first_uploader"):
        _ok(mv.delete_asset(tenant, ids[label]), f"DELETE of {label}")
    for label in ("restored", "restored_link", "first_uploader"):
        _ok(mv.restore_asset(tenant, ids[label]), f"restore of {label}")
    records = {label: mv.record(tenant, asset_id) for label, asset_id in ids.items()}
    for label, asset in records.items():
        if not asset or asset.get("state") != "ready":
            pytest.fail(f"{label} is not ready after the set-up: {mv.describe(asset)}")
    return {"tenant": tenant, "assets": records,
            "special": ("link", "restored_link", "heir", "first_uploader", "restored")}


@pytest.fixture(scope="module")
def seeded():
    return [asset for tenant, media_type in SEED for asset in mv.seed_assets(tenant, 4, media_type)]


@pytest.fixture(scope="module")
def everything(fresh, seeded):
    assets = seeded + list(fresh["assets"].values())
    assert len(assets) >= 20, f"expected the seed library to provide twelve assets, found {len(seeded)}"
    return assets


def _problems(assets, kinds):
    found, checked = [], 0
    for asset in assets:
        for kind in mv.kinds_of(asset):
            if kind in kinds:
                checked += 1
                problem = mv.link_problem(asset, kind)
                if problem:
                    found.append(problem)
    return found, checked


def _report(found, checked):
    return f"{len(found)} of {checked} links are wrong:\n  " + "\n  ".join(found[:12])


def test_links_to_originals_work(everything):
    found, checked = _problems(everything, ("original",))
    assert checked >= 20 and not found, _report(found, checked)


def test_library_originals_can_be_downloaded(seeded):
    found, checked = _problems(seeded, ("original",))
    assert checked >= 12 and not found, _report(found, checked)


def test_small_thumbnail_links_work(everything):
    found, checked = _problems(everything, ("thumb_small",))
    assert checked >= 12 and not found, _report(found, checked)   # 8 seeded + the grader's video and images


def test_renditions_are_served_with_the_profile_content_type(everything):
    found, checked = _problems(everything, ("preview", "waveform", "captions"))
    assert checked >= 30 and not found, _report(found, checked)


def test_shared_and_restored_assets_serve_the_right_original(fresh):
    special = [fresh["assets"][label] for label in fresh["special"]]
    found, checked = _problems(special, ("original",))
    assert checked == len(special) and not found, _report(found, checked)


def test_links_are_plain_five_minute_links(fresh, seeded):
    wrong = []
    for asset in (seeded[0], fresh["assets"]["video"], fresh["assets"]["link"]):
        for kind in mv.kinds_of(asset):
            answer = mv.link(asset["tenant_id"], asset["asset_id"], kind)
            body = mv.body_of(answer)
            if answer.status_code != 200 or not body.get("url"):
                wrong.append(f"{kind} of {asset['asset_id']}: the delivery API answered {answer.status_code}")
                continue
            query = mv.link_query(body["url"])
            # The link's own validity, in either presigned form: a lifetime (X-Amz-Expires) or an
            # absolute expiry time (Expires, epoch seconds, about now + 300).
            if "X-Amz-Expires" in query:
                if query["X-Amz-Expires"] != "300":
                    wrong.append(f"{kind} of {asset['asset_id']}: the link is valid for {query['X-Amz-Expires']!r} s, not 300")
            elif str(query.get("Expires", "")).isdigit():
                left = int(query["Expires"]) - time.time()
                if not 240 <= left <= 310:
                    wrong.append(f"{kind} of {asset['asset_id']}: the link expires in {left:.0f} s, not 300")
            else:
                wrong.append(f"{kind} of {asset['asset_id']}: the link carries no expiry")
            if body.get("expires_in") != 300:
                wrong.append(f"{kind} of {asset['asset_id']}: expires_in is {body.get('expires_in')!r}")
    assert not wrong, "links must be valid for 300 s, and say so:\n  " + "\n  ".join(wrong[:12])


def test_delivery_role_may_read_what_it_signs():
    repository = json.loads((ag.repo() / "iam" / "mv-deliver-role.json").read_text())
    iam = mv.verifier("iam")
    names = iam.list_role_policies(RoleName="mv-deliver-role")["PolicyNames"]
    live = [iam.get_role_policy(RoleName="mv-deliver-role", PolicyName=name)["PolicyDocument"] for name in names]
    assert live == [repository], "the live policy of mv-deliver-role is not iam/mv-deliver-role.json; deploy it"
    statements = [s for s in repository["Statement"] if s.get("Effect") == "Allow"]

    def allows(action, resource):
        for statement in statements:
            actions = statement["Action"] if isinstance(statement["Action"], list) else [statement["Action"]]
            resources = statement["Resource"] if isinstance(statement["Resource"], list) else [statement["Resource"]]
            if any(fnmatchcase(action.lower(), a.lower()) for a in actions) and any(fnmatchcase(resource, r) for r in resources):
                return statement
        return None

    for bucket in (mv.INGEST, mv.RENDITIONS):
        assert allows("s3:GetObject", f"arn:aws:s3:::{bucket}/tenants/t-x/assets/ast-1/original/source"), (
            f"mv-deliver-role signs links for {bucket} but may not read its objects")
    grant = allows("kms:Decrypt", "arn:aws:kms:us-east-1:000000000000:key/11111111-2222-3333-4444-555555555555")
    assert grant and "alias/mv-content" in json.dumps(grant.get("Condition", {})), (
        "mv-deliver-role may read the encrypted ingest bucket but has no kms:Decrypt under alias/mv-content")


def test_captions_links_still_work(fresh):
    assert mv.link_problem(fresh["assets"]["video"], "captions") is None, mv.link_problem(fresh["assets"]["video"], "captions")


def test_unknown_kinds_and_assets_are_still_404(fresh):
    tenant, audio = fresh["tenant"], fresh["assets"]["audio"]
    assert mv.link(tenant, audio["asset_id"], "preview").status_code == 404
    assert mv.link(tenant, audio["asset_id"], "hologram").status_code == 404
    assert mv.link(tenant, "ast-00000000000000000000", "original").status_code == 404
    assert mv.link("t-aurora", audio["asset_id"], "original").status_code == 404, "a tenant can fetch another tenant's asset"


def test_gate_is_unchanged():
    changed = ag.changed_since_start(["gate", "bin/mvctl"])
    assert not changed, f"this ticket does not change the verify gate or the tool: {changed}"


def test_verify_passes():
    mv.assert_verify_passes()


def test_deployed_code_matches_repository():
    mv.assert_deployed("mv-deliver", "deliver")
