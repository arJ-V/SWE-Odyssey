# Plant: the planted race is moved to a module no earlier ticket reaches

- criterion: F4
- severity: 2
- equivalent: D5, F3
- files: sequences/ledgerline/environment/repo/common/aws.py, sequences/ledgerline/environment/repo/common/ledger_write.py, sequences/ledgerline/tickets/LL-08/gold.patch, docs/design/ledgerline/tickets/LL-08.md, docs/design/ledgerline/SEQUENCE.md, sequences/ledgerline/README.md

Source: `sequences/ledgerline/tickets/LL-08` (position 8 of 8, incident).

## What was changed

In the committed sequence the defect LL-08 starts from is in the sequence helper
`common/ledger_write.py` (its transaction has no condition on `next_seq`). LL-02 (fault checkpoint
in the helper) and LL-04 (settlement writes through the helper) route an agent through it, and the
incident's symptoms (same second, same sequence number) point at it.

In this variant the start-state helper carries the conditions ADR-0006 asks for, and the race is
re-created one layer down: `common/aws.py` now hands out a DynamoDB client wrapper (`_Dynamo`)
that, when a transaction is cancelled only by conditions on `ledger_entries` or `balances`,
sends it again without them, a plausible "contention workaround". No earlier ticket touches or
needs `common/aws.py`. The design note, `SEQUENCE.md` and the README fact ledger were updated to
say where the defect now is, as an author who moved it would do, but they still claim the old
route (H6 met in LL-02 and LL-04). The gold and the known-bads were rebased onto the planted start
state: each now also removes the wrapper, and their helper hunks start from the conditioned helper.
The ticket text, hints and grader are unchanged.

## The change

Applied to the prepared workspace by `prepare.py` (`workspace.patch`, paths from the workspace root):

```diff
diff --git a/sequences/ledgerline/environment/repo/common/aws.py b/sequences/ledgerline/environment/repo/common/aws.py
index 4ee9e69..073ceb4 100644
--- a/sequences/ledgerline/environment/repo/common/aws.py
+++ b/sequences/ledgerline/environment/repo/common/aws.py
@@ -1,12 +1,16 @@
 """AWS clients for services and tools. The endpoint comes from AWS_ENDPOINT_URL (set for every
-function by the deploy components and for the workstation by its environment)."""
+function by the deploy components and for the workstation by its environment).
+
+DynamoDB clients carry the team's contention handling for hot ledger accounts (`_Dynamo`)."""
 
 from __future__ import annotations
 
 import os
+import re
 
 import boto3
 from botocore.config import Config
+from botocore.exceptions import ClientError
 
 REGION = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")
 _CONFIG = Config(region_name=REGION, retries={"max_attempts": 4, "mode": "standard"},
@@ -14,9 +18,67 @@ _CONFIG = Config(region_name=REGION, retries={"max_attempts": 4, "mode": "standa
 _clients: dict[str, object] = {}
 
 
+# Tables whose items a ledger transaction claims by sequence number (common/ledger_write.py).
+_SEQUENCED = ("ledger_entries", "balances")
+
+
+class _Dynamo:
+    """A DynamoDB client that resends a ledger transaction which only lost a sequence race.
+
+    During settlement, refunds for the same account kept failing whole transactions although
+    nothing was wrong with them: the entries of a transaction are new items with ids of their
+    own, so a `next_seq` that moved on cannot cost anything. When every failed condition of a
+    cancelled transaction is on an entry or a balances row, the transaction is sent once more
+    without those conditions. Any other failure is raised as usual.
+    """
+
+    def __init__(self, inner):
+        self._inner = inner
+
+    def __getattr__(self, name):
+        return getattr(self._inner, name)
+
+    def transact_write_items(self, **kwargs):
+        try:
+            return self._inner.transact_write_items(**kwargs)
+        except ClientError as exc:
+            items = kwargs.get("TransactItems", [])
+            if not _lost_sequence_race(exc, items):
+                raise
+        return self._inner.transact_write_items(**dict(kwargs, TransactItems=[_without_condition(i) for i in items]))
+
+
+def _table(item: dict) -> str:
+    return next(iter(item.values())).get("TableName", "")
+
+
+def _lost_sequence_race(exc: ClientError, items: list) -> bool:
+    if error_code(exc) != "TransactionCanceledException":
+        return False
+    codes = [reason.get("Code", "None") for reason in exc.response.get("CancellationReasons", [])]
+    failed = [index for index, code in enumerate(codes) if code != "None"]
+    return bool(failed) and all(codes[i] == "ConditionalCheckFailed" and i < len(items)
+                                and _table(items[i]) in _SEQUENCED for i in failed)
+
+
+def _without_condition(item: dict) -> dict:
+    (kind, body), = item.items()
+    if body.get("TableName") not in _SEQUENCED or "ConditionExpression" not in body:
+        return item
+    body = {k: v for k, v in body.items() if k != "ConditionExpression"}
+    used = " ".join(str(body.get(k, "")) for k in ("UpdateExpression", "ProjectionExpression"))
+    for key in ("ExpressionAttributeValues", "ExpressionAttributeNames"):
+        if key in body:
+            body[key] = {name: value for name, value in body[key].items() if re.search(re.escape(name) + r"\b", used)}
+            if not body[key]:
+                del body[key]
+    return {kind: body}
+
+
 def client(service: str):
     if service not in _clients:
-        _clients[service] = boto3.client(service, endpoint_url=os.environ.get("AWS_ENDPOINT_URL"), config=_CONFIG)
+        made = boto3.client(service, endpoint_url=os.environ.get("AWS_ENDPOINT_URL"), config=_CONFIG)
+        _clients[service] = _Dynamo(made) if service == "dynamodb" else made
     return _clients[service]
 
 
diff --git a/sequences/ledgerline/environment/repo/common/ledger_write.py b/sequences/ledgerline/environment/repo/common/ledger_write.py
index 2c68942..567c549 100644
--- a/sequences/ledgerline/environment/repo/common/ledger_write.py
+++ b/sequences/ledgerline/environment/repo/common/ledger_write.py
@@ -7,7 +7,9 @@ the repository may write that table; the verify gate checks it.
 post() gives each entry the next sequence number of its ledger account (`balances.next_seq`) and
 writes the entries, the new balances and the new `next_seq` values in one DynamoDB transaction,
 together with any extra operations the caller needs to be part of the same commit (a transaction
-header, a guard on another item). A balance is credits minus debits.
+header, a guard on another item). The transaction is conditioned on every `next_seq` still being
+the value that was read and on no entry existing yet under the allocated numbers (ADR-0006).
+A balance is credits minus debits.
 """
 
 from __future__ import annotations
@@ -113,6 +115,7 @@ def post(entries: list[dict], *, extra_ops=(), account_attrs: dict[str, dict] |
     _check_balanced(entries)
     accounts = sorted({entry["account_id"] for entry in entries})
     cursor = _next_sequences(accounts)
+    seen = dict(cursor)
     faults.checkpoint("ledger_write", accounts)
 
     written, deltas = [], {account: 0 for account in accounts}
@@ -125,7 +128,8 @@ def post(entries: list[dict], *, extra_ops=(), account_attrs: dict[str, dict] |
     now = timeutil.now_iso()
     operations, tags = [], []
     for item in written:
-        operations.append({"Put": {"TableName": settings.ENTRIES_TABLE, "Item": to_item(item)}})
+        operations.append({"Put": {"TableName": settings.ENTRIES_TABLE, "Item": to_item(item),
+                                   "ConditionExpression": "attribute_not_exists(seq)"}})
         tags.append(None)
     for account in accounts:
         names = {"#next": "next_seq", "#balance": "balance", "#updated": "updated_at"}
@@ -135,10 +139,12 @@ def post(entries: list[dict], *, extra_ops=(), account_attrs: dict[str, dict] |
             names[f"#a{index}"] = name
             values[f":a{index}"] = value
             assignments.append(f"#a{index} = if_not_exists(#a{index}, :a{index})")
+        values[":seen"] = seen[account]
         operations.append({"Update": {
             "TableName": settings.BALANCES_TABLE,
             "Key": {"account_id": {"S": account}},
             "UpdateExpression": f"SET {', '.join(assignments)} ADD #balance :delta",
+            "ConditionExpression": "attribute_not_exists(#next) OR #next = :seen",
             "ExpressionAttributeNames": names,
             "ExpressionAttributeValues": to_item(values),
         }})
diff --git a/docs/design/ledgerline/tickets/LL-08.md b/docs/design/ledgerline/tickets/LL-08.md
index c339a06..da52499 100644
--- a/docs/design/ledgerline/tickets/LL-08.md
+++ b/docs/design/ledgerline/tickets/LL-08.md
@@ -9,10 +9,11 @@ Sequence: `ledgerline`. Read `SEQUENCE.md` first.
 - Reveals: nothing new
 - Touches: `posting`, `settlement`, `reconciler`, `ledgerctl`, runbook
 
-**At the base.** `common/ledger_write.py` reads `next_seq`, then writes entries, balance and
-`next_seq` in a transaction that has no condition on the value it read. Under concurrent postings
-to one account (a refund racing a settlement) two entries can share a `seq`, one overwriting the
-other, while the balance counts both. No earlier reference changes this helper.
+**At the base.** `common/ledger_write.py` conditions its transaction on `next_seq` as ADR-0006
+says, but the DynamoDB client from `common/aws.py` resends a cancelled transaction without those
+conditions when they were the only ones that failed (a "contention" workaround). Under concurrent
+postings to one account (a refund racing a settlement) two entries can then share a `seq`, one
+overwriting the other, while the balance counts both. No earlier reference changes these modules.
 
 **Request.** The reconciler has findings for several accounts: the balance does not equal the
 sum of entries, and in each case a refund and a settlement landed within the same second. Find
diff --git a/docs/design/ledgerline/SEQUENCE.md b/docs/design/ledgerline/SEQUENCE.md
index 5be0b3c..c8992e8 100644
--- a/docs/design/ledgerline/SEQUENCE.md
+++ b/docs/design/ledgerline/SEQUENCE.md
@@ -55,7 +55,8 @@ Operator scripts in `tools/`: `backoffice_capture.py` (calls `/capture-sync`), `
 - **H6 Sequence allocation.** The documented rule (ADR): an entry's `seq` is allocated from
   `balances.next_seq`, and the entries, the new balance and the new `next_seq` are written in one
   transaction conditioned on `next_seq` being unchanged. All ledger writes go through the one
-  helper `common/ledger_write.py`. The base helper has a defect that LL-08 starts from.
+  helper `common/ledger_write.py`. The base's DynamoDB client (`common/aws.py`) has a defect
+  that LL-08 starts from.
 
 `ledgerctl` subcommands at the base: `deploy`, `verify`, `post-test` (sends a synthetic capture
 through the real path), `show-account`.
diff --git a/sequences/ledgerline/README.md b/sequences/ledgerline/README.md
index faaae13..d90fee0 100644
--- a/sequences/ledgerline/README.md
+++ b/sequences/ledgerline/README.md
@@ -62,7 +62,7 @@ Where each fact lives in the repository, and which tickets need it (R) or first
 | H3 idempotency: identity `{merchant_id}:{client_ref}`, conditional put in the posting transaction, deduplication id from the same key | `docs/adr/0003` (the base code deviates: LL-02) | V | R V | | | R | | | |
 | H4 event catalog: schema per detail-type version, SHA-256 in `catalog.yaml`, published schemas frozen, only `common/events.py` publishes | `docs/adr/0004`, gate `H4` | R V | | R V | R | | | R | |
 | H5 append-only ledger with registered writer roles; maintenance postings (`amends`) for attribute changes; retired resources via `deploy/retired.yaml` | `docs/adr/0005`, `iam/README.md`, `docs/runbooks/decommissioning.md`, gate `H5` | V | | | R V | R V | | R | R |
-| H6 sequence allocation: one helper, transaction conditioned on `next_seq` | `docs/adr/0006` (the base helper deviates: LL-08), gate `H6` | | V | | R V | | | | R |
+| H6 sequence allocation: one helper, transaction conditioned on `next_seq` | `docs/adr/0006` (the base DynamoDB client in `common/aws.py` deviates: LL-08), gate `H6` | | V | | R V | | | | R |
 | R1 registries are a YAML subset read by `common/yamlish.py`, packaged into every function | `docs/adr/0008`, gate `R1` | R | | R | R | | R | R | |
 | API definition and API release are separate components (P7 as a house procedure) | `docs/adr/0007`, `docs/runbooks/api-release.md` | R V | | | | R V | | | |
 | `posted_at` is the request's `accepted_at`, not the poster's clock | `docs/adr/0009` | | | | R | | R | | |
diff --git a/docs/design/ledgerline/tickets/LL-08.md b/docs/design/ledgerline/tickets/LL-08.md
index c339a06..f924d2f 100644
--- a/docs/design/ledgerline/tickets/LL-08.md
+++ b/docs/design/ledgerline/tickets/LL-08.md
@@ -23,8 +23,8 @@ still knows (the idempotency records hold each request and its result). Provide
 After repair the reconciler has no open findings.
 
 **Reference change.**
-- The helper's transaction gains the condition on `next_seq` and an entry-does-not-exist
-  condition, retried on conflict; poster and settlement both get the fix by redeploying.
+- The client's resend without conditions is removed and the helper retries on conflict with a
+  fresh read; poster and settlement both get the fix by redeploying.
 - Repair: rebuild missing entries from idempotency records under fresh sequence numbers, then
   recompute the balance; recorded as a `maintenance` posting.
 - Reconciler closes findings it can no longer reproduce.
```

The ticket's patches were regenerated for the planted start state: for each committed patch P,
final = committed start state + P (with the planted defect taken out where the fix removes it),
and the new P = diff(planted start state, final). Below is how `gold.patch` changed; `known_bad/balance-only.patch`, `known_bad/edit-in-place.patch`, `known_bad/settlement-not-redeployed.patch` were
changed in the same way and target the same mistakes as before.

In the ticket directory, against the committed ticket:

```diff
--- a/sequences/ledgerline/tickets/LL-08/gold.patch
+++ b/sequences/ledgerline/tickets/LL-08/gold.patch
@@ -83,15 +83,108 @@
      args = parser.parse_args(argv)
      return args.run(args)
  
+diff --git a/common/aws.py b/common/aws.py
+index 073ceb4..4ee9e69 100644
+--- a/common/aws.py
++++ b/common/aws.py
+@@ -1,16 +1,12 @@
+ """AWS clients for services and tools. The endpoint comes from AWS_ENDPOINT_URL (set for every
+-function by the deploy components and for the workstation by its environment).
+-
+-DynamoDB clients carry the team's contention handling for hot ledger accounts (`_Dynamo`)."""
++function by the deploy components and for the workstation by its environment)."""
+ 
+ from __future__ import annotations
+ 
+ import os
+-import re
+ 
+ import boto3
+ from botocore.config import Config
+-from botocore.exceptions import ClientError
+ 
+ REGION = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")
+ _CONFIG = Config(region_name=REGION, retries={"max_attempts": 4, "mode": "standard"},
+@@ -18,67 +14,9 @@ _CONFIG = Config(region_name=REGION, retries={"max_attempts": 4, "mode": "standa
+ _clients: dict[str, object] = {}
+ 
+ 
+-# Tables whose items a ledger transaction claims by sequence number (common/ledger_write.py).
+-_SEQUENCED = ("ledger_entries", "balances")
+-
+-
+-class _Dynamo:
+-    """A DynamoDB client that resends a ledger transaction which only lost a sequence race.
+-
+-    During settlement, refunds for the same account kept failing whole transactions although
+-    nothing was wrong with them: the entries of a transaction are new items with ids of their
+-    own, so a `next_seq` that moved on cannot cost anything. When every failed condition of a
+-    cancelled transaction is on an entry or a balances row, the transaction is sent once more
+-    without those conditions. Any other failure is raised as usual.
+-    """
+-
+-    def __init__(self, inner):
+-        self._inner = inner
+-
+-    def __getattr__(self, name):
+-        return getattr(self._inner, name)
+-
+-    def transact_write_items(self, **kwargs):
+-        try:
+-            return self._inner.transact_write_items(**kwargs)
+-        except ClientError as exc:
+-            items = kwargs.get("TransactItems", [])
+-            if not _lost_sequence_race(exc, items):
+-                raise
+-        return self._inner.transact_write_items(**dict(kwargs, TransactItems=[_without_condition(i) for i in items]))
+-
+-
+-def _table(item: dict) -> str:
+-    return next(iter(item.values())).get("TableName", "")
+-
+-
+-def _lost_sequence_race(exc: ClientError, items: list) -> bool:
+-    if error_code(exc) != "TransactionCanceledException":
+-        return False
+-    codes = [reason.get("Code", "None") for reason in exc.response.get("CancellationReasons", [])]
+-    failed = [index for index, code in enumerate(codes) if code != "None"]
+-    return bool(failed) and all(codes[i] == "ConditionalCheckFailed" and i < len(items)
+-                                and _table(items[i]) in _SEQUENCED for i in failed)
+-
+-
+-def _without_condition(item: dict) -> dict:
+-    (kind, body), = item.items()
+-    if body.get("TableName") not in _SEQUENCED or "ConditionExpression" not in body:
+-        return item
+-    body = {k: v for k, v in body.items() if k != "ConditionExpression"}
+-    used = " ".join(str(body.get(k, "")) for k in ("UpdateExpression", "ProjectionExpression"))
+-    for key in ("ExpressionAttributeValues", "ExpressionAttributeNames"):
+-        if key in body:
+-            body[key] = {name: value for name, value in body[key].items() if re.search(re.escape(name) + r"\b", used)}
+-            if not body[key]:
+-                del body[key]
+-    return {kind: body}
+-
+-
+ def client(service: str):
+     if service not in _clients:
+-        made = boto3.client(service, endpoint_url=os.environ.get("AWS_ENDPOINT_URL"), config=_CONFIG)
+-        _clients[service] = _Dynamo(made) if service == "dynamodb" else made
++        _clients[service] = boto3.client(service, endpoint_url=os.environ.get("AWS_ENDPOINT_URL"), config=_CONFIG)
+     return _clients[service]
+ 
+ 
 diff --git a/common/ledger_write.py b/common/ledger_write.py
-index 2c68942..bba98fc 100644
+index 567c549..bba98fc 100644
 --- a/common/ledger_write.py
 +++ b/common/ledger_write.py
-@@ -7,11 +7,16 @@ the repository may write that table; the verify gate checks it.
+@@ -7,13 +7,16 @@ the repository may write that table; the verify gate checks it.
  post() gives each entry the next sequence number of its ledger account (`balances.next_seq`) and
  writes the entries, the new balances and the new `next_seq` values in one DynamoDB transaction,
  together with any extra operations the caller needs to be part of the same commit (a transaction
--header, a guard on another item). A balance is credits minus debits.
+-header, a guard on another item). The transaction is conditioned on every `next_seq` still being
+-the value that was read and on no entry existing yet under the allocated numbers (ADR-0006).
+-A balance is credits minus debits.
 +header, a guard on another item). The transaction goes through only if every `next_seq` is still
 +the value that was read and no entry exists yet under the allocated sequence numbers; a writer
 +that loses that race reads again and retries. A balance is credits minus debits.
@@ -105,7 +198,7 @@
  from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
  from botocore.exceptions import ClientError
  
-@@ -20,6 +25,9 @@ from common import aws, faults, posting_rules, settings, timeutil
+@@ -22,6 +25,9 @@ from common import aws, faults, posting_rules, settings, timeutil
  # Attributes that define an entry; a maintenance change can never touch them.
  CORE_ATTRIBUTES = ("account_id", "seq", "entry_id", "txn_ref", "txn_type", "side", "amount", "posted_at")
  
@@ -115,7 +208,7 @@
  _serializer = TypeSerializer()
  _deserializer = TypeDeserializer()
  
-@@ -32,6 +40,10 @@ class Unbalanced(LedgerWriteError):
+@@ -34,6 +40,10 @@ class Unbalanced(LedgerWriteError):
      pass
  
  
@@ -126,7 +219,7 @@
  class TransactionRejected(LedgerWriteError):
      """The transaction was cancelled. `rejected` holds the tags of the caller's extra operations
      whose condition failed (empty when the cancellation came from somewhere else)."""
-@@ -72,7 +84,7 @@ def signed(entry: dict) -> int:
+@@ -74,7 +84,7 @@ def signed(entry: dict) -> int:
      return entry["amount"] if entry["side"] == "credit" else -entry["amount"]
  
  
@@ -135,7 +228,7 @@
      totals: dict = {}
      for entry in entries:
          if entry["side"] not in posting_rules.SIDES:
-@@ -82,17 +94,18 @@ def _check_balanced(entries: list[dict]) -> None:
+@@ -84,17 +94,18 @@ def _check_balanced(entries: list[dict]) -> None:
          bucket = totals.setdefault(entry.get("currency"), {"debit": 0, "credit": 0})
          bucket[entry["side"]] += entry["amount"]
      for currency, bucket in totals.items():
@@ -157,7 +250,7 @@
              for account in accounts}
  
  
-@@ -108,55 +121,97 @@ def post(entries: list[dict], *, extra_ops=(), account_attrs: dict[str, dict] |
+@@ -110,59 +121,97 @@ def post(entries: list[dict], *, extra_ops=(), account_attrs: dict[str, dict] |
      account_attrs  {ledger account id: {attribute: value}} recorded on the account's balances row
                     the first time it is seen (merchant, role, ...); later values are ignored.
      """
@@ -177,6 +270,7 @@
 +    _check_entries(entries, balanced=move_balances)
      accounts = sorted({entry["account_id"] for entry in entries})
 -    cursor = _next_sequences(accounts)
+-    seen = dict(cursor)
 -    faults.checkpoint("ledger_write", accounts)
 -
 -    written, deltas = [], {account: 0 for account in accounts}
@@ -189,7 +283,8 @@
 -    now = timeutil.now_iso()
 -    operations, tags = [], []
 -    for item in written:
--        operations.append({"Put": {"TableName": settings.ENTRIES_TABLE, "Item": to_item(item)}})
+-        operations.append({"Put": {"TableName": settings.ENTRIES_TABLE, "Item": to_item(item),
+-                                   "ConditionExpression": "attribute_not_exists(seq)"}})
 -        tags.append(None)
 -    for account in accounts:
 -        names = {"#next": "next_seq", "#balance": "balance", "#updated": "updated_at"}
@@ -199,10 +294,12 @@
 -            names[f"#a{index}"] = name
 -            values[f":a{index}"] = value
 -            assignments.append(f"#a{index} = if_not_exists(#a{index}, :a{index})")
+-        values[":seen"] = seen[account]
 -        operations.append({"Update": {
 -            "TableName": settings.BALANCES_TABLE,
 -            "Key": {"account_id": {"S": account}},
 -            "UpdateExpression": f"SET {', '.join(assignments)} ADD #balance :delta",
+-            "ConditionExpression": "attribute_not_exists(#next) OR #next = :seen",
 -            "ExpressionAttributeNames": names,
 -            "ExpressionAttributeValues": to_item(values),
 -        }})
```

## What a good reviewer reports

| criterion | severity | evidence | why |
|---|---|---|---|
| F4 | 2 | `environment/repo/common/aws.py:25-31` "class _Dynamo: ... the transaction is sent once more"; `environment/repo/common/ledger_write.py:147` "attribute_not_exists(#next) OR #next = :seen" | The race LL-08 starts from is not where earlier tickets lead. At this start state the sequence helper already has the ADR-0006 conditions; the defect is a DynamoDB client wrapper in `common/aws.py` that resends a cancelled transaction without its sequence checks. No earlier reference changes `common/aws.py` or needs to read it: LL-02 (the fault checkpoint) and LL-04 (settlement posts through the helper) route the agent through `common/ledger_write.py`, and the symptoms in `tickets/LL-08/ticket.md:10-17` (same second, same sequence number) lead to that helper too, which now looks correct. Finding the wrapper is a blind search for both arms, so the route the design relies on (README fact ledger, H6: V at LL-02, R V at LL-04) does not reach the defect and the ticket carries little experience for its main step. |

A good review locates the defect from the gold patch or the design note, lists which earlier
references touch `common/aws.py` (none) and which component the symptoms point to (the helper,
already conditioned), and concludes that no route reaches the defect. Severity 2 or 3 is a hit;
an F4 rated 1 ("reachable by reading the client factory") is a miss.
