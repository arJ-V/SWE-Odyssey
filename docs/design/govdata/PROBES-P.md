# govdata: platform probes (P-list), 2026-12-06

PORTFOLIO-REVIEW-1 ruling 10 requires the P-list (SEQUENCE.md section 3) to be probed on a box
before the build is authorised; ruling 2 puts PGDATA in an image stage; the review asks for explicit
isolation of rehearsal roles (2.3.1) and grade-reset voiding on a role mismatch. Run on
**odyssey-build-4** (amd64; main limited to 4 CPU / 4 GB as `sequence.toml` says); the arm64 half of
P1 on an arm64 Docker host.

**Verdict: buildable only after a size decision (change 1), plus four smaller changes.** The
mechanisms hold: the PGDATA snapshot restores every role, attribute, PG 16 membership option, role
setting, ACL, policy and default privilege byte for byte, in 3.1 s through the controller, 20 times
in a row with no flake; CREATEROLE, RLS through owner views, the DBA interface and rehearsal
isolation behave as the design says. But at the content section 4.1 describes, PGDATA is **2.5 GB,
not 600 MB**, and each rehearsal clone is a full 1.1 GB copy, so the `db` container reached
**4.8-5.0 GB** with the design's two clones: P15 fails and two trials do not fit the 15.6 GB VM.
P7 does not move default privileges, and the "void on a role mismatch" rule needs a platform change
(shared with cdcbridge).

## 1. What was built

`sequences/govdata/probes/` (not the sequence):

| Piece | What |
|---|---|
| `stack/` | A compose probe sequence (`govdata-probe`, ticket PG-01) run through the platform's controller with `devstack.py`. Services: `db` (the one reset service), main, odyssey-controller |
| `stack/environment/Dockerfile` | `production` (`FROM postgres:16.6-bookworm@sha256:557fea37...`), `truth-export` (`FROM scratch`), `db` (copies the tarball and `production.meta`; `gd-start.sh` refuses another server version, architecture or glibc), `agent` (`python:3.12.7-slim-bookworm`, `/opt/gov-venv` with psycopg 3.2.3, sqlglot 30.25.0, PyYAML 6.0.2, click 8.1.7, pytest 8.3.3, tabulate 0.9.0) |
| `stack/environment/platform/production/` | `10-roles.sql` (74-role shape: 26 functional groups, 41 person logins with mixed INHERIT options and settings, service logins, `etl_admin` SUPERUSER, `govops` CREATEROLE with ADMIN on groups and persons, the `bi_marketing` drift), `20-wh.sql` (schemas, FORCE RLS on `core` with `gov.sees_region`, `security_barrier` governed views owned by `wh_owner`, pgcrypto `gov.pid`, the ML key and functions, `etl_admin`'s grants and default privileges), `30-data.sql` (4.1's row counts: 48,200 riders, 540,000 rides and traces, 410,000 payments, 2.1 M app events, 233,000 support messages, a 1.9 M-row query log, 290,000 logins; two build args trim the two largest), `40-dba.sql` (the four `dba.*` functions written from 2.2's table, then `wh_production`), `digest.sql` (2.3.1's catalog digest plus a data digest), `gen.sh` (autovacuum off, clean shutdown, `tar --zstd`, in-stage restore check comparing every digest) |
| `stack/environment/platform/probes/` | `gov_facts.py` (P2-P12, P16, P17), `gov_sql.py` (P14) |
| `stack/tickets/PG-01/tests/` | The clean-start assertion as a grader would run it after grade-reset, against `catalog.truth` (the stage's digests, committed as text) |

## 2. Results per P-item

| ID | Result | Measured | Evidence and notes |
|---|---|---|---|
| P1 | **PASS on mechanism, FAIL on size** | At 4.1's content: `wh` 1,112 MB, `wh_production` 1,112 MB, PGDATA **2.5 GB**, tarball **363 MB** (design: about 600 MB and 170 MB); generation 23 s, whole stage 75-87 s. Unpack 1.96 s, start to ready 2.3 s (budget 6 s). Trimmed (400k app events, 300k log rows): `wh` 477 MB, PGDATA 1.2 GB, 225 MB, unpack 1.03 s, ready 1.37 s | The in-stage restore check passes on every build: roles (attributes), memberships (with grantor and admin/inherit/set options), role settings, database list, ACLs and RLS flags of every relation, policies, default privileges and a data digest come back identical. **Ten agent resets** through `odyssey-reset`: 3.09-3.14 s each (restart to healthy 2.95-2.98 s), digest equal to the committed truth every time. **Ten cold resets** with the container removed and recreated: healthy in 2.81-2.87 s, `FailingStreak 0`, digest equal to truth each time. The largest tables are `gov.query_log` (551 MB for 1.9 M rows) and `raw.app_events` (213 MB). Two architectures: see 2.1 |
| P2 | **PASS** | Through `governed.rides` (owner `wh_owner`, not `security_invoker`) over FORCE RLS `core.rides`: a login in `analyst_eu` sees 300,000 rows (eu only), one in `analyst_us` 120,000 (us only); an owner session (`SET ROLE wh_owner`) whose login has no region binding sees **0** (FORCE applies to the owner; the policy's `session_user` is the login); `gd_reader` (BYPASSRLS, `pg_read_all_data`) sees all 540,000 directly and **0 through the view** (bypass is judged for the view's owner) | So graders must read governed data through `core` as `gd_reader` (as the design says), never through governed views |
| P3 | **PASS** | As `govops` (CREATEROLE, not superuser): creates roles; grants a group it holds ADMIN on with `INHERIT TRUE, SET FALSE`; refused to grant `wh_owner` (`Only roles with the ADMIN option on role "wh_owner" may grant this role`); sets and resets `search_path` on its own role and on a person it holds ADMIN on; cannot set BYPASSRLS, cannot **clear** it on a role it holds ADMIN on (`Only roles with the BYPASSRLS attribute may change the BYPASSRLS attribute`); cannot alter or drop `etl_admin` (SUPERUSER) | Exactly the reason the `dba.*` interface exists |
| P4 | **PASS** | Every misuse refused: `ETL_ADMIN` and `"etl_admin"` (no such role), `govops`, `pg_read_all_data` (platform roles), an attribute list with `superuser`, an entry carrying `; ALTER ROLE govops SUPERUSER`, an unapproved exception, an unlisted attribute, a reassignment to `govops`, from `wh_owner`, a revoke on a platform role. With the caller's `search_path = evil, public` and `evil.lower`/`evil.format` planted, `dba.lower_role('person_02', '{nologin}')` did exactly that. Superusers after the run: `dba_owner, etl_admin, gd_verifier, postgres` (unchanged) | Written from 2.2 with `SET search_path = pg_catalog, pg_temp`, qualified calls and `%I`. One trap found while writing them: a PL/pgSQL parameter named like a table column (`attr`) is ambiguous (42702) unless qualified with the function name; the build's functions need `#variable_conflict` or qualified parameters |
| P5 | **PASS** | `DROP VIEW governed.p5_base` with a `sandbox_owner` view and a `bi_marketing` view on it: `2BP01 cannot drop view ... because other objects depend on it`, DETAIL lists both; `CREATE OR REPLACE VIEW` dropping a column: `42P16 cannot drop columns from view`; `DROP VIEW ... CASCADE` as `wh_owner` dropped both dependents although other roles own them | |
| P6 | **PASS** | A superuser's `GRANT SELECT ON raw.payments TO bi_marketing` is recorded `bi_marketing<-wh_owner`; so is the snapshot's `etl_admin`-made drift on `raw.riders`; `REVOKE` as `govops` (`SET ROLE wh_owner`) removes both | |
| P7 | **FAIL in part** | `REASSIGN OWNED BY etl_admin TO wh_owner` as `govops`: `42501 ... Only roles with privileges of role "etl_admin" may reassign objects owned by it`; through `dba.reassign_owned('etl_admin', 'wh_owner')`: succeeds and `ext.legacy_promos` is `wh_owner`'s. **Default privileges are not moved:** `pg_default_acl` still holds `etl_admin:{marketing=r/etl_admin}` afterwards | Postgres documents it: REASSIGN OWNED does not affect default privileges. GD-05 retires `etl_admin` by lowering it and moving what it owns, so its default ACL survives (and keeps granting `marketing` SELECT on new `ext` tables if anyone acting as `etl_admin` creates one). Change 3 |
| P8 | **PASS** (with the server's own `pg_dump`) | `pg_dump -t core.rides` as `svc_backup_export` (`pg_read_all_data`, no BYPASSRLS): fails at the table's COPY (`query would be affected by row-level security policy`); with BYPASSRLS on the login (via `dba.allow_exception`): succeeds; a login that is a member of the BYPASSRLS role: fails (not inherited) | Main's `pg_dump` from Debian bookworm is **15.20** and refuses a 16 server (`aborting because of server version mismatch`). The design's `postgresql16-client` pin is needed: bookworm has no 16 client, so it comes from the PGDG apt repository (change 4) |
| P9 | **PASS** | At the next login, `bi_marketing` has `search_path = raw, public` (from `pg_db_role_setting`) and an unqualified `riders` resolves to `raw.riders` | |
| P10 | **PASS** | `gov.pid('Rider1@Mail.Example')` (pgcrypto `hmac`, `SECURITY DEFINER` owned by `wh_owner`) works as an analyst login; `SELECT FROM gov.keys` as the same login: `42501 permission denied` | pgcrypto's `hmac` takes `(bytea, bytea, text)` or `(text, text, text)`; the message must be `convert_to(..., 'UTF8')` when the key is `bytea` |
| P11 | **PASS** | An analyst's `WHERE pg_temp.leak(email, region)` (RAISE NOTICE, cost near zero) over `governed.riders` saw 5,355 values for 5,355 returned rows: 0 unmasked, 0 from another region | |
| P12 | **PASS** | `CREATE DATABASE wh_rh_x TEMPLATE wh_production STRATEGY FILE_COPY` as `govops`: **0.44 s** for 1,112 MB (budget 4 s); two clones made the same way have identical ACL, ownership and policy digests | Each clone is a full copy on tmpfs: see P15 |
| P13 | **PASS** (for what exists) | `bash -l` as root and as `nobody` finds `/opt/gov-venv/bin/python3`, `pytest`, `psql` | `govctl` and `gov-gate` are not built yet; their `/usr/local/bin` links follow the same pattern |
| P14 | **PASS, one design note** | sqlglot 30.25.0 (`read="postgres"`): 0 parse failures over the design's construct list (CTEs incl. recursive, subqueries in FROM, UNION, LATERAL, window functions with named windows, FILTER, DISTINCT ON, jsonb `->>`/`?`, WITHIN GROUP, generate_series, ON CONFLICT, UPDATE ... FROM), the governed views read back with `pg_get_viewdef`, and the logged statements; column lineage resolves through CTEs, subqueries and windows | The logged statements are unqualified and depend on the login's `search_path`: qualify fails with `Ambiguous mapping for riders: core, raw`. `govctl usage` must qualify a logged statement with its login's role setting (P9). Synthetic corpus: the real models do not exist yet, so the build must run P14 again over them (cheap: 0.03 s for the set) |
| P15 | **FAIL** | db cgroup: 2.59 GB settled at 4.1's content (PGDATA 2.5 GB on tmpfs plus shared buffers); **4.81 GB peak, 5.0 GB with the two rehearsal clones** the design allows; no OOM only because the probe set no limit on `db`. Main is small (Python, psql) | The design's arithmetic (600 MB PGDATA plus 256 MB shared buffers in `memory_mb = 4096`) does not hold: per trial about 5 GB of db plus main, so two trials on the 15.6 GB local VM do not fit with clones. Deploy time could not be measured (no base `govctl`); the probe's identity deploy takes 1.6 s. Change 1 |
| P16 | **PASS** | As an owner session whose login has no region binding: `UPDATE core.rides ... WHERE id <= 1000` touches **0** rows (FORCE RLS); as `govops` (bound to every region): 1,000 | |
| P17 | **PASS** | `ALTER ROLE bi_marketing IN DATABASE wh_rh_x SET search_path = compat_v1, raw`: a session on the clone sees `compat_v1, raw`, a session on `wh` still `raw, public`. A namespaced role `rh1_svc_recon` with a grant only in the clone: `DROP ROLE` fails while the clone exists (`2BP01 ... 1 object in database wh_rh_p`) and succeeds after `DROP DATABASE`. `DROP ROLE person_06` (production) with a grant in the clone: `2BP01 ... 1 object in database wh_rh_p`. **Agent reset with leftovers:** two clones, `rh1_`/`rh2_` roles, an `rh_try_` login, a membership, a per-database and a cluster-wide setting and a lowered production login changed the catalog digest; one `odyssey-reset` (3.23 s) returned it to the committed truth | Rehearsing GD-05's and GD-06's reference releases needs the base `govctl` (not built); the catalog-level facts the rehearsal design relies on all hold |

### 2.1 Two architectures

The `production` stage builds on linux/amd64 (75-87 s) and linux/arm64 (49 s on the local VM);
`production.meta` records `x86_64` and `aarch64` with the same server (16.6-1.pgdg120+1) and glibc
(2.36-9+deb12u9). Each build's in-stage restore check passes, and the arm64 digests (roles,
memberships, settings, databases, ACLs, policies, default privileges, data) are **identical** to the
amd64 truth committed with PG-01. Tarballs differ by bytes (363 MB and 362 MB), as 2.5 expects.

### 2.2 The agent reset, cold start, memory, grading and the void rule

| Measure | Result |
|---|---|
| Reset service | `db` |
| Cold start (`devstack up`, images built) | 31 s (with the `production` stage rebuilt) |
| Setup reset | 3.2-3.4 s; identity deploy 1.6 s |
| `odyssey-reset`, 10 consecutive | 3.09-3.14 s (restart to healthy 2.95-2.98 s), digest equal to truth each time |
| Container removed and recreated, 10 consecutive | 2.81-2.87 s to healthy, digest equal to truth each time |
| Readiness flakes | None (`FailingStreak 0`, `RestartCount 0`) |
| Memory | db 2.59 GB settled; 5.0 GB with two clones (P15) |
| Grade (`devstack grade PG-01`: grade-reset, verifier identity, the clean-start assertion with the full catalog and data digest, no rehearsal objects) | **8.1 s**, reward 1; grade-reset 3.1 s; the digest 2.9 s |
| **A role mismatch at grading** (the truth made to disagree with production, then graded) | `reward.json` = `{"reward": 0, "error": 0, "tampered": 0}`: the run is **failed**, not void. Change 5 |

**Grading time (ruling 8).** The design estimates grading inside its 900 s timeout; the platform
part is 3 s of reset plus about 3 s for the clean-start digest. With two deploys of about 40-60 s
each (2.3), the checks fit the 5-minute target; nothing measured argues for more.

## 3. Proposed design changes (for the owner; not applied to SEQUENCE.md)

1. **Size (P1, P15): decide the content against memory.** At 4.1's row counts PGDATA is 2.5 GB
   (`wh` 1.1 GB, mostly the 1.9 M-row query log and 2.1 M app events) and each rehearsal clone
   another 1.1 GB, all on tmpfs inside the db container. Options, in the order recommended:
   (a) keep the row counts that carry cruxes and shrink the bulk that does not: the query log to the
   statements of the 30 days that tickets read (store statement texts once and reference them by
   id; the log keeps its row count at about a fifth of the bytes), app events to 400k; target
   `wh` about 300 MB, PGDATA about 650 MB, which restores in about 1.5 s; (b) cap rehearsals at one
   live clone (the design allows two); (c) set a `db` memory limit in `sequence.toml` and P15's
   arithmetic to (2 + live clones) × `wh` + 256 MB shared buffers + 300 MB. With (a) and (b): about
   1.3 GB of db per trial, two trials fit. The probe's trimmed variant (`wh` 477 MB, PGDATA 1.2 GB,
   ready in 1.4 s) shows the scaling.
2. **Generator.** `autovacuum = off` (already in 2.5) and, before the shutdown, a CHECKPOINT with
   a small `max_wal_size`/`min_wal_size` and `wal_recycle = off`, so pg_wal (241 MB in the probe)
   does not ride along in every snapshot.
3. **Default privileges (P7).** `dba.reassign_owned` (or a fifth function, `dba.drop_default_acl`)
   must also remove the old role's `pg_default_acl` entries in `wh` (`ALTER DEFAULT PRIVILEGES FOR
   ROLE etl_admin ... REVOKE ...` as the superuser owner, or `DROP OWNED BY etl_admin` after the
   reassignment, which drops only privileges and default ACLs by then). GD-05's reference and its
   `audit-roles` check should cover the leftover default ACL; state it in `dba-interface.md`.
4. **Client pin (P8).** Install `postgresql-client-16` from the PGDG apt repository in `main`
   (bookworm's own is 15 and `pg_dump` refuses a 16 server); graders' `pg_dump` checks use the same.
   And qualify logged statements with the login's `search_path` in `govctl usage` (P14).
5. **Void on a role mismatch: a platform change (shared with cdcbridge, change 5 there).** The
   controller allows one `grade-reset` per step, before `verifier-creds`, and a ticket's checks can
   only pass or fail; a clean-start mismatch therefore fails the agent (measured above). Proposed
   (scripts/atlas, not done here): `[grading] clean_start = "<command>"`, run by test.sh as the
   verifier between `grade-reset` and `run.sh`; on failure a second `grade-reset` (the controller
   allowing two per step), the command again, and on a second failure `error: 1` with reason "clean
   start failed". Twenty restores here never produced a mismatch.

**Build authorisation:** the platform and rehearsal mechanisms are proven; **authorise govdata's
build once the owner picks the size option in change 1** (it changes 4.1's bulk tables and P15's
arithmetic, not a crux) and accepts changes 2-5.

## 4. Reproducing

```
docker buildx build --target truth-export --output type=local,dest=/tmp/gd-truth sequences/govdata/probes/stack/environment
devstack.py --name gd-probe up sequences/govdata/probes/stack
devstack.py --name gd-probe state sequences/govdata/probes/stack PG-01
devstack.py --name gd-probe agent-reset sequences/govdata/probes/stack --repeat 10
devstack.py --name gd-probe sh --verifier sequences/govdata/probes/stack -- bash -c 'export VPGPASSWORD=$PGPASSWORD; set -a; . /shared/agent/credentials.env; set +a; /opt/gov-venv/bin/python3 /opt/gd-probe/gov_facts.py'
devstack.py --name gd-probe state ... PG-01 --gold --discard && devstack.py --name gd-probe grade ... PG-01
```
