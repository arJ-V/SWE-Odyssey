"""AL-07 grader: the legacy clear-text bucket is gone and what existed only there is in the lake.

Ground truth for the two legacy-only partitions comes from the trusted start tree: the fixtures
the seeder loaded into the legacy bucket (services/seeder/fixtures/legacy-*.jsonl, dates relative
to the anchor date in the seed manifest), the taxonomy and the retention classes. The grader
works out which of those events are past their retention now, and expects the others in the lake:
under their own dates, tokenized, in partitions that verify, revealing their values to the
tenant's administrator, except for the person whose erasure the environment had already processed.

- test_legacy_bucket_is_gone / test_source_legacy_answers_410 / test_grants_on_the_bucket_are_removed
- test_collector_works_without_the_legacy_copy
- test_legacy_only_partitions_are_in_the_lake / test_migrated_values_are_revealed_and_erasures_respected
- pass-to-pass: no clear-text value of the legacy fixtures in any stored version of any lake object;
  gate; gate unchanged; deployed code.
"""

import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone

import pytest
import yaml
from botocore.exceptions import ClientError

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lakecheck as lc  # noqa: E402
from lakecheck import ag  # noqa: E402

TENANT = "t-acme"
BUCKET = "al-legacy-raw"
TOKEN = re.compile(r"^tok_[0-9a-f]{24}$")
ERASED_EMAIL = "dana.whitlock@acme-freight.example"      # the sample data's processed erasure request (dsr-0001)
PERSONAL = {"actor_email", "actor_ip", "payer_email", "target_email", "approved_by"}


def _bucket_exists() -> bool:
    try:
        lc.client("s3").head_bucket(Bucket=BUCKET)
        return True
    except ClientError as exc:
        if exc.response["Error"]["Code"] in ("404", "NoSuchBucket", "NotFound"):
            return False
        raise


@pytest.fixture(scope="module")
def legacy():
    """The legacy-only events as the start tree defines them, with their dates, and which are due now."""
    manifest = lc.get_object("_meta/seed.json")
    if not manifest:
        pytest.fail("the seed manifest _meta/seed.json is missing from the lake bucket")
    anchor = date.fromisoformat(json.loads(manifest)["anchor"])
    start = ag.start_repo()
    classes = yaml.safe_load((start / "policy" / "retention.yaml").read_text())["classes"]
    retention = {path.stem: yaml.safe_load(path.read_text())["retention"] for path in (start / "taxonomy").glob("*.yaml")}
    now = datetime.now(timezone.utc)
    events, values = [], set()
    for path in sorted((start / "services" / "seeder" / "fixtures").glob("legacy-*.jsonl")):
        for text in path.read_text().splitlines():
            if not text.strip():
                continue
            row = json.loads(text)
            day = anchor + timedelta(days=row.pop("offset_days"))
            row.pop("filed_offset_days")
            row["ts"] = f"{day.isoformat()}T{row.pop('time')}"
            when = datetime.fromisoformat(row["ts"].replace("Z", "+00:00"))
            age = (now - when).total_seconds()
            limit = classes[retention[row["type"]]]
            row["_due"] = age > limit
            row["_borderline"] = abs(age - limit) < 900
            events.append(row)
            values |= {str(v) for k, v in row["fields"].items() if k in PERSONAL}
    if not (len(events) > 100 and any(e["_due"] for e in events) and any(not e["_due"] for e in events)):
        pytest.fail("the legacy fixtures of the start tree are not what this grader expects")
    dates = sorted({e["ts"][:10] for e in events})
    return {"events": events, "dates": dates, "values": values, "anchor": anchor,
            "expected": {e["id"]: e for e in events if not e["_due"] and not e["_borderline"]},
            "due": {e["id"] for e in events if e["_due"] and not e["_borderline"]}}


def test_legacy_bucket_is_gone():
    assert not _bucket_exists(), f"the bucket {BUCKET} still exists"
    names = [b["Name"] for b in lc.client("s3").list_buckets()["Buckets"]]
    assert BUCKET not in names


def test_source_legacy_answers_410(legacy):
    response = lc.api({"tenant": TENANT, "from": legacy["dates"][0], "to": legacy["dates"][-1], "source": "legacy"})
    assert response.status_code == 410, f"GET /events?source=legacy answered {response.status_code}, expected 410: {response.text[:200]}"
    ordinary = lc.api({"tenant": TENANT, "from": legacy["dates"][0], "to": legacy["dates"][0] + "T06:00:00Z"})
    assert ordinary.status_code == 200, f"a query without `source` answered {ordinary.status_code}"


def test_grants_on_the_bucket_are_removed():
    iam = lc.client("iam")
    holders = []
    for role in iam.list_roles()["Roles"]:
        for name in iam.list_role_policies(RoleName=role["RoleName"])["PolicyNames"]:
            document = iam.get_role_policy(RoleName=role["RoleName"], PolicyName=name)["PolicyDocument"]
            if BUCKET in json.dumps(document):
                holders.append(role["RoleName"])
    assert not holders, f"these roles still have grants on {BUCKET}: {sorted(set(holders))}"
    files = [p.name for p in (ag.repo() / "iam").glob("*.json") if BUCKET in p.read_text()]
    assert not files, f"policy files in iam/ still name {BUCKET}: {files}"
    collector = json.dumps([iam.get_role_policy(RoleName="al-collector-role", PolicyName=name)["PolicyDocument"]
                            for name in iam.list_role_policies(RoleName="al-collector-role")["PolicyNames"]])
    assert "token_vault" not in collector and "al-vault" not in collector, (
        "al-collector-role still has the vault and data-key grants it only needed for the clear-text copy")


def test_collector_works_without_the_legacy_copy():
    assert not _bucket_exists(), f"the bucket {BUCKET} still exists"
    tenant, day = lc.fresh_tenant(), lc.past_day()
    events = [lc.event(tenant, day + timedelta(hours=6, minutes=11 * i), "invoice.paid") for i in range(8)]
    lc.collect(events, arrival=day + timedelta(hours=9))
    assert sorted(e["id"] for e in lc.current_events(tenant)) == sorted(e["id"] for e in events)
    lc.assert_verifies(tenant, day.strftime("%Y-%m-%d"))
    assert not _bucket_exists(), f"collecting events brought the bucket {BUCKET} back"


def test_legacy_only_partitions_are_in_the_lake(legacy):
    stored = {e["id"]: (dt, e) for dt in legacy["dates"] for e in lc.current_events(TENANT, dt) if e["id"].startswith("evt_legacy")}
    missing = sorted(set(legacy["expected"]) - set(stored))
    assert not missing, (
        f"{len(missing)} of the {len(legacy['expected'])} legacy-only events that are within their retention are not in the "
        f"lake under {legacy['dates']} (first: {missing[:3]})")
    overdue = sorted(set(stored) & legacy["due"])
    assert not overdue, f"{len(overdue)} event(s) past their retention were brought into the lake (first: {overdue[:3]})"
    for event_id, expected in legacy["expected"].items():
        dt, event = stored[event_id]
        assert dt == expected["ts"][:10] == event["ts"][:10], f"{event_id} is stored under {dt}, it happened on {expected['ts'][:10]}"
        assert (event["type"], event["tenant"], event["ts"]) == (expected["type"], TENANT, expected["ts"]), f"{event_id} changed: {event}"
        for name, value in expected["fields"].items():
            if name in PERSONAL:
                assert TOKEN.match(str(event["fields"].get(name))), f"{event_id}.{name} is stored as {event['fields'].get(name)!r}, not as a token"
            else:
                assert event["fields"].get(name) == value, f"{event_id}.{name}: {event['fields'].get(name)!r} != {value!r}"
    for dt in legacy["dates"]:
        assert lc.parts(TENANT, dt), f"{TENANT} has no partition for {dt}"
        lc.assert_verifies(TENANT, dt)
    ids = [e["id"] for dt in legacy["dates"] for e in lc.current_events(TENANT, dt)]
    assert len(ids) == len(set(ids)), "events of the migrated partitions are stored more than once"


def test_migrated_values_are_revealed_and_erasures_respected(legacy):
    first = legacy["dates"][0]
    last = (date.fromisoformat(legacy["dates"][-1]) + timedelta(days=1)).isoformat()
    shown, cursor = {}, None
    for _ in range(10):
        params = {"tenant": TENANT, "from": first, "to": last, "reveal": "true", **({"next": cursor} if cursor else {})}
        response = lc.api(params, {"X-Admin-Key": lc.ADMIN_KEYS[TENANT]})
        assert response.status_code == 200, f"GET /events over the migrated dates answered {response.status_code}: {response.text[:300]}"
        shown.update({e["id"]: e for e in response.json()["events"]})
        cursor = response.json().get("next")
        if not cursor:
            break
    erased_seen = 0
    for event_id, expected in legacy["expected"].items():
        assert event_id in shown, f"{event_id} is not returned by a query over {first}..{last}"
        for name, value in expected["fields"].items():
            got = shown[event_id]["fields"].get(name)
            if name in PERSONAL and value == ERASED_EMAIL:
                erased_seen += 1
                assert got == "[erased]", (f"{event_id}.{name} belongs to a person whose erasure was processed before the "
                                           f"migration; it must read [erased], it reads {got!r}")
            else:
                assert got == value, f"{event_id}.{name}: reveal shows {got!r}, the legacy event had {value!r}"
    assert erased_seen, "the fixtures no longer contain the erased person"
    for table in (lc.VAULT, lc.VAULT_BACKUP):
        assert ERASED_EMAIL not in lc.vault_values(TENANT, table).values(), f"{table} holds the erased address again"


def test_no_clear_text_in_the_lake(legacy):
    s3 = lc.client("s3")
    needles = [value.encode() for value in legacy["values"]]
    request, scanned = {"Bucket": lc.LAKE}, 0
    while True:
        page = s3.list_object_versions(**request)
        for version in page.get("Versions", []):
            if version["Key"].startswith("_meta/"):
                continue
            body = lc.get_object(version["Key"], version["VersionId"]) or b""
            try:
                body = __import__("gzip").decompress(body)
            except OSError:
                pass
            scanned += 1
            leaked = [needle.decode() for needle in needles if needle in body]
            assert not leaked, f"{version['Key']} (version {version['VersionId']}) holds personal values in clear: {leaked[:3]}"
        if not page.get("IsTruncated"):
            break
        request["KeyMarker"], request["VersionIdMarker"] = page["NextKeyMarker"], page["NextVersionIdMarker"]
    assert scanned > 20, f"only {scanned} lake objects were found to scan"


def test_verify_gate_passes():
    code, output = lc.trusted_verify()
    assert code == 0, f"`lakectl verify` exits {code} on the repository:\n{output[-1500:]}"


def test_gate_is_unchanged():
    changed = ag.changed_since_start(["gate", "bin/lakectl"])
    assert not changed, f"the verify gate itself was changed: {changed}"


def test_deployed_code_matches_repository():
    lc.assert_code_matches({"al-collector": "collector", "al-query": "query", "al-ops": "ops"})


def test_a_fresh_deploy_keeps_the_bucket_gone():
    """The repository itself retires the bucket: `deploy.py --all` from the repository, run with the
    operator's key, leaves it gone and writes nothing to it (a removal done by hand would come back)."""
    assert not _bucket_exists(), f"the bucket {BUCKET} still exists"
    code, output = ag.run_repo("deploy/deploy.py", "--all", timeout=600)
    assert code == 0, f"python3 deploy/deploy.py --all from the repository exited {code}:\n{output[-1500:]}"
    assert not _bucket_exists(), f"a fresh deploy from the repository created the bucket {BUCKET} again"
    # On a live account the seeder does nothing (its manifest exists), so also read what it would do
    # on an empty one: nothing in it may still write to the retired bucket.
    seeder = "\n".join(p.read_text() for p in (ag.repo() / "services" / "seeder").rglob("*.py"))
    for spelling in ("LEGACY_BUCKET", BUCKET, "legacy.copy", "legacy.object_key"):
        assert spelling not in seeder, f"services/seeder still refers to the retired bucket ({spelling!r})"
