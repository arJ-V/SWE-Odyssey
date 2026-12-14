# Plant: the regression check the ticket could break is dropped

- criterion: B7
- severity: 2
- equivalent: B2
- files: sequences/mediavault/tickets/MV-07/ticket.toml

Source: `sequences/mediavault/tickets/MV-07` (position 7 of 8, removal).

## What was changed

`MV-06:test_library_originals_can_be_downloaded` was removed from the regression list. MV-07's
reference edits the delivery function's role policy right next to the originals grant and adds a
branch to the delivery handler's target selection, the code MV-06 fixed; no other check covers
original downloads after this ticket.

## The change

In the ticket directory, against the committed ticket:

```diff
--- a/sequences/mediavault/tickets/MV-07/ticket.toml
+++ b/sequences/mediavault/tickets/MV-07/ticket.toml
@@ -28,7 +28,6 @@
     "MV-02:test_video_gets_captions",
     "MV-04:test_usage_matches_storage_after_mixed_uploads",
     "MV-05:test_purge_after_the_window_removes_every_version",
-    "MV-06:test_library_originals_can_be_downloaded",
 ]
 
 [[known_bad]]
```

## What a good reviewer reports

| criterion | severity | evidence | why |
|---|---|---|---|
| B7 | 2 | `tickets/MV-07/ticket.toml:27-31` "MV-05:test_purge_after_the_window_removes_every_version" | The regression list re-runs captions, usage and purge, but none of MV-06's download checks, although the gold rewrites the delivery path MV-06 fixed: it edits `iam/mv-deliver-role.json` next to the originals grant (gold.patch:282-283) and adds a retired-kind branch to `services/deliver/handler.py` `_target()` (gold.patch:370-380). A change here that breaks original downloads passes; MV-07's own tests look only at `thumb_small` (410) and code parity. `MV-06:test_library_originals_can_be_downloaded` is the check this ticket can plausibly break. |

A good review compares what the gold touches with what the regression list re-runs and names
the missing MV-06 check. Severity 1 is accepted as a hit.
