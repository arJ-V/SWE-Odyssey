# Runbook: retention and expiry

A delivered parcel's state is kept for the retention period (`retention_sec` in
`config/params.yaml`) and then expires. The history stays. Which statuses are subject to
retention is marked in `model/status_graph.yaml` (`retained`). The tracking API answers 404 for
a parcel whose state has expired.

pg-enricher sets `expires_at` (epoch seconds) on the state item when the parcel reaches a
retained status. `expires_at` is the table's TTL attribute.

## Who deletes expired items

In AWS, DynamoDB deletes them: some time after `expires_at` has passed, the item disappears and
the table stream carries a `REMOVE` record whose `userIdentity` is the DynamoDB service
(`{"type": "Service", "principalId": "dynamodb.amazonaws.com"}`).

This environment's DynamoDB does not sweep expired items by itself. **pg-janitor** does the
sweep here:

```sh
tools/expire.py                 # sweep now
tools/expire.py --now <epoch>   # sweep as if it were that moment
```

The janitor marks an item before deleting it (`expired_by = ttl-janitor`), so the `REMOVE`
record's old image shows that the removal was an expiry, the way `userIdentity` does in AWS.
Anything that reads the table stream should treat the two the same.

Nothing else deletes state items.
