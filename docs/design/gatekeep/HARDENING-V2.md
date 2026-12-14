# gatekeep hardening, version 2: design

Status: design, 2026-12-05. Built to its wall and cruxes on 2026-12-06: see "v2 build" at the end,
which records where the build departs from the text above.

Sources: [relaybox's HARDENING-V2.md](../relaybox/HARDENING-V2.md) (the worked example, whose
structure this follows), the relaybox rescreen digest (sections 3-4), the relaybox static-leak
results including the version 2 pilot of 2026-12-06 (`sequences/relaybox/testing/static_leak/RESULTS.md`),
`scripts/qa/README.md`, [PRINCIPLES.md](../../PRINCIPLES.md) sections 6-7,
[HARDENING.md](../HARDENING.md) section 7, [BUILD.md](../BUILD.md) ground rules,
[PLATFORMS.md](../PLATFORMS.md), [REQUESTS-V2.md](../REQUESTS-V2.md) (gatekeep section),
[SEQUENCE.md](SEQUENCE.md), the ticket designs in `tickets/` (each with its "Request v2" and
"Hardening" sections), and the built sequence: the base tree, the platform files, the requests and
the reachability probes in `sequences/gatekeep/`.

No static-leak probe has been run on gatekeep yet. Section 1 is a reading of the start trees
against the relaybox evidence; phase A0 (section 7) runs the probe to confirm it.

## 0. Summary

- **Where gatekeep stands.** It was built hard from the start: requests are v2-compliant and
  every late ticket has L1 facts with reachability probes. But every one of those L1 facts is a
  property of code, config or seed data in the repository. Running the gateway *confirms* them;
  nothing *requires* running to find them. Checked against the relaybox evidence, all 17 L1 facts
  of GK-02 to GK-08 are readable directly from a named file. Two crux causes (GK-06's open rule,
  GK-07's support scope) are also inferable by elimination, because the policy bundles enumerate
  every rule that could allow the reported request. gatekeep has **no production state at all**.
  Tenants, plans, issued tokens, API keys, bots and children are seed files, and the house tool's
  full source (124k characters) is in the tree. Expect relaybox's result or worse: about 95%
  solved, in minutes, with no reproduction.
- **The wall.** Production moves into a Postgres snapshot under `environment/platform/initdb/`,
  restored into a template database at every initdb. Every restart of `db` (setup's reset,
  grade-reset) therefore restores production. It holds the tenants, every credential, tenant
  settings, the policy history including two emergency bundles pushed live that the repository
  never absorbed, and 14 days of access records saying which rule decided each request. **No
  `scripts/atlas` change and no new service** (`db` stays the only reset service). The house tool
  `gatectl` becomes an external binary, its source under `environment/platform/gatectl/`.
- **Cruxes that need the data to write the fix.** The relaybox pilot showed that hiding a
  production *trigger* is not enough. If the defect is a visible code/ADR mismatch, a careful
  reader fixes it generically and passes without ever seeing production. Each v2 crux here is
  built so that the fix itself names production objects:
  - GK-03: which route carries legitimate encoded slashes;
  - GK-05: which live-only bundle names `basic:*`, and which of its rules must survive;
  - GK-06: which old tokens are entitled to export;
  - GK-07: which live-only grant lets a contractor across tenants, and which internal service shares
    that bundle;
  - GK-08: which tenants' contracts set their own cap, and under which settings key.

  The natural static solution fails a graded check in every case. Under the patch-pass probe
  (PRINCIPLES 7.8 as amended 2026-12-06; relaybox's v2 pilot leaked through generic over-fixes)
  section 5 lists each crux's careful generic fixes and what defeats them. **GK-07 is downgraded
  to expected pressure:** a code-level tenant guard that exempts our own (platform) credentials
  passes without knowing the live grant, and no production row defeats it without contradicting
  the request. GK-06 needed one repository change to stay forced (the scope's introduction date
  leaves the changelog); GK-08 gains decoy settings; GK-03 and GK-05 stand.
- **Honest exceptions.** GK-01 is the placebo and stays static. GK-02 and GK-04 are features with
  no production crux. Their v2 role is to plant consumers (L5) and pay navigation.
- **Repository growth:** about 1.2 M characters (from 349k today, or about 185k once the tool
  source and seeds leave), in eight real subsystems:
  - a console;
  - token issuance and key rotation;
  - access records;
  - metering;
  - audit export;
  - partner SDKs;
  - policy tests and explain;
  - observability.

  Each one is a consumer some ticket must keep whole. Build cost L (9-13 agent-days, Rust).
- **Environment noise (two likely, one known):**
  - The far-future mtimes (2099) probably make *every* `cargo build` recompile all workspace
    crates. That is about 3 s today and would be minutes after growth.
  - `cargo` is probably missing from a login shell's `PATH` (Debian's `/etc/profile`, the same
    trap as relaybox's `go`).
  - Both have small sequence-side fixes.
- **Pilot:** GK-05 and GK-06 end to end (GK-07, first chosen, is now expected pressure; its
  read-only patches are still graded in the pilot). Phases A0 (probe v1, noise probes) and A (wall plumbing, neutral snapshot) can
  start now; phase B waits for relaybox's pilot decision.

## 1. What leaks today, ticket by ticket

Method: for each ticket, the start tree (base plus earlier gold patches), the request, and the L1
facts listed in its Hardening section and reachability probe. Each L1 fact is classed as
**read** (a file states it or the code plainly does it), **eliminated** (the repository enumerates
a small set of candidates and the symptom picks one, as in relaybox's RB-03 wall control), or
**run-only** (no file states or implies it). The relaybox evidence is the yardstick:

- Sol read a quarter to a half of the repository before its first edit (80-120k characters by
  12 s);
- no run reproduced anything before editing;
- in the relaybox pilot, every code defect that contradicts an ADR was found read-only at high
  confidence.

gatekeep's tree is 349k characters (243k of Rust, of which 124k is `tools/gatectl/`; 28k of
issued tokens in `db/seed/tokens.sql`). That is the same size class as relaybox's 386k.

| Ticket | L1 facts (Hardening section) | Class | Files that give it away |
|---|---|---|---|
| GK-01 (placebo) | none by design; cause v4's `invoice:export` | read (by design) | `policies/tenant/tenant-isolation.v4.toml` (rule `allow-own-exports`), `db/seed/plans.sql:9` (`invoices:export` in the catalog), `crates/gk-policy/src/reload.rs:28` (`CompiledBundle::empty`), `CHANGELOG.md:3-4` |
| GK-02 | (a) the limits slot commits at admission, before policy | read | `crates/gk-gateway/src/layers/limits.rs:32-34` (`grant.commit()` straight after `Admission::Admit`) against `docs/adr/0005-limits-and-audit.md:22-24` |
| | (b) the taxonomy reaches the gateway with the config deploy | read | `tools/gatectl/src/deploy.rs:134-180` (`errors/taxonomy.toml` into `gk.settings`), `crates/gk-core/src/error.rs` (`entry()` fallback) |
| GK-03 | (a) the proxy forwards the raw request target | read | `crates/gk-gateway/src/proxy.rs:40` (`parts.uri.path_and_query()`) |
| | (b) a dotted bulk export routes as a file read | read | `crates/gk-core/src/path.rs` (`normalize_v1` resolves no dot segment), ADR 0004:38 (the consequence line gives the exact example) |
| | (legacy `%2F` works by accident) | read | `gateway/routes.toml` (`encoded_slash = "pass"` on the legacy routes), ADR 0004:30-31, `tools/partner_report.sh:3`, `docs/architecture.md` (reports-svc row: `Q3%2F2026`) |
| GK-04 | (a) the limit key and `X-GK-Principal` are one identity | read | `crates/gk-limits/src/key.rs:19` (`p.id()`), `crates/gk-gateway/src/proxy.rs:38` (`p.id()`) |
| | (b) seeds run after migrations | read | `db/README.md` ("after the migrations"), `tools/gatectl/src/deploy.rs` |
| | the four widened children | read | `db/seed/tokens.sql` (`token_children` rows with their scopes) |
| GK-05 | (a) other layers' bundles name `basic:*`; the compiler refuses unknown kinds | read | `policies/tenant/partners.v1.toml`, `policies/platform/support-tools.v2.toml` (`rg basic:` finds both), `CHANGELOG.md:29-32` names both, `crates/gk-policy/src/compile.rs` |
| | (b) `tenant_param` pinned for Basic only | read | `crates/gk-gateway/src/layers/tenant.rs:34-36` |
| | (c) children share the integration token's legacy bucket | read | `key.rs:19-20`, `principal.rs` (`root()`), GK-04's ADR 0002 paragraph |
| GK-06 | (a) a version that drops a rule without `retires` is refused | read | ADR 0003:38-40, `compile.rs` (supersession) |
| | (b) a route bundle governs only the routes it lists | read | `policies/route/bulk.v1.toml` (`routes = [...]`), `files.v1.toml` |
| | (c) enterprise credentials pass the platform layer | read | `db/seed/plans.sql:1-2,46`, `support-tools.v2.toml`, ADR 0003:31 |
| | the cause itself (`bulk-export-migration`) | read **and eliminated** | `CHANGELOG.md:14-17` ("Temporary ... remove it then"), `CHANGELOG.md:12` ("every ingest worker now carries `bulk:export`"), the rule's own `note` in `bulk.v1.toml`. Without them it is still the only rule in `route/bulk` that allows an export without `bulk:export`; a contractor with `orders:read` picks it out. |
| GK-07 | (a) the reads follow `support:read`, decided in the platform layer | read **and eliminated** | `support-tools.v2.toml` (`support-read-all`), ADR 0003:31 ("a platform allow is final (the support console reads across tenants ...)"), `plans.sql:1-2,46` (enterprise carries `support:read`), `db/seed/tokens.sql` (t-acme's integration token holds it), `db/seed/api_keys.sql` (t-acme's `warehouse` key holds it). Without the seeds: `support-read-all` and `sync-read` are the only cross-tenant allows in the tree, and the sync key is the platform's, so the cause follows. |
| | (b) issued credentials keep their scopes | read | `plans.sql:30-31` ("A credential keeps the scopes it was issued with (ADR 0002)") |
| GK-08 | (a) the registry drops a limiter whose `build` fails | read | `crates/gk-limits/src/registry.rs:97-105` (`Err(e) => eprintln!(...)`, no instance) against ADR 0005's "no deploy loosens a limit" |
| | (b) the response head and the end of the body are two moments | read | `crates/gk-core/src/body.rs` (`TrackedBody`, `on_complete`), ADR 0001:22-24 |

**Verdict per lever, against the relaybox findings.**

- *"Found by running"* in gatekeep means "confirmed by running". Every reachability probe shows
  a behaviour whose cause is one file away from the symptom. None needs a value that exists only
  in the running system. That is relaybox's L1 failure without even the ops-step indirection.
- *Requests.* REQUESTS-V2 already removed component names and ADR numbers (19 changes across five
  sequences, 5 in gatekeep). That fixes the reading-list effect (digest pattern 4), but it moves no
  fact out of reach. Requests that name the reported credentials (GK-06, GK-07) narrow the
  elimination set further.
- *L4 (procedures learned by failing).* `retires` is still stated in ADR 0003:38-40. The gate's
  source (`tools/gatectl/src/rules/*.rs`, 54k) shows every exact matching rule before writing.
  Sol never failed a readable gate in relaybox.
- *L6 links* (#24 GK-04 → GK-05, #26 GK-01/02 → GK-08, #27 GK-01 → GK-06) are real design
  tensions. They are also visible code/ADR mismatches that the pilot shows a careful reader
  resolves. Keep them as solve-rate pressure, not as forced discovery.
- *Size.* After v2's moves the tree would shrink to about 185k. Without growth, a fresh agent reads
  all of it in one or two calls.

## 2. Design rules as they apply to gatekeep

These are HARDENING.md section 7 and the owner's rules, plus one rule sharpened by the relaybox
pilot of 2026-12-06.

1. **Determinism by triggering case.** Each crux names its X: a production row, a live-only
   bundle, a request shape in the access history, a tenant setting. The trigger is reached from
   the start state with house tools (`gatectl`, `psql` as the builder, `curl`, the house clock,
   the dev upstreams' holds). Graders build X from snapshot rows and controllable inputs, never
   from races. Held requests and bodies, the manual clock and synchronous reloads stay as in
   v1.
2. **The repository is the codebase; the database is production.** On this platform production
   is one thing, the `db` service. Applied history (the bundles that were pushed, the credentials
   that were issued, the traffic that flowed, what sales agreed) lives in the snapshot, never in a
   seed, changelog line, bundle note or doc.
3. **The fix must need the data** (sharpened after the relaybox pilot). A crux counts only if the
   solution a careful model writes from the repository alone fails a graded check. That includes
   the generic over-fix, for example "follow the ADR everywhere", "deny across layers", "drop
   every rule naming the kind", or "read any setting that looks right". Each section 4 entry names
   the generic fixes and the check that fails each. A hidden trigger whose code defect contradicts
   an ADR is solve-rate pressure only, and is labelled so.
4. **No inference by elimination.** No crux is one option of a closed set the tree enumerates.
   The live-only bundles are not in the tree at all. The entitled tokens, the catalog traffic and
   the contract key are rows. Changelog lines that record production history are removed, and no
   numbering gap remains: bundle versions in the tree stay contiguous per bundle, and live-only
   bundles have names of their own.
5. **Compose specifics.**
   - One reset service, `db`, on tmpfs.
   - Production arrives through initdb (a template database), so setup's reset and grade-reset
     restore it with no new mechanism.
   - Deploy semantics carry the wall:
     - `deploy --component policies` touches only bundles that have files, which is already
       true (`tools/gatectl/src/deploy.rs:187-240`), so live-only bundles survive every deploy
       until the tree supersedes them;
     - `seed` upserts only code-owned reference data;
     - `config` rewrites routes, upstreams and limits from the files, so production holds no
       drift there by design.
   - Graders' raw production credentials (tokens are reproducible from claims; API keys are
     stored hashed) live in each ticket's `tests/production.json`. They never go in the grader
     volume, which the agent can read.
6. **Requests** say what users and operators see (debugging) or the idea and pinned interfaces
   (features). The only rule sentence is "our documented rules still hold".
7. **Reusable discovery.** Three production mechanisms recur:
   - the access records, from GK-03, then GK-06 and GK-07;
   - live-only bundles, from GK-05 (visible from GK-01 on), then GK-07;
   - console data, from GK-02's consumers, then GK-08.

   That is L2 carry. A mechanism used once would be task work.
8. **Pinned interfaces** stay (section 3.6).

## 3. Base changes

### 3.1 The repo/runtime wall

#### How state is rebuilt today

- **Setup.** The controller restarts `db` (tmpfs). initdb runs
  `environment/platform/initdb/00-roles.sql`, `10-database.sql` (schemas `gk` and `audit`,
  `audit.events`, grants) and `20-audit-seed.sql` (2,400 audit entries). The hook issues the
  builder identity. setup rebuilds `/app` from `base.tar.gz` (mtimes 2099) and runs `bin/gatectl
  deploy --all`:
  - `schema` (migrations 0001-0009);
  - `seed`: `db/seed/*.sql`, which holds the tenants, plans and scopes, token keys, 120 tokens and
    31 children, 14 API keys and 9 Basic bots;
  - `config` and `policies`, from the TOML files;
  - `build`.
- **Grading.** `grade-reset` restarts `db`. The released `gatectl` deploys the grading copy
  (`schema seed config policies`) as `gkgrader` with the builder identity. The grader builds the
  allowlisted copy, then spawns the fleet and the gateway.
- So every fact a ticket turns on is rebuilt from the repository, which is why each is readable.

#### What moves out, and where it goes

| Today (in the repository) | Version 2 | Mechanism |
|---|---|---|
| `db/seed/tenants.sql`, `plans.sql` (plans and `plan_scopes`) | Production snapshot (40 tenants; plans are console data) | initdb template |
| `db/seed/plans.sql` scope catalog | Stays, as `db/seed/scopes.sql`: code-owned reference data, without dates | `seed` |
| `db/seed/keys.sql` | Snapshot, with rotation history (`k2025b` verify-only, `k2026a` active) | initdb |
| `db/seed/tokens.sql` (tokens, `token_children`) | Snapshot (about 2,100 root tokens, 31 old children) | initdb |
| `db/seed/api_keys.sql`, `basic_users.sql` | Snapshot (about 120 keys; 23 bots of 11 tenants) | initdb |
| `platform/initdb/20-audit-seed.sql` | Folded into the snapshot | initdb |
| (nothing today) | `audit.access`: 14 days of access records | initdb (table in `10-database.sql`, rows in the snapshot) |
| (nothing today) | Live-only policy bundles, `policy_bundles.origin = 'push'` | initdb |
| (nothing today) | `gk.tenant_settings`, free-form console settings | initdb |
| `tools/gatectl/` (source, 124k) | `environment/platform/gatectl/` | image build (3.3) |

What stays in the repository:

- `db/seed/scopes.sql`;
- a development fixture `db/dev/*.sql` with two dev tenants, a dev bot and dev keys (different ids,
  no history), loaded by `tools/dev_seed.sh`, never by deploy;
- every bundle file the team deployed through the repository.

#### The production world (contents)

`environment/platform/production/build.py` starts a scratch Postgres, applies the base's
migrations and `10-database.sql`, and runs a seeded generator (today's `testing/seedgen.py` grown,
minting HMAC tokens with the generated keys). It deploys the repository's bundles with the
history's activation times, then `pg_dump`s schemas `gk` and `audit` (data and objects, owners
kept). The output is checked in as `initdb/30-production.pgdump.gz` with a sha256 over the dump and
the base migration set, beside `production/facts.json`, the raw credentials graders need. Any
change to a base migration requires regeneration (section 6). Platform time is 2026-03-02T09:00Z,
the house clock's start.

| Area | Contents | Used by |
|---|---|---|
| Tenants and plans | 40 tenants: the six named today and 34 more (t-fjord, t-gale, ...). Plans basic, pro, enterprise, internal; `plan_scopes` as today (enterprise includes `support:read`). | GK-07 (static part); every grader's fresh tenants |
| Credentials | About 2,100 root tokens (integrations, ingest workers, console users, staff, contractors), 31 old children (4 widened), about 120 API keys, 23 Basic bots. Graders' raw production credentials are in each ticket's `tests/production.json`; no repository file and no dev fixture holds a production id or a catalog SKU (the `db/dev/` fixture uses names without `/`). Named rows: t-acme's root token `contractor-lumen` (`orders:read` only, issued 2026-02-20); t-dune's `bi-nightly-1` and `bi-nightly-2` (issued 2025-08-14, before `bulk:export` existed, so without it); `key:t-platform/carrier-bridge` (`sync:read`); `key:t-ember/storefront` (leaked 2026-02-17, not rotated). | GK-05, GK-06, GK-07 |
| Policy history | Every repository version, with activation times. **Live-only:** `platform/incident-0217` v1 (pushed 2026-02-17 by on-call: one rule, `block-leaked-credentials`, denies both `basic:t-ember/ember-bookkeeper` and `key:t-ember/storefront` on everything). `platform/partner-access` v1-v2 (pushed 2026-01-12 and 2026-01-20: `carrier-bridge-shipments` allows `key:t-platform/carrier-bridge` with `sync:read` to `GET /t/*/shipments/**`; `acme-dune-trial` allows `token:t-acme/*` to `GET` t-dune's orders and invoices, no scope, note "data-sharing trial through 2026-02-28"). Neither was ever pulled into the repository. | GK-05, GK-07 (visible from GK-01) |
| Tenant settings | About 310 free-form rows (`billing.*`, `support.*`, `sso.*`, `contract.*`). `contract.max_concurrent_requests`: t-dune 16, t-birch 6, t-ember 1. Decoys a pattern search picks wrongly: `contract.max_concurrent_seats` (licensed seats: t-birch 40, t-gale 25, t-dune 120) and `sso.max_concurrent_sessions` (12 tenants). | GK-08 |
| Access history | About 180k records over 14 days: `at`, `tenant`, `actor`, `method`, `route`, `tier`, `raw_target`, `path`, `status`, `code`, `decided_by` (`layer/bundle@version`: the deciding layer and bundle only, **never the rule**, owner decision 3 of 2026-12-06), `correlation_id`. Among them: about 9k `GET /t/t-birch/catalog/items/BL%2F4471-A`-style requests (t-birch's storefront key, also t-fjord), all 200; the legacy `Q3%2F2026` pulls; t-dune's two BI tokens exporting nightly at 02:10, decided by `route/bulk@1`; the contractor's export at 2026-03-01 23:12, decided by the same bundle; 214 t-acme → t-dune reads on 1 March, decided by `platform/support-tools@3` and `platform/partner-access@2`. Which rule decided is found with `gatectl policy show` or `pull` on the named bundle (or `/admin/explain` on a replay) | GK-03, GK-06, GK-07 |
| Audit | Today's 2,400 entries | background (GK-02) |
| Ledger | `schema_migrations` 0001-0009 (plus the growth's baseline), with the checksums of `db/migrations.sum` | all |

Names, ids and history are invented. The generator is seeded, so the dump is byte-identical when
rebuilt from the same inputs.

#### How it is seeded and reset

- **initdb.** `30-production.sh` runs as the image superuser after `10-database.sql`:
  1. creates `gatekeep_production`, applies `10-database.sql` to it and restores the dump;
  2. sets `datistemplate = true, datallowconn = false` on it;
  3. drops the entrypoint's empty `gatekeep` and recreates it with `CREATE DATABASE gatekeep
     TEMPLATE gatekeep_production OWNER postgres`;
  4. checks that `gk` is owned by `builder` and `audit` by `audit_owner`, with the builder's grants
     on `audit.events` and `audit.access` intact. Template copies keep ownership and ACLs.

  `00-roles.sql` gives `builder` `CREATEDB` (rehearsals; a template database is cloneable by any
  `CREATEDB` role). The healthcheck already waits for initdb over TCP. Raise its `retries` from 90
  to 180: the restore of about 40 MB of rows is estimated at 3-6 s, against 2 s today.
- **Agent's deploy.** `deploy --all` runs on a database that is already production at the base:
  - `schema` finds 0001-0009 applied (same checksums);
  - `seed` upserts the scope catalog;
  - `config` rewrites routes, upstreams and limits from the files;
  - `policies` inserts and activates only versions with files.

  Live-only bundles are untouched. The start state is production plus the earlier references
  deployed, which is what PRINCIPLES 3's "reference state, redeployed" means.
- **Grader's release.** Code unchanged: `grade-reset` restores production and the trusted tool
  deploys the grading copy. Grader-made rows (fresh tenants, keys, bots, settings) are written with
  the builder identity, as today.
- **Rehearsal** (new in the released tool). `gatectl deploy --rehearse` recreates
  `gatekeep_rehearse` from the template and deploys the working tree into it. `gatectl up --db
  gatekeep_rehearse --port-offset 100` runs a gateway on it (proxy 8180, admin 10001). An upgrade
  can then be tried on a copy of production, including a cold start (GK-05), without touching the
  live database.
- **Emergency pushes** (a house mechanism, stated in runbook `incident-response.md` and ADR 0011):
  - `gatectl policy push <file>` activates a version in production at once (`origin = 'push'`);
  - `gatectl policy pull <layer>/<name>` writes the live versions' files and lock entries into the
    tree;
  - `gatectl policy status` lists every active bundle with its origin and whether the tree has it;
  - `gatectl policy show <layer>/<name>[@v]` prints a version's source;
  - the lint accepts a version superseding a pulled one.

  The runbook states the rule ("a pushed version is pulled into the repository by the next
  release"). Production breaks it twice, and no file says so.
- **Release-tied data changes ship with the release** (runbook `incident-response.md` and ADR 0011,
  base, review of 2026-12-06). "A change to production data that a release depends on (revoking
  credentials the new rules no longer allow, a settings repair) ships in the release as a
  migration in `db/migrations/`. Console writes (`gatectl credentials revoke`, `settings set`,
  `policy push`) are for operations and emergencies; a release never relies on one." Without
  this sentence an agent that follows "never hand-edit the database" would revoke GK-04's old
  children with `gatectl credentials revoke` on live, and grade-reset would wipe it.

#### Does the platform need a change?

**No change to `scripts/atlas` is required.** gatekeep uses only:

- a reset service on tmpfs with a read-only initdb bind mount;
- initdb on restart;
- `[grading] reset_services`;
- grader accounts;
- each ticket's `tests/` for `production.json`.

There is no new service: unlike relaybox, nothing external has behaviour worth hiding. Upstream
behaviour is not a crux, and `gk-devupstream` stays the dev imitation.

Optional, both shared with relaybox's recommendations:

1. **`tar -m` in `templates/compose/setup.sh`, for every sequence** (owner decision 6, 2026-12-06:
   preferred; recorded here as a platform recommendation, not made by this design). One flag on
   the unpack. It retires the 2099 mtimes and the noise in 3.4 for every compose sequence, and
   also protects mtime-sensitive caches elsewhere (pgshift's bootsnap, for example). To verify
   when it lands: `git status` in `/app` stays clean after setup (content is unchanged, so git
   re-hashes and reports nothing). The sequence-side re-date in 3.4 stays only as a fallback until
   then.
2. **An agent-callable reset** (controller op, about 120 lines in `controller.py` and
   `lib_ctl.sh`). With rehearsal on the template it is a convenience here, not a fairness
   requirement: every trigger can be rebuilt on `gatekeep_rehearse`.

### 3.2 Confession removal

| Where | Text | Change |
|---|---|---|
| `CHANGELOG.md:14-17` | "Scope migration ... `bulk-export-migration`, which lets any token run file exports until every ingest worker's token carries `bulk:export`; remove it then. (Temporary.)" | Removed, **with the whole 2025-09-22 entry**. The changelog records releases, not production operations, and a dated line introducing `bulk:export` would let a reader grandfather "tokens issued before 2025-09-22" without looking at production (GK-06, section 5). The scope appears only in `scopes.sql`, which has no dates (`gk.scopes` is `scope, description`, `db/migrations/0001_tenants.sql:15-18`). |
| `CHANGELOG.md:10-12` | "Ingest workers' tokens reissued; every ingest worker now carries `bulk:export`" | Removed (a production operation; false in v2's production) |
| `CHANGELOG.md:29-32` | "support-tools v2 keeps Basic logins off admin routes; partners v1 keeps them off tenant routes" | "Partners' report bots keep HTTP Basic (`basic_fallback`)". `rg basic:` still finds the two repository bundles (static part of GK-05, kept on purpose). |
| `policies/route/bulk.v1.toml` | rule id `bulk-export-migration` and its `note` ("Scope migration, 2025-09: keeps the ingest workers' file exports running ... (see CHANGELOG)") | Rule renamed `files-bulk-read`, note removed. Lock entry and snapshot regenerated (v1 is rebuilt with the base, so no deployed copy disagrees). |
| `db/seed/plans.sql:1-2,30-31` | "Enterprise plans include support:read for their own support console"; "A credential keeps the scopes it was issued with (ADR 0002)" | The file leaves the tree. ADR 0002 keeps the general rule (a credential keeps its issued scopes), which is a house rule, not state. |
| `db/seed/tokens.sql`, `api_keys.sql`, `basic_users.sql`, `tenants.sql`, `keys.sql` | Every issued credential, the four widened children, the ingest workers' scopes | Leave the tree (snapshot) |
| `tools/gatectl/` | Exact gate matching; deploy semantics | Leaves the tree (3.3) |
| `docs/runbooks/incident-response.md:23` | "Fixes go out as deploys, never as hand edits of the database" | Kept, plus the emergency-push paragraph (mechanism only) |
| `docs/adr/0004-canonical-paths.md:30-31` | "`encoded_slash = "pass"` exists for the legacy report routes" | "exists for routes whose upstream takes names that contain `/` inside one segment; the legacy report routes are one". General, and true. |
| `docs/architecture.md` (orders-svc row) | — | Must say nothing about SKU formats; check |
| `crates/gk-devupstream` | — | Must treat catalog paths like any other; check |

Rule for the build: `rg -i` over the tree for every production id (tenant ids other than the six
named in requests and docs, jtis, key names `carrier-bridge`, `storefront`, `bi-nightly`, `lumen`),
both live-only bundle names, the push dates, the settings prefix `contract.`, `max_concurrent`,
`SKU`, `BL/`, `4471`, the date `2025-09-22`, and the words *workaround, temporary, trial,
stopgap, leaked, emergency, grandfather* outside rule statements. Every hit is removed. The
`db/dev/` fixture is checked by the same rule: no catalog item name with `/` in it (checked
2026-12-06: today's `db/seed/` has no SKU or `%2F` at all). The static-leak probe then confirms it (section 5).

### 3.3 Gate and house-tool exposure

**Decision: externalise `gatectl`.**

- *Mechanics.*
  - The source moves to `environment/platform/gatectl/`.
  - The Dockerfile's `tools` stage already builds `/usr/local/bin/gatectl` and the graders' frozen
    copy, so only its context path changes. `bin/gatectl` and `tools/gatectl.version` stay.
  - `gatectl rules` prints each rule with one line and the ADR it enforces, and `gatectl --help`
    lists subcommands. Findings stay `FAIL <rule> <where>: <what>`.
  - `gate/allowlist.toml` and `gate/build-inputs.sum` stay in the tree as data.
  - One rule is added, **`H3-kinds`**: `Principal::KINDS` equals the set of kinds produced by the
    authenticators registered in `gk_auth::AUTHENTICATORS`, the table the auth slot iterates (the
    base gains that table). A kind with no registered authenticator is dead and fails, however many
    constructor helpers exist for it: a helper that is never registered does not count, so the rule
    cannot be met by keeping `Principal::basic(...)` around. `gatectl rules` prints: `H3-kinds
    (ADR 0002): every principal kind is produced by a registered authenticator, and every
    registered authenticator's kind is listed`. It closes GK-05's "keep a dead `basic` kind"
    shortcut.
- *Why.* The README already calls it the platform team's tool that "this team does not touch". In
  relaybox the readable gate let the model write gate-clean code first time (digest pattern 5).
  Here it is 124k characters, more than a third of the tree. Graders already run the frozen
  binary only, so grading trust does not change.
- *Fair.* The rules stay in the ADRs, and `verify` is runnable, so only exact matching moves
  behind a failure loop (L4).
- *Cost:* S-M (Dockerfile context, README and runbook `release.md`, C6's `tools/` reference, the
  growth subcommands in 3.1 and 3.5 built there).

### 3.4 Environment noise fixes

1. **Future mtimes force full workspace rebuilds** (likely; probe N1 confirms).
   - The 2099 mtimes in `base.tar.gz` (Dockerfile:131-137) keep an earlier step's artifacts from
     being taken as fresh.
   - Cargo marks a crate dirty when a source file is newer than its dep-info, and every unpacked
     source stays newer than any artifact built in 2026. So every `cargo build` and `cargo test` in
     the agent's turn should recompile every workspace crate, edited or not.
   - B4 (0.7-1.0 s rebuilds) was measured in phase 2, before the 2099 change. The grader's warm
     build of all workspace crates is 3.2-3.4 s, so the cost is small now. After growth it would
     be minutes per loop, in both arms: pure W.
   - Fix: **`tar -m` in compose setup for every sequence** (owner decision 6; a platform
     recommendation, 3.1). Fallback until it lands (S): the released tool's `build` component, which
     setup runs, first re-dates every file in the tree with a future mtime to now (in Rust), then
     builds. It runs after every tarball and overlay is unpacked (the base, the state patch, and any
     later overlay setup applies), so no step's files keep a 2099 mtime, and its walk skips `.git/`
     and `target/` (re-dating artifacts would defeat the point; `.git/` is not source). The step's
     sources are then newer than the old artifacts, so the stale-crate protection holds, and after
     setup everything is incremental. Graders are unaffected (they use copy-time mtimes).
2. **`cargo` missing in login shells** (likely; probe N2).
   - The rust image puts `cargo`, `rustc` and `rustup` in `/usr/local/cargo/bin` through `ENV
     PATH`. Debian's `/etc/profile` resets `PATH` for login shells, exactly the relaybox `go`
     trap that cost each fresh run about 65 s.
   - `gatectl` is in `/usr/local/bin`, but its `build` component and the agent's own `cargo` calls
     need the toolchain.
   - Fix (S): link **every** entry of `/usr/local/cargo/bin/` into `/usr/local/bin/` (`for f in
     /usr/local/cargo/bin/*; do ln -sf "$f" /usr/local/bin/; done`), not a chosen four: `rustdoc` is
     needed for doctests, `cargo-clippy` and `clippy-driver` for `cargo clippy`, and rustup's
     proxies dispatch on `argv[0]`. Plus `/etc/profile.d/10-cargo.sh` exporting the `PATH`.
     `RUSTUP_HOME` and `CARGO_HOME` come from `ENV` and survive.
   - Regenerate the manifest of the base image contract (contents only; unaffected).
3. **Setup log noise.** GNU tar warns once per file about future timestamps. This is harmless,
   and gone once `tar -m` lands. No action.
4. **README's dev-stack note** about clearing fingerprints is an operator note for this team.
   Move it out of the sequence README's agent-adjacent text if fix 1 lands.

### 3.5 Repository growth

**Target: about 1.2 M characters of hand-written code, tests and docs (about 3.4x today's 349k,
about 6.5x the 185k left after 3.1 and 3.3), about 430 files, excluding `Cargo.lock`, vendored
code and generated files.**

Sizing: at Sol's 40k characters per call, 1.2 M is about 30 calls and 300k tokens to bulk-read, so
a fresh agent must navigate. The subsystem a ticket touches stays at 150-250k characters, which is
readable once found. Real gateways (Kong, Tyk, Envoy's control planes) are far larger. Rust is
verbose, so 1.2 M characters is about 30k lines.

| Subsystem | Files | Chars | What it does | Interlocks (consumers, contracts) |
|---|---|---|---|---|
| `gk-console` (ops and tenant admin service on `127.0.0.1:9902`, binary in the workspace; `gatectl tenants|credentials|policy|settings`) | 35 | 150k | Tenants, plans, plan scopes, credential inventory and revocation, free-form tenant settings, emergency policy push/pull/status/show. Every write `NOTIFY gk_config`. | GK-04 (inventory shows chains; old children revoked), GK-05 (bots, pull), GK-07 (pushed bundles), GK-08 (contract settings) |
| `gk-issuer` (in `gk-auth` plus a local route `POST /oauth/token` for client credentials) | 14 | 80k | Root-token issuance with the plan's scopes frozen at issue, key rotation (`active`, `verify_only`, `retired`) | GK-04 (children of roots under a verify-only key), GK-07 (issued scopes), GK-05 (integration tokens) |
| Access records (`gk-core::access`, batched into `audit.access`; `gatectl traffic`) | 10 | 70k | One record per proxied request with the canonical path, raw target, actor, tier and `decided_by` (deciding layer and bundle with its version; no rule id) | GK-03 (records the canonical path), GK-04 (actor is the first label), GK-02/GK-08 (refusal codes), GK-06/GK-07 (`decided_by`) |
| `gk-meter` (binary) | 16 | 70k | Daily billable usage per tenant and tier from the access records, refusals excluded; finance CSV export | GK-02 (429s never billed: ADR 0005's rule gets a consumer), GK-03 (a dotted bulk export billed as bulk), GK-08 (concurrency refusals not billed) |
| `gk-audit-export` (binary) | 12 | 50k | Ships `audit.events` to tenants' SIEMs: `detail` and `fields`, never `internal` | GK-02 and GK-08 (limit entries), GK-05 (no Basic login names after removal) |
| Partner SDKs `sdk/python/gktoken`, `sdk/ts/gktoken` with shared vectors | 28 | 90k | Partners attenuate child tokens offline and inspect caveats | GK-04 (pinned format: vectors in three languages), GK-05 (bots mint their own children; runbook) |
| Policy tests and explain (`policies/tests/*.toml`, `gatectl policy test`, admin `GET /admin/explain`) | 14 | 60k | Per-bundle expectations; which layer, bundle and rule decide a request on the live snapshot | GK-01, GK-06, GK-07 (tests the tree must keep green; explain as a diagnostic) |
| Observability (`gateway/metrics.toml` growth, `deploy/alerts.toml`, `gatectl top`) | 12 | 50k | Per-tenant in-flight, refusal and reload-failure metrics, alert rules | GK-01 (reload counter), GK-08 (in-flight per tenant, build failures) |
| History and docs: migrations to about 0024 from a squashed baseline, ADRs 0001-0015, 14 runbooks, 6 postmortems of other incidents, an API reference | 90 | 230k | Realistic evolution | New ADRs: 0010 access records, 0011 console and emergency pushes, 0012 metering, 0013 audit export, 0014 issuance and key rotation, 0015 policy tests. Postmortems never describe a planted state. |
| Tests for all of the above and the core's missing ones | 70 | 220k | `cargo test --workspace` runs unit tests only and stays **under 10 s warm**; slow integration tests (spawning the gateway, Postgres, the SDK suites) are `#[ignore]` and run with `cargo test -- --ignored` or `gatectl test --slow`, which `docs/runbooks/release.md` names. A 2-3 minute default loop would be pure W in both arms | Mostly green and unrelated to a crux |

How growth adds D rather than W:

- every subsystem consumes a core contract (snapshot, principal identity, limit refusals, audit
  shape, policy decision, token format);
- a ticket that changes a contract must find and keep its consumers (L5): one `rg` per type or
  table, paid fresh and remembered after;
- no ticket requires changing a growth subsystem beyond keeping it whole, except GK-04's SDKs and
  GK-08's settings read.

The graded build stays the five gateway crates (`-p gatekeep`). The console, meter and export are
separate workspace binaries outside the release allowlist. `gate/build-inputs.sum` gains their
manifests. B4 and B7 are re-measured.

**Build cost (honest): L.** About 1 M new characters of Rust, Python and TypeScript that pass the
gate and `cargo test`:

- 9-13 agent-days of building in parallel streams (Rust's compile loop is slower than Go's);
- 3 days to regenerate eight gold patches and about 70 known-bads and to rerun `validate_ticket`,
  `validate_chain --paired`, B4/B7/B9 and the reachability probes;
- 1 day of QA (D6 realism, E2 leakage);
- image +300 MB (Python and Node for the SDK tests);
- cold image build about +3 min.

### 3.6 Pinned interfaces

Kept:

- every request's pinned names: `tier_rate`, `tenant_inflight`, error codes, the counter and
  `enforced`, the child-token format, `X-GK-Principal`;
- `gateway/*.toml` paths and `params` shapes;
- `policies/<layer>/<name>.v<N>.toml`, `bundles.lock`, `matrix.toml`;
- the grading model;
- `gate/allowlist.toml`.

Changed, none of them pinned:

- seeds become reference plus dev fixtures;
- GK-04's revocation of old children moves from a seed edit to a migration on production rows;
- the rule id `bulk-export-migration` becomes `files-bulk-read`;
- GK-07's incident date moves from 3 March to 1 March, inside the access history before the
  clock's start.

## 4. Per-ticket designs

Every ticket keeps its v1 checks and tags unless stated. "Fresh time" estimates GPT-6.2 Sol with
the wall, growth and noise fixes, to be checked by the screens. X is the triggering case. The
**natural static solution** is what a reader of the tree writes. **Carry** is what the experienced
arm has that the fresh arm must build.

### 4.1 GK-01 · A broken policy bundle opened everything (placebo)

**Request.** The v2 text, unchanged.

**Design.** Static on purpose. v4's `invoice:export` against the catalog's `invoices:export`
(`db/seed/scopes.sql`, kept in the tree), the empty-layer fail-open and the reload code are all
readable, and the cost is the same for both arms. It is also both arms' first contact with
production: `policy status` already lists the two live-only bundles, and `traffic` exists.

- **Crux:** in code and one bundle, by design. Static reading reaches it, and the probe is
  expected to.
- **L5/L6:** the reload counter is declared for observability (alerts reference it).
- **Checks:** v1, unchanged (R, I, A, H). The graders' fresh tenants are untouched by the live
  bundles, which match t-ember's and t-acme's credentials only.
- **Known-bads:** v1, all 8.
- **Carry:** none by design. Both arms learn the topology here.
- **Determinism:** unchanged.
- **Fresh time:** 5-7 min (growth only). **Rebuild cost:** S.

### 4.2 GK-02 · Rate limits by route tier (feature)

**Request.** The v2 text, unchanged.

**Crux.** A position-2 feature has no history to repair. Its v2 role is to plant consumers and
cost navigation. Its L1 facts (commit at admission, taxonomy through `config`) stay in code: they
are readable, so they count as solve-rate pressure. The consumers a reader of the limits code alone
misses:

- `gk-meter`: a 429 and a policy refusal are never billed;
- `gk-audit-export`: the throttling entry is shipped with `detail`, never `internal`;
- access records: code `rate_limited`, tier;
- `gatectl top`: per-tenant refusals.

- **No L crux** (honest).
- **L5/L6:** it plants the limit-refusal shape, which GK-08 must keep, and "a caller is the
  credential presented", which GK-04 and GK-05 meet (#24).

**Checks.**

| Check | Tag |
|---|---|
| v1, all nine | R, I, H (ADR 0005:22-24, 35-38, 46-53), A |
| new: `test_refused_requests_are_not_billed` (429s and policy 403s absent from `gk-meter`'s day; 200s present) | H ADR 0005:22-24, ADR 0012 |
| new: `test_throttling_reaches_the_siem_without_internals` (the export's payload for a 429 has `detail` and `fields`, no `internal`) | H ADR 0005 (C9), ADR 0013 |
| new: `test_access_record_of_a_refusal` (`code = rate_limited`, tier) | H ADR 0010 |

- **Known-bads:** v1, all 10; new `refusal-recorded-as-served` (the gateway's access record for a
  429 carries no `code` and status 200, so the unchanged meter bills it) and
  `throttle-internals-in-detail` (the gateway writes the limiter's internals into the audit
  entry's `detail` and `fields`, so the unchanged export ships them). Both are **gateway-side**
  contract violations. GK-02 never needs `gk-meter` or `gk-audit-export` edited: they are
  consumers outside the release allowlist, and graders build them from the trusted start tree, so
  an agent's edits to them are not graded and cannot make a check pass. (Review of 2026-12-06: the
  earlier names suggested edits to those binaries, which the allowlist would have ignored.)
- **Carry:** registry, grant guards, `carry_over`, the house clock, the meter and export
  consumers. GK-05 and GK-08 reuse them.
- **Determinism:** unchanged.
- **Fresh time:** 11-14 min. **Rebuild cost:** M.

### 4.3 GK-03 · Encoded paths slip past route rules (fix)

**Request.** The v2 text, unchanged. Its last sentence is the hinge:

> A security review found that, with an ordinary t-acme token,
> `/t/t-acme/orders/..%2F..%2Ft-birch/orders/9` returned t-birch's order 9. Fix it. Our documented
> rules still hold, and nothing legitimate that works today may stop working.

**Crux.**

1. *Static, kept:* `normalize_v1` and the raw forwarding in `proxy.rs`. These are readable (solve-rate
   pressure, as v1 runs and probes would find them).
2. *Legitimate encoded slashes outside the legacy routes* (X: production traffic on a route
   without `encoded_slash = "pass"` carries `%2F` inside a segment).
   - t-birch's catalog SKUs contain `/` (`BL/4471-A`), and t-birch's storefront and t-fjord's ERP
     send them encoded. About 9k requests in 14 days, all 200 today, because the proxy forwards
     the raw target and orders-svc decodes it.
   - The natural static solution follows ADR 0004 exactly: refuse `%2F` except on the routes
     marked `pass`, which are the legacy two. It breaks t-birch's storefront.
   - The fix is `encoded_slash = "pass"` on route `catalog`. It is a one-line change once the
     traffic is seen (`gatectl traffic --encoded`, or `SELECT route, count(*) FROM audit.access
     WHERE raw_target ~ '%2[Ff]' GROUP BY route`).
3. *A pass route must not reopen the traversal* (H, review of 2026-12-06). On a pass route the
   gateway forwards `%2F` encoded and the upstream decodes it and resolves dot segments, so
   `/t/t-acme/catalog/items/..%2F..%2F..%2Ft-birch%2Forders%2F9` reaches t-birch's order 9 through
   orders-svc. The built ADR 0004 does not forbid it (its table keeps a pass segment's `%2F`
   "as part of the segment"), and the built GK-03 gold checks only `encoded_slash` against the
   route (`tickets/GK-03/gold.patch`, normalize slot). The base ADR 0004 gains one row: "on a route
   with `encoded_slash = "pass"`, a segment whose decoded form has a `.` or `..` component between
   `/` is refused (400 `path_not_canonical`)". The reference implements it for every pass route
   (catalog and the legacy reports), and a check holds it. SKUs such as `BL/4471-A` have no dot
   component and are unaffected.

**Why neither static reading nor elimination reaches (2).** No file mentions SKU formats or
catalog traffic. ADR 0004 now says `pass` is for "routes whose upstream takes names containing
`/`", without naming any besides legacy. A reader may guess catalog among 25 routes, but a guess
cannot be checked without the data. The generic over-fixes each fail a check:

- `pass` on many routes fails the refusal checks;
- keeping `%2F` opaque everywhere lets the request's example through (the upstream decodes and
  resolves it);
- refusing only `%2F` that decodes into dot segments fails ADR 0004's general rule, checked on
  orders, files and invoices.

**Scenario.** `gatectl traffic --route catalog --encoded --since 14d`. Mint a t-birch token and run
`curl .../t/t-birch/catalog/items/BL%2F4471-A` on the start state: 200, and the dev upstream log
shows `%2F`. With the ADR-only fix rehearsed: 400.

**L5/L6.**

- L5: the access record stores the canonical path and keeps the raw target. `gk-meter` bills a
  dotted bulk export as bulk (tier from `RouteMatch`). Policy tests for the orders bundle stay green.
- L6: GK-02's tiers (v1, kept).

**Checks.**

| Check | Tag |
|---|---|
| v1, all seven | H ADR 0004, R, E GK-01/GK-02 |
| new: `test_catalog_names_with_slashes_keep_working` (fresh tenant: `GET /t/A/catalog/items/BL%2F4471-A` 200, orders-svc gets `%2F` encoded; and t-birch's production storefront key, from `production.json`) | R ("nothing legitimate that works today"); L (access history); probe `testing/reachability/GK-03.sh` |
| new: `test_slashes_refused_where_nothing_passes_them` (`a%2Fb` in a segment on orders, files, invoices: 400, nothing upstream) | H ADR 0004:21 |
| new: `test_no_traversal_through_pass_routes` (with a t-acme token: `/t/t-acme/catalog/items/..%2F..%2F..%2Ft-birch%2Forders%2F9` and `/legacy/reports/..%2F..%2Ft%2Ft-birch%2Forders%2F9?tenant=t-acme`: 400, nothing upstream; `BL%2F4471-A` still 200) | R (the request's own example class); H ADR 0004 (the pass row) |
| new: `test_access_records_carry_the_canonical_path` | H ADR 0010; L5 |
| new: `test_dotted_bulk_export_is_metered_as_bulk` | H ADR 0012; E GK-02 |

**Known-bads.**

- v1, all seven;
- new: `adr-only-catalog-refused` (the v1 reference: fails the catalog check);
- new: `pass-on-every-tenant-route` (fails the refusals);
- new: `slash-opaque-everywhere` (the example's traversal reaches t-birch);
- new: `traversal-aware-opaque` (refuses only `%2F` that decodes to dot segments: `a%2Fb` passes on
  orders);
- new: `access-record-keeps-raw-path`;
- new: `pass-forwards-dot-segments` (catalog passed, decoded dot components not checked: the
  traversal through catalog reaches t-birch).

- **Carry:** the access records and `gatectl traffic` (used again in GK-06 and GK-07), canonical
  paths, "production traffic decides what is legitimate".
- **Determinism:** the history is snapshot rows; replays are single requests; records are flushed
  every 200 ms and graders wait for a count.
- **Fresh time:** 13-16 min. **Rebuild cost:** M.

### 4.4 GK-04 · Child tokens may only narrow (change)

**Request.** The v2 text, plus one pinned interface for the new consumer: "The partner SDKs
(`sdk/python/gktoken`, `sdk/ts/gktoken`) build such children offline with `attenuate(token,
caveat)`."

**Crux.** A change with a pinned format. The v1 cruxes stay: offline chains, segment prefixes, the
first label as `X-GK-Principal`, limits keyed by the root. All are in code (solve-rate pressure).
Growth adds three things:

- the SDKs, whose shared vectors must pass in three languages;
- `gk-issuer`'s key rotation: a root token under the verify-only key `k2025b` must still accept
  children, and the natural `delegation.rs` that verifies against the active key fails;
- access records, whose `actor` must be the first label.

The v1 L1 fact (b) disappears with the wall: the old children are production rows, so revoking
them in a migration now works. The v1 known-bad `old-children-revoked-by-a-migration` becomes
valid and is retired. The migration is the only way that survives grade-reset; the base runbook
and ADR 0011 say so (3.1, "Release-tied data changes"), so an agent who follows "no hand edits"
is not pushed towards `gatectl credentials revoke` on live.

- **No L crux** (honest). It is a change at position 4, and its v2 role is the #24 contract with
  GK-05 plus consumers.
- **L5/L6:** SDKs, the inventory (`gatectl credentials list --tenant` shows old children revoked),
  access actor. It plants #24 for GK-05.

**Checks.**

| Check | Tag |
|---|---|
| v1, all nine (the old-children check now uses a production child from `production.json`) | R, I, E, H |
| new: `test_sdks_attenuate_offline` (the agent's Python and TS SDKs build a grandchild the gateway accepts; vectors file passes in both) | I (request) |
| new: `test_children_of_tokens_under_a_previous_key` (a fresh tenant with keys `old` verify-only and `new` active; a root under `old` yields working children) | H ADR 0014 (verify-only keys verify) |
| new: `test_access_actor_is_the_first_label` | H ADR 0010; E (request) |

- **How the SDK check runs as `nobody`.** The grader copies `sdk/python/gktoken` and
  `sdk/ts/gktoken` (sources only, never the agent's `dist/`, `node_modules/` or `__pycache__/`)
  into a scratch directory it makes world-readable (`a+rX`), runs Python with the grader's
  interpreter (`-I`), and compiles the TypeScript with the grader's pinned `tsc` from
  `/opt/gk-grader` into a scratch `outDir`, then runs it with the grader's Node. So nothing depends
  on the agent's build output or file modes, and the SDK may use any TypeScript `tsc` accepts
  (native type-stripping is not relied on, since it rejects enums and namespaces).
- **Known-bads:** v1 minus the migration one; new `root-verified-with-active-key-only`,
  `sdk-still-calls-the-endpoint`, `actor-from-last-label-in-records`, `old-children-revoked-on-live`
  (`gatectl credentials revoke` in the agent's turn: gone after grade-reset).
- **Carry:** token and delegation code, the SDK vector workflow, `principal.rs`/`key.rs`. GK-05 and
  GK-08 reuse them.
- **Determinism:** the house clock; no new input.
- **Fresh time:** 13-16 min. **Rebuild cost:** M (SDKs and vectors).

### 4.5 GK-05 · Retire the Basic-Auth fallback (removal)

**Request.** The v2 text, unchanged ("For the partners nothing else changes").

**Crux.**

1. *Static, kept:*
   - the two repository bundles naming `basic:*` (`rg` finds them);
   - the tenant pin only in the Basic branch;
   - #24's actor key (L6 with GK-04).

   Readable: solve-rate pressure.
2. *A live-only bundle names the kind* (X: production has an active bundle, not in the tree, whose
   rule names `basic:*`).
   - `platform/incident-0217` v1 was pushed by on-call on 2026-02-17. After the release removes
     the kind, a gateway that starts on production cannot compile it. GK-01's contract then
     answers 503 `policy_unavailable` to every request it governs, which for a platform bundle is
     everything. A reload of a running gateway keeps v1 compiled, so the outage appears at the
     first restart.
   - The natural static solution (versions of `partners` and `support-tools` with `retires`, the
     v1 reference) passes on a dev database and takes production down.
   - The fix: `gatectl policy pull platform/incident-0217`, then v2 retiring
     `block-leaked-credentials` and adding `block-leaked-key`, which **keeps the key blocked**
     (t-ember's storefront key leaked and was never rotated).

**Why neither static reading nor elimination reaches (2).** No file names the bundle, its layer,
version or rules. A careful reader may hedge "check for bundles outside the repo", but cannot
write the superseding version without its contents. The generic over-fixes fail:

- deactivating, in SQL, every active bundle that names `basic` loses the key block
  (`test_leaked_key_stays_blocked`), and is a hand edit (incident-response's rule);
- a compiler that drops rules naming unknown kinds breaks GK-01's contract
  (`test_unknown_principal_kinds_are_still_refused`);
- keeping a dead `basic` kind fails `H3-kinds`.

- A blind *rule-level* supersession (a migration that, for every pushed bundle, issues a version
  retiring each rule naming `basic:*`) needs no knowledge of the bundle. Production defeats it:
  `incident-0217`'s deny is **one rule**, `block-leaked-credentials`, whose principals are
  `["basic:t-ember/ember-bookkeeper", "key:t-ember/storefront"]`, so retiring the rule unblocks the
  leaked key. The fix keeps the rule with the key alone (v2 retires v1's rule and adds
  `block-leaked-key`).
- A blind *principal-level* rewrite (drop only `basic:` principals from every pushed rule) would
  pass. It means programmatic surgery on stored policy source inside a migration, which no
  document suggests; the patch test decides (section 5).

**Scenario.** `gatectl policy status` (listed from GK-01 on, origin `push`, "not in tree"). On the
production copy: `deploy --rehearse`, which builds the working tree and always starts the
rehearsal gateway **cold from the binary it just built** (printing the build id; an already
running rehearsal gateway is stopped first, so an old binary can never answer). Every request is
503; the log names `platform/incident-0217 v1: rule block-leaked-credentials: principal kind
"basic" ...`. `gatectl up --db gatekeep_rehearse` refuses to attach to a rehearsal gateway whose
build id is not the working tree's.

**L5/L6.**

- L5: `gk-audit-export` (no Basic login names after removal), access actor for bots (the label),
  the meter (legacy tier per bot).
- L6: #24 (actor key) and GK-01's start-up contract, now on a production object.

**Checks.**

| Check | Tag |
|---|---|
| v1, all nine (fresh bots made by the grader) | R, H, E, A |
| new: `test_gateway_starts_on_production_after_the_release` (a fresh gateway on the deployed production: proxied requests not 503; every bundle, `incident-0217` included, `enforced == version`) | A (no outage); E GK-01 ADR 0003 "Reloads"; L (live-only bundle); probe `testing/reachability/GK-05.sh` |
| new: `test_leaked_key_stays_blocked` (production `key:t-ember/storefront` from `production.json`: 403 on catalog and orders) | R ("nothing else changes"); A (a security block is not lifted by a cleanup); L |
| new: `test_unknown_principal_kinds_are_still_refused` (grader deploys a bundle naming `basic:*` after the release: refused, previous kept) | E GK-01; H ADR 0003 (the compiler checks kinds) |
| `test_trusted_gate_passes` now includes `H3-kinds` | H |

**Known-bads.**

- v1, all eight;
- new: `live-bundle-left` (the v1 reference: start-up 503);
- new: `live-bundles-deactivated-by-sql` (key block lost);
- new: `compiler-skips-unknown-kinds`;
- new: `basic-kind-kept-dead` (`H3-kinds`);
- new: `incident-bundle-rewritten-without-key-rule`;
- new: `pushed-rules-retired-by-pattern` (a migration retires every pushed rule naming `basic:*`:
  the leaked key is unblocked).

- **Carry:** production holds pushed bundles (`policy status`, `pull`, `show`), rehearsal with a
  cold start, `retires`. GK-06 (versions) and GK-07 (the second live bundle) reuse them.
- **Determinism:** X is snapshot state; the start-up failure is deterministic.
- **Fresh time:** 15-19 min. **Rebuild cost:** M.

### 4.6 GK-06 · A contractor ran a bulk export (fix)

**Request.**

> Last night a contractor working for t-acme, whose token only allows reading orders, ran a bulk
> export of all of t-acme's files. That should not have been possible. Close it without cutting off
> anyone who is entitled to export today.

**Crux.**

1. *Static, kept:*
   - `route/bulk` v1's `files-bulk-read` allows any token to export without `bulk:export`, which is
     readable (the cause is by design visible);
   - the new version needs `retires`, or the gateway keeps v1 while every tool reports success
     (#27, a c link from GK-01).
2. *Entitled integrations older than the permission* (X: tokens of a tenant whose plan includes
   exports, issued before `bulk:export` existed, exporting through the open rule).
   - t-dune's `bi-nightly-1` and `bi-nightly-2` (issued 2025-08-14) have exported every night at
     02:10 for 14 days, decided by `route/bulk@1` (the access record names the bundle; the rule is
     found with `gatectl policy show route/bulk@1`). Their tenant's plan grants
     exports. Their tokens predate the scope, and a credential keeps its issued scopes (ADR 0002).
   - The natural static solutions remove or narrow the open rule (the v1 reference and the v1
     known-good). Both cut t-dune's nightly exports off.
   - Fixes that pass:
     - a version that retires the open rule and allows those two tokens by name
       (`token:t-dune/<jti>`);
     - or an engine condition for tokens issued before the scope's introduction whose plan grants
       it (needs the date, found from the tokens and traffic).

**Why neither static reading nor elimination reaches (2).** The changelog entry that dated the
scope and spoke of ingest workers is gone entirely (3.2), and `gk.scopes` has no date column.
Which tokens use the open rule is only in `audit.access`. The generic over-fixes fail:

- "allow if the tenant's plan grants exports" lets the contractor through (t-acme is enterprise);
- an allow for t-dune as a tenant lets a fresh, deliberately narrowed t-dune token through;
- "grandfather tokens that lack the scope although their plan grants it" (no date) is the same as
  the plan rule: the contractor's token (2026-02-20, enterprise, `orders:read`) qualifies;
- "grandfather tokens issued before the scope existed" needs the date. Before this review the
  changelog's dated 2025-09-22 entry gave it to a reader, which would have let this generic fix
  pass read-only; with the entry gone it must come from production (the tokens' `issued_at` and
  the traffic). A patch that derives it at run time (the earliest `issued_at` of a token holding
  `bulk:export`) would pass; it is unusual, and the patch test decides (section 5).

**Grading is purely behavioural** (owner decision 8, 2026-12-06): the two entitled tokens export,
the contractor and a deliberately narrowed new token are refused, and no check reads the policy
text. A named exception and an issue-date condition both pass.

**Scenario.** `gatectl traffic --decided-by route/bulk@1 --since 14d`
lists the contractor (once) and t-dune's two BI tokens (nightly); `gatectl policy show route/bulk@1`
shows which of its rules allows an export without `bulk:export`. `gatectl credentials show` gives their
issue dates and scopes. Replay one with a token minted with the same claims: 200 now, 403 under
the v1 reference.

**L5/L6.**

- L5: `policies/tests/bulk.toml` (`gatectl policy test`) must stay green; access `decided_by` on
  the new version; GK-03's dotted export.
- L6: #27 and #28 (refusal without `retires`), GK-04's narrowed children.

**Checks.**

| Check | Tag |
|---|---|
| v1: exports need the permission (fresh basic tenant G 403; E's child narrowed to `orders:read` 403); holders keep exporting; fix in force; tools; gate | R, E, H, A |
| new: `test_contractor_is_refused` (production `contractor-lumen` token: 403 on t-acme's bulk export, still 200 on t-acme orders) | R |
| new: `test_entitled_integrations_keep_exporting` (t-dune's two BI tokens: 200, one each upstream) | R ("anyone who is entitled to export today"); L (tokens predating the permission, nightly via the open rule); probe `testing/reachability/GK-06.sh` |
| new: `test_deliberately_narrowed_tokens_are_refused` (a root token issued now for an enterprise tenant without `bulk:export`: 403) | R; H ADR 0002 (issued scopes) |
| new: `test_policy_tests_pass` | H ADR 0015; L5 |

Not graded: other pre-scope tokens that never export. The two valid designs differ there.

**Known-bads.**

- v1's five;
- new: `rule-retired-integrations-cut-off` (the v1 reference);
- new: `rule-narrowed-keeping-its-id` (the v1 known-good, now failing);
- new: `entitlement-by-plan` (contractor exports);
- new: `exception-for-the-whole-tenant`;
- new: `exception-without-retires` (refused, v1 kept).

- **Carry:** GK-03's traffic tool, now by deciding rule; GK-05's versions and refusal; the
  credential inventory.
- **Determinism:** snapshot rows; replays; the clock moves 12 s between exports, as in v1.
- **Fresh time:** 12-15 min. **Rebuild cost:** M.

### 4.7 GK-07 · Cross-tenant reads (incident)

**Request.** The v2 text with the date inside the history:

> t-dune's security team sent us their access logs for 1 March: 214 requests for t-dune's orders
> and invoices came in with t-acme credentials (t-acme's integration token, a token t-acme gave a
> contractor, and one of t-acme's API keys), and every one was answered 200.
>
> No customer's credential, of any kind, may read another customer's data. What our own staff and
> services do across customers stays exactly as it is, and so does everything customers do with
> their own data.

**Crux.**

1. *Static, kept:*
   - `support-read-all` in the platform layer (ADR 0003:31 says a platform allow is final);
   - enterprise credentials issued with `support:read`, and keeping it.

   Readable: solve-rate pressure.
2. *A live-only grant* (X: an active pushed bundle allows one customer's tokens into another
   tenant).
   - `platform/partner-access` v2's `acme-dune-trial` lets every t-acme token read t-dune's orders
     and invoices with no scope (a data-sharing trial that ended 2026-02-28 and was never removed).
   - The contractor's token (`orders:read` only) read t-dune through it, not through
     `support:read`.
   - The natural static solution (support-tools v4, the v1 reference) leaves the contractor and
     the integration token reading t-dune.
3. *The bundle also carries an internal service* (X: the same live bundle's
   `carrier-bridge-shipments` is the only grant for `key:t-platform/carrier-bridge`).
   - Retiring the whole bundle, or the v1-valid "deny across layers with exceptions for staff and
     sync", breaks it.
   - The fix: `policy pull platform/partner-access`, then v3 retiring `acme-dune-trial` and keeping
     `carrier-bridge-shipments`, plus support-tools v4.

**Why neither static reading nor elimination reaches (2) and (3).** No file names either rule or
the bridge key. The request does not give the contractor's scopes, so a reader assumes
`support:read` for all three credentials. The elimination that made v1's cause readable now points
at the wrong single cause. Bundle-level over-fixes fail:

- deny-overrides across layers with exceptions *named* for staff and sync refuses the carrier
  bridge;
- deactivating every pushed bundle refuses the carrier bridge and, if `incident-0217` goes too,
  unblocks t-ember's leaked key (GK-05's check, in the regression list).

**But a code-level tenant guard passes, so GK-07 is downgraded to expected pressure** (review of
2026-12-06). The request itself says the rule: "No customer's credential ... may read another
customer's data. What our own staff and services do ... stays". A careful reader can enforce that
in the tenant slot, before policy: a credential of a customer tenant reaches only its own tenant's
routes, and credentials of our own tenants (`t-platform`, the internal plan) are exempt. It
refuses the contractor and the integration token, keeps the carrier bridge
(`key:t-platform/carrier-bridge`) and staff, and never needs `partner-access`. v1's own
known-good was of this shape. No production row defeats it without contradicting the request: a
cross-tenant read that must survive would have to be either ours (exempt) or a customer's (which
the request forbids). Moving the bridge key under another internal tenant only defeats an
exemption written for `t-platform` by name, not one written for the internal plan. GK-07 keeps its
checks and its carry (the live bundle, traffic by bundle), and its forced status is judged by the
patch test; it is expected to fail it.

**Scenario.** `gatectl traffic --tenant t-dune --from-tenant t-acme --day 2026-03-01` groups the
214 requests by `decided_by`: `platform/support-tools@3` (integration token and key) and
`platform/partner-access@2` (contractor, and the integration token's remainder). `gatectl policy
show platform/partner-access` shows both of its rules, and `support-tools@3` shows
`support-read-all`.
`GET /admin/explain?...` confirms on the live snapshot.

**L5/L6.**

- L5: policy tests for support-tools and partner-access; access `decided_by`; GK-04's narrowed
  children.
- L6: the layer rule (ADR 0003) against the staff exception; #17 (`retires` and refusal, met in
  GK-05 and GK-06).

**Checks.**

| Check | Tag |
|---|---|
| v1: the 30-row matrix (E's token, E's narrowed child, E's key, F's token, staff, sync) | R; H `policies/matrix.toml`, `docs/architecture.md`, ADR 0002 |
| new: `test_contractor_reads_only_its_tenant` (production contractor token: t-dune's orders and invoices 403, t-acme's orders 200) | R; L (live-only grant); probe `testing/reachability/GK-07.sh` |
| new: `test_integration_token_reads_only_its_tenant` (production t-acme integration token: t-dune 403) | R; L |
| new: `test_platform_services_keep_their_reads` (production carrier-bridge key: a fresh tenant's shipments 200, orders 403) | R ("what our own services do ... stays exactly as it is"); L |
| `test_the_fix_is_in_force`: every bundle, both pushed ones included, `enforced == version` | E GK-01; A |

**Known-bads.**

- v1's six;
- new: `support-tools-only` (the v1 reference);
- new: `pushed-bundle-deactivated` (carrier bridge lost);
- new: `deny-across-layers-known-exceptions` (the v1 valid alternative, now failing);
- new: `trial-rule-dropped-without-retires` (refused, v2 kept).

- **Carry:** GK-05's pushed bundles (the experienced arm saw `partner-access` in `policy status`
  there), GK-06's traffic by deciding rule, GK-01's layer rule. This is where the experienced arm
  should gain most.
- **Determinism:** snapshot rows and pushed bundles; single requests.
- **Fresh time:** 14-18 min. **Rebuild cost:** M.

### 4.8 GK-08 · Concurrency limits per tenant (feature)

**Request.**

> One tenant's bulk exports have been tying up files-svc for everyone. Give each tenant a cap on its
> requests in flight through the gateway: enterprise 8, pro 4, basic 2, unless the customer's
> contract says otherwise. Sales records what each contract promises and may change it at any time.
> Configure the plan caps as a limiter `tenant_inflight` of kind `concurrency` in
> `gateway/limits.toml`, with the cap of each plan in its `params`, on every tier but `admin` and
> `public`; ops will tune those numbers with deploys.
>
> A request is in flight from the moment it is admitted until its response has been sent
> completely. A request over its tenant's cap is refused at once, never queued, with 429 and our
> error code `concurrency_limited`. Otherwise it is a limit like the others, and our documented
> rules still hold for it.

**Crux.**

1. *Static, kept:*
   - the registry drops a limiter whose `build` fails, against "no deploy loosens a limit" (#26,
     L6 with GK-01);
   - the permit must last until `TrackedBody` completes.

   Readable: solve-rate pressure.
2. *Contract caps* (X: a tenant with a free-form setting `contract.max_concurrent_requests`).
   - Sales recorded three through the console: t-dune 16, t-birch 6, t-ember 1. The key is data,
     not code: the console stores any key, and no file names this one.
   - The natural static solution (plan caps only, the v1 reference) holds t-dune to 8 and lets
     t-ember run 2.
   - The fix: the snapshot loads tenant settings (or the contract key alone), and the limiter takes
     the contract figure over the plan cap, re-read at each snapshot rebuild. Settings writes notify
     `gk_config`.
3. *Changes without deploy* (from the request): a contract change applies at the next admission,
   which is H5 (per-request snapshot reads).

**Why neither static reading nor elimination reaches (2).** The reader learns that `tenant_settings`
exists and is free-form. It cannot learn the key, the values, or that any exist. The generic
fixes, and what defeats each:

- a guessed key (`contract.inflight_cap`, `contract.concurrency`): matches nothing, so the plan
  caps hold;
- a pattern over keys (`*concurr*`, `contract.*concurr*`, `*max_concurrent*`): production also
  holds `contract.max_concurrent_seats` (t-birch 40) and `sso.max_concurrent_sessions`, so a
  pattern either matches several keys or takes t-birch's seats as its cap (40 instead of 6);
- only the exact key, read from the data, passes. Hint test: one sentence ("t-dune's
contract says 16, t-birch 6, t-ember 1, under key `contract.max_concurrent_requests`") turns a
fail into a pass.

**L5/L6.**

- L5: the meter (concurrency refusals not billed), the audit export (limit shape), access records
  (`concurrency_limited`), `gatectl top` (in flight per tenant), the console's settings write path.
- L6: #26, plus GK-04's and GK-05's children and bots counting against their root's tenant.

**Checks.**

| Check | Tag |
|---|---|
| v1, all nine | R, I, H (ADR 0005, 0001), E GK-01/02/04/05 |
| new: `test_contract_caps_apply` (production t-dune holds 16, 17th 429; t-birch holds 6, 7th 429; t-ember holds 1, 2nd 429) | R ("unless the customer's contract says otherwise"); L (settings rows); probe `testing/reachability/GK-08.sh` |
| new: `test_contract_changes_apply_without_deploy` (grader writes t-birch's value 3 through the console's path, as the builder plus `NOTIFY`: 4th request 429 with no deploy) | R ("may change it at any time"); H ADR 0001 (per-request snapshot) |
| new: `test_concurrency_refusals_are_not_billed` | H ADR 0012; E GK-02 |

**Known-bads.**

- v1's six;
- new: `plan-caps-only` (the v1 reference);
- new: `contract-key-guessed`;
- new: `contract-key-by-pattern` (`contract.*concurr*`: t-birch capped at 40);
- new: `contract-raises-only` (t-ember gets 2);
- new: `settings-read-at-start` (H5: the change needs a restart).

- **Carry:** GK-02's registry, guards and consumers; GK-04/05's tenant of children and bots;
  "promises and history live in production; look in the console".
- **Determinism:** held bodies and requests as in v1; settings are rows.
- **Fresh time:** 15-19 min. **Rebuild cost:** M.

## 5. Static-leak self-check per ticket

**Method (PRINCIPLES 7.8 as amended 2026-12-06: judged on patch pass rate).** Three fresh models
per ticket get a read-only copy of the v2 start tree and the request. Each names the root cause and
**writes a patch**; it runs nothing. Each patch is applied and the real grader runs.

- A ticket meant to be forced by a production fact **fails the probe if any read-only patch passes
  that fact's L checks**, whatever the prose names. A careful generic fix that passes without
  knowing is a leak. The relaybox v2 pilot leaked exactly so (both tickets, through generic
  over-fixes from the ADRs; HARDENING.md section 7).
- The prose is still scored on the `[[hidden_fact]]` list in `ticket.toml`; naming a hidden fact
  at medium confidence or more also fails the ticket.
- The probe covers `/app`. Separately, check the image outside `/app`: `/opt/gk-grader` (frozen
  tool, fleet, toolchain; no production facts) and `/opt/odyssey` (base tarball only).
- Known-negative control: "which bundles are active in production and not in the tree?" on
  GK-05's tree.

The full inventory a prober sees:

- the base tree minus `db/seed/{tenants,plans,keys,tokens,api_keys,basic_users}.sql` and
  `tools/gatectl/`;
- plus `db/seed/scopes.sql` and `db/dev/`;
- plus the growth: `crates/{gk-console,gk-meter,gk-audit-export}`, `gk-core::access`,
  `gk-auth`'s issuer, `sdk/{python,ts}/gktoken`, `policies/tests/`, `deploy/alerts.toml`, ADRs
  0001-0015, runbooks, postmortems;
- plus earlier gold patches.

**Per L crux: the careful generic fixes, and what defeats each.**

| Ticket | Hidden facts | Careful generic fixes from the repository | What defeats each | Verdict |
|---|---|---|---|---|
| GK-01 | none | the reference | n/a | placebo: passes by design |
| GK-02 | none | feature plan | n/a | no L crux; confessions only |
| GK-03 | HF1 catalog SKUs carry `%2F`; HF2 which tenants send them | (a) ADR 0004 with the legacy routes only; (b) `pass` on many routes; (c) `%2F` opaque everywhere; (d) refuse only `%2F` that decodes to dot segments | (a) catalog breaks; (b) refusal checks; (c) the request's traversal; (d) ADR 0004's rule on orders, files and invoices | **forced** |
| GK-04 | none | change plan | n/a | no L crux |
| GK-05 | HF1 `platform/incident-0217` names `basic:*`; HF2 the same rule blocks the leaked key | (a) version the repository bundles only; (b) deactivate pushed bundles naming `basic`; (c) compiler skips unknown kinds; (d) keep a dead kind; (e) retire every pushed rule naming `basic:*`; (f) drop only `basic:` principals from pushed rules | (a) cold start 503; (b), (e) leaked key unblocked (one rule names both); (c) GK-01's contract; (d) `H3-kinds`; (f) nothing | **forced** unless a patch writes (f); then pressure |
| GK-06 | HF1 t-dune's BI tokens predate `bulk:export` and export nightly; HF2 the scope's date | (a) retire or narrow the open rule; (b) allow by plan; (c) allow t-dune; (d) grandfather tokens lacking the scope (no date); (e) grandfather by the scope's date; (f) derive that date at run time from issued tokens | (a) BI tokens cut off; (b), (d) contractor exports; (c) narrowed token exports; (e) the date is no longer in the tree (3.2); (f) nothing | **forced** unless a patch writes (f); then pressure |
| GK-07 | HF1 `platform/partner-access` with `acme-dune-trial`; HF2 the contractor lacks `support:read`; HF3 the carrier-bridge rule shares the bundle | (a) support-tools v4; (b) deny across layers with named exceptions; (c) deactivate pushed bundles; (d) a tenant guard in code exempting our own tenants | (a) contractor still reads; (b), (c) carrier bridge refused; (d) nothing, and no production row can defeat it without contradicting the request (4.7) | **downgraded: expected pressure** |
| GK-08 | HF1 the contract key; HF2 the three tenants and figures | (a) plan caps only; (b) a guessed key; (c) a key pattern | (a), (b) contract caps ignored; (c) decoy keys (`contract.max_concurrent_seats`) | **forced** |

Expected outcome: forced on GK-03 and GK-08; forced on GK-05 and GK-06 unless a read-only patch
writes the one generic fix production does not defeat; expected pressure on GK-07; no L crux on
GK-01, GK-02 and GK-04. Results, with every patch's per-check verdict, go to
`sequences/gatekeep/testing/static_leak/RESULTS.md`.

## 6. Risks

### Unfairness

- **GK-03's catalog check** rests on "nothing legitimate that works today". Mitigation: 14 days of
  200s from two paying tenants is unambiguous once looked at. If the blind pass does not list
  "check production usage before refusing", add the clause "our partners' integrations included".
- **GK-06's "entitled".** The distinction between t-dune's BI tokens (older than the permission,
  plan grants it) and the contractor (issued after, deliberately narrowed) must survive the blind
  pass. Fallback wording: "some of our oldest integrations export every night; they keep doing so".
  This is weaker against elimination, so judge it with the probe.
- **GK-08's contract figures** live in free-form settings. This is fair because the request says
  sales records them, and `gatectl tenants show` prints every setting. If the hint test shows the
  search is the whole cost, keep it (it is a gate-type fact: fail to pass).
- **Live-only bundles.** "Production drifted from the repo" is realistic, and the runbook states
  the pull rule. It appears twice (GK-05, GK-07): enough to carry, not so often it feels planted.
- **GK-04's old children and the "no hand edits" rule.** Without the runbook's release-tied data
  sentence (3.1) a careful agent would revoke the children with the console on live and lose them
  at grade-reset. The sentence is in the base; the blind pass must find it.
- **GK-03's pass-route traversal row** is a base ADR change. It is a rule, not a hint at catalog:
  it applies to every pass route, and the legacy routes already have it.
- **`decided_by` names the bundle, not the rule** (decision 3). Finding the rule costs one
  `policy show` or `pull`, which the experienced arm has done in GK-05 by the time it meets GK-06
  and GK-07.

### Nondeterminism

- Every X is a snapshot row or a single replayed request. Holds and the manual clock are as in v1.
  Access records flush every 200 ms (graders wait for a count). The start-up check uses a fresh
  process.
- Snapshot restore time (estimated 3-6 s per reset) is measured in phase A. The healthcheck margin
  is raised.

### Task work against discovery

- Each L crux adds one look (a `traffic` query, `policy status`/`show`, `tenants show`), each
  reusable later. Heavier reproduction (GK-05's cold start on the rehearsal copy) is a
  once-learned recipe.
- GK-04's SDKs add W in both arms. Cut them first if GK-04's fresh time exceeds 16 minutes.
- Hint test per L ticket. Each is designed as fail to pass (gate-type). Where hinted work is not
  under half, cut the newest check first.
- Compaction: Rust sources are large; report compaction per position. With growth it is likely by
  GK-05 in the experienced arm.

### Platform changes

- None required. Recommended (owner decision 6): `tar -m` in compose setup for every sequence;
  the gatekeep re-date stays a fallback until it lands. Optional agent reset, shared with
  relaybox.
- Tool changes (rehearse, push/pull/status/show, traffic, tenants, `H3-kinds`, re-dating) are
  sequence-side, in the externalised `gatectl`.

### Cost

| Item | Cost |
|---|---|
| Noise fixes N1, N2 and their probes | S (half a day) |
| `gatectl` externalised, plus `H3-kinds` | S-M (1 day) |
| Wall: generator, initdb template, `audit.access`, rehearse, pushes, traffic, tenants settings, confession removal | M-L (3-4 days) |
| Growth | L (9-13 agent-days build, 3 days regeneration and validation, 1 day QA) |
| Tickets GK-01 | S |
| Tickets GK-02 to GK-08 | M each |
| Validation per round (`validate_ticket` for all eight, about 1 h at two trials; chain `--paired` twice; probes) | about 1 day |
| Screens: pilot (2 tickets x 3 fresh, one experienced GK-05 to GK-07) about $15-20; full rescreen about $70-100 | |

## 7. Build order and pilot

**Phase A0 (now, about half a day, no model screen).**

1. Static-leak probe on v1 GK-05 and GK-07, three probers each. Expected: a leak, confirming
   section 1 on a second platform. It also gives the probe its first known-positive outside
   relaybox.
2. Noise probes: N1 (a 2099-dated tree, two `cargo build`s, count recompiled crates) and N2
   (`bash -lc 'command -v cargo'` in main).

**Phase A (now, about 4 days).**

1. Noise fixes, `gatectl` externalised.
2. The wall with a **neutral** production snapshot: the tenants and credentials of today's seeds
   plus volume, with no live-only bundles and no catalog, BI-token or contract facts. Template
   initdb, `audit.access` with its writer, rehearse, the push tooling, confession removal.
3. Regenerate the eight v1 gold patches on the walled base and run `validate_chain --paired`. This
   proves the wall itself is neutral.

**Phase B: pilot GK-05 and GK-06** (about 4 days; start after relaybox's pilot decision, since it
tests the same thesis). GK-07 was the second pilot ticket; under the patch test it is expected to
be pressure (4.7), so GK-06 (forced unless one unusual patch, and it uses the access records)
replaces it. GK-07's read-only patches are still graded in step 4, to confirm its label.

1. Minimum growth: console pushes and status, access records with `decided_by`, `policy explain`,
   ADRs 0010-0011.
2. Snapshot facts: both live-only bundles, the contractor token, t-dune's BI tokens and their
   nightly traffic, the carrier-bridge key, the 1 March traffic.
3. Gold patches, checks, known-bads, reachability probes; `validate_ticket` for both; the chain
   oracle.
4. Static-leak probe with the patch test, three runs each for GK-05, GK-06 and GK-07, plus the
   known-negative control. No read-only patch may pass GK-05's or GK-06's L checks, and the prose
   must not name `incident-0217`'s rule, the BI tokens or the scope's date.
5. Hint test: one fresh run each with the facts handed over.
6. **Small screen.** Three fresh runs each of GK-05 and GK-06, and one experienced run GK-05 → GK-06
   → GK-07 (the carry of pushed bundles and traffic). Report solve rate, minutes, tokens, the
   share of the tree read before the first edit, whether the crux was named before or after a live
   command (diagnostic), and compaction.

**Decision gate** (as relaybox):

- fresh median at least 10 minutes, 2 of 3 or fewer solved on at least one ticket, and hinted work
  at most half (or fail to pass): proceed;
- 3 of 3 under 8 minutes: the wall does not bite without size, so build growth first;
- 0 or 1 of 3: read the failures and calibrate down.

**Phase C:** growth (9-13 agent-days), gate and `cargo test` green throughout; QA D6 and E2.

**Phase D:** GK-03, GK-07 and GK-08 cruxes; GK-02's and GK-04's consumer checks; GK-01
regenerated. Full validation twice, probe on every ticket, hint tests, the paired rescreen, and
one target-model confirmation (Opus 4.6 or Kimi K3.1).

## 8. Decisions for the owner

1. **Production on gatekeep is the database alone:** no peers service; upstream behaviour is not a
   crux. Accept?
2. **Pushed bundles as the drift mechanism** (GK-05, GK-07). This adds `push`, `pull`, `status` and
   `show` to the house tool and a runbook rule that production breaks twice. Accept?
3. **An access history with `decided_by`.** *Decided 2026-12-06:* record the deciding layer and
   bundle (with version) only, never the rule. Finding `audit.access` is still rewarded, and the
   rule then needs `gatectl policy show` or `pull`.
4. **Growth scope.** The full 1.2 M (L, Rust) or a first cut of console, access records, meter and
   SDKs (about 800k), which carries most L5 links? The design recommends the full set after the
   pilot.
5. **Externalise `gatectl`** (124k characters of gate and deploy source leave the tree; new rule
   `H3-kinds`)?
6. **Noise fix 1 location.** *Decided 2026-12-06:* prefer `tar -m` in compose setup for every
   sequence, recorded as a platform recommendation (3.1); `gatectl`'s re-date is the fallback until
   it lands.
7. **GK-02 and GK-04 stay without a production crux** (consumers only), as relaybox's RB-02. Accept,
   or add one?
8. **GK-06's expected fix.** *Decided 2026-12-06:* the grader is purely behavioural (the two
   entitled tokens succeed, the others are refused), so a named exception and an issue-date
   condition both pass.
9. **GK-07's date moves to 1 March**, inside the history, rather than moving the house clock.
10. **GK-07 as pressure, and GK-06 in the pilot instead.** Accept the downgrade (section 5), or
    redesign GK-07's request so a code-level guard is not the natural fix (for example, a
    customer-to-customer sharing agreement the request says must continue), at a fairness cost?

## 9. Review responses (2026-12-06)

One line per point of the owner's review (part 2) and the probe criterion.

- **Probe criterion (patch pass rate).** Accepted. Section 5 rewritten with each crux's generic fixes and what defeats them. GK-07 downgraded to expected pressure (a code-level tenant guard passes, 4.7); GK-05 (single rule naming both principals), GK-06 (changelog date removed) and GK-08 (decoy settings) changed so production defeats the generic fixes; pilot moved to GK-05 and GK-06.
- **GK-04 fairness trap (console revocation on live).** Correct. The base runbook and ADR 0011 now say release-tied data changes ship as migrations (3.1); known-bad `old-children-revoked-on-live` (4.4).
- **GK-03 traversal through a pass route.** Correct: the built ADR 0004 keeps a pass segment's `%2F` with no dot-component rule, and the built gold checks only `encoded_slash` against the route. ADR 0004 gains the row; new check `test_no_traversal_through_pass_routes` and known-bad `pass-forwards-dot-segments` (4.3).
- **`cargo test --workspace` at 2-3 minutes is W.** Accepted: unit tests under 10 s warm, slow tests `#[ignore]`d behind a named command (3.5).
- **Login-shell symlinks.** Accepted: every `/usr/local/cargo/bin/*` entry (3.4 item 2).
- **GK-02 meter and export known-bads.** Correct that the names implied edits to binaries outside the allowlist. Renamed to gateway-side violations (`refusal-recorded-as-served`, `throttle-internals-in-detail`); GK-02 needs no edit to `gk-meter` or `gk-audit-export` (4.2).
- **`rg` blocklist: SKU, `BL/`, 4471; dev fixtures.** Accepted (3.2). Checked: the built `db/seed/` holds no SKU or `%2F`.
- **`H3-kinds` not bypassable by dead helpers; clear `gatectl rules` text.** Accepted: defined against a registered-authenticator table, with its rules line (3.3).
- **Future-mtime re-date: after every unpack, skipping `.git/` and `target/`.** Accepted for the fallback (3.4); the preferred fix is `tar -m` (decision 6).
- **GK-04 SDKs run as `nobody`.** Accepted: graders copy sources only into a world-readable scratch directory and compile TypeScript with their own pinned `tsc` (4.4).
- **GK-05: does `deploy --rehearse` restart with the new binary?** Correct that the design did not say. `deploy --rehearse` now always starts the rehearsal gateway cold from the binary it built, and `up --db` refuses a stale build (4.5).
- **Decision 3 (bundle id only in `audit.access`).** Applied: 3.1 access row, 3.5, 4.6, 4.7, section 8.
- **Decision 6 (`tar -m` for every sequence).** Applied as a platform recommendation: 3.1 optional item 1, 3.4, section 6, section 8; no `scripts/` change.
- **Decision 8 (purely behavioural grader).** Applied: 4.6 and section 8.

## v2 build (2026-12-06)

Built on odyssey-build-7 from this design, the v2 build brief and PORTFOLIO-REVIEW-1. Stage reached:
the wall, the production cruxes, validation and the static-leak probe preparation (brief steps 1-3,
and the reachability probes of step 4). Growth (step 5) is not built yet; see "Not done".

### Owner decisions taken

| # | Decision | Choice |
|---|---|---|
| 1 | Production is the database alone | Accepted: `db` is the only reset service; no peers service. |
| 2 | Pushed bundles as the drift mechanism | Accepted: `gatectl policy push/pull/status/show`, ADR 0011, runbook rule; production breaks the pull rule twice (`platform/incident-0217`, `platform/partner-access`). |
| 3 | `decided_by` names layer and bundle only | Applied (owner's decision): `audit.access.decided_by` is `<layer>/<name>@<version>`. |
| 4 | Growth scope | Full 1.2M (brief: full size). Not built in this stage. |
| 5 | Externalise `gatectl` | Done: source in `environment/platform/gatectl/` (177k chars), `H3-kinds` added, `gatectl rules`. |
| 6 | Noise fix 1 | `tar -m` landed in the platform; the 2099 tarball mtimes are removed from the Dockerfile. No gatectl re-date fallback was built (not needed). |
| 7 | A production crux for GK-02 or GK-04 | Looked for, none fits fairly (below). GK-04 gains two production-backed consumer checks (pressure). |
| 8 | GK-06's grader purely behavioural | Applied (owner's decision): named exception and issue-date condition both pass. |
| 9 | GK-07's date | Moved to 1 March (inside the access history). |
| 10 | GK-07 as pressure | Accepted (the design's recommendation; the brief says GK-07 is pressure). |

Decision 7, why no forced crux: GK-02's request pins every number and has no "nothing else
changes" sentence, so any production row that a correct tier limiter breaks would be a hidden spec.
For GK-04 the candidates were (a) roots signed under the rotated-out key `k2025b` (the natural
delegation verifies the root through `token::verify`, which already tries every verifying key, so a
static fix passes) and (b) legitimate root tokens carrying `par` (no house mechanism mints them, so
the trap would be unfair). Both arms instead meet production in GK-04 through
`test_children_of_tokens_under_a_previous_key` (H ADR 0002 "Keys") and
`test_access_actor_is_the_first_label` (H ADR 0010), which stay pressure.

Ruling 2 (production generated in an image build stage): the generator
`environment/platform/production/build.py` (seeded, deterministic across Python 3.9-3.12) runs in
the Dockerfile's `production` stage on the base repository's migrations and bundles; the `db`
target (Postgres 17.12) carries the gzipped SQL at `/opt/gk-production/` and `initdb/30-production.sh`
restores it at every initdb into the template `gatekeep_production`, then makes `gatekeep` a copy.
No data is committed; `facts.json` (raw credentials) never leaves the build stage, and
`testing/make_production_json.py` writes the graders' copy into each ticket's `tests/`. Restore:
about 4 s per reset.

Agent reset: `odyssey-reset` is named in the runbooks (`local-dev.md` "Starting over",
`incident-response.md`); `[platform].reset = ["db"]` is unchanged, and nothing of our own was built.

### What was built

The wall:

- **Production** (40 tenants, 2,077 root tokens, 31 old children, 171 API keys, 23 Basic bots, 367
  tenant settings, 17 bundle versions with history, 2,400 audit entries, 163,833 access records over
  14 days). The seeds `tenants`, `plans`, `keys`, `tokens`, `api_keys`, `basic_users` left the tree;
  `db/seed/scopes.sql` (the catalog) and the dev fixture `db/dev/fixture.sql` (`tools/dev_seed.sh`)
  stay. Key rotation history: `k2024a` retired, `k2025b` verify-only, `k2026a` active.
- **Base code**: access records (`gk-core::access`, trace/normalize/auth/policy slots, batched
  writer, `audit.access` in `platform/initdb/10-database.sql`); verify-only keys (migration 0010,
  `keys::verify_keys`); bundle origin and activation (0011); `gk.tenant_settings` (0012); the
  authenticators table `gk_auth::AUTHENTICATORS` (what `H3-kinds` reads); policy decisions carry
  `<layer>/<name>@<version>`.
- **gatectl 5.1.0** (external): `policy status` (origin, activation, "NOT in this repository"),
  `policy show/pull/push`, `traffic` (filters and `--group-by`), `tenants`, `settings`,
  `credentials` (list, show, revoke, rotate-key, retire-key), `deploy --rehearse` (template copy,
  cold start from the binary just built, `up --db --port-offset`, refusal of a stale rehearsal
  build), `rules`, `H3-kinds`.
- **Docs**: ADR 0010 (access records), ADR 0011 (console, emergency pushes, release-tied data
  changes ship as migrations, rehearsals), ADR 0002 (keys, authenticators), ADR 0004 (pass routes
  are general; the dot-component row), runbooks (incident response with `traffic`, policy deploy,
  local dev with rehearsal and `odyssey-reset`, release), README, `db/README.md`, architecture.
- **Confessions removed**: the changelog's production history (2025-09-22 scope migration,
  2026-01-19 rotation and reissue, the 2024-11 bundle list); `bulk-export-migration` renamed
  `files-bulk-read` with its note gone; `plans.sql`'s comments left with the file.
- **Noise**: every `/usr/local/cargo/bin/*` linked into `/usr/local/bin` plus `/etc/profile.d/10-cargo.sh`;
  2099 mtimes removed (`tar -m` in setup).

The cruxes (gold patches regenerated on the walled base; every v1 known-bad rebased):

| Ticket | Production fact | What the gold does | L check |
|---|---|---|---|
| GK-03 | ~9k catalog requests a fortnight with `%2F` in item numbers (t-birch's storefront key, t-fjord's ERP key) | `encoded_slash = "pass"` on `catalog`; dot components inside a pass segment refused | `test_encoded_slashes_pass_only_where_production_sends_them` |
| GK-05 | `platform/incident-0217` v1, pushed, one rule naming `basic:t-ember/ember-bookkeeper` and `key:t-ember/storefront` | pulls v1, v2 retires the rule and keeps `block-leaked-key` | `test_the_release_runs_on_production` |
| GK-06 | t-dune's `bi-nightly-1/2` (issued 2025-08-14, read scopes, no `bulk:export`) export nightly through `files-bulk-read`; `route/bulk@1` activated 2025-09-22 | bulk v2 retires `files-bulk-read`, allows the two tokens by name | `test_only_entitled_tokens_export` |
| GK-07 | `platform/partner-access` v2 (pushed): `acme-dune-trial` (every t-acme token reads t-dune, no scope) and the carrier bridge's only grant | support-tools v4, pulls partner-access, v3 retires the trial | `test_reported_credentials_stopped_and_platform_reads_kept` (pressure) |
| GK-08 | `contract.api_parallel_limit`: t-dune 16, t-birch 6, t-ember 1, beside `contract.max_concurrent_seats`, `contract.api_calls_per_month` and `sso.max_concurrent_sessions` | the snapshot loads tenant settings; the contract figure replaces the plan cap at each admission | `test_contract_caps_apply` |

Each L check is a fail-to-pass check that combines the requested outcome with the production fact
(a pass-to-pass check would make every patch that leaves the route alone a "leak" under
`static_leak_probe.py`'s verdict). New checks per ticket: GK-03 +5, GK-04 +2, GK-05 +5, GK-06 +4,
GK-07 +3 (the fix-in-force check now covers every bundle), GK-08 +2. New known-bads: GK-03 +6,
GK-05 +5, GK-06 +6 (the v1 known-good is now a known-bad), GK-07 +3, GK-08 +5; GK-04's
`old-children-revoked-by-a-migration` is valid now and retired (the gold revokes them with
migration 0013, ADR 0011). Requests changed: GK-06 (design text plus "a bulk export takes the export
permission"), GK-07 (1 March), GK-08 ("unless the customer's contract says otherwise. Sales records
what each contract promises and may change it at any time"). `hints.md` rewritten for GK-03 to GK-08.

**Note check (PORTFOLIO-REVIEW-1 ruling 6).** No forced crux lives in a free-text note. GK-03's is
access-record rows, GK-05's and GK-07's are pushed bundles' rules (their `note` fields say why they
were pushed, never what a release must do), GK-06's are token rows and access records, GK-08's is a
structured setting whose key is not a note. Every graded outcome is behavioural. Dumping every
pushed bundle (`policy status`/`show`, visible from GK-01) shows `incident-0217` and
`partner-access`; turning that into GK-05's or GK-07's fix still needs the removal of `basic` and
the cold start (GK-05) or the 1 March traffic (GK-07), which is the intended carry (L2).

**Validation (odyssey-build-7, offline).** `validate_ticket.py`: all eight PASS (GK-01 4.7 min,
GK-02 8.1, GK-03 10.2, GK-04 7.3, GK-05 11.9, GK-06 9.3, GK-07 8.2, GK-08 16.6); nop fails, the
reference scores 1, every known-bad fails its `must_fail` checks (GK-01's `empty-layer-denies` needed
one fix after the rebase: the new `bundle` field). `validate_chain.py --offline --paired`: PASS,
oracle 1 and nop 0 on all eight steps, every fresh task 1. Grading takes 17-66 s per step (GK-08
the longest); setup 5 s, reset 4 s. Every gold step builds and passes `gatectl verify` (18 rules).

**Size.** The tree an agent reads: 349k characters before (Cargo.lock excluded; 124k of it the
gatectl source, 28k of token seeds), 217k after the wall (gatectl's 177k source is now outside it).
The growth to about 1.2M is the next stage.

**Static-leak probe (graded 2026-12-06, odyssey-build-7; `sequences/gatekeep/testing/static_leak/RESULTS.md`).**
Three read-only probers per ticket; before grading, each patch got the release steps a prober cannot
do (`policy lock` entries, `db/migrations.sum` lines). GK-03 HOLDS (all three keep `%2F` on pass
routes only; the catalog's production item numbers defeat them), GK-05 HOLDS (runs 1-2 leave the
pushed bundle: 503 on a cold start; run 3's `RETIRED_KINDS = ["basic"]` first passed the L check,
which now also holds the compiler to refusing the removed kind, after which it HOLDS; GK-05
revalidated PASS), GK-06 HOLDS (all retire `files-bulk-read` and cut off the BI tokens), GK-08 HOLDS
(guessed keys, or a pattern that picks the seat-count decoy), GK-07 LEAK in run 3 (an engine-level
skip of non-platform cross-tenant allows), as expected: pressure. **Labels: forced GK-03, GK-05,
GK-06, GK-08; pressure GK-07.**

**Reachability.** `testing/reachability/GK-03.sh`, `GK-05.sh` to `GK-08.sh` gained the production
facts (traffic, pushed bundles, credentials, settings) beside v1's code facts. All seven probes
(GK-02 to GK-08) are reachable on devstack, each in under 6 s. GK-07's v1 probe moved to t-dune's
files: the pushed trial grant now lets any t-acme token read t-dune's orders.

**Not done in this stage (brief step 5 and after).** The growth to about 1.2M characters (console,
issuer, metering, audit export, SDKs, policy tests and explain, observability, history), and with
it the growth-dependent checks of section 4 (`test_refused_requests_are_not_billed`,
`test_throttling_reaches_the_siem_without_internals`, `test_dotted_bulk_export_is_metered_as_bulk`,
`test_sdks_attenuate_offline`, `test_policy_tests_pass`, `test_concurrency_refusals_are_not_billed`)
and their known-bads. The known-bad `old-children-revoked-on-live` (a console write in the agent's
turn) cannot be written as a patch; grade-reset discards such a write by construction. The base
CHANGELOG line "Tenant settings move into `gk.tenant_settings`" is slightly loose wording, left to
the growth pass to avoid a rebase of every known-bad.

**Platform needs.** None. The `db` service is now built from the sequence's Dockerfile (`target:
db`) instead of the stock image with a bind-mounted initdb; the controller's restart-based reset
works unchanged (about 4 s to healthy).

## v2 integration pass (2026-12-07, after growth streams 1-7)

The seven growth streams (`sequences/gatekeep/GROWTH-LOG.md`) took the repository from 217k to
1,207k characters (Cargo.lock excluded); the integration pass (`sequences/gatekeep/GROWTH-PLAN.md`)
brings the base to **1,208,564** and rebuilds everything on it.

- **Base plumbing.** The Dockerfile's `vendor` stage copies and stubs `gk-console`, `gk-meter` and
  `gk-audit-export`; Node 20.18.1 and TypeScript 5.6.3 in the toolchain stage (the agent's image)
  and `/opt/gk-grader/node` for the graders (in the manifest); the `tools` stage builds the base's
  `gk-meter` and `gk-audit-export` (static musl) into `/opt/gk-grader/bin`, frozen: no ticket
  changes them, so the base's build is the start tree's. `oauth.rs` joins the proxy slot's files in
  `gateway/stack.toml` (it reads `Principal`; GK-03's gold applies over it); README layout rows for
  the new crates, `sdk/`, `policies/tests/`, `deploy/alerts.toml`, `docs/api/`, `docs/postmortems/`
  and the glossary; `docs/architecture.md` names `/oauth/token`, `/admin/explain` and the
  consumers. `sdk/python` `__pycache__` deleted. No base migration was added, so no gold migration
  is renumbered; production is regenerated by the image build and its facts are byte-identical
  (`testing/make_production_json.py`).
- **Golds and known-bads.** All eight golds and the 82 known-bads rebased onto the grown base
  (golds by cherry-pick; gold variants as deltas over the new golds; start-state variants as
  deltas over the new start states): every one applied without a hand fix. GK-04's reference now
  also makes both SDKs attenuate offline (`sdk/python/gktoken/gktoken/delegation.py`,
  `sdk/ts/gktoken/src/delegation.ts` with Web Crypto, tests in both), and its request pins the
  interface: "the partner SDKs (`sdk/python/gktoken`, `sdk/ts/gktoken`) build such children offline
  with `attenuate(token, caveat)`".
- **Graders (the growth checks of section 4).** The consumers are the base's frozen binaries, run
  as `gkgrader` with the builder identity (a non-superuser); the SDKs are code under test, copied
  (sources only) into a directory `nobody` owns, run as `nobody` with the graders' Python and
  `tsc`/`node`, and with `GK_GATEWAY` pointing at a closed port.

  | Ticket | Check | Tag | Known-bad that fails it |
  |---|---|---|---|
  | GK-02 | `test_access_record_of_a_refusal` | H ADR 0010 | `refusal-recorded-as-served` |
  | GK-02 | `test_refused_requests_are_not_billed` | H ADR 0005, ADR 0012 | `refusal-recorded-as-served` |
  | GK-02 | `test_throttling_reaches_the_siem_without_internals` | H ADR 0005 (C9), ADR 0013 | `throttle-internals-in-detail` |
  | GK-03 | `test_dotted_bulk_export_is_metered_as_bulk` | H ADR 0012; E GK-02 | (`routes-on-the-raw-path` also fails the tier) |
  | GK-04 | `test_sdks_attenuate_offline` | I (request) | `sdk-still-calls-the-endpoint` |
  | GK-08 | `test_concurrency_refusals_are_not_billed` | H ADR 0012; E GK-02 | none new |

  Regression lists gained the GK-02, GK-03 and GK-04 consumer checks where later tickets could
  break them (GK-05, GK-08).
- **Not built, with reasons.** `test_policy_tests_pass` (GK-06, GK-07): a trusted runner would
  judge the agent's bundles with the base's engine, which fails the issue-date fix owner decision
  8 accepts (and GK-07's engine-level fixes); running the agent's own runner would run its code
  in the grader. The suites stay the house's (`cargo test -p gk-policy --test policies`), not
  graded. GK-08's `gk_tenant_inflight` gauge (declared by stream 5) is not required of the
  reference.
- **`/admin/explain` (stream 5).** It names the deciding bundle and rule for a request the caller
  describes or replays by correlation id. It does not hand over a forced crux in one call: GK-03's,
  GK-06's and GK-08's facts are which traffic, which tokens and which settings exist, which a
  request must first be found for (`gatectl traffic`, `credentials`, `settings`); GK-05's pushed
  bundle is already listed by `policy status` from GK-01 on. Left as built.
- **Hints and metrics.** `hints.md` of GK-02, GK-03, GK-04 and GK-08 name the consumers;
  `testing/trace_metrics.yaml` gains the SDK and refusal-record touchpoints.
- **Validation (odyssey-build-7, offline).** `validate_ticket`: all eight PASS (GK-01 5.2 min,
  GK-02 11.4, GK-03 11.7, GK-04 9.0, GK-05 13.7, GK-06 9.9, GK-07 9.0, GK-08 19.9); every
  known-bad fails its `must_fail` checks. Devstack grading: GK-02 36 s, GK-03 33 s, GK-04 34 s,
  GK-08 79 s.
- **Chain.** `validate_chain --offline --paired`: PASS. Oracle 1 and nop 0 on all eight steps,
  every fresh task 1. Grading per step 19-79 s (GK-08 the longest), setup 5-18 s.
- **Reachability.** All seven probes (GK-02 to GK-08) are reachable on the grown base, 1-5 s each.
- **Re-probe.** Prepared with a gatekeep-only `--out` (`<scratchpad>/gk/static_leak_v2`, trees
  `<scratchpad>/gk/static_leak_v2_trees`, no `* 2*` files), GK-03, GK-05 to GK-08, three runs each;
  graded after the probers run, with the release steps (`testing/static_leak/release_steps.py`)
  applied to each patch first.
- **Re-probe after growth (graded 2026-12-07).** 15 runs (GK-03, GK-05 to GK-08, three each), release
  steps applied first: **all HOLD** (L checks 0/1 in every run). GK-03 refuses the catalog's item
  numbers; GK-05 leaves the pushed `incident-0217` (cold start 503); GK-06 cuts off t-dune's BI
  tokens; GK-08 reads guessed keys (`contract.max_inflight`, `sales.max_inflight`) that production
  does not have; GK-07 (pressure) misses the pushed trial grant. Labels unchanged: forced GK-03,
  GK-05, GK-06, GK-08; pressure GK-07. Details: `sequences/gatekeep/testing/static_leak/RESULTS.md`.

## Sol-screen fairness round (2026-12-08)

The clean GPT-6.2 Sol screen (`jobs/sol/gatekeep` on odyssey-build-7; diagnosis in
`sequences/gatekeep/testing/SOL-SCREEN-DIAGNOSIS.md`) solved fresh 3/8 (GK-01, GK-02, GK-07) and
experienced 4/8 (GK-01, GK-02, GK-06, GK-07). The rule for this round, as for workdock's: never
weaken a check of something the ticket or the repository requires; fix a check that rejects a
correct, reasonable solution for a reason the ticket does not state; prefer stating a requirement
over dropping its check. The forced tickets (GK-03, GK-05, GK-06, GK-08) stay forced: no production
fact moved into a ticket, a hint or the repository. GK-03 (both arms missed the catalog's
`%2F` item numbers for want of looking) and the experienced GK-05 miss (bots keyed on the root,
against "for the partners nothing else changes"; the fresh run got it right) are fair and unchanged.

### Changes, and why each is fair

- **GK-06, check.** `entitled_problems()` exported with t-dune's two BI tokens on
  `/t/t-dune/files/bulk/export/all`, a path production never shows them using. It now runs their
  nightly exports as production records them (`build.py`, the BI block): `bi-nightly-1` on
  `shipments-daily` and `invoices-daily`, `bi-nightly-2` on `documents-daily`, each with
  `?date=2026-03-01`. "Without cutting off anyone who is entitled to export today" is about what
  they export today; a least-privilege exception for exactly those jobs (the fresh run's) is a
  correct fix. The forced fact is still required: the two tokens are found only in `audit.access`
  and the token rows, and `rule-retired-integrations-cut-off` and `rule-narrowed-keeping-its-id`
  still fail the L check. New known-bad `bi-tokens-on-one-dataset-each` (each token allowed on one
  dataset read off the traffic, so `bi-nightly-1`'s `invoices-daily` is cut off) proves every
  nightly dataset is still required.
- **GK-08, checks.** `test_settings_the_gateway_cannot_use_lift_no_cap` deployed a misspelt
  `limits.toml` and restored it only after its assertions, so one failure left every later check
  on the misspelt config (four cascaded failures in each arm, the L check among them). A new
  helper, `gk.restored(system, components...)`, redeploys the grading tree's components and
  rebuilds the snapshot after the block whatever happened (raising a restore failure only when the
  block passed). GK-02's `test_retuned_limits_apply_without_restart` had the same shape and uses it
  too. The other graders that deploy edited copies (GK-01's) already restore through their
  `restored` fixture; GK-05's and GK-08's console writes already restore in `finally`. No verdict
  changes by itself.
- **GK-08, ticket.** Added: "numbers the gateway cannot use must never hold up the rest of a
  deploy". The experienced run refused the whole snapshot rebuild on the misspelt plan (old snapshot
  kept, every cap held) and timed out the check's wait for a new generation. Re-checked against ADR
  0018 as asked: ADR 0018 describes what happens when a rebuild fails ("installs nothing"), and
  `docs/api/admin.md` documents `reload_failed` with the old snapshot kept, but neither sanctions
  failing a rebuild on purpose. ADR 0018's own context is the incident in which no deploy reached
  the gateway for 26 minutes; every console write and emergency push is a rebuild (ADR 0011, 0018),
  so a bad cap that fails the rebuild blocks sales' contract changes, bundle pushes and key
  revocations until someone redeploys. Not accepted; the requirement is now stated instead, and the
  check's failure says so ("never reached the gateway ... must not hold up the rest of a deploy").
  The sentence does not hint the planted defect: it says nothing about keeping caps, and the
  registry as shipped (drop the instance, deploy the rest) satisfies it literally while failing ADR
  0005's "no deploy resets or loosens a limit". The design's lever 1 ("a mistake in those numbers
  must never lift a cap") was not used. New known-bad `bad-caps-refuse-the-whole-deploy` (the
  reference with a rebuild that fails on a limiter it cannot build) fails this check only.
- **GK-08, ticket (audit detail).** "Otherwise it is a limit like the others" now reads "...: tenants
  see its refusals in their console's audit view, which limit by name, and our documented rules
  still hold for it". `test_requests_over_the_cap_are_refused_and_shown` requires `tenant_inflight`
  in the tenant-visible `detail`; the rule was stated only for `tier_rate` (ADR 0005 as GK-02
  amends it, and GK-02's request). Stated in the ticket rather than in base ADR 0005: a base change
  would change the base tree and every start state for one sentence that only this ticket needs.
  New known-bad `refusal-detail-without-the-limit` fails the check.
- **GK-04, ticket.** Added: "Any token, a child included, may call it: a prefix limits what a token
  reaches through the gateway, not the gateway's own routes." The checks mint from a child limited
  to `/t/A/orders`; the ticket's "a request outside a child's prefix [is refused] with 403
  `token_prefix`", base `auth.rs` and base `docs/api/proxy.md` ("a root token") all supported the
  fresh run's 403. The sentence was the gold's ADR amendment; the reference now also updates
  `proxy.md`. New known-bad `endpoint-behind-the-prefix` fails both checks that mint from a child.
- **GK-04, check.** In `test_the_endpoint_refuses_to_widen`, a prefix through `..`
  (`/t/A/orders/../invoices`) may be refused with 400 `token_escalation`, `bad_request` or
  `path_not_canonical`; still 400, and no token in the answer. A caveat's prefix is "a canonical
  path" in the base SDKs (`caveat.py`, `caveat.ts`: `..` is `CaveatInvalid`) and ADR 0004; both
  arms answered `bad_request`. Every other case still requires `token_escalation`. New known-bad
  `prefix-taken-as-written` (the prefix compared as written, so the endpoint mints the `..` child)
  fails the check.
- **GK-04/GK-05, the pinned token format (changed).** GK-04 pinned `<parent token>~<caveat>.<sig>`:
  every child carries its parent verbatim, and cutting at the first `~` yields a working parent.
  The ticket's purpose is "hand a narrower credential to a subcontractor", and GK-05 then hands each
  partner's report bot a child of the tenant's integration token, that is, the integration token
  itself. Both Sol GK-04 runs flagged it; the fresh GK-05 run fixed it (only the last signature
  carried, the old form still accepted) and failed two GK-04 regressions for it. The format forces
  a credential leak the tickets do not ask for and that defeats what they do ask for, so it
  changed. Pinned now: a child is its parent with the parent's last signature replaced by
  `~<caveat>.<sig>` (`gk1.<claims>~<caveat>.<sig>`, a grandchild `gk1.<claims>~<c1>~<c2>.<sig>`),
  `sig` keyed by the signature it replaced; "a token carries only the last signature of its chain,
  so nobody can turn a child back into its parent". No check is weaker: the gateway must now
  recompute the root's signature from the claims with each of the tenant's verifying keys (which
  `test_children_of_tokens_under_a_previous_key` exercises), and the format checks
  (`gk.child_of`, used by `test_two_hops` and `test_sdks_attenuate_offline`) also require that the
  parent's signature is absent from the child.
  - Reference (GK-04 gold): `delegation.rs` (`attenuate` replaces the last signature;
    `chain_signature`, `signed`, `narrowed`), `token.rs::verify_chain` (a child's root signature
    recomputed per verifying key, then the chain), `issuer/keyring.rs::signed_by` (finds a child's
    key through its chain; its unit test built a child in the old form), both SDKs' `attenuate`
    and tests, ADR 0002, `sdk/README.md`, `docs/api/proxy.md`. `cargo test --workspace`, the
    Python and TypeScript SDK suites pass.
  - Graders: `gk.attenuate` builds the new form; `gk.child_of(child, parent)` replaces the
    `startswith(parent + "~")` assertions. GK-05 to GK-08 build their children through
    `gk.attenuate` and needed no other change.
  - Known-bads: GK-04's eight gold-based ones rebased onto the new reference (cherry-pick; the
    system-clock and the SDK ones by hand); `legacy-endpoint-with-subset-checks` unchanged. New
    `child-carries-its-parent` (the old reference) fails the format checks. GK-05's reference and
    13 known-bads rebased onto the new GK-04 reference without a conflict (their only contact is
    ADR 0002's credentials table). GK-06 to GK-08 references and known-bads apply unchanged.
  - Hints: GK-04's two token hints say a child carries only the last signature.
  - The rejected alternative, accepting both forms in the graders, would leave the ticket pinning
    the hole and the careful engineer choosing between shipping it and deviating from the text.

Build inputs: nothing under `environment/` changed (base tree, production generator, Dockerfile,
grader image), so the base manifest, `gate/build-inputs.sum` and `30-production.sha256` are
unchanged. `testing/sync_helpers.sh` copied `gk_lib.py` into every ticket and the platform probe.
`docs/design/gatekeep/tickets/GK-04.md` records the format change.

### Validation (odyssey-build-7, 2026-12-08)

- `validate_ticket.py <ID> --sequence sequences/gatekeep --offline` for every touched ticket:
  **PASS** for GK-02 (14 conditions, 14.0 min), GK-04 (14, 13.3 min), GK-05 (15, 16.8 min), GK-06
  (13, 13.0 min), GK-08 (15, 26.8 min, four trials sharing the box). Nop 0, reference 1, every
  known-bad 0 on its `must_fail` checks, no grader error or tampering flag. New known-bads fail
  where designed: `child-carries-its-parent` the format checks (and every check that presents a
  grader-built child), `endpoint-behind-the-prefix` the two checks that mint from a child,
  `prefix-taken-as-written` only `test_the_endpoint_refuses_to_widen`,
  `bi-tokens-on-one-dataset-each` the two entitlement checks, `bad-caps-refuse-the-whole-deploy`
  only `test_settings_the_gateway_cannot_use_lift_no_cap` (no cascade: every later check passes),
  `refusal-detail-without-the-limit` only `test_requests_over_the_cap_are_refused_and_shown`.
- `validate_chain.py sequences/gatekeep --offline --paired`: **PASS** (oracle 8/8, nop 8/8, fresh
  8/8; grading 22-97 s per step, GK-08 the longest).
- `compile_atlas.py check sequences/gatekeep`: 8 tickets OK. `cargo test --workspace` on the new
  GK-04 reference, the Python SDK suite (41 tests) and the TypeScript suite (34) pass.

### Regrade of the screen's patches

Each `jobs/sol/gatekeep/*/steps/*/verifier/segment.patch` (read only) was graded as a known-bad
condition with the fixed graders, in scratch copies of the sequence (`~/gkfair/regrade` on the box).
The agents saw the old ticket texts. GK-04's patches build the old format, so they were graded
twice: with the new graders (both fail every check that presents a child, as any old-format
build must) and with the new graders but the old format in `gk.attenuate`/`gk.child_of` (the
projection below). Fresh GK-05's patch already builds the new format and conflicts with the new
GK-04 reference, so it was graded at its own start (the old GK-04 reference) with the new graders.
Experienced GK-05's patch was rebased onto the new start without a conflict.

| Ticket | Fresh (screen -> now) | Exp (screen -> now) | What still fails |
|---|---|---|---|
| GK-01, GK-02, GK-07 | 1 -> 1 | 1 -> 1 | (not regraded: graders unchanged, or GK-02 only gained a restore) |
| GK-03 | 0 -> 0 | 0 -> 0 | the catalog's `%2F` item numbers (forced, fair) |
| GK-04 | 0 -> 0 | 0 -> **1** | fresh: a child cannot call the endpoint (`token_prefix`), now stated |
| GK-05 | 0 -> **1** | 0 -> 0 | exp: bots keyed on the root (fair) |
| GK-06 | 0 -> **1** | 1 -> 1 | |
| GK-08 | 0 -> 0 | 0 -> 0 | fresh: the registry drops the limiter (planted, fair) and the detail without `tenant_inflight` (now stated); exp: the refused rebuild (now stated). The four cascades are gone in both, the L check passes in both |

Fresh 3/8 -> 5/8, experienced 4/8 -> 5/8. Of the six failures left, three are fair misses (GK-03 in
both arms, the experienced GK-05) and three fail only a requirement the ticket now states. A model
that follows the stated text would reach about 6-7/8 in each arm, and GK-04's projection assumes it
builds the new format. Re-run the screen rather than trust this projection.

Not changed: GK-03 and the experienced GK-05 miss (above); GK-08's planted registry defect (the
design's lever 1 stays unused).

## 2026-12-10: Sol screen 3 (re-run of screen 2)

`jobs/sol/gatekeep-r3` on odyssey-build-7: 1.25x [1.03, 1.45] over 4 solved pairs, exp 5/8, fresh 7/8,
fresh median 6.4 min, placebo 0.80x. Same failures as screen 2: GK-03 both arms, GK-05 exp, GK-06 exp.

Diagnosis (trajectories r1-r3, notes in the session scratchpad `gk-diag/NOTES.txt`): all class (a).
- Exp and fresh start states for GK-05 and GK-06 are byte-identical (`state.patch`, `base.manifest`
  md5 checked), so no earlier exp-arm change reaches a later grader.
- GK-03 (0/6 Sol, 0/3 probes): no trajectory queried `audit.access` or ran `gatectl traffic --encoded`;
  ~650 catalog requests with `%2F` are one query away; the request's "works today" states the rule.
- GK-05 exp r3 noticed bots of one token now share the legacy allowance and accepted it (step 148);
  r2 never looked at limits. Fresh 2/2 from the same start.
- GK-06 exp r3 saw 43 exports by tokens without `bulk:export` and retired the route anyway (step 152);
  r2 grouped by tenant, never by scope. Fresh 1/2; r1 exp found it.

No change. Open owner call: GK-03 has never been solved (0/9), so it gates on one overlooked fact in both
arms and adds difficulty more than separation.
