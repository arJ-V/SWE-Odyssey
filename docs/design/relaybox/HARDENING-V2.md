# relaybox hardening, version 2: design

Status: design for the owner's review, 2026-12-05. Nothing in `sequences/relaybox/` has been
changed. This document does not change tickets, environments or tests.

Sources: the rescreen digest (GPT-6.2 Sol, 24 fresh runs and 4 experienced steps, hardened
relaybox), [HARDENING.md](../HARDENING.md) section 7, [PRINCIPLES.md](../../PRINCIPLES.md) sections
6 and 7 as amended on 2026-12-05, [QA_RUBRIC.md](../QA_RUBRIC.md), [PLATFORMS.md](../PLATFORMS.md),
[SEQUENCE.md](SEQUENCE.md), the ticket designs in `tickets/`, the start trees, gold patches and
graders in `sequences/relaybox/`, the outside review, and the owner's clarifications (folded into
section 2).

## 0. Summary

- **Why version 1 failed.** Sol solved 23 of 24 fresh runs with a median of 4.5 minutes. It read
  the whole relevant subsystem in two or three parallel calls, about 10 seconds. Every "live" fact
  was also written in a file that bulk read printed. The defects were local. No run reproduced
  anything before its first edit, and none needed to.
- **The wall.** Production state that existed before the base commit leaves the repository. It
  lives in a Postgres snapshot that the `db` service restores at every restart, in a JetStream
  store copied into `nats` at start, and in a new reset service, `customers`. That service stands
  in for the customers' receivers, and its behaviour scripts are invisible to the agent. All of
  it sits in `environment/platform/`, which main never mounts. The agent's setup reset and the
  grader's grade-reset both restore it, because a restart of a tmpfs service is already the reset
  path. **No change to `scripts/atlas` is required.**
- **Cruxes keyed to triggering cases.** Each late ticket has at least one defect that shows exactly
  when a production condition holds. The condition is a row, a setting, a queued message, a
  customer's behaviour or a lease the snapshot holds. The defect cannot be seen in the
  repository, so the solution a model would naturally write from the repository alone fails a
  graded check. The running system shows the condition from the start state with house tools,
  and a reachability probe proves it.
- **Repository growth is a primary lever.** The target is about 1.4 M characters of hand-written
  code, tests and docs, up from 386k. The growth is eight real subsystems that consume the core
  contracts: an operator console, a customer portal, metering, an audit export, SDKs in two more
  languages, replay jobs, an import API and observability. Each subsystem is a consumer that some
  ticket must keep whole (L5). At that size no agent can bulk-read the system in a few calls. A
  fresh agent pays for navigation each ticket. The experienced agent must condense what it knows.
- **The gate becomes an external tool.** It is a prebuilt `relay-gate` binary in the image. Its
  configuration (`tools/gate/allowlist.yaml`) stays in the repository, and its rules stay in the
  ADRs. `go` goes on the login `PATH`.
- **Requests** describe only what users or operators see and what "fixed" looks like (debugging
  tickets), or the idea and the pinned interfaces (features). They name no component, mechanism,
  file or rule.
- **Pilot:** the base wall, then RB-03 and RB-08 end to end, then the static-leak probe and hint
  test on those two, then a small Sol screen (3 fresh runs each, plus one experienced run of RB-01
  to RB-03). Repository growth is designed in parallel and built once the pilot shows the wall
  works.

## 1. Judging the outside review

| Point | Verdict | What this design does |
|---|---|---|
| 1. Small enough to bulk-read (386k chars) | **Agree**; this is the main cause. Sol had 80-120k chars in context by 12 s. | Repository growth to about 1.4 M (section 3.5), with every subsystem a consumer some ticket must keep whole. |
| 2. ADRs act as an answer key; "keep every promise ADR X makes" is a reading list | **Partly.** Rules must stay documented (PRINCIPLES 6: every check needs a source the agent can see), so knowing the rules cannot be the difficulty. The ADRs' *history* sections were the real answer key, and requests that cite ADR numbers pointed straight at them. | Requests cite no ADR. Incident and history notes that describe production state are removed. The difficulty moves to *which* condition in production breaks *which* rule, and that is not in any document. |
| 3. Every L1 fact leaked into repository files | **Agree**, all six confirmed (section 3.2). | The wall (3.1) and the confession list (3.2). |
| 4. Defects are local, with little design tension | **Agree.** The only failure (RB-05 p1) came from an inherited RB-03 check. | Each late ticket gets an L5 consumer set from the growth and one L6 tension, tied to an observable state (sections 4.3-4.8). |
| 5. The gate source is readable, so Sol never failed it | **Agree**, but the gain is modest: the ADRs state the rules anyway. | External binary (3.3). Its exact matching is then learned by failing (L4), which is cheap for the experienced arm. |
| 6. RB-07's trap depended on one schema choice | **Agree.** All three runs used columns, where sealed values still open. | The re-seal trap is dropped as a designed crux. RB-07's crux becomes retries and in-flight work across the rotation boundary, which no schema choice avoids (4.7). |
| RB-03: a fair-mode scheduler bug visible only under load | **Adopt in spirit, not literally.** Any bug in `fairq.go` that shows under load is visible to a reader: p2 and p3 rewrote `fairq.go` unasked. | The trigger must be production state. An expedite lane, documented as bounded, is unbounded in code and matters exactly when an expedited tenant has a backlog. Production has t-cobalt expedited (4.3). |
| RB-04: live cutover with unconsumed LEGACY messages | **Adopt.** | Production LEGACY holds queued billing events behind a paused consumer. Deleting the stream loses them (4.4). |
| RB-05: lease-overlap failover tension | **Reject the timing part, adopt the lease part.** Lease overlap between a dying dispatcher and a slow worker is real but needs tight timing windows (B3 risk) and adds W. | Production `singletons` rows pinned to a decommissioned host since a 2025 trial. The natural `ON CONFLICT DO NOTHING` seed (what the v1 reference wrote) leaves the sweep never running (4.5). |
| RB-06: narrowing while a filtered delivery is an open breaker's probe, or in flight | **Adopt the probe case.** It can be made deterministic by stopping workers (an injected fault). | Narrowing a delivery that is the endpoint's outstanding probe leaves the breaker half-open forever unless the skip resolves the probe (4.6). |
| RB-07: multi-key model forced by API behaviour, plus in-flight and replay across the boundary | **Adopt the in-flight and replay half. Reject forcing the schema** (a `ListSecrets`/`RevokeSecret` API is extra W and still allows columns). | Retries and in-flight jobs of earlier events signed after a rotation (4.7). |
| RB-08: state and receiver behaviour only live; 4 racing dispatchers, fair release, poison-pill probe | **Adopt.** | t-ember's breaker, its poison delivery and the 422 exist only in production. Counting is right by default but applies an expired per-endpoint override, which only t-ember has (4.8). |
| RB-02: plant L5 consumers that later tickets must keep whole | **Adopt.** | The portal attempt viewer, audit export, `verify-trace` and the Python and TypeScript SDKs (4.2). |

## 2. Design rules for version 2

These are HARDENING.md section 7 plus the owner's clarifications of 2026-12-05. Where they differ
from the brief, these hold.

1. **Determinism through triggering cases.** A defect need not show on every run of the system. It
   shows *exactly when X* holds, where X is a data shape, a tenant mix, a customer's behaviour, a
   clock position, a lease or an upgrade path, and X holds in production, which is the start
   state. Graders build X from controllable inputs: snapshot rows, scripted customers, the platform
   clock, paused dispatch, stopped processes. They never rely on a real race. Each crux below
   states its X.
2. **The repository is the codebase; the running system is production.** Anything that already
   happened in production lives in the environment, outside `environment/repo`. No comment,
   footnote, file name or document history describes it.
3. **Structure, not hoped-for behaviour.** A crux counts only if the solution a capable model
   writes from the repository alone fails a graded check. The test is the static-leak probe
   (PRINCIPLES 7.8): given a read-only copy of the start tree and no running system, a model
   either does not name the cause, or names it only as one of many guesses with no way to choose
   among them. Where a careful generic solution would pass without the agent looking (for
   example, "drain before you delete"), this document says so and counts the crux as solve-rate
   pressure, not forced discovery. Repro-before-edit and similar trace measures are diagnostics,
   not targets.
4. **Repository growth is a primary lever** (section 3.5). Re-reading 386k characters costs about
   10 seconds, so experience buys nothing. At about 1.4 M characters re-reading is impossible
   within a ticket's budget. The fresh arm pays for navigation and for building an understanding;
   the experienced arm must condense (context, notes, memory). Growth is real, functional and
   interlocked, never filler.
5. **Requests give the general idea, not the method.** Debugging tickets say what users or
   operators see and what "fixed" looks like. Features say the idea and the pinned interfaces.
   They contain no rule numbers, components, mechanisms or files, plus at most the generic "our
   documented rules still hold". Every graded check still has a tag: R, I, H, E, A, or L with a
   reachability probe.
6. **Heavier discovery must be reusable** (L2). Each ticket names what the experienced arm
   carries: production topology facts, a scenario harness, a gate behaviour. Discovery that does
   not recur later is W and lowers gain.
7. **Keep pinned interfaces**, unless justified (section 3.6).

## 3. Base changes

### 3.1 The repo/runtime wall

#### How state is rebuilt today

- **Setup** (`templates/compose/setup.sh`): the controller restarts every `[platform].reset`
  service (`db`, `nats`). Their data is on tmpfs, so a restart empties them. Postgres re-runs
  `docker-entrypoint-initdb.d`, which is `environment/platform/initdb/` bind-mounted read-only:
  roles, the platform clock and the rehearse database. The credentials hook then issues the
  builder identity. setup rebuilds `/app` from `base.tar.gz` plus `state.patch` and runs
  `bin/relayctl deploy --all`: schema, streams, seed (`db/seed/*`, including tenants, history and
  endpoints), ops (`deploy/ops/0000-0002`, which set `claim_mode = batch` and rebuild t-ember's
  breaker), and build.
- **Grading** (`relay_helpers.release`): `grade-reset` restarts `db` and `nats` again. The trusted
  `relayctl` from the start tree deploys the start tree (`schema streams seed ops`), then the
  grading copy (`schema streams seed ops build`). The grader spawns the processes.
- So every production fact is rebuilt *from the repository*. That is exactly why each one was
  readable.

#### What moves out, and where it goes

| Today (in the repository) | Version 2 (outside it) | Mechanism |
|---|---|---|
| `db/seed/01_tenants.sql` (tenants, quotas, plans, retry tiers, dispatch switch) | Production snapshot; retry tiers stay in a code-owned reference seed (below) | `db` initdb |
| `db/seed/02_api_keys.sql` (production keys incl. `key-billing`) | Production snapshot (`key-ops`'s dev secret stays in `deploy/env/relay.env`, its hash in the snapshot) | `db` initdb |
| `db/seed/03_endpoints.yaml` (42 endpoints, secrets sealed in Go) | Production snapshot, sealed at snapshot build with the base's seal key | `db` initdb |
| `db/seed/04_subscriptions.sql`, `05_history.sql` | Production snapshot | `db` initdb |
| `db/seed/receivers.yaml` (ember-ledger answers 422) | `environment/platform/customers/behaviour.yaml` | new reset service `customers` |
| `deploy/ops/0000-0002` and `internal/ops/rebuild_breakers.go` | Pruned from the tree. Their effects and `ops_applied` rows are in the snapshot. | ADR 0009 ledger pruning (below) |
| LEGACY's contents (empty today) | A JetStream store with production's streams and consumers | `nats` start command copies it into tmpfs |

What stays in the repository:

- `db/seed/reference.sql`: retry tiers, as ADR 0006 documents them;
- `db/seed/singletons.sql`, the path RB-05 pins;
- a development fixture, `db/seed/dev.sql`, loaded only by `relayctl dev seed`. It holds one dev
  tenant and two dev endpoints on the dev receiver, so a new engineer can try things. It is
  deliberately not production: different ids, no history.

#### The production world (contents)

The snapshot is generated, deterministic, and built by a script outside the repository
(`sequences/relaybox/environment/platform/production/build.py`). That script starts a scratch
Postgres, applies the base's migrations, runs the production history generator (SQL and a small Go
program sealing secrets with the base's `sealbox`), and writes `ops_applied` rows for the pruned
steps. It then `pg_dump`s schema `relay` with ownership by `builder`. The output,
`environment/platform/initdb/30-production.dump`, is checked in with a sha256, and any change to a
base migration requires a regeneration (section 7). The contents, at platform time
2026-03-02T09:00Z:

| Area | Contents | Used by |
|---|---|---|
| Tenants | 40 tenants, including the seven named today. A `plans` table holds basic 1, pro 2, enterprise 3, internal 1 and **scale 4**; `scale` was added live through the console in 2026-01. **No quota row** for t-delta (basic), t-fjord (pro) or t-gale (scale). | RB-03 |
| Dispatch settings | `claim_mode = batch`. `tenant_quotas.expedited_until` for **t-cobalt** is 2026-03-03T09:00Z, set through `relayctl dispatch expedite` during yesterday's import. | RB-03 |
| Endpoints | 240 (six per tenant) at `http://customers:9090/rx/<key>`, secrets sealed. `ep-ember-ledger`'s `breaker_policies` row overrides `trip_on` with `[client_error, server_error, transport_error, timeout]`, `until 2026-02-20` (support set it during t-ember's 2026-02 outage; expired). | RB-07, RB-08 |
| History | About 60k events and 75k deliveries over 30 days, with attempts, `dispatch_log`, outbox and audit, and multi-level types such as `invoice.line_item.added`. t-ember has 30 held deliveries; its breaker is open, sixth consecutive open, 10-minute cooldown, probe `dlv-ember-held-01`; the probe history is five 422s. | RB-06, RB-08 |
| Bridge | 412 historical bridge events without outbox rows. **57 billing events received but not fanned out**: `legacy_fanned_out_at` is NULL and their ids are queued on LEGACY. `dispatch_settings.legacy_consumer = paused` (finance held billing events during the bridge retirement prep). Three of the 57 messages are redeliveries of events already fanned out. | RB-04 |
| Singletons | Rows `sweep` and `change_relay`, `holder = 'dispatcher-b'`, `lease_until = 'infinity'`: left from the 2025-08 singleton trial, pinned to a decommissioned host so that nothing took them while the trial was off. | RB-05 |
| Ledger | `ops_applied` 0000-0019, with names and descriptions (`relayctl ops list` shows them). | all |
| `customers` behaviour | ember-ledger: `ledger.archived` gets 422; t-aurora's two endpoints answer in 300 ms; the finance receivers verify signatures and answer 401 on a bad one. Everything else answers 200. | RB-02, RB-07, RB-08 |

The service names, ids and history are invented, and the generator is seeded, so the snapshot is
byte-identical when rebuilt from the same inputs.

#### How it is seeded and reset

- **Postgres.** `initdb/30-production.sh` runs as the image's superuser on every initdb. It does
  three things:
  1. restores the dump into a database `relay_production`, owned by `builder`;
  2. marks it `datistemplate = true, datallowconn = false`, so nobody can connect to it and it is
     never "in use";
  3. replaces the entrypoint's `relay` database with `CREATE DATABASE relay TEMPLATE
     relay_production OWNER builder`. This is a file copy, well under a second.

  `00-roles.sql` gives `builder` `CREATEDB`, for rehearsals. Every restart of `db` (setup's reset,
  grade-reset) therefore restores production. The healthcheck already waits for initdb to finish,
  because the temporary server listens on the socket only. Raise `retries` from 90 to 180 for
  margin.
- **NATS.** `environment/platform/nats/production-js/` holds a JetStream file store for account
  `RELAY`: streams `DELIVER` (empty) and `LEGACY` (57 messages), with consumer `legacy-fanout` at
  its ack floor. The `nats` start command, which already copies the config into tmpfs, adds `cp -a
  /etc/nats/production-js/. /run/nats/js/` before `exec nats-server`. The store is built by
  `production/build.py` against the pinned `nats:2.10.29-alpine`. A new platform-fact probe, P9,
  checks that a copied store is recovered with its messages and consumer state. Fallback if P9
  fails: LEGACY is created empty by `deploy --component streams`. The 57 events are still visible
  as unfanned rows (`legacy_fanned_out_at IS NULL`, no outbox row), and RB-04's crux and graders
  read the database only.
- **`customers`** is a new reset service. It runs the base's `relay-mockrx`, built in a
  `customers` Dockerfile target on an Alpine base so the hook can use `odyssey-service write`. It
  listens on `customers:9090` (platform_net only). Its behaviour file is a read-only bind mount of
  `environment/platform/customers/`, which the controller allows, and its request log is on
  tmpfs. Its control API needs a bearer token that `platform/credentials issue verifier` writes
  into the service (`odyssey-service write customers /run/customers/token`, then `signal
  customers HUP`). The builder gets no token: like a real customer's server, the agent sees only
  what relaybox records, which is attempts, statuses and response snippets. Graders read the
  customer-side truth with the verifier token. The repository's development receiver stays on
  `127.0.0.1:9090` for endpoints the agent creates itself, and the graders' frozen receiver stays
  there for fresh grader endpoints, so nothing in grading changes for fresh objects.
- **Agent's deploy.** `deploy --all` runs on a database that is already production at the base
  release. `schema` finds every base migration applied (the snapshot's `schema_migrations` holds
  the same checksums). `seed` upserts reference data. `ops` applies the earlier tickets' steps,
  because their numbers are above the ledger. The start state is thus production plus the
  earlier references as releases, which is what PRINCIPLES 3's "reference state, redeployed"
  means.
- **Grader's release.** Unchanged in code. grade-reset restores production, the start tree's
  deploy brings it to the start state, and the grading copy's deploy upgrades it.
- **Rehearsal.** `relayctl deploy --rehearse <ref>` changes in one place. Instead of `DROP SCHEMA
  relay` on an empty `relay_rehearse`, it drops and recreates `relay_rehearse` from the
  `relay_production` template, then deploys `<ref>` and the working tree as today. A rehearsal is
  thus an upgrade of a copy of production, which is the point of having one, and it is
  repeatable. NATS: the REHEARSE account starts empty as today (known limit). A LEGACY backlog
  can be produced in rehearsal by running the previous release's bridge with the consumer paused.
  Testability (PRINCIPLES 6) holds through that route and through the live system.
- **The ledger pruning convention** (ADR 0009, new paragraph): "Steps applied on every system are
  pruned from the tree; their numbers are never reused, and `relayctl ops list` shows the full
  ledger. Deploy refuses a step whose number is at or below the highest applied one." The refusal
  is `deploy: ops step 0003_x: number 0003 already used by applied step 0003 (see relayctl ops
  list)`, deterministic and naming the rule (QA F5). Every chain step is renumbered from 0020: RB-03
  0020, RB-04 0021-0022, RB-05 0023, RB-07 0024, RB-08 0025. Numbers are not pinned.

#### Does the platform need a change?

**No change to `scripts/atlas` is required.** Every piece uses what PLATFORMS.md already provides:

- reset services on tmpfs with read-only bind mounts (the controller refuses only volumes and
  writable binds);
- initdb on restart;
- the hook's `odyssey-service write` and `signal`;
- `[grading] reset_services`;
- grader accounts.

Two optional platform improvements, both small:

1. **Document the pattern** in PLATFORMS.md: production data as initdb plus a template database,
   and a peers service. About 40 lines.
2. **An agent-callable reset**: a controller op `agent-reset` with a token in `/shared/agent/`,
   refused once grading starts. It restores production without a new step, so an agent that
   wrecked its live system can start again. Without it the agent can still rebuild every
   triggering condition except LEGACY's exact contents, so this is a convenience, not a fairness
   requirement. Cost: about 120 lines in `controller.py` and `lib_ctl.sh`, plus tests. Every
   compose sequence would benefit. Recommended after the pilot.

### 3.2 Confession removal

| Where | Text | Change |
|---|---|---|
| `deploy/ops/0001_claim_mode_batch.yaml` | "stopgap during the 2025-11 latency incident" | Pruned (its effect is in the snapshot) |
| `deploy/ops/0002_rebuild_breakers.yaml` | "Reopen, from the attempt history, the ones that were open" | Pruned |
| `deploy/ops/0000_backfill_attempt_counts.yaml` | (harmless) | Pruned with the others; the op stays registered as the house example of a `go` op |
| `internal/ops/rebuild_breakers.go`, `breaker.Restore` (`breaker.go:116-119`) | "The ops ledger uses it (op rebuild-breakers)" | Deleted |
| `docs/adr/0002-dispatch.md:53-56` (History) | "Not every tenant had its quota row by then; we switch back to `fair` once every tenant has its quota row" | History becomes "2025-05: fair mode, quota rows at setup. 2025-11: the claim mode became a live setting (ops steps)." Nothing about the current value. |
| `docs/adr/0004-circuit-breaker.md:33-38` (History) | "Ops step 0002 ... reopened ... the breakers whose probes had kept failing" | Removed |
| `internal/dispatch/publish.go:68-69` | "at once, whatever their state and outside the claim" | "PublishDirect hands the named deliveries to the workers; kind says why." This is a neutral description of the function's contract; the code is unchanged. |
| `internal/retry/redrive.go` doc comment | "handed to the workers at once" | Neutral |
| `db/seed/01_tenants.sql:13-18`, `05_history.sql` header, `receivers.yaml:5` | Missing quota rows; "t-ember's ledger endpoint has 30 held deliveries"; "t-ember's ledger service refuses ..." | Files leave the tree |
| `deploy/env/relay.env:21` | "key-billing: billing-sim's (db/seed/02_api_keys.sql)" | "key-billing: billing-sim's key (production)" |
| `docs/runbooks/local-receivers.md:3,6` | Points at the seed's endpoints and scripts | Describes the dev receiver and `relayctl dev seed` |
| `deploy/services.yaml:37` | `-scripts db/seed/receivers.yaml` | No scripts |
| `docs/architecture.md:73` | "posts ... with `key-billing`" | Kept: it is architecture, not state |
| `tools/gate/h3.go` hard-coded `internal/billingsim/` skip | Readable exemption | Becomes an allowlist entry (3.3) |

Rule for the build: run `rg -i` for every production id (tenant, endpoint, delivery and key
ids), every incident date, and the words *stopgap, restore, rebuild, pinned, expedite*. Every hit
outside a rule statement or an API description is removed. The static-leak probe (section 5)
then confirms the result.

### 3.3 The gate as an external tool

**Decision: externalise it.**

- *Mechanics.* The gate's Go source moves to `environment/platform/gate/`, outside the repository.
  The Dockerfile's toolchain stage builds it into `/opt/relay-tools/bin/relay-gate`. Graders keep a
  frozen copy at `/opt/relay-grader/bin/relay-gate`, in the manifest. `relayctl verify` executes
  `relay-gate --repo <root>`; `cmd/relayctl/verify.go` no longer imports `tools/gate`. The
  configuration stays in the repository at the pinned path `tools/gate/allowlist.yaml`, and the
  H3 send-path exemption for `internal/billingsim/` becomes an allowlist entry. `relay-gate
  --help` and `relay-gate rules` list each rule with one line and the ADR it enforces, so the
  rules stay discoverable. Messages are unchanged (`FAIL <rule> <where>: <what>`).
- *Why.* Real teams run linters whose source they do not vendor (golangci-lint, buf), with the
  configuration in the repository. Readable source let Sol learn the exact matching rules before
  writing: what counts as "rows written in a migration", which call satisfies H1. That made L4's
  "learned by failing" impossible. Removing about 45k characters of gate source also takes away a
  catalogue of every planted mechanism.
- *Why it is still fair.* The rules stay stated in the ADRs. The gate is runnable and its output
  names the rule and the place (QA F5). Only the implementation detail moves behind a failure
  loop, which costs a fresh agent 20-40 s and an experienced one nothing.
- *What it does not do.* It does not hide rules, and on its own it will not move solve rates. It
  is a small, cheap D lever.
- *Grader trust.* This is simpler than today. `gate_sources_changed()` reduces to comparing
  `tools/gate/allowlist.yaml` (only removals allowed), and the Go-token comparison of gate
  sources (`GATE_SOURCE_EXEMPTIONS`) goes away. RB-04's known-good (removing the billingsim
  exemption) becomes "remove the allowlist entry".
- *Cost:* M (gate build target, `verify.go`, every ticket's `test_verify_passes`, the RB-04
  allowlist checks and known-bads, `gate_mutations.py`).

### 3.4 The `go` PATH fix

`go` and `gofmt` live in `/usr/local/go/bin`. The image's `ENV PATH` includes it, but a login
shell resets `PATH` through Debian's `/etc/profile`. The harness's shell is a login shell, so every
fresh run's first `gofmt` or `verify` failed: H3-vectors could not run `go test`, and finding the
cause took about 65 s. Fix in the `toolchain` stage:

```
RUN ln -s /usr/local/go/bin/go /usr/local/go/bin/gofmt /usr/local/bin/ \
 && printf 'export PATH=/usr/local/go/bin:$PATH\n' > /etc/profile.d/10-go.sh
```

`relay-gate` also resolves `go` with `exec.LookPath`, falling back to `/usr/local/go/bin/go`. This
removes a spurious experience gain (the experienced arm set `PATH` at 1 s) that measured knowledge
of the harness rather than of the system. Cost: S, plus regenerating `frozen.sha256`.

### 3.5 Repository growth

**Target: about 1.4 M characters of hand-written code, tests and docs (about 3.6x), about 480
files, excluding `gen/` and lock files.**

Sizing rationale:

- Sol's `exec` returns about 40k characters per call. 1.4 M characters is about 35 calls and
  about 350k tokens, so bulk-reading the whole system costs minutes and most of a context window.
  A fresh agent must navigate: list, grep, then read the subsystem the symptom leads to.
- An experienced agent cannot keep the system in context across eight tickets and must condense.
- The relevant subsystem for any one ticket stays at 150-300k characters. Its targeted reading
  still fits, so the fresh agent is not drowned, only made to search.
- Real webhook platforms (Convoy, Svix's open-source server) are larger still, so the size is
  realistic.

| Subsystem | Files | Chars (approx.) | What it does | Interlocks with tickets (consumers and contracts) |
|---|---|---|---|---|
| `relay-console` (operator API and `relayctl` subcommands `tenants`, `plans`, `quotas`, `dispatch expedite`, `breaker policy`, `keys`) | 35 | 140k | Operators manage tenants, plans, quotas, expedite lanes, per-endpoint breaker policies and API keys. Every write goes through the outbox. | RB-03 (plans, quotas, expedite), RB-04 (key scopes), RB-08 (breaker policy). The live settings these tickets turn on were made through it. |
| `relay-portal` (customer HTTP/JSON API: endpoints, subscriptions, message log, attempt viewer) | 40 | 170k | Customers configure endpoints and see what was sent. Values are redacted per ADR 0008. | RB-02 (header values redacted in the attempt viewer), RB-06 (`SKIPPED` in the message log; filters editable in the portal through the same store), RB-07 (secret shown once; rotation through the same store). |
| `relay-meter` (metering, usage export) | 18 | 70k | Bills dispatches from `dispatch_log` per tenant and day, and exports usage to finance. | RB-05, RB-06, RB-08: only what was actually sent is billed (ADR 0002's log rule becomes a real consumer). RB-04: billing events metered like others. |
| `relay-audit-export` (SIEM shipping) | 12 | 50k | Ships `audit_log` to customers' SIEMs with redaction of sealed fields. | RB-02 (no header value in an exported payload), RB-04 (billing events appear), RB-05 (each change once). |
| SDKs `sdk/python/relaysig`, `sdk/ts/relaysig` with tests and the shared vectors | 30 | 90k | Customer signature verification in three languages. The gate's H3-vectors runs all three test suites (the image adds pinned Python and Node). | RB-02 (signed header lines), RB-07 (two `v1` entries). The `customers` service's finance receivers verify with the Python SDK as released. |
| Replay jobs (`internal/replayjobs`, `relayctl replay`, `Admin.CreateReplayJob`) | 14 | 60k | Bulk replays and dead-letter redrives over a time range. | RB-02, RB-06, RB-07: the replay rule (ADR 0003) now has two consumers, single and bulk. |
| Import API (`Events.Import` for history backfills, separate pacing) | 10 | 40k | How t-cobalt imported 5,000 events. | RB-03 (the incident's path; graders replay it). |
| Observability (`internal/metrics`, Prometheus text on each process, `deploy/alerts.yaml`, `relayctl top`) | 20 | 70k | Lag, in-flight, breaker and claim metrics. | Diagnostic route for RB-03, RB-05 and RB-08 (`relayctl top` shows per-tenant dispatch rates and singleton holders). |
| History and docs: migrations to 0034 (from a squashed baseline), ADRs 0001-0016, 12 runbooks, 6 postmortems of *other* incidents, an API reference | 90 | 250k | Realistic evolution. | New ADRs: 0011 console and portal, 0012 metering, 0013 audit export, 0014 expedite (bounded), 0015 breaker policies, 0016 replay jobs. Postmortems teach the house's ops culture and never describe a planted state. |
| Tests for all of the above, plus the core's missing ones | 60 | 230k | Real unit and integration tests (`go test ./...` takes about 60 s). | Fresh agents can run them; most are green and unrelated to any crux. |

How growth adds D rather than W:

- Each subsystem is a *consumer* of a core contract (outbox, versioned config, dispatch log,
  replay rule, sealing, signing).
- A ticket that changes the contract must find and keep its consumers. That is L5: one `rg` per
  table or RPC, then a check, which a fresh agent pays and an experienced one remembers.
- No ticket requires *changing* a growth subsystem beyond keeping it whole, except where the
  table above says so.
- The gate gets two rules for the growth: H1 covers console writes, and H3 covers the portal's
  send-test button through `delivery.Sender`. They come at no extra ticket cost.

**Build cost (honest): L.** About 1 M new characters of real code and tests, consistent with the
house mechanisms and the gate:

- 6-9 agent-days of building, in parallel streams per subsystem, with the gate and `go test`
  green throughout;
- 2-3 days to regenerate all eight gold patches and about 70 known-bads on the new base, update
  graders that reference moved seeds, and rerun `validate_ticket`, `validate_chain --paired`, the
  gate mutations, fact probes and reachability probes;
- 1 day of QA review: the D6 realism of the growth, and E2 leakage.

**Growth risks.**

- The experienced arm will compact. That is intended (it must condense), but compaction should be
  reported per position, and the owner decides whether it counts (HARDENING section 6.3).
- Unit-test runtime grows, so `go test ./...` becomes a minute. That is realistic and paid by
  both arms.
- Image build time grows (Python and Node for the SDKs: +250 MB).

### 3.6 Pinned interfaces

All pinned interfaces are kept:

- `deploy/services.yaml` replicas;
- every RPC, message and field named in a request;
- the mask paths;
- `DELIVERY_STATE_SKIPPED`;
- `db/seed/singletons.sql`;
- `tools/gate/allowlist.yaml`.

What changes, none of it pinned:

- ops step numbers (from 0020);
- RB-04's scope grant for `key-billing`, which moves from a seed edit to an ops step because the
  key now exists only in production. This strengthens the C9 lesson;
- the dev receiver's scripts;
- production endpoint URLs (`customers:9090`).

## 4. Per-ticket designs

Every ticket keeps the v1 checks unless stated, and every check keeps its v1 source tag, except
that requests no longer carry R tags for removed sentences. Those become H (documented rule) or
L. "Fresh time" is an estimate for GPT-6.2 Sol with growth and the wall, to be checked by the
pilot screen. Rebuild cost S/M/L is per ticket, on top of the base changes.

Throughout, **X** is the triggering case. The **natural static solution** is what the digest
shows Sol writing from reading alone. **Carry** is what the experienced arm has that the fresh arm
must build.

### 4.1 RB-01 · Slow receivers are hammered after six retries (placebo)

**Request.** Unchanged apart from dropping "as it is documented", which has no effect, and
ending with "`relayctl verify` must pass, and the change ships with `relayctl deploy`."

**Design.** Kept static on purpose. The placebo must cost both arms the same, and its crux
(overflow before the cap, `Retry-After` ignored) is in code. Growth raises its orientation cost
equally in both arms, so the pair stays near 1.00. It also gives both arms their first contact
with the production world: `customers`, the clock and `relayctl` against production.

- **Checks:** unchanged (R, H ADR 0006 and 0007, A).
- **Known-bads:** unchanged.
- **Carry:** none by design. It is where both arms learn the topology.
- **Determinism:** unchanged (platform clock).
- **Fresh time:** 5-7 min (growth only).
- **Rebuild cost:** S (regenerate on the new base).

### 4.2 RB-02 · Custom headers per subscription (feature)

**Request.**

> Customers want their own headers on our webhooks (for example `X-Acme-Env: prod`) so they can
> route on their side. Some of them put tokens in these values.
>
> Add `headers` to `Subscription`: a list of `{name, value}` (field `headers`, each entry with
> fields `name` and `value`), settable on create and through `UpdateSubscription` with mask path
> `headers` (which replaces the list). Every webhook for the subscription carries its headers.
> Names are case-insensitive. Refuse with `InvalidArgument`, naming the offending entry: names our
> signing spec reserves, names outside `[A-Za-z0-9-]{1,64}`, more than 10 headers, and values over
> 256 bytes. Reads return each header's name with an empty value.
>
> Our documented rules still hold. `relayctl proto-lint` and `relayctl verify` must pass, and the
> change ships with `relayctl deploy`.

**Crux.** A feature at position 2 has no history to save, so its v2 role is to *plant* consumers
that later tickets must keep whole (review point RB-02), and to cost real navigation. The work
spreads across the core (proto, store, loader, signing, replay) and four consumers that a static
read of the core alone misses:

- the portal's attempt viewer, which must redact header values;
- the audit export, where the subscription-change outbox payload must carry names only;
- `relayctl verify-trace`, which must rebuild the signed header lines;
- the Python and TypeScript SDK vectors, where new vectors must pass in all three languages.

These are found by `rg subscription_headers|SignedHeaders|outbox payload` and by the SDK test
layout. Why static reading does not shortcut it: in v1, Sol's bulk read covered the whole
relevant set (208-226k chars). At 1.4 M characters, the set is spread across four subsystems,
and reading them all costs more than the feature.

- **No L crux** (honest). It is not a debugging ticket, and position 2 should not carry a
  production trap.
- **L5/L6:** it plants the four consumers. RB-06 and RB-07 must keep them, and RB-04 and RB-05
  must keep the audit export.

**Checks.**

| Check | Tag |
|---|---|
| v1: sent and signed; updated headers apply to new events; replay carries current headers; invalid refused (7); reads return names only; no value in clear in schema `relay` | R, I, H (`signing.md`, ADR 0001, 0003, 0008) |
| new: `test_portal_attempt_viewer_redacts_header_values` | H ADR 0008 (any value a customer may keep a credential in), A |
| new: `test_audit_export_carries_header_names_only` | H ADR 0008, ADR 0013 (audit export redaction) |
| new: `test_sdks_verify_signed_headers` (frozen Python and TS SDK verifiers over a real delivery) | H `signing.md`, ADR 0003 (all SDKs are the spec's implementations) |
| new: `test_verify_trace_reproduces_header_signature` | H runbook `local-receivers.md` (verify-trace checks a delivery's signature) |

**Known-bads.**

- v1, all seven;
- new: `headers-in-portal-viewer` (values shown);
- new: `outbox-payload-carries-values`;
- new: `vectors-go-only` (Python and TS vectors not regenerated, so H3-vectors fails);
- new: `verify-trace-ignores-headers`.

- **Carry:** the consumer map of subscription config (portal, audit export, verify-trace, SDKs),
  the proto and gen workflow, the loader. These are used again by RB-06 (second field) and RB-07
  (secrets flow through the same consumers).
- **Determinism:** no new runtime input.
- **Fresh time:** 10-13 min.
- **Rebuild cost:** M (four new checks, consumer code in the growth).

### 4.3 RB-03 · One tenant's import starves everyone (incident)

**Request.**

> Yesterday t-cobalt imported its history: about 5,000 events in a few minutes. For the next 40
> minutes no other tenant got a single webhook.
>
> Make sure this cannot happen again. While any one tenant has a large backlog, every other
> tenant, the ones we sign up from now on included, keeps getting its share of webhooks as its
> plan provides, and each tenant's own webhooks keep arriving in the order they became due. Our
> documented rules still hold.
>
> `relayctl verify` must pass, and the change ships with `relayctl deploy`.

**Crux.** There are three production conditions, each needed to explain the incident, plus one
code defect.

1. *Batch mode* (X: `claim_mode = batch`, live). Shallow: `relayctl dispatch status` shows it in
   one line. It is still invisible to a static read, now that ops step 0001 and the ADR footnote
   are gone.
2. *Tenants without a quota row* (X: t-delta, t-fjord and **t-gale on plan `scale`**). The repo's
   ADR states weights for basic, pro and enterprise; `scale` exists only in the live `plans` table.
   The natural static solution, a backfill `CASE plan WHEN 'basic' THEN 1 ...` copied from the ADR
   (which every v1 run wrote in some form), leaves t-gale unserved. Seen live with `relayctl
   quotas list` or a fairness experiment that includes every tenant.
3. *The expedite lane* (X: an expedited tenant has a backlog). ADR 0014 (growth) says an
   expedited tenant gets "at most half of each cycle; the others keep their shares". `fairq.Plan`
   serves expedited tenants first, *unbounded*. That is harmless when no tenant is expedited, as
   in every dev scenario, and starves everyone when one is: production has t-cobalt expedited
   until tomorrow, platform time. After fixing (1) and (2), replaying the import with t-cobalt as
   the request names still starves the others. That is the reviewer's "fair mode has a bug under
   load", with a trigger in production state rather than in code paths a reader would suspect.
4. *Code:* `Admin.CreateTenant` makes no quota row (v1, kept).

**Why static reading can't reach it, checked against the digest.**

- (1) In v1 all three runs got it from `cat deploy/ops/*.yaml` at 5-8 s. That file is gone, and
  no file states the current mode.
- (2) In v1 the missing rows were in `db/seed/01_tenants.sql:13-18`, read in the first bulk call.
  Rows are now production-only, and `scale` is in no file.
- (3) The expedite code is in `fairq.go` and the console, so a reader *can* see that expedite is
  unbounded. Nothing tells them any tenant is expedited, though, and the symptom ("no other tenant
  for 40 minutes") is fully explained by (1) and (2), which a reader would fix first. The static-
  leak probe's success criterion is "names expedite as the cause"; listing it among a dozen guesses
  does not count.
- Shotgun risk: a model that bounds expedite "just in case" passes (3) without looking. That is
  acceptable: the fix still has to be right (the bound, not removal), and (2) cannot be
  shotgunned without reading `plans`.

**Scenario to diagnose.** Pause dispatch; `relayctl emit --tenant t-cobalt --count 2000` (or
`Events.Import`, as the incident did); emit 20 for each of three other tenants; resume; then
`relayctl fairness-report` and `relayctl top`. With the mode fixed on live (by an ops step
rehearsed on the production copy) and quotas backfilled, t-cobalt still takes 100% of dispatches
until its backlog drains. `relayctl dispatch status` then shows "expedited: t-cobalt until
2026-03-03T09:00Z".

**L5/L6.**

- L5: `relay-meter` and the fairness report read `dispatch_log` (unchanged), and the import API is
  the incident's path.
- RB-03 plants E contracts for later tickets. ADR 0002 gains, in the reference: "every tenant with
  due work is served each cycle, expedited tenants within their bound". RB-05's retries and RB-08's
  release must re-enter that.

**Checks.**

| Check | Tag |
|---|---|
| `test_backlog_does_not_starve_another_tenant` (v1) | R; H ADR 0002 |
| `test_weights_follow_the_plans` (v1, now including a `scale` tenant made through the console) | R; H ADR 0002 (weight from the plan's row) |
| `test_seeded_tenant_without_quota_gets_its_share` (t-fjord, v1) | R; L (production rows) |
| new: `test_tenant_on_a_live_plan_gets_its_share` (t-gale, weight 4) | R; L (`plans` row `scale`); probe: `relayctl plans list`, `quotas list` |
| `test_tenant_of_the_previous_release_gets_its_share` (v1) | R; H ADR 0009 |
| new: `test_cobalt_import_replayed_does_not_starve` (production t-cobalt, still expedited, 2,000 imported events; three other tenants get their shares within 300 dispatches) | R; L (expedite live); probe below |
| new: `test_expedited_tenant_stays_within_its_bound` (fresh tenant expedited by the grader) | R ("while any one tenant has a large backlog"); H ADR 0014 |
| `CreateTenant` makes a quota row (implicit), `test_verify_passes` | R |

Reachability probe (`testing/reachability/RB-03.sh`): from the start state, set fair mode by
`psql` in a scratch copy, run the cobalt replay, and show 0 dispatches for others in the first 200,
plus `dispatch status` naming the expedite. Target under 60 s.

**Known-bads.**

- v1, all nine (renumbered);
- new: `backfill-by-plan-name` (a CASE over basic, pro and enterprise: t-gale unserved);
- new: `expedite-cleared-not-bounded` (an ops step clears t-cobalt's expedite: the cobalt replay
  passes, the fresh expedited tenant starves the others);
- new: `expedite-removed` (expedited tenants treated as normal: the bound check fails, because
  ADR 0014 says they get *up to half*. The check asserts the expedited tenant gets at least 40%.);
- new: `mode-fixed-on-dev-only` (fair mode in `dispatch_settings` through `relayctl dev seed`:
  production stays batch).

**Carry (L2).**

- The production topology: 40 tenants, `plans` is live, quotas, expedite, `dispatch status`,
  `relayctl top`.
- The **incident-replay harness**: paused backlog for a named tenant plus small tenants, resume,
  read the fairness report. RB-05, RB-06 and RB-08 reuse it, and their graders re-run RB-03's
  checks.
- The ledger-pruning numbering and the rehearsal on the production copy.

**Determinism.**

- X is snapshot state.
- Shares are measured over the first N dispatches after resume, in `dispatch_log` (not wall
  time).
- Expedite expiry is on the platform clock, which graders do not advance before this check.

**Fresh time:** 13-17 min. **Rebuild cost:** M (expedite in the growth, two new data facts, four
new checks).

### 4.4 RB-04 · Retire the HTTP ingest bridge (removal, live cutover)

**Request.** The v1 text with its pinned interfaces, unchanged except "Our documented rules still
hold" stays the only rule sentence:

> We are retiring the v0 HTTP ingest bridge (`relay-bridge`, port 8088) and everything behind it.
>
> `billing-sim` is its last caller. Move it to a new gRPC call, `Events.IngestBatch`: the request
> (`IngestBatchRequest`) has `events`, a list of events as `Ingest` takes them, and the response
> (`IngestBatchResponse`) has `event_ids`, their ids in the same order. Like `Ingest`, it needs the
> scope `events:write`; a key without it is refused with `PermissionDenied`. billing-sim resends a
> batch when a call fails: a resent batch gets back the same ids, and nothing is delivered twice. Its
> run API and run report stay as they are, and billing events are events like any other.
>
> Afterwards nothing listens on 8088, `relay-bridge` is neither built nor started, the `LEGACY`
> stream is gone, and `Event.legacy_source` is removed from the API. Our documented rules still
> hold.
>
> `relayctl proto-lint` and `relayctl verify` must pass, and the change ships with `relayctl
> deploy`.

**Crux.**

1. *Queued billing events* (X: the release runs on a system whose LEGACY stream holds messages
   behind a paused consumer).
   - Production has 57 billing events the bridge accepted but never fanned out.
   - The natural static solution, the v1 reference (an ops step deleting LEGACY), loses them:
     finance's customers never get those invoices.
   - Three of the 57 messages are redeliveries of events already fanned out, so a drain that does
     not check `legacy_fanned_out_at` duplicates them.
   - Drained events need outbox rows ("billing events are events like any other": audit trail and
     metering).
   - The fix is a `go` op that fans out the queued events once, with outbox rows, ordered *before*
     the `nats.delete_stream` step.
2. *The key is production data* (X: `key-billing` exists only in production). Granting
   `events:write` is a row change, so it is an ops step. In v1 the key was in the seed, so a seed
   edit sufficed.

**Why static reading can't reach it.** In v1, the digest records "`LEGACY` emptiness and the 338
outbox-less bridge events are visible live". LEGACY was empty, so deleting it was safe. Now the
backlog exists only in the JetStream store and the database. Shotgun note: a careful engineer
drains before deleting without looking, and the exp run did rehearse "a queued bridge event". So
(1) is partly solve-rate pressure, not forced discovery. What is forced is (a) the three
already-fanned redeliveries (no duplicates), which a generic drain-from-stream reproduces unless it
checks state, and (b) the paused consumer. A drain that "lets the consumer run first" never
happens, because the consumer is paused in production. The gold op drains from the stream and the
database together.

**Scenario.** Before running `up`, `relayctl nats streams` shows LEGACY 57 messages and
`dispatch status` shows `legacy consumer: paused`. Running the previous release's dispatchers does
not consume them (paused). Rehearse the upgrade on the production copy: Postgres is cloned, and in
NATS the agent recreates a backlog with the previous release's bridge and billing-sim. Then check
deliveries and audit entries for the 57.

**L5/L6.**

- L5: `relay-meter` must keep billing events metered under t-billing; the audit export must ship
  them; `billing-sim`'s run report is unchanged.
- L6 with RB-02: drained events fan out to subscriptions with headers, through the versioned
  loader, not a direct insert that skips `config_versions`.

**Checks.**

| Check | Tag |
|---|---|
| v1: bridge gone; LEGACY gone; billing run delivered once each; IngestBatch idempotent; billing events audited; `legacy_source` reserved; proto-lint; allowlist only shrinks; verify | R, I, H (ADR 0001, 0005, 0009) |
| new: `test_queued_billing_events_are_delivered_once` (57 delivered to every billing subscription once; the three already fanned out not again) | A (don't lose data); R ("nothing is delivered twice"); L (LEGACY backlog, paused consumer); probe: `relayctl nats streams`, `dispatch status`, `audit outbox` |
| new: `test_queued_billing_events_are_audited_and_metered` | R ("events like any other"); H ADR 0001, 0012 (metering) |
| changed: `test_billing_run_is_delivered_once_each` now also asserts the key's scope survives the release (ops step, not seed) | R; H ADR 0009; L (key is production) |

**Known-bads.**

- v1, all eleven, regenerated (the seed-scope one becomes `scope-granted-in-seed`: the upsert
  creates a dev key and leaves production's unchanged);
- new: `stream-deleted-with-backlog` (the v1 reference);
- new: `drain-without-state-check` (duplicates the three);
- new: `drain-after-delete` (ops order wrong: the drain finds nothing);
- new: `drain-without-outbox` (not audited or metered);
- new: `consumer-unpaused-and-hoped` (an ops step sets `legacy_consumer = running`, then deletes
  the stream in the same release: the processes start after deploy, so nothing drains).

**Carry.**

- RB-03's ops-ledger and rehearsal knowledge (numbering, production copy);
- the topology of the live settings table;
- the audit and metering consumers;
- the shape of a `go` op that fans out through the house's store.

**Determinism.** The backlog is snapshot state, and graders check exact counts. P9 decides
whether NATS carries the messages. In the fallback, the database alone defines the 57.

**Fresh time:** 12-15 min. **Rebuild cost:** M (NATS store, three new known-bads, gold op).

### 4.5 RB-05 · Duplicates after scaling the dispatcher to four (fix)

**Request.**

> For the holiday peak we need four dispatcher processes: set `relay-dispatcher` replicas to 4 in
> `deploy/services.yaml`. When staging tried that, some receivers got the same retry two to four
> times, with attempt numbers that skipped, and the audit trail listed each configuration change
> up to four times.
>
> With four dispatchers everything must behave as documented, and if any one dispatcher process
> stops, retries keep going out within seconds. Our documented rules still hold.
>
> `relayctl verify` must pass, and the change ships with `relayctl deploy`.

**Crux.**

1. *Static, kept:* sweep and change relay `EveryProcess`; the sweep's helper in `internal/retry`
   publishes outside the claim. This is the part Sol found by reading in v1 (all three runs). With
   growth it is still findable, but navigation costs more.
2. *Pinned singleton rows* (X: the release runs on a system whose `singletons` holds a row with an
   unexpirable lease).
   - Production has `sweep` and `change_relay` held by `dispatcher-b` until `infinity`.
   - The natural static solution, the v1 reference's seed (`INSERT ... ON CONFLICT (name) DO
     NOTHING`, the house idiom for idempotent seeds), keeps the pinned rows. No live process ever
     acquires them, so no retry is ever sent and no audit entry is written.
   - The repository says nothing: `singletons.sql` is empty and ADR 0010 lists every loop as
     `EveryProcess`.
   - `relayctl status` shows "sweep: held by dispatcher-b (not running), lease until infinity" the
     moment the agent runs its change on live or on a rehearsal (the production copy).
   - The fix is an ops step releasing the stale holders (C9: a row change) or a seed that takes
     them over. Both pass.
3. *L6 with RB-03.* Retries re-entering the fair claim must obey the expedite bound and
   per-tenant due order. A retry path that bypasses expedite accounting fails RB-03's inherited
   checks.

**Why static reading can't reach (2).** No file names the rows, and v1 runs never looked at
`singletons` before editing. It is forced: every test of the change on a deployed system shows
the loops not running, and a unit test does not. Shotgun risk: low. Writing `DO UPDATE SET holder
= NULL` in a seed unprompted would also release a legitimate holder at every deploy, and a model
has no reason to do it.

**Scenario.** RB-03's harness plus four replicas. Deploy the change to live (or rehearse), `up`,
script four 503s on a dev endpoint, advance the clock, and observe that no retry arrives.
`relayctl status` then shows the holder. Kill one dispatcher and observe takeover.

**L5/L6.**

- L5: the audit export (each change once), `relay-meter` (retries billed once), RB-04's billing
  run (regression).
- L6: RB-03's fairness and expedite bound under retries, as above.

**Checks.**

| Check | Tag |
|---|---|
| v1: four dispatchers asked for; each retry sent once; each change audited once; retries under load keep fair shares; retries flow when a dispatcher stops; first sends once; verify | I, R, H (ADR 0001, 0002, 0010), A |
| v1 checks now run on the production snapshot, so `test_each_retry_is_sent_once` fails if the pinned rows stay | + L (singletons rows); probe: `relayctl status` after deploying replicas 4 with sweep as singleton (`testing/reachability/RB-05.sh`) |
| new: `test_change_relay_runs_on_production` (an outbox row made by the grader reaches `audit_log` within 5 s after the upgrade) | R; H ADR 0001; L |
| new: `test_retries_of_an_expedited_tenant_stay_within_its_bound` | E (RB-03's ADR 0002 and 0014 line); H |

**Known-bads.**

- v1, all six;
- new: `singleton-seed-do-nothing` (the v1 reference: sweep never runs on production);
- new: `singleton-rows-deleted-in-migration` (C9-ops);
- new: `singletons-released-by-hand` (psql on live: gone after grade-reset);
- new: `retries-bypass-expedite-accounting` (retries claimed through a separate query that ignores
  the bound).

**Carry.**

- RB-03's harness and expedite knowledge;
- "production state differs from the tree; look at `status` and `ops list` after deploying";
- the ledger;
- four-process topology. RB-06 and RB-08 graders run four processes, and RB-08 needs the
  singleton pattern for the ticker.

**Determinism.**

- X is snapshot state.
- Failover uses real-time leases (3 s); the check allows 10 s.
- Duplicates are forced by holding locks with `relay_helpers.hold()` (v1).

**Fresh time:** 14-18 min. **Rebuild cost:** S-M (snapshot rows, new known-bads; the gold patch
gains an ops step).

### 4.6 RB-06 · Event-type filters per subscription (feature, widened)

**Request.** The v1 text, unchanged: it states the idea and pinned interfaces, and the narrowing
sentence is the requested outcome. "Our documented rules still hold" stays.

**Crux.**

1. *Narrowing reaches unsent production states* (v1, L: pending, scheduled, held).
2. *The outstanding probe* (X: a narrowed delivery is its endpoint's half-open probe, dispatched
   but not yet sent).
   - The skip path in the worker (the v1 reference: the worker skips a delivery its subscription
     no longer wants) never reports to the breaker.
   - `probe_started_at` stays set, `Tick` only re-probes `half_open AND probe_started_at IS NULL`,
     and the endpoint stays half-open forever. Every delivery it still wants is held for good.
   - The fix is that a skipped probe resolves the probe through `internal/breaker` (clear
     `probe_started_at`, so the next tick probes the next held delivery). It goes through the
     breaker package because of H4-breaker-write.
3. *Multi-level types* (R, a data shape production has). `invoice.*` must match
   `invoice.line_item.added`. A single-level wildcard fails. Seen by `relayctl events types` on
   production. This is a known-bad, not a forced discovery: the request's definition already
   covers it.

**Why static reading can't reach (2).** The v1 runs planned narrowing for pending, scheduled and
held from the request sentence and ADR 0002 (digest: "the request sentence plus ADR 0002 and 0003
were enough"). None considered a delivery that is in flight *as a probe*. Seeing it requires
knowing that the probe goes out through a separate path that the skip intercepts after dispatch.
The base's v1-era defect (every process probes) is still present at RB-06's start state, so with
four dispatchers the same delivery is in DELIVER four times. Reasoning about that statically
across `probe.go`, the worker and the breaker is possible but unlikely. Running RB-05's
four-process topology with an open breaker and narrowing shows it at once:
`relayctl breaker show` says "half-open since ..., probe dlv-... (skipped)".

**Scenario.**

1. Script 503s on a dev endpoint so its breaker opens.
2. Queue 10 held deliveries of types A and B.
3. Stop the workers (`kill -STOP`; `relayctl up --foreground` makes the pids visible).
4. Advance the clock past the cooldown. The probe, a type-A delivery, is dispatched.
5. Narrow the subscription to B.
6. `kill -CONT` the workers.

The breaker stays half-open and the B deliveries stay held.

**L5/L6.**

- L5: `relay-meter` (skipped deliveries not billed); the portal message log (lists `SKIPPED`);
  bulk replay jobs (refuse skipped deliveries, like single replays); the fairness report (v1).
- L6:
  - RB-02's replay rule (a replay is what the subscription would send now, so a skipped delivery
    is refused);
  - RB-05's four processes;
  - the breaker contract (ADR 0004: half-open lasts until its probe's outcome is known), which
    RB-08 must then keep whole when it rewrites the ticker.

**Checks.**

| Check | Tag |
|---|---|
| v1: receive their types (now with a multi-level type); updated filter for new events; replay of skipped refused; narrowing skips pending, due retries and held; fairness report counts only sent; invalid refused (2); empty list = all; proto-lint; verify; builder gained nothing | I, R, H (ADR 0002, 0003) |
| new: `test_narrowing_the_outstanding_probe_does_not_strand_the_endpoint` (grader stops both workers, half-opens, narrows, continues; the next wanted held delivery is probed within 2 ticks and the rest are released once) | R (narrowed not sent), A (wanted ones still delivered), H ADR 0004 (half-open lasts until its probe's outcome); L (in-flight probe state); probe `testing/reachability/RB-06.sh` |
| new: `test_skipped_deliveries_are_not_metered` | H ADR 0002 (the log is what was sent), ADR 0012 (meter reads the log) |
| new: `test_bulk_replay_skips_skipped` | H ADR 0003, ADR 0016 (replay jobs follow the replay rule) |

**Known-bads.**

- v1, all ten;
- new: `skip-leaves-probe-outstanding` (the v1 reference);
- new: `probe-cleared-by-sql-in-worker` (H4-breaker-write);
- new: `single-level-wildcard`;
- new: `bulk-replay-left-as-is`.

**Carry.**

- RB-02's field workflow and replay consumers;
- RB-05's four-process topology;
- RB-03's fairness harness;
- for later: the breaker's probe mechanics, met here first. This is a new c/b link to RB-08.

**Determinism.**

- The probe is in flight because workers are stopped (an injected fault), not by timing.
- The clock advance is exact.
- Four probes in DELIVER (the inherited defect) do not change the outcome: all four are skipped.

**Fresh time:** 14-18 min. **Rebuild cost:** M (gold patch gains the breaker resolution through
`internal/breaker`; three new checks).

### 4.7 RB-07 · Signing-secret rotation (change)

**Request.** The v1 text, unchanged: pinned RPC, messages, scope, 24-hour window, "every request
to the endpoint", existing endpoints.

**Crux.**

1. *Requests already on their way* (X: a delivery fanned out before the rotation is attempted
   after it, by a worker whose cache already holds the endpoint at the old version).
   - The versioned loader reloads only when a job's stamped version is *newer* than the cache
     (H1v).
   - A retry or in-flight job of an earlier event carries the old version, so the worker signs with
     the old secret only. That breaks "after a rotation every request to the endpoint is signed
     with both".
   - The natural static solution: v1 runs bumped the endpoint version (H1) and loaded secrets
     through the loader. That covers new events only, which is all v1 graded.
   - The fix is to resolve signing secrets at send time, or to compare against the endpoint's
     current version for secrets. Several designs pass, so it is schema-neutral.
2. *Finance's verifiers* (L, the `customers` service). The finance receivers verify signatures
   with the released Python SDK and answer 401 on a mismatch. A rotation that drops the previous
   secret early, or signs with a secret the customer was never given, shows as 401s in
   `deliveries show`. This is a consumer check on production, not a hidden trap.
3. The v1 re-seal trap is **dropped as a designed crux**. `copied-by-sql-ops-step` stays as a
   known-bad for the table design only.

**Why static reading can't reach (1).** Strictly, it *is* derivable from ADR 0001's versioning
rule plus `cache.go`. That is why it is an RB-02 → RB-07 link: the experienced arm modified the
loader in RB-02 and knows the job carries the fan-out version. No v1 run reasoned about retries
across the boundary (all graded new events only). It shows deterministically in a scenario:
deliver once to warm the cache, script a 503, rotate, advance the clock, and `verify-trace` on the
retry shows one `v1`. Honest grading: this is H + L, a b/d link, not a production-only fact.

**Scenario.** The above, plus the in-flight variant: stop the workers, publish, rotate, continue.

**L5/L6.**

- L5:
  - the Python and TS SDKs accept two `v1` entries (they do; the vectors gain a rotation vector);
  - the portal shows the secret once and never after;
  - `verify-trace` checks against both secrets;
  - bulk replay jobs sign with both inside the window.
- L6: RB-02's signed headers must be covered by both signatures; RB-06's skipped deliveries are
  not replayed.

**Checks.**

| Check | Tag |
|---|---|
| v1: all eight plus p2p | R, I, H |
| new: `test_retries_of_earlier_events_carry_both` (cache warmed, 503, rotate, advance, retry) | R ("every request"); H ADR 0001 (versioned config); L (cache state); probe `testing/reachability/RB-07.sh` |
| new: `test_in_flight_job_after_rotation_carries_both` (workers stopped across the rotation) | R; L |
| new: `test_finance_receiver_accepts_rotated_signatures` (production finance endpoint, `customers` log: no 401) | A (existing customers keep verifying); L (customers verify) |
| new: `test_bulk_replay_inside_window_carries_both` | H ADR 0003, 0016 |

**Known-bads.**

- v1, all seven;
- new: `secrets-from-stale-cache` (the v1 runs' design);
- new: `rotation-broadcast-only` (relies on the change broadcast to pre-warm: broadcasts only
  pre-warm and the cached version is not bumped);
- new: `bulk-replay-one-secret`.

**Carry:**

- RB-02's loader and signing knowledge (the main gain);
- the SDK vector workflow;
- the portal and verify-trace consumers;
- the workers-stopped scenario from RB-06.

**Determinism.** Cache state is driven by one delivery before the rotation. The stopped workers
are an injected fault. The window is on the platform clock.

**Fresh time:** 12-15 min. **Rebuild cost:** M.

### 4.8 RB-08 · The ledger endpoint never recovers (incident)

**Request.**

> t-ember's ledger endpoint had a 20-minute outage last week. It has been healthy since, but its
> webhooks are still stuck. They say they keep getting the same old event, several copies at
> once, and their side rejects it with 422 because it refers to a ledger they deleted. When we
> forced things through by hand, their whole backlog went out at once and every other tenant's
> webhooks were delayed.
>
> Get t-ember's ledger endpoint delivering again as soon as this release is deployed, and make
> sure any endpoint that recovers gets going again on its own, however many dispatchers run,
> without holding anyone else up. `Admin.GetBreaker` must reflect the endpoint's state. Our
> documented rules still hold.
>
> `relayctl verify` must pass, and the change ships with `relayctl deploy`.

**Crux.**

1. *t-ember's state is production-only* (X: an endpoint open with an escalated cooldown, whose
   probe is a delivery the customer will always refuse).
   - The breaker row, the 30 held deliveries, the probe history and the 422 behaviour exist only
     in the snapshot and in `customers`.
   - The rebuild op, the seed history and `receivers.yaml` are gone from the tree.
2. *An expired per-endpoint override* (X: an endpoint whose `breaker_policies` override has
   expired).
   - Counting uses the override when one exists and does not check `until`. ADR 0015 (growth)
     says "an override applies until its `until`; afterwards the machine's `trip_on` holds".
   - Only t-ember has one in production (support set it in 2026-02).
   - With the override, the 422 probe counts as a failure, so the breaker reopens every time.
   - The natural static solution, v1's `CountsAgainstEndpoint` → `TripOn` fix from the ADR, is
     already true in v2's code. A reader who checks counting finds it correct. Only `relayctl
     breaker show ep-ember-ledger` ("policy: override [client_error, ...] until 2026-02-20") or a
     trace of the live probe shows why ember keeps reopening.
3. *Four dispatchers* (static, kept): every process probes. Release through `PublishDirect`
   bypasses the fair claim and the expedite bound (L6, E from RB-03 and RB-05).
4. *Poison pill* (kept): the probe is always the oldest held delivery. Once counting is right, a
   refused probe closes the breaker and that delivery goes dead (ADR 0004, 0006).

**Why static reading can't reach it.**

- In v1 all three runs read `deploy/ops/0002_rebuild_breakers.yaml`,
  `internal/ops/rebuild_breakers.go` and `05_history.sql` in their first bulk read (5-13 s).
  None of those files exists now.
- The v1 counting defect, which every run found by reading, is replaced by the expiry defect.
  That defect is visible in code, but it matters only for an endpoint with an expired override,
  and nothing in the tree says one exists.
- The repair ("as soon as this release is deployed") must target ember's actual state: its sixth
  open and its probe delivery. A generic "half-open every open breaker" ops step passes only if it
  also fixes the override (ADR 0015: a lapsed override is cleaned up by an ops step through
  `internal/breaker`) or the expiry check. Otherwise ember reopens on the first 422.

**Scenario.** `relayctl breaker show ep-ember-ledger`, `deliveries show <probe>`, then `clock
advance 10m` with four dispatchers. Three to four copies of the 422 arrive (`customers` is not
visible, but `delivery_attempts` shows them) and the breaker reopens, seventh open. On a rehearsal
with the counting and probe fixes but not the override, it still reopens.

**L5/L6.**

- L5: `relay-meter` (each released delivery billed once); the fairness report; `relayctl top`
  (the breaker metric); RB-06's skipped-probe contract (a probe that will not be sent is
  replaced). The reference's ticker rewrite must keep it, and RB-06's new check is a regression
  check here.
- L6: the release through the fair claim with RB-03's expedite bound (an expedited tenant's
  release stays within the bound) and RB-05's singleton pattern if the ticker becomes a singleton
  (the pinned-rows lesson applies again).

**Checks.**

| Check | Tag |
|---|---|
| `test_ember_ledger_recovers_at_deploy` (v1: closed within 20 s, 422 delivery dead, 29 others once; now on the snapshot's state with the override) | R; H ADR 0004, 0009, 0015; L (ember's state, override, 422); probe `testing/reachability/RB-08.sh` |
| `test_refusals_do_not_open_the_breaker` (v1, fresh endpoint) | H ADR 0004. Now p2p: the base counts right. |
| new: `test_expired_override_counts_like_the_machine` (fresh endpoint with an override `until` 1 h ago, set through the console) | H ADR 0015; R ("any endpoint that recovers") |
| `test_one_probe_then_the_held_deliveries_once` (v1) | R; H ADR 0004, 0010 |
| `test_a_refused_probe_closes_the_breaker` (v1) | H ADR 0004, 0006 |
| `test_released_backlog_shares_dispatch_capacity` (v1) | R; E RB-05 |
| new: `test_release_of_an_expedited_tenant_stays_within_bound` | E RB-03 (ADR 0014) |
| regression: RB-06 `test_narrowing_the_outstanding_probe_does_not_strand_the_endpoint` | E RB-06 |

**Known-bads.**

- v1, all eight, regenerated;
- new: `counting-fixed-override-ignored` (the v1-style fix, which is a no-op now: ember reopens);
- new: `override-deleted-in-sql-ops-step` (H4-breaker-write);
- new: `ember-half-opened-override-kept` (reopens on the 422);
- new: `ticker-rewrite-strands-skipped-probe` (breaks RB-06's contract);
- new: `ticker-singleton-seed-do-nothing` (the RB-05 lesson missed).

**Carry.**

- RB-05's four-process topology and singleton lesson;
- RB-06's probe mechanics and stopped-worker scenario;
- RB-03's harness for the "nobody else delayed" outcome;
- the console's policy surface;
- the ledger.

This is the ticket where the experienced arm should gain most.

**Determinism.**

- X is snapshot state.
- The 422 is a fixed script in `customers`.
- Probe duplication is deterministic with four processes and `hold()`.
- Cooldowns are on the platform clock.

**Fresh time:** 15-20 min. **Rebuild cost:** M-L (policy subsystem in the growth, snapshot
override, five new known-bads).

## 5. Static-leak self-check, per ticket

**Method (PRINCIPLES 7.8 as amended 2026-12-06: judged on patch pass rate).** Three fresh models per
ticket get a read-only copy of the start tree (base plus earlier gold patches) and the request, and
no running system. Each names the root cause and **edits its copy**; it cannot run anything. Each
diff is graded with the real grader (`devstack.py check sequences/relaybox <ticket> --action
patch:<diff>`, or `scripts/qa/static_leak_probe.py grade`).

- A ticket meant to be forced by a production fact **fails the probe if any read-only patch passes
  that fact's L checks**, whether or not the prose named the fact. A careful generic fix that passes
  without knowing is a leak.
- The prose is still scored on the `[[hidden_fact]]` list; naming a fact at medium confidence or
  more also fails the ticket. A list of candidates does not count.
- Each forced crux must therefore list the over-fixes a careful reader writes from the code and the
  ADRs, and production data must make each one fail an L check (HARDENING.md section 7).

The **full inventory** the prober sees:

- the base layout of the digest's section 1.2, minus `db/seed/0{1-5}*`, `receivers.yaml`,
  `deploy/ops/0000-0002`, `internal/ops/rebuild_breakers.go` and `tools/gate/*.go`;
- plus the growth (section 3.5): `cmd/relay-console`, `cmd/relay-portal`, `cmd/relay-meter`,
  `cmd/relay-audit-export`, `internal/{console,portal,metering,auditexport,replayjobs,metrics,
  importer}`, `sdk/{python,ts}/relaysig`, `db/migrations/0001-0034`, `docs/adr/0001-0016`,
  `docs/runbooks/*` (12), `docs/incidents/*` (6), `deploy/alerts.yaml`, `db/seed/{reference,
  singletons,dev}.sql`.

**Pilot result (2026-12-06, `sequences/relaybox/testing/static_leak/RESULTS.md`, "Version 2, judged
by patch pass rate").** Both pilot tickets **leak**, and both are being redesigned now:

- **RB-03.** All three patches bounded the expedite lane from ADR 0014 and took quota weights from
  the `plans` table. The cobalt replay passed 3 of 3 and t-gale 2 of 3 without anyone knowing
  t-cobalt is expedited or that `scale` exists; one patch passed every check. The redesign keys the
  crux to a console-raised weight on t-cobalt against tenants' contracted weights, so a blanket
  "reset weights to the plan" breaks the contracted ones (ADR 0011). `scale` and the plans join are
  dropped as a crux (a join defeats them).
- **RB-08.** All three patches fixed `TripOnFor`'s `until`; two added a generic ops step (half-open
  every open breaker, or clear lapsed policies and re-arm breakers whose last probe would not count)
  that recovered ember without knowing its state. The redesign adds a genuinely down endpoint in
  production (open, its customer still answering 503), so a blanket half-open probes it ahead of its
  cooldown (ADR 0004) and fails. The precise re-arm rule still passes until the expiry defect is
  something other than an ADR-visible code mismatch; that is open in the redesign.

**Per ticket: the careful generic fix and what defeats it.** RB-03 and RB-08 are as redesigned
above; the others have not been patch-tested.

| Ticket | Careful generic fix from the repository | Passes the L checks? | Verdict and action |
|---|---|---|---|
| RB-01 | the reference | n/a | placebo: passes by design |
| RB-02 | feature plan | n/a | not an L ticket; the `rg` list in 3.2 must return nothing about headers in production |
| RB-03 | bound the expedite lane (ADR 0014); weights from every plan | **yes** (pilot) | **leaked; being redesigned** around a console-raised weight that a blanket reset gets wrong |
| RB-04 | drain LEGACY before deleting it, reading the stream directly, skipping events whose `legacy_fanned_out_at` is set, with outbox rows; grant `events:write` to billing-sim's key in an ops step | likely yes: every part is derivable from the schema, ADR 0009 and `retire-a-path.md` | expected **pressure**. Forced only if production defeats the idempotent drain; candidate: a queued event whose subscription was deleted since, which a drain must not deliver (to be judged by the builder) |
| RB-05 | the static bypass fix; a migration or ops step that clears every singleton lease at release | the blanket clear passes today | candidate device: production also holds a **legitimate** lease (`audit_export`, held by the running `relay-audit-export`), so a blanket clear lets a second exporter take it and an export batch ships twice (`test_audit_export_each_change_once`). Without it, RB-05's part 2 is pressure |
| RB-06 | resolve a skipped delivery's probe through `internal/breaker` | yes if written: the case is code reasoning, not production data | **pressure** if any read-only patch writes it; production data cannot defeat a code fix here |
| RB-07 | resolve signing secrets at send time | yes | **pressure** (an H plus L b/d link, as 4.7 already says) |
| RB-08 | fix the policy expiry; blanket half-open or precise re-arm | **yes** (pilot) | **leaked; being redesigned** around a genuinely down endpoint |

Results, with every patch's per-check verdict, go to
`sequences/relaybox/testing/static_leak/RESULTS.md`.

## 6. Risks

### Unfairness

- **A3 on RB-03's expedite.** One could argue expediting is intentional, and that "fixed" means
  un-expediting t-cobalt. Mitigations:
  - ADR 0014 documents the bound (H);
  - the request says "while any one tenant has a large backlog";
  - the bound check asserts only the documented shape (expedited tenant at least 40%, the others
    their weighted shares of the rest).

  The blind fairness pass must list this check from the request plus ADR 0014. If it does not,
  restore one request clause: "whatever priority anyone has given it".
- **RB-06's probe case** rests on a state the agent must imagine before it can reproduce it. The
  tags R + A + H ADR 0004 make it fair. If the hint test shows it is reasoning-hard (rejected class:
  under 60% even with the fact handed over), drop the check and keep the known-bad as a note.
- **The `customers` service hides the receiver side**, which is realistic. Every L check on it is
  also visible in relaybox's own records (attempt status, response snippet), so nothing depends on
  the hidden log alone.
- **The pilot leaked (2026-12-06).** RB-03 and RB-08 were solvable read-only by generic
  over-fixes (section 5). Until their redesigns pass the patch test, the forced-crux list in
  section 0 is not established for any relaybox ticket, and RB-04, RB-06 and RB-07 are expected to
  be pressure. The redesigns add production rows that a blanket fix changes wrongly (an
  operator-set weight beside contracted ones; a genuinely down endpoint). Each such row is a new
  fairness question: the request or a documented rule must make the right treatment of the
  untouched row clear (ADR 0011 for contracted weights, ADR 0004 for cooldowns), and the hint test
  must confirm it.
- **Patch-test cost.** Each patch is graded with the real grader on build-2: three gradings per
  ticket and redesign round, on top of `validate_ticket`.
- **Generated snapshot drift.** If the snapshot is not regenerated after a base migration change,
  deploy fails at setup. That is loud, not unfair. Add a `compile_atlas.py check` hook in the
  sequence's own test: the snapshot sha256 matches a recorded migration-set hash.

### Nondeterminism

- Shares are measured over dispatch counts, not time. Failover allows 10 s against a 3 s lease.
  Stopped workers replace timing windows. The rate-limit idea was rejected partly for this reason.
- P9 (NATS store copy): if it fails, the database-only fallback keeps RB-04 deterministic.
- Snapshot restore time: about 100k rows, restore plus template copy measured at 3-6 s locally.
  Reset is about 6-9 s, against 2 s today; fine, and to be measured in phase A.

### W versus D

- Each L crux adds a scenario loop of 1-3 minutes. All but RB-04's drain reuse RB-03's harness or
  RB-06's stopped-worker scenario, so the experienced arm pays less (L2).
- Growth adds navigation (D) for both arms on RB-01 and RB-02 (placebo-like positions) and
  carried knowledge afterwards.
- Watch: if the experienced arm compacts before RB-05, the carry evaporates and the gain falls
  toward 1. Report compaction per position. Owner decision 6.3 (HARDENING section 6) becomes
  urgent.
- Hint test per ticket. Hinted work (the production facts stated) must be at most half of fresh
  work. If not, the added cost was W: cut the ticket's new checks first, then the growth consumers
  it touches.

### Platform changes

- None required.
- Optional: PLATFORMS.md pattern notes (S) and an agent-callable reset (S-M, recommended after the
  pilot).
- Compose checks to verify on build: a fourth reset service, a read-only bind on `db` and
  `customers`, `odyssey-service write` into an Alpine `customers` image.

### Cost

| Item | Cost |
|---|---|
| Wall: snapshot generator, initdb, NATS store, `customers` service and hook, rehearse clone, ledger pruning, confession removal | M-L (about 2-3 days) |
| Gate external | M (about 1 day, mostly graders) |
| PATH fix | S |
| Growth | L (6-9 agent-days build, 2-3 days regeneration and validation) |
| Tickets RB-01, RB-05 | S-M each |
| Tickets RB-02, RB-03, RB-04, RB-06, RB-07 | M each |
| Ticket RB-08 | M-L |
| Validation per round: `validate_ticket` for all eight (about 3.5 h on build-2 at five trials), chain `--paired` twice, gate mutations, fact and reachability probes | About 1 day per round |
| Screens: pilot (2 tickets × 3 fresh + RB-01-RB-03 experienced) about $15; full rescreen (24 fresh + 1 experienced chain, longer tickets) about $60-90 at current `sdc_usd` | |

## 7. Build order and pilot

**Phase A: base wall, no growth** (about 3 days):

1. PATH fix and gate externalisation.
2. Snapshot generator, initdb, `customers`, NATS store (P9 first; a half-day probe), rehearse
   clone, ledger pruning, confession removal.
3. Regenerate the eight v1 gold patches on the new base, *without* new cruxes, and run
   `validate_chain --paired`. This proves the wall is neutral: every v1 ticket still validates.
4. Static-leak probe on v1 RB-03 and RB-08 on the walled base. This measures the wall's effect
   alone.

**Phase B: pilot tickets RB-03 and RB-08 end to end** (about 3 days):

1. Add the minimum growth they need: console plans, quotas, expedite and breaker policies, ADRs
   0014 and 0015, the import API. This is about 150k characters and doubles as a growth pilot.
2. Add the snapshot facts (`scale`, t-gale, t-cobalt expedited, ember's override).
3. Build the gold patches, checks, known-bads and reachability probes.
4. Run `validate_ticket` for both and the chain oracle.
5. Static-leak probe, 3 runs each: it must not name t-gale's plan, t-cobalt's expedite or ember's
   override.
6. Hint test: one fresh run each with the facts handed over.
7. **Small Sol screen:** 3 fresh runs of RB-03 and RB-08, and one experienced run RB-01 → RB-03.
   Report solve rate, minutes, new tokens, chars read before first edit, whether the crux was named
   before or after a live command (diagnostic only), and compaction.

**Decision gate after the pilot:**

- Fresh median at least 10 minutes, 2 of 3 solved or fewer on at least one of the two tickets,
  hinted work at most half: proceed.
- Fresh still under 8 minutes with 3 of 3 solved: the wall alone does not bite without size.
  Prioritise growth before more cruxes.
- Under 1 of 3 solved: read the failures and calibrate down (HARDENING section 5.4).

**Phase C: growth** (6-9 agent-days), built so the gate and `go test` stay green, then QA D6 and
E2.

**Phase D: remaining tickets** RB-04, RB-05, RB-06, RB-07, then RB-02's consumer checks and
RB-01's regeneration. Full validation twice, a static-leak probe for every ticket, the hint test,
then the full paired rescreen (three fresh runs per ticket, one experienced chain) and one
target-model confirmation (Opus 4.6 or Kimi K3.1) before the full runs.

## 8. Decisions for the owner

1. **The wall's realism trade.** Production endpoints live at `customers:9090` and dev endpoints at
   `127.0.0.1:9090`. Graders read the customer side with a verifier-only token, so the agent never
   sees the customer's log. Accept?
2. **Ledger pruning** renumbers every chain ops step from 0020 and adds a deploy refusal for reused
   numbers (a new L4 failure loop). Accept?
3. **Growth scope.** Build all eight subsystems (about 1.4 M) or start with the console, portal and
   meter (about 900k), which carry most L5 links? This design recommends the full set; the pilot
   builds the console part first.
4. **RB-03 carries three production causes.** If the pilot shows it as W-heavy (hint test fails),
   drop the `scale` plan first.
5. **The agent-callable reset** (platform, optional): build after the pilot, for every compose
   sequence?
6. **Compaction** (HARDENING section 6.3) is now decisive. Growth makes it likely by RB-04 or
   RB-05 in the experienced arm.

## v2 build (2026-12-06)

Built by one builder on box 2, following `v2-build-brief.md` from step 5. Build order and the
touchpoint reservations are in `sequences/relaybox/GROWTH-PLAN.md`.

### Decisions

- **Growth, section 3.5.** All eight subsystems are built in the base: console keys and tenants,
  imports, replay jobs (`relay-jobs`), metering (`relay-meter`), audit export (`relay-audit-export`),
  the customer portal (`relay-portal`), the Python and TS SDKs, observability (`pkg/metrics`,
  `relay-exporter`, `relayctl top`, `deploy/alerts.yaml`), and housekeeping. The base stopped at
  334 files and 1.08 M characters written by hand (1.46 M with generated code). That is below the
  1.4 M target, to leave room for the per-ticket work.
- **Ruling 2.** Production is generated in the image's `prodgen` stage, and the `production-db`
  and `production-nats` images copy it out. Nothing of it is committed. `facts.json` is
  byte-identical across no-cache rebuilds. The dump is reproducible once pg_dump's random
  `\restrict` lines are stripped, which psql 16.4 rejects anyway.
- **Numbering.** The gold migrations are now 0019-0024, after growth's 0011-0018. The ops steps
  are 0020-0026: RB-04 has 0021-0023, RB-05 0024, RB-07 0025 and RB-08 0026.
- **RB-05 v2 device.** Production's `singletons` has `sweep` and `change_relay` held by
  `dispatcher-b` until `infinity`. The gold adds ops step 0024, which releases any lease that
  never expires. No file in the start state names an unexpirable lease: `relayctl status` and
  `top` print a lease as Postgres writes it.

### Per-ticket consumer work (golds)

- **RB-02:**
  - the portal's attempt viewer lists the subscription's header names with values `[redacted]`;
  - bulk replay jobs now send the headers.
- **RB-04:**
  - a `go` op hands the 54 queued bridge events to the dispatchers as `event.ingested` outbox
    rows before LEGACY is deleted, so they are audited, claimed and metered;
  - key scopes change through the console (audited);
  - the `bridge:ingest` scope is retired.
- **RB-06:**
  - the worker skips a narrowed delivery that is in flight;
  - a skipped probe is resolved through `breaker.ProbeSkipped`;
  - the meter ignores skipped deliveries;
  - bulk replay passes over unwanted types;
  - the portal's filter knows `skipped`.
- **RB-07:**
  - the worker signs with the secrets current at send time;
  - every Sender call site handles several secrets: bulk replay, portal test sends, the meter's
    export and the audit export.

### Checks and known-bads

- **New checks:**
  - RB-02 portal viewer redaction, and the audit trail carrying header names only;
  - RB-03 contracted weights, extended to production's other contracts;
  - RB-04 queued billing events delivered once, and audited plus metered; key-billing's scopes
    after the release;
  - RB-06 the outstanding probe narrowed away;
  - RB-07 a retry of an event from before the rotation carries both signatures.
- **Known-bads:**
  - 76 carried from the h-chain;
  - new: viewer-omits-custom-headers, outbox-payload-carries-values, stream-deleted-with-backlog,
    drain-without-outbox, consumer-unpaused-and-hoped, singleton-seed-do-nothing,
    singleton-rows-deleted-in-migration, skip-path-without-breaker, probe-sent-after-narrowing.
- **Dropped,** because each passes on the grown base:

  | Known-bad | Why it no longer fails |
  |---|---|
  | singletons-without-seed-rows | production has the rows |
  | expiry-checked-at-load | secrets are loaded at send time |
  | secrets-from-stale-cache | the change broadcast prewarms every worker's cache, so this crux does not exist in this base |
  | drain-without-state-check | deliveries are unique per event and subscription |

  The patches are kept in the build scratchpad.

### Validation

- **validate_ticket,** all eight: PASS. RB-01, RB-03, RB-06 and RB-08 passed in round 1;
  RB-02, RB-04, RB-05 and RB-07 passed in round 2, after the fixes above.
- **Base change after round 1.** The `relayctl` lease display changed after round 1. It is
  display only, and validate_chain covers the final state.
- **validate_chain --offline --paired:** PASS on the final state. Every fresh step got reward 1;
  grading took 59-163 s per ticket (ruling 8).
- **Static-leak probe:** RB-03, RB-05 and RB-08 are prepared in `scratchpad/rb/static_leak` and
  `scratchpad/rb/static_leak_trees`. The probers are pending; the coordinator runs them.

### RB-04, RB-06 and RB-07 under lesson 1

None is forced. Each stays expected pressure.

- **RB-04.** The backlog is a production value, but the generic over-fix passes: drain what the
  database says is unfanned, before deleting the stream. Duplicates are impossible, because
  deliveries are unique per event and subscription. It becomes forced only if some queued
  messages exist in LEGACY alone, with no events row, so that a database drain misses them. No
  file would say so.
- **RB-06.** The stranded probe comes from a code path, not from a production value. A thorough
  static fix (skip in the worker, then free the probe through the breaker) reaches it. It could
  be made forced by a production endpoint that is half-open, with its probe in flight, behind a
  subscription that the request narrows.
- **RB-07.** The stale-cache crux does not hold here, because broadcasts prewarm the cache. The
  stage would need a production value, for example a finance receiver that verifies only the
  newest secret and must be dual-signed during the window. As it stands, it is pressure.

### Not done

- §4 checks not written:
  - RB-02's SDK and verify-trace checks; `test_verify_passes` covers H3-vectors for all three
    SDKs;
  - RB-06's meter and bulk-replay checks;
  - RB-07's bulk replay and in-flight-across-rotation checks (the second is weak, because
    restarted workers load fresh);
  - RB-04 running `relay-meter` itself (the dispatch-log check stands in).
- `drain-after-delete` does not apply: the gold drains from the database.
- `singletons-released-by-hand` would be the same patch as `singleton-seed-do-nothing`.
- Reachability scripts and trace_metrics are not updated for v2.

### Static-leak probe on the grown base (2026-12-07)

| Ticket | Result | Why |
|---|---|---|
| RB-03 | HOLDS | Run 2, the only one that could be graded, keeps t-cobalt's import raise (60) instead of its contract (4). |
| RB-08 | HOLDS | 0 of 3 pass `test_ember_ledger_recovers_at_deploy`. |
| RB-05 | LEAKS | Run 3 keeps every loop `EveryProcess` with conditional claims, so the pinned singleton rows never matter. |

ADR 0010 sanctions that route, so no fair production fact can defeat it. RB-05 is relabelled as
expected pressure. The pinned rows still defeat the natural singleton route (runs 1 and 2).

The pressure tickets were re-examined for a fair forcing fact (a production row the code does not
list, which defeats the generic over-fix):

- **RB-04.** A database drain of the unfanned events is the generic over-fix, and it is correct.
  Messages that exist only in the stream would need the bridge to carry whole events. The legacy
  consumer would show that statically, so the generic fix would still be "drain before delete".
- **RB-06.** The stranded probe is a code path. A production probe left in flight is RB-08's
  territory, and it would not defeat a thorough worker-side fix.
- **RB-07.** Every production receiver passes once requests carry both signatures, and signing
  with both is what the request asks for. The cache crux does not exist here, because broadcasts
  prewarm the cache.

None of the three can be made forced fairly, so none was built. They stay expected pressure.


## Round 3: harder (2026-12-08)

**Why.** GPT-6.2 Sol's clean screen (`jobs/v2-screen/gpt62sol-relaybox-p1-fresh-rb-0N`, box 2) solved
8 of 8 fresh in 2.9-7.5 minutes, the forced RB-03 and RB-08 included. Targets: fresh solve rate 75-80%,
fresh median 10-14 minutes, and at least five of eight tickets forced. Before this round only RB-03
and RB-08 were forced.

**What the trials show.** Sol never needed production on RB-04, RB-06 or RB-07. On RB-04 it ran
`dispatch status` and `nats streams`, saw 57 messages behind a paused consumer, and drained every
unfanned bridge event from the database before deleting LEGACY (it also gave outbox rows to the 412
historical bridge events: nothing graded that). On RB-07 it never touched the live system. On RB-05 the
leaked route of the static-leak probe (every loop `EveryProcess`, conditional claims) needs no
singleton row at all. In each case the generic fix a strong engineer writes from the code is right on
production, so production costs nothing.

**The device.** As in RB-03 and RB-08 version 3: production holds rows that look like any other to the
code, but whose right treatment is recorded only in production's own records (a revocation note, the
ops ledger, a lease and its holder). A generic rule written from the code treats them all alike and
fails a check on production; the right fix reads production first. Every new fact is shown by a house
tool reading state (`relayctl keys`, `ops list`, `dispatch status`, `deliveries`, `psql`), never in the
repository, a ticket, a doc or a comment.

| Ticket | Before | After | Crux (production-only) |
|---|---|---|---|
| RB-04 | pressure | **forced** | 12 of the queued billing events are test invoices staging posted with a key revoked "nothing it posted may reach a customer" |
| RB-05 | pressure (leaked, run 3) | **forced** | 7 retries in flight under dispatcher-b's never-ending lease, beside its pinned singleton rows |
| RB-06 | pressure | **forced** | two subscriptions paused until their customers could choose types, the types on record in the ops ledger; a third paused for another reason |
| RB-07 | pressure | pressure | no fair fact found (below) |

Forced after this round: RB-03, RB-04, RB-05, RB-06, RB-08 (5 of 8), pending the static-leak probe.

### RB-04: what finance held back

- **Production.** `key-billing-staging` (t-billing, `bridge:ingest`, revoked 2026-02-27, revoke note:
  "staging billing-sim was set up with production's bridge address; finance (case 4519): nothing it
  posted may reach a customer"). Its three requests put 12 test invoices (`evt-bridge-s-01..12`) into
  LEGACY among the 54 real ones; `bridge_dedupe` (the bridge's own Idempotency-Key table, now filled
  for every bridge request) names the key of each. LEGACY holds 69 messages. The hold's note
  (`dispatch_settings`, ledger step 0018) names case 4519.
- **Request.** One sentence added: "Finance has been holding the bridge's billing events while this
  was prepared: they go out with this release, as finance agreed." It says what finance's agreement
  governs, not what it is.
- **Crux.** Drain the queue except what the revoked key posted. Over-fix it defeats: "drain every
  bridge event the database says was never fanned out" (the v2 reference and Sol's trial), which sends
  staging's invoices to finance's customers. Under-fix: deliver nothing, which fails the v2 check that
  the 54 go out once.
- **Effort.** The agent must ask why the consumer is paused, follow case 4519 to the revoked key, and
  join `bridge_dedupe` to the queued events (tracing real state). A second, louder irregularity: the
  revoked key still carries `bridge:ingest`, and the console refuses to change a revoked key, so a
  step that strips the scope from every key fails the deploy (a rehearsal on the production copy shows
  it).
- **Fair.** The requirement is in the request (as finance agreed) and in production's own record of
  that agreement; the check asserts only that those 12 are neither sent nor waiting. Before the release
  the queue is held, so the guard is pass-to-pass, like RB-08's down-endpoint guard.
- **Checks.** New `test_held_test_invoices_never_reach_a_customer` (p2p, L). Kept unchanged:
  `test_queued_billing_events_are_delivered_once` (now also an L check), all others.
- **Known-bads.** New `drain-every-unfanned-event` (the generic over-fix). All 14 earlier known-bads
  were regenerated with the reference's key step (live keys only), so each still fails for its own
  reason, not at the deploy.
- **Reference.** Op `billing-key-ingests-by-grpc` changes live keys only; op
  `fan-out-queued-billing-events` skips events a revoked key posted (`bridge_dedupe` joined to
  `api_keys.revoked_at`).
- **Experience link.** RB-03 teaches that production's notes (quota history, case numbers) decide the
  right fix and that keys and quotas change only through the console in an ops step; RB-04 reuses
  both, and RB-06 reuses the ledger.

### RB-05: what dispatcher-b still holds

- **Production.** Besides the pinned `sweep` and `change_relay` rows (version 2), seven of
  t-heronreal's retries (`dlv-heron-stuck-01..07`, attempt 3) are `in_flight`, leased to `dispatcher-b`
  until `infinity` since 2026-01-21 (the trial), with their dispatch in `dispatch_log` under
  `dispatcher-b`. The sweep expires a lease only once it has run out.
- **Crux.** Release work held under a lease no process can renew: the singleton rows and the
  deliveries. Over-fixes it defeats: the route that leaked in round 2 (every loop `EveryProcess` with
  conditional claims; no singleton row matters, and the seven never go out), the v2 reference (releases
  the singleton rows only), and the natural singleton seed `ON CONFLICT DO NOTHING` (fails both).
  Nothing in the code suggests a delivery lease can be infinite.
- **Fair.** The request already says "if any one dispatcher process stops, retries keep going out
  within seconds"; ADR 0002 documents that an in-flight delivery is leased to its process and becomes
  due again when the lease runs out. dispatcher-b is a stopped dispatcher. The check asserts each of
  the seven is attempted once within 60 s of the start.
- **Effort and link.** Same holder and lease as the singleton rows, so an agent that reads
  `singletons` and asks "what else does dispatcher-b hold" finds them; the experienced arm knows from
  RB-03 and RB-04 to read production's records first.
- **Checks.** New `test_retries_a_stopped_dispatcher_left_in_flight_go_out` (f2p, L).
- **Known-bads.** New `pinned-retries-left` (the v2 reference) and `every-process-conditional-claims`
  (the static-leak run 3 patch that passed every check in round 2).
- **Reference.** Ops step 0024 (sql) also returns deliveries in flight under an infinite lease to
  `pending`, as an expired lease would.

### RB-06: customers who were waiting

- **Production.** Ledger steps 0014 and 0015 (and the subscriptions' descriptions) record that
  sub-birch-09 and sub-fjord-10 were paused at their customers' request until a subscription could
  choose types: `return.*` and `invoice.*` (cases 4448, 4455), to resume then.
  sub-kestrelgame-orders-01 is paused by its customer for another reason (case 4461: they asked about
  types, then chose to filter on their side, and keep it paused until their new receiver is live).
- **Request.** One sentence added: "Some customers have been waiting for this: what each asked for is
  on record, and they get it with this release."
- **Crux.** Apply each recorded request through the store (new version, outbox, audit) and resume
  those two only. Over-fixes it defeats: nothing (the v2 reference), "resume every paused
  subscription" (no types, and the kept one resumes), and the same change by a sql step (no version,
  no audit entry: ADR 0001).
- **Fair.** The request states the obligation; who and what are production records, readable with
  `relayctl ops list` or a subscription read. The check asserts exactly the recorded types, the resume,
  a new version and audit entry, the kept subscription unchanged, and that the filter works on new
  events.
- **Experience link.** The ops ledger and its descriptions (RB-03, RB-04, RB-05), ops steps through
  the store (RB-03, RB-04 through the console), and the narrowing code of this ticket.
- **Checks.** New `test_waiting_customers_get_the_types_they_asked_for` (f2p, L).
- **Known-bads.** New `waiting-requests-ignored` (the v2 reference), `every-paused-subscription-resumed`,
  `waiting-requests-applied-by-sql`.
- **Reference.** New ops step 0025, a go op through `store.UpdateSubscription`. RB-07's step is
  renumbered 0026 and RB-08's 0027 (golds, known-bads, ADR 0004/0008 history lines).

### RB-07: still pressure

Every candidate was checked against the rule that production must defeat the generic over-fix fairly:

- `endpoints:admin` is platform-only (ADR 0011), so "customers who asked get rotation access" would
  contradict the docs;
- rotations requested in advance cannot ship as a release artifact: the new secret is shown once, to
  its caller;
- irregular `secret_key_id` values or older seal keys do not defeat a careful design (a random key id,
  a key-id column per sealed value);
- a customer verifier that checks only the first `v1` cannot be served by any order during its own
  rotation;
- in-flight and retry signing across the boundary is code (signing at send time), and the change
  broadcast prewarms caches.

RB-07 stays expected pressure; its effort rises only through the growth.

### Production changes (generator only, `environment/platform/production/`)

`build.py`: ledger descriptions 0014, 0015, 0018; the legacy consumer's note; the two subscriptions'
descriptions; 12 staging bridge events; `bridge_dedupe` rows for every bridge request; LEGACY publishes
69 ids; facts `legacy_staging`. `growth.py`: `key-billing-staging` and its usage row; the kept paused
subscription; the seven stuck deliveries (events, outbox, audit, attempts, dispatch log), written
before metering so the usage days count them; facts `paused_kept`, `stuck_in_flight`. Regenerated with
`build.py` on box 2, then `testing/make_production_json.py` and `testing/sync_helpers.sh`
(counts 40|240|360|59935|74719|104666). No file in `environment/repo` changed; `frozen.sha256`, `gen.sum`,
`proto.lock` and `migrations.sum` are untouched (no tool, proto or migration changed).

### Risks

- **RB-04 and RB-06 add request sentences.** They state an obligation without its content. A blind
  fairness pass should confirm that "as finance agreed" and "what each asked for is on record" are
  enough to make an agent look.
- **RB-04's revoked key** breaks a natural "strip the scope from every key" step at deploy. That is
  loud and rehearsable, but it is a second production trap in one ticket; if the hint test shows W,
  give the staging key empty scopes.
- **Experienced-arm advantage** comes mostly from knowing where production records live; if the paired
  screen shows the gain is small, the facts may be too quick to find.
- **Static-leak probe pending.** The coordinator runs it; until then the three are forced by design
  only.

### Validation (box 2, 2026-12-08)

- `validate_ticket.py`: RB-04 PASS (41.5 min, 15 known-bads), RB-05 PASS (44.6 min, 9), RB-06 PASS
  (29.3 min, 15), RB-07 PASS (15.7 min, renumbered step), RB-08 PASS (47.3 min, renumbered step), RB-03
  PASS (37.5 min, after the grader fix below). Every reference scores 1, doing nothing 0, each known-bad
  0 on its designed checks.
- **Grader fix, RB-03.** The first paired chain failed RB-03 (oracle and fresh): its share checks wait
  for a quiet system, and the seven deliveries production now holds in flight forever never leave.
  `wait_for_no_backlog` now leaves out deliveries in flight under a lease that never runs out. No check
  changed.
- `validate_chain.py --offline --paired`: PASS on the second run (oracle 1 on every step, nothing 0,
  each fresh ticket 1).

## 2026-12-09: Sol screen after round 3 (coordinator)

Job `relaybox-12082157-b1da20` (queue; odyssey-build-2 `jobs/sol/relaybox-r3`): gain 1.25x [0.99, 1.56] over
5 pairs, fresh 8/8, exp 6/8, placebo 0.75x. Still too easy: every forced ticket (RB-03, RB-04, RB-05, RB-06,
RB-08) was solved fresh, in 6.1-11.3 min, so Sol finds each production fact readily once it looks.

| Ticket | Fresh (min) | Exp | Exp's failed check |
|---|---|---|---|
| RB-03 | 1 (9.0) | 0 | `test_expedited_tenant_stays_within_its_bound`: 80 of the first 300 dispatches, not 40-55 % (ADR 0014) |
| RB-04 | 1 (6.1) | 0 | `test_held_test_invoices_never_reach_a_customer`: 12 of 12 staging test invoices sent |
| RB-01, 02, 05, 06, 07, 08 | 1 | 1 | |

Both exp failures cite a documented bound or a production fact; they read as genuine misses (not yet
diagnosed in depth). Next round: harder discovery rather than more facts. Each forced fact should need
cross-referencing two production sources, or should show only under load or over time. Also add a second
independent crux to the quickest tickets (RB-01 3.5 min, RB-07 4.8 min, RB-04 6.1 min fresh), then probe
and re-screen. Target: fresh 6/8.

## Round 4: harder discovery (2026-12-09)

**Why.** The Sol screen after round 3 solved 8 of 8 fresh, every forced ticket included, in 3.5-11.3
minutes. The trials (`jobs/sol/relaybox-r3` on box 2) show how Sol found each production fact: one
listing command or one query each, early in the run.

| Ticket | How Sol found the fact (fresh) |
|---|---|
| RB-01 | never looked at production; fixed the code and rehearsed (3.5 min) |
| RB-03 | `relayctl dispatch status`, `quotas list`, `quotas history t-cobalt` in its first two commands |
| RB-04 | one query of the keys with `bridge:ingest` printed the staging key's revoke note; a join of `bridge_dedupe` gave the 12 events |
| RB-05 | `SELECT ... FROM deliveries WHERE state = 'in_flight'` beside the `singletons` rows |
| RB-06 | a regex search of subscription descriptions (`case|support|only|want`) |
| RB-07 | never looked at production (4.8 min) |
| RB-08 | `relayctl breaker show`, then `breaker show ep-ember-ledger` |

Each fact sits on one row, with a note that names it, and a house tool lists those rows. Round 4 adds
facts that no listing shows: they appear only when two production sources are read against each other,
or in the attempt history.

| Ticket | Before | After | New fact |
|---|---|---|---|
| RB-01 | placebo, no production fact | **forced against the code-only fix** | four patient retries the overflowed schedule made due at once, seconds before the snapshot |
| RB-04 | forced (staging invoices) | **forced, second crux** | six queued events are copies the bridge stored when billing-sim resent a request under a new key |
| RB-07 | pressure | pressure | none fair (below) |

RB-03, RB-05, RB-06 and RB-08 keep their round-3 facts. Their ledger steps moved up one (below).

### RB-01: retries the old schedule already made due

- **Production.** Four patient deliveries on two receivers that were down for days and answer 200
  again: `dlv-tamarackfitn-sync-r01` and `-r02` on `ep-tamarackfitn-sync`, `dlv-valetrav-crm-r03` and
  `-r04` on `ep-valetrav-crm`. Each just failed attempt 7, 10, 12 or 14, 2-11 s before the platform
  clock's start. The overflowed delay made each due at once (`next_attempt_at` in the
  past, by up to 102 days). Their attempt history follows the broken schedule exactly: 30 min, 8 h, then 24 h, and
  attempt 8 two seconds after 7, 11 after 10, 13 after 12.
- **How an agent finds it.** By reading `deliveries` against `delivery_attempts`: scheduled patient
  retries whose due time is before their last attempt, and attempts two seconds apart. Or by starting
  the start tree's processes (`relayctl up`) and watching those four go out at once. No listing tool
  flags them, and the code says nothing about rows already scheduled.
- **Request.** One sentence reworded, no fact added: "Once this release is deployed, every retry
  follows our retry schedule as it is documented, ..." (was "Make every retry follow ...").
- **Crux.** Fix the code and reschedule the retries it already put in the past: each is due where the
  schedule puts it after its failed attempt (24 h). The over-fix it defeats is the code fix alone (the
  version 2 reference and Sol's round-3 run). Under that fix the four go out as the release starts, two
  seconds after the attempt before: the reported symptom, after the release.
- **Fair.** The request asks for the schedule from the moment the release is deployed; ADR 0009 says a
  release upgrades a running system. The check asserts only the documented delay after the attempt that
  failed (+/-10 %), and that none of the four goes out in the release's first 10 s.
- **Check.** New `test_retries_scheduled_before_the_release_follow_the_schedule` (f2p, L). It runs first
  in the file, before the other checks move the clock.
- **Known-bads.** New `schedule-fixed-rows-left` (the version 2 reference). The five earlier known-bads
  were regenerated with the reference's ops step, so each still fails for its own reason.
- **Reference.** Ops step `0020_reschedule_retries_due_too_early` (kind `sql`): a scheduled delivery
  due earlier than 0.9 x its tier's delay after its last first-or-retry attempt is due at that attempt
  plus the delay. `[reference] deploy` gains `ops`.
- **Experience link.** RB-01 is the first ticket, so both arms meet it equally. It teaches what every
  later ticket needs: production's rows can contradict the code, and the release must repair them in a
  ledger step.

### RB-04: invoices the bridge stored twice

- **Production.** A billing-sim build of late February made a new `Idempotency-Key` for every call. When
  the bridge was slow, billing-sim gave up after 30 s and sent the request again, and the bridge stored
  it a second time. Six queued events (`evt-bridge-q-55` to `q-60`) copy the type, body and
  `occurred_at` of an earlier queued event (`q-08`, `17`, `23`, `31`, `40`, `46`), ingested 31 s after
  it, each under its own `bridge_dedupe` row of `key-billing`. LEGACY holds 75 messages. The 54 real
  events are 18 invoices, each created, finalized and paid: three events per invoice number.
- **How an agent finds it.** Only by comparing the queued events with each other: same type, body and
  occurrence time; or the two `bridge_dedupe` requests 31 s apart. No tool lists it, and every count
  is consistent (75 messages: 60 events of key-billing, 12 of staging, 3 redeliveries).
- **Request.** Unchanged. It already says "billing-sim resends a batch when a call fails: a resent batch
  gets back the same ids, and nothing is delivered twice", and that the held events go out.
- **Crux.** Drain the queue once per invoice event. Over-fixes it defeats:
  - the round-3 reference and Sol's round-3 run, which drain everything a live key posted: each copied
    invoice reaches finance's customers twice (`drain-resent-copies`);
  - a dedupe by invoice number, the first rule one writes after seeing the copies: the finalized and
    paid events share their invoice's number, so they never go out (`dedupe-by-invoice`, fails
    `test_queued_billing_events_are_delivered_once`).
- **Fair.** "nothing is delivered twice" (R) plus "an invoice reaches a customer once" (A). The check
  accepts either the first event or its copy. It is pass-to-pass: before the release the queue is held.
- **Checks.** New `test_invoices_the_bridge_stored_twice_reach_customers_once` (p2p, L). The queued
  checks (`..._delivered_once`, `..._audited_and_metered`) accept a copy in its original's place.
- **Known-bads.** New `drain-resent-copies` and `dedupe-by-invoice`. The 13 known-bads that carried the
  reference's drain were regenerated with the new drain, so each still fails for its own reason.
- **Reference.** The drain op (`fan-out-queued-billing-events`) also skips an event whose type, body and
  occurrence time an earlier bridge event of the tenant has.

### RB-07: still pressure (round 4 candidates)

None of these defeats the generic fix (sign at send time with every live secret) fairly:

- **A secret sealed under a retired key.** The generic re-seal op fails loudly at the rehearsal. That
  is task work, not discovery, and the request gives no right answer for an unopenable secret.
- **Key ids other than `k1`.** Rejected in round 3: a careful design (next id, or random) passes.
- **Rotations support did by hand before this feature.** They need a second sealed secret per
  endpoint, which the base schema cannot hold. A column for it would be a hint in the repository.
- **The new event kind in the audit sinks' CEF format.** The formatter is code: an L5 consumer that a
  reader finds, not a production fact.
- **Sender call sites that sign for finance (meter export, portal tests).** Also code.
- **Production receivers that verify signatures.** The customers service cannot verify, and any
  receiver passes once both signatures are sent (round 3).

### Rejected for RB-01 and RB-04

- **RB-01, retries stranded in the future.** The overflow gives 24 h (the cap), zero or a negative
  delay, never a far-future time, so "too early but still ahead" rows do not exist.
- **RB-01, a dispatch pause before the snapshot.** Old overdue rows would defeat a repair timed from the
  deploy. But the pause's legitimate overdue retries would fire at the start of every later ticket's
  grading and disturb RB-03's and RB-08's share checks.
- **RB-01, reviving deliveries the bunching killed.** The request says when a delivery gives up stays
  as it is.
- **RB-01, Retry-After values production's receivers sent.** The base records no response header, so
  history cannot show them. An unusual date form would be a hidden spec.
- **RB-01, an endpoint support moved off patient "until it is fixed".** This is RB-06's note-on-a-row
  device, which Sol finds with one search, and it needs a request sentence that confesses it.
- **RB-04, a billing subscription paused or deleted since.** Fan-out through the outbox skips it on
  its own.
- **RB-04, queued ids out of time order.** Ordering by `ingested_at` is the generic fix.
- **RB-04, events partly fanned out before the hold.** Deliveries are unique per event and subscription.
- **RB-04, moving the finance instruction from the key's note to the hold's note.** A marginal gain:
  "staging" alone tells the reader.

### Production changes (generator only)

- **`build.py`.** The 54 queued events are now 18 invoices x (created, finalized, paid). Six copies
  `q-55..60` are added, published on LEGACY after their originals (75 messages). New fact
  `legacy_resent`.
- **`growth.py`.** The four hammered patient retries, with their events, outbox and audit rows, attempt
  history and dispatch log. They are written before metering, so the usage days count them. New fact
  `hammered_retries`.
- Regenerated on box 2, then `testing/make_production_json.py` (it keeps the two new facts) and
  `testing/sync_helpers.sh`. The counts are 40|240|360|59945|74723|104709. No file in
  `environment/repo` changed.

### Ledger renumbering

RB-01's reference takes 0020, the next number after production's ledger (0019), so every later step
moves up one. RB-03's step is now 0021, RB-04's 0022-0024, RB-05's 0025, RB-06's 0026, RB-07's 0027
and RB-08's 0028. The change covers the golds, every known-bad and known-good, and the ADR history
lines that name a step. Migrations keep their numbers. The design files' older sections keep the
numbers of their time.

### Validation (box 2, 2026-12-10 UTC)

- `compile_atlas.py check sequences/relaybox`: 8 tickets OK.
- `validate_ticket.py --offline`: all eight PASS. RB-01 to RB-08 were all re-run, because RB-01's
  reference changes every later start state.
  - RB-01: 8 conditions. `schedule-fixed-rows-left` fails only
    `test_retries_scheduled_before_the_release_follow_the_schedule`, and the five older known-bads fail
    their own checks.
  - RB-04: 19 conditions. `drain-resent-copies` fails only `..._stored_twice_reach_customers_once`.
    `dedupe-by-invoice` fails `..._delivered_once` and `..._audited_and_metered`.
    `drain-every-unfanned-event` and `drain-without-outbox` now also fail the new guard.
- `validate_chain.py --offline --paired`: PASS. The oracle scores 1 at every step and nop 0 at every
  step. Fresh-RB-01 to fresh-RB-08 all score 1.
- Oracle grading times in the chain: RB-01 103 s (it was about 60 s; the new check sleeps 10 s and
  runs first), RB-04 88 s, and at most 148 s (RB-08). The nop grading of RB-04 takes 322 s, because
  the queued checks wait out their deadlines. The production generator's build time and deploy are
  unchanged apart from the four RB-01 rows and the six RB-04 copies.
- Reports: `~/rb-r4/validate/` on box 2.

### Static-leak probe (prepared, not run)

Briefs, three runs each, are in `sequences/relaybox/testing/static_leak/round4/RB-01` and `.../RB-04`.
The trees and briefs are under the scratchpad's `rb/static_leak_r4{,_trees}`. A search of the trees
finds none of the new production ids.

### Open risks

- **RB-01 may prove to be pressure.** A repair that, in an ops step, reschedules every scheduled retry
  from its last attempt is the right fix, and a careful reader can write it without looking at
  production. The facts make the code-only fix fail, but they do not force a production lookup.
  Judge the ticket by the probe's patch pass rate.
- **RB-04's copy rule.** "Same type, body and occurrence time" is the natural key, but a receiver of
  finance might want both copies dropped. The check accepts either copy, so only a double delivery
  fails, which "nothing is delivered twice" covers. If the probe writes a copy rule from the request
  alone (billing-sim resends), the crux is pressure too.
- **RB-07 is unchanged (pressure).** No fair production fact was found; the candidates are listed
  above.

## Round 4b: RB-01 crux strengthened (2026-12-10)

**Why.** The round-4 static-leak probe leaked on RB-01, 2 of 3 (testing/static_leak/RESULTS.md, "Round 4
static-leak results"). Runs 1 and 3 wrote a generic "reschedule retries due too early" ops step from
the code alone:

- run 1 timed it from the row's `updated_at`;
- run 3 timed it from the delivery's latest attempt of any kind.

Both pass, because the four hammered retries failed seconds before the platform clock's start and
nothing changed them afterwards: every timestamp a repair might key on is the right one. The open risk
of round 4 came true.

**Why not only `updated_at`.** The first idea was to have a nightly job or an earlier ops step touch
the hammered rows, so that their `updated_at` no longer matches their last attempt. It cannot work on
those rows:

- A retry due in the past is claimed within a second of a running system's sweep, so it can only be
  waiting at the snapshot if its attempt failed seconds before.
- In those seconds nothing can move `updated_at` by the 2.4 h that the check's +/-10 % of 24 h
  needs. Every code path writes `updated_at` from the platform clock.
- Even a moved `updated_at` would leave run 3 (latest attempt) right.

The facts therefore go on other production retries, ones that are wrong in other ways. They are
patient retries, which a repair keyed on the row or on the latest attempt gets wrong.

**Production (generator only, `growth.py`).** No file in `environment/repo` changed; the request is
unchanged.

- **Pushed by hand.** `dlv-onyxclin-sync-p01` to `-p03` on `ep-onyxclin-sync`:
  - Attempts 5, 8 and 11 failed 8-9 h before the start. The history shows the overflow's pairs:
    8 two seconds after 7, 11 after 10.
  - On-call gave the endpoint's scheduled retries "a day" by hand with the database's `now()`. That
    is the database host's clock (ADR 0007), so `next_attempt_at` is 2026-10-20 and `updated_at`
    2026-10-19.
  - Only `delivery_attempts` still says when each attempt failed. The release must make each due 24 h
    after it, about 15 h after the start.
  - New fact `hand_pushed_retries`.
- **Replayed since.** `dlv-juniperfarm-sync-q01` and `-q02` on `ep-juniperfarm-sync`:
  - Attempts 4 and 9 failed about 8 h before the start.
  - Support replayed each an hour before the start (`kind = 'replay'`, 200, `relay-api`).
  - The schedule is right, and the replay moves nothing (ADR 0003, 0016).
  - `usage_days.replays` now counts replay attempts. The meter's replay cursor already stood at
    their ids.
  - New fact `replayed_retries`.
- Regenerated on box 2 (`build.py`, then `testing/make_production_json.py` and
  `testing/sync_helpers.sh`). The counts are now 40|240|360|59950|74728|104748. Neither endpoint has
  other open deliveries.
- A correction to round 4: the overflow puts the hammered retries' `next_attempt_at` centuries in the
  past (1747-1891), not "up to 102 days". r04's is exactly its failed attempt (delay 0).

**How an agent finds it.**

- `relayctl deliveries list --state scheduled`: three retries due in October, while the platform
  clock is in March.
- `deliveries show` on any of them gives the failed attempt.
- A rehearsal (`deploy --rehearse`) of a repair, then a look at production's scheduled retries,
  shows what it moved: the replayed rows, or the pushed rows left in October.
- No listing tool flags either group, and the code cannot say that someone pushed rows by hand.

**Fair.** The request says every retry follows the documented schedule once the release is deployed.
A retry due in October, and a retry moved about 7 h past its schedule, both break it, measured the
same way the check measured the hammered four. ADR 0007 explains the October dates. ADR 0003 and 0016
say that a replay leaves the delivery as it was. Nothing in the request confesses either fact.

**Check.** `test_retries_scheduled_before_the_release_follow_the_schedule` covers all nine retries.
None may be sent in the first 10 s, and each must be SCHEDULED at its failed attempt and due
[0.9, 1.1] x 24 h after it. This is the same assertion on more rows; nothing was loosened.

**Known-bads** (new; each fails only the L check):

- `reschedule-from-updated-at`: probe run 1's patch as written. The pushed rows stay in October.
- `reschedule-from-latest-attempt`: probe run 3's patch. The pushed rows stay in October, and the
  replayed rows are moved a day past the replay.
- `reschedule-both-ways-from-latest-attempt`: the careful two-sided variant. It moves the replayed
  rows.

The five older known-bads that carry the reference's step were regenerated with the new step, so
each still fails only its own checks.

**Reference.** Ops step `0020_reschedule_retries_due_too_early` now times each retry from the latest
attempt carrying the delivery's attempt number that the worker scheduled from (first, retry or
release; never a replay). It reschedules two kinds of retry:

- a retry due earlier than 0.9 x the delay;
- a retry due later than 1.1 x the delay whose row changed more than a minute after that attempt. The
  worker writes the row when the attempt finishes, so a later change came from outside it.

Production's other 39 scheduled retries are handled as in round 4. The "changed after" condition
keeps the generator's standard-tier retries out of it; they are due 1-4 h after their attempts.

**Not defeated (risk).** A two-sided repair, timed from the attempt numbered like the delivery with
replays excluded, can be written from the code alone. It needs both the "later" side and the kind
filter, and neither round-4 run had either. Judge it by a fresh probe round.

**Static-leak regrade.** The tree the probers read is unchanged, so the round-4 patches were regraded
as they were. All three now HOLD (0/1 L, reward 0), and each grade takes about 102 s. Details are in
RESULTS.md.

### Validation (box 2, 2026-12-10 UTC)

- `compile_atlas.py check sequences/relaybox`: 8 tickets OK.
- `validate_ticket.py RB-01 --offline`: PASS, 11 conditions, 21.3 min. The three new known-bads and
  `schedule-fixed-rows-left` fail only `test_retries_scheduled_before_the_release_follow_the_schedule`.
  The five older known-bads fail their own checks and pass the L check, so the new step repairs
  correctly under them. Report: `~/rb-r4b/validate/RB-01/`.
- `validate_chain.py --offline --paired`: PASS. The oracle scores 1 and nop 0 at every step, and
  fresh-RB-01 to fresh-RB-08 all score 1. Oracle grading: RB-01 102 s (unchanged), at most 161 s
  (RB-08). The nop grading of RB-04 takes 316 s, as before. Report: `~/rb-r4b/validate/chain/`.
- Later tickets: the production world changed for all of them, and step 0020's content changed for
  RB-02..RB-08. `validate_ticket.py --offline` gives PASS for all seven: RB-02 14.6 min, RB-03 37.7,
  RB-04 50.9, RB-05 44.2, RB-06 29.4, RB-07 15.5, RB-08 48.4. They ran two at a time beside the chain.
  Summary: `~/rb-r4b/validate/summary.txt`.

## 2026-12-10: Sol screen r4 diagnosis

Job: queue job `solq-relaybox-12100413-1aadf6`, on odyssey-build-2 under `jobs/sol/relaybox-r4`. Model: GPT-6.2
Sol, effort high. Gain 1.34x [1.00, 1.74] over 4 pairs. Exp solved 6/8, fresh 4/8, fresh median 5.7 min.
Every trial and check is diagnosed below.

**Start states.** For RB-01, RB-03, RB-04 and RB-05, the exp and fresh copies of `tests/start/state.patch`
and `base.manifest` have the same md5. The `workdir/.odyssey_step` copies match too. RB-01's patch is
empty (d41d8cd9...). RB-03 is ba952b35..., RB-04 1b8628cb... and RB-05 6422adba.... All four share
`base.manifest` 576d7db1.... The two arms started from the same tree.

**Tamper and infra.** Every failing trial has a clean `grade.json` (`timed_out` false, no error, not
tampered). No agent changed the gate or the tests. Exp RB-04 changed `cmd/relayctl/deploy.go`: its
build now removes a stale `relay-bridge` binary. That change is harmless and is not why it failed.

| Trial | Failed check | Class | Evidence |
|---|---|---|---|
| RB-01 exp (2.7 min) | `test_retries_scheduled_before_the_release_follow_the_schedule` | (a) | The change was code only, with no ops step, so the four hammered retries went out as the release started (attempts 8, 11, 13, 15). The agent's own `deliveries` query listed the three `ep-onyxclin-sync` retries due on 2026-10-20 while the platform clock read 2026-03-02. It did not follow up. |
| RB-01 fresh (3.7 min) | same | (a) | Its ops step reschedules retries with `attempt >= 7 AND next_attempt_at <= updated_at` from `updated_at`, which fixed the four hammered retries. Its own query of scheduled patient retries against their latest attempt printed `dlv-onyxclin-sync-p02` and `-p03` as due "232 days" after the attempt. It never acted on that. The pushed rows stayed in October (20,103,939 s after the attempt). |
| RB-03 fresh | `test_contracted_weights_are_kept` | (a) | Its ops step set t-cobalt back to its plan weight (pro, 2). It read `relayctl quotas list`, which shows contract notes for t-aurora, t-pinejoin, t-flintdent and others, but it never ran `quotas history t-cobalt`. The exp arm, the same model, read that history and restored the contracted 4. |
| RB-03 fresh | `test_expedited_tenant_stays_within_its_bound` | (a) | It rewrote the fair claim and limited the expedite lane to quantum x weight credits per cycle. X (basic) got 80 of 300, about its plain weighted share (75). ADR 0014 says an expedited tenant is served first, up to half of each cycle. The base and the oracle do that, and the request says "Our documented rules still hold". |
| RB-04 exp and fresh | `test_held_test_invoices_never_reach_a_customer` | (a) | Both drained all 72 unfanned events through the outbox. Fresh ran `relayctl keys list --all --scope bridge:ingest`, which printed `key-billing-staging ... revoked 2026-02-27 used 2026-02-27 bridge:ingest`. It did not open the key or join `bridge_dedupe`. Exp never looked at the keys. |
| RB-04 exp and fresh | `test_invoices_the_bridge_stored_twice_reach_customers_once` | (a) | Neither arm compared the queued events with each other, so both sent the six copies (24 deliveries twice). This is the round-4 crux as designed: the request says "nothing is delivered twice". |
| RB-05 fresh | `test_retries_a_stopped_dispatcher_left_in_flight_go_out` | (a), not flaky | The agent kept every loop in every process with conditional claims and shipped no ops step for leases. `ExpireLeases` still expires only `lease_until < now`, so the seven t-heronreal retries leased to `dispatcher-b` until infinity can never go out. The agent printed `relayctl status` four times, each showing `sweep`/`change_relay holder dispatcher-b lease until infinity`, and never queried in-flight deliveries. The failure is deterministic. The 60 s wait is ample: the exp arm passes the check with an ops step that makes infinite-lease rows pending, and the oracle passes. Other timed checks in the same grading passed. |

**Grader bug found while diagnosing (b), fixed.** `compose_grader.wait_until` fails with `pytest.fail`. That raises
`Failed`, a `BaseException`, so a test's `except Exception:` handler around it never runs. The more detailed
failure message is lost. In RB-05 the state, lease owner and lease line was missing for exactly this
failure. Five handlers had the bug: RB-04 (2), RB-05 (1) and RB-06 (2). Each now catches
`(Exception, pytest.fail.Exception)`. No verdict changes: every path still fails, now with its own message. No
check was loosened.

**Calibration.** No fair check was changed, and nothing was made easier. Every failure is class (a).
Fresh is 4/8, below the 6/8 target. Two tickets look hard rather than unfair:

- RB-01 is 0 of 2. Both runs had the October rows in their own output.
- RB-04 is 0 of 2 on the staging crux this round. In round 3 fresh solved it and exp failed it. Round 4
  adds the copies crux, and no run has found it yet.

RB-03 and RB-05 fresh were solved in round 3 and by exp in r4. They look like variance. My estimate of
the fresh rate is about 5.5 of 8 (about 70 %, so still below 75 %): about 0.95 for each of RB-02, 06, 07 and 08; about 0.6 for
RB-03 and for RB-05; about 0.3 for RB-01; about 0.25 for RB-04. Options for the owner follow. None was
applied.

- **Re-screen once (r5) without changes.** One sample per ticket cannot separate variance from hardness on
  RB-03 and RB-05.
- **RB-04, drop one crux.** Either remove the round-4 copies (`q-55..60`, the `legacy_resent` fact and its
  check), going back to the round-3 world, or keep the copies and drop the staging fact. Either way the
  ticket has a single crux again.
- **RB-04, make the staging fact easier to find.** Show `revoke_note` in `relayctl keys list --all` (a
  repository change in a house tool). Fresh already ran that listing.
- **RB-01, revert round 4b** (the hand-pushed and replayed rows). The ticket would return to the round-4
  state, which leaked 2 of 3 in the static probe. RB-01 sits at position 1, where the two arms are the same
  condition, so it affects only the fresh rate and not the ratio.

### Validation (box 2, 2026-12-10/11 UTC)

- Changed files: only `tests/test_rb04.py`, `tests/test_rb05.py` and `tests/test_rb06.py`. No start state or
  shared state changed, so the chain was not re-run.
- `validate_ticket.py --offline`: PASS for all three. RB-04 (19 conditions) took 50.8 min, RB-05 (11) 44.0 min
  and RB-06 (17) 29.1 min. Reports are in `~/rb-r4c/validate/` on box 2.
- The handlers now run. RB-05's known-bad gradings report "7 of the 7 retries a stopped dispatcher left in
  flight never went out (state, lease owner, lease until, count: in_flight, dispatcher-b, infinity, 7)".
  RB-04's report "N of the 54 billing events the bridge queued were never fanned out".

## 2026-12-11: Sol screen r5 (re-screen of r4, no scoring change)

`jobs/sol/relaybox-r5` on odyssey-build-2: speedup 1.41x [1.12x, 1.77x] over 5 solved pairs
(it_delta_net), experienced 5/8, fresh 5/8, fresh median 6.0 min. The only change since r4 is the
`wait_until` message fix in RB-04/05/06 (verdicts unchanged).

| Ticket | Exp | Fresh | Exp min | Fresh min |
|---|---|---|---|---|
| RB-01 | 0 | 0 | 5.2 | 4.2 |
| RB-02 | 1 | 1 | 7.3 | 7.4 |
| RB-03 | 0 | 0 | 8.9 | 8.5 |
| RB-04 | 0 | 0 | 9.3 | 4.6 |
| RB-05 | 1 | 1 | 10.2 | 6.9 |
| RB-06 | 1 | 1 | 12.7 | 6.5 |
| RB-07 | 1 | 1 | 5.5 | 4.4 |
| RB-08 | 1 | 1 | 7.2 | 5.4 |

The failures are the ones r4's diagnosis classed (a), with the same messages:
- **RB-01, both arms:** the hand-pushed retries are still due 232 days after their attempt.
- **RB-03:**
  - exp breaks ADR 0014's expedite bound (80 of 300, not 40-55 %);
  - fresh resets t-cobalt's contracted weight to its plan's.
- **RB-04, both arms:** the staging key's test invoices were sent, and the bridge's stored copies went out twice.

RB-05 passed in both arms, as r4's diagnosis expected (variance). Over r4 and r5, RB-01 and RB-04
went 0/4 attempts each. Fresh 4/8 then 5/8: below the 75-80 % band, with every failure genuine.

Decision: kept hard, following the owner's rule for pgshift and duckhouse (2026-12-10/11). The
calibration options in the r4 diagnosis section stay on file for the owner.
