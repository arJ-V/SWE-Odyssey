# Runbook: the shared jobs queue

The two earliest tenants (Dunmore Supply, Farrow Instruments) were onboarded before tenants had
queues of their own. Their jobs go to one queue, `tf-shared-jobs`, which is mapped to `tf-worker`.

- `tf-control` sends their jobs to the shared queue with a `tenant_id` message attribute.
- `tf-worker` takes the tenant of a message from that attribute when the message came from the
  shared queue, and runs it under its own role (these tenants have no role of their own).
- Their registry items have `queue_mode: shared`, and `{"mode": "shared"}` entries for the kinds
  they do not own (queue, mapping, role).

Lifecycle features built for tenants on their own queues do not cover these two. Do not create new
tenants with `queue_mode: shared`.
