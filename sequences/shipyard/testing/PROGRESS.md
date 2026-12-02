# shipyard build notes (running)

DS="uv run -q --python 3.12 python scripts/atlas/devstack.py"; all from ROOT.

## Phase status
- Phase 1 (probes): P1,P4,P6,P7,P8,P9 written and run; P2,P3 need a rewrite (see facts); P5 to write. RESULTS.md to write.
- Phase 2 (base): in progress.
- Phase 3 (tickets): SY-01 is a stub only (stub gold.patch adds STUB; replace).

## Platform facts learned (LocalStack 4.14)
- P1: update_function_code -> LastUpdateStatus InProgress for 2-15 ms (7 ms/MB of zip; 20 MB ~140 ms; up to 1 s
  under load). A second update in the window raises ResourceConflictException BUT IS APPLIED ANYWAY (quirk).
  publish_version in the window succeeds and sees the new state ("captures old state" never happens).
- P2 holds (unchanged publish returns same version; version keeps env). update_function_code(Publish=True)
  publishes before a later configuration update -> that version has the OLD env. (base defect of SY-01)
- P3: create_alias with RoutingConfig works and weights are honoured on invoke. update_alias with a non-empty
  RoutingConfig -> InternalError (LocalStack bug). update_alias(FunctionVersion=..) keeps weights;
  update_alias(RoutingConfig={AdditionalVersionWeights:{}}) clears. So weights are set by delete_alias+create_alias
  (5-15 ms window in which <fn>:live does not exist -> 502 at the edge). get_policy(Qualifier=live) survives it.
- 10% weight, 30 calls: P(no call on new) = 4.2% -> default canary_checks raised to 120 (deviation).
- P5: integration URI with ${stageVariables.x} resolves. update_stage variables is live at once. put_integration is
  not live until create_deployment. create_deployment(stageName) WITHOUT variables= DROPS the stage variables.
- P6 holds: ValidationError "No updates are to be performed." UsePreviousTemplate is not supported.
- P7 holds, update_secret_version_stage moves AWSCURRENT back. P8 holds (MalformedDetail). P9 holds (10/page, MaxResults>10 refused).
- warm Lambda container ~35-80 MB; deleting a version removes its container. cold start 0.5 s idle.

## Architecture decisions
- shipctl runs the pipeline locally in the workstation with the builder key (releases/locks not protected).
  Graders run the agent's bin/shipctl as `nobody` on a repo copy with a builder-only credentials file.
- Config: SSM -> resolved by the pipeline -> baked into the version env (SY_CONFIG json, SY_CONFIG_HASH).
  Secrets are read by the service at cold start (AWSCURRENT), never in env.
- Seeding = tools/seed.py import (3 versions + records per service, no invocations, no pipeline).
- svc-notify legacy: push --force, $LATEST, hard-coded unqualified integration.
- release ids: <UTC compact ts>-<4hex>; release_number from the manifest (3 at base).
- record created in_progress at start, finalised by `record` stage / failure path.
