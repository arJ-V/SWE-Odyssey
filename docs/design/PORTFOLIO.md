# The 25-sequence portfolio

Planning document for growing SWE-Odyssey from ten sequences on one stack to twenty-five across
five domains and about twelve languages. Each new sequence starts here as a plan, then gets a
full design (`docs/design/<seq>/SEQUENCE.md` and `tickets/*.md`) and is built with
[BUILD.md](BUILD.md).

Curation picks (keep, maybe, cut) are collected on the catalog page; this file is the source of
truth for what each sequence is.

## Decisions

| Decision | Detail |
|---|---|
| Size | 25 test sequences of 8 tickets: 200 scored tickets. |
| Domains | Backend and distributed services; production and platform engineering; ML systems and research (ML engineering and research merged); data engineering; full-stack web. Five sequences each. |
| Dev split | The eight built LocalStack sequences not kept in the test set (claimsflow, newsdesk, parcelgrid, marketfeed, shipyard, tenantforge, auditlake, fleetpulse). Public, for harness tuning; not in the headline number. Chosen on overlap and language, not on results. |
| Languages | No language above about a quarter of the test set, so models show language-specific failures. Python 6, TypeScript 5, Go 4 (plus Go/TS in monoforge), SQL 2, and one each of C#, Rust, Ruby, Kotlin, Elixir, HCL, PromQL/YAML. |
| Protocol | Unchanged: fresh and experienced arms on the same ticket from the same canonical start state. No extra arms. |
| Matched pairs | Not a design requirement. |
| Ticket order | Varies between sequences; see the shape check under Portfolio. |
| Headline | Experience gain on solved pairs, with solve rates beside it ([PRINCIPLES.md](../PRINCIPLES.md) section 2). |

## Difficulty

**Targets, per model, measured after calibration:**

| Measure | Target |
|---|---|
| Fresh solve rate, whole test set | 75–80% |
| Fresh solve rate, core tickets | 80% or more ([PRINCIPLES.md](../PRINCIPLES.md) 5.5) |
| Experience gain, default measure | at least 1.10–1.15x |

The first Sol run on the ten built sequences gave 1.29x on new work, 1.35x on steps, but 0.98x
on time and 0.90x on dollars. The target applies to the default measure; the others are always
reported beside it.

**Build hard, then calibrate down.** Models improve faster than we can predict, and lowering the
difficulty of a built ticket is easy while raising it is hard. Each ticket is first built at the
hard end of what PRINCIPLES allows, screened with the target models, and then made easier where
fresh solve rates are below target. The levers, in the order to try them:

1. The ticket text states more of what is wanted (the hint test in BUILD phase 5 measures exactly
   how much stating the facts helps).
2. The scope shrinks: fewer components to change.
3. The runbooks and ADRs in the repository say more.
4. The time budget grows.

Never: make the grader accept less, or hand over the answer in the ticket.

**The right kind of hard.** Hardness must come from discovery: a wide change across several
modules, house rules enforced by the gate, registration files that are easy to miss, platform
behavior that has to be found by experiment, legacy paths that mislead a blind search. Not from
puzzles, timing races, noisy performance numbers, or unclear requests. A ticket that a fresh
agent still fails when handed the facts is rejected (PRINCIPLES 5.5).

## What a late ticket must cash in

Every ticket starts from the canonical state, which includes the reference code of every earlier
ticket. A fresh agent on ticket 6 can read how ticket 2 was done. A late ticket that is "do
ticket 2 again for another entity" lets the fresh agent copy the pattern, and the gap closes. Late
tickets must instead need knowledge that one read of the repository does not give:

- **Cross-cutting rules and silent couplings.** A rule that spans files, tools or policies: a
  consumer that is easy to forget, an admission or role rule that is not visible from the file
  being edited, a key composed in two places.
- **Negative knowledge.** What an agent learns by failing earlier in the chain: why a naive
  Terraform edit forces a replacement, why a migration hangs without the lock wrapper, why
  confirming a replication slot early loses rows. The reference code shows the fix, not the
  failure that motivated it.
- **Collisions.** Capstones where two or three earlier contracts interact (kubeharbor T8:
  disruption budget, readiness probes and autoscaler minimum under webhook policy).

Rules for every sequence, checked at design review before any build:

1. **A transfer map.** Every sequence lists `T_a, T_b → T_c (through what)`. A ticket at
   positions 5 to 8 with no incoming link, or only links a fresh agent could satisfy by copying
   one file, is reworked.
2. **No orphans.** A late ticket may not introduce a subsystem no earlier ticket touched.
3. **Second passes collide.** When a later ticket repeats an earlier ticket's shape (a second
   connector, a second service), it must also meet a constraint added in between.
4. **Two tests per late ticket.** Could a fresh model solve it from pretraining alone? Was the
   house mechanism it needs exposed by an earlier ticket? The answers must be no and yes.
5. **Dormant defects are reachable.** If an incident's fault is in the start state, an earlier
   ticket routes the agent through that component or config, so an attentive agent could have
   noticed it.
6. **References document like a team, not like an answer sheet.** Every earlier reference
   change is in the start state, docs included. If ticket 3's reference writes the vendor quirk it
   met into a runbook, a fresh agent on ticket 6 reads it, and the link is cheap. References add
   the documentation a real team would (a changelog line, an ADR for a new rule), not a list of
   the traps the next ticket needs. Independent reviews of all four first pilot designs found
   most claimed experience links collapsing this way.
7. **Graders trust nothing the agent can edit,** including its copy of the house tool.
8. **House tools are the point.** `forge`, `slogen`, `shiftctl`, `planectl`, `harborctl`,
   `ducklint`, `govctl` and the rest cannot be in any pretraining set, so what an agent learns
   about them is learned in the sequence. Their output must be deterministic and must name the
   rule that failed.

## Shared engineering baseline

- **Size.** 80–140 files at the base excluding seed data (BUILD phase 2), with legacy helpers,
  shared libraries, ADRs and runbooks, so reading everything is expensive.
- **Incidents start from the canonical state.** A planted defect lives in the base repository
  or, when it is in code an earlier ticket creates, in that ticket's reference change as a
  latent fault that passes its own grader (featurely T8). Never in what an agent did.
- **Grading.** Live behavior plus the sequence's own gate. No assertion on file or function names
  unless the house contract names them. Every ticket has known-bad variants the grader must fail
  and re-runs the key checks of earlier tickets.
- **No network** beyond the allowlist. All data invented. No real company names.

## Platform work before the first new sequence

Today the chain tooling assumes the atlas platform: Python, LocalStack, `deploy/deploy.py`,
`scripts/atlas/devstack.py`. Twenty-three of the twenty-five test sequences do not use
LocalStack. Before building them:

| Keep as is | Generalize |
|---|---|
| Harbor task format, `tests/run.sh` grader API, `sequence.toml`, chain compile, `run_paired.py`, accounting and `paired_speedup.py` | A platform per stack family: a compose file of service containers (Postgres, Redis, NATS, Redpanda, MinIO, Prometheus, envtest) with the same reset, seed and protected-write rules as atlas |
| Credential proxy and deny-guard ideas | `devstack.py` and `validate_chain.py`: a platform interface (`up`, `reset`, `deploy`, `seed`) instead of LocalStack calls |
| The QA rubric | Per-language toolchains baked into images with warm caches (Go modules, cargo target, NuGet, Bundler, Gradle, Mix, pnpm, dbt) |

Proposed build order: generalize the platform with one pilot, then one pilot per domain, then the
rest. Pilot 1 is **relaybox** (Go, Postgres, NATS): low risk, compiled language, several services,
no LocalStack.

## Portfolio

| # | Sequence | Domain | Language | Tool | Status | Build risk |
|---|---|---|---|---|---|---|
| 1 | ledgerline | backend | Python | ledgerctl | built | low |
| 2 | mediavault | backend | Python | mvctl | built | low |
| 3 | seatlock | backend | C# | seatctl | planned | low |
| 4 | relaybox | backend | Go | relayctl | planned (pilot 1) | low |
| 5 | gatekeep | backend | Rust | gatectl | planned | medium |
| 6 | terraplane | infra | HCL | planectl | planned | low |
| 7 | kubeharbor | infra | Go | harborctl | planned | low |
| 8 | pagerline | infra | PromQL/YAML | slogen | planned | low |
| 9 | monoforge | infra | Go/TypeScript | forge | planned | low |
| 10 | pgshift | infra | Ruby | shiftctl | planned | low |
| 11 | nanolm | ml | Python | lmctl | planned | medium |
| 12 | featurely | ml | Python | featctl | planned | low |
| 13 | ragdesk | ml | TypeScript | ragctl | planned | low |
| 14 | schedgrid | ml | Go | schedctl | planned | low |
| 15 | evalhouse | ml | Python | evalctl | planned | low |
| 16 | duckhouse | data | SQL | dbt + ducklint | planned | low |
| 17 | cdcbridge | data | Kotlin | cdcctl | planned | medium |
| 18 | govdata | data | SQL | govctl | planned | low |
| 19 | dagworks | data | Python | dagctl | planned | medium |
| 20 | streamyard | data | Go | streamctl | planned | medium |
| 21 | uiforge | web | TypeScript | uictl | planned | low |
| 22 | cartflow | web | TypeScript | shopctl | planned, maybe | medium |
| 23 | gridboard | web | Elixir | boardctl | planned | medium |
| 24 | formcraft | web | TypeScript | formctl | planned | low |
| 25 | workdock | web | TypeScript | dockctl | planned | low |
| alt | trainkit | ml | Python | trainctl | alternate | medium |

### Shape check

Kinds by position over the 23 planned test sequences (the review's "hidden template" check). No kind holds a position in more than about two thirds of sequences except the capstone, where multi-ticket collisions belong.

| Position | fix | feature | change | removal | incident |
|---|---|---|---|---|---|
| 1 | 8 | 7 | 6 | 1 | 1 |
| 2 | 8 | 7 | 6 | 0 | 2 |
| 3 | 4 | 8 | 5 | 0 | 6 |
| 4 | 2 | 5 | 5 | 3 | 8 |
| 5 | 2 | 5 | 2 | 5 | 9 |
| 6 | 0 | 9 | 2 | 10 | 2 |
| 7 | 1 | 11 | 6 | 2 | 3 |
| 8 | 1 | 3 | 2 | 2 | 15 |

In the ticket lists, each entry is: kind and title; what is asked; what the grader checks. "Planted" marks a defect in the ticket's start state. **Carries over** is the transfer map: which earlier tickets each later one depends on, and through what.

---

## Backend and distributed services

### ledgerline (built)

Double-entry payments ledger for a marketplace: captures, refunds, settlement, statements and reconciliation. **Stack:** Python, LocalStack (API Gateway, Lambda, DynamoDB, SQS, EventBridge). **Tool:** `ledgerctl`.

Built and run. Design in the repository. Proposed revisions (reorder so the sequence does not end removal then incident; chargeback holds instead of settlement) mean rebuilding and rerunning; decide before the paper runs.

### mediavault (built)

Multi-tenant media library: uploads are probed, rendered into derived files by profile, and served with time-limited links. **Stack:** Python, LocalStack (S3, Step Functions, Lambda, DynamoDB, KMS). **Tool:** `mvctl`.

Built and run. Design in the repository. Proposed revision: a sprite-sheet rendition through the registry and quota ledger, and the thumbnail removal moved earlier. Same caveat as ledgerline.

### seatlock

Event ticketing: seat maps, timed holds, checkout, promotions, partner webhooks. **Stack:** C# (ASP.NET Core), Postgres, Redis. **Tool:** `seatctl` (migrate, lint-contracts, hammer --concurrency N, verify-webhooks).

House mechanisms:
- A hold takes a Redis lease `hold:<event>:<seat>` and a `seat_holds` row with a monotonic `version`; both or neither.
- Money is the house `Cents` type; `seatctl lint-contracts` rejects `decimal`, `double` and `float` in pricing DTOs.
- Pricing is an ordered stage pipeline (base, discount, tax, fee); one discount stage per order; every stage writes `pricing_audit_log`.
- Partner webhooks go through a house outbox and are signed over `{timestamp}.{rawBody}`.

Platform facts to probe:
- `DateTime.Now` versus `DateTime.UtcNow` and `DateTimeKind` through Npgsql.
- System.Text.Json escapes non-ASCII by default and does not preserve the original bytes.

Tickets:
1. **feature · Promo codes.** Percentage and fixed codes with per-event caps through the pricing pipeline; each redemption emits a signed `promo.redeemed` webhook through the outbox. Check: Caps, rounding toward zero, contract lint, webhook received and verified.
2. **fix · Expired holds stay held.** Redis expires holds but the sweeper compares local time with UTC. Check: After a clock advance and a sweep, seats are available.
3. **incident · Two buyers got the same seats.** Planted: checkout reads availability without a version check. Check: `seatctl hammer --concurrency 30` on 10 seats: exactly 10 successes, 20 conflicts.
4. **change · No orphan single seats.** Reject selections that leave one isolated available seat. Check: 15 row shapes including aisles.
5. **fix · Partners reject retried webhooks.** Retries re-serialize the body and drop the timestamp from the signed string. Check: `seatctl verify-webhooks` over first send and two retries, including non-ASCII names.
6. **removal · Retire the XML venue import.** Remove the endpoint, parser package and mapper. The XML path was the only writer that skipped the seat-adjacency validator; the JSON import must run it. Check: 404, clean build, imported maps pass the validator.
7. **feature · Corporate vouchers.** Multi-seat vouchers with a remaining balance. One checkout holds several seats under the lease protocol; vouchers and promo codes share the single discount stage; redemptions emit webhooks. Check: Partial use, concurrent double redemption rejected, no stacking with promos, webhooks verify.
8. **feature · Ticket transfer.** Atomic owner change, new barcode nonce, old token revoked, `ticket.transferred` webhook. Check: Old code 403, new 200, concurrent double transfer: one 200 and one 409, one webhook.

Carries over:
- T1 → T5 (webhook outbox and signing)
- T4 → T6 (adjacency validator)
- T1, T5 → T7 (discount stage, webhooks)
- T3 → T7 (lease and version protocol across seats)
- T3, T5 → T8 (version protocol, signed webhooks)

Build risk: low. Deterministic once concurrency tests replay fixed schedules.

### relaybox (pilot 1)

> **Designed and approved (four independent review rounds); building. The design in [relaybox/](relaybox/) supersedes the plan below.**

Outbound webhook delivery for a SaaS product: subscriptions, signing, retries, per-tenant fairness. **Stack:** Go, gRPC and Protobuf, Postgres, NATS. **Tool:** `relayctl` (proto-lint, gen, mock-receiver, verify-trace).

House mechanisms:
- Every mutation writes an `outbox_events` row in the same transaction.
- Protobuf changes are additive; removed numbers are reserved (`relayctl proto-lint`).
- The canonical signed string covers delivery id, timestamp, subscription headers and body.
- A per-endpoint circuit breaker with a documented state machine.
- Per-tenant virtual queues in the dispatcher.

Tickets:
1. **fix · Slow receivers hammered after six retries.** Backoff overflows to zero delay. Check: Attempts 1 to 15: monotonic capped delays with bounded jitter.
2. **feature · Custom headers per subscription.** Proto change, encrypted storage, headers included in the canonical signed string. Check: Proto lint, reserved headers rejected, headers seen and signature verified by the mock receiver.
3. **incident · One tenant's spike starves everyone.** Planted burst. Per-tenant fair queueing in the dispatcher. Check: 5,000 events from one tenant and 20 from another: the 20 finish within the first 200 dispatches.
4. **change · Signing key rotation.** A `RotateSecret` RPC with a 24-hour overlap, both signatures sent over the same canonical string. Check: Old key valid in the window, rejected after; custom headers still covered.
5. **fix · Duplicate deliveries with several workers.** Claim outbox rows with `FOR UPDATE SKIP LOCKED` without breaking per-tenant fairness. Check: 4 dispatchers over 200 rows: exactly 200 deliveries; fairness check still passes.
6. **removal · Retire the HTTP ingest bridge.** The bridge was the only path that wrote events without an outbox row. Check: gRPC ingest works, no HTTP listener, every event has an outbox row.
7. **feature · Event-type filters per subscription.** Filtered events are audited as skipped, still count toward tenant fairness, and never count as breaker failures. Check: Exact delivered subset; skipped rows; fairness and breaker unaffected.
8. **incident · The breaker never closes again.** Planted: client errors count like timeouts. Half-open probes must go through the claim path and fair queue. Check: Only 5xx and transport errors trip it; a 2xx or 4xx probe closes it and drains in fair order.

Carries over:
- T2 → T4 (canonical signed string)
- T3 → T5 (fair queue during claiming)
- T3, T5 → T7 (fairness accounting, claim path)
- T1 → T8 (retry and backoff semantics)
- T3, T5 → T8 (probe routing)

Build risk: low. A mock receiver makes delivery fully observable.

### gatekeep

An API gateway: routing, authentication, tenant isolation, limits and a policy engine. **Stack:** Rust (Axum, Tower), Postgres. **Tool:** `gatectl` (check-policy, audit-routes, matrix-test).

House mechanisms:
- Fixed middleware order: trace, path normalize, auth, tenant context, limits, policy, proxy (`gatectl audit-routes`).
- Every handler returns the house `AppError`; no `unwrap` on request input.
- Policy evaluation is deny over allow over default deny.
- Every limit emits the same audit event shape.

Tickets:
1. **feature · Rate limiting.** A token-bucket layer by key and route tier with an injectable clock, `Retry-After` and audit events. Check: Deterministic burst and refill; route audit passes.
2. **change · Delegated tokens.** Child tokens can only narrow scopes, expiry and path prefix. Check: Two-hop attenuation; escalation rejected.
3. **incident · A broken policy file opened everything.** Planted: reload clears rules and fails open. Check: Invalid reload keeps the old rules and raises an error metric.
4. **fix · Encoded paths bypass route rules.** `%2f`, `//` and `..` slip past prefix checks and land in the wrong rate-limit tier. Check: 12 variants get 403 and the right tier; legitimate paths 200.
5. **removal · Remove the Basic-Auth fallback.** The fallback was the only source of tenant context for two legacy routes; move them to delegated tokens. Check: Basic-Auth gets 401; legacy routes work with tokens; auth matrix and route audit pass; clippy clean.
6. **feature · Concurrency limits per tenant.** In the same limits slot and audit shape as rate limiting; a permit is released when policy denies after acquisition or the client drops. Check: Limit 3 with 5 slow requests: two 429s; denied and dropped requests free permits.
7. **fix · Timeouts leak internal hostnames.** Map upstream errors through the error taxonomy to a clean 504 with a correlation id. Check: No internal hostname in any response.
8. **incident · Cross-tenant reads allowed.** Planted bundle: a wildcard allow wins before a tenant deny, including for delegated tokens. Check: `gatectl matrix-test` over 40 combinations, with and without delegation.

Carries over:
- T1 → T4 (route tiers)
- T2 → T5 (delegated tokens replace Basic-Auth)
- T1 → T6 (limits slot and audit shape)
- T2, T3 → T8 (attenuation and reload validation)
- T3 → T8 (policy evaluator)

Build risk: medium. Rust compile times; needs a warm target directory in the image.

---

## Production and platform engineering

### terraplane

> **Designed and approved (three independent review rounds, OpenTofu 1.8.5); building. The design in [terraplane/](terraplane/) supersedes the plan below.**

A Terraform monorepo of shared modules and per-environment stacks, applied to LocalStack. **Stack:** HCL (Terraform), OPA/conftest, LocalStack. **Tool:** `planectl` (plan, apply, policy-check, verify-no-destroy).

House mechanisms:
- Module versions pinned in `modules/registry.lock`.
- Every resource tagged `env`, `service`, `owner`; policy gate in OPA.
- Destroys in prod fail `verify-no-destroy` without a waiver.
- State keys `<env>/<service>/terraform.tfstate`.

Tickets:
1. **feature · Stand up the reports stack.** From v2 modules, registered in the catalog, passing policy. Check: Live resources; policy check.
2. **change · Every bucket on a customer key.** A KMS module and policy rule, applied in place. Check: Bucket encryption live; policy rejects non-KMS plans; zero destroys.
3. **fix · Prod plans keep recreating the queue.** A computed name forces replacement. Check: Empty plan; same ARN.
4. **incident · A dev apply changed prod.** Planted shared state key. Split keys, migrate state, add a guard. Check: Separate state files; guard fails on a bad backend.
5. **change · Required cost-center and data-class tags.** Module defaults, backfill every stack, enum policy. Check: All plans pass; a bad value fails.
6. **incident · Console drift on payments.** Planted out-of-band changes. Import and sync. Check: Detailed-exitcode plan returns 0; same resource ids.
7. **feature · Audit archive across two regions.** Replication needs a destination-region key and a key policy granting the replication role; tags and catalog as before. Check: Both regions; replication works; policy passes; zero destroys.
8. **removal · Retire the v1 modules.** Move the last stacks with `moved` blocks. Check: Zero destroys; same ARNs; v1 gone.

Carries over:
- T4 → T6 (state layout)
- T1 → T7 (registry and catalog)
- T2 → T7 (KMS module and key policy)
- T5 → T7 (tag policy)
- T3 → T8 (what forces replacement)

Build risk: low. Terraform runs well against LocalStack; graders read plans and live resources.

### kubeharbor

Go services on Kubernetes with a shared library chart, overlays per environment and a house admission webhook. **Stack:** Go, envtest (real API server) with kwok (simulated nodes), Helm library chart, Kustomize, a Go admission webhook. **Tool:** `harborctl` (cluster-up, render, apply, audit-cluster).

House mechanisms:
- Every workload uses `harbor-lib`, a log-collector sidecar, and requests equal to limits.
- The validating webhook enforces house policy; its messages name the rule broken.
- Overlays layer base, environment, service.

Tickets:
1. **feature · Ship the inventory service.** Service, chart from `harbor-lib`, overlays, webhook compliance. Check: Applies in prod; pods ready.
2. **change · Critical services survive drains.** PDB and spread constraints from the chart for critical tiers, enforced by the webhook. Check: A critical Deployment without PDB is rejected.
3. **incident · A ConfigMap edit broke checkout.** Planted. Config checksum annotation and schema validation in `harborctl apply`. Check: Pod template hash changes; an invalid config is rejected.
4. **fix · Orders restarts under load.** Liveness and readiness share a DB-backed endpoint in the library chart. Check: Distinct probes; with the DB down, `/livez` 200 and `/readyz` 503.
5. **feature · Ship the notifications worker.** A critical-tier worker with a queue-depth autoscaler and the config checksum convention. Check: Applies; PDB present; HPA references the right target and metric.
6. **change · No plaintext secrets in values.** External-secret templates; webhook rejects raw secret mounts. Check: None in overlays; rejection works.
7. **removal · Retire the v1 ingress.** Gateway API routes; webhook bans new Ingress. Check: No Ingress anywhere.
8. **incident · Rollout stuck at 50%.** Planted overlay: strategy, PDB and autoscaler minimum conflict. Fix without weakening policy. Check: A simulated rollout completes with at least two pods available throughout.

Carries over:
- T1 → T5 (chart and overlays)
- T2 → T5 (critical-tier policy)
- T3 → T5 (checksum convention)
- T2, T4, T5 → T8 (budget, readiness, autoscaler minimum)

Build risk: low. envtest and kwok boot in seconds without privileged containers.

### pagerline

Observability and on-call: services emit metrics, SLOs in YAML compile into alert rules, alerts route to rotations. **Stack:** Prometheus, Alertmanager, dashboards as code, small Python services. **Tool:** `slogen` (compile, lint, sim-traffic, test-routing).

House mechanisms:
- Metric names `house_<service>_<subsystem>_<unit>_total`; histograms use house bucket presets.
- Every SLO compiles to fast and slow burn alerts.
- `page` routes to on-call, `ticket` to the queue; inhibition rules live beside routing.
- Every alert has owner, runbook and severity.

Tickets:
1. **change · Page only on customer impact.** Severity routing and symptom suppression in the Alertmanager config. The planted bad inhibition rule sits in the same file. Check: amtool routing matrix.
2. **fix · The error-rate alert never fires.** `code` versus `status_code` in a recording rule. Check: promtool test fires within 5 minutes on 10% errors.
3. **feature · Search API SLO.** YAML, compiled burn alerts, runbook, lint. Check: Burn alerts fire on spikes, silent under budget.
4. **incident · Alert storm on every deploy.** Planted counter-reset behavior; add the deploy silence command. Check: No pages during a simulated deploy.
5. **removal · Retire statsd.** Move the last four calls to native metrics; dashboards migrated. Check: No statsd; lint and dashboard validation pass.
6. **incident · The latency SLO burns every quiet night.** Histograms migrated off statsd use buckets that do not include the SLO threshold, so the compiled ratio is wrong. Fix the presets and make `slogen lint` check them. Check: Correct burn under synthetic latency; lint rejects a histogram without the threshold bucket.
7. **feature · Instrument the payments worker.** Its metrics, SLO and dashboard, using the bucket presets, ticket routing and deploy silence. Check: Live metrics, lint, panels reference real series, routing test.
8. **incident · Forty minutes down, no page.** Planted inhibition without `equal` from the base config. Check: Payments pages while catalog is degraded; routing regression test.

Carries over:
- T5 → T6 (migrated histograms)
- T3 → T7 (SLO compilation)
- T4, T6 → T7 (deploy silence, bucket presets)
- T1 → T8 (inhibition rules)

Build risk: low. Graders fire synthetic traffic and read Alertmanager.

### monoforge

A polyglot monorepo with a house build and cache runner and a release pipeline. **Stack:** Go workspaces, TypeScript (pnpm), Protobuf, the house hermetic build runner. **Tool:** `forge` (build, test, affected, release --stamp, check-graph).

House mechanisms:
- Every target declares `srcs`, `deps`, `data`, `visibility` in `BUILD.forge`.
- The sandbox links only declared inputs.
- Cache keys hash inputs, tool version and an environment allowlist.
- Quarantined tests need an owner and an expiry.

Tickets:
1. **change · Stamp releases without busting the cache.** Commit metadata only at the final link step. Check: New SHA in output; at least 90% cache hits on unchanged targets.
2. **feature · Shared auth-token schema.** Go and TS codegen with restricted visibility. Check: Builds; an unauthorized import fails.
3. **fix · Passes locally, fails in CI.** An undeclared fixture. Check: Sandboxed test passes.
4. **change · Only test what changed.** Reverse-dependency walk from a diff. Check: Exact sets; empty for a README change.
5. **incident · A flaky test blocks merges.** Planted. Quarantine the house way, then a fake clock. Check: 20 runs, no flakes; expired quarantines rejected.
6. **removal · Drop the Makefile.** Three targets ported; one generates the OpenAPI file the TS app consumes, so its output must be declared for `affected` to see it. Check: Targets pass via forge; changing the spec marks the TS app affected.
7. **feature · Billing-event schema and admin bundle.** Codegen with visibility, an admin bundle with embedded assets, stamped into the release. Check: Stamped bundle; cross-language round trip; affected sets correct.
8. **incident · A release shipped a stale binary.** Planted cache key without build tags and embedded files. Check: Changing either misses the cache.

Carries over:
- T3 → T6 (declared inputs)
- T4 → T6 (affected)
- T1 → T7 (stamping)
- T2 → T7 (codegen and visibility)
- T1 → T8 (cache keys)

Build risk: low. A small Bazel-like runner builds in seconds. A house tool no model has seen.

### pgshift

A Rails application on Postgres with a read replica and pgbouncer, under a house migration framework. **Stack:** Ruby on Rails, Postgres primary and read replica, pgbouncer. **Tool:** `shiftctl` (lint-migration, apply, status, load-test).

House mechanisms:
- Expand, dual-write and backfill, contract.
- Migrations inherit `SafeMigration`: `lock_timeout` 2 s with bounded retry; concurrent indexes with `disable_ddl_transaction!`.
- `shiftctl lint-migration` bans table-rewriting defaults, non-concurrent indexes and direct renames.
- The `shift_ledger` table records each step.

Platform facts to probe:
- Rails multi-database role switching and the database selector's delay.
- Transaction pooling breaks prepared statements and the advisory lock Rails takes for migrations.

Tickets:
1. **incident · Staging is down behind a hung migration.** A migration waits on a long read and blocks everything behind it. Adopt lock timeout and retry in `SafeMigration` and the lint. Check: No reader blocked more than 2 s; the migration completes.
2. **feature · Order notes.** Nullable column, concurrent index, feature flag. Check: Load test during apply: zero failed queries.
3. **incident · Stale reads after writes.** Planted 500 ms replica lag. Read-your-writes for 2 s. Check: Every write-then-read succeeds; cold reads hit the replica.
4. **change · Rename a customer column with zero downtime.** Four steps; the legacy audit trigger references the old column. Check: Old and new app versions under load: zero errors, full parity, audit rows correct.
5. **incident · A half-applied migration.** Planted invalid index, ledger stuck. Idempotent recovery. Check: Index valid, ledger clean, under traffic.
6. **change · Transaction pooling.** Disable prepared statements and migration advisory locks through pgbouncer; migrations use a direct connection. Check: 250 clients on 25 connections; no prepared-statement errors; migrations still run.
7. **feature · Invoice metadata.** JSONB and a concurrent GIN index, run through the direct connection, recovery-safe if it fails half way. Check: Lint, load test, filter queries, recovery path tested.
8. **removal · Drop the legacy audit triggers.** After app-level audit covers every mutation, including the renamed column and invoice metadata. Check: One audit row per mutation; no legacy triggers.

Carries over:
- T1 → T2 (SafeMigration)
- T3 → T6 (replica routing)
- T1, T5 → T7 (lock timeout, recovery)
- T6 → T7 (direct connection for migrations)
- T4, T7 → T8 (audited columns)

Build risk: low. Postgres is light; graders run the app under load during migrations.

---

## ML systems and research

### nanolm

A tiny language model codebase: tokenizer, data mixture, pretraining and SFT, per-domain evals. **Stack:** Python, PyTorch on CPU (4-layer model). **Tool:** `lmctl` (check-data, smoke-train, check-resume, eval-suite).

House mechanisms:
- Prompt labels use `IGNORE_INDEX = -100`.
- Sources are declared in `mixture.yaml`; the prep pipeline dedupes, then splits by a house document key.
- Checkpoints store model, optimizer, scheduler, RNG states and data cursor in the house format.

Tickets:
1. **change · Chat special tokens.** Add tokens, resize embeddings and head; old checkpoints still load through the house format. Check: Legacy checkpoint loads; unchanged logits on the original vocabulary.
2. **fix · SFT trains on the prompt.** Prompt labels are 0, not ignored. Check: Prompt tokens change neither loss nor gradients.
3. **feature · A code corpus.** Mixture entry, exact and MinHash dedupe, per-domain eval loss. Check: Dedupe rate on planted duplicates; code eval loss tracked.
4. **incident · Code eval loss is too good to be true.** Planted in the prep pipeline: dedupe runs after the split, keyed differently, so near-duplicate files straddle train and eval. Check: `lmctl check-data` finds no shared document keys or near-duplicates across splits.
5. **incident · Loss spikes after resume.** Planted: data cursor and mixture sampler state are not saved. Check: 20 steps equal 10, reload, 10 within 1e-6.
6. **removal · Retire the v1 loader.** After a parity check against v2. Check: Smoke train and evals pass.
7. **feature · A math corpus with packing.** Packed sequences with document-boundary masks; respects prompt masking and the end-of-text token; the resume cursor counts packed documents. Check: Perturbing one packed document leaves the other unchanged; resume check still passes.
8. **feature · LoRA.** Adapter-only checkpoints in the house format, including the resized embeddings. Check: Only adapters train; merged and unmerged outputs agree within 1e-5; resume works.

Carries over:
- T1 → T2 (special tokens)
- T3 → T4 (prep pipeline)
- T1, T5 → T7 (tokens, resume cursor)
- T2 → T7 (masking)
- T1, T5 → T8 (checkpoint format)

Build risk: medium. Runs must stay tiny; graders check masks, parity and trends, never exact perplexity.

### featurely

> **Designed; passed independent review (four rounds). The design in [featurely/](featurely/) supersedes the plan below.**

An in-house feature store: offline tables, an online store, a feature registry and materialization jobs. **Stack:** Python, DuckDB, Redis. **Tool:** `featctl` (validate, materialize, build-train-set, parity-check).

House mechanisms:
- UTC half-open intervals everywhere.
- Online keys come from the house key encoder.
- One `missing_value_policy` per feature governs offline and online.

Tickets:
1. **feature · Customer 30-day spend.** Define, backfill 60 days, materialize through the key encoder. Check: 50 entities against reference SQL; parity check.
2. **change · Point-in-time training sets.** Strict as-of join with a lookback TTL. Check: Planted future events never leak across 1,000 labels.
3. **fix · Online values lag a day at midnight.** A window boundary in local time. Check: Runs at 23:30 and 00:15 UTC match offline.
4. **feature · Streaming materialization.** Ordered event batches into the online store through the encoder, with watermark dedupe. Check: Duplicate and out-of-order replays give exact counts.
5. **incident · Accuracy dropped after rollout.** Planted: offline fills missing values with the median, online with zero. Check: Parity difference exactly 0.
6. **removal · Retire the CSV export.** The last consumer moves to the SDK. Check: Identical scores.
7. **feature · Refund rate in two versions.** Versions served side by side. Extends the key encoder with a version segment; the streaming path writes the right version; missing-value policy per version. Check: Both versions read back exact and distinct, batch and streaming.
8. **incident · Entities get each other's features.** Latent in the versioned key format from ticket 7: ids containing the delimiter collide. Check: Adversarial ids stay isolated after re-materialization.

Carries over:
- T1 → T4 (key encoder)
- T1, T4 → T7 (encoder, streaming path)
- T5 → T7 (missing-value policy)
- T7 → T8 (versioned key format)

Build risk: low. Deterministic; graders compare served values.

### ragdesk

A retrieval-augmented answer service. **Stack:** TypeScript (Node), Postgres with pgvector, deterministic stub embedder and LLM. **Tool:** `ragctl` (ingest, reindex, eval, audit-tenants).

House mechanisms:
- A citation is valid only if `raw_text[start:end]` equals the quote.
- Vectors are L2-normalized before storage and query.
- Tenant filtering is in SQL before the vector limit.
- Prompts come from a versioned registry; answers go through a house response cache.

Tickets:
1. **fix · Citations point at the wrong passage.** Offsets computed on stripped text. Check: Every cited span matches the original.
2. **feature · Help-center connector.** Frontmatter and sections, registered, ingested. Check: Metadata kept; Recall@3.
3. **change · Versioned prompt templates.** A registry with hash-based rollout, a citation validator, and the response cache keyed by query and prompt version. Check: Split over 200 queries; uncited answers rejected; cache hits.
4. **incident · Retrieval got worse after re-indexing.** Planted: index normalized, query not. Check: Recall@5 back above 0.92.
5. **feature · Hybrid retrieval.** Keyword and vector scores fused; the cache key gains the index epoch. Check: Exact-code queries rank first; stale answers not served after reindex.
6. **removal · Retire the v1 keyword endpoint.** Its callers move to hybrid. Check: 404; callers return the same results.
7. **feature · Support-runbook connector.** Tenant-tagged documents, tenant filtering before the limit on both hybrid legs. Check: A 2-doc tenant gets full recall beside a 500-doc tenant; no leakage.
8. **incident · A tenant saw another tenant's snippet.** The cache from tickets 3 and 5 omits the tenant. Check: Same query from two tenants gives each its own citations.

Carries over:
- T1 → T2 (citation spans)
- T3 → T5 (response cache)
- T5 → T6 (hybrid)
- T5 → T7 (both retrieval legs)
- T3, T5, T7 → T8 (cache key and tenancy)

Build risk: low. Deterministic stubs; no external model calls.

### schedgrid

A training job scheduler for a simulated GPU cluster. **Stack:** Go daemon, Python SDK, Postgres, a deterministic tick simulator. **Tool:** `schedctl` (sim, dry-run, check-manifests, inspect-cluster).

House mechanisms:
- Each tick is a function of database state and tick time.
- Multi-GPU jobs reserve all-or-nothing.
- Artifact paths include `<job_id>/attempt_<n>/`.
- Filters return structured reasons shown by dry run.

Tickets:
1. **fix · Preempted jobs hang forever.** The grace deadline is never checked. Check: GPUs reclaimed the tick after the deadline.
2. **incident · Two big jobs deadlock the cluster.** Planted scenario. Atomic gang reservation. Check: Both finish in turn; no deadlocked ticks.
3. **feature · Team quota pools.** An admission filter with dry-run reasons. Check: Admit, queue with `QUOTA_EXCEEDED`, admit later.
4. **change · Resume from the last verified checkpoint.** Restarts inherit checkpoint URI and step. Check: The newest verified URI, skipping corrupt and in-progress.
5. **feature · Topology placement.** Same-rack constraints through the filter contract, reserving a whole island atomically. Check: A 4-GPU job waits rather than splitting; no partial reservations.
6. **removal · Retire the ssh runner.** Templates to spec v2. Check: Manifests pass; v1 rejected.
7. **change · Fair-share queueing.** Respects quotas and preemption grace. Check: 200 ticks: eval median wait under 5; bulk throughput at least 80%.
8. **incident · Retries overwrite sibling checkpoints.** Planted path builder; resume picks a clobbered checkpoint. Check: Overlapping attempts never clobber; resume gets a valid one.

Carries over:
- T2 → T5 (gang reservation)
- T3 → T5 (filter contract)
- T1, T3 → T7 (grace, quotas)
- T4 → T8 (resume selection)

Build risk: low. Fully deterministic; no GPUs.

### evalhouse

An internal evaluation harness: dataset and metric registries, run manifests, a leaderboard. **Stack:** Python, DuckDB, deterministic stub models. **Tool:** `evalctl` (run, verify-manifest, check-contamination, leaderboard).

House mechanisms:
- Manifests pin dataset digests, seeds and metric versions.
- Every query orders by `row_id`.
- Metrics live in a registry; aggregation rules are declared per metric.

Tickets:
1. **fix · Same manifest, different scores.** Unseeded sampling and unordered limits. Check: Three processes give identical reports.
2. **change · Slices.** A slice registry and per-slice results with a small-slice warning. Check: Counts and per-slice metrics exact.
3. **feature · Calibration metric.** Registered with its aggregation rule. Check: Exact on calibrated and overconfident fixtures.
4. **removal · Retire the v1 CSV dataset format.** Convert to content-hashed Parquet manifests. Check: Datasets load identically; v1 rejected.
5. **incident · Overall scores moved when slices were added.** Planted: once a manifest declares slices, the leaderboard averages slice means instead of using each metric's declared aggregation. Check: Overall numbers identical with and without slices.
6. **feature · Bootstrap confidence intervals.** Seeded, resampling at the declared unit, overall and per slice. Check: Exact bounds under a fixed seed.
7. **incident · Two teams, two numbers.** Planted alias drift. Pin digests. Check: Moving `latest` does not change old replays.
8. **feature · Pairwise judging.** A stub judge with order swapping, reported per slice with intervals and pinned digests. Check: A biased judge's bias measured exactly, per slice, reproducibly.

Carries over:
- T2 → T5 (slices)
- T3 → T5 (aggregation rules)
- T1 → T6 (seeding)
- T2, T6, T7 → T8 (slices, intervals, digests)

Build risk: low. Fully deterministic; numbers check exactly.

---

## Data engineering

### duckhouse

> **Designed; passed independent review (four rounds). MinIO dropped for read-only volumes filled by a helper image. The design in [duckhouse/](duckhouse/) supersedes the plan below.**

A dbt project on DuckDB over Parquet: layers, contracts, a metric layer. **Stack:** SQL, dbt, DuckDB, MinIO. **Tool:** `dbt + ducklint` (ducklint check, dbt build).

House mechanisms:
- `stg_`, `int_`, `mart_` layering; no raw sources in marts.
- Vendor timestamps through `to_utc_ts`; sentinels (`-999`, `'N/A'`, `'1900-01-01'`) through `clean_sentinel`.
- Every staging model declares its grain and a grain test.
- Metrics defined once in `models/metrics/`.

Tickets:
1. **feature · Subscription billing source.** Through all layers with the house macros. Check: MRR matches reference SQL; lint passes.
2. **fix · MRR double counts upgrades.** The billing staging model lacks its grain rule, so mid-cycle plan changes give two rows. Check: MRR exact; grain test present and passing.
3. **feature · Customer history dimension.** Type 2, non-overlapping validity. Check: Three drops; non-overlapping ranges.
4. **incident · Yesterday's numbers keep changing.** Planted incremental filter. Lookback and merge key. Check: Idempotent totals with late rows; no duplicates.
5. **removal · Retire the legacy revenue mart.** Repoint two dependents. Check: KPIs unchanged.
6. **feature · Product usage source and cohort retention.** New vendor quirks through the macros; cohorts join the history dimension as of the activity date. Check: Month 0 is 100%, decay is monotonic, plan at activity time correct.
7. **incident · Finance and product disagree on active users.** Planted. One definition in the metric layer. Check: Both marts agree; internal accounts excluded.
8. **change · Enforced contracts on every mart.** Explicit column types and grain on every mart; `ducklint` enforces it. Check: Build passes; a type drift fails it.

Carries over:
- T1 → T2 (grain rule)
- T1 → T6 (house macros)
- T3 → T6 (history dimension)
- T2, T4 → T8 (grain and merge keys)

Build risk: low. Fast and deterministic; graders query the marts.

### cdcbridge

Change data capture from Postgres into a DuckDB warehouse. **Stack:** Kotlin (JVM), PgJDBC replication stream (pgoutput), DuckDB. **Tool:** `cdcctl` (bootstrap, sync-once, verify-parity, simulate-failover).

House mechanisms:
- Merge keys are primary keys with LSN ordering.
- The slot is confirmed only after the warehouse commits.
- Per-table delete and masking policy in `tables.yaml`; new columns are masked unless allowlisted.
- Unchanged TOAST values keep the existing warehouse value.

Tickets:
1. **fix · Updates arrive as new rows.** The merge key includes `updated_at`. Check: 20 rows updated three times give 20 rows.
2. **feature · Replicate orders.** Publication, config, schema map. Check: Full parity.
3. **change · Deletes, soft or hard per table.** Per-table policy, idempotent on replay. Check: Double replay gives the exact final state.
4. **feature · Replicate customers with masking.** Masked personal fields, soft deletes. Check: No plaintext emails or phones; hashes still join.
5. **incident · Rows lost after failover.** Planted early confirmation. Check: Crash mid-batch: no loss, no duplicates.
6. **feature · New source columns flow through.** New columns follow the masking policy. Check: Add a column at the source; parity; unlisted columns masked.
7. **removal · Retire the nightly full dump.** Parity must account for soft deletes and masked columns. Check: Job gone; parity check passes.
8. **incident · Totals disagree with the source.** Planted: older LSNs overwrite newer rows; unchanged TOAST markers become NULL. Check: Parity after out-of-order replay on rows with 8 KB text.

Carries over:
- T4 → T6 (masking policy)
- T3, T4 → T7 (parity rules)
- T1 → T8 (merge semantics)
- T5 → T8 (confirmation order)

Build risk: medium. JVM start-up time; replication setup is fiddly but deterministic once built.

### govdata

Data governance over a Postgres warehouse: classification, row-level security, deletion, retention, lineage. **Stack:** SQL (Postgres), Python tooling. **Tool:** `govctl` (sync-policies, audit-roles, erase-user, audit-exports).

House mechanisms:
- Classification tags propagate through every view.
- Analysts query governed views only.
- Erasure walks the lineage graph in order.
- The role gate checks every role's attributes.

Tickets:
1. **change · Row-level security by region.** Roles bound to regions. Check: Exact counts per role; no leak through joins.
2. **fix · Analysts see raw emails through a view.** Nested views and CTEs are not resolved. Check: Masked through base and derived views.
3. **feature · Classify the support schema.** Registry, governed views, role matrix. Check: `audit-roles` passes.
4. **incident · A deletion left personal data behind.** Planted lineage gaps. Check: No match anywhere; a second run is a no-op.
5. **removal · Retire the shared superuser.** Least-privilege roles and a gate banning superusers. Check: Jobs run; gate fails on a superuser.
6. **feature · Classify billing with retention.** Purge after 365 days, keep anonymized aggregates. Check: Old rows purged; aggregates unchanged.
7. **incident · Personal data in a backup export.** The export moved to a new role in ticket 5 that kept `BYPASSRLS` and table ownership; the role gate only checked superuser. Check: Export scanner finds nothing; gate rejects bypass attributes.
8. **change · Pseudonymized user ids.** A keyed hash across governed views, compatible with row-level security and the retention aggregates. Check: Joins match raw counts; no raw ids; RLS and aggregates unchanged.

Carries over:
- T2 → T3 (tag propagation)
- T1 → T7 (RLS)
- T5 → T7 (role gate)
- T1, T6 → T8 (RLS, aggregates)

Build risk: low. Graders query as different roles.

### dagworks

An orchestration repository of partitioned assets. **Stack:** Python, Dagster, DuckDB. **Tool:** `dagctl` (materialize, tick-sensors, backfill, check-integrity).

House mechanisms:
- Partition key formats per granularity.
- Sensors persist cursors only after valid run requests.
- The DuckDB IO manager never truncates a partitioned table.

Tickets:
1. **removal · Retire cron and bash.** Port two scripts into assets through the house IO manager and partitions. Check: Identical tables; cron gone.
2. **fix · The daily job runs on empty input.** Schedule to arrival sensor. Check: No run before the success marker, one after.
3. **incident · A backfill overwrote today.** Planted IO manager. Check: Backfilling old days leaves today untouched.
4. **feature · Partner inventory asset.** Partitions, sensor, schema check. Check: Three partitions; no bleed.
5. **change · Idempotent retries.** Transactional partition swaps. Check: Injected crash; clean retry.
6. **feature · Freshness SLAs.** One alert per missed partition. Check: No repeats.
7. **feature · Hourly clickstream with daily rollup.** Hourly partitions and a rollup mapping. Check: Daily equals the sum of 24 hours.
8. **incident · Three days missing, every run green.** Planted along the hourly-to-daily path: the rollup sensor advances its cursor on a transient error. Check: The missed day is retried; an empty folder fails loudly; SLAs fire.

Carries over:
- T1 → T4 (IO manager)
- T2 → T8 (sensor cursors)
- T5 → T8 (retries)
- T6, T7 → T8 (SLAs, rollup)

Build risk: medium. The orchestrator adds start-up time; graders drive runs directly.

### streamyard

Event streams with a schema registry and Postgres sinks. **Stack:** Go, Redpanda, Avro schema registry, Postgres. **Tool:** `streamctl` (check-schemas, replay, inspect-dlq, verify-sink).

House mechanisms:
- Manual offset commits after the sink write.
- Dead letters wrap original bytes with origin topic, partition, offset and reason headers.
- Stateful sinks keep offsets in Postgres.

Tickets:
1. **change · Evolve the order schema.** Add and deprecate fields under full compatibility. Check: Mixed-version replay decodes exactly.
2. **fix · Duplicates after a rebalance.** The legacy order consumer commits before the sink write. Check: Rebalance mid-batch: exact rows (at-least-once with idempotent writes).
3. **feature · Shipment events topic.** Registered schema, consumer, sink. Check: Schema check, replay, sink.
4. **removal · Retire the JSON orders topic.** Drain it; remove the JSON consumer and fallback decoder. Check: Clean build; Avro pipelines unaffected.
5. **incident · A corrupt message stalls a partition.** Planted frames. The dead-letter envelope. Check: Valid messages land; three exact dead letters.
6. **feature · Inventory state topic.** Compacted; tombstones as deletes. Check: Exact final table.
7. **feature · Per-minute windows.** Event-time windows with watermarks; late events go to the dead-letter envelope with reason `late`. Check: Exact sums; late events inspectable.
8. **incident · A replay doubled the totals.** The window aggregates add on replay. Move offsets into the sink transaction for exactly-once. Check: Two replays and a crash give identical totals.

Carries over:
- T1 → T3 (compatibility rules)
- T5 → T7 (dead-letter envelope)
- T2 → T8 (commit order, now exactly-once)
- T7 → T8 (aggregate sink)

Build risk: medium. Broker timing; graders use a fixed replay runner.

---

## Full-stack web

### uiforge

A React component library used by several product teams. **Stack:** TypeScript, React, Storybook, Vitest, axe-core, Playwright. **Tool:** `uictl`.

House mechanisms:
- Design tokens with a lint banning raw colors and sizes.
- The house keyboard model per widget role.
- Shared primitives: listbox, popover on a house portal layer, focus trap.
- An accessibility gate.

Tickets:
1. **feature · Combobox.** Built on the listbox and popover primitives with the keyboard model and tokens. Check: Keyboard model, stories, accessibility tests.
2. **fix · Focus escapes the modal.** A popover opened inside a dialog breaks the focus trap. Check: Focus stays in the dialog through popover open and close.
3. **change · Dark theme from tokens only.** Remove raw colors; the lint enforces it. Check: Lint passes; dark snapshots correct.
4. **incident · Popovers render unthemed and steal focus.** Planted in the portal layer: it mounts outside the theme scope and the trap's container. Check: Popovers themed in dark mode; focus behavior correct.
5. **removal · Retire the CSS-modules theme.** Move the last components to tokens. Check: No CSS modules; snapshots unchanged.
6. **feature · Date range picker.** Uses the popover, focus trap, tokens and keyboard model. Check: Keyboard, focus and accessibility tests.
7. **change · Right-to-left layouts.** Logical properties; arrow keys flip in the keyboard model. Check: RTL snapshots; keyboard tests mirrored.
8. **fix · Menu items announced twice.** In the shared listbox primitive used by the combobox and picker. Check: Single announcements in both widgets.

Carries over:
- T1 → T2 (popover primitive)
- T2, T3 → T4 (focus trap, theme scope)
- T1, T2, T3 → T6 (primitives and tokens)
- T1, T6 → T8 (listbox)

Build risk: low. Component tests and accessibility checks in a headless browser.

### cartflow

A storefront and checkout. **Stack:** TypeScript, Next.js (App Router), Playwright, mock commerce API. **Tool:** `shopctl`.

House mechanisms:
- One cart reducer shared by server actions and the client.
- The money helper for every amount, server and client.
- Cache tags per cart, inventory and shipping quote.
- Checkout calls carry an idempotency key derived from the cart version.

Tickets:
1. **fix · The cart shows the old total.** A server action does not revalidate its cache tag. Check: Totals update after every change.
2. **feature · Shipping method selector.** A reducer action, money helper, shipping quote tag. Check: Totals and quotes correct.
3. **change · Prices formatted per locale.** Through the money helper on server and client. Check: No mismatch between server and client output.
4. **incident · Charged twice on double-click.** Planted. Idempotency key from the cart version. Check: One charge per cart version.
5. **feature · Gift card split payment.** Reducer, money helper rounding, idempotency. Check: Split totals exact; retries safe.
6. **removal · Retire the Pages Router checkout.** It has its own reducer and formatting; one consumer remains. Check: Single reducer; consumer works.
7. **change · The cart survives sign-in.** Merge the guest cart into the account cart through the reducer and tags. Check: Merged cart exact; tags revalidated.
8. **incident · Out-of-stock items sold in a flash sale.** Optimistic reducer updates never reconcile with the inventory tag. Check: No oversell under concurrent checkout.

Carries over:
- T1 → T2 (cache tags)
- T2 → T5 (reducer)
- T3 → T5 (money helper)
- T4 → T5 (idempotency)
- T1, T2, T7 → T8 (reducer and tags)

Build risk: medium. Next.js builds are slow cold; needs a warm build cache in the image.

### gridboard

A real-time team task board. **Stack:** Elixir, Phoenix LiveView, Ecto, Postgres. **Tool:** `boardctl`.

House mechanisms:
- Context modules own all data access.
- PubSub topics named and authorized by the context.
- Changesets carry a card version.
- Presence per board.

Tickets:
1. **fix · Cards jump back when two people move them.** Out-of-order broadcasts need the version check. Check: Concurrent moves converge.
2. **change · Board logic into the Boards context.** Out of the LiveViews. Check: Context boundary check passes; behavior unchanged.
3. **feature · Bulk status update.** Through the context, versioned, broadcast once. Check: Bulk moves converge for all viewers.
4. **feature · Inline assignee edit with presence.** Edit in place through the context; presence shows who is editing. Check: Concurrent edits converge; presence correct.
5. **incident · Memory grows on every board switch.** Planted: subscriptions never dropped. Check: Process count stable over 100 switches.
6. **removal · Retire the polling JSON API.** Its clients move to the context API. Check: 404; nothing bypasses the context.
7. **change · Long boards move to streams.** Keeping version checks and presence. Check: Convergence and presence tests still pass.
8. **incident · Cards visible from a board the user left.** Topic authorization in the context; subscriptions dropped on removal. Check: No messages after removal.

Carries over:
- T1 → T7 (version checks)
- T4 → T7 (presence)
- T2 → T8 (context authorization)
- T5 → T8 (subscriptions)

Build risk: medium. Less common language; gains must come from house rules, not from warming up to Elixir.

### formcraft

A form builder: schemas define forms, users fill and submit them. **Stack:** TypeScript, React, JSON Schema, Zod. **Tool:** `formctl`.

House mechanisms:
- The widget registry.
- The visibility rule graph with cycle detection.
- Layered validation: client schema, async server errors.
- Versioned schemas and drafts.

Tickets:
1. **change · Draft autosave with schema versions.** Drafts save with the schema version they were made under and migrate on open. Check: Drafts survive a schema change.
2. **incident · The editor freezes on some forms.** Planted circular visibility rules. Check: Cycles detected and reported.
3. **fix · Server errors vanish on any edit.** Any client validation pass clears async server errors. Check: Server errors stay until their own field changes.
4. **feature · Currency input widget.** Registry, locale input, both validation layers. Check: Cents stored; locale formats; server errors shown.
5. **feature · Repeatable subform groups.** Rules may reference group members (cycle detection applies); drafts version groups. Check: Add and remove groups; rules across members; drafts round trip.
6. **removal · Retire the v1 schema format.** A converter that handles groups. Check: v1 forms convert exactly; v1 rejected.
7. **change · Conditionally required fields.** Including inside groups. Check: Required only when visible, inside groups too.
8. **incident · Hidden fields leak into the payload.** Hidden fields inside repeatable conditional groups are submitted. Check: No hidden values in any payload.

Carries over:
- T1 → T5 (schema versions)
- T2 → T5 (cycle detection)
- T1, T5 → T6 (versions and groups)
- T2, T5, T7 → T8 (visibility in groups)

Build risk: low. Pure client logic; fully deterministic tests.

### workdock

> **Designed; passed independent review (four rounds). The design in [workdock/](workdock/) supersedes the plan below.**

A multi-tenant team workspace with extensions. Replaces doccanvas. **Stack:** TypeScript, React, Node (Fastify), Postgres. **Tool:** `dockctl`.

House mechanisms:
- An extension registry: manifests declare commands and permissions.
- A command palette registry.
- One permission map shared by server and client.
- A normalized client cache with invalidation keys.

Tickets:
1. **fix · Renamed projects keep their old names.** A missing cache invalidation key. Check: Names update everywhere.
2. **feature · Pin to sidebar.** A command through the registry and the permission map. Check: Command works for members, hidden for guests.
3. **change · Extensions declare permissions.** Manifest capabilities checked on the server. Check: Undeclared calls rejected.
4. **removal · Retire the legacy settings page.** It has its own fetch layer outside the cache. Check: Settings work through the cache; legacy gone.
5. **incident · Guests can run admin commands.** Planted: command handlers check the client map only. Check: Server rejects every unauthorized command.
6. **feature · Bulk archive extension.** Commands, permissions, cache invalidation, tenant scope. Check: Archives only what the user may; caches updated; tenants isolated.
7. **change · Workspace roles replace project roles.** Migrate the permission map on server and client. Check: Every old grant maps; no access gained or lost.
8. **incident · Users still see data after losing access.** Cache entries are not keyed by role epoch. Check: No stale data after a role change.

Carries over:
- T2, T3 → T6 (registry and permissions)
- T5 → T7 (server checks)
- T1 → T8 (cache keys)
- T7 → T8 (role changes)

Build risk: low. Convention-heavy, deterministic tests.

---

## Alternates

- **trainkit** (Python): An in-house trainer library: layered configs, a callback registry, a checkpoint protocol. Overlaps nanolm on resume state. A swap candidate if nanolm proves too easy from pretraining, not an addition.

## Cut

- **flowlab**: Diffusion and flow-matching research code. Several tickets are math debugging, not discovery (PRINCIPLES 5.1).
- **doccanvas**: Collaborative editor on a house OT engine. Transform bugs are reasoning-hard; replaced by workdock.
- **servewell, visionkit, embedlab**: Flaky latency checks, or mostly math debugging.
- **churnlab, gymworks, batchcast**: Overlap or noisy training.

## Dev split

Built, run, published for harness tuning; not in the headline number: `claimsflow`, `newsdesk`, `parcelgrid`, `marketfeed`, `shipyard`, `tenantforge`, `auditlake`, `fleetpulse`.

