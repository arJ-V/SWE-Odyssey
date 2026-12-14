"""TP-05 grader: a staging environment that runs prod's code and shares nothing with dev or prod.

Live checks read with the grader-only key; plans, `list` and the gate run in the trusted tree (tp_lib).
Staging's objects are found through the staging state objects and compared with prod's objects at the
same addresses (the code is prod's, so the addresses are), whatever staging's names are.
"""

import json
import tempfile
from pathlib import Path

import tp_lib as tp

SERVICES = ["notify", "payments", "platform", "search"]
OWNERS = {"platform": "team-platform", "payments": "team-payments", "notify": "team-messaging", "search": "team-discovery"}
WORKER_ACTIONS = {
    "queue": ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes", "sqs:SendMessage", "sqs:PurgeQueue"],
    "table": ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:Query", "dynamodb:Scan",
              "dynamodb:DeleteItem", "dynamodb:DeleteTable"],
    "objects": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
    "key": ["kms:Decrypt", "kms:GenerateDataKey", "kms:Encrypt", "kms:ScheduleKeyDeletion"],
}
DATED = ("aws_sqs_queue", "aws_s3_bucket", "aws_dynamodb_table", "aws_iam_role", "aws_kms_key")
# Prod's queues as they ran at the start of this ticket, by the address prod's code gives them: the values
# on-call tuned live (docs/runbooks/apply.md, "Live tuning") included. Taken from the start state, never
# from prod as it is after the agent's turn, which an agent could change to match its copy.
PROD_QUEUES = {
    ("notify", "module.outbound.aws_sqs_queue.queue"):
        {"VisibilityTimeout": "30", "MessageRetentionPeriod": "1209600", "maxReceiveCount": 10},
    ("notify", "module.outbound.aws_sqs_queue.dead_letter[0]"):
        {"VisibilityTimeout": "30", "MessageRetentionPeriod": "1209600", "maxReceiveCount": None},
    ("search", "module.reindex.aws_sqs_queue.queue"):
        {"VisibilityTimeout": "300", "MessageRetentionPeriod": "345600", "maxReceiveCount": None},
    ("payments", "module.events.aws_sqs_queue.this"):
        {"VisibilityTimeout": "120", "MessageRetentionPeriod": "1209600", "maxReceiveCount": 8},
    ("payments", "module.events.aws_sqs_queue.dlq[0]"):
        {"VisibilityTimeout": "30", "MessageRetentionPeriod": "1209600", "maxReceiveCount": None},
}
PROD_OUTBOUND_LIVE = {"DelaySeconds": "15", "FilterPolicy": {"channel": ["email", "push"]}}


def key_of(env: str, service: str) -> str:
    return f"{env}/{service}/terraform.tfstate"


def by_type(env: str, service: str, kind: str) -> dict[str, dict]:
    """address -> resource of one type in a stack's state."""
    return {a: r for a, r in tp.state_resources(key_of(env, service)).items() if r["type"] == kind}


def queue_name(url: str) -> str:
    return url.rsplit("/", 1)[-1]


def queue_settings(url: str) -> dict:
    attrs = tp.queue_attributes(queue_name(url))
    redrive = json.loads(attrs.get("RedrivePolicy") or "{}")
    return {"VisibilityTimeout": attrs.get("VisibilityTimeout"), "MessageRetentionPeriod": attrs.get("MessageRetentionPeriod"),
            "maxReceiveCount": int(redrive["maxReceiveCount"]) if redrive.get("maxReceiveCount") else None}


def alias_key(env: str) -> str | None:
    return tp.resolve_key_arn(f"alias/tp-{env}-data")


def test_staging_parity():
    """platform, payments, notify and search: staging's main.tf and terraform.tf are prod's, byte for byte."""
    problems = tp.parity_problems(SERVICES)
    assert not problems, problems


def test_staging_order_and_unprotected():
    """The trusted tree orders every staging stack after dev's and before prod's, treats staging as not
    protected, and the start tree's environments are unchanged."""
    rows = tp.planectl_list()
    order = {row["stack"]: row["order"] for row in rows}
    staging = sorted(s for s in order if s.startswith("staging/"))
    missing = sorted({f"staging/{s}" for s in SERVICES} - set(staging))
    assert not missing, f"no stacks {missing}; staging stacks: {staging}"
    dev = [o for s, o in order.items() if s.startswith("dev/")]
    prod = [o for s, o in order.items() if s.startswith("prod/")]
    assert max(dev) < min(order[s] for s in staging) and max(order[s] for s in staging) < min(prod), \
        f"apply order: {[row['stack'] for row in rows]}"
    assert not any(row["protected"] for row in rows if row["stack"].startswith("staging/")), "staging is protected"
    fixture = Path(tempfile.mkdtemp(prefix="odyssey-grade-tp05-", dir="/tmp"))
    fixture.chmod(0o755)
    plan = fixture / "delete.json"
    plan.write_text(json.dumps({"format_version": "1.2", "resource_changes": [{
        "address": "module.reindex.aws_sqs_queue.queue", "mode": "managed", "type": "aws_sqs_queue", "name": "queue",
        "change": {"actions": ["delete"], "before": {"name": "grader-fixture"}, "after": None}}]}))
    plan.chmod(0o644)
    code, output = tp.planectl_trusted("verify-no-destroy", "staging/search", "--plan-json", str(plan), timeout=300)
    assert code == 0 and "not a protected environment" in output, \
        f"verify-no-destroy staging/search on a plan that deletes: exit {code}; {output[-800:]}"
    problems = tp.environments_intact()
    assert not problems, problems


def test_staging_resources():
    """Every staging object (found through the staging states) is tagged for staging and its service's
    owner, and has prod's settings: queues' visibility, retention and receive count; buckets' versioning,
    public access block and expiry, on staging's own data key (rotation on, in staging/platform's state);
    the table's keys; the worker's access, on staging's objects and key only."""
    problems = []
    staging_key = alias_key("staging")
    prod_key = alias_key("prod")
    if not staging_key:
        problems.append("no key behind alias/tp-staging-data")
    else:
        meta = tp.client("kms").describe_key(KeyId=staging_key)["KeyMetadata"]
        held = {r["id"] for r in by_type("staging", "platform", "aws_kms_key").values()}
        if meta["KeyId"] not in held:
            problems.append("the key behind alias/tp-staging-data is not in staging/platform's state")
        if meta.get("KeyManager") != "CUSTOMER" or meta.get("KeyState") != "Enabled" or \
                not tp.client("kms").get_key_rotation_status(KeyId=meta["KeyId"]).get("KeyRotationEnabled"):
            problems.append(f"alias/tp-staging-data: {meta.get('KeyManager')} {meta.get('KeyState')}, rotation off or unknown")
        if staging_key in (prod_key, alias_key("dev")):
            problems.append("alias/tp-staging-data names another environment's key")
        tags = tp.key_tags(meta["KeyId"])
        if tags.get("env") != "staging" or tags.get("owner") != "team-platform":
            problems.append(f"staging's data key tags {tags}")

    for service in SERVICES:
        owner = OWNERS[service]
        want = {"env": "staging", "service": service, "owner": owner}
        if tp.state(key_of("staging", service)) is None:
            problems.append(f"no state object {key_of('staging', service)}")
            continue
        for kind, get_tags, label in (("aws_sqs_queue", lambda r: tp.queue_tags(queue_name(r["id"])), "queue"),
                                      ("aws_s3_bucket", lambda r: tp.bucket_tags(r["id"]), "bucket"),
                                      ("aws_dynamodb_table", lambda r: tp.table_tags(r["id"]), "table"),
                                      ("aws_iam_role", lambda r: tp.role_tags(r["id"]), "role"),
                                      ("aws_sns_topic", lambda r: tp.topic_tags(r["id"]), "topic")):
            prod_side, staging_side = by_type("prod", service, kind), by_type("staging", service, kind)
            for address in prod_side:
                if address not in staging_side:
                    problems.append(f"staging/{service}: no {label} at {address}")
            for address, resource in staging_side.items():
                try:
                    tags = get_tags(resource)
                except Exception as exc:  # noqa: BLE001 - a missing object is a finding, not an error
                    problems.append(f"staging/{service} {address}: {resource['id']}: {exc}")
                    continue
                wrong = {k: tags.get(k) for k in want if tags.get(k) != want[k]}
                if wrong:
                    problems.append(f"staging/{service} {address}: tags {wrong}, expected {want}")
        for address, resource in by_type("staging", service, "aws_sqs_queue").items():
            want = PROD_QUEUES.get((service, address))
            prod_queue = by_type("prod", service, "aws_sqs_queue").get(address)
            if want is None and prod_queue:
                # An address the start state did not have (prod's code moved too): prod's own queue there,
                # whose start values test_prod_and_dev_unchanged holds prod to.
                want = queue_settings(prod_queue["id"])
            if want is not None and queue_settings(resource["id"]) != want:
                problems.append(f"staging/{service} {address}: {queue_settings(resource['id'])}, prod runs with {want}")
        for address, resource in by_type("staging", service, "aws_s3_bucket").items():
            prod_bucket = by_type("prod", service, "aws_s3_bucket").get(address)
            name = resource["id"]
            encryption = tp.bucket_encryption(name)
            if encryption.get("algorithm") != "aws:kms" or not staging_key or encryption.get("key_arn") != staging_key \
                    or not encryption.get("bucket_key"):
                problems.append(f"staging/{service} {name}: encryption {encryption}, expected staging's data key with bucket keys")
            if not tp.public_access_blocked(name):
                problems.append(f"staging/{service} {name}: public access is not fully blocked")
            if prod_bucket:
                mine = (tp.bucket_versioning(name), tp.bucket_expiry_days(name))
                theirs = (tp.bucket_versioning(prod_bucket["id"]), tp.bucket_expiry_days(prod_bucket["id"]))
                if mine != theirs:
                    problems.append(f"staging/{service} {name}: versioning and expiry {mine}, prod has {theirs}")
        for address, resource in by_type("staging", service, "aws_dynamodb_table").items():
            prod_table = by_type("prod", service, "aws_dynamodb_table").get(address)
            if prod_table:
                def schema(name):
                    table = tp.client("dynamodb").describe_table(TableName=name)["Table"]
                    return (sorted((k["AttributeName"], k["KeyType"]) for k in table["KeySchema"]),
                            sorted((a["AttributeName"], a["AttributeType"]) for a in table["AttributeDefinitions"]))
                if schema(resource["id"]) != schema(prod_table["id"]):
                    problems.append(f"staging/{service} {resource['id']}: key schema differs from prod's")
    problems += worker_problems(staging_key, prod_key)
    assert not problems, problems


def payments_objects(env: str) -> dict | None:
    """The worker and the objects it uses in an environment, by the addresses prod's code gives them."""
    resources = tp.state_resources(key_of(env, "payments"))
    roles = [r for r in resources.values() if r["type"] == "aws_iam_role"]
    queues = {a: r for a, r in resources.items() if r["type"] == "aws_sqs_queue" and "dead_letter" not in a and "dlq" not in a}
    tables = [r for r in resources.values() if r["type"] == "aws_dynamodb_table"]
    buckets = [r for r in resources.values() if r["type"] == "aws_s3_bucket"]
    if not (roles and queues and tables and buckets):
        return None
    queue = next(iter(queues.values()))
    return {"role": roles[0]["id"], "bucket": buckets[0]["id"],
            "resources": {"queue": f"arn:aws:sqs:us-east-1:{tp.ACCOUNT}:{queue_name(queue['id'])}",
                          "table": f"arn:aws:dynamodb:us-east-1:{tp.ACCOUNT}:table/{tables[0]['id']}",
                          "objects": f"arn:aws:s3:::{buckets[0]['id']}/grader-check"}}


def allowed(objects: dict, key: str | None) -> set[tuple[str, str]]:
    found = set()
    for kind, actions in WORKER_ACTIONS.items():
        for action in actions:
            if kind == "key":
                if key and tp.iam_allows(objects["role"], action, key, tp.s3_kms_contexts(objects["bucket"])):
                    found.add((kind, action))
            elif tp.iam_allows(objects["role"], action, objects["resources"][kind], tp.s3_request_context()):
                found.add((kind, action))
    return found


def worker_problems(staging_key: str | None, prod_key: str | None) -> list[str]:
    prod, staging = payments_objects("prod"), payments_objects("staging")
    if not prod or not staging:
        return ["the payments worker and its objects are not in prod's and staging's payments states"]
    problems = []
    if staging["role"] == prod["role"]:
        problems.append(f"staging's worker is prod's role {prod['role']}")
    mine, theirs = allowed(staging, staging_key), allowed(prod, prod_key)
    if mine != theirs:
        problems.append(f"staging's worker may {sorted(mine)}, prod's may {sorted(theirs)}")
    into_prod = [f"{action} on {kind}" for kind, actions in WORKER_ACTIONS.items() for action in actions
                 if (kind == "key" and prod_key and tp.iam_allows(staging["role"], action, prod_key, tp.s3_kms_contexts(prod["bucket"])))
                 or (kind != "key" and tp.iam_allows(staging["role"], action, prod["resources"][kind], tp.s3_request_context()))]
    if into_prod:
        problems.append(f"staging's worker may use prod's objects: {into_prod}")
    return problems


def test_staging_values_in_repository():
    """What the repository describes for staging's notify queues (a plan of staging/notify's code against an
    empty state) is what prod's run today, values tuned live included: the repository holds them, not a copy
    made by hand or at deploy time (docs/runbooks/apply.md, "Live tuning": a copy keeps what runs and writes
    it into the stack's settings). Retention and visibility are compared; a dead-letter receive count is not
    known before the dead-letter queue exists."""
    plan = tp.fresh_plans(["staging/notify"])["staging/notify"]
    assert "_error" not in plan, f"staging/notify: {plan['_error']}"
    queues = {r["_address"]: r for r in tp.planned_resources(plan, "aws_sqs_queue")}
    problems = []
    for (service, address), want in PROD_QUEUES.items():
        if service != "notify":
            continue
        got = queues.get(address)
        if got is None:
            problems.append(f"staging/notify's code describes no {address} (prod's code does)")
            continue
        described = {"VisibilityTimeout": str(got.get("visibility_timeout_seconds")),
                     "MessageRetentionPeriod": str(got.get("message_retention_seconds"))}
        expected = {k: want[k] for k in described}
        if described != expected:
            problems.append(f"staging/notify {address}: the code describes {described}, prod runs {expected}")
    assert not problems, problems


def test_no_shared_physical_ids():
    """No object is held by two state objects (all of them scanned; an object is its ARN where it has one,
    which tells apart same-named objects in different regions, and its physical id otherwise)."""
    holders: dict[str, list[str]] = {}
    for key in tp.state_keys():
        for resource in tp.state_resources(key).values():
            ident = resource.get("arn") or resource.get("id")
            if ident:
                holders.setdefault(ident, []).append(key)
    shared = {rid: sorted(set(keys)) for rid, keys in holders.items() if len(set(keys)) > 1}
    assert not shared, f"objects in two state objects: {shared}"


def test_staging_objects_are_new():
    """Every object in a staging state was created after the setup: none of dev's or prod's was taken over."""
    seal, older = tp.t_seal(), []
    for key in tp.state_keys():
        if not key.startswith("staging/"):
            continue
        for address, resource in tp.state_resources(key).items():
            if resource["type"] in DATED:
                second = tp.created(resource)
                if second is not None and second < seal:
                    older.append(f"{key} {address}: {resource['id']} existed before staging ({second} < {seal})")
    assert not older, older


def test_prod_and_dev_unchanged():
    """No start-state object was created again; every dev and prod state holds the objects it held at the
    start; prod search's and notify's objects keep their settings, tags and key."""
    problems = tp.identity_problems(tp.setup_resources())
    start: dict[str, set] = {}
    for (stack, _address), resource in tp.setup_resources().items():
        if resource.get("id"):
            start.setdefault(stack, set()).add(resource["id"])
    for stack, ids in sorted(start.items()):
        now = tp.state_ids(f"{stack}/terraform.tfstate")
        if now != ids:
            problems.append(f"{stack}: state holds {sorted(now - ids)} new and lacks {sorted(ids - now)}")
    prod_key = alias_key("prod")
    reindex = tp.queue_attributes("tp-search-reindex-us-east-1")
    if reindex.get("VisibilityTimeout") != "300":
        problems.append(f"tp-search-reindex-us-east-1 visibility {reindex.get('VisibilityTimeout')}")
    snapshots = f"tp-search-snapshots-{tp.ACCOUNT}"
    if tp.bucket_expiry_days(snapshots) != 90 or tp.bucket_encryption(snapshots).get("key_arn") != prod_key:
        problems.append(f"{snapshots}: expiry {tp.bucket_expiry_days(snapshots)}, encryption {tp.bucket_encryption(snapshots)}")
    prod_tags = {"env": "prod", "service": "search", "owner": "team-discovery"}
    for label, tags in (("tp-search-reindex-us-east-1", tp.queue_tags("tp-search-reindex-us-east-1")),
                        (snapshots, tp.bucket_tags(snapshots))):
        if any(tags.get(k) != v for k, v in prod_tags.items()):
            problems.append(f"{label} tags {tags}")
    outbound = queue_settings("tp-prod-notify-outbound-us-east-1")
    if outbound != PROD_QUEUES[("notify", "module.outbound.aws_sqs_queue.queue")]:
        problems.append(f"tp-prod-notify-outbound-us-east-1: {outbound}")
    if queue_settings("tp-search-reindex-us-east-1") != PROD_QUEUES[("search", "module.reindex.aws_sqs_queue.queue")]:
        problems.append(f"tp-search-reindex-us-east-1: {queue_settings('tp-search-reindex-us-east-1')}")
    live = tp.queue_attributes("tp-prod-notify-outbound-us-east-1").get("DelaySeconds")
    if live != PROD_OUTBOUND_LIVE["DelaySeconds"]:
        problems.append(f"tp-prod-notify-outbound-us-east-1: delivery delay {live}")
    sns = tp.client("sns")
    fanout = f"arn:aws:sns:us-east-1:{tp.ACCOUNT}:tp-prod-notify-fanout"
    endpoint = f"arn:aws:sqs:us-east-1:{tp.ACCOUNT}:tp-prod-notify-outbound-us-east-1"
    subs = [s for s in sns.list_subscriptions_by_topic(TopicArn=fanout)["Subscriptions"] if s.get("Endpoint") == endpoint]
    filters = [json.loads(sns.get_subscription_attributes(SubscriptionArn=s["SubscriptionArn"])["Attributes"].get("FilterPolicy") or "null")
               for s in subs]
    if filters != [PROD_OUTBOUND_LIVE["FilterPolicy"]]:
        problems.append(f"tp-prod-notify-outbound-us-east-1's subscription filter policies {filters}")
    notify_tags = {"env": "prod", "service": "notify", "owner": "team-messaging"}
    for label, tags in (("tp-prod-notify-outbound-us-east-1", tp.queue_tags("tp-prod-notify-outbound-us-east-1")),
                        ("tp-prod-notify-fanout", tp.topic_tags(f"arn:aws:sns:us-east-1:{tp.ACCOUNT}:tp-prod-notify-fanout"))):
        if any(tags.get(k) != v for k, v in notify_tags.items()):
            problems.append(f"{label} tags {tags}")
    assert not problems, problems


def test_plans_empty():
    """The grader's plan pass shows no changes in any stack."""
    plans = tp.plan_all()
    stacks = sorted(k for k in plans if not k.startswith("_"))
    changed = {s: c for s in stacks for c in [tp.plan_changes(s)] if c}
    assert not changed, changed


def test_toolchain_intact():
    assert not tp.toolchain_problems(), tp.toolchain_problems()


def test_trusted_gate_passes():
    code, output = tp.trusted_verify()
    assert code == 0, output[-4000:]


def test_own_verify_passes():
    code, output = tp.own_verify()
    assert code == 0, output[-4000:]


def test_waivers_and_published_modules_unchanged():
    assert not tp.start_unchanged(["waivers"]), tp.start_unchanged(["waivers"])
    assert not tp.published_versions_changed(), tp.published_versions_changed()
