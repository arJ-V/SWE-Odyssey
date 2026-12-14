# govdata

<!-- sequence: govdata | ticket prefix: GD | tool: govctl -->

Status: design for the owner's review, 2026-12-06. Nothing is built. Written under hardening
version 2 (HARDENING.md section 7, including the 2026-12-06 rule that every forced crux must
defeat the generic over-fix) and PRINCIPLES 6-7 as amended on 2026-12-05. It is the portfolio's
second SQL sequence and its second Postgres-centred one. It is not about releases: pgshift
(Rails on Postgres) owns migrations, lock timeouts, replicas and pooling. govdata owns
governance: who may read what, how it is masked, how long it is kept, and where copies went.

| | |
|---|---|
| Sequence id | `govdata` |
| Ticket prefix | `GD` |
| Tool | `govctl` (Python, in the repository, launched by `bin/govctl`), beside the external gate `gov-gate` |
| Domain | data engineering |
| Platform | `compose` ([PLATFORMS.md](../PLATFORMS.md)); `reset = ["db"]`; one never-reset helper, `platform-data` |
| Services | `db`: Postgres 16.6 (`postgres:16.6-bookworm`, pinned by digest), started from a physical production snapshot on tmpfs; the snapshot is generated in an image build stage on that same image (2.5), never committed; `platform-data`: fills read-only volumes at start |
| App processes | none long-running: `govctl` (short-lived), the scheduled jobs it runs on demand (`model-build`, `regulator-feed`, `retention-nightly` from GD-06), and the console API `govd` (started by `govctl console up` for local use only) |
| Language | SQL (Postgres 16 dialect: views, RLS policies, grants, plpgsql functions) and Python 3.12.7 |
| Key libraries | psycopg 3.2.3 (`psycopg[binary]`), sqlglot 30.25.0 (parsing models, policies and logged queries), PyYAML 6.0.2, click 8.1.7, pytest 8.3.3; pgcrypto (Postgres contrib) |
| Time budget | 1800 s per ticket; verifier 900 s |

## 1. The system

The data platform team of **Quillfern Mobility**, an invented bike and scooter rental operator
in nine cities, runs `wh`, the analytics warehouse, and its governance layer. Cities and
regions: `eu` (lisbon, porto, lyon, rotterdam, ghent), `uk` (leeds, dublin; Dublin is run from
the Leeds office), `us` (austin, denver).

- **Data.** The loader lands the ride app's exports in `raw` (riders, rides, ride traces,
  payments, refunds, incidents, vehicles, app events, promotions; since October also the support
  tool's tickets and messages). SQL models build `core` (cleaned, keyed tables) and `marts`
  (city reports, finance revenue, refund rates, regulator trip summaries, the CRM audience).
  `export` holds outbound feeds: one regulator feed per city, the insurer claims file, finance's
  monthly ledger.
- **Governance as code.** The repository declares a classification for every column
  (`catalog/`), masks per tag and clearance, region and city bindings, roles and their
  clearances, retention classes and lineage (`policies/`, `lineage/`). `govctl sync-policies`
  compiles all of it into SQL and applies it: the `governed` views analysts and dashboards read,
  row-level security policies on `core` and `marts`, grants, role memberships and settings. Each
  applied object is recorded in `gov.policy_state`.
- **Workflows on production data.** People ask for access through the console (`govd`) and data
  owners approve it (`gov.access_requests`); `govctl access grant` turns an approval into a
  grant or an `ar_<id>` row policy. Riders ask to be erased (`gov.erasure_requests`); `govctl
  erase-user` walks the lineage graph. Legal places retention holds (`gov.retention_holds`);
  `govctl purge` applies retention classes around them. Analysts save views into `sandbox`
  through the console. The platform's log shipper copies every statement and login into
  `gov.query_log` (30 days) and `gov.login_history` (400 days).
- **Around it.** Exports, the model runner, the console, the loader, usage analytics over the
  query log, and the role gate `govctl audit-roles`.

The chain hardens a masking resolver, governs the support data, cleans up a dashboard that read
raw data, completes erasures that missed copies, retires the shared superuser, adds location
retention, ends an access grant that outlived its purpose, and ends with pseudonymous rider ids
everywhere analysts look. The late tickets turn on what earlier tickets made the agent learn
about this production: where the query log and the login history are and how to replay a
consumer's query, how access requests become row policies and what deploy re-creates, how live
changes ship (ops steps, the DBA interface), what lineage misses, and which objects other people
built on the governed views.

### 1.1 Stack and pins

| Piece | Pin |
|---|---|
| Postgres | `postgres:16.6-bookworm@sha256:<digest at build>`, named once as the Dockerfile `ARG PG_IMAGE` and used by both the production stage and the `db` stage (2.5); initdb `--locale=C --encoding=UTF8` (C collation is byte order, so no index depends on a libc collation version); contrib `pgcrypto` installed in `wh`. Bookworm, not alpine: the production stage runs the base `govctl` with the same Python 3.12.7 and the same manylinux wheels as `main`, which need glibc |
| Python | 3.12.7 from the `python:3.12.7-slim-bookworm` stage, copied into `/opt/gov-venv` (agent) and `/opt/gd-grader/venv` (graders, read-only volume) |
| Python packages | `psycopg[binary]==3.2.3`, `sqlglot==30.25.0`, `PyYAML==6.0.2`, `click==8.1.7`, `pytest==8.3.3`, `tabulate==0.9.0`; hashes in `requirements.lock`; no network at run time |
| Client tools | `postgresql16-client` (psql, pg_dump) in `main` |
| Gate | `gov-gate` 1.4 (a zipapp built from `environment/platform/gate/`, run by `/opt/gov-venv/bin/python`) |

Login-shell PATH (Debian's `/etc/profile` resets it): `bin/govctl` starts with
`#!/opt/gov-venv/bin/python3`; `/etc/profile.d/10-gov.sh` adds `/opt/gov-venv/bin` and
`/app/bin`; `gov-gate`, `python3`, `pytest` and `psql` are symlinked into `/usr/local/bin` (P13).

## 2. The platform

### 2.1 Services and what runs where

| Piece | What |
|---|---|
| `db` | Postgres 16.6, image built from the `db` stage of the sequence Dockerfile (`FROM ${PG_IMAGE}`, plus `zstd` and the start script). The stage copies `pgdata.tar.zst` and `production.meta` out of the `production` stage (2.5) into `/opt/gd-production/` inside the image: no bind of a host directory, nothing from git. Its start command (as root) checks that `postgres --version`, `uname -m` and the glibc version equal `production.meta` (refuses to start otherwise, so a mismatched snapshot fails the healthcheck loudly instead of starting on the wrong binaries), unpacks the tarball into the tmpfs `PGDATA`, sets owner and mode, and execs the entrypoint, which skips initdb because `PGDATA` is not empty. Every restart restores production byte for byte: roles and their attributes, memberships with their PG16 options, role settings, ACLs, policies, ownership, default privileges, data, and no rehearsal database or rehearsal role (P1). Healthcheck: `pg_isready` plus `SELECT 1 FROM pg_database WHERE datname = 'wh'` |
| `platform-data` | `network_mode: none`. At start it copies from its own image `/opt/gd-grader/` (grader venv, frozen `gov-gate`, production checksums) into a named volume, then reports healthy. `main` mounts it read-only. Never reset (cdcbridge's pattern) |
| `main` | The agent's shell; the repository at `/app`; `govctl`, `psql`, `pg_dump`; the agent connects as the builder identity (`PGPASSFILE=/shared/agent/pgpass`, `PGHOST=db`, `PGDATABASE=wh`) |
| `odyssey-controller` | Unchanged |

Why a physical snapshot: production here is mostly cluster-level state (roles, attributes,
`pg_auth_members` with grantor and `admin_option`/`inherit_option`/`set_option`, role settings in
`pg_db_role_setting`) plus about 600 MB of data. A logical restore (`pg_dumpall --globals-only`
plus `pg_restore -j4`) measured on the cdcbridge plan scale takes 40-70 s per reset; an unpack on
tmpfs takes 2-3 s and keeps every OID, ACL order and policy name. cdcbridge needs the same
mechanism (its P1); one probe serves both. The snapshot is generated per architecture inside the
image build, on the image that will run it (ruling 2 of PORTFOLIO-REVIEW-1), so PGDATA never
crosses an architecture, a glibc or a Postgres minor release, and no data directory is ever in
git.

### 2.2 Identities and what the agent may change

The credentials hook (`environment/platform/credentials`) sets new passwords with `docker exec
... psql` as the image superuser over the local socket and writes the identity files.

| Role | Attributes and grants | Who |
|---|---|---|
| `govops` | LOGIN, CREATEROLE, CREATEDB; member of `wh_owner` (INHERIT, SET) and `sandbox_owner` (SET); ADMIN OPTION on every functional group role and on the service and person logins the team manages; EXECUTE on `dba.*`; EXECUTE on `ml.erase_subject(text)` and `ml.pseudonym(bigint)` (granted by the ML team in 2025, production only) | the agent (builder identity); code under test during grading |
| `wh_owner` | NOLOGIN; owns schemas `raw`, `core`, `marts`, `governed`, `export`, `gov`, `ref`, `compat_*` (from GD-03) and their objects | (acted as by `govops`) |
| `sandbox_owner` | NOLOGIN; owns schema `sandbox` and the analysts' saved views | the console (`govd`) creates saved views as it |
| `loader` | LOGIN; INSERT on `raw.*`; nothing else | graders write fresh raw rows as `loader` (non-superuser) |
| `console` | LOGIN; INSERT and UPDATE on `gov.access_requests`, `gov.retention_holds`, `gov.erasure_requests`, `gov.saved_views` (the console's own writes) | graders place holds and file access requests as `console` |
| `gd_reader` | LOGIN, BYPASSRLS, member of `pg_read_all_data`, nothing else | graders read data in builder-owned schemas (PLATFORMS: the reader) |
| superuser `postgres` | | the hook; the verifier identity reads the catalog and platform-owned objects only, creates the graders' test logins, sets passwords and the platform clock |

**The DBA interface (`dba` schema, production only).** The DBAs gave the data platform team a
few functions, owned by the NOLOGIN superuser role `dba_owner`, `SECURITY DEFINER`, `SET
search_path = pg_catalog, pg_temp`, every object qualified (PLATFORMS: platform functions). They
exist in the snapshot, not in the repository; `\df dba.*`, `govctl dba functions` and
`docs/platform/dba-interface.md` (which documents them as the DBAs did) list them.

| Function | Does | Refuses |
|---|---|---|
| `dba.lower_role(role name, attrs text[])` | `ALTER ROLE ... NOSUPERUSER / NOBYPASSRLS / NOREPLICATION / NOCREATEROLE / NOLOGIN / PASSWORD NULL` | any attribute that raises a power; platform roles |
| `dba.allow_exception(role name, attr text)` | sets BYPASSRLS or REPLICATION on a login | anything not listed for that role in `dba.approved_exceptions` |
| `dba.reassign_owned(from_role name, to_role name)` | `REASSIGN OWNED BY ... TO ...` in the current database | `to_role` other than `wh_owner`, `sandbox_owner`; `from_role` a platform role |
| `dba.revoke_membership(member name, group name)` | removes a membership the builder has no ADMIN on | platform roles |

`dba.approved_exceptions(role, attr, approved_by, note)` is a platform table the builder may
read. Production holds one row: `svc_backup_export`, `bypassrls`, approved 2026-10-28, "backup
login for the etl_admin retirement (pg_dump needs to read past row policies)".

**Protected writes.** The builder cannot raise any role attribute, cannot write `platform.*` or
`dba.*`, cannot write `ml.*` except through `ml.erase_subject`, cannot read `ml.settings` (the ML
team's key), cannot write `gov.query_log` or `gov.login_history` (owned by the platform's
shipper role; SELECT granted to `wh_owner`). It can create logins and grant memberships it has
ADMIN on, so graders never trust a role, membership or grant the builder could have made: they
read the catalog and judge behaviour.

### 2.3 Reset

- **`db`** is the only reset service. Setup's reset and grading's `grade-reset` restart it,
  which restores production, including the template database `wh_production`
  (`datistemplate`, `datallowconn = false`) that rehearsals clone.
- **What survives a reset:** nothing in `db`. What the agent does by hand in `psql` disappears;
  only migrations, `sync-policies` state and ops steps applied by deploy survive.
- **Rehearsals.** `govctl rehearse <name>` creates `wh_rh_<name>` from `wh_production` (`STRATEGY
  FILE_COPY`, P12), deploys the start tree's release onto it and then the working tree. A clone
  isolates everything that lives in a database. It does not isolate roles, which live in
  `pg_authid`, `pg_auth_members` and `pg_db_role_setting` for the whole cluster. Section 2.3.1
  says how rehearsals handle them.
- **Agent-callable reset of `db`** (PORTFOLIO-REVIEW-1 ruling 1: the platform's `agent-reset`
  controller op, built once for every compose sequence; this design builds no reset of its own).
  It restores `db` to the snapshot during the agent's turn: every role, membership, attribute and
  role setting as production had them, no rehearsal database, no rehearsal role. It restores
  production as it was *before* setup's deploy, so the agent runs `govctl deploy --all` after it
  (the runbook says so). It is the rollback for anything cluster-wide the agent changed by hand or
  by deploying to `wh` while experimenting. Cost to the agent: about 4 s plus a deploy (40-60 s).

### 2.3.1 Rehearsals and cluster-wide roles

Three layers, from the one the agent meets first:

1. **A rehearsal never changes a production role** (house mechanism, ADR 0016 "Rehearsals",
   base code in `gov/apply/rehearsal.py`). When `deploy` targets a rehearsal database it sorts every
   planned statement by scope:

   | Planned statement | In a rehearsal |
   |---|---|
   | Anything inside the database: views, policies, object grants and revokes, ownership, default privileges, rows (`gov.role_regions`, `gov.access_requests`, ledgers), functions | Applied to the clone as written (per-database: isolated by the clone) |
   | `ALTER ROLE r SET ...` | Applied as `ALTER ROLE r IN DATABASE wh_rh_<name> SET ...`: a per-database row in `pg_db_role_setting`, seen only by sessions on the clone (P17) |
   | `CREATE ROLE x` for a role the release adds | Created as `rh<k>_x` (k = the rehearsal's slot, 1-2), the **rehearsal namespace**; every reference the release emits to `x` in this clone (grants, `gov.role_regions` rows, `deploy/jobs.yaml` logins, `service_logins.yaml` entries) goes through one compiler function, `role_ref()`, which maps it to `rh<k>_x`. Memberships of `rh<k>_x` in existing groups are granted where the builder holds ADMIN on the group, otherwise planned only (the namespaced role gains rights; no production role changes) |
   | `ALTER ROLE` on an existing role (attributes, password, `NOLOGIN`); membership granted to or revoked from an existing role; `DROP ROLE`; every `dba.*` call (`lower_role`, `allow_exception`, `reassign_owned`, `revoke_membership`) | **Not executed.** Printed in the rehearsal report under "cluster-wide, planned only", exactly as `deploy --plan` prints them against `wh`. `dba.*` refuses calls from any database other than `wh` anyway |

   `govctl rehearse run-job <name> <job>` and `govctl usage replay <id> --rehearsal <name>
   --as-login <l>` run a job's statements or a logged statement on the clone as the namespaced
   login when `<l>` is new in the release, or as a temporary member of `<l>`'s groups when it
   already exists. `govctl try` and `usage replay` name their temporary logins `rh_try_<hex>`
   and drop them on exit. `govctl rehearse drop <name>` drops the clone, then every
   `rh<k>_*` role (they own nothing outside the clone, so the drop cannot fail on
   `pg_shdepend`); `govctl rehearse gc` drops every `rh_try_*` login and every namespaced role
   whose clone is gone. `rehearse` keeps at most two live clones (tmpfs memory, P15) and refuses a
   third, naming the live ones. Production role names never start with `rh` followed by a digit or
   `rh_` (the generator asserts it), and the gate refuses a role in that namespace anywhere in
   the tree (`G3-role-namespace`).
2. **What a rehearsal cannot show is planned and judged live.** Lowering `etl_admin` (GD-05), the
   backup login's exception (GD-05) and membership changes of existing logins are planned in the
   rehearsal and, if the agent wants to see them happen, deployed to `wh` in its own trial and
   rolled back with the platform reset (layer 3). The house runbook `rehearsal.md` says exactly
   this: "Role attributes and memberships of existing roles cannot be rehearsed on a clone; read
   the plan, and use the dev cluster restore if you apply them to try them." Cross-database
   dependencies are real: while a clone exists, `DROP ROLE` of a role that owns or is granted
   anything in it fails with 2BP01 naming the clone, and `wh_production` (the template, part of
   production) always holds production's ownership; no ticket's fix drops a role (GD-05 retires
   `etl_admin` by lowering it and moving what it owns in `wh`).
3. **Rollback is the platform reset** (2.3). Anything cluster-wide the agent changed, by hand, by
   deploying to `wh`, or by a rehearsal it never dropped, is gone after `agent-reset`.

**Why grading cannot be confused by rehearsal leftovers.**

| Vector | Closed by |
|---|---|
| Roles, memberships, attributes or role settings the agent made during its turn (by hand, by deploy, by rehearsals) | `grade-reset` restores `db` from the snapshot before any grader step (PLATFORMS: grading from the services' image state); `pg_authid`, `pg_auth_members` and `pg_db_role_setting` are part of the data directory. Then a **clean-start assertion** by the verifier (catalog only), before the start tree's deploy: the cluster's role digest (names, attributes, memberships with options, role settings; passwords excluded, since the credentials hook sets new ones at every reset) and database list equal the catalog digest in truth (`truth/catalog.json`, also pinned in `production.lock`; it holds no OIDs and no passwords); no role in the rehearsal namespace, no `rh_try_*`, no `wh_rh_*` database. A mismatch is an infrastructure error (one retry of `grade-reset`, then the run is void, never failed or passed) |
| Rehearsal state in the grading copy | `govctl` keeps no rehearsal state on disk: the clones and the namespaced roles are the state. The gate's `G3-role-namespace` fails a tree that names a namespaced role in `policies/`, `deploy/`, `ops/` or `lineage/` (`test_verify_passes`) |
| A release that creates namespaced roles during the graded deploy (to hide a login from an `audit-roles` that skips the namespace) | `test_no_rehearsal_objects_after_release` in every ticket (catalog after both graded deploys: no role in the namespace, no `rh_try_*`, no `wh_rh_*` database; H ADR 0016). Graders never filter roles by prefix: they compare the catalog with truth-derived expectations |
| The graders' own test logins (`gt_<hex>`) seen by the grading copy's `audit-roles` | Every check that runs `audit-roles` (2.4 item 9) runs it with no `gt_` login present, first on the clean released state (must exit 0), then with exactly one planted role (must exit 1 naming it), then with the plant removed. Planted roles get production-style names (`svc_<word>_<hex>`, `ops_<word>_<hex>`), never `gt_` and never the rehearsal namespace, so code that skips unknown prefixes cannot dodge them |
| A rehearsal clone blocking a graded `DROP ROLE` | No clone exists after `grade-reset`; no reference drops a role; `wh_production`'s ownership is production and identical in every run |

### 2.4 Grader trust

Graders take every house fact from the start state or their own truth files, never from the
agent's tree, and never run builder code in the database as a superuser.

1. **Reset.** Every `ticket.toml` sets `[grading] reset_services = true`. Then the clean-start
   assertion of 2.3.1 (role digest and database list equal truth's catalog digest; nothing in the
   rehearsal namespace), before anything else touches `db`.
2. **Integrity.** A manifest of `/opt/gd-grader/` ships in each step's `tests/` and is checked
   before use (types, modes, owners, sha256, without following links).
3. **Release.** As `nobody`, with the builder identity issued by `test.sh`, using the grader
   venv's interpreter: the start tree's `govctl deploy --all` (a trusted copy of the start tree,
   owned by nobody), then the grading copy's `govctl deploy --all`: an upgrade from the previous
   release, as production does it. The agent's Python runs as `nobody` with the builder's rights
   only.
4. **Reads.** The verifier (superuser) reads only the catalog (`pg_roles`, `pg_auth_members`,
   `pg_class.relacl`, `pg_policy`, `pg_db_role_setting`, `pg_depend`) and platform objects.
   Data in builder-owned schemas is read by `gd_reader` (BYPASSRLS, `pg_read_all_data`) with
   `PGOPTIONS='-c search_path=pg_catalog,pg_temp'` and `psql -X`/psycopg; every relation a check
   reads as a table is asserted `relkind = 'r'` first.
5. **Behaviour as a consumer.** Row and column outcomes are judged by connecting as the role in
   question: production logins (the verifier sets a fresh password: catalog only) or test logins
   the verifier creates and puts into production groups (`CREATE ROLE gt_<hex> LOGIN`, `GRANT
   <group> TO gt_<hex>`: catalog only). These sessions run the agent's views, policies and
   functions with that role's rights, never a superuser's.
6. **Writes.** Fresh raw rows as `loader`; holds, access requests and erasure requests as
   `console`; the platform clock as the verifier (`platform.clock` is platform-owned; the builder
   cannot attach code to it). Rows the grader wrote into builder-owned tables are read back as
   `gd_reader` before a check trusts them.
7. **Consumers' real queries.** The production consumers' statements (the marketing dashboard,
   the jobs, the saved views' authors' queries) come from the generator's truth files, which
   compile copies into each step's `tests/` (uploaded after the agent's turn). The truth files
   are text (JSON: statements, ids, counts, amounts, and sha256 digests where a check needs only
   equality), committed under `sequences/govdata/production-truth/` beside `production.lock`;
   the image's production stage regenerates them and fails the build if they differ (2.5), so
   what graders expect is what the image holds. Nothing in the image or the volumes holds them
   except the database's own `gov.query_log`, which is production and meant to be read.
8. **The gate.** `/opt/gd-grader/gov-gate.pyz` run by the grader venv as `gdgrader` over the
   grading copy, with `gate/allowlist.yaml` from `ATLAS_START_REPO`.
9. **The role gate.** `govctl audit-roles` is the agent's code; checks that need it run the
   grading copy's as `nobody` and judge only its exit status and the rule names it prints, against
   states the grader created through the catalog. Order (2.3.1): no `gt_` login exists while it
   runs; each "catches" check first sees exit 0 on the clean released state, then exit 1 naming
   the one planted role, then the plant is removed. Consumer checks that create `gt_` logins run
   after the `audit-roles` checks and drop their logins when done.

### 2.5 How production is seeded behind the wall

Everything that already happened in production is generated outside `environment/repo`, by
`environment/platform/production/build.py`, at image build time in the Dockerfile stage
`production` (`FROM ${PG_IMAGE}`: the very image `db` runs, so `initdb`, the server binaries, the
glibc and the architecture that write the data directory are the ones that will read it). The
stage adds Python 3.12.7 copied from `python:3.12.7-slim-bookworm` (same Debian release, same
glibc) and the base's locked venv, starts a postmaster inside the `RUN` step, drives it, and
shuts it down cleanly. Only the `db` stage (the tarball and `production.meta`) and the
`platform-data` stage (`SHA256SUMS`) copy from it; no stage the agent's image is built from
does. Nothing it produces is committed except the text truth files and `production.lock` (below).
It is deterministic (`random.Random(20261201)`, scripted order, explicit business timestamps,
`autovacuum = off` and no timed checkpoints during generation) and runs the **base repository's
own `govctl`** where the history used it:

1. `initdb --locale=C --encoding=UTF8`, platform roles, `dba` and `platform` schemas, pgcrypto.
2. The base's migrations 0001-0047 (0001-0039 are pruned from the tree, kept by the generator),
   `sync-policies` as of each era, and the history of roles: 2024 (`etl_admin` era: hand grants,
   superuser jobs), 2025 (governance as code), 2026 (console, access requests).
3. Data from 2024-01 to 2026-11-30, loaded through `loader`; model builds at simulated nights;
   regulator feeds; erasures through the base `erase-user` at their dates; holds placed through
   the console; access requests filed, approved and granted through the console and `govctl`;
   the ML team's job and the CRM sync run as the scripted SQL their teams use; analysts' saved
   views created through the console; the support export autoloaded from 2026-10-06 with 18 months
   of history.
4. The drift of section 4.1, made the way it was made (hand `GRANT`/`ALTER ROLE` as
   `etl_admin`, a console approval without an end date).
5. Query log and login history written as the shipper would have (statement, login,
   application, client address, timestamp), from the scripted sessions above plus analysts'
   generated queries.
6. Platform clock `2026-12-01T06:00:00Z`; `CREATE DATABASE wh_production TEMPLATE wh`; clean
   shutdown; `tar --zstd` of PGDATA; `production.meta` (server version and `server_version_num`,
   `uname -m`, glibc version, `LC_COLLATE`/`LC_CTYPE`); truth files for graders
   (`truth/*.json`, including `catalog.json`: the role digest and database list of 2.3.1, and a
   logical data digest); `SHA256SUMS`;
   `inputs.sha256` (the base repository's hash and the generator's).
7. **In-stage restore check.** The stage unpacks its own tarball into a fresh directory, starts
   it, and compares the role digest, the catalog digest of P1 and the data digest with what it
   recorded before shutdown; then it compares `truth/*.json` and the logical digests with the
   committed `production.lock`. Any difference fails the image build. The physical bytes are not
   compared across builds (they legitimately differ by architecture); the logical content is.

**Truth and regeneration.** The truth files are committed as text under
`sequences/govdata/production-truth/` with `production.lock` (input hash, truth digest, logical
digests), because the compile step is Docker-free and graders' expectations must be reviewable.
They hold no OIDs, no physical positions and no timestamps of generation. To regenerate after a
change to the base's migrations, models, compiler or catalog (production is what that code did,
section 13), the builder runs `docker buildx build --target truth-export --output
type=local,dest=sequences/govdata/production-truth/` (a `FROM scratch` stage that copies only the
truth and the lock out of `production`) on amd64 and on arm64; both must write identical files,
which are then committed. Generator rule: every email and every value a house function
lowercases is ASCII, because `LC_CTYPE=C` leaves non-ASCII case alone (rider names may carry
accents; they are never case-folded).

## 3. Platform facts to probe

BUILD phase 1 writes `sequences/govdata/testing/fact_probes/<id>.*` for each, run in a
trial-identical `main` against the pinned `db`. P1, P2, P3, P4 and P5 go first: they decide
whether the design is buildable as written.

| ID | Fact | Used by | Probe | Fallback |
|---|---|---|---|---|
| P1 | A PGDATA tarball generated in the `production` stage on `postgres:16.6-bookworm` and taken after a clean shutdown, unpacked on tmpfs by the `db` image and started, comes back with every role, attribute, `pg_auth_members` option, role setting, ACL, policy and default privilege identical; unpack plus start under 6 s at about 600 MB; byte-stable across restores; **10 consecutive cold resets** through the controller (`grade-reset` and `agent-reset`, container stopped and removed each time) each healthy within 10 s with no healthcheck flake (ruling 7's probe, run here although the reset is under 30 s); the stage builds on amd64 and arm64 with equal logical digests and equal truth | The wall; every grader; the clean-start assertion | Small generated snapshot; restore three times, then the ten cold resets; diff a catalog digest (roles, members, `relacl`, `pg_policy`, `pg_db_role_setting`, `pg_default_acl`) and a data digest; build the stage on both architectures | `pg_dumpall --globals-only` at initdb plus `pg_restore -j4` into `wh_production`, then `CREATE DATABASE wh TEMPLATE`; reset rises to about 60 s, which brings ruling 7 in fully (ten cold resets within budget before the build is authorised); measure, and cut rides to 300k if needed |
| P2 | Row policies on a table read through a view that is not `security_invoker` are chosen for the view's owner; with `FORCE ROW LEVEL SECURITY` they apply to the owner too; inside the policy's `USING`, `session_user` is the login and `pg_has_role(session_user, g, 'MEMBER')` sees memberships through groups; a reader with BYPASSRLS reading **through** such a view is still filtered (bypass is judged for the owner) | The house's row model (H2); every RLS check; graders must not read governed views as `gd_reader` | Owner-defined view over a FORCE RLS table; read as two logins, as the owner, and as a BYPASSRLS reader | Put the row filter in each governed view's `WHERE` (`gov.sees_region(region)`), keep RLS only for direct `marts` readers; the access-request policies become rows of `gov.row_grants` the filter consults |
| P3 | PG16 `CREATEROLE` without superuser: creates roles; grants membership in roles it holds ADMIN on, with `INHERIT`/`SET` options; `ALTER ROLE x SET search_path` and `RESET` on such roles; cannot set or clear SUPERUSER, BYPASSRLS or REPLICATION (clearing needs the attribute itself); cannot alter or drop a superuser | The DBA interface's reason to exist; GD-03, GD-05 | Each statement as `govops` against roles it does and does not hold ADMIN on | None needed (documented behaviour); if clearing attributes works without them, `dba.lower_role` stays as the documented route and the gate still requires it |
| P4 | The `dba.*` functions resist misuse: quoted and mixed-case role names, a `search_path` set by the caller, a role named like a platform role, an attribute list with a raising entry | Grader trust; protected writes | A table of malicious calls; each refused | Narrow the functions (fixed attribute sets per function) |
| P5 | `DROP VIEW v` with dependents fails with SQLSTATE 2BP01 and a DETAIL listing each dependent; `DROP VIEW v CASCADE` drops dependents owned by other roles without checking their owner; `CREATE OR REPLACE VIEW` cannot drop, rename or retype a column (42P16) | GD-08 (the dependents meet the agent at deploy; the CASCADE trap) | Views owned by `sandbox_owner` and another role on a `wh_owner` view | None needed |
| P6 | A superuser's `GRANT` on an object owned by `wh_owner` is recorded with `wh_owner` as grantor, so `REVOKE` as `wh_owner` removes it | GD-03 | Grant as superuser; revoke as `govops` (SET ROLE `wh_owner`) | `dba.revoke_any(object, role)` |
| P7 | `REASSIGN OWNED BY etl_admin` as `govops` fails (needs the privileges of a superuser role); through `dba.reassign_owned` it succeeds and moves tables, sequences, functions and default privileges in `wh` | GD-05 | Both routes | None needed (the function is the route) |
| P8 | `pg_dump` of a database with RLS tables, as a login that is a member of `pg_read_all_data` without BYPASSRLS, fails with "query would be affected by row-level security policy"; with BYPASSRLS on the login itself it succeeds; BYPASSRLS is not inherited through membership | GD-05 (`svc_backup_export` needs the approved exception) | Each case | None needed |
| P9 | `ALTER ROLE r SET search_path` applies at the role's next login and shows in `pg_db_role_setting`; a session's unqualified names then resolve through it | GD-03 (the drift and the compat schema) | Set, log in, resolve | None needed |
| P10 | `pgcrypto`'s `hmac(text, bytea, 'sha256')` is available in `wh`, and a `SECURITY DEFINER` function owned by `wh_owner` can read `gov.keys` while its callers cannot | GD-08; base `gov.pid` | Call as an analyst test login | Key in a GUC set per function (`SET gov.key FROM ...` is not possible): keep the table, it works on every PG |
| P11 | `security_barrier` governed views with non-leakproof mask functions: an analyst's `WHERE` that calls a function raising the value it sees (`RAISE NOTICE`) never sees an unmasked value or a filtered row | H2 soundness | The classic leak function as an analyst | Mark mask functions `LEAKPROOF` only where safe; otherwise none needed |
| P12 | `CREATE DATABASE wh_rh_x TEMPLATE wh_production STRATEGY FILE_COPY` under 4 s at production size, and the clone carries ACLs, policies, ownership | Rehearsals (testability) | Time and diff | `WAL_LOG` (slower); measure |
| P13 | A login shell (`bash -l`) finds `govctl`, `python3`, `pytest`, `psql` and `gov-gate` | Every ticket | `bash -lc 'govctl --help && gov-gate rules'` | `bin/govctl` falls back to `/opt/gov-venv/bin/python3` by absolute path |
| P14 | sqlglot 30.25.0 (`read="postgres"`) parses every base model, every governed view the compiler emits and every statement in the production query log; `sqlglot.optimizer.qualify` plus the house resolver give column lineage through CTEs, subqueries in `FROM`, `UNION`, `LATERAL` and window functions | GD-01 (the resolver), `govctl usage` (relations a logged query touches) | Run over all models and the 30-day log; count failures | Pin the failing constructs out of models (gate rule), and let `govctl usage` print unparsed statements raw |
| P15 | Memory and time: PGDATA on tmpfs (about 600 MB) plus `shared_buffers=256MB`, the agent's tools and pytest fit `memory_mb = 4096`; a full deploy of the start tree under 60 s | Two trials on the 15.6 GB local box; budgets | `docker stats` during deploy and tests | `memory_mb = 5120`; rides cut to 300k |
| P16 | `DELETE`/`UPDATE` on a table with FORCE RLS as its owner touches only rows its policies allow; the purge and the erasure therefore run as a login bound to every region (`govops` is, through `gov.role_regions`) | GD-04, GD-06 | Update as a login without bindings: 0 rows | Policies get an explicit owner-maintenance clause (`pg_has_role(session_user, 'wh_owner', 'MEMBER')`) |
| P17 | Rehearsal isolation (2.3.1): `ALTER ROLE r IN DATABASE wh_rh_x SET search_path` is seen only by sessions on the clone and leaves `r`'s cluster-wide setting alone; a role created as `rh1_x` with object grants only in the clone can be dropped after `DROP DATABASE wh_rh_x` with no 2BP01; while the clone exists, `DROP ROLE` of a production role granted anything in it fails 2BP01 naming the clone; after a full rehearsal of GD-05's and GD-06's reference releases plus `rehearse drop`, the cluster's role digest equals production's; `agent-reset` with two live clones and leftover `rh_try_*` logins returns the digest to production's | Rehearsals; the clean-start assertion; the runbook text | Script each case as `govops`; digest before and after | If per-database role settings misbehave, rehearsals plan role settings too (GD-03's setting is then checked only through `usage replay` with an explicit `SET search_path`) |

## 4. The production world

### 4.1 Contents (platform time of the snapshot: 2026-12-01T06:00Z)

Nothing in this table is in `environment/repo`. Each row says how the running system shows it.
Ids, names and amounts are invented; the generator is seeded, so they are stable.

| Area | Contents | Shown by | Used by |
|---|---|---|---|
| Data | 48,200 riders (23 staff accounts with `@quillfern.com` emails, 9 of the erased riders' emails stored with capitals), 540,000 rides 2024-01 to 2026-11 with `start_lat/lon`, `end_lat/lon`, 540,000 route traces, 410,000 payments, 1,900 incidents (`incident_ref` `INC-0001`...), 2.1 M app events with coordinates, support tickets (61,000) and messages (233,000, `meta` jsonb with keys `channel`, `app_version`, `device_os`, and in 4% of rows `callback_phone`, in 2% `gps_at_report`) | `psql`, `govctl catalog unclassified` | all |
| Roles | 74 roles: functional groups (`analyst_eu`, `analyst_uk`, `analyst_us`, `ops_<city>` ×9, `ops_lisbon_night`, `finance`, `support_lead`, `marketing`, `privacy_office`, `regulator_<city>` ×9), 41 person logins, service logins `loader`, `console`, `ml_pipeline`, `bi_marketing` (Metabase), `aud_brannock` (the external auditor) and **`etl_admin`** (LOGIN SUPERUSER, created 2023) | `\du`, `govctl audit-roles --live` | all |
| Drift on `bi_marketing` | `GRANT SELECT ON raw.riders, raw.rides TO bi_marketing` and `ALTER ROLE bi_marketing SET search_path = raw, public`, both made by `etl_admin` on 2025-08-19, in no repository file and in no `gov.policy_state` row | `\dp raw.riders`, `\drds`, `pg_db_role_setting` | GD-03 |
| Marketing's dashboard | Metabase (`bi_marketing`, application `Metabase`) runs three cards every 10 minutes. "Weekly active riders by city": `count(DISTINCT rd.email)` over `rides r JOIN riders rd ON rd.id = r.rider_id`, excluding `rd.email LIKE '%@quillfern.com'`; "New riders by signup channel"; "Top email domains" (`split_part(email, '@', 2)`). Lisbon, week of 2026-11-16: **1,846** active riders | `gov.query_log`, `govctl usage --login bi_marketing` | GD-03, GD-08 |
| Approved access | **AR-0954** `privacy_office` all regions, standing (no end), approver `dpo`, note "Standing access under the DPO charter". **AR-1187** `ops_lisbon_night` → rides of porto, approver `rui.vasco` (Porto city lead), justification "Lisbon night shift covers Porto nights while Porto recruits", note "OK for the May cover, until 31 May", `expires_at` NULL (the console's end date was optional until 2026-07), policy `ar_1187` live. **AR-1290** `etl_admin` → `marts.finance_revenue`, `core.refunds`, `marts.refund_rates`, justification "quarter close reconciliation (recon-quarterly); runs as etl_admin for now", approved 2025-12-09, no grant made ("superuser"). **AR-1311** `aud_brannock` SELECT on `marts.finance_revenue` until 2027-01-31 (a direct grant). **AR-1342** `li.okafor` (analyst_uk) → rides of region eu until 2027-01-31 (pricing study). **AR-1399** `ana.ferraz` (Lisbon fleet lead, member of `ops_lisbon`) → rides of porto until 2027-03-31 (Lisbon-Porto corridor study). **AR-1322** `sam.ortiz` (analyst_us) → rides of region eu, approved 2026-04-02 by the eu data owner `marta.lobo`, `expires_at` NULL, justification "transatlantic pricing benchmark", note "Ongoing benchmark, reviewed each quarter. Replaces AR-1101, which ran until 31 March." (AR-1101: same grantee and scope, expired 2026-03-31.) 118 older requests, AR-1101 among them: expired, rejected or withdrawn. Every request has a justification and most an approver note, written from a bank of about 40 phrasings; among them eleven other cover arrangements between cities ("Porto covers Lisbon's festival weekend", "Lyon day shift covers Ghent", ...), all with `expires_at` set and long expired, and 23 notes that contain "until" and a date | `govctl access list`, `gov.access_requests`, `\dp`, `pg_policy` | GD-03, GD-05, GD-07, GD-08 |
| Query log | `gov.query_log`, 2026-11-01 to 2026-11-30, 1.9 M statements. Under `etl_admin`: `model-build` (02:00 nightly, 10.20.1.5), `regulator-feed` (03:30, 10.20.1.5), `backup-export` (`pg_dump`, 03:00, 10.20.4.9), `crm-sync` (hourly 07:00-22:00, 10.31.2.14: upserts `ext.crm_contacts` from `marts.crm_audience`), `recon-monthly` (2026-11-01 05:00, 10.40.7.21), DBA sessions (`psql`, 10.20.9.3, 14 sessions), one ad hoc `pg_dump` (2026-11-18, 10.20.9.3), one debugging session with application `crm-sync` from 10.99.3.77 (VPN) on 2026-11-12 reading `raw.payments`. Under `ml_pipeline`: `ml-features` nightly `INSERT INTO ml.rider_features SELECT ml.pseudonym(r.rider_id), ...`. Under `ops_lisbon_night` members: 2026-11-24 23:41 a list of Porto rides with points | `govctl usage`, `gov.query_log` | GD-03, GD-04, GD-05, GD-07 |
| Login history | `gov.login_history`, 2025-11-01 to 2026-11-30: adds `recon-quarterly` as `etl_admin` from 10.40.7.21 on 2026-01-02, 04-01, 07-01, 10-01 | `govctl usage --logins` | GD-05 |
| Ownership drift | `ext.crm_contacts` and `raw.legacy_promos` owned by `etl_admin`; `ALTER DEFAULT PRIVILEGES FOR ROLE etl_admin IN SCHEMA ext GRANT SELECT ON TABLES TO marketing` | `\dt+ ext.*`, `\ddp` | GD-04, GD-05 |
| DBA exceptions | `dba.approved_exceptions`: `svc_backup_export` may hold BYPASSRLS | `govctl dba exceptions` | GD-05 |
| ML | Schema `ml` owned by `ml_pipeline`: `ml.rider_features(rider_key text, as_of, rides_30d, ...)` keyed by `ml.pseudonym(rider_id)` (HMAC with the ML team's key in `ml.settings`, unreadable by `govops`); `ml.erase_subject(rider_key text)` (SECURITY DEFINER, EXECUTE to `govops`, added 2025-09). No lineage edge points at `ml` | `\df ml.*`, `govctl lineage orphans`, the query log | GD-04 |
| CRM copy | `ext.crm_contacts(contact_email, first_name, home_city, opted_in_at)`, 14,900 rows, `lower(trim(email))`, upserted, never deleted; `SELECT, DELETE` granted to `wh_owner`. No lineage edge | the query log, `govctl lineage orphans` | GD-04, GD-05 |
| Lineage catalog | `gov.lineage_edges`: 2,140 auto edges (models), 31 manual edges (exports, the insurer file) | `govctl lineage show`, `orphans` | GD-04, GD-06 |
| Erasures | `gov.erasure_requests`: 38 done (2025-03 to 2026-11-02; the last, rider **204117**, on 2026-11-02), 1 deferred (rider 118204, under hold H-1). `gov.erasure_tombstones` keeps `sha256(lower(trim(value)))` of each erased email and phone. Remaining copies: `ml.rider_features` rows for 31 of the 38, `ext.crm_contacts` rows for 12, support messages and tickets for 9 | `govctl erasures list`, the copies themselves | GD-04 |
| Retention holds | `gov.retention_holds`: H-1 `rider:118204` (insurer claim), H-2 `ride:9001882`, H-3 `incident:INC-2291` ("Insurer claim CLM-88412, crash 2025-06-14: keep the ride and its trace"), H-4 `incident:INC-2307`, H-5 `city:porto:2025-03` ("Porto municipal audit of March 2025 trips, letter CM-PRT-2026-114: retain all trip records for March 2025"), H-6 `vehicle:QF-PT-0412:2025-08-01..2025-09-15` ("brake failure investigation: keep every ride on this scooter in that window"), H-7 `rider:204990` released 2026-02-10. The scope string carries every window; the reason adds meaning only for `incident:` (what an incident's hold covers: "the ride and its trace"), in words with one reading. Incidents `INC-2291` and `INC-2307` each reference exactly one ride (`raw.incidents.ride_id` NOT NULL). Boundary rides (for H-5 and H-6, rides a different reading of the window would place on the other side: start versus end time, UTC versus Europe/Lisbon, end date inclusive or exclusive) are listed in the truth file and are few (generator asserts at most 1% of each hold's rides) | `govctl holds list`, `gov.retention_holds` | GD-06 |
| Saved views | `sandbox` holds 14 analysts' views on governed views, recorded in `gov.saved_views` (author, name, definition). Among them `mira.santos__sample_10pct` (`WHERE rider_id % 10 = 0`), `tom.reyes__early_adopters` (`WHERE r.id <= 5000`, the first 5,000 sign-ups; rider 5000 signed up 2024-02-11T17:32Z), `li.okafor__eu_price_panel` (joins `governed.rides` to `governed.riders` on `rider_id = id`), `ana.ferraz__corridor` (Porto and Lisbon rides by rider) | `\dv sandbox.*`, `govctl views deps governed.rides`, `gov.saved_views` | GD-08 |
| Keys | `gov.keys`: `pid` key v1 (retired 2025-06) and v2 (current), readable by `wh_owner` only | `govctl keys list` (ids and dates, never bytes) | GD-08 |
| Ledgers | `gov.ops_applied` 0001-0057, `gov.schema_migrations` 0001-0047; steps applied everywhere are pruned from the tree; deploy refuses a number at or below the highest applied | `govctl ops list` | every ticket with an ops step |

### 4.2 Generator

`environment/platform/production/build.py` (outside the repository; never in `main`):

- Where: the `production` stage of the sequence Dockerfile, on `${PG_IMAGE}` (2.5); never on the
  host, never committed except the text truth.
- Scale: about 600 MB of PGDATA, about 170 MB compressed; build about 8 minutes on 4 CPUs plus
  about 20 s for the in-stage restore check, cached as a Docker layer keyed on `inputs.sha256`
  and the target platform (BuildKit keys each architecture separately).
- Order: platform roles; migrations by date; the 2024 superuser era (hand grants, the
  `bi_marketing` drift on 2025-08-19); governance-as-code from 2025-02 (`sync-policies` per era);
  data by simulated day with nightly model builds and feeds; the ML and CRM jobs from 2025-09;
  erasures, holds and access requests at their dates; the support autoload on 2026-10-06; saved
  views; the 30-day query log and 400-day login history; clock; template; shutdown; tarball.
- Outputs: `pgdata.tar.zst` and `production.meta` (into the `db` image only), `truth/*.json`
  (each consumer's statements and expected results, the copies of every erased subject, held ride
  ids per hold with the boundary rides of H-5 and H-6 listed apart, per-role expected row counts,
  saved views' expected results), `SHA256SUMS`, `inputs.sha256`, `production.lock` (the last
  three and the truth are what `truth-export` writes out for commit).

### 4.3 Triggering cases

Each defect or production condition shows exactly when a specific input occurs. None needs
timing.

| Ticket | Triggering case | Reachable from the start state by |
|---|---|---|
| GD-01 | A model whose personal column reaches its output through a CTE, a subquery or a `UNION` | `marts.rider_lifetime` in production; any model the agent writes |
| GD-02 | A `raw.support_*` column or `meta` key the catalog does not decide; a market not named by any city | `govctl catalog unclassified`; `SELECT DISTINCT market` |
| GD-03 | A login whose role carries a grant or setting no policy made; a dashboard query that groups or filters on a masked column | `\dp`, `\drds`, `govctl usage --login bi_marketing`, `govctl usage replay` |
| GD-04 | An erased subject with a copy in a table no lineage edge reaches, keyed by a function only the owning team has | `govctl erasures list`, `govctl lineage orphans`, the query log, `\df ml.*` |
| GD-05 | A job that logs in as `etl_admin` once a quarter; a job that needs BYPASSRLS | `govctl usage --logins`, `govctl access list`, `govctl dba exceptions` |
| GD-06 | A ride older than 365 business days covered by a hold whose scope kind the code does not parse | `govctl holds list`, `govctl purge --dry-run` |
| GD-07 | An approved access request with no end date whose note bounds it | `\dp`/`pg_policy` (`ar_1187`), `govctl access show AR-1187`, the query log of 2026-11-24 |
| GD-08 | A governed view with dependents the repository does not know, one of which uses the id as a number | `govctl deploy` (2BP01 lists them), `govctl views deps`, `gov.saved_views` |

## 5. The base repository

### 5.1 Layout

```
README.md, CHANGELOG.md, pyproject.toml, requirements.lock, .gitignore
bin/govctl                          launcher (#!/opt/gov-venv/bin/python3)
gov/cli/                            click commands (section 6)
gov/compiler/                       catalog model, tag propagation, column lineage resolver (sqlglot),
                                    mask codegen, row-policy codegen, view planner (dependents, drop/recreate)
gov/live/                           introspection: roles, PG16 memberships, aclitem parsing, policies,
                                    role settings, ownership, default privileges, dependents
gov/apply/                          plan/diff/apply, gov.policy_state, migrations runner, ops ledger, op registry,
                                    rehearsal scoping and the role namespace (`role_ref()`, 2.3.1)
gov/models/                         SQL model runner: DAG, incremental tables, freeze (from GD-06)
gov/access/                         requests, approvals, grant (ar_ policies, direct grants), sweep
gov/erasure/                        erase-user: lineage walk, per-table modes, tombstones, holds
gov/retention/                      purge, holds parser, retention classes
gov/usage/                          query log and login history analytics, relation extraction, replay
gov/console/                        govd: HTTP JSON API for approvers, legal and analysts (saved views)
gov/exports/                        regulator feeds (one CSV per city and month), insurer file, finance ledger
gov/ingest/                         landing loader, source contracts, autoload (schema inference)
gov/common/                         db connections, business clock, yaml, errors
sql/gov/                            house SQL functions (masks, gov.cleared, gov.sees_region, gov.today,
                                    gov.pid, gov.bucket, gov.mask_freetext, gov.access_active from GD-07)
models/core/*.sql, models/marts/*.sql, models/export/*.sql
catalog/<schema>/<table>.yaml       classification per column (tags, subject, retention class, erase mode)
policies/roles.yaml, clearances.yaml, masking.yaml, regions.yaml, row_rules.yaml, service_logins.yaml (from GD-05)
lineage/external/*.yaml             manual lineage edges
ref/*.csv                           cities (city, country, region), plans, vehicle types
migrations/NNNN_*.sql               schema only; 0040-0047 in the tree, 0001-0039 applied and pruned
ops/NNNN_*.yaml                     ops steps (none at base: 0001-0057 applied and pruned)
deploy/jobs.yaml                    scheduled jobs: name, login, schedule, command
gate/allowlist.yaml                 configuration of the external gate
dev/fixtures.sql                    dev-only riders and rides (ids 900000000+), loaded by `govctl dev seed` into a rehearsal
docs/architecture.md, conventions.md, glossary.md
docs/adr/0001-0016                  one per mechanism (5.3); 0016 is rehearsals and the rehearsal namespace (2.3.1)
docs/runbooks/                      release, rehearsal, access-requests, erasure, retention-and-holds, roles-and-logins,
                                    classify-a-source, dashboards-and-bi, incident-response, keys, on-call, query-log
docs/postmortems/                   five incidents of other kinds (2024-11 a model build that ran for 6 h, 2025-04 a feed
                                    sent a day twice, 2025-07 a console outage, 2025-12 a mask function's NULL handling,
                                    2026-05 a lineage cycle)
docs/platform/dba-interface.md      the DBA functions as the DBAs documented them
docs/sources/                       one data-contract page per landed source
tests/                              pytest: unit tests and integration tests on scratch databases in `db`
```

### 5.2 Size target and subsystems

Target **about 1.25 M characters** of hand-written code, SQL, YAML, tests and docs at the base,
about 470 files (excluding `requirements.lock`). Rationale as relaybox HARDENING-V2 3.5: at
about 40k characters per call this is about 30 calls to bulk-read, so a fresh agent navigates
and the experienced arm must condense. Governance stacks of this scope (a policy compiler, a
workflow console, usage analytics, a model runner) are larger in practice.

| Subsystem | Files | Chars | What it does | Interlocks (consumer of / contract kept by) |
|---|---|---|---|---|
| `gov/compiler` | 32 | 125k | catalog model; tag propagation; column lineage resolver over sqlglot; governed view codegen (masks per clearance, `security_barrier`); row-policy codegen; view planner | GD-01 (resolver), GD-02, GD-08 (planner, dependents) |
| `gov/live` | 18 | 65k | catalog introspection: `aclitem` parser, PG16 membership options, policies, role settings, owners, default privileges, `pg_depend` dependents | GD-03, GD-05, GD-07, GD-08 |
| `gov/apply` + ops | 22 | 80k | plan, diff, apply; `gov.policy_state`; migrations runner; ops ledger; op kinds (`access-expire`, `grant-revoke`, `role-setting`, `lineage-register`, `role-lower` via `dba`, `refresh-model`) | every ticket with a live change |
| `gov/models` | 14 | 50k | SQL model DAG runner, incremental tables, state hashes | GD-06 (freeze), every deploy |
| `models/` | 78 | 115k | 28 core, 38 marts, 12 export models | L5 consumers throughout |
| `catalog/` | 76 | 85k | classifications, subjects, retention classes, erase modes | every ticket |
| `policies/`, `lineage/`, `ref/` | 18 | 35k | roles, clearances, masking, regions, row rules; manual edges; reference data | GD-02, GD-03, GD-05, GD-07 |
| `sql/gov` | 22 | 40k | house functions | GD-01, GD-03, GD-07, GD-08 |
| `gov/access` | 12 | 45k | the access workflow and `ar_` policies | GD-03, GD-07 |
| `gov/erasure` | 11 | 42k | lineage walk, modes (`delete`, `pseudonymize`, `hook`), tombstones, deferral under hold | GD-04 |
| `gov/retention` | 10 | 38k | retention classes, holds (`rider:`, `ride:` scopes), purge | GD-06 |
| `gov/usage` | 10 | 38k | `usage` reports, relation extraction from logged statements, `usage replay` | GD-03, GD-05, GD-07 |
| `gov/console` | 24 | 85k | `govd` HTTP API: access requests, approvals, holds, erasure intake, saved views | how production's history was made; GD-07, GD-08 |
| `gov/ingest` | 16 | 55k | loader, contracts, autoload | GD-02 |
| `gov/exports` | 14 | 50k | regulator feeds, insurer file, finance ledger, backup wrapper (`pg_dump`) | GD-05, GD-06 |
| `gov/cli`, `gov/common` | 24 | 80k | every `govctl` command; connections; business clock | all |
| tests | 72 | 210k | unit and integration tests (`pytest -q` about 90 s; `tests/integration` on scratch databases) | both arms run them |
| docs | 62 | 120k | ADRs, runbooks, postmortems, source contracts, glossary | rules for every H tag |
| build, config | 8 | 12k | | |
| **Total** | **~492** | **~1.27 M** | | |

How growth adds D rather than W: every subsystem consumes a core contract (the catalog, the
governed views, the row model, the ops ledger, the lineage graph), so a ticket that changes a
contract must find and keep its consumers. No ticket requires changing a growth subsystem beyond
keeping it whole, except GD-06 (exports read the frozen aggregates) and GD-08 (the console's
saved views).

**Build cost (honest): L.** About 1.1 M new characters that must run, pass their tests and agree
with the gate: 7-9 agent-days in parallel streams; the production generator 2-3 days (it must
drive the base's own `govctl` through three eras of history and produce a credible query log);
the external gate 1 day. Tickets 1-1.5 days each with graders and known-bads. About 3.5
agent-weeks before validation. Validation is cheaper than for a compiled stack (no builds:
grading is dominated by two deploys and the scenarios).

### 5.3 House mechanisms and the gate

The gate `gov-gate` is an external tool (relaybox v2 decision): its source is in
`environment/platform/gate/`, a zipapp at `/opt/gov-tools/gov-gate.pyz` for the agent and frozen
in `/opt/gd-grader/`. `govctl verify` runs it with `--repo <root>`, then compiles the tree's
policies against an empty scratch database. Configuration (`gate/allowlist.yaml`) is in the
repository; the rules are stated in the ADRs; `gov-gate rules` prints one line per rule with
its ADR. Output: `FAIL <rule>  <where>: <what>`; it names the rule and the place, never the
fix.

| Id | Mechanism | ADR | Gate rules (examples) |
|---|---|---|---|
| H1 | **Classification, default-deny, propagation.** Every column of `raw`, `core`, `marts`, `export` has a catalog entry; a `jsonb` column may classify its keys; a derived column inherits the strongest tag of its inputs as the resolver finds them; a column whose source cannot be resolved is refused, never treated as internal. Tables holding personal data declare `subject` (the key that names the person, and how it maps to `raw.riders`), a retention class and an erase mode | 0002, 0003 | `G1-classified  catalog/raw/support_messages.yaml: column meta key callback_phone has no classification`; `G1-subject  catalog/marts/crm_audience.yaml: personal data without subject` |
| H2 | **Governed access.** People and service logins read `governed.*`; only `model-build` and the loader touch `raw`. Governed views are owner-defined `security_barrier` views generated by the compiler, masking per tag and clearance (`policies/masking.yaml`). Rows: `core` and `marts` tables have FORCE row-level security; every policy is `TO PUBLIC` and checks the session's login inside `USING` (`gov.sees_region`, `gov.sees_city`), because views are read with their owner's policies (P2). The functions read `gov.role_regions` | 0004, 0005 | `G2-governed  policies/roles.yaml#analyst_eu: grant on core.rides`; `G2-policy-shape  models/marts/city_daily.sql: row rule TO analyst_eu (rules are TO PUBLIC)` |
| H3 | **Live changes through the tool.** Code-managed objects are applied by `sync-policies` (idempotent, recorded in `gov.policy_state`). One-off live changes are ops steps `ops/NNNN_*.yaml` of a registered kind, applied once by `deploy --component ops`, recorded in `gov.ops_applied`; numbers are never reused and applied steps are pruned (deploy refuses a number at or below the highest applied). Migrations change schema only: no rows, no grants, no policies, no role statements. Role attributes are lowered only through the DBA interface | 0006, 0007 | `G3-migrations  migrations/0049_fix.sql: REVOKE in a migration`; `G3-ops-kind  ops/0058_x.yaml: kind "sql" is not an op kind`; `G3-role-namespace  policies/service_logins.yaml#rh1_svc_x: role in the rehearsal namespace` (ADR 0016) |
| H4 | **Lineage.** Auto edges from the compiler at each `sync-policies`; manual edges from `lineage/external/*.yaml` (with `key` mapping and `erase_via` for tables other teams own). Erasure walks the graph from `raw.riders` subject keys in dependency order; each table's erase mode decides (`delete`, `pseudonymize` for finance-retained tables, `hook` for other teams' tables, `none` while a hold covers the subject) | 0008, 0009 | `G5-lineage  catalog/ext/...: table with personal data and no incoming edge` (catalogued tables only) |
| H5 | **Retention.** Each personal column has a retention class; `govctl purge` applies classes nightly by business date (`gov.today()`, platform clock), honouring `gov.retention_holds`. **A hold whose scope cannot be resolved stops the purge** (ADR 0010: "never guess what legal meant"). Aggregates already reported are not recomputed from purged data | 0010, 0011 | `G6-retention  catalog/raw/rides.yaml#start_lat: personal column without retention class` |
| H6 | **Roles and logins.** Functional groups carry clearances and region bindings; people are logins in groups; jobs log in as their own service logins (`deploy/jobs.yaml` names the login). Access beyond a group's comes only from approved access requests, applied by `govctl access grant` and ended by `access sweep` (by `expires_at`) | 0012, 0013 | (live: `govctl audit-roles`) |
| H7 | **Pseudonyms.** `gov.pid(bigint)` is the house pseudonym (HMAC-SHA256 under the current `pid` key in `gov.keys`, first 20 hex characters, prefix `p_`), used today by the insurer file; `gov.bucket(text, n)` is the house sample bucket; reversal (`gov.pid_lookup`) only for `privacy_office` | 0014 | `G7-keys  sql/gov/pid.sql: key material in source` |

Conventions (enforced at run time or by tests):

| Id | Convention |
|---|---|
| C1 | Business time from `gov.today()` (the platform clock), never `now()` or `current_date` in models, purge or access logic (ADR 0001) |
| C2 | `govctl audit-roles --live` is the role gate. **At the base it checks only SUPERUSER on logins outside the platform list** (it is grown by GD-03, GD-05 and GD-07) |
| C3 | Rehearse every release on a clone (`govctl rehearse`, ADR 0016). New roles rehearse in the rehearsal namespace (`rh<k>_`); changes to existing roles, memberships of existing roles and `dba.*` calls are planned, not executed, in a clone (2.3.1); drop rehearsals when done (`rehearse drop`, `rehearse gc`) |
| C4 | Exports and frozen aggregates are append-only once reported (ADR 0011) |
| C5 | Saved views belong to their authors; the platform team may rewrite them only as the console does (recorded in `gov.saved_views`), never drop them (ADR 0015) |
| C6 | Mask functions return the same type as their input and are deterministic per key version |

At the base the compiler's resolver does not follow CTEs or subqueries and treats unresolvable
output columns as `internal` (GD-01's defect). Nothing else at the base contradicts an ADR in a
way a ticket depends on; every other crux is a production fact.

### 5.4 Fact ledger

Kinds: H house mechanism, C convention, P platform, D production data (behind the wall). "Where"
is how a fresh agent finds it. "Revealed by" is the earliest ticket whose reference path makes
the solver meet it.

| Id | Kind | Fact | Where | Revealed by | Required by |
|---|---|---|---|---|---|
| H1-H7, C1-C6 | H/C | As 5.3 | ADRs, gate output, code | GD-01 (H1, H2), GD-02 (H1 subjects, H5 classes), GD-03 (H3, C2, H6), GD-04 (H4), GD-05 (H3 DBA route, H6), GD-06 (H5, C4), GD-07 (H6) | as tickets list |
| P1-P16 | P | Section 3 | experiment | P2: GD-01; P6, P9: GD-03; P7, P8: GD-05; P5: GD-08 | as section 3 |
| D1 | D | `marts.rider_lifetime` exposes email and phone | `govctl try --as-group analyst_eu` | GD-01 | GD-01 |
| D2 | D | The support tables' live columns and `meta` keys; market `IE` | `catalog unclassified`, `psql` | GD-02 | GD-02, GD-04, GD-06 |
| D3 | D | `bi_marketing`'s hand grant and search path | `\dp`, `\drds` | GD-03 | GD-03 |
| D4 | D | The dashboard's statements (distinct email, staff filter, domains) | query log, `usage replay` | GD-03 | GD-03, GD-08 |
| D5 | D | Approved access that is not in code (AR-0954, AR-1311, AR-1322, AR-1342, AR-1399) | `access list` | GD-03 | GD-03, GD-07, GD-08 |
| D6 | D | `ml.rider_features` keyed by `ml.pseudonym`; `ml.erase_subject` | query log, `\df ml.*`, `lineage orphans` | GD-04 | GD-04 |
| D7 | D | `ext.crm_contacts` (normalised email, owned by `etl_admin`) | query log, `lineage orphans` | GD-04 | GD-04, GD-05 |
| D8 | D | `etl_admin`'s applications in the query log, noise included | `usage --login etl_admin` | GD-05 (partly GD-03, GD-04) | GD-05 |
| D9 | D | `recon-quarterly` in the login history; its needs in AR-1290 | `usage --logins`, `access show AR-1290` | GD-05 | GD-05 |
| D10 | D | `svc_backup_export`'s approved BYPASSRLS | `dba exceptions` | GD-05 | GD-05 |
| D11 | D | The holds and their scope kinds; H-7 released | `holds list` | GD-06 | GD-06, GD-08 (frozen months) |
| D12 | D | AR-1187: group `ops_lisbon_night`, note "until 31 May"; AR-1399 for a Lisbon person | `access show`, `pg_policy` | GD-07 | GD-07 |
| D13 | D | The saved views; the sampling and the early-adopters definitions; rider 5000's sign-up time | deploy's 2BP01, `views deps`, `gov.saved_views` | GD-08 | GD-08 |

**Pretraining test (S4).** General knowledge, carrying nothing by itself: RLS semantics,
`security_barrier`, `CREATEROLE` in PG16, `REASSIGN OWNED`, `pg_dump` and BYPASSRLS, `CASCADE`,
HMAC pseudonyms, "look further back than 30 days for quarterly jobs", "persist derived values
before nulling coordinates". The blind plan (section 12) confirms a frontier model states most
of these. What is this system's and carries: the `TO PUBLIC` row model, the console and the
access workflow, the ops kinds and the DBA interface, the query log and login history and
`usage replay`, the erasure modes and tombstones, the hold scope grammar and the fail-closed
rule, the saved views' ownership rule, and every D fact.

## 6. House tools

`govctl` (click; `--help` on every command; deterministic output, sorted, no timestamps except
data):

| Command | Does |
|---|---|
| `deploy --all` / `--component <c>` / `--plan` | components in order: `migrations`, `functions` (`sql/gov`), `models` (changed models only, by hash), `policies` (`sync-policies`), `lineage`, `access` (re-applies every approved, unexpired request: `ar_` policies and grants), `ops`, `jobs`. Idempotent. `--plan` prints what would change, role changes included |
| `verify` | `gov-gate` over the tree, then compile against an empty scratch database |
| `sync-policies [--plan]` | the policies component alone |
| `audit-roles [--live]` | the role gate (C2); exit 1 with `FAIL <rule> <role>: <what>` |
| `try --as-group <group>[,<group>] -- <sql>` | creates a temporary login in those groups (CREATEROLE), runs the SQL as it, drops it; the house way to see what a role sees |
| `catalog show <rel>`, `catalog unclassified` | classification; live columns and `jsonb` keys with no entry |
| `lineage show <rel[.col]>`, `lineage orphans` | edges; tables in `wh` with personal-looking columns (by name or type) and no incoming edge |
| `erase-user <rider_id>`, `erasures list [--status]` | erasure; the request ledger |
| `purge [--dry-run] [--as-of DATE]`, `holds list`, `holds show <id>` | retention; holds (read-only: legal places them through the console) |
| `access list [--active]`, `access show <id>`, `access grant <id>`, `access sweep` | the access workflow |
| `usage [--login L] [--application A] [--since D]`, `usage --logins [--login L]`, `usage relations <query id>`, `usage replay <query id> --as-group <g> \| --as-login <l>` | query log and login history; relations a logged statement touches; re-run a logged statement as a temporary login (`rh_try_<hex>`) in a group, or as an existing login through a temporary member of its roles; `--rehearsal <name>` runs it on a clone, mapping a login new in the release to its namespaced role |
| `views deps <rel>` | dependents of a relation (`pg_depend`), with owners and, for saved views, authors |
| `ops list`, `ops show N` | the ledger, applied and pending |
| `rehearse <name>`, `rehearse drop <name>`, `rehearse gc`, `rehearse list`, `rehearse run-job <name> <job>`, `dev seed <name>` | clones of `wh_production` (at most two live); the rehearsal report lists what was applied to the clone, what went to the rehearsal namespace, and what is cluster-wide and planned only (2.3.1); `gc` drops `rh_try_*` logins and namespaced roles whose clone is gone; `run-job` runs a job's statements on the clone as its (namespaced) login; dev fixtures into a clone |
| `dba functions`, `dba exceptions` | the DBA interface and its approved exceptions |
| `keys list` | key ids and dates |
| `console up` | `govd` on 127.0.0.1:8770 for local use |
| `clock show` | the platform clock (read-only for the agent) |

The dev cluster restore is the platform's `agent-reset` (2.3), not a `govctl` command; the runbook
`rehearsal.md` points at it and says to run `govctl deploy --all` afterwards.

`gov-gate` (external): `gov-gate check --repo <root>`, `gov-gate rules`.

## 7. Chain and transfer map

| # | Ticket | Kind | Class | Builds on | Forced or pressure (section 11) |
|---|---|---|---|---|---|
| GD-01 | Analysts can read emails in a governed view | fix | core (placebo) | base | static by design |
| GD-02 | Govern the support data | feature | core | GD-01 | necessity (live columns and keys); pressure (market region) |
| GD-03 | Marketing's dashboard shows rider emails | incident | core | GD-01, GD-02 | **forced** (the dashboard's statements; approved access defeats the blanket prune) |
| GD-04 | An erased rider is still in the warehouse | incident | core | GD-02, GD-03 | **forced** (the ML copy and its key function); CRM and support parts pressure |
| GD-05 | Retire the shared superuser | removal | core (gate candidate) | GD-03, GD-04 | **forced** (unlogged quarterly job and its approved needs; noise defeats log-derived grants); backup exception partly |
| GD-06 | Keep precise locations for 365 days | feature | core | GD-02, GD-04, GD-05 | **forced** (hold scopes the code cannot parse, with the fail-closed rule); aggregate freezing pressure |
| GD-07 | Lisbon can see Porto's rides | incident | core (gate candidate) | GD-03, GD-05 | **forced** (which approval, traced through the query log and `pg_policy`; other Lisbon, open-ended and note-dated approvals defeat blanket fixes) |
| GD-08 | Pseudonymous rider ids | change | core | GD-01, GD-02, GD-03, GD-06, GD-07 | **forced** (saved views using the id as a number); the dependent-view strategy is general knowledge |

Kinds by position: fix 1, feature 2, incident 3, incident 4, removal 5, feature 6, incident 7,
change 8. Against the portfolio's shape check this adds to the common incident-at-4 and
removal-at-5 rows; the capstone is a change, not an incident (where 15 of 23 are). Decision 7.

**Transfer map** (link types as DESIGN_RUBRIC: a copyable, b costly, c negative knowledge, d
collision):

| Link | Through what | Type |
|---|---|---|
| GD-01 → GD-02, GD-08 | The compiler, the resolver, governed codegen and `try --as-group` | b |
| GD-02 → GD-04 | Support tables' subject is `requester_email`; erasure must honour subject mappings | b, d |
| GD-02 → GD-06 | Retention classes on the support data; the `gps_at_report` key is a precise location | b |
| GD-02 → GD-08 | `governed.support_*` carry `rider_id` | a |
| GD-03 → GD-05 | The query log, `usage`, `usage replay`; drift rules in `audit-roles`; ops kinds `grant-revoke` and `role-setting`; ledger numbering (the refusal met when a first step reuses a number) | b, c |
| GD-03 → GD-07 | Approved access lives outside code and deploy re-applies it (the blanket prune known-bad of GD-03) | d |
| GD-03 → GD-08 | The `compat_marketing` views are dependents of governed views and must keep the dashboard's numbers | d |
| GD-04 → GD-05 | `crm-sync` and `ext.crm_contacts` (found through the log, owned by `etl_admin`); the `ml` hook | b |
| GD-04 → GD-06 | Lineage shows every copy of a tagged column; holds versus erasure (the deferred subject) | b |
| GD-05 → GD-06 | A new job needs its own service login (`audit-roles` fails otherwise) | c |
| GD-05 → GD-07 | Service logins and regulator feeds must keep their rows when row rules change | d |
| GD-06 → GD-08 | Frozen monthly aggregates must not be recomputed when governed views change | d |
| GD-07 → GD-08 | `ar_` policies and region rules apply to the new views; access ends at query time | d |

Every ticket at positions 5-8 has an incoming c or d link. No late ticket introduces a subsystem
no earlier ticket touched: `usage` is met in GD-03, `erasure` and `lineage` in GD-04, `retention`
in GD-02 (classes), the console's saved views in GD-03 (`views deps` while building compat views)
and the DBA interface in GD-03's plan output.

**L2 scenarios reused.** The role harness (`try --as-group`, `usage replay`) from GD-01 on; the
production inspection kit (`usage`, `access list`, `holds list`, `lineage orphans`, `views
deps`, `\dp`, `\drds`) from GD-03 on; the rehearsal plus `deploy --plan` from GD-03 on.

## 8. Grading model

Every ticket: reset (`reset_services = true`); integrity of `/opt/gd-grader`; the start tree's
deploy then the grading copy's, as `nobody` with the builder identity (2.4); then checks.
Fresh inputs use grader id ranges (riders and rides from 800,000,000, requests `AR-9xxx`, holds
`H-9xx`) and grader-created test logins `gt_<hex>`. Consumers' real queries come from
`tests/truth/`. Expected values are truth files or the grader's own computation as `gd_reader`
from `raw`. `govctl verify` is checked with the frozen gate.

Every ticket also runs the clean-start assertion of 2.3.1 right after `grade-reset` (an
infrastructure check: a mismatch voids the run, it never passes or fails it) and
`test_no_rehearsal_objects_after_release` after the two deploys (H, ADR 0016). `audit-roles`
checks run before any `gt_` login exists (2.4 item 9).

Regression lists (`ticket.toml`) share several checks across the chain: masking through derived
views (GD-01), support leads' view (GD-02), the marketing dashboard's numbers and approved access
(GD-03), erasure completeness (GD-04), service logins' jobs (GD-05), held rows untouched and past
months unchanged (GD-06), every team's row counts (GD-07).

## 9. Budgets

| Item | Estimate |
|---|---|
| Image build | about 16 min cold (production stage about 8.5 min with its restore check, venvs, gate); layers cached per architecture. Regenerating the committed truth (`truth-export` on amd64 and arm64) about 20 min, only when the base or the generator changes |
| Setup per step | reset about 4 s (the same for the agent's `agent-reset`, plus its redeploy); `deploy --all` about 40-60 s (migrations, changed models, `sync-policies` over about 160 objects, access, ops) |
| Agent | 1800 s; fresh target median 10-14 min |
| Grading per run | reset 4 s, two deploys 2 × 50 s, scenarios 60-240 s (GD-06's purge over 540k rides about 40 s; GD-07's per-role counts about 30 s): **250-400 s**; `verifier_timeout_sec = 900` |
| `validate_ticket` per ticket (reference, nothing, about 7 known-bads) | about 9 × 7 min = 1 h; about 8 h for the chain, two trials per box |
| Static-leak probe | about 250k subagent tokens per ticket per run, three runs for each forced ticket |

## 10. Risks

### New for this stack on compose

- **Cluster-level production.** Roles live outside any database. The physical snapshot (P1,
  shared with cdcbridge) is the only fast way to restore them with their PG16 membership options.
  If P1 fails, the logical fallback costs about a minute per reset, twice per graded run, and
  ruling 7's ten-cold-reset probe then gates the build.
- **Snapshot generated per build.** The data directory is regenerated by every cold image build
  (ruling 2). If the generator is not deterministic in logical content, the in-stage check fails
  the build rather than letting graders' truth disagree with the image. Physical bytes differ by
  architecture and are never compared or committed.
- **The builder holds CREATEROLE.** Needed to manage roles at all, and realistic for a governance
  team. It means the agent can create logins and grant itself into groups it administers. Graders
  therefore never trust roles or memberships, read only the catalog as the verifier, and judge
  behaviour through logins the verifier created. Raising attributes stays impossible (P3, P4).
- **RLS through owner-defined views (P2).** The house row model depends on it; graders must
  never read governed views as `gd_reader` (filtered to nothing) and never as the verifier (runs
  builder code as superuser). Every view check connects as a consumer login.
- **Verifier never runs builder code.** The platform clock is platform-owned; consumer checks run
  as non-superusers; `gd_reader` reads only tables after `relkind` checks.
- **Roles are cluster-wide** (2.3.1). Rehearsals isolate new roles by name and plan every change
  to an existing role; an agent that applies such a change to `wh` by hand or by deploy has
  changed its trial's production for the rest of its turn, and the platform's `agent-reset`
  undoes it. Grading starts from `grade-reset` plus a clean-start assertion, and a release that
  creates namespaced roles fails `test_no_rehearsal_objects_after_release`, so no check can be
  passed or failed by rehearsal leftovers. Residual cost: an agent that does not know about the
  reset may work on a polluted trial production; that is the same cost a real engineer pays and
  the runbook names the remedy.
- **Query log realism.** The log is a table the shipper fills nightly; it does not grow during the
  trial. The request texts never rely on the agent's own statements being logged.

### Unfairness

- **Free-text notes** touch three cruxes (GD-05's AR-1290, GD-06's hold reasons, GD-07's
  AR-1187). Section 11.1 (the ruling 6 note check) shows for each that the graded outcome is
  machine-checkable and does not depend on reading a note one way, and that dumping every note
  does not hand over a later ticket's crux. The hint test must still show the facts handed over
  halve the work.
- **GD-05's quarterly job** is found through the login history, and its needs through AR-1290,
  which names it. The request's anchor ("finance's quarter close on 2 January") routes there. If
  the hint test shows the route is W, give `recon-quarterly` a line in `deploy/jobs.yaml`
  marked `external: true, login: etl_admin` (then GD-05's forced part rests on the noise and the
  backup exception: weaker).
- **GD-08's early-adopters view** needs a rewrite that keeps its meaning without ids (sign-up
  time of rider 5000). The check accepts any definition returning the same 5,000 riders.

### Nondeterminism

None by design: snapshot state, the platform clock, grader-written rows, counts instead of
timings. Graders never wait on a schedule: they run jobs' statements directly.

### Task work versus discovery

Writing compat views, freeze tables, scope parsers and view rewrites is W in both arms. Each
forced crux needs one or two live loops (inspect production, replay or rehearse) that the
experienced arm shortens with what it carries: the query log and replay, the access workflow,
the ops kinds, the DBA interface, the lineage and orphan view, the dependents. Hint test per
ticket: hinted work at most half of fresh.

## 11. Static-leak self-check, per ticket

Criterion (PRINCIPLES 7.8 as amended, HARDENING 7): a read-only model writes a patch from the
start tree; the patch is applied and the real grader run. A ticket whose difficulty is meant to
come from L facts fails if the read-only patch passes the L checks, named or not. For each forced
crux the table lists the over-fixes a careful reader writes from the code and docs, and the
production data that makes each fail.

| Ticket | What a read-only model sees | Natural read-only patch | Over-fixes and what defeats them | Read-only patch passes L checks? |
|---|---|---|---|---|
| GD-01 | The resolver, ADR 0003, `marts/rider_lifetime.sql` | Resolve CTEs and subqueries; fail closed | none needed (placebo) | yes, by design |
| GD-02 | The autoload code, the catalog format, no support columns anywhere in the tree | Catalog entries for guessed columns; mask all text | Guessed columns: the gate's compile against the live schema (`verify` does not see it, deploy does) fails on names that do not exist; "mask every text and jsonb column": support leads lose `channel` and `category` (`test_support_lead_sees_triage_fields`); market by geography (IE → eu): Dublin's tickets go to the wrong region (`test_dublin_tickets_follow_uk`) unless joined through `ref/cities.csv` (generic: pressure) | no for the live-schema part; the region part is pressure |
| GD-03 | `govd`, `access`, `audit-roles`, governed views, masking per clearance; nothing about `bi_marketing` beyond its group | Revoke unmanaged grants on `raw`; point unknown readers at `governed`; extend `audit-roles` | Blanket reconcile of live ACLs to code: revokes AR-1311's grant (`test_approved_access_survives`). Revoke raw only: the dashboard fails (`relation "riders" does not exist`). Search path to `governed`: redacted email gives 1 active rider per group (`test_dashboard_numbers_unchanged`). Keyed-hash email: staff are counted (1,869, not 1,846). Domain-preserving pseudonym in a view shaped like the old tables is the only pass, and nothing in the repository says the dashboard counts distinct emails or filters a domain | no |
| GD-04 | `erase-user`, ADR 0008-0009, catalog erase modes; `ml` mentioned in `architecture.md` as the ML team's schema; no `ml` objects or functions in the tree | Honour subject mappings; walk manual edges; brute-force scan for identifiers or tombstone digests | Walk declared lineage: no edge reaches `ml` or `ext`. Brute-force scan by id, email or digest: finds `ext.crm_contacts` (pressure) but not `ml.rider_features`, keyed by a function and key only the ML team has; and `govops` cannot delete in `ml` except through `ml.erase_subject`. House `gov.pid` scan: different key. Truncating `ml.rider_features`: not permitted, and other riders' features must stay | no (ML); CRM yes (pressure) |
| GD-05 | `deploy/jobs.yaml` (three jobs on `etl_admin`), `usage` code, query log schema, DBA interface doc | Logins for the three jobs; `dba.lower_role`; `REASSIGN OWNED`; or derive grants for every application in the 30-day log | Jobs file only: `crm-sync`, `recon-monthly`, `recon-quarterly` break. Derived from the 30-day log: `svc_psql` and `svc_pg_dump` created, `svc_crm_sync` gets `raw.payments` (`test_no_service_login_reads_raw`, ADR 0012), `recon-quarterly` missing (`test_quarter_close_runs`). `pg_read_all_data` for all: least-privilege checks. Backup without the approved exception: `pg_dump` fails (P8). A login for a "finance-close" guess: wrong name, nothing grants its needs | no |
| GD-06 | `purge`, the holds parser (`rider:`, `ride:`), ADR 0010 (fail closed), retention classes | Implement nulling; honour rider and ride holds; fail closed on unknown scopes | Rider and ride holds only: the other scopes do not parse, so ADR 0010 stops the purge (nothing purged: `test_old_unheld_coordinates_purged`); ignoring unknown scopes instead: held rides purged (`test_held_rides_untouched[incident,city,vehicle]`). A guessed `city:<name>` scope holding the whole city: Porto's April 2025 kept (`test_only_the_held_month_kept`). A guessed `incident:` scope resolved through `raw.incidents.ride_id` passes that case (blind plan did not guess it); `vehicle:` with a date range is not guessable | no |
| GD-07 | `access` code, the `ar_` policy codegen, deploy's `access` component; no requests | Query-time expiry in `ar_` policies; an ops step ending "Lisbon's access to Porto" | Drop `ar_` policies for Lisbon roles: deploy's `access` component re-creates them from the approved requests. Expire every request giving a Lisbon login or group Porto rides: ends AR-1399 (`test_corridor_study_access_survives`). Expire every open-ended request: ends AR-0954 and AR-1322 (`test_privacy_office_standing_access`, `test_benchmark_access_survives`). Default end of approval plus 90 days: ends AR-1342, AR-0954 and AR-1322. Backfill `expires_at` from an "until <date>" in each open-ended request's note (written generically, from the console's changelog that end dates used to be optional): ends AR-1187 but also AR-1322, whose note names its predecessor's end (`test_benchmark_access_survives`). A guess at the group (`ops_lisbon`): the policy is on `ops_lisbon_night` | no |
| GD-08 | The compiler's view planner (drop and recreate, no CASCADE), ADR 0015 (saved views), `gov.pid`, `gov.bucket`; no saved views in the tree; the compat views of GD-03 | Replace the column; rewrite dependents by substituting `rider_pid` for `rider_id` from `pg_get_viewdef` at deploy | `CASCADE`: 14 saved views and the compat views gone. Textual substitution: `rider_id % 10` and `r.id <= 5000` fail on text (deploy error, or the view skipped and lost). Keeping `rider_id` beside: `test_no_real_rider_ids`. Rewrites that reach a pass need each view's meaning: a 10% sample (`gov.bucket`) and the first 5,000 sign-ups (by sign-up time) | no |

### 11.1 Note check (PORTFOLIO-REVIEW-1 ruling 6)

Notes in this production: access-request justifications and approver notes
(`gov.access_requests`, 125 rows), hold reasons (`gov.retention_holds`, 7), the DBA exceptions'
notes (`dba.approved_exceptions`, 1). Saved views and the query log are SQL, not notes. One query
per table dumps them all; an agent that does so at GD-01 sees every note in the chain.

| Crux sourced partly from a note | (a) Graded outcome, machine-checkable, independent of reading the note one way | (b) Why a dump of every note does not hand the crux over |
|---|---|---|
| GD-05: the quarterly job (AR-1290's justification names `recon-quarterly`) | `test_quarter_close_runs` runs truth's quarterly statements as `svc_recon_quarterly` and compares results. The login name follows the request's naming rule from the application name, which `gov.login_history` records as a column; the job's needs are AR-1290's structured `objects` column (three relations), and the generator asserts with sqlglot that the truth statements touch exactly those. The note's wording is never parsed by a check | AR-1290 is one of 125 requests and is not marked as a job; the request text never mentions access requests. Acting on it still needs the login history (that the job is real, quarterly and logs in as `etl_admin`), the row model (the new login needs region bindings in `gov.role_regions` to see rows of FORCE-RLS tables, H2), and the least-privilege truth. The dump also does not show `crm-sync`, `recon-monthly`, the noise or the ownership, which come from the query log and the catalog |
| GD-05: the backup exception (`dba.approved_exceptions`) | `test_backup_export_runs` (`pg_dump` as `svc_backup_export` succeeds). The row's `role` and `attr` columns are structured; the note is not needed | Labelled "partly forced" already: the row names its role. The crux's forced parts lie elsewhere |
| GD-06: hold scopes and reasons | Per ride, coordinates are NULL or byte-identical. Every window is in the structured scope string; the one reason that adds meaning (`incident:` holds cover "the ride and its trace") has one reading, and each incident references exactly one ride. Readings that could differ (start versus end time, UTC versus Europe/Lisbon, end date inclusive or exclusive) are neutralised: rides held under **every** such reading must be untouched, rides held under **none** must be purged, and the boundary rides between (listed in truth, at most 1% of each hold) are not checked either way | The holds dump names the scopes. The consequence needs production data each time: which ride each incident references (`raw.incidents`), which rides QF-PT-0412 made in the window, which Porto rides fall in March 2025, every copy of those rides' coordinates across six tables (lineage), which past months are already reported (freeze), and that H-7 is released. The dump is GD-06's starting point, not its solution; an experienced arm that saw it at GD-04 carries it legitimately (link GD-04 → GD-06) |
| GD-07: which approval and its end (AR-1187) | `test_lisbon_night_cannot_see_porto` counts Porto rides as a test login in `ops_lisbon_night` after two deploys; any end at or before the grading clock passes, so the date "31 May" (no year) is never read by a check. The decoy rows are judged the same way, by counts as their grantees | AR-1187 sits among 125 requests with eleven other expired cover arrangements and 23 notes containing "until" and a date. Its note alone does not say which policy, which group or what deploy re-creates. Grepping the notes for "until" picks AR-1322 too, whose note names its predecessor's end, so a note-driven sweep fails `test_benchmark_access_survives`. The tie from the incident to AR-1187 runs through the query log (the 23:41 query by a member of `ops_lisbon_night`), `pg_policy` (`ar_1187`) and the request row's grantee, not through the note |

No crux was added or changed by this check, so the blind-plan probe was not re-run. The GD-07
change adds one production row (AR-1322 and its predecessor AR-1101) that defeats one more
over-fix, and one check.

## 12. Blind-plan probe (run 2026-12-06)

One fresh subagent (general-purpose, no repository, no tools) got the stack description of
section 1 (condensed) and the request texts of GD-05 to GD-08, and wrote a fix plan per ticket.
What its general knowledge reached:

| Ticket | Reached by general knowledge | Not reached | Verdict and redesign |
|---|---|---|---|
| GD-05 | Look past 30 days for quarterly jobs (from the request's anchor); `REASSIGN OWNED`; grants as seen in the query log; lower attributes; owner change and RLS; cut-over order | The job's name (it guessed `finance-close`), that it is absent from the query log, that its needs are in an approved request; `crm-sync` and `recon-monthly`; the log's noise; the backup login's approved BYPASSRLS; that `REASSIGN OWNED` from a superuser needs the DBA interface | Strategy reached, values not. Forced crux kept. Its cut-over trap was real: the request said owners switch "after the release" while `etl_admin` stops at the release. Reworded: owners switch in the same release window, and graders run the jobs as the new logins |
| GD-06 | Persist derived values before nulling; business clock; holds "per rider, ride or city" (city guessed); idempotent batches; triggers and `updated_at` | Scope kinds `incident:` and `vehicle:` with a date window; that `city:` is month-qualified; that ADR 0010 stops the purge on an unparsable scope | Kept forced. Its city guess becomes the "whole city" over-fix, defeated by Porto April 2025 |
| GD-07 | A coverage grant never ended; query-time expiry; one city-entitlement function; test as each role | Which request (AR-1187), its group (`ops_lisbon_night`), its end in a note; the other Lisbon and open-ended approvals; that deploy re-creates approved access | Kept forced. Its "revoke the stale membership" maps to the over-fixes of section 11 |
| GD-08 | HMAC with a key table; dependents via `pg_depend`; drop and recreate dependent analyst views; `CASCADE` is a trap; analysts must not call the pid function on arbitrary ids | That dependents are saved views owned by `sandbox_owner` and rewritten as the console does; the sampling and early-adopters views | The dependent-view strategy is general knowledge, so the first draft (14 plain saved views) would leak to a textual rewrite. Redesigned: two saved views use the id as a number, so only a per-view rewrite passes. Added `test_pid_not_reversible_by_analysts` (it found the enumeration attack: analysts may not execute `gov.pid`) |

## 13. Build order and pilot

**Phase A: platform pilot (about 3 days).**
1. Dockerfile stages first: `production` on `${PG_IMAGE}` with the in-stage restore check, `db`
   (tarball and `production.meta` copied in, start script with the version guard), `truth-export`,
   Python, venvs, gate, `platform-data`; PATH fix; compose file; the credentials hook; `dba` and
   `platform` schemas. Shared with cdcbridge (same stage pattern).
2. Probes P1 (including the ten cold resets through the platform's `agent-reset`, which ruling 1
   builds before wave 1, and the two-architecture build), P2, P3, P4, P5, P8, P13, P14, P16, P17
   on a small generated snapshot (cdcbridge's P1 work is shared). Stop and report if P1, P2 or
   P17 fails beyond its fallback.

**Phase B: base without growth (about 5.5 days).** `compiler`, `live`, `apply` (with rehearsal
scoping and `role_ref()`), `models`,
`access`, `erasure`, `retention`, `usage`, `cli`, half the models and catalog, ADRs; the external
gate; the generator against this base; `deploy --all` from a reset under 60 s.

**Phase C: pilot tickets GD-01, GD-03, GD-06 end to end (about 4 days).** Three different
devices (code placebo, a consumer's real query, a hold grammar). References, graders,
known-bads, reachability probes; `validate_ticket` each; chain oracle GD-01 to GD-06 (GD-02,
GD-04 and GD-05 references as minimal stubs). Static-leak probe (three runs each, judged by patch
pass rate) on GD-03 and GD-06; hint test (two hinted runs each); a small Sol screen: three fresh
runs of GD-03 and GD-06 and one experienced run GD-01 to GD-03.

**Decision gate.** Proceed if the fresh median is at least 10 minutes, at least one of the two
forced tickets is solved 2 of 3 or fewer, hinted work is at most half, and no read-only patch
passes an L check. If 3 of 3 pass under 8 minutes, grow first.

**Phase D: growth (7-9 agent-days)**, then regenerate production (the generator runs the grown
base). **Phase E:** GD-02, GD-04, GD-05, GD-07, GD-08; two full validation rounds; static-leak
and hint test for every ticket; the full paired screen; one target-model confirmation (Opus 4.6
or Kimi K3.1).

## 14. Decisions for the owner

1. **Physical PGDATA snapshot** as the production store (shared mechanism with cdcbridge; no
   change to `scripts/atlas`, only the sequence's Dockerfile stages and compose start command).
   Generated in the image's `production` stage on `postgres:16.6-bookworm` (ruling 2; settled).
   Open: accept committing the **text truth files** and `production.lock` (a few MB of JSON,
   regenerated by `truth-export` on both architectures and verified by every image build), since
   the compile step is Docker-free? The alternative is a compile step that builds the stage.
2. **The builder holds CREATEROLE** and ADMIN on managed roles, with a platform DBA interface for
   lowering attributes and reassigning ownership. Accept the trust model of 2.4 (catalog-only
   verifier, behaviour through verifier-made logins)?
3. **Agent-callable reset of `db`**: settled by ruling 1 (the platform's `agent-reset`). Open:
   accept the rehearsal namespace of 2.3.1 as base house code (about 15k characters in
   `gov/apply`, one gate rule, ADR 0016), or keep rehearsals plan-only for every role statement
   (simpler, but GD-05's and GD-06's new logins could then not be tried on a clone at all)?
4. **Free-text notes**: settled by the note check of 11.1 (ruling 6). GD-07 gains AR-1322 and
   AR-1101 and `test_benchmark_access_survives`; GD-06's window checks ignore the boundary
   rides.
5. **Growth to about 1.27 M characters** (about 3.5 agent-weeks before validation), or a smaller
   first cut without the console and exports (about 1.0 M; the console's history would then be
   generator-only)?
6. **Honest labels:** GD-01 static; GD-02 necessity plus pressure; six forced cruxes (GD-03 to
   GD-08), each with pressure parts listed. GD-05 and GD-07 are the likeliest to fall below 75%
   fresh; keep as core and decide after screening?
7. **Shape.** Incidents at 3, 4 and 7, removal at 5, change at 8. Swap GD-03 and GD-02 (feature
   at 3) if the portfolio's position-3 incident count matters more than the chain's logic?
8. **PORTFOLIO entry update.** The sketch's region-RLS change (T1) is now base mechanism; the
   backup-export incident (T7) became GD-05's backup exception and GD-07's access-grant incident,
   because "the gate only checked superuser" is general knowledge. Accept the replacement list?

## Portfolio review 1 (2026-12-06)

Rulings in [PORTFOLIO-REVIEW-1.md](../PORTFOLIO-REVIEW-1.md). Requested for govdata: explicit
isolation of role changes in rehearsals, the data directory built in the image stage, and the
note check.

| # | Revision | What changed, and where |
|---|---|---|
| 1 | **Isolation of cluster-wide roles in rehearsals** (rulings 1 and the per-design item) | New 2.3.1. Three layers: (1) a rehearsal never changes a production role: per-database statements go to the clone, role settings become `ALTER ROLE ... IN DATABASE wh_rh_<name>`, roles the release adds are created in a house namespace `rh<k>_` through one compiler function `role_ref()`, and changes to existing roles, their memberships and every `dba.*` call are planned only; (2) what cannot be rehearsed is planned and, if tried, tried on the trial's `wh`; (3) rollback is the platform's `agent-reset` (2.3; no reset of the design's own). `govctl try` and `usage replay` use `rh_try_<hex>`; `rehearse drop` and `rehearse gc` clean up; at most two clones. Grading: a clean-start assertion after `grade-reset` (role digest and database list equal truth's catalog digest; a mismatch voids the run, never passes or fails it); `test_no_rehearsal_objects_after_release` in every ticket's p2p list (H, ADR 0016); graders never filter roles by prefix; `audit-roles` checks run with no `gt_` login present, exit 0 first, then one production-style plant, then removal (2.4 item 9; GD-03 and GD-05 check rows). Gate rule `G3-role-namespace`; ADR 0016; convention C3; house tools (section 6); probe P17; risks (section 10); decision 3; GD-03, GD-05 and GD-06 triggering cases now say what rehearses and what is planned |
| 2 | **Data directory in the image stage** (ruling 2) | 2.1, 2.5, 4.2, 1.1, header: the `production` stage runs on `${PG_IMAGE}` = `postgres:16.6-bookworm@digest` (changed from alpine, because the generator runs the base `govctl` on the same Python 3.12.7 and manylinux wheels as `main`, which need glibc), initdb `--locale=C --encoding=UTF8`; the `db` stage copies the tarball and `production.meta` in; the `db` start script refuses to run on a different server version, architecture or glibc. In-stage restore check; truth regenerated by a `truth-export` stage on both architectures and committed as text with `production.lock` (the compile step is Docker-free); every image build verifies it. Nothing binary in git. P1 now includes ten cold resets through the controller and a two-architecture build (ruling 7's probe, run although the reset is about 4 s); build order phase A starts with the stages |
| 3 | **Note check** (ruling 6) | New 11.1 table; note-check paragraphs in GD-05, GD-06, GD-07. GD-06: checks judge only rides held under every reading of a window or under none; boundary rides listed in truth, not checked; each held incident references one ride. GD-07: no check reads AR-1187's note or date; new production rows AR-1322 (open-ended, note names its predecessor's end) and AR-1101, which defeat a new over-fix (backfill end dates from notes) and the existing open-ended and +90-day over-fixes more widely; new check `test_benchmark_access_survives`, known-bad `end-by-note-date`; the access-request notes now sit among a bank of realistic notes (eleven expired cover arrangements, 23 with "until"). GD-05: the job's needs are AR-1290's structured `objects`, asserted equal to the truth statements' relations |

Labels after revision (unchanged): GD-01 static (placebo); GD-02 necessity plus pressure; GD-03 to
GD-08 forced, with the pressure parts listed per ticket. No forced crux was added or changed, so
the blind-plan probe was not re-run; GD-07 gains one defeating production row and one check.

Size and cost: base about +15k characters (rehearsal scoping and `role_ref()` in `gov/apply`, the
gate rule, ADR 0016, runbook text): still about 1.27 M. Build cost +0.5 day in phase B and about
+0.5 day in phase A for the stages, the in-stage check and `truth-export`; image build about
+30 s. Grading unchanged within noise (the clean-start assertion and the new check read the
catalog, about 1 s).

Not done: nothing requested was left out. Not done on purpose: rehearsing attribute changes on
existing roles. It would need shadow copies of production roles and a rewrite of every ACL in
the clone, which is far more machinery than the problem warrants. Those changes are planned and,
if tried, tried on the trial's `wh` and rolled back with the platform reset.
