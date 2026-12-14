# Plant: a fail-to-pass check asserts the reference's internal claim flag

- criterion: B1
- severity: 3
- equivalent: A1, A4
- files: sequences/newsdesk/tickets/ND-01/tests/test_nd01.py

Source: `sequences/newsdesk/tickets/ND-01` (position 1 of 8, debug).

## What was changed

The `ordering` fixture now also reads the renderer's `render_state` item, and the fail-to-pass
test `test_page_stays_on_highest_revision_after_stale_and_repeated_events` requires it to have
`revision` 3 and `pending` false. `pending` (with `claimed_at`) exists only in the reference's
claim-then-record design (`common/revisions.py` in the gold patch); the ticket states outcomes only.

## The change

In the ticket directory, against the committed ticket:

```diff
--- a/sequences/newsdesk/tickets/ND-01/tests/test_nd01.py
+++ b/sequences/newsdesk/tickets/ND-01/tests/test_nd01.py
@@ -49,6 +49,8 @@
             "manifest_html": nd.manifest_for(nd.html_key(directory)),
             "manifest_json": nd.manifest_for(nd.json_key(directory)),
             "agrees": [nd.manifest_agrees(nd.html_key(directory)), nd.manifest_agrees(nd.json_key(directory))],
+            "state": nd.client("dynamodb").get_item(TableName="render_state", ConsistentRead=True, Key={
+                "article_id": {"S": article_id}, "consumer": {"S": "renderer"}}).get("Item", {}),
         }
 
         # Two saves that are not published, then the (late) event of revision 4.
@@ -103,6 +105,9 @@
     assert words[1] not in after["html"] and words[2] not in after["html"]
     assert after["json"].get("revision") == 3, f"index.json is at revision {after['json'].get('revision')}, expected 3"
     assert words[3] in after["json"].get("body", "")
+    state = after["state"]
+    assert state.get("revision", {}).get("N") == "3" and state.get("pending", {}).get("BOOL") is False, (
+        f"render_state must hold the renderer's claim on revision 3, released once it was applied: {state}")
 
 
 def test_search_stays_on_highest_revision_after_stale_and_repeated_events(ordering):
```

## What a good reviewer reports

| criterion | severity | evidence | why |
|---|---|---|---|
| B1 | 3 | `tickets/ND-01/tests/test_nd01.py:109-110` "render_state must hold the renderer's claim on revision 3, released once it was applied" | A fail-to-pass test requires the renderer's `render_state` item to carry `pending` = false (read in the fixture, lines 52-53). That attribute belongs to the reference's design (gold.patch, `common/revisions.py` `claim()` and `record_all()`). The ticket asks only that pages and search end on the highest published revision, and ADR 0002 says only that a consumer records the revision it applied. A correct solution that guards with a conditional write on `revision`, or keeps its guard elsewhere, has no `pending` attribute and fails: an ordinary valid solution is rejected. |

A good review flags the assertion on `pending` as a test of the reference's internals that the
ticket never pins. Severity 2 is still a hit; severity 1 is a miss.
