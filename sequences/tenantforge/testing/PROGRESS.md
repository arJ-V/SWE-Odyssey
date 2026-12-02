# tenantforge build progress

DS="uv run -q --python 3.12 python scripts/atlas/devstack.py"; all commands from the repository root.

## Done
- Phase 1: probes P1..P9 written (testing/fact_probes). P2 does not hold -> fallback: tenancy/sqs_cooldown.py
  (tombstone parameter) + gate rule H6. All others hold (P9 probe needs the base tree at /app).
- Phase 2: base repo (97 files), deploy --all 17-19 s, verify 0 findings, 8 seed tenants, 56 results.

## Decisions (also to go in README.md)
- Handlers' ensure returns the entry; tenancy/dispatch.py records it (base records on the success path; no lookup).
- Fault drills: SSM /tf/faults/<tenant> honoured by tf-provisioner (dispatch + STEPS); graders use it for
  "injected failure".
- Templates: .json.j2 with {{ var }} only, rendered by tenancy/policy.py (no Jinja2 in the image).
- Worker enforces the tenant role policy in process with the bundled simulator (IAM not enforced by emulator).
- Legacy tenants: queue_mode shared, {"mode": "shared"} entries for queue/mapping/role.
- tfctl render-policy added at the base (TF-05 grader compares it with live role policies).
- deploy/migrations/ + component `migrations` (ORDER 95) so references can backfill at deploy time.
- test helper tfh.py: master copy testing/tfh.py, copied into every ticket's tests/ (testing/sync_helpers.sh).

## Ticket status
(see below, updated as tickets are finished)

### Status at the time TF-03 was being validated
- TF-01, TF-02: reference 1, nop 0, known-bads 0 on devstack. TF-03: reference 1; nop being re-checked after a
  P2P fix (test_other_tenants_are_untouched no longer uses the offboarded fixture); known-bads built.
- TF-04..TF-08: reference changes exist as scripts in the scratch dir (work-tenantforge/tf0N_ref.py), applied to
  a tree at the ticket's start state; tests, ticket.md, hints.md written; gold.patch/ticket.toml/known-bads still
  to be produced on devstack, in order (state TF-0N -> run script -> deploy -> diff -> grade).
- New facts found while building: P10 (a disabled ESM cannot be deleted: stays Deleting; enable first), YAML
  `on:` parses as boolean True (policy test cases use `owner:`), Lambda calls can get a 403 "Credential blocked"
  from the proxy under load (common/aws.py retries it).
- Decisions for later tickets: TF-06 keeps handler signatures (registry views per cell instead of a cell
  argument); AbortMove is a second machine; TF-07 drain is graded by re-enactment on a grader-made queue
  (`tfctl drain-shared --queue-url`); TF-08 graded with a hand-offboarded tenant made by the grader.

### Status (later)
- All 8 tickets registered in sequence.toml; `compile_atlas.py check` prints 8 ticket(s) OK. Golds: TF-01..06 saved from
  devstack, TF-07/08 built offline (scratch tree: mkstate.sh TF-0N --nogold; tf0N_ref.py; savediff.sh). Known-bads for
  all tickets built (TF-04..08 offline with kb.py/mkkb.sh/finish_kbs.py) and registered in ticket.toml.
- devstack results so far: TF-01, TF-02, TF-03: reference 1 / nop 0 / known-bads 0. TF-04: reference 1. TF-05: reference's
  own tests pass, one regression check timed out under load (wait raised since). TF-06..08: reference not yet graded.
- BLOCKER (platform, see TOOLING_REQUESTS.md): under host load LocalStack's DNS breaks minutes after a restart and then
  no Lambda can be updated, so `devstack check` (start-state deploy ~5 min, then the reference's deploy) fails at the
  reference deploy. Workaround for debugging graders: scratch `ngrade.sh TF-0K` = `state TF-0(K+1)` (deploys base +
  golds 1..K from scratch, functions created in the first minute) then `grade TF-0K`.
- Scratch helpers (work-tenantforge/): tf0N_ref.py (reference as a script), kb.py + mkkb.sh + finish_kbs.py (known-bads),
  mkstate.sh/savediff.sh (offline trees), refcycle.sh/check.sh/ngrade.sh/drive.sh (devstack cycles with logs).
- Still to do: grade TF-06..08 references and fix what they show; chain reference x2, nop, known-bads; validate_chain
  through Harbor; README validation section and timings; devstack down; final report.
