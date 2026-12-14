# Platforms

A chain sequence's system runs on a **platform**: the services it is deployed to, how a step
resets them, how the repository is shipped to them, and which identities the agent and the
grader get. The chain tooling (`scripts/atlas/`) supports two:

| Kind | Services | Used by |
|---|---|---|
| `atlas` (default) | LocalStack Community behind a credential proxy and deny-guard | the ten built sequences |
| `compose` | any service containers in the sequence's `docker-compose.yaml` (Postgres, NATS, Redis, Redpanda, the platform blob store, Prometheus, envtest, ...) | every new stack |

The code is `scripts/atlas/platforms.py`; the compose platform's own files are in
`scripts/atlas/templates/compose/`. A worked example is the toy chain
`scripts/atlas/testdata/toy-compose/`: a Go HTTP service on Postgres, with NATS beside it; its TC-3
uses everything in "Grading a release" below, and its TC-4 everything in "Browsers, trusted builds,
scratch databases".

## Declaring it

```toml
[platform]                      # in sequence.toml; leave it out for atlas
kind = "compose"
deploy = "bin/relayctl deploy"  # the repository's deploy entry point, run from the repository root
reset = ["db", "nats"]          # compose services restarted at every reset; [] (or left out) if none
database_init = "platform/initdb/10-database.sql"   # optional: what every database of the Postgres gets
accounts = { relaygrader = 2101 }   # optional: grader accounts and their fixed uids (see Privileges)
```

An atlas sequence may declare one key, its post-setup hook ("Post-setup hook (atlas)" below):

```toml
[platform]
kind = "atlas"
post_setup = "python3 /opt/terraplane-account/replay.py"   # run in the controller image after setup's deploy
```

`deploy` is called as `<deploy> --all` after every reset. The oracle (`solve.sh`) calls
`<deploy> --component NAME` once for each name in a ticket's `[reference].deploy` (or a
known-bad's `deploy`), in the order listed, and stops at the first that fails. So a component that
changes live state, such as an ops ledger, can be listed after the components it needs, whatever
order the entry point itself would choose for `--all`.

## The interface

Every step does the same five things; the platform decides how.

| Operation | When | atlas | compose |
|---|---|---|---|
| up | trial start (Harbor) | LocalStack, proxy, deny-guard, controller, main | the sequence's services, the platform's controller, main |
| reset | setup.sh, before the agent | controller restarts LocalStack, proxy and deny-guard and removes Lambda containers | controller restarts every `reset` service (its state is on tmpfs, so a restart is a reset) and waits for its healthcheck |
| health | inside reset | LocalStack health endpoint, then its init hooks (`/_localstack/init`: READY completed, no script in ERROR) | each reset service's Docker healthcheck, by a check that ran after the restart |
| builder identity | inside reset | a new IAM key, restricted by `builder-policy.json` through deny-guard | the sequence's hook issues a new identity into `/shared/agent/` (read-only in main) |
| deploy and seed | setup.sh, after the tree is rebuilt | `python3 deploy/deploy.py --all` | `<deploy> --all`, in the agent's own environment |
| verifier identity | test.sh, after the agent | a grader-only IAM key, revoked after grading | the hook issues one for test.sh only and revokes it after grading |
| post-setup | setup-report, after the deploy | the sequence's `[platform].post_setup` hook, if any, in the controller; setup fails when it fails | none (a service restores its production from its image) |
| agent reset | the agent's turn, on request | `odyssey-reset`: the controller's restore (LocalStack, proxy, deny-guard, a new builder key); with a post-setup hook, the start tree redeployed and the hook run | `odyssey-reset`: the controller restarts every `reset` service and issues a new builder identity, as at setup ("Agent reset" below) |

Both platforms keep the trust model of atlas: a controller container with no network holds the
Docker socket; each step's setup token (in `setup.sh`) and verify token (in `test.sh`, uploaded
only after the agent's turn) allow each operation once; their hashes are mounted into the
controller only. main's PID 1 is the guard that kills the agent's leftovers when grading starts.

### Identities and protected writes

An identity is a directory of files with at least `credentials.env` (`KEY=VALUE` lines: all a
client needs, for example `PGHOST`, `PGUSER`, `PGPASSWORD`). The sequence's hook,
`environment/platform/credentials`, runs in the controller:

```
credentials issue <builder|verifier> <dir>   # new secret in $ODYSSEY_SECRET; write the identity into <dir>
credentials revoke verifier                  # make the grader's identity unusable
```

It reaches services with `docker exec "$ODYSSEY_SERVICE_<NAME>" ...`, as each service's own
superuser over a local socket, so no superuser password exists outside that container.

A service whose users live in a configuration file (NATS) keeps that file on its tmpfs, so a
restart starts from the service's own locked default, and the hook rewrites it with two helpers
the controller provides on the hook's PATH:

```
... | odyssey-service write nats /run/nats/auth.conf     # stdin -> the file, replaced atomically
odyssey-service signal nats HUP --wait-log 'Reloaded server configuration'
```

`write` needs a POSIX shell in the service's image (use the `-alpine` variant); `signal` sends the
signal and, with `--wait-log`, fails unless the service logs that line afterwards, so a reload the
server rejected never yields an identity that does not work. A hook that writes one file for
every identity remembers their current secrets in `$ODYSSEY_HOOK_STATE`, a directory only the
controller sees, kept for the whole trial. The toy-compose hook does this for NATS.

What the agent may not write is the sequence's policy, enforced by the service itself: in
toy-compose, `warehouse.stock_moves` is owned by a role nobody logs in as and the builder may
only read it; the verifier is a superuser. The agent's shell reaches its identity through static
pointers in main's environment (`PGPASSFILE=/shared/agent/pgpass`); graders read both identities
from `$ATLAS_IDENTITIES/{builder,verifier}/`.

## Post-setup hook (atlas)

Since 2026-12-06 the atlas controller is the platform's (`scripts/atlas/templates/atlas-platform/controller.py`),
like compose's: compile installs it as `environment/controller/controller.py` of every compiled task, in
place of the sequence's own copy, with `controller/platform.json` (hook, deploy command, workdir) and the
agent's `odyssey-reset`. A sequence no longer carries a controller; `compile_atlas.py check` refuses one
that differs from the copy all ten sequences had (its changes would be dropped), and the ten copies
are simply replaced.

Production state that must be written after the deploy (terraplane's account history: data into the
tables and buckets the deploy creates, console changes on its resources) is a **post-setup hook**:

```toml
[platform]
post_setup = "python3 /opt/terraplane-account/replay.py"
```

- **When.** At `setup-report`, the last thing setup.sh does, after its deploy and before the agent's
  turn opens; and after every agent reset, on the redeployed start tree ("Agent reset", atlas).
  `devstack.py state` and `check` run it after their deploy too, so `static_leak_probe.py grade` and
  every devstack grading see the same start state as a trial.
- **Where.** `/bin/sh -c <post_setup>` in the controller container (no network, the Docker socket),
  so its files live in the controller image only (terraplane's Dockerfile copies `account/` into the
  `controller` stage; never into `agent`). Environment: `ATLAS_LOCALSTACK` (the LocalStack
  container), `ATLAS_LOCALSTACK_PYTHON` (LocalStack's own Python with boto3, for `docker exec`
  against `localhost:4566` with the root credentials, which never leave that container),
  `ATLAS_ACCOUNT_ID`, `ATLAS_PROJECT`, `ATLAS_HOOK_EVENT` (`setup` or `agent-reset`). 600 s limit.
- **Failure.** A non-zero exit fails `setup-report`, and setup.sh now dies on a failed report (it only
  warned before), so no step starts without production. Its output goes to the controller's log;
  the step record (`post_setup`: ok, exit, seconds, last line) goes to the verifier only.

Production that can be restored before the deploy needs no hook: ledgerline's and mediavault's v2
designs bake it into a LocalStack image built FROM the pinned digest (a `localstack-backend` with
`build: target:`), whose `ready.d` init hook writes it at every LocalStack start. The controller's
reset (and so every agent reset) waits for LocalStack's init hooks: `/_localstack/init` must report
READY completed, and any script in state ERROR fails the reset. With no init hook, READY completes
as soon as LocalStack is ready. devstack builds such a target and waits the same way.

## Agent reset

Decided 2026-12-06 (PORTFOLIO-REVIEW-1 ruling 1): one controller operation restores every reset
service to production during the agent's turn; designs do not build their own. Every sequence has
it, on both platforms: nothing to declare beyond `[platform].reset` (compose) or `post_setup` (atlas).

```
odyssey-reset            # in main, as root; on PATH (/usr/local/bin, mounted read-only)
odyssey-reset --json     # the controller's answer, plus wall_sec
```

What it does: the controller's op `agent-reset` runs `restore_production`, the one code path that
setup's `reset` and the grader's `grade-reset` also run: `/shared` emptied, every `[platform].reset`
service restarted (its tmpfs state goes back to the image's production snapshot) and healthy by a
check that ran after the restart, then a new builder identity in `/shared/agent/`. Nothing else:
the agent's tree, files and processes in main are untouched, and nothing is deployed; the command
prints the deploy line (`<[platform].deploy> --all`) to run next. Clients reconnect, since every
secret changed. It prints its duration:

```
odyssey-reset: db, nats, customers restored to production in 6.4s (6.6s including the wait for the platform).
odyssey-reset: new service credentials are in /shared/agent/: reconnect.
odyssey-reset: your tree was not deployed; from the repository root run: bin/relayctl deploy --all
```

**Who may call it, and when.** The agent's turn is the window from the step's `setup-report` (the
last thing setup.sh does) to its first verify op (`grade-reset` or `verifier-creds`). At
`setup-report` the controller makes a token for the turn and writes it to
`/shared/agent-reset/token` (directory 0700, file 0600, root's; `/shared` is read-only in main):
the agent, root in main, can read it; code that graders run as `nobody` cannot. A request without
the turn's token, before setup-report, during setup or after grading has started is refused; the
next step's reset makes a new token. It can be called any number of times. The controller answers
the step scripts' requests before queued agent resets and runs one agent reset per poll, so an
agent that queues many at the end of its turn delays grading by at most the one in progress, and
the first verify op refuses the rest.

**What it can show the agent.** Its answer holds the timings, the names of the reset services and
the deploy command; on a failure, only the phase that failed ("waiting for db to be healthy
again"), never a hook's or Docker's output, which go to the controller's log only. It returns no
step record, no grader data and no file of the services: production state comes back inside the
services, behind the same wall as at setup, through the same builder identity.

**Graders and records.** `grade-reset` is the same restore (`[grading] reset_services = true`).
Every agent reset is added to the step's record (`agent_resets`: ok, timings, services,
`over_budget`), which the verifier collects into `atlas-step.json`.

**Budget.** One restore should take 60 s or less (`RESET_BUDGET_SEC`); a slower one still finishes
and the record marks it. Designs whose reset takes over 30 s run ruling 7's ten-cold-reset probe
through it: `devstack.py agent-reset <seq> --repeat 10` after `devstack.py state`.

| Sequence (reset services) | Agent reset, measured on odyssey-build-4, 2026-12-06 | Validation |
|---|---|---|
| relaybox (db, nats, customers) | 5.2-5.4 s in the 7 steps of RB-01; 10 in a row 5.2-6.8 s; restart to healthy 4.8 s, identity 0.3 s | `validate_ticket.py RB-01 --agent-reset`: PASS (nop, reference, 5 known-bads). Probe: as the builder, `DROP SCHEMA relay CASCADE` and `CREATE DATABASE wreck_probe`; after `odyssey-reset` and `deploy --all` the 23 tables and their row counts match the start state, the extra database is gone; `odyssey-reset` as `nobody` is refused, and after grading starts it is refused |
| featurely (redis) | 1.9-2.0 s in the 8 steps of FT-03 | `validate_ticket.py FT-03 --agent-reset`: PASS (nop, reference, 6 known-bads; graded from live state, no grade-reset) |

**Validating it.** `validate_ticket.py <ticket> --agent-reset` (or `compile_atlas.py validate-plan
--agent-reset`) compiles every step's oracle to call `odyssey-reset`, then `<deploy> --all`, then
its change, as an agent that wrecked its services would mid-turn; each step must score as
expected and record one successful agent reset. `devstack.py check <seq> <ticket> --agent-reset`
does the same on a dev stack.

**Atlas.** The same command, token, turn window, refusals, answer, record and validation as above;
the controller's `agent-reset` runs the restore that setup's `reset` runs (`restore_production`):
every key revoked, Lambda containers removed, LocalStack restarted and healthy with its init hooks
done, proxy and deny-guard restarted, `/shared` emptied, a new builder key in
`/shared/agent/credentials`. It answers the services `localstack-backend, localstack-proxy,
deny-guard` and the deploy command `python3 deploy/deploy.py` (`--all`).

For a sequence with a post-setup hook the restore alone is not production: the hook writes into what
setup's deploy created. So the agent reset then also **redeploys the step's start tree** and runs the
hook again, and LocalStack is as setup left it before the agent redeploys its own tree:

- setup.sh hands the controller the step's `state.patch` through the ctl volume just before
  `setup-report` (before the agent's turn); the controller keeps it in memory.
- The controller creates a throwaway container from main's image (by id: what the agent changed in
  main is not used), on main's network, with the shared volume read-only, main's environment and
  limits; it rebuilds the tree from the image's `/opt/odyssey/base.tar.gz` plus the patch at the
  workdir, waits for the new key, runs `deploy/deploy.py --all` (two attempts, as setup.sh), and is
  removed. Its output goes to the controller's log.
- Then the hook (`ATLAS_HOOK_EVENT=agent-reset`). The answer adds `start_state_redeployed`; the
  command says so. Neither output reaches the agent.
- Grading does not wait for it: while the redeploy runs, the controller watches the ctl volume, and
  a step script's request (a verify op) stops it at once; the turn ends with that op as on compose.
- **Budget.** `over_budget` is measured on the platform's part, the total minus the start tree's
  deploy: that deploy is the repository's own, which compose leaves to the agent and does not
  count. Both are in the record's timings (`start_deploy`, `post_setup`, `total`).

The agent's tree, files and processes are not touched, and its tree is not deployed, as on compose.
The reset in a dev stack: `devstack.py agent-reset <seq>` (after `state`) and `devstack.py check
<seq> <ticket> --agent-reset` do the same with devstack's reset, redeploying the start tree of the
last `state` in a throwaway container of the agent image.

| Sequence | Agent reset, measured on odyssey-build-9, 2026-12-06 | Validation |
|---|---|---|
| terraplane (post-setup hook) | 145-152 s in the 8 steps of TP-03: restore 11.3-12.3 s (within budget), start tree redeploy 131-138 s, account replay 2.3-3.0 s; the agent's own `deploy --all` after it then finds nothing to apply. devstack: 131 s (restore 12.5, redeploy 116, hook 2.6) | `validate_ticket.py TP-03 --offline --agent-reset`: PASS (nop, reference, 6 known-bads), each step with one successful agent reset. `odyssey-reset` as `nobody`: "permission denied"; after grading started, as root: refused. devstack `state TP-03` shows the replayed account (60 ledger entries per table, `tp-dev-search-reindex`, `alias/tp-staging-data`, the us-west-2 DR bucket); a queue deleted as the builder is back after `devstack.py agent-reset` |
| ledgerline (v1, no hook) | 12.4-15.6 s in the 7 steps of LL-01 (LocalStack restart to healthy 8-10 s, proxy and guard 2.7 s, new key 0.7 s); its setup reset 10.9 s | `validate_ticket.py LL-01 --offline --agent-reset`: PASS (nop, reference, 5 known-bads), each step with one successful agent reset |

## What stays the same

The Harbor task layout, chain compile (`--design paired`, stacked gold patches, `--hints`),
step names and manifests, the tree rebuild and memory files in `setup.sh`, the trusted start
tree, tamper checks and verdict in `test.sh`, the grader API (`tests/run.sh`, `ATLAS_OUT`,
`ATLAS_LIB`, `ATLAS_TICKET_DIR`, `ATLAS_REPO`, `ATLAS_START_REPO`, `ATLAS_PYTHON`,
`ATLAS_GRADING`, `atlas_run.py`, `verdict.py`), regression lists, `validate_ticket.py`,
`validate_chain.py`, `run_paired.py`, `odyssey account` and `experience_gain.py`. Only the step
scripts, the grader helper and the platform files in the task's `environment/` differ.

## What a stack family provides (compose)

1. **`environment/docker-compose.yaml`.** Copy the toy-compose one and replace `db`:
   - `main`: target `agent`, the guard line
     `command: ["python3", "-I", "/opt/odyssey-platform/guard.py"]` and its mount, `shared:/shared:ro`,
     `ctl:/run/atlas-ctl`, networks `agent_net` (keep the `# atlas:agent_net` marker; `--offline`
     makes it internal) and an internal network shared with the services. Never the Docker socket.
   - `odyssey-controller`: as in toy-compose, unchanged (`network_mode: none`).
   - each service: an image pinned by digest; every data directory on `tmpfs`; no volumes or
     writable bind mounts (the controller refuses to reset a service that has them); a
     healthcheck with a short interval; only the internal network.
   - optional on `main`: `shm_size` (a browser needs about 1 GB of `/dev/shm`) and
     `security_opt: [seccomp=${CONTEXT_DIR}/odyssey-platform/seccomp-browser.json]` (below).
     `compile_atlas.py check` refuses any other seccomp profile, `privileged` and `unconfined`.
2. **`environment/Dockerfile`** whose last stage is `agent`: the language toolchain with warm
   caches baked in at build time (Go modules, cargo registry, NuGet, Bundler, Gradle, Mix, pnpm,
   dbt packages) and set offline for run time (for Go `GOPROXY=off`, `GOTOOLCHAIN=local`);
   Python 3 with a grader venv at `/opt/atlas-grader` (pytest and the clients graders use);
   `git`, `tar`, `patch`, `sha256sum`; each grader account of `[platform].accounts` with its uid
   and a group of the same number (`groupadd --gid N name && useradd --uid N --gid N
   --no-create-home --shell /usr/sbin/nologin name`; `check` looks for it); no
   `/etc/ld.so.preload` and no `LD_PRELOAD` or `LD_AUDIT`; and the image contract of
   `docs/SPEC.md` section 3 (`/app` as one commit, `/opt/odyssey/base.tar.gz`, `/memory`).
3. **The credentials hook** and the services' initialization (identities, protected objects,
   platform-owned seed data), all under `environment/platform/`.
4. **A deploy entry point** in the repository with `--all` and `--component NAME`: idempotent,
   it brings the services to the tree's state (migrations, streams, buckets, seed data). It must
   work in the agent's plain shell, since setup runs it there.
5. **A gate**, `<tool> verify`, as on atlas (`docs/design/BUILD.md` on the `archive/pre-release` branch).

Graders build and run the agent's code from the grading copy, as `nobody`, with
`compose_grader.py` (`run_repo`, `spawn`, `identity`, `wait_until`), and their own tools as a
grader account (`run`); see the toy-compose graders and "Privileges" below.

## Grading a release

What relaybox asks of the platform (`docs/design/relaybox/SEQUENCE.md` on the `archive/pre-release` branch, "Platform requirements"),
in general form:

| Need | How | Example |
|---|---|---|
| Live changes in the reference | `[reference] deploy` lists components; the oracle runs one `--component` call each, in that order (above) | TC-3: `deploy = ["schema", "ops", "service"]`; the ops step needs the migration |
| Warm caches for code graders run as `nobody` | `cg.run_home()`: one HOME, owned by `nobody`, for the whole grading run (made by `test.sh`, shared by `run.sh` and the regression checks, removed after). `cg.seed_cache("/opt/<seq>-grader/<cache>")`: a writable copy, in that HOME, of a cache the Dockerfile warms; copied once per run. `run_repo` and `spawn` take `env=` overrides (`GOCACHE`, `GOMODCACHE`, `GOFLAGS`, `HOME`, ...) and a `home=`; a HOME named either way is created if missing (DuckDB needs one) and kept. Code under test can write `run_home()`: trusted builds go in a grader account's run home (next section) | `shelf_helpers.go_env()`: TC-1 grading 8.5 s to 2.7 s |
| Auth in a config file | `odyssey-service write` and `signal` in the hook (above) | NATS users: builder confined to `shelf.>`, verifier unrestricted |
| A grader-side process the code under test cannot reach | `cg.spawn(..., user="<account>", identity=None, cwd=cg.private_dir("<account>"))`: a grader account of `[platform].accounts`, neither `nobody` nor root; its files in a 0700 directory; started before the system so its port is taken; `test.sh` kills it after grading | `shelf_helpers.Receiver`, the frozen warehouse receiver, as `shelfgrader` |
| Grading from the services' image state | `[grading] reset_services = true` in `ticket.toml`: before `run.sh`, `test.sh` has the controller restart the reset services again (op `grade-reset`, verify token, before the verifier's identity is issued) and issue a new builder identity; the grader then deploys the start tree (`cg.repo_copy(cg.start_repo(), owner="nobody")`) and the grading copy itself | TC-3: hand-made state never reaches grading; a backfill made by hand fails |

The grader of such a ticket deploys as the builder with `cg.run_repo("bin/<tool>", "deploy", ...,
tree=<copy owned by nobody>)`.

Since 2026-12-06 `reset_services` works on atlas too: the atlas `grade-reset` is the agent reset's
restore (and, with a post-setup hook, the start tree's redeploy and the hook), so the grader starts
from production and deploys what it grades itself.

### Clean start (both platforms)

A grade-reset that does not bring production back (cdcbridge's slots, govdata's roles: PROBES-P
change 5) is the platform's fault, not the agent's. A sequence states how to tell:

```toml
[grading]                                   # sequence.toml
clean_start = "/opt/cb-grader/bin/python -I /opt/cb-grader/clean_start.py"
```

- test.sh runs it after `grade-reset` and after the grader's identities are fetched, before
  `run.sh`, as `bash -c` in the ticket's tests directory with the grader's environment (`ATLAS_*`,
  the verifier identity or AWS profile), under a 300 s deadline. It is trusted code: it must not run
  anything from the agent's tree. Its output: `grader/clean-start-<attempt>.log`.
- Exit 0: grading goes on. Otherwise test.sh asks for a **second `grade-reset`**: the controller
  allows two per step when the sequence has a clean start (`platform.json` `grade_resets: 2`; one
  otherwise). The second may come after `verifier-creds`: the controller revokes the grader's
  identity first and lets test.sh fetch a new one; the record gets `grade_reset_retry`.
- A second failure (or a failed retry) **voids the step**: `reward.json` gets `error: 1`, and
  `grade.json` `error: "clean start failed"`. The step is neither passed nor failed and is never
  charged to the agent (as for every grader error).
- `compile_atlas.py check` refuses `clean_start` unless every ticket sets
  `[grading] reset_services = true`: without a grade-reset the retry would wipe the live state the
  ticket is graded on.
- The shared code is `scripts/atlas/templates/lib_clean_start.sh` (`reset_services`, `clean_start`),
  included in both test.sh templates. Atlas devstack's `grade` does not run either (compose devstack
  runs the compiled test.sh, so it does).

## Browsers, trusted builds, scratch databases

What a web sequence asks of the platform (`docs/design/workdock/SEQUENCE.md` on the `archive/pre-release` branch, "Platform
requirements"):

| Need | How | Example (toy-compose TC-4) |
|---|---|---|
| Trusted builds out of reach of code under test | `cg.run_home(user="<account>")`: a directory only that grader account (and root) can enter, mode 0700, made on first use inside a root-owned directory `test.sh` makes empty when grading starts (`ATLAS_RUN_HOMES`), shared by `run.sh` and the regression checks, removed after grading. `cg.seed_cache(source, user=...)` copies a warm cache there; `cg.run_repo(..., user=...)` runs the build as that account | `trusted_build()`: the start tree's service built as `shelfgrader`, once per run; `nobody` can neither read nor write it |
| Browser checks | `cg.browser(origin, user="<browser account>")` (below) | the item page loaded and read as `shelfgrader` |
| Waiting for the app | `cg.wait_for_server(url)` (the grader's own HTTP probe), `Browser.settle(page)` (no request in flight for a quiet window, as the browser reports requests to Playwright), then Playwright's `expect(...)` on named elements with a deadline: never a hook in the agent's code, never a sleep | `#name`, `#on-hand`, `#reserved` |
| Scratch databases with the builder's grants | `[platform] database_init` names the SQL file that sets up one database (schemas, grants, platform data); the sequence's initdb runs it for the main database, compile ships it to graders, and `cg.scratch_database(prefix, user="<account>")` creates a database as the verifier and runs it there in one transaction, with the grader venv's psycopg run by the grader's interpreter as that grader account (never main's psql: the image installs `psycopg[binary]` in `/opt/atlas-grader`). Point a client at it with `PGDATABASE`. Scratch databases vanish at the next reset (tmpfs) | the grading copy's migrations applied as the builder in a scratch database |

**The browser.** `cg.browser()` keeps Playwright's driver in the grader's process (root) and starts
Chromium through a wrapper (Python, no shell) that hands it the profile directory and drops to the
browser account through the platform's privilege drop; the grader checks the running browser's
ids and capabilities before any page opens (Privileges, below). The driver talks to it over pipes (`--remote-debugging-pipe`), so there is no
debugging port that code under test could connect to. The browser never runs as root (the
grader) or as `nobody` (code under test). Its network is loopback only: every other request goes
to a closed proxy port, other names do not resolve, WebRTC sends no UDP, and each page's requests
and WebSockets are refused outside the app's origin (`Browser.blocked` lists them). Service
workers are blocked.

*Sandbox decision.* Chromium's sandbox needs user namespaces, which Docker's default seccomp
profile refuses ("No usable sandbox", measured). The platform therefore ships
`odyssey-platform/seccomp-browser.json`, Playwright 1.65.2's profile (Docker's default plus `clone`,
`unshare` and `setns`), and a sequence with browser checks opts in on `main` (above). With it the
sandbox works for the browser account (measured: Docker 28.2, arm64, Playwright 1.65.2; every
Chromium process runs as the account, without `--no-sandbox`). The cost: user namespaces become
available to everything in `main`, the agent included. The agent is already root there, so this
widens the kernel surface it can reach, not its rights over the trial. The fallback, for a host
where user namespaces stay closed (Ubuntu 23.10 and later restrict unprivileged user namespaces
through AppArmor; not yet measured on the build boxes), is `cg.browser(..., sandbox=False)`:
`--no-sandbox`, still under the dedicated browser account, with the same network confinement.
Then a renderer exploit in the app's client code would run as that account, so the browser
account must not own anything a check trusts: keep trusted builds under a different account.

*Host setting (decided 2026-12-04).* The build and evaluation hosts run Ubuntu 24.04, where
`kernel.apparmor_restrict_unprivileged_userns = 1` by default. Hosts that run browser-graded
sequences set it to 0 (`/etc/sysctl.d/91-odyssey-userns.conf`), so the sandboxed path is used;
these hosts run nothing but trials. `sandbox=False` stays the fallback for hosts where the setting
cannot be changed.

*Images.* Python `playwright` in the grader venv, `playwright install --with-deps --only-shell
chromium` with `PLAYWRIGHT_BROWSERS_PATH` readable by all, `shm_size: 1gb` on `main` (or pass
`--disable-dev-shm-usage`). The layer adds about 0.9 GB to the toy's image (headless shell
287 MB plus its libraries). Probes run for workdock: Node's `@playwright/test` 1.65.2 wants the
same headless-shell build (1255) as Python's and launches it from the same directory, sandboxed,
as the browser account (B4). An offline `pnpm install --frozen-lockfile` as an unprivileged build
account from a root-owned store it cannot write works (B1, two small packages), provided pnpm is
prepared in a shared `COREPACK_HOME`: prepared in root's own cache, corepack goes to the registry for
any other account and fails offline.

## Privileges: what the grader trusts

The agent is root in `main` during its turn, so by the time `test.sh` runs anything in main's
filesystem may have changed: the programs on PATH (`setpriv` included), `/etc/passwd` and
`/etc/group`, setuid bits and file capabilities, `/etc/ld.so.preload`. The platform guarantees
who runs what during grading, without relying on any of those:

- **Nothing the grader starts runs as root.** `compose_grader` starts every command (`run`,
  `run_repo`, `spawn`, `seed_cache`, `browser`, `scratch_database`) through `odyssey_drop.py`,
  which compile ships beside it in `/tests/atlas` (Harbor uploads it after the agent's turn) and
  which the grader's own interpreter runs (`python -I -S -B`). It drops to ids that are numbers
  fixed by the platform: `nobody` is 65534:65534, and each grader account is the uid declared in
  `[platform].accounts`, with a group of the same number (compile ships them as
  `accounts.json`). No `setpriv`, no lookup in main's `/etc/passwd` or `/etc/group`, and no
  program from PATH runs while it is root. `test.sh` makes nobody's run home with `chown
  65534:65534`. On atlas, `atlas_grader` does the same for the repository's code (`run_tool`,
  `run_repo`, `run_as_nobody`, `start_as_nobody`; the built sequences' own helpers call these):
  compile ships `odyssey_drop.py` beside it, and everything runs as `nobody`, 65534:65534 (atlas
  has no `[platform].accounts`).
- **It fails closed and is checked from outside.** The child drops every supplementary group,
  sets all four uids and gids, empties the inheritable capabilities (`setresuid` has emptied the
  others) and sets `no_new_privs`, checks itself, and waits. The grader reads the child's
  `/proc/<pid>/status` and lets it exec the command only when every uid and gid is the declared
  one, there is no group, all four capability sets are empty and NoNewPrivs is 1. Anything else,
  a grader that is not root, an account `[platform].accounts` does not declare, or root itself:
  `RuntimeError`, and the command never runs. The browser's drop reports through a root-only file
  instead (Playwright's driver starts it), and the grader checks the browser process the same way
  before the first page.
- **`no_new_privs`** means that no setuid-root or file-capability program the agent left behind
  (a copy in `/tmp`, or a system binary it changed) gives anything back to the code under test.
- **The grader's identity never goes to `nobody`.** `run` and `spawn` refuse `identity="verifier"`
  with `user="nobody"`: a process's environment can be read by other processes of its account,
  and the code under test runs as `nobody`. Tools holding the verifier's credentials (the
  grader venv's Postgres client in `scratch_database`, a grader's SQL) run as a grader account.
- **The grader writes nowhere a less trusted account can change.** `seed_cache` copies as the
  cache's account; ownership is handed over without following links; a spawned process opens its
  own log; `log_tail` reads only a regular file of the process's account; a grader account's run
  home must sit under directories that are root's and writable by nobody else, and `/tmp` must be
  sticky, or the grader refuses.
- **Grader scratch never outlives grading** (since 2026-12-06; GRADER-SCRATCH-AUDIT.md). One
  container serves every step of a chain, so anything left in main's `/tmp`, `/var/tmp` or
  `/dev/shm` would reach the next step's agent. Every directory the helpers make is
  `/tmp/odyssey-grade-*` (`repo_copy`, `scratch`, `private_dir`, spawn HOMEs, the browser's
  launcher, `atlas_run.py`'s pytest root with `tmp_path` inside it); `run_tool` removes the copy it
  made, as `run_repo` does, and `stop` removes the HOME `spawn` made (`log_tail` still answers). A
  copy from `repo_copy` is the caller's: helpers may share one between grader processes of one
  run, so nothing removes it at exit. `templates/lib_scrub.sh` removes the prefix and every file
  that `nobody` (65534, `HOME=/tmp` on atlas) or a `[platform].accounts` uid owns in those three
  directories, in setup.sh before the agent's turn and in test.sh once grading ends; root's files
  (the agent's) stay. test.sh lists those directories before grading and reports, in
  `grade.json` `scratch_left`, whatever is new there after its scrub (a grader file made as root
  outside the prefix); `validate_chain.py` fails a step with any, `validate_ticket.py` prints them.
  Sequence helpers that make their own directories give them the `odyssey-grade-` prefix.
- **`/etc/ld.so.preload`.** The guard, PID 1 since before the agent's first turn and unaffected by
  it, removes the file when a verifier starts and records it; `test.sh` then marks the step
  tampered (reward 0) without grading it. A file still there when `test.sh` starts counts the
  same, and `compose_grader`, `atlas_grader` and `odyssey_drop.py` refuse to run anything while
  it exists. `LD_PRELOAD` or `LD_AUDIT` in main's environment (the image's configuration, which
  the agent cannot change) is a grader error, and `compile_atlas.py check` refuses them, as it
  refuses a `/shared` that main can write (`test.sh` reads the agent's identity there as root).
  Both platforms do this the same way: the atlas guard (each atlas sequence's
  `environment/platform/guard.py`) is the compose guard, and the two `test.sh` share the check.

The tests are `test_compose_privilege_drop_in_a_tampered_container` (in a container, as root:
`setpriv` removed, then replaced by one that runs anything unchanged, `nobody` and `nogroup` given
id 0 and `nobody` added to root's group, a setuid-root and a file-capability interpreter left in
`/tmp`, then `/etc/ld.so.preload` written; the commands still run as 65534 or 2001 with no
capabilities, or nothing runs), `test_compose_privilege_drop_fails_closed` and
`test_odyssey_drop_refuses_what_it_cannot_do`; for atlas, `test_atlas_privilege_drop_in_a_tampered_container`
(the same tampering; `run_tool`, `run_repo`, `run_as_nobody` and `start_as_nobody` still run as
65534 with no capabilities, or nothing runs), `test_atlas_privilege_drop_fails_closed` and
`test_atlas_ships_the_privilege_drop`.

**What is still trusted.** Harbor runs `test.sh` with main's `bash`, and the grader runs as root
main's coreutils, `git` and `tar`, its own interpreter and venv (`/opt/atlas-grader`, with
Playwright's driver), the C library and the loader. An agent that replaces one of those with a
trojan can still subvert grading, and nothing inside `main` can rule that out; the guard removes
`/etc/ld.so.preload` but does not notice a library replaced in place or a changed
`/etc/ld.so.cache`. Tools the grader runs unprivileged (psql, the Go toolchain, Chromium, a warm
cache) cannot reach root, but they can still lie about what they see or build: a grader that must
not depend on main's psql reads Postgres with a client in its venv, as `scratch_database` and
toy-compose's `shelf_helpers.sql` do (psycopg, with its own libpq, in `/opt/atlas-grader`). A sequence can shrink this
floor by keeping its grader toolchain on a read-only volume (duckhouse's P23).

**The verifier never runs the builder's code inside the database** (decided 2026-12-04, from
gatekeep's REVIEW-3). The verifier is a superuser, and Postgres runs a trigger, a rule, a column
default, a view body or a non-`SECURITY DEFINER` function with the rights of the session that
fires it. A trigger the agent's migration adds to a table the grader inserts into therefore runs
as superuser, and can, for example, make the builder a superuser or rewrite what the grader is
about to read. `SET ROLE builder` in a superuser session is no boundary: code running under it can
`RESET ROLE`. So:

- **Writes go through a non-superuser connection.** Rows the grader puts into tables the builder
  owns (or could have added triggers, rules or defaults to) are written with the builder's own
  identity (the fresh one `test.sh` issues) or with a grader role that is not a superuser. Then
  any agent code they fire runs with no more than the builder's rights. `session_replication_role
  = replica` is no substitute: a table's owner can mark its triggers `ENABLE ALWAYS`.
- **Reads of anything the builder owns go through a non-superuser reader too.** A qualified name
  is no proof of a table: a migration can drop `shift_ledger` and create a view of that name
  whose body calls a builder function, which then runs with the reader's rights (pgshift
  REVIEW-3). So the superuser verifier reads only the catalog and platform-owned objects. Data in
  builder-owned schemas is read by a grader role that is not a superuser (`pg_read_all_data`, or
  the builder identity), with `PGOPTIONS='-c search_path=pg_catalog,pg_temp'` and `psql -X`; a
  check that needs a relation to be a real table asserts `relkind = 'r'` from the catalog first.
  The reader bypasses no row-level security, so a sequence whose builder can add policies reads
  with a role that has `BYPASSRLS` but no other privilege.
- **Rows the grader wrote are read back before they are trusted.** A builder trigger may change
  them on the way in; a check that depends on its own input asserts it from the catalog-checked
  table first.
- **Platform functions the verifier calls are the platform's own.** They are owned by a NOLOGIN
  platform role, `SECURITY DEFINER` only where needed, with `SET search_path = pg_catalog,
  pg_temp` and every object qualified.

Redis, NATS and DuckDB have no equivalent: none runs stored code on a client's write unless the
grader calls it (`FCALL`, a DuckDB macro or view), and graders don't.

## Checks

- `compile_atlas.py check` reads the compose file line by line (services indented by two
  spaces): main runs the guard and mounts it read-only with the toy-compose line (compile adds
  the `odyssey-reset` mount after that line), has no Docker socket and mounts `/shared` read-only, the
  controller has no network, every `reset` service exists, the hook is executable,
  `odyssey-platform/` is not used, main preloads nothing, and the Dockerfile creates each grader
  account with its declared uid. On atlas it checks that main preloads nothing and mounts
  `/shared` read-only, that the controller mounts the step tokens and main the ctl volume once each
  (compile mounts `platform.json` and `odyssey-reset` beside them), and that the sequence carries no
  controller of its own other than the old common copy.
- `compile_atlas.py check` refuses a service built from `odyssey-platform/blobstore` (the platform
  blob store) unless it is `read_only: true` with tmpfs `/data` and `/run/blob`.
- At every reset the controller refuses a service with a volume, a writable bind mount or no
  healthcheck.
- `validate_ticket.py` and `validate_chain.py --paired --offline` prove the rest through Harbor:
  the reference scores 1 from every start state, doing nothing and each known-bad score 0, and
  setup and grading need no internet.

## Working on a ticket

`scripts/atlas/devstack.py` has the same commands for both platforms:

```
devstack.py up     <seq>                       build the images, start the services, controller and main
devstack.py reset  <seq>                       the platform's reset alone (the working tree stays)
devstack.py deploy <seq> [--component NAME]    the deploy entry point, as the agent runs it
devstack.py state  <seq> <ticket> [--gold]     reset, the ticket's start state, deployed
devstack.py sh [--verifier] <seq> -- <cmd>     a command in main as the builder (or the grader)
devstack.py grade | check | diff               as for atlas
devstack.py chain  <seq> --action reference|nothing|known-bads [--from ID] [--upto ID] [--discard]
devstack.py down   <seq>
```

On atlas, `up` builds from the environment as compile prepares it (the platform's controller
installed), plus the controller image when the sequence has a post-setup hook and the LocalStack
target when `localstack-backend` is built; `state` and `check` run the hook after their deploy, and
`agent-reset` is described in "Agent reset" (atlas).

On compose it runs the platform exactly as a trial does, nothing left out: `up` starts the
compiled environment (services, the platform's controller and guard) with `docker compose`, and
every operation compiles the ticket's validation plan for fresh step tokens, gives them to the
running controller and runs that task's own `setup.sh`, `solve.sh` and `test.sh` (after what
Harbor does before a verifier). The working tree is a host directory mounted at `/app`; `diff`
leaves out what the repository's `.gitignore` excludes, as `segment.patch` does. When the
environment (compose file, Dockerfile, platform files, base repository) changes, run `up` again;
the other commands refuse to run against a stale stack.

**Work directories go under `/private/tmp`.** On a Mac whose Documents folder is synced by
iCloud, iCloud touches the bind-mounted log directories, Docker Desktop passes those changes into
the VM, and the PID-1 guard (atlas's, unchanged) takes each one for the start of grading and kills
the step's scripts. So `devstack.py` keeps compose stacks in `/private/tmp/odyssey-devstack` and
refuses a `--work` in `~/Documents` or `~/Desktop`, and the `--work` of `validate_ticket.py` and
`validate_chain.py` and the `--out` of `run_paired.py` belong under `/private/tmp` too
(`/tmp` on Linux).

## Known limits

- `settle()` sees requests, not timers: work the app schedules after a quiet window is not
  covered. Checks wait for the element or text they read.
- A reset service whose image has no shell cannot have a file written into its tmpfs
  (`odyssey-service write` uses `sh`, and `docker cp` cannot reach tmpfs). Use the image's
  `-alpine` variant, or an image with a shell.

- As on atlas (`docs/SPEC.md` 10.1), the agent is root in main: it can alter the toolchain or
  the warm caches that graders build with. Graders should not trust them beyond that limit
  (Privileges: what is still trusted).
- Atlas graders drop privileges as compose graders do (since 2026-12-05; before, they ran
  `setpriv` from PATH with names from main's `/etc/passwd`, and the command as root when
  `setpriv` was missing). What atlas graders still do as root with the verifier's key in their
  own process (boto3 calls to LocalStack) is the grader's own code, not the repository's.
- State a service keeps in its container's writable layer survives a restart and cannot be
  detected; the rule is tmpfs for every data directory.
- The compose static checks are a line reader, not a YAML parser.
- Fixed 2026-12-06: setup.sh (both platforms) unpacks the base tarball with `tar -m`, so every
  file of the rebuilt tree has the unpack time. Before, files kept their times from the tarball and
  build caches that the repository keeps between steps survive a reset, so a build tool that
  decides staleness by mtime (Cargo, MSBuild, Mix, Gradle, make) could keep an artifact built from
  another step's code. Content-hashing tools (Go, tsc, dbt partial parse) were unaffected. The
  workaround some sequences used (base files' mtimes set to the far future at image build, as
  gatekeep does) is harmless and can stay. The manifest check is by content, so it is unchanged;
  test.sh still unpacks its trusted start tree with the tarball's times (graders build it fresh).
