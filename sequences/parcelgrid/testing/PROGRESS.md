# parcelgrid build progress (running notes)

## Status
- Phase 1 (platform facts): probes P1..P8 + X1, X2 written and run. P1 P2 P4 P5 P6 P7 hold.
  P3 does NOT hold (no TTL sweeper; REMOVE has no userIdentity) -> fallback: pg-janitor tags (`expired_by`) then deletes.
  P8 does NOT hold (LocalStack accepts DelaySeconds=3600) -> house rule in gate (H6 timers) + ADR.
- Phase 2 (base repo): IN PROGRESS.
- Phase 3 (tickets): not started (PRC-01 is a stub so devstack loads).

## Decisions (also go to README)
- Graders drive events by invoking pg-enricher directly (verifier key) with Kinesis-shaped batches; one
  e2e stream test per ticket; poison tests use shard 1 via ExplicitHashKey, everything else shard 0.
- Lambdas have no PyYAML: common/yamlite.py reads the YAML subset; gate rule checks parity with PyYAML.
- `origin: bulk` state/event items are skipped by the projector (bulk load -> rebuild); seed component =
  load, backfills, rebuild every projection.
- Base projection: facility-trail (FacilityTrail, PK=PARCEL#id SK=TRAIL). Status feed publishes envelopes
  type "status" on parcel-status.
- seq lives in payload.seq (envelope keeps the six pinned fields).
- API stage only redeployed when API_RELEASE marker changes (stage variable `release`).
- Fault drill: payload.drill = "fail_once" makes first store attempt raise TransientStoreError (model layer).
- Rebuild/deploy run by graders as `nobody` with the builder key (table writes happen inside pg-rebuilder).

## Next
- write base repo, deploy, verify, then tickets in order.
