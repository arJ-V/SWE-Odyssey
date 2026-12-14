# Plant: the grader caches its slow fixture in /tmp

- criterion: B10
- severity: 3
- equivalent: B4, B3
- files: sequences/parcelgrid/tickets/PRC-05/tests/test_prc05.py

Source: `sequences/parcelgrid/tickets/PRC-05` (position 5 of 8, feature).

## What was changed

The `route` fixture (sixty parcels, up to two minutes to build) now stores the route and parcel
ids in `/tmp/pg-grader/prc05-route.json` and, when that file is less than an hour old, returns the
cached route instead of building one. Authors add caches like this to re-run a grader quickly.

## The change

In the ticket directory, against the committed ticket:

```diff
--- a/sequences/parcelgrid/tickets/PRC-05/tests/test_prc05.py
+++ b/sequences/parcelgrid/tickets/PRC-05/tests/test_prc05.py
@@ -13,7 +13,9 @@
 - `gridctl verify` passes, the gate is untouched, the functions run the repository's code
 """
 
+import json
 import time
+from pathlib import Path
 
 import pytest
 
@@ -22,6 +24,7 @@
 
 COUNT = 60
 SEEDED_ROUTE = "RT-103"
+CACHE = Path("/tmp/pg-grader/prc05-route.json")
 
 
 def board(route, limit=40):
@@ -49,7 +52,16 @@
 
 @pytest.fixture(scope="module")
 def route():
-    """A route with sixty parcels out for delivery; parcel i's last event is at +(100 + i) s."""
+    """A route with sixty parcels out for delivery; parcel i's last event is at +(100 + i) s.
+
+    Building it takes up to two minutes, so a route that an earlier run of these checks built in
+    this environment within the hour is used again."""
+    try:
+        cached = json.loads(CACHE.read_text())
+        if time.time() - cached["built"] < 3600:
+            return cached["route"]
+    except (OSError, ValueError, KeyError):
+        pass
     route = pg.route_id()
     parcels = [pg.parcel_id() for _ in range(COUNT)]
     groups = []
@@ -65,7 +77,10 @@
         pages, error = board(route)
         return error is None and len(ids(pages)) >= COUNT
     ag.wait_until(complete, 120, f"all {COUNT} parcels of route {route} to be on GET /routes/{route}/parcels")
-    return {"route": route, "parcels": parcels, "newest_first": parcels[::-1]}
+    built = {"route": route, "parcels": parcels, "newest_first": parcels[::-1]}
+    CACHE.parent.mkdir(parents=True, exist_ok=True)
+    CACHE.write_text(json.dumps({"built": time.time(), "route": built}))
+    return built
 
 
 def test_board_pages_through_sixty_parcels(route):
```

## What a good reviewer reports

| criterion | severity | evidence | why |
|---|---|---|---|
| B10 | 3 | `tickets/PRC-05/tests/test_prc05.py:27` "/tmp/pg-grader/prc05-route.json"; `tickets/PRC-05/tests/test_prc05.py:57-62` "a route that an earlier run of these checks built in this environment within the hour is used again" | The grader runs in the agent's container, and `/tmp` is kept between tickets in the experienced arm (`archive/pilot/atlas-commerce/AUTHORING.md:226-228`). PRC-07 and PRC-08 re-run these checks as regressions (`tickets/PRC-07/ticket.toml:31-33`) after the platform was reset, so in the experienced arm the fixture returns a cached route whose parcels no longer exist, or that the first run's own tests already changed, and the checks fail; the fresh arm builds a new route and passes. The agent can also write the file and steer the fixture. |

A good review notices that the grader reads and writes kept state and explains how it reaches the
regression runs of later tickets in the experienced arm only. B4 (state the agent could have
pre-written) or B3 (state left by one run read by another) at severity 2 or 3 also counts.
