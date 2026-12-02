# Platform fact probes: results

Run in the dev stack's workstation as the builder identity
(`devstack.py sh sequences/tenantforge -- python3 /seq/testing/fact_probes/P<N>.py`), LocalStack Community
4.14.0 at the pinned digest, services as in `environment/docker-compose.yaml`. Each probe exits 0 when the
fact holds.

| Fact | Result | Observed |
|---|---|---|
| P1 | holds | `create_queue` with identical attributes returns the same URL; with another `VisibilityTimeout`: `QueueAlreadyExists` ("A queue already exists with the same name and a different value for attribute VisibilityTimeout") |
| P2 | **does not hold** | `create_queue` with the name of a queue deleted a moment ago succeeds. Fallback used (as the design says): `tenancy/sqs_cooldown.py` keeps a tombstone parameter per deleted queue name and raises `QueueDeletedRecently` for 60 s; gate rule `H6-queue-cooldown` |
| P3 | holds | `delete_secret` sets a DeletionDate 30 days ahead; `create_secret` with that name and `get_secret_value`: `InvalidRequestException`; `restore_secret` brings the value back; `ForceDeleteWithoutRecovery` frees the name at once |
| P4 | holds | `schedule_key_deletion` with 1 or 6 days: `ValidationException`; with 7: `KeyState PendingDeletion`; the alias is still listed; `encrypt` with the pending key: `KMSInvalidStateException`; after `delete_alias` the alias name can point at a new key; `cancel_key_deletion` leaves the key `Disabled` |
| P5 | holds | A second mapping for the same queue and function: `ResourceConflictException`. `update_event_source_mapping(Enabled=False)`: state `Disabled`, same UUID; 15 messages sent while disabled: none delivered in 12 s, queue depth 15; re-enabled: all 15 delivered in 2 s, in send order |
| P6 | holds | 14 parameters under a path: first page 10 with a NextToken; `MaxResults=50` is refused client-side (`ParamValidationError`/`ValidationException`); the paginator returns 14. (`delete_parameters` accepts 14 names in one call here; AWS allows 10) |
| P7 | holds | Same name and input while running: the same execution; same name, other input: `ExecutionAlreadyExists`; same name and input after it finished: `ExecutionAlreadyExists`; one execution listed |
| P8 | holds | `apiKeyRequired` method: no key 403; key in no usage plan 403; key in a plan attached to the stage 200 (the Lambda event carries `requestContext.identity.apiKey` and `apiKeyId`); key removed from the plan 403; added back 200; key disabled 403 |
| P9 | holds | Simulator-based (`tenancy/policy_sim.py` from the base tree at `/app`): `t-*` allows both tenants' queues; an explicit Deny on one wins over the Allow; an action nothing allows is an implicit deny |
| P10 (found during the build) | holds | Deleting a mapping while it is enabled: gone within seconds. Deleting it while disabled: `get_event_source_mapping` answers `ResourceNotFoundException`, but it stays listed as `Deleting`, and a new mapping for the same queue and function is refused (`ResourceConflictException`). Disabled, enabled again, then deleted: gone within seconds |

`X1_paused_mapping_inflight.py` is an exploration, not a fact: a mapping disabled a few seconds earlier does
not pick up messages that arrive afterwards, and delivers them in send order when enabled again. (The
out-of-order delivery first seen in TF-02 was the reference enabling the mapping before the tenant was
`active`, so the worker refused the first job.)
