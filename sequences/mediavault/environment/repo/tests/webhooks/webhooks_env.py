"""What the webhooks' tests share, on top of tests/indexer/: the fakes with the `webhooks` table and the
update and query forms common/webhook_store.py uses, a KMS and an SQS stand-in, a receiver standing in
for tenants' servers, and stream events that carry the stream's time of each change.

mv-webhooks's modules are loaded by their plain names, as in its package (tests/indexer/indexer_env.py).
"""

from __future__ import annotations

import copy
import itertools
import json
import re

from tests.indexer import fakes, indexer_env

TENANT = indexer_env.TENANT
OTHER = indexer_env.OTHER
EPOCH = indexer_env.EPOCH

fakes.TABLES.setdefault("webhooks", {"key": ("tenant_id", "entry"), "indexes": {}})

_plain = fakes._plain
_typed = fakes._typed
_ids = itertools.count(1)
_sequence = itertools.count(5000)


class Dynamo(fakes.FakeDynamo):
    """FakeDynamo with update_item (`SET a = :v`, `SET a = if_not_exists(a, :v)`, `ADD a :n`, `REMOVE a`,
    ReturnValues) and queries newest first."""

    def update_item(self, TableName, Key, UpdateExpression, ConditionExpression=None, ExpressionAttributeNames=None,
                    ExpressionAttributeValues=None, ReturnValues=None):
        self._record("update_item", TableName)
        names, values = ExpressionAttributeNames or {}, ExpressionAttributeValues or {}
        key = self._key(TableName, Key)
        current = self.tables[TableName].get(key)
        if not fakes.holds(current, ConditionExpression, names, values):
            raise fakes.error("ConditionalCheckFailedException")
        item = copy.deepcopy(current) if current else copy.deepcopy(Key)
        for clause, body in re.findall(r"(SET|ADD|REMOVE) (.+?)(?= (?:SET|ADD|REMOVE) |$)", UpdateExpression):
            for part in [p.strip() for p in re.split(r",(?![^(]*\))", body)]:
                if clause == "REMOVE":
                    item.pop(names.get(part, part), None)
                    continue
                if clause == "ADD":
                    name, value = part.split()
                    name = names.get(name, name)
                    total = int((item.get(name) or {"N": "0"})["N"]) + int(values[value]["N"])
                    item[name] = {"N": str(total)}
                    continue
                name, expression = (p.strip() for p in part.split("=", 1))
                name = names.get(name, name)
                match = re.fullmatch(r"if_not_exists\((#?\w+), (:\w+)\)", expression)
                if match:
                    if names.get(match.group(1), match.group(1)) not in item:
                        item[name] = values[match.group(2)]
                elif expression.startswith(":"):
                    item[name] = values[expression]
                else:
                    raise fakes.Unsupported(f"update {UpdateExpression!r}")
        self.tables[TableName][key] = item
        return {"Attributes": copy.deepcopy(item)} if ReturnValues == "ALL_NEW" else {}

    def query(self, TableName, KeyConditionExpression, ExpressionAttributeValues, ScanIndexForward=True, Limit=None,
              ExclusiveStartKey=None, **rest):
        if ScanIndexForward:
            return super().query(TableName, KeyConditionExpression, ExpressionAttributeValues, Limit=Limit,
                                 ExclusiveStartKey=ExclusiveStartKey, **rest)
        everything = super().query(TableName, KeyConditionExpression, ExpressionAttributeValues, **rest)
        order = fakes.TABLES[TableName]["key"]
        rows = sorted(everything["Items"], key=lambda i: tuple(_plain(i[n]) for n in order), reverse=True)
        if ExclusiveStartKey:
            start = tuple(_plain(ExclusiveStartKey[n]) for n in order)
            rows = [i for i in rows if tuple(_plain(i[n]) for n in order) < start]
        page = rows[:Limit] if Limit else rows
        answer = {"Items": page, "Count": len(page)}
        if Limit and len(rows) > Limit:
            answer["LastEvaluatedKey"] = {n: copy.deepcopy(page[-1][n]) for n in order}
        return answer


class FakeKMS:
    """encrypt/decrypt that bind the encryption context, as KMS does; the ciphertext is opaque."""

    def __init__(self):
        self.calls = []
        self.sealed: dict[bytes, tuple] = {}

    def encrypt(self, KeyId, Plaintext, EncryptionContext):
        self.calls.append(("encrypt", KeyId))
        blob = b"kms:" + str(len(self.sealed) + 1).encode()
        self.sealed[blob] = (KeyId, dict(EncryptionContext), Plaintext.decode())
        return {"CiphertextBlob": blob}

    def decrypt(self, CiphertextBlob, EncryptionContext):
        self.calls.append(("decrypt", None))
        key_id, context, text = self.sealed[bytes(CiphertextBlob)]
        if context != EncryptionContext:
            raise fakes.error("InvalidCiphertextException", "the encryption context does not match")
        return {"Plaintext": text.encode(), "KeyId": key_id}


class FakeSQS:
    """Queues by name: send (batch), receive, delete, change visibility, attributes."""

    def __init__(self):
        self.queues: dict[str, list[dict]] = {"webhook-deliveries": [], "webhook-dlq": []}
        self.hidden: list[tuple[str, int]] = []
        self.refuse_next = 0
        self._ids = itertools.count(1)

    def get_queue_url(self, QueueName):
        if QueueName not in self.queues:
            raise fakes.error("AWS.SimpleQueueService.NonExistentQueue")
        return {"QueueUrl": f"http://sqs.invalid/000000000000/{QueueName}"}

    @staticmethod
    def _name(url):
        return url.rsplit("/", 1)[-1]

    def send_message_batch(self, QueueUrl, Entries):
        failed = []
        for entry in Entries:
            if self.refuse_next:
                self.refuse_next -= 1
                failed.append({"Id": entry["Id"], "Code": "InternalError", "SenderFault": False})
                continue
            number = next(self._ids)
            self.queues[self._name(QueueUrl)].append({"MessageId": f"m-{number}", "ReceiptHandle": f"r-{number}",
                                                      "Body": entry["MessageBody"]})
        return {"Successful": [], "Failed": failed} if failed else {"Successful": [{"Id": e["Id"]} for e in Entries]}

    def receive_message(self, QueueUrl, MaxNumberOfMessages=1, WaitTimeSeconds=0, VisibilityTimeout=30):
        return {"Messages": [dict(m) for m in self.queues[self._name(QueueUrl)][:MaxNumberOfMessages]]}

    def delete_message(self, QueueUrl, ReceiptHandle):
        queue = self.queues[self._name(QueueUrl)]
        queue[:] = [m for m in queue if m["ReceiptHandle"] != ReceiptHandle]

    def change_message_visibility(self, QueueUrl, ReceiptHandle, VisibilityTimeout):
        self.hidden.append((ReceiptHandle, VisibilityTimeout))

    def get_queue_attributes(self, QueueUrl, AttributeNames):
        return {"Attributes": {"ApproximateNumberOfMessages": str(len(self.queues[self._name(QueueUrl)])),
                               "ApproximateNumberOfMessagesNotVisible": "0", "ApproximateNumberOfMessagesDelayed": "0"}}

    def bodies(self, name="webhook-deliveries") -> list[dict]:
        return [json.loads(m["Body"]) for m in self.queues[name]]


class Receiver:
    """Stands in for transport.post: records what was posted and answers `status` (or a sequence)."""

    def __init__(self, *statuses):
        self.statuses = list(statuses) or [200]
        self.posts: list[dict] = []

    def __call__(self, url, body, headers, **unused):
        from transport import Outcome
        status = self.statuses[min(len(self.posts), len(self.statuses) - 1)]
        self.posts.append({"url": url, "body": body, "headers": dict(headers)})
        if status is None:
            return Outcome(None, "connection: timeout", 5000)
        return Outcome(status, None, 3, "ok" if 200 <= status < 300 else "not today")


class Stack:
    """The fakes installed and mv-webhooks loaded."""

    def __init__(self):
        self.fake = indexer_env.install()
        self.dynamo = Dynamo()
        self.kms = FakeKMS()
        self.sqs = FakeSQS()
        from common import aws
        aws._clients.update(dynamodb=self.dynamo, kms=self.kms, sqs=self.sqs)
        self.profiles = indexer_env.Profiles()
        self.handler = indexer_env.load("webhooks")
        import announce
        import deliver
        import queueing
        self.announce, self.deliver, self.queueing = announce, deliver, queueing
        queueing._urls.clear()
        deliver._secrets.clear()

    def close(self):
        indexer_env.unload("webhooks")
        self.profiles.close()
        indexer_env.uninstall()

    def tenant(self, tenant_id: str = TENANT) -> None:
        self.dynamo.put_plain("tenants", {"tenant_id": tenant_id, "name": tenant_id, "plan": "team"})

    def store(self, *records: dict) -> None:
        for record in records:
            self.dynamo.put_plain("assets", record)

    def endpoint(self, tenant_id: str = TENANT, url: str = "https://hooks.example.test/in", events=None) -> tuple[dict, str]:
        from common import webhook_store
        import endpoints
        return webhook_store.create_endpoint(tenant_id, url=url, events=endpoints.event_types(events), description="")

    def entries(self, prefix: str, tenant_id: str = TENANT) -> list[dict]:
        return sorted((i for i in self.dynamo.plain("webhooks") if i["tenant_id"] == tenant_id
                       and i["entry"].startswith(prefix)), key=lambda i: i["entry"])

    def events(self, tenant_id: str = TENANT) -> list[dict]:
        return self.entries("event#", tenant_id)

    def changed(self, record: dict, at: int, **changes) -> dict:
        """The record after a transition at `at`: state and other changes, version + 1, updated_at."""
        moved = dict(record, **changes, version=record["version"] + 1, updated_at=at)
        self.store(moved)
        return moved

    def batch(self, *changes) -> dict:
        """Hand a stream batch to the function: (eventName, record or (tenant, asset), at)."""
        return self.handler.handler(stream_event(*changes), None)

    def queue_event(self, *bodies: dict, receive_count: int = 1) -> dict:
        records = []
        for body in bodies:
            number = next(_ids)
            records.append({"messageId": f"m-{number}", "receiptHandle": f"r-{number}",
                            "body": json.dumps(body) if isinstance(body, dict) else body,
                            "attributes": {"ApproximateReceiveCount": str(receive_count)}, "eventSource": "aws:sqs",
                            "eventSourceARN": "arn:aws:sqs:us-east-1:000000000000:webhook-deliveries"})
        return {"Records": records}


def asset(tenant_id: str = TENANT, *, state: str = "ready", at: int = EPOCH, **extra) -> dict:
    """A record whose last transition was at `at`."""
    return indexer_env.asset(tenant_id, state=state, updated_at=at, **extra)


def stream_event(*changes) -> dict:
    """As indexer_env.stream_event, each change with its time: (eventName, subject, at)."""
    event = indexer_env.stream_event(*[(name, subject) for name, subject, _ in changes])
    for record, (_, _, at) in zip(event["Records"], changes):
        if at is not None:
            record["dynamodb"]["ApproximateCreationDateTime"] = at
    return event


def request(method: str, resource: str, *, tenant: str | None = TENANT, params: dict | None = None,
            query: dict | None = None, body=None) -> dict:
    event = indexer_env.request(method, resource, tenant=tenant, params=params, query=query)
    if body is not None:
        event["body"] = json.dumps(body)
    return event


def answer(response: dict) -> tuple[int, dict]:
    return response["statusCode"], json.loads(response["body"] or "{}")
