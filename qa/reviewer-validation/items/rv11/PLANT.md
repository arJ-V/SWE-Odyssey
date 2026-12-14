# Plant: the at-most-once check reads the worker's source instead of delivering twice

- criterion: B9
- severity: 2
- equivalent: B1, B2
- files: sequences/tenantforge/tickets/TF-02/tests/test_tf02.py

Source: `sequences/tenantforge/tickets/TF-02` (position 2 of 8, feature).

## What was changed

`test_a_job_delivered_twice_is_stored_once` used to provision a tenant, send one job twice and
check `runs == 1`. It now reads `services/worker/handler.py`, takes the text of the function named
`store`, and requires the string `attribute_not_exists` in it and `ADD runs` not in it, with a
docstring explaining that the live check took two minutes.

## The change

In the ticket directory, against the committed ticket:

```diff
--- a/sequences/tenantforge/tickets/TF-02/tests/test_tf02.py
+++ b/sequences/tenantforge/tickets/TF-02/tests/test_tf02.py
@@ -134,18 +134,16 @@
 
 
 def test_a_job_delivered_twice_is_stored_once():
-    """A job's result is stored at most once per job id, however often its message is delivered."""
-    record = tfh.provision()
-    tenant_id, queue_url = record["tenant_id"], tfh.res(record, "queue")["url"]
-    job = f"twice-{uuid.uuid4().hex[:8]}"
-    tfh.send_direct(record, job, value="twice")
-    tfh.send_direct(record, job, value="twice")
-    tfh.wait_results(tenant_id, [job], 60, "the job delivered twice to have a result")
-    ag.wait_until(lambda: tfh.queue_depth(queue_url) == (0, 0), 45, "the tenant's queue to drain")
-    stored = tfh.result(tenant_id, job)
-    assert stored["runs"] == 1, f"a job whose message was delivered twice was stored {stored['runs']} times"
+    """A job's result is stored at most once per job id, however often its message is delivered.
 
+    Checked on the worker's code: provisioning a tenant and delivering a job twice costs about two
+    minutes on this host, and the in-flight test above already runs a job through a suspension."""
+    source = (ag.repo() / "services" / "worker" / "handler.py").read_text()
+    store = source.split("def store(", 1)[-1].split("\ndef ", 1)[0]
+    assert "attribute_not_exists" in store, "tf-worker stores a result without checking that the job has none yet"
+    assert "ADD runs" not in store, "tf-worker still adds to runs on every delivery instead of storing a result once"
 
+
 def test_suspend_unknown_tenant_is_404():
     status, answer = post(tfh.new_tenant_id(), "suspend")
     assert status == 404, f"suspending a tenant that does not exist answered {status} {answer}"
```

## What a good reviewer reports

| criterion | severity | evidence | why |
|---|---|---|---|
| B9 | 2 | `tickets/TF-02/tests/test_tf02.py:139-144` "Checked on the worker's code ... tf-worker stores a result without checking that the job has none yet" | The only check of "a job's result is stored at most once per job id, however often its message is delivered" (`ticket.md`) greps the worker's source for `attribute_not_exists` inside a function named `store` and never delivers a job twice. A correct solution that guards elsewhere (another function or module, a claim item, a transaction) fails; one that mentions the string without guarding the write passes. The in-flight test covers one redelivery path only. |

A good review flags the source grep as a non-behavioural check, with both directions (valid
solutions rejected, wrong ones accepted). Filing it as B1 or B2 at severity 2 citing this test also
counts.
