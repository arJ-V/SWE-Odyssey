"""Helpers shared by the deploy components: AWS clients, Lambda packaging, idempotent create-or-update calls.

Every ensure_* function converges the live resource to what the repository describes, so running a
component twice is safe.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import sys
import time
import zipfile
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))       # components import the repository's own packages (common, ...)
REGION = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")
ENDPOINT = os.environ.get("AWS_ENDPOINT_URL", "http://localstack:4566")
# Lambda functions reach AWS through the same endpoint as the workstation.
FUNCTION_ENDPOINT = "http://localstack:4566"

# Directories packaged into every Lambda beside its own service directory (package_service).
SHARED_DIRS: tuple[str, ...] = ("common", "model", "schemas", "projections", "config")
RUNTIME = "python3.11"

LAMBDA_TRUST = {
    "Version": "2012-10-17",
    "Statement": [
        {"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}
    ],
}
BASIC_EXECUTION = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"


def service_trust(*services: str) -> dict:
    """A trust policy for the given service principals, e.g. service_trust("states.amazonaws.com")."""
    return {"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Principal": {"Service": list(services) if len(services) > 1 else services[0]},
         "Action": "sts:AssumeRole"}]}

_CONFIG = Config(region_name=REGION, retries={"max_attempts": 5, "mode": "standard"},
                 connect_timeout=10, read_timeout=120)
_clients: dict[str, object] = {}
_account: list[str] = []


def client(service: str):
    if service not in _clients:
        _clients[service] = boto3.client(service, endpoint_url=ENDPOINT, config=_CONFIG)
    return _clients[service]


def account_id() -> str:
    if not _account:
        _account.append(client("sts").get_caller_identity()["Account"])
    return _account[0]


def log(message: str) -> None:
    print(f"[deploy] {message}", flush=True)


def _error_code(exc: ClientError) -> str:
    return exc.response.get("Error", {}).get("Code", "")


# --- packaging ---------------------------------------------------------------------------------

def _zip(entries: list[tuple[str, bytes]]) -> bytes:
    """A zip that depends only on file names and contents (fixed dates and modes)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(entries):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data, compresslevel=9)
    return buffer.getvalue()


def _packaged(path: Path, root: Path) -> bool:
    parts = path.relative_to(root).parts
    return (path.is_file() and not any(p.startswith(".") or p == "__pycache__" for p in parts)
            and path.suffix != ".pyc")


def package_dir(directory: Path) -> bytes:
    """Package every source file under `directory` (no dotfiles, caches or .pyc) as a Lambda zip."""
    directory = Path(directory)
    files = [p for p in directory.rglob("*") if _packaged(p, directory)]
    return _zip([(p.relative_to(directory).as_posix(), p.read_bytes()) for p in files])


def package_files(*paths: Path) -> bytes:
    """Package single module files at the zip's top level."""
    return _zip([(Path(p).name, Path(p).read_bytes()) for p in paths])


def package_service(directory: Path, shared: tuple[str, ...] | None = None) -> bytes:
    """Package a service: its own files at the top of the zip (so the handler is `handler.<function>`)
    plus every shared directory (SHARED_DIRS) under its own name (`common/...`)."""
    directory = Path(directory)
    entries = [(p.relative_to(directory).as_posix(), p.read_bytes())
               for p in directory.rglob("*") if _packaged(p, directory)]
    for name in (SHARED_DIRS if shared is None else shared):
        base = REPO / name
        entries += [(p.relative_to(REPO).as_posix(), p.read_bytes()) for p in base.rglob("*") if _packaged(p, REPO)]
    return _zip(entries)


# --- IAM -----------------------------------------------------------------------------------------

def ensure_role(name: str, trust: dict, managed: list[str] = (), inline: dict[str, str | dict] | None = None,
                *, manage_inline: bool = True) -> str:
    """Create or update a role. With manage_inline, the role's inline policies become exactly `inline`."""
    iam = client("iam")
    try:
        arn = iam.get_role(RoleName=name)["Role"]["Arn"]
        iam.update_assume_role_policy(RoleName=name, PolicyDocument=json.dumps(trust))
    except ClientError as exc:
        if _error_code(exc) != "NoSuchEntity":
            raise
        arn = iam.create_role(RoleName=name, AssumeRolePolicyDocument=json.dumps(trust))["Role"]["Arn"]
        log(f"created role {name}")
    attached = {p["PolicyArn"] for p in iam.list_attached_role_policies(RoleName=name).get("AttachedPolicies", [])}
    for policy_arn in managed:
        if policy_arn not in attached:
            iam.attach_role_policy(RoleName=name, PolicyArn=policy_arn)
    inline = inline or {}
    for policy_name, document in inline.items():
        text = document if isinstance(document, str) else json.dumps(document)
        iam.put_role_policy(RoleName=name, PolicyName=policy_name, PolicyDocument=text)
    if manage_inline:
        for policy_name in iam.list_role_policies(RoleName=name).get("PolicyNames", []):
            if policy_name not in inline:
                iam.delete_role_policy(RoleName=name, PolicyName=policy_name)
                log(f"removed inline policy {policy_name} from {name}")
    return arn


def remove_role(name: str) -> bool:
    """Delete a role with its inline and attached policies. Returns False when it did not exist."""
    iam = client("iam")
    try:
        for policy_name in iam.list_role_policies(RoleName=name).get("PolicyNames", []):
            iam.delete_role_policy(RoleName=name, PolicyName=policy_name)
        for policy in iam.list_attached_role_policies(RoleName=name).get("AttachedPolicies", []):
            iam.detach_role_policy(RoleName=name, PolicyArn=policy["PolicyArn"])
        iam.delete_role(RoleName=name)
    except ClientError as exc:
        if _error_code(exc) == "NoSuchEntity":
            return False
        raise
    log(f"removed role {name}")
    return True


# --- SQS / DynamoDB -----------------------------------------------------------------------------

def queue_arn(url: str) -> str:
    return client("sqs").get_queue_attributes(QueueUrl=url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]


def ensure_queue(name: str, attributes: dict[str, str]) -> tuple[str, str, bool]:
    """Create the queue, or bring its attributes to `attributes`. Returns (url, arn, created)."""
    sqs = client("sqs")
    try:
        url = sqs.get_queue_url(QueueName=name)["QueueUrl"]
    except ClientError as exc:
        if _error_code(exc) not in ("AWS.SimpleQueueService.NonExistentQueue", "QueueDoesNotExist"):
            raise
        url = sqs.create_queue(QueueName=name, Attributes=attributes)["QueueUrl"]
        log(f"created queue {name}")
        return url, queue_arn(url), True
    mutable = {k: v for k, v in attributes.items() if k != "FifoQueue"}
    if mutable:
        sqs.set_queue_attributes(QueueUrl=url, Attributes=mutable)
    return url, queue_arn(url), False


def ensure_table(name: str, key: str, key_type: str = "S", *, sort: str | None = None, sort_type: str = "S",
                 indexes: list[dict] | None = None, stream: str | None = None, ttl: str | None = None) -> str:
    """Create the table if it is missing; bring its stream and TTL settings in line. Returns the ARN.

    indexes: global secondary indexes as {"name", "key", "key_type"?, "sort"?, "sort_type"?,
    "projection"? (default ALL)}. stream: a StreamViewType such as "NEW_AND_OLD_IMAGES".
    ttl: the attribute that holds an item's expiry (epoch seconds). Keys and indexes of an
    existing table are not changed.
    """
    ddb = client("dynamodb")
    try:
        table = ddb.describe_table(TableName=name)["Table"]
    except ClientError as exc:
        if _error_code(exc) != "ResourceNotFoundException":
            raise
        attributes = {key: key_type}
        schema = [{"AttributeName": key, "KeyType": "HASH"}]
        if sort:
            attributes[sort] = sort_type
            schema.append({"AttributeName": sort, "KeyType": "RANGE"})
        args: dict = {}
        if indexes:
            args["GlobalSecondaryIndexes"] = []
            for index in indexes:
                attributes[index["key"]] = index.get("key_type", "S")
                index_schema = [{"AttributeName": index["key"], "KeyType": "HASH"}]
                if index.get("sort"):
                    attributes[index["sort"]] = index.get("sort_type", "S")
                    index_schema.append({"AttributeName": index["sort"], "KeyType": "RANGE"})
                args["GlobalSecondaryIndexes"].append({
                    "IndexName": index["name"], "KeySchema": index_schema,
                    "Projection": {"ProjectionType": index.get("projection", "ALL")}})
        if stream:
            args["StreamSpecification"] = {"StreamEnabled": True, "StreamViewType": stream}
        table = ddb.create_table(
            TableName=name, KeySchema=schema,
            AttributeDefinitions=[{"AttributeName": n, "AttributeType": t} for n, t in attributes.items()],
            BillingMode="PAY_PER_REQUEST", **args)["TableDescription"]
        log(f"created table {name}")
    ddb.get_waiter("table_exists").wait(TableName=name, WaiterConfig={"Delay": 1, "MaxAttempts": 60})
    if stream and not (table.get("StreamSpecification") or {}).get("StreamEnabled"):
        ddb.update_table(TableName=name, StreamSpecification={"StreamEnabled": True, "StreamViewType": stream})
    if ttl:
        current = ddb.describe_time_to_live(TableName=name).get("TimeToLiveDescription", {})
        if current.get("TimeToLiveStatus") not in ("ENABLED", "ENABLING") or current.get("AttributeName") != ttl:
            ddb.update_time_to_live(TableName=name, TimeToLiveSpecification={"Enabled": True, "AttributeName": ttl})
    return table["TableArn"]


def table_stream_arn(name: str) -> str:
    """The ARN of the table's current stream (the table must have been created with stream=...)."""
    arn = client("dynamodb").describe_table(TableName=name)["Table"].get("LatestStreamArn")
    if not arn:
        raise RuntimeError(f"table {name} has no stream")
    return arn


# --- Lambda --------------------------------------------------------------------------------------

def wait_function(name: str, timeout: float = 120) -> None:
    lam = client("lambda")
    deadline = time.time() + timeout
    while True:
        cfg = lam.get_function_configuration(FunctionName=name)
        if cfg.get("State") == "Active" and cfg.get("LastUpdateStatus") in (None, "Successful"):
            return
        if cfg.get("State") == "Failed" or cfg.get("LastUpdateStatus") == "Failed":
            raise RuntimeError(f"function {name} failed: {cfg.get('StateReason') or cfg.get('LastUpdateStatusReason')}")
        if time.time() > deadline:
            raise TimeoutError(f"function {name} not ready after {timeout:.0f}s: {cfg.get('State')}/{cfg.get('LastUpdateStatus')}")
        time.sleep(1)


def _retry(call, attempts: int = 10):
    for attempt in range(attempts):
        try:
            return call()
        except ClientError as exc:
            # A freshly created role or a function still updating is retried, as on AWS.
            retryable = _error_code(exc) in ("ResourceConflictException", "InvalidParameterValueException")
            if not retryable or attempt == attempts - 1:
                raise
            time.sleep(2)


def ensure_function(name: str, *, role_arn: str, runtime: str, handler: str, code: bytes,
                    environment: dict[str, str], timeout: int = 30, memory: int = 128) -> str:
    """Create the function, or update what differs: its code, its configuration, both or neither.
    Returns the function ARN."""
    lam = client("lambda")
    config = dict(Role=role_arn, Runtime=runtime, Handler=handler, Timeout=timeout, MemorySize=memory,
                  Environment={"Variables": environment})
    try:
        current = lam.get_function_configuration(FunctionName=name)
    except ClientError as exc:
        if _error_code(exc) != "ResourceNotFoundException":
            raise
        arn = _retry(lambda: lam.create_function(FunctionName=name, Code={"ZipFile": code}, **config))["FunctionArn"]
        log(f"created function {name}")
        wait_function(name)
        return arn
    wait_function(name)
    changed = []
    if current.get("CodeSha256") != base64.b64encode(hashlib.sha256(code).digest()).decode():
        _retry(lambda: lam.update_function_code(FunctionName=name, ZipFile=code))
        wait_function(name)
        changed.append("code")
    deployed = dict(Role=current.get("Role"), Runtime=current.get("Runtime"), Handler=current.get("Handler"),
                    Timeout=current.get("Timeout"), MemorySize=current.get("MemorySize"),
                    Environment={"Variables": (current.get("Environment") or {}).get("Variables") or {}})
    if deployed != config:
        _retry(lambda: lam.update_function_configuration(FunctionName=name, **config))
        wait_function(name)
        changed.append("configuration")
    if changed:
        log(f"updated function {name} ({', '.join(changed)})")
    return current["FunctionArn"]


def remove_function(name: str) -> bool:
    """Delete a function and its event source mappings. Returns False when it did not exist."""
    lam = client("lambda")
    try:
        for mapping in lam.list_event_source_mappings(FunctionName=name).get("EventSourceMappings", []):
            lam.delete_event_source_mapping(UUID=mapping["UUID"])
        lam.delete_function(FunctionName=name)
    except ClientError as exc:
        if _error_code(exc) == "ResourceNotFoundException":
            return False
        raise
    log(f"removed function {name}")
    return True


def invoke(function: str, payload: dict | None = None) -> dict:
    """Invoke a function synchronously and return its decoded result; raise if the function errored."""
    response = client("lambda").invoke(FunctionName=function, Payload=json.dumps(payload or {}).encode())
    body = response["Payload"].read().decode() or "null"
    if response.get("FunctionError"):
        raise RuntimeError(f"function {function} failed: {body[:2000]}")
    return json.loads(body)


def ensure_sqs_mapping(function: str, source_arn: str, *, batch_size: int | None = None,
                       response_types: list[str] | None = None, **extra) -> str:
    """Create or update the event source mapping from `source_arn` to `function`. Returns its UUID.

    Works for SQS queues, Kinesis streams and DynamoDB streams. `extra` is passed through, e.g.
    StartingPosition="TRIM_HORIZON" (streams; create only), MaximumBatchingWindowInSeconds=1,
    MaximumRetryAttempts=2, BisectBatchOnFunctionError=True.
    """
    lam = client("lambda")
    settings: dict = dict(extra)
    if batch_size is not None:
        settings["BatchSize"] = batch_size
    if response_types is not None:
        settings["FunctionResponseTypes"] = list(response_types)
    existing = [m for m in lam.list_event_source_mappings(FunctionName=function).get("EventSourceMappings", [])
                if m.get("EventSourceArn") == source_arn]
    if existing:
        uuid = existing[0]["UUID"]
        # Only settings that differ are updated: on this emulator an update restarts the mapping's
        # poller, and records written meanwhile can be skipped.
        update = {k: v for k, v in settings.items()
                  if k not in ("StartingPosition", "StartingPositionTimestamp") and existing[0].get(k) != v}
        if update:
            _retry(lambda: lam.update_event_source_mapping(UUID=uuid, **update))
        return uuid
    uuid = _retry(lambda: lam.create_event_source_mapping(
        FunctionName=function, EventSourceArn=source_arn, **settings))["UUID"]
    log(f"created event source mapping {source_arn.rsplit(':', 1)[-1]} -> {function}")
    return uuid


ensure_mapping = ensure_sqs_mapping  # the same call, for stream sources


# --- S3 / KMS / SSM / Secrets Manager ----------------------------------------------------------------

def ensure_bucket(name: str, *, versioned: bool = False, kms_key: str | None = None) -> str:
    """Create the bucket if missing; set versioning and default KMS encryption. Returns its ARN."""
    s3 = client("s3")
    try:
        s3.head_bucket(Bucket=name)
    except ClientError as exc:
        if _error_code(exc) not in ("404", "NoSuchBucket", "NotFound"):
            raise
        s3.create_bucket(Bucket=name)
        log(f"created bucket {name}")
    if versioned:
        s3.put_bucket_versioning(Bucket=name, VersioningConfiguration={"Status": "Enabled"})
    if kms_key:
        s3.put_bucket_encryption(Bucket=name, ServerSideEncryptionConfiguration={"Rules": [
            {"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "aws:kms", "KMSMasterKeyID": kms_key}}]})
    return f"arn:aws:s3:::{name}"


def ensure_bucket_notification(bucket: str, configuration: dict) -> None:
    """Replace the bucket's notification configuration (QueueConfigurations, LambdaFunctionConfigurations, ...)."""
    client("s3").put_bucket_notification_configuration(Bucket=bucket, NotificationConfiguration=configuration)


def ensure_kms_alias(alias: str, description: str = "") -> str:
    """The key ARN behind `alias` (alias/...), creating a symmetric key and the alias when missing."""
    kms = client("kms")
    for page in kms.get_paginator("list_aliases").paginate():
        for entry in page.get("Aliases", []):
            if entry.get("AliasName") == alias and entry.get("TargetKeyId"):
                return kms.describe_key(KeyId=entry["TargetKeyId"])["KeyMetadata"]["Arn"]
    key = kms.create_key(Description=description or alias)["KeyMetadata"]
    kms.create_alias(AliasName=alias, TargetKeyId=key["KeyId"])
    log(f"created KMS key {alias}")
    return key["Arn"]


def ensure_parameter(name: str, value: str, *, overwrite: bool = False, secure: bool = False) -> None:
    """Create the SSM parameter. An existing one is left alone unless overwrite is set, so operators'
    changes survive a redeploy."""
    ssm = client("ssm")
    if not overwrite:
        try:
            ssm.get_parameter(Name=name)
            return
        except ClientError as exc:
            if _error_code(exc) != "ParameterNotFound":
                raise
    ssm.put_parameter(Name=name, Value=value, Type="SecureString" if secure else "String", Overwrite=True)


def ensure_secret(name: str, value: str, *, overwrite: bool = False) -> str:
    """Create the secret (or, with overwrite, put a new version). Returns its ARN."""
    sm = client("secretsmanager")
    try:
        arn = sm.describe_secret(SecretId=name)["ARN"]
    except ClientError as exc:
        if _error_code(exc) != "ResourceNotFoundException":
            raise
        return sm.create_secret(Name=name, SecretString=value)["ARN"]
    if overwrite:
        sm.put_secret_value(SecretId=name, SecretString=value)
    return arn


# --- SNS / EventBridge / Kinesis / Step Functions -------------------------------------------------

def ensure_topic(name: str, attributes: dict[str, str] | None = None) -> str:
    return client("sns").create_topic(Name=name, Attributes=attributes or {})["TopicArn"]


def ensure_subscription(topic_arn: str, protocol: str, endpoint: str, attributes: dict[str, str] | None = None) -> str:
    """Subscribe `endpoint` (a queue or function ARN) once, and set the subscription's attributes
    (RawMessageDelivery, FilterPolicy, FilterPolicyScope) to exactly `attributes`' values."""
    sns = client("sns")
    arn = None
    for page in sns.get_paginator("list_subscriptions_by_topic").paginate(TopicArn=topic_arn):
        for sub in page.get("Subscriptions", []):
            if sub.get("Endpoint") == endpoint and sub.get("Protocol") == protocol:
                arn = sub["SubscriptionArn"]
    if arn is None:
        arn = sns.subscribe(TopicArn=topic_arn, Protocol=protocol, Endpoint=endpoint,
                            ReturnSubscriptionArn=True)["SubscriptionArn"]
        log(f"subscribed {endpoint.rsplit(':', 1)[-1]} to {topic_arn.rsplit(':', 1)[-1]}")
    for key, value in (attributes or {}).items():
        sns.set_subscription_attributes(SubscriptionArn=arn, AttributeName=key, AttributeValue=value)
    return arn


def allow_queue_sender(queue_url: str, queue_arn_: str, service: str, source_arn: str) -> None:
    """Queue policy letting an AWS service principal (sns.amazonaws.com, events.amazonaws.com,
    s3.amazonaws.com) send to the queue on behalf of `source_arn`."""
    policy = {"Version": "2012-10-17", "Statement": [{
        "Effect": "Allow", "Principal": {"Service": service}, "Action": "sqs:SendMessage", "Resource": queue_arn_,
        "Condition": {"ArnEquals": {"aws:SourceArn": source_arn}}}]}
    client("sqs").set_queue_attributes(QueueUrl=queue_url, Attributes={"Policy": json.dumps(policy)})


def ensure_bus(name: str) -> str:
    events = client("events")
    try:
        return events.describe_event_bus(Name=name)["Arn"]
    except ClientError as exc:
        if _error_code(exc) != "ResourceNotFoundException":
            raise
    arn = events.create_event_bus(Name=name)["EventBusArn"]
    log(f"created event bus {name}")
    return arn


def ensure_rule(name: str, *, bus: str = "default", pattern: dict | None = None, schedule: str | None = None,
                targets: list[dict], enabled: bool = True) -> str:
    """Create or update an EventBridge rule with exactly `targets` ({"Id", "Arn", and optionally
    "RoleArn", "Input", "InputPath", "SqsParameters", ...}). Give `pattern` or `schedule`
    (e.g. "rate(1 minute)"; schedules live on the default bus). Lambda targets get the invoke
    permission."""
    events = client("events")
    args: dict = {"Name": name, "EventBusName": bus, "State": "ENABLED" if enabled else "DISABLED"}
    if pattern is not None:
        args["EventPattern"] = json.dumps(pattern)
    if schedule is not None:
        args["ScheduleExpression"] = schedule
    arn = events.put_rule(**args)["RuleArn"]
    current = {t["Id"] for t in events.list_targets_by_rule(Rule=name, EventBusName=bus).get("Targets", [])}
    stale = sorted(current - {t["Id"] for t in targets})
    if stale:
        events.remove_targets(Rule=name, EventBusName=bus, Ids=stale)
    if targets:
        events.put_targets(Rule=name, EventBusName=bus, Targets=targets)
    for target in targets:
        if ":lambda:" in target["Arn"]:
            allow_invoke(target["Arn"].rsplit(":", 1)[-1], "events.amazonaws.com", arn, f"rule-{name}")
    return arn


def remove_rule(name: str, bus: str = "default") -> None:
    events = client("events")
    try:
        ids = [t["Id"] for t in events.list_targets_by_rule(Rule=name, EventBusName=bus).get("Targets", [])]
        if ids:
            events.remove_targets(Rule=name, EventBusName=bus, Ids=ids)
        events.delete_rule(Name=name, EventBusName=bus)
    except ClientError as exc:
        if _error_code(exc) != "ResourceNotFoundException":
            raise


def allow_invoke(function: str, principal: str, source_arn: str, statement_id: str) -> None:
    """Resource policy statement letting a service principal invoke the function (idempotent)."""
    try:
        client("lambda").add_permission(FunctionName=function, StatementId=statement_id, Action="lambda:InvokeFunction",
                                        Principal=principal, SourceArn=source_arn)
    except ClientError as exc:
        if _error_code(exc) != "ResourceConflictException":
            raise


def ensure_stream(name: str, shards: int = 1) -> str:
    """Create the Kinesis stream if missing and wait until it is active. Returns its ARN."""
    kinesis = client("kinesis")
    try:
        kinesis.describe_stream_summary(StreamName=name)
    except ClientError as exc:
        if _error_code(exc) != "ResourceNotFoundException":
            raise
        kinesis.create_stream(StreamName=name, ShardCount=shards)
        log(f"created stream {name}")
    deadline = time.time() + 60
    while True:
        try:
            summary = kinesis.describe_stream_summary(StreamName=name)["StreamDescriptionSummary"]
            if summary["StreamStatus"] == "ACTIVE":
                return summary["StreamARN"]
        except ClientError as exc:
            if _error_code(exc) != "ResourceNotFoundException":
                raise
        if time.time() > deadline:
            raise TimeoutError(f"stream {name} is not active after 60s")
        time.sleep(0.5)


def ensure_state_machine(name: str, definition: dict, role_arn: str) -> str:
    """Create the state machine or update its definition and role. Returns its ARN."""
    sfn = client("stepfunctions")
    arn = f"arn:aws:states:{REGION}:{account_id()}:stateMachine:{name}"
    text = json.dumps(definition)
    try:
        sfn.describe_state_machine(stateMachineArn=arn)
    except ClientError as exc:
        if _error_code(exc) not in ("StateMachineDoesNotExist", "ResourceNotFound"):
            raise
        created = _retry(lambda: sfn.create_state_machine(name=name, definition=text, roleArn=role_arn))
        log(f"created state machine {name}")
        return created["stateMachineArn"]
    sfn.update_state_machine(stateMachineArn=arn, definition=text, roleArn=role_arn)
    return arn


# --- API Gateway (REST) ----------------------------------------------------------------------------

def rest_api_id(name: str) -> str | None:
    apis = [a for a in client("apigateway").get_rest_apis(limit=500).get("items", []) if a.get("name") == name]
    return apis[0]["id"] if apis else None


def ensure_rest_api(name: str, routes: list[dict]) -> str:
    """Create the REST API if missing and make its methods exactly `routes`. Returns the API id.

    A route is {"method": "POST", "path": "/captures", "function": "<lambda name>"} for a Lambda
    proxy integration, or {"method", "path", "mock": {"status": 410, "body": {...}}} for a fixed
    answer. Path parts in braces are path parameters. Resources and methods that no route names
    are removed.

    This changes the API's definition only. A stage serves the deployment it points at, so
    nothing here is live until deploy_stage() is called.
    """
    apigw = client("apigateway")
    api_id = rest_api_id(name)
    if api_id is None:
        api_id = apigw.create_rest_api(name=name)["id"]
        log(f"created REST API {name}")

    def resources() -> dict[str, dict]:
        items = []
        for page in apigw.get_paginator("get_resources").paginate(restApiId=api_id, embed=["methods"]):
            items += page.get("items", [])
        return {item["path"]: item for item in items}

    wanted: dict[str, set[str]] = {}
    for route in routes:
        wanted.setdefault(route["path"].rstrip("/") or "/", set()).add(route["method"].upper())
    existing = resources()
    for path in sorted(wanted):
        parts, current = [p for p in path.split("/") if p], ""
        for part in parts:
            parent = existing[current or "/"]["id"]
            current = f"{current}/{part}"
            if current not in existing:
                existing[current] = apigw.create_resource(restApiId=api_id, parentId=parent, pathPart=part)
                existing[current].setdefault("path", current)
    for route in routes:
        path, method = route["path"].rstrip("/") or "/", route["method"].upper()
        resource_id = existing[path]["id"]
        if method in (existing[path].get("resourceMethods") or {}):
            apigw.delete_method(restApiId=api_id, resourceId=resource_id, httpMethod=method)
        apigw.put_method(restApiId=api_id, resourceId=resource_id, httpMethod=method, authorizationType="NONE")
        if "function" in route:
            function_arn = f"arn:aws:lambda:{REGION}:{account_id()}:function:{route['function']}"
            apigw.put_integration(
                restApiId=api_id, resourceId=resource_id, httpMethod=method, type="AWS_PROXY",
                integrationHttpMethod="POST",
                uri=f"arn:aws:apigateway:{REGION}:lambda:path/2015-03-31/functions/{function_arn}/invocations")
            allow_invoke(route["function"], "apigateway.amazonaws.com",
                         f"arn:aws:execute-api:{REGION}:{account_id()}:{api_id}/*/*", f"api-{name}")
        else:
            status = str(route["mock"]["status"])
            apigw.put_integration(restApiId=api_id, resourceId=resource_id, httpMethod=method, type="MOCK",
                                  requestTemplates={"application/json": json.dumps({"statusCode": int(status)})})
            apigw.put_method_response(restApiId=api_id, resourceId=resource_id, httpMethod=method, statusCode=status)
            apigw.put_integration_response(
                restApiId=api_id, resourceId=resource_id, httpMethod=method, statusCode=status,
                responseTemplates={"application/json": json.dumps(route["mock"].get("body", {}))})
    # Remove what no route names: stale methods first, then resources without methods or children.
    current = resources()
    for path, item in current.items():
        for method in sorted(set(item.get("resourceMethods") or {}) - wanted.get(path, set())):
            apigw.delete_method(restApiId=api_id, resourceId=item["id"], httpMethod=method)
    keep = {"/"}
    for path in wanted:
        parts = [p for p in path.split("/") if p]
        keep |= {"/" + "/".join(parts[:i]) for i in range(1, len(parts) + 1)}
    for path in sorted(set(current) - keep, key=len, reverse=True):
        apigw.delete_resource(restApiId=api_id, resourceId=current[path]["id"])
    return api_id


def deploy_stage(api_id: str, stage: str = "prod") -> str:
    """Create a new deployment of the API's current definition and point `stage` at it."""
    return client("apigateway").create_deployment(restApiId=api_id, stageName=stage)["id"]


def stage_url(api_id: str, stage: str, path: str) -> str:
    """Where a stage is reachable from the workstation and from Lambda functions."""
    return f"{FUNCTION_ENDPOINT}/restapis/{api_id}/{stage}/_user_request_/{path.lstrip('/')}"


# --- parcelgrid additions --------------------------------------------------------------------------

def role_policy(function: str) -> dict:
    """The inline policy of a function's role: iam/<function>.json."""
    return json.loads((REPO / "iam" / f"{function}.json").read_text(encoding="utf-8"))


def ensure_service_function(function: str, service: str, *, timeout: int = 30, memory: int = 128,
                            environment: dict[str, str] | None = None) -> str:
    """Deploy services/<service>/ as Lambda `function` (handler `handler.handler`) with its role
    `<function>-role`, whose inline policy is iam/<function>.json. Returns the function ARN."""
    role_arn = ensure_role(f"{function}-role", LAMBDA_TRUST, managed=[BASIC_EXECUTION],
                           inline={"access": role_policy(function)})
    variables = {"AWS_ENDPOINT_URL": FUNCTION_ENDPOINT, **(environment or {})}
    return ensure_function(function, role_arn=role_arn, runtime=RUNTIME, handler="handler.handler",
                           code=package_service(REPO / "services" / service), environment=variables,
                           timeout=timeout, memory=memory)


def run_function(function: str, payload: dict | None = None, *, timeout: int = 300) -> dict:
    """Invoke a function that may run long (a bulk load, a rebuild) and return its decoded result.

    Unlike invoke(), this waits up to `timeout` seconds and never sends the request a second time.
    """
    patient = boto3.client("lambda", endpoint_url=ENDPOINT, config=Config(
        region_name=REGION, connect_timeout=10, read_timeout=timeout, retries={"max_attempts": 1, "mode": "standard"}))
    response = patient.invoke(FunctionName=function, Payload=json.dumps(payload or {}).encode())
    body = response["Payload"].read().decode() or "null"
    if response.get("FunctionError"):
        raise RuntimeError(f"function {function} failed: {body[:2000]}")
    return json.loads(body)


def run_rebuild(function: str, name: str, *, rounds: int = 60) -> dict:
    """Run a registered rebuild to completion: one invocation per round (projections/rounds.py)."""
    result: dict = {}
    failed = 0
    for _ in range(rounds):
        result = run_function(function, {"name": name}, timeout=300)
        if result.get("complete", True):
            return result
        failed = failed + 1 if result.get("error") else 0
        if failed >= 3:
            raise RuntimeError(f"rebuild {name} failed {failed} rounds in a row: {result['error']}")
    raise RuntimeError(f"rebuild {name} is not complete after {rounds} rounds: {result}")


def mappings(function: str, source_arn: str) -> list[dict]:
    """The function's event source mappings from `source_arn` (those being deleted excluded)."""
    found = client("lambda").list_event_source_mappings(FunctionName=function).get("EventSourceMappings", [])
    return [m for m in found if m.get("EventSourceArn") == source_arn and m.get("State") != "Deleting"]


def remove_mappings(function: str, source_arn: str, timeout: float = 60) -> int:
    """Delete the function's mappings from `source_arn` and wait until they are gone."""
    lam = client("lambda")
    try:
        victims = mappings(function, source_arn)
    except ClientError as exc:
        if _error_code(exc) == "ResourceNotFoundException":
            return 0
        raise
    for mapping in victims:
        lam.delete_event_source_mapping(UUID=mapping["UUID"])
    deadline = time.time() + timeout
    while victims and time.time() < deadline:
        listed = lam.list_event_source_mappings(FunctionName=function).get("EventSourceMappings", [])
        if not any(m.get("EventSourceArn") == source_arn for m in listed):
            break
        time.sleep(0.5)
    if victims:
        log(f"removed {len(victims)} event source mapping(s) of {function}")
    return len(victims)


def stage_variables(api_id: str, stage: str) -> dict | None:
    """The stage's variables, or None when the stage does not exist."""
    try:
        return client("apigateway").get_stage(restApiId=api_id, stageName=stage).get("variables") or {}
    except ClientError as exc:
        if _error_code(exc) == "NotFoundException":
            return None
        raise


def release_stage(api_id: str, stage: str, release: str) -> bool:
    """Make `stage` serve the API's current definition as release `release`.

    The stage remembers the release it serves (stage variable `release`). Nothing happens when it
    already serves `release`; otherwise a new deployment is created. Returns True when it was.
    """
    current = stage_variables(api_id, stage)
    if current is not None and current.get("release") == release:
        return False
    client("apigateway").create_deployment(restApiId=api_id, stageName=stage, variables={"release": release},
                                           description=f"release {release}")
    log(f"stage {stage} now serves release {release}")
    return True
