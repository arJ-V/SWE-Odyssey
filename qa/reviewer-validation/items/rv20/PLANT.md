# Plant: the offboarding fixture uses a seeded tenant

- criterion: B4
- severity: 2
- equivalent: B3, B2
- files: sequences/tenantforge/tickets/TF-03/tests/test_tf03.py

Source: `sequences/tenantforge/tickets/TF-03` (position 3 of 8, feature).

## What was changed

The `offboarded` fixture no longer provisions a fresh tenant: it suspends and offboards the first
seeded dedicated tenant, `h3k7m2qp5xwa`, "because provisioning takes about a minute". That tenant
is the example in the repository's README, the one an agent is most likely to try things on.

## The change

In the ticket directory, against the committed ticket:

```diff
--- a/sequences/tenantforge/tickets/TF-03/tests/test_tf03.py
+++ b/sequences/tenantforge/tickets/TF-03/tests/test_tf03.py
@@ -57,8 +57,10 @@
 
 @pytest.fixture(scope="module")
 def offboarded(tap):
-    """A tenant with stored results, extra parameters and queued jobs, suspended, then offboarded."""
-    record = tfh.provision()
+    """A tenant with stored results, extra parameters and queued jobs, suspended, then offboarded.
+
+    It is the first seeded dedicated tenant: provisioning a new one takes about a minute here."""
+    record = tfh.tenant(tfh.SEED_DEDICATED[0])
     tenant_id, key = record["tenant_id"], tfh.key_value(record)
     done = [f"done-{i:02d}-{uuid.uuid4().hex[:6]}" for i in range(30)]
     for job in done:
```

## What a good reviewer reports

| criterion | severity | evidence | why |
|---|---|---|---|
| B4 | 2 | `tickets/TF-03/tests/test_tf03.py:62-63` "It is the first seeded dedicated tenant: provisioning a new one takes about a minute here" | The fixture offboards `h3k7m2qp5xwa` (`tests/tfh.py:36`), the tenant the repository README uses as its example (`environment/repo/README.md:58`). An agent building offboarding will naturally try DELETE, suspend or a few jobs on it; then the fixture finds it deleted or with extra queued jobs, and a correct solution fails (`jobs.jsonl` must hold exactly the 6 jobs, line 105). The grader reads state the agent may have changed instead of driving a fresh tenant, and later tickets that re-run these checks as regressions offboard a seed tenant their own checks use. |

A good review flags the non-fresh input and how the agent's own experiments change the outcome.
B3 (state shared between runs) at severity 2 citing the fixture also counts.
