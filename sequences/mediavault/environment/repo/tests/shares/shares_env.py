"""What the share links' and the exports' tests share, on top of tests/indexer/: the fakes, with the
`shares` table and the update forms common/shares.py uses, and the real delivery function standing
behind the function under test, over the same fake catalog.

Functions are loaded by their modules' plain names, as in their packages (tests/indexer/indexer_env.py).
"""

from __future__ import annotations

import json
import re

from tests.indexer import fakes, indexer_env

TENANT = indexer_env.TENANT
OTHER = indexer_env.OTHER
asset = indexer_env.asset

fakes.TABLES.setdefault("shares", {"key": ("token_hash",), "indexes": {"by-asset": ("subject", "created_at")}})


class Dynamo(fakes.FakeDynamo):
    """FakeDynamo with update_item for `SET #a = :v[, ...] [ADD #n :v]` under a condition."""

    def update_item(self, TableName, Key, UpdateExpression, ConditionExpression=None, ExpressionAttributeNames=None,
                    ExpressionAttributeValues=None):
        self._record("update_item", TableName)
        names, values = ExpressionAttributeNames or {}, ExpressionAttributeValues or {}
        key = self._key(TableName, Key)
        current = self.tables[TableName].get(key)
        if not fakes.holds(current, ConditionExpression, names, values):
            raise fakes.error("ConditionalCheckFailedException")
        match = re.fullmatch(r"SET (.+?)(?: ADD (#\w+) (:\w+))?", UpdateExpression)
        if not match:
            raise fakes.Unsupported(f"update {UpdateExpression!r}")
        item = dict(current or Key)
        for assignment in match.group(1).split(", "):
            name, value = (part.strip() for part in assignment.split("="))
            item[names.get(name, name)] = values[value]
        if match.group(2):
            name = names[match.group(2)]
            total = int((item.get(name) or {"N": "0"})["N"]) + int(values[match.group(3)]["N"])
            item[name] = {"N": str(total)}
        self.tables[TableName][key] = item
        return {}


class Stack:
    """The fakes installed, the delivery function behind mv-deliver, and `service` loaded."""

    def __init__(self, service: str):
        self.fake = indexer_env.install()
        self.fake.dynamo = Dynamo()
        from common import aws
        aws._clients["dynamodb"] = self.fake.dynamo
        self.profiles = indexer_env.Profiles()
        deliver = indexer_env.load("deliver")
        indexer_env.unload("deliver")
        self.delivered = []
        self.fake.lam.functions["mv-deliver"] = lambda event: self.delivered.append(event) or deliver.handler(event, None)
        self.service = service
        self.handler = indexer_env.load(service)
        self.dynamo = self.fake.dynamo

    def close(self):
        indexer_env.unload(self.service, "deliver")
        self.profiles.close()
        indexer_env.uninstall()

    def tenant(self, tenant_id: str = TENANT, **fields) -> dict:
        record = dict({"tenant_id": tenant_id, "name": tenant_id, "plan": "team"}, **fields)
        self.dynamo.put_plain("tenants", record)
        return record

    def store(self, *records: dict) -> None:
        for record in records:
            self.dynamo.put_plain("assets", record)

    def set_state(self, record: dict, state: str) -> dict:
        changed = dict(record, state=state)
        self.store(changed)
        return changed


def request(method: str, resource: str, *, params: dict, tenant: str | None = TENANT, body=None) -> dict:
    event = indexer_env.request(method, resource, tenant=tenant, params=params)
    if body is not None:
        event["body"] = json.dumps(body)
    return event


def answer(response: dict) -> tuple[int, dict, dict]:
    return response["statusCode"], json.loads(response["body"] or "{}"), response.get("headers") or {}
