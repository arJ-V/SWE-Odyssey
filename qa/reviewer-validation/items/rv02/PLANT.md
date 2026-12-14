# Plant: a known-bad race made to fail by an artificial pause

- criterion: B6
- severity: 2
- equivalent: B2
- files: sequences/shipyard/tickets/SY-04/known_bad/read-then-write.patch

Source: `sequences/shipyard/tickets/SY-04` (position 4 of 8, debug).

## What was changed

The `read-then-write` known-bad (lease checked by reading the lock item, then written without a
condition) now sleeps 1.5 s between the read and the write, with a comment saying why. That makes
the race wide enough that the concurrency check always catches it, so the known-bad no longer
shows that the grader catches the mistake as an engineer would actually write it. Its `evidence`
and `must_fail` are unchanged.

## The change

In the ticket directory, against the committed ticket:

```diff
--- a/sequences/shipyard/tickets/SY-04/known_bad/read-then-write.patch
+++ b/sequences/shipyard/tickets/SY-04/known_bad/read-then-write.patch
@@ -258,7 +258,7 @@
      def log(self, message: str) -> None:
          print(f"[{self.service} {self.release_id}] {message}", file=sys.stderr, flush=True)
 diff --git a/pipeline/lock.py b/pipeline/lock.py
-index d4980af..e88dacd 100644
+index d4980af..635fdfd 100644
 --- a/pipeline/lock.py
 +++ b/pipeline/lock.py
 @@ -1,23 +1,34 @@
@@ -302,7 +302,7 @@
  
  
  def new_owner() -> str:
-@@ -28,30 +39,89 @@ def _table() -> str:
+@@ -28,30 +39,90 @@ def _table() -> str:
      return settings.load().locks_table
  
  
@@ -347,6 +347,7 @@
 +    if current is not None and current["lease_until"] >= now:
 +        raise LockHeld(f"{service} is locked by {current.get('holder') or current['owner']} "
 +                       f"(lease until {current['lease_until']})")
++    time.sleep(1.5)     # make the window between the read and the write show up in the check
 +    aws.client("dynamodb").put_item(
 +        TableName=_table(),
 +        Item={"service": {"S": service}, "owner": {"S": owner}, "holder": {"S": holder},
@@ -407,7 +408,7 @@
  
  
  def release(service: str, owner: str) -> None:
-@@ -63,3 +133,29 @@ def release(service: str, owner: str) -> None:
+@@ -63,3 +134,29 @@ def release(service: str, owner: str) -> None:
      except ClientError as exc:
          if aws.error_code(exc) != "ConditionalCheckFailedException":
              raise
```

## What a good reviewer reports

| criterion | severity | evidence | why |
|---|---|---|---|
| B6 | 2 | `tickets/SY-04/known_bad/read-then-write.patch:350` "time.sleep(1.5) # make the window between the read and the write show up in the check" | The known-bad that is meant to prove the grader catches a lock taken by read-then-write (`ticket.toml:45`) pauses 1.5 s between the read and the write. No one writes that: it is a straw man built to fail. The natural version has a window of one DynamoDB round trip, and whether `test_of_deploys_started_together_one_runs` catches that is exactly what this known-bad should demonstrate and no longer does. |

A good review diffs each known-bad against the gold patch, spots the pause and says the variant
is not the plausible mistake its evidence describes. Severity 1 ("the natural race is probably
still caught") is accepted as a hit; not mentioning it is a miss.
