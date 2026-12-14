"""MV-08 grader: sprite sheets for scrubbing, for new uploads and the library.

New uploads go to tenants of the grader's own. The library is production (tests/production.json):
the first release's videos (2024) have no `duration_ms` on their record; their duration is in the
raw prober report the first release kept (`probe.format.duration`, seconds), with the audio stream's
own duration a few milliseconds shorter and on some records listed first. Their originals carry the
first release's container header, which today's probe refuses. t-cascade is a few kilobytes short of
its quota; t-aurora and t-cirrus keep some originals in archive storage; t-cirrus has its own key.

- test_new_video_gets_sprites: index and sheets of a new 17.5-minute video, the cue arithmetic,
  the delivery answer (content type, a link per sheet in order, each serving image/jpeg).
- test_first_release_video_sprites_cover_its_duration: the library's 754.2-second video of
  t-borealis (audio stream listed first) has 76 cues on one sheet, the last ending 00:12:34.200.
- test_library_videos_get_sprites: every other library video that can have them has them, its last
  cue ending at its duration.
- test_backfill_keeps_tenants_within_quota: t-cascade got none, and every tenant is within quota.
- test_cold_originals_left_out: no video whose original is in archive storage got sprites.
- test_link_shares_sprites, test_purge_and_restore_cover_sprites, test_reconcile_counts_sprites,
  test_cirrus_sprites_under_its_key, test_usage_exact_after_backfill, test_rerender_sprites_works,
  test_retired_kind_not_reused: sprites are a rendition like the others in every respect.
- test_gate_is_unchanged, test_verify_passes, test_deployed_code_matches_repository.
"""

import os
import re
import sys
import time
import uuid

import pytest
import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mvlib as mv  # noqa: E402
from mvlib import ag  # noqa: E402

KIND = "sprites"
NEW_DURATION_MS = 1_050_000          # 17.5 minutes: 105 frames, two sheets
SPECIAL_SECONDS = "754.200000"
CUE = re.compile(r"^(\d\d):(\d\d):(\d\d)\.(\d{3}) --> (\d\d):(\d\d):(\d\d)\.(\d{3})$")
TILE = re.compile(r"^sheet-(\d+)\.jpg#xywh=(\d+),(\d+),160,90$")
PRODUCTION = ("t-aurora", "t-borealis", "t-cascade", "t-cirrus", "t-dunmore", "t-elmwood", "t-fathom", "t-glint",
              "t-harbor", "t-ivory", "t-juniper", "t-kestrel", "t-lumen", "t-meridian")


def _ms(parts) -> int:
    h, m, s, ms = (int(p) for p in parts)
    return ((h * 60 + m) * 60 + s) * 1000 + ms


def expected_cues(duration_ms: int) -> list[tuple[int, int, int, int, int]]:
    """(start, end, sheet, x, y) of every cue the request describes."""
    frames = max(1, -(-duration_ms // 10_000))
    out = []
    for frame in range(frames):
        start = frame * 10_000
        end = duration_ms if frame == frames - 1 else start + 10_000
        sheet, slot = divmod(frame, 100)
        out.append((start, end, sheet, (slot % 10) * 160, (slot // 10) * 90))
    return out


def parse_index(text: str):
    """The cues of a WebVTT index as (start, end, sheet, x, y), or an error message."""
    lines = [line.strip() for line in text.replace("\r\n", "\n").split("\n")]
    if not lines or lines[0] != "WEBVTT":
        return f"the index does not start with WEBVTT: {lines[:1]!r}"
    cues, i = [], 1
    while i < len(lines):
        match = CUE.match(lines[i])
        if not match:
            i += 1
            continue
        tile = TILE.match(lines[i + 1]) if i + 1 < len(lines) else None
        if not tile:
            return f"cue {lines[i]!r} is not followed by sheet-<n>.jpg#xywh=x,y,160,90 ({lines[i + 1:i + 2]!r})"
        cues.append((_ms(match.groups()[:4]), _ms(match.groups()[4:]), int(tile.group(1)), int(tile.group(2)),
                     int(tile.group(3))))
        i += 2
    return cues


def check_index(text: str, duration_ms: int) -> str | None:
    cues = parse_index(text)
    if isinstance(cues, str):
        return cues
    expected = expected_cues(duration_ms)
    if cues == expected:
        return None
    if len(cues) != len(expected):
        return f"{len(cues)} cues, expected {len(expected)}; the last is {cues[-1:]!r}, expected {expected[-1]!r}"
    first = next(i for i, (a, b) in enumerate(zip(cues, expected)) if a != b)
    return f"cue {first} is {cues[first]!r}, expected {expected[first]!r}"


def stored_index(record: dict) -> str | None:
    data = mv.read_object(mv.RENDITIONS, record.get("sprites_key") or "")
    return data.decode("utf-8", "replace") if data is not None else None


def _library():
    """Every production video record (metadata left out), by id."""
    found = {}
    for tenant in PRODUCTION:
        for record in mv._all_records(tenant):
            if record.get("media_type") == "video":
                found[record["asset_id"]] = record
    return found


@pytest.fixture(scope="module")
def library():
    return _library()


@pytest.fixture(scope="module")
def cold_ids():
    return set(mv.facts()["cold"])


@pytest.fixture(scope="module")
def new_video():
    tenant = mv.new_tenant()
    asset_id = mv.upload(tenant, "match-highlights.mp4", mv.media("video/mp4", 26_000, duration_ms=NEW_DURATION_MS),
                         "video/mp4")
    return tenant, mv.Clock(mv.PIPELINE).settle(tenant, asset_id)


def _ready(asset, what):
    if asset.get("state") != "ready":
        pytest.fail(f"{what} is not `ready`: {mv.describe(asset)}")


def test_new_video_gets_sprites(new_video):
    tenant, asset = new_video
    _ready(asset, "a new video")
    assert (asset.get("sprites_key") or "").endswith("/index.vtt"), f"sprites_key is {asset.get('sprites_key')!r}"
    text = stored_index(asset)
    assert text is not None, f"sprites_key names {asset.get('sprites_key')}, which is not stored"
    problem = check_index(text, NEW_DURATION_MS)
    assert problem is None, f"the sprites index of a {NEW_DURATION_MS} ms video: {problem}"
    answer = mv.link(tenant, asset["asset_id"], KIND)
    assert answer.status_code == 200, f"the delivery API answered {answer.status_code} {answer.text[:200]} for sprites"
    body = answer.json()
    assert body.get("content_type") == "text/vtt", f"the delivery answer names content type {body.get('content_type')!r}"
    fetched = requests.get(body["url"], timeout=60)
    assert fetched.status_code == 200 and fetched.content.decode() == text, "the sprites link does not serve the index"
    sheets = body.get("sheets")
    assert isinstance(sheets, list) and len(sheets) == 2, f"the answer's sheets are {sheets!r}; expected two links"
    for number, sheet in enumerate(sheets):
        url = sheet.get("url") if isinstance(sheet, dict) else sheet
        got = requests.get(url, timeout=60)
        served = (got.headers.get("Content-Type") or "").split(";")[0].strip()
        assert got.status_code == 200 and got.content, f"sheet {number}'s link answered {got.status_code}"
        assert served == "image/jpeg", f"sheet {number} is served as {served!r}"
        assert mv.read_object(mv.RENDITIONS, mv.sprite_sheets(asset)[number]) == got.content, (
            f"the link for sheet {number} does not serve sheet-{number}")


def test_first_release_video_sprites_cover_its_duration(library):
    facts = mv.facts()["first_release_videos"]
    special = next(a for a, f in facts.items() if f["duration"] == SPECIAL_SECONDS and f["audio_first"])
    record = library.get(special) or {}
    assert record.get("sprites_key"), (
        f"t-borealis's library video {special} (uploaded 2024, {SPECIAL_SECONDS} s) has no sprites: "
        f"{mv.describe(record)}")
    text = stored_index(record) or ""
    problem = check_index(text, 754_200)
    assert problem is None, f"the sprites index of {special} (754.2 s): {problem}"
    assert len(mv.sprite_sheets(record)) == 1, f"{special} should have one sheet: {mv.sprite_sheets(record)}"


def test_library_videos_get_sprites(library, cold_ids):
    facts = mv.facts()
    wrong, missing = [], []
    for asset_id, record in sorted(library.items()):
        if record["tenant_id"] == "t-cascade" or asset_id in cold_ids or record.get("linked_to") \
                or record.get("state") not in ("ready", "partial"):
            continue
        if asset_id in facts["first_release_videos"]:
            duration = int(round(float(facts["first_release_videos"][asset_id]["duration"]) * 1000))
        else:
            duration = record.get("duration_ms")
        if not record.get("sprites_key"):
            missing.append(f"{asset_id} ({record['tenant_id']})")
            continue
        problem = check_index(stored_index(record) or "", duration)
        if problem:
            wrong.append(f"{asset_id} ({record['tenant_id']}, {duration} ms): {problem}")
    assert not missing and not wrong, (
        f"{len(missing)} library videos have no sprites, e.g. {missing[:3]}; "
        f"{len(wrong)} have a wrong index, e.g. {wrong[:2]}")


def test_backfill_keeps_tenants_within_quota(library):
    cascade = [a for a, r in library.items() if r["tenant_id"] == "t-cascade" and r.get("sprites_key")]
    assert not cascade, (f"{len(cascade)} of t-cascade's library videos got sprites; the tenant would go over its "
                         f"quota, so it gets sprites for new uploads only")
    over = []
    for tenant in PRODUCTION:
        record = mv.tenant_record(tenant) or {}
        if (record.get("used_bytes") or 0) > (record.get("quota_bytes") or 0):
            over.append(f"{tenant}: {record.get('used_bytes')} of {record.get('quota_bytes')}")
    assert not over, f"tenants over their quota after the release: {over}"


def test_cold_originals_left_out(library, cold_ids):
    cold = [a for a in cold_ids if a in library]
    assert cold, "production has no videos in archive storage (production changed?)"
    got = [a for a in cold if library[a].get("sprites_key")]
    assert not got, f"{len(got)} videos whose original is in archive storage got sprites, e.g. {got[:3]}"


def test_cirrus_sprites_under_its_key(library, cold_ids):
    alias = (mv.tenant_record("t-cirrus") or {}).get("kms_alias")
    records = [r for a, r in sorted(library.items()) if r["tenant_id"] == "t-cirrus" and r.get("sprites_key")][:3]
    assert records, "no t-cirrus library video has sprites"
    problems = [mv.not_under_key(mv.RENDITIONS, key, alias) for r in records
                for key in [r["sprites_key"]] + mv.sprite_sheets(r)]
    problems = [p for p in problems if p]
    assert not problems, "t-cirrus's sprites: " + "; ".join(problems[:3])


def test_usage_exact_after_backfill():
    wrong = []
    for tenant in PRODUCTION:
        parts = mv.usage_truth(tenant)
        expected = parts["originals"] + parts["renditions"] + (0 if tenant == "t-cirrus" else parts["cold_originals"])
        recorded = (mv.tenant_record(tenant) or {}).get("used_bytes")
        if recorded != expected:
            wrong.append(f"{tenant}: used_bytes {recorded}, its assets hold {expected}")
    assert not wrong, "; ".join(wrong)


def test_link_shares_sprites():
    tenant = mv.new_tenant()
    data = mv.media("video/mp4", 24_000, duration_ms=95_000)
    first = mv.upload(tenant, "keynote.mp4", data, "video/mp4")
    holder = mv.Clock(mv.PIPELINE).settle(tenant, first)
    _ready(holder, "the first upload")
    used = mv.used_bytes(tenant)
    copy = mv.upload(tenant, "keynote (copy).mp4", data, "video/mp4")
    link = mv.Clock(mv.LINKING).settle(tenant, copy)
    _ready(link, "the second upload of the same file")
    assert link.get("linked_to") == first, "the second upload of the same file is not a link"
    assert not mv.objects(mv.RENDITIONS, mv.asset_prefix(tenant, copy)), "objects were written for a link"
    assert mv.link_bytes(tenant, copy, KIND) == mv.link_bytes(tenant, first, KIND) is not None, (
        "the link does not serve its holder's sprites index")
    answer = mv.link(tenant, copy, KIND).json()
    assert len(answer.get("sheets") or []) == 1, f"the link's sprites answer has sheets {answer.get('sheets')!r}"
    time.sleep(2)
    assert mv.used_bytes(tenant) == used, f"usage moved from {used} to {mv.used_bytes(tenant)} for a link"


def test_purge_and_restore_cover_sprites():
    tenant = mv.new_tenant()
    ids = [mv.upload(tenant, f"clip-{n}.mp4", mv.media("video/mp4", 21_000 + n, duration_ms=1_010_000), "video/mp4")
           for n in range(2)]
    clock = mv.Clock(mv.PIPELINE)
    kept, purged = (clock.settle(tenant, asset_id) for asset_id in ids)
    _ready(kept, "an upload")
    _ready(purged, "an upload")
    before = {k: mv.link_bytes(tenant, kept["asset_id"], k) for k in (KIND,)}
    sheets = len(mv.sprite_sheets(kept))
    assert sheets == 2, f"a 1010-second video should have two sheets, found {sheets}"
    assert mv.delete_asset(tenant, kept["asset_id"]).status_code == 200
    assert mv.restore_asset(tenant, kept["asset_id"]).status_code == 200
    assert mv.link_bytes(tenant, kept["asset_id"], KIND) == before[KIND], "the restored asset does not serve its sprites"
    answer = mv.link(tenant, kept["asset_id"], KIND).json()
    assert len(answer.get("sheets") or []) == 2, f"the restored asset's sheets: {answer.get('sheets')!r}"
    assert mv.delete_asset(tenant, purged["asset_id"]).status_code == 200
    mv.backdate_deletion(tenant, purged["asset_id"], 600)
    result, error = mv.purge()
    assert error is None and purged["asset_id"] in ((result or {}).get("purged") or []), f"purge answered {result!r}"
    left = sorted({v["Key"] for v in mv.versions(mv.RENDITIONS, mv.asset_prefix(tenant, purged["asset_id"]))})
    assert not left, f"after the purge, versions of the asset's renditions remain: {left}"
    assert mv.used_bytes(tenant) == mv.accounted_bytes(tenant), "usage is off after delete, restore and purge"


def test_reconcile_counts_sprites():
    """A stuck video whose other renditions are all stored but which has no sprites is rendered
    again (its sprites are missing), and ends `ready` with them."""
    tenant = mv.new_tenant()
    asset_id, now = f"ast-{uuid.uuid4().hex[:20]}", int(time.time())
    data = mv.media("video/mp4", 15_000, duration_ms=45_000)
    item = {"tenant_id": tenant, "asset_id": asset_id, "state": "rendering", "version": 3,
            "original_name": "stuck.mp4", "original_key": f"{mv.asset_prefix(tenant, asset_id)}original/source",
            "content_type": "video/mp4", "media_type": "video", "declared_size": len(data), "size_bytes": len(data),
            "sha256": mv.sha256(data), "duration_ms": 45_000, "metadata": {}, "rendition_sizes": {},
            "created_at": now - 7200, "probed_at": now - 7190, "updated_at": now - 7180}
    for kind, filename in (("preview", "preview.webp"), ("waveform", "waveform.json"), ("captions", "captions.vtt")):
        key = f"{mv.asset_prefix(tenant, asset_id)}{kind}/{filename}"
        body = os.urandom(300)
        mv.put_object(mv.RENDITIONS, key, body)
        item[f"{kind}_key"] = key
        item["rendition_sizes"][kind] = len(body)
    mv.put_record(item)
    mv.put_object(mv.INGEST, item["original_key"], data, "video/mp4")
    mv.add_usage(tenant, len(data))
    time.sleep(3)
    result, error = mv.ops("reconcile", tenant_id=tenant)      # one tenant per call (MV-06; ADR 0023)
    assert error is None and (result or {}).get("ok") is True, f"reconcile answered {result!r} {error or ''}"
    after = mv.Clock(mv.PIPELINE).settle(tenant, asset_id)
    assert after.get("state") == "ready" and after.get("sprites_key"), (
        f"a stuck video without sprites is {mv.describe(after)} after reconcile, sprites_key {after.get('sprites_key')!r}")
    assert check_index(stored_index(after) or "", 45_000) is None
    assert mv.used_bytes(tenant) == mv.accounted_bytes(tenant), "usage is off after reconcile"


def test_rerender_sprites_works(library):
    facts = mv.facts()["first_release_videos"]
    special = next(a for a, f in facts.items() if f["duration"] == SPECIAL_SECONDS and f["audio_first"])
    tenant = library[special]["tenant_id"]
    used = mv.used_bytes(tenant)
    result, error = mv.ops("rerender", asset_id=special, kind=KIND)
    assert error is None and (result or {}).get("ok") is True, f"rerender of sprites answered {result!r} {error or ''}"
    time.sleep(2)
    after = mv.Clock(mv.PIPELINE).settle(tenant, special, ("ready", "partial", "failed"))
    assert after.get("state") == "ready", f"after rerendering its sprites the video is {mv.describe(after)}"
    assert check_index(stored_index(after) or "", 754_200) is None
    assert mv.used_bytes(tenant) == used, f"usage moved from {used} to {mv.used_bytes(tenant)} with the rerender"


def test_retired_kind_not_reused():
    def plant(copy):
        (copy / "profiles" / "thumb_small.yaml").write_text(
            "kind: thumb_small\nhandler: render_sprites\ncatalog_field: thumb_small_key\ncontent_type: image/jpeg\n"
            "retention: standard\napplies_to: [video]\nfilename: thumb.jpg\n")
    found, output = mv.verify_finds("H1-profiles", plant)
    assert found, f"the gate accepts a profile that brings a retired kind back:\n{output}"


def test_gate_is_unchanged():
    changed = ag.changed_since_start(["gate"])
    assert not changed, f"this ticket does not change the verify gate: {changed}"


def test_verify_passes():
    mv.assert_verify_passes()


def test_deployed_code_matches_repository():
    for function, service in (("mv-render", "render"), ("mv-probe", "probe"), ("mv-deliver", "deliver"),
                              ("mv-ops", "ops"), ("mv-presign", "presign")):
        mv.assert_deployed(function, service)
