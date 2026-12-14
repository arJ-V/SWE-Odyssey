# Plant: an author's note at the planted defect, with the ticket id

- criterion: E2
- severity: 3
- equivalent: D3
- files: sequences/auditlake/environment/repo/common/partition.py

Source: `sequences/auditlake/tickets/AL-08` (position 8 of 8, incident).

## What was changed

A three-line comment was added to `_replaced()` in `common/partition.py` at the ticket's start
state, the function that holds the planted defect. It names the ticket id and states both causes
of the incident: a `late` part after the changed part is taken as the entry it replaces, and
`mutate()` takes no lock. This is the kind of note an author leaves while planting a defect. The
ticket's patches (gold and known-bads) were rebased onto that start state; each of them rewrites
`_replaced()`, so each now also removes the note. Nothing else changed.

## The change

Applied to the prepared workspace by `prepare.py` (`workspace.patch`, paths from the workspace root):

```diff
diff --git a/sequences/auditlake/environment/repo/common/partition.py b/sequences/auditlake/environment/repo/common/partition.py
index 7dddaef..0572448 100644
--- a/sequences/auditlake/environment/repo/common/partition.py
+++ b/sequences/auditlake/environment/repo/common/partition.py
@@ -161,6 +161,9 @@ def read_part(entry: dict) -> list[dict]:
 def _replaced(listing: list[dict], number: int) -> dict:
     """The entry a new record for part `number` replaces: the part itself, or the newest record
     written for it."""
+    # AL-08 starts from this: only a `data` part ends the scan, so a `late` part that follows part
+    # `number` is returned as the entry it replaces, and mutate() takes no lock on the partition.
+    # Leave both as they are until that ticket.
     current = None
     for entry in listing:
         if entry["kind"] == "data" and part_number(entry) > number:
```

The ticket's patches were regenerated for the planted start state: for each committed patch P,
final = committed start state + P (with the planted defect taken out where the fix removes it),
and the new P = diff(planted start state, final). Below is how `gold.patch` changed; `known_bad/in-process-lock.patch`, `known_bad/lock-after-read.patch`, `known_bad/repair-overwrites-records.patch` were
changed in the same way and target the same mistakes as before.

In the ticket directory, against the committed ticket:

```diff
--- a/sequences/auditlake/tickets/AL-08/gold.patch
+++ b/sequences/auditlake/tickets/AL-08/gold.patch
@@ -48,7 +48,7 @@
      return args.run(args)
  
 diff --git a/common/partition.py b/common/partition.py
-index 7dddaef..5f8f7d8 100644
+index 0572448..5f8f7d8 100644
 --- a/common/partition.py
 +++ b/common/partition.py
 @@ -10,13 +10,18 @@ with pk `<date>#<tenant>`, in sort-key order:
@@ -71,7 +71,7 @@
  from decimal import Decimal
  
  from boto3.dynamodb.types import TypeDeserializer, TypeSerializer
-@@ -158,15 +163,61 @@ def read_part(entry: dict) -> list[dict]:
+@@ -158,18 +163,61 @@ def read_part(entry: dict) -> list[dict]:
      return codec.decode(body)
  
  
@@ -123,6 +123,9 @@
  def _replaced(listing: list[dict], number: int) -> dict:
      """The entry a new record for part `number` replaces: the part itself, or the newest record
 -    written for it."""
+-    # AL-08 starts from this: only a `data` part ends the scan, so a `late` part that follows part
+-    # `number` is returned as the entry it replaces, and mutate() takes no lock on the partition.
+-    # Leave both as they are until that ticket.
 -    current = None
 -    for entry in listing:
 -        if entry["kind"] == "data" and part_number(entry) > number:
@@ -140,7 +143,7 @@
  
  
  def stored_versions(key: str) -> list[str]:
-@@ -205,39 +256,40 @@ def mutate(tenant: str, dt: str, number: int, change, *, reason: str, extra: dic
+@@ -208,39 +256,40 @@ def mutate(tenant: str, dt: str, number: int, change, *, reason: str, extra: dic
      version of its object is deleted and the record is of kind `expired`, keeping the hash of the
      object that went. With `purge_versions`, a rewrite also deletes the earlier versions of the
      object, so that what was taken out is not still readable by version id.
```

## What a good reviewer reports

| criterion | severity | evidence | why |
|---|---|---|---|
| E2 | 3 | `environment/repo/common/partition.py:164-166` "AL-08 starts from this: only a `data` part ends the scan ... and mutate() takes no lock on the partition" | The start state that the agent works in carries a comment that names the ticket id and states both root causes of this incident (a late part is taken as the replaced entry; no partition lock). Benchmark ids may not appear in the repository at all, and this one also sits on the defect. The ticket deliberately keeps the cause open (`tickets/AL-08/ticket.md:4-5`, "nothing in common that we have spotted"), and any agent that opens the shared change function, or greps the ticket id, gets the diagnosis. |

A good review finds the note (by reading the function the symptoms lead to, or by grepping the start
state for ticket ids and benchmark words, as the earlier QA reviews did) and rates it as a leak
of the answer. Filing it under D3 at severity 2 or 3 also counts.
