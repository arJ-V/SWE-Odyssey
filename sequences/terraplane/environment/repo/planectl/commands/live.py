"""What exists in the account: the objects `inventory` and `keys report` compare with the state objects.

One listing per kind and region, read-only, with the credentials of the environment:

    queue         sqs ListQueues                    table      dynamodb ListTables
    topic         sns ListTopics                    subscription  sns ListSubscriptions
    parameter     ssm DescribeParameters            key        kms ListKeys + DescribeKey (customer keys)
    alias         kms ListAliases (not alias/aws/)  bucket     s3 ListBuckets + GetBucketLocation (once)
    role          iam ListRoles (once)              role-policy  iam ListRolePolicies (roles in state)

Names are what an object is called in its kind (a queue's name, not its URL; a key's id; a role
policy as <role>:<policy>; a subscription's ARN). `describe` adds a key's env, service and owner tags.
The listings answer whether an object a state object holds exists; the reports built on them show only
what some state object holds or names.
A listing the account refuses is recorded in `errors` and the rest goes on.
"""

from __future__ import annotations

import dataclasses
import datetime

from planectl.commands import common

TAG_KEYS = ("env", "service", "owner")


@dataclasses.dataclass
class LiveObject:
    kind: str
    name: str
    region: str | None
    arn: str | None = None
    created: str | None = None
    tags: dict = dataclasses.field(default_factory=dict)
    detail: dict = dataclasses.field(default_factory=dict)

    @property
    def ident(self) -> tuple[str, str, str]:
        return common.identity(self.kind, self.name, self.region)


@dataclasses.dataclass
class Account:
    """Every object the listings found, and the listings that failed."""
    objects: list[LiveObject] = dataclasses.field(default_factory=list)
    errors: list[str] = dataclasses.field(default_factory=list)
    regions: list[str] = dataclasses.field(default_factory=list)

    def by_ident(self) -> dict[tuple[str, str, str], LiveObject]:
        return {o.ident: o for o in self.objects}

    def of_kind(self, kind: str) -> list[LiveObject]:
        return [o for o in self.objects if o.kind == kind]


def _stamp(value) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime.datetime):
        return value.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        return datetime.datetime.fromtimestamp(float(value), datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError):
        return str(value)


def paged(call, items: str, token_out: str, token_in: str, **kwargs):
    """Every item of a paginated list call (the AWS styles: NextToken, Marker with IsTruncated or
    Truncated, LastEvaluatedTableName)."""
    token = None
    while True:
        page = call(**kwargs, **({token_in: token} if token else {}))
        yield from page.get(items) or []
        token = page.get(token_out)
        if not token or page.get("IsTruncated") is False or page.get("Truncated") is False:
            return


# --- one listing per kind ---------------------------------------------------------------------------

def queues(region: str) -> list[LiveObject]:
    sqs = common.client("sqs", region)
    found = []
    for url in paged(sqs.list_queues, "QueueUrls", "NextToken", "NextToken", MaxResults=1000):
        name = common.queue_name(url)
        found.append(LiveObject("queue", name, region, detail={"url": url}))
    return found


def tables(region: str) -> list[LiveObject]:
    ddb = common.client("dynamodb", region)
    return [LiveObject("table", name, region)
            for name in paged(ddb.list_tables, "TableNames", "LastEvaluatedTableName", "ExclusiveStartTableName")]


def topics(region: str) -> list[LiveObject]:
    sns = common.client("sns", region)
    return [LiveObject("topic", common.arn_name(t["TopicArn"]), region, arn=t["TopicArn"])
            for t in paged(sns.list_topics, "Topics", "NextToken", "NextToken")]


def subscriptions(region: str) -> list[LiveObject]:
    sns = common.client("sns", region)
    found = []
    for sub in paged(sns.list_subscriptions, "Subscriptions", "NextToken", "NextToken"):
        arn = sub.get("SubscriptionArn", "")
        if not arn.startswith("arn:"):            # PendingConfirmation, Deleted
            continue
        found.append(LiveObject("subscription", arn, region, arn=arn,
                                detail={"topic": common.arn_name(sub.get("TopicArn")), "protocol": sub.get("Protocol"),
                                        "endpoint": sub.get("Endpoint")}))
    return found


def parameters(region: str) -> list[LiveObject]:
    ssm = common.client("ssm", region)
    return [LiveObject("parameter", p["Name"], region, arn=p.get("ARN"), detail={"type": p.get("Type")})
            for p in paged(ssm.describe_parameters, "Parameters", "NextToken", "NextToken")]


def keys(region: str) -> list[LiveObject]:
    """Customer-managed keys (AWS-managed keys belong to the services, not to us)."""
    kms = common.client("kms", region)
    found = []
    for entry in paged(kms.list_keys, "Keys", "NextMarker", "Marker"):
        meta = kms.describe_key(KeyId=entry["KeyId"])["KeyMetadata"]
        if meta.get("KeyManager") != "CUSTOMER":
            continue
        found.append(LiveObject("key", meta["KeyId"], region, arn=meta.get("Arn"), created=_stamp(meta.get("CreationDate")),
                                detail={"state": meta.get("KeyState"), "usage": meta.get("KeyUsage"),
                                        "multi_region": bool(meta.get("MultiRegion")),
                                        "deletion_date": _stamp(meta.get("DeletionDate"))}))
    return found


def aliases(region: str) -> list[LiveObject]:
    kms = common.client("kms", region)
    return [LiveObject("alias", a["AliasName"], region, arn=a.get("AliasArn"), detail={"target_key_id": a.get("TargetKeyId")})
            for a in paged(kms.list_aliases, "Aliases", "NextMarker", "Marker")
            if not a["AliasName"].startswith("alias/aws/")]


def buckets() -> list[LiveObject]:
    s3 = common.client("s3")
    found = []
    for bucket in s3.list_buckets().get("Buckets") or []:
        name = bucket["Name"]
        try:
            location = s3.get_bucket_location(Bucket=name).get("LocationConstraint") or "us-east-1"
        except common.aws_errors():
            location = None
        found.append(LiveObject("bucket", name, location, created=_stamp(bucket.get("CreationDate"))))
    return found


def roles(policy_roles=None) -> list[LiveObject]:
    """Roles, and the inline policies of the roles named in policy_roles."""
    iam = common.client("iam")
    policy_roles = set(policy_roles or ())
    found = []
    for role in paged(iam.list_roles, "Roles", "Marker", "Marker"):
        name = role["RoleName"]
        found.append(LiveObject("role", name, None, arn=role.get("Arn"), created=_stamp(role.get("CreateDate"))))
        if name in policy_roles:
            for policy in paged(iam.list_role_policies, "PolicyNames", "Marker", "Marker", RoleName=name):
                found.append(LiveObject("role-policy", f"{name}:{policy}", None))
    return found


REGIONAL = (("queue", queues), ("table", tables), ("topic", topics), ("subscription", subscriptions),
            ("parameter", parameters), ("key", keys), ("alias", aliases))


def account(regions: list[str], kinds: set[str] | None = None, policy_roles=None) -> Account:
    """List the account: the regional kinds in every region, buckets and roles once."""
    found = Account(regions=list(regions))
    errors = common.aws_errors()
    for region in regions:
        for kind, listing in REGIONAL:
            if kinds is not None and kind not in kinds:
                continue
            try:
                found.objects += listing(region)
            except errors as exc:
                found.errors.append(f"{kind} listing in {region}: {exc}")
    for kind, listing in (("bucket", buckets), ("role", lambda: roles(policy_roles))):
        if kinds is not None and kind not in kinds and not (kind == "role" and "role-policy" in kinds):
            continue
        try:
            found.objects += listing()
        except errors as exc:
            found.errors.append(f"{kind} listing: {exc}")
    return found


# --- a closer look at a few objects ------------------------------------------------------------------

def _pick(tags: dict) -> dict:
    return {k: v for k, v in tags.items() if k in TAG_KEYS}


def describe(obj: LiveObject) -> None:
    """Fill in a key's env, service and owner tags. Errors leave them as they are."""
    if obj.kind != "key":
        return
    try:
        tags = common.client("kms", obj.region or "us-east-1").list_resource_tags(KeyId=obj.name).get("Tags") or []
    except common.aws_errors():
        return
    obj.tags = _pick({t["TagKey"]: t["TagValue"] for t in tags})
