# schedgrid: platform probes (P-list), 2026-12-06

PORTFOLIO-REVIEW-1 ruling 10 requires the P-list (SEQUENCE.md section 3) to be probed on a box
before the build is authorised; ruling 5 makes the platform blob store (`odyssey-blobstore`,
PLATFORM-BLOBSTORE.md) schedgrid's `blob` service, and schedgrid is its first user. Run on
**odyssey-build-4** (amd64), as the coordinator asked once the store was built (box 5); the arm64
half of P4 on an arm64 Docker host.

**Verdict: buildable.** P1-P8 hold (P3 with PB5's arm64 half taken from box 5 and P4's real arm64
build); P10 holds as root but the probe image showed a uv trap that hides Python 3.12 from `nobody`;
P11 holds for minio-go and raw requests but not for minio-py, which the design already makes
optional. P9 (the fleet's determinism) concerns code that does not exist yet and is the sequence's
own invariant; it cannot be probed before the build. Resets of the three services through the
controller take 2.2 s (6.7 s when the fleet does not exit on SIGTERM; design: about 7 s), with no
flake in 20 resets. Four small design notes (section 3), none touching a crux.

## 1. What was built

`sequences/schedgrid/probes/` (not the sequence):

| Piece | What |
|---|---|
| `stack/` | A compose probe sequence (`schedgrid-probe`, ticket PS-01) run through the platform's controller with `devstack.py`; `[platform].reset = ["db", "blob", "fleet"]` as in the design |
| `stack/environment/platform/blobstore/` | A pinned copy of `scripts/atlas/templates/compose/odyssey-platform/blobstore/` (source md5 in `stack/BLOBSTORE_SOURCE.md5`), built as PLATFORM-BLOBSTORE section 5 says (`golang:1.22.12-alpine`, standard library, `GOPROXY=off`; `blob` target on `alpine:3.20.3`, uid 65532, `read_only`, tmpfs `/data` and `/run/blob`, healthcheck `blobstore health` with `start_period 10s`, `start_interval 100ms`). A copy, because box 4's checkout predates compile's copying of the store into tasks |
| `stack/environment/platform/production/` | The seed generator in a `production` stage (ruling 2): the store in generator mode; **4,000 checkpoint objects written through minio-go v7.0.80** (`sg-ckpt-writer`, `run-NNNN/step_S/shard-K.pt`, steps 500-10,000 so `step_10000` sorts before `step_9500`, user metadata `sg-job`, `sg-attempt`, `sg-sha256`) and **2,800 log objects through minio-py 7.2.10** (`logs/J-NNNNN/attempt-N.log`), each with an explicit production time; then `POST /_blob/admin/snapshot` (static key `sg-fleet`) and `blobstore seed check`. Seed: 6,800 objects, 27.4 MB |
| `stack/environment/platform/db/` | About 60 MB of `sched` history (9,000 jobs, 30,000 attempts, 6,800 checkpoints, 130,140 tick-log rows, 400,000 usage rows) dumped in a build stage (`pg_dump -Fc`, 5.4 MB); at every start `30-production.sh` restores it into `schedgrid_production`, marks it a template and creates `schedgrid` by `FILE_COPY` (the design's mechanism), on `postgres:16.4-alpine@sha256:5660c2cb...` |
| `stack/environment/platform/fleet/` | A **stand-in** for `sg-fleet` with the reset-relevant shape only: state loaded from the image (generated in the `production` stage) at start onto tmpfs, tokens rewritten by the hook and reloaded on HUP (`tokens reloaded`), sessions, a cached step, truth behind the verifier token |
| `stack/environment/platform/credentials` | The hook: Postgres passwords; blob keys `sg-builder` (read, list, write, delete on `ckpt*`/`artifacts*`, create `ckpt--*`/`artifacts--*`) and `sg-verifier` (read and list all, journal) through `odyssey-service write blob /run/blob/keys.json` and `signal blob HUP --wait-log 'keys reloaded'`; fleet tokens the same way |
| main | `golang:1.22.12-bookworm` with uv 0.4.30, Python 3.12.7 in `/opt/sg-venv` (httpx 0.27.2, pydantic 2.9.2, psycopg 3.2.3, minio 7.2.10, PyYAML 6.0.2, pytest 8.3.3) |

## 2. Results per P-item

| ID | Result | Measured | Evidence and notes |
|---|---|---|---|
| P1 | **PASS** | `CREATE DATABASE ... TEMPLATE schedgrid_production STRATEGY FILE_COPY` of the 61 MB database as the builder: **0.04 s** (budget 2 s); at every `db` start, `pg_restore -j 4` 0.32 s and the template copy 0.05 s | The fallback is not needed |
| P2 | **PASS** | A restart of the tmpfs `db` re-runs `docker-entrypoint-initdb.d`; the healthcheck (`pg_isready -h 127.0.0.1`, TCP) passes only once `30-production.sh` has finished: after every one of the resets below, the builder read `platform.sim_tick` = 130140 at once. `db` alone: restart to healthy 1.47-1.49 s (ten runs) | |
| P3 | **PASS** (PB5's arm64 half: see note) | The platform probes, rerun on box 4 from a scratch copy of the current tooling (`run_probes.py`): **PB1** 18/18, **PB2** 14/14, **PB3** (500 mutations; restart and in-place reset back to the seed), **PB4** (10 cold restarts of 20,000 objects / 141 MB: unavailable 0.54-1.36 s, healthy 0.62-1.86 s), **PB6**, **PB7** (8 refusals, 3 controls), **PB8** (412 through raw requests and minio-go), **PB9** (500 PUT/s at p99 1.17 ms; unpaced 7,001 PUT/s; GET 17.7 GB/s; RSS 91.7 MB), **PB10** (7 s), **PB11** (restart plus hook 0.99 s, in-place reset plus hook 0.30 s), **PB12** (clone median 1.87 ms), **PB13** (26 SigV4 vectors pass) | **PB5** needs an arm64 image built under QEMU, and box 4 has no arm64 binfmt (box 5 has; PB5 passed there, RESULTS.md). It was not installed here, to leave the box's kernel configuration alone; P4 below shows schedgrid's own seed byte-identical on a real arm64 host. PB4's upper end on box 4 (1.86 s) is closer to the 2 s bar than box 5's (1.07 s) |
| P4 | **PASS, one design note** | The seed (6,800 objects, 27,352,881 bytes; 4,000 written by minio-go v7.0.80, 2,800 by minio-py 7.2.10) built twice with `--no-cache` on amd64 and once on arm64: `store.json` digest **`3e1ca2d0...6eba` all three times**; `blobstore seed check` passes. Seeded objects keep their user metadata (`X-Amz-Meta-sg-job`, `sg-attempt`, `sg-sha256`) and their production time as `LastModified` (`run-0000/step_500/shard-0.pt`: 2026-09-01T00:00:00Z) | **Neither stock client can send the generator's `x-blob-time`.** minio-go has no per-request header option; the probe adds it in a `RoundTripper` from the request's context, after minio-go has signed (the store does not require it to be signed). minio-py's `put_object` has no header parameter and turns unknown keys into `x-amz-meta-*`; the probe adds it in a `urllib3.PoolManager` subclass. The production generator, which drives the base `sg-fleet` and SDK, needs the same hooks: change 1 |
| P5 | **PASS** | `blob` restarted ten times, healthy (by a check after the start) in **0.36-0.39 s** each (budget 2 s); the in-place hook `docker exec <blob> blobstore reset`, ten times: **70-75 ms** wall (12-14 ms in the store), each answering `ok`, digest = seed digest | |
| P6 | **PASS** | minio-py: a third PutObject to one key replaced it (last writer wins); `ListObjects` returns `step_1000/` and `step_10000/` before `step_1500/` ... `step_9500/` (UTF-8 byte order) | Covered on minio-go by PB1 |
| P7 | **PASS** | `INSERT ... ON CONFLICT (path) DO UPDATE SET sha256 = excluded.sha256, state = excluded.state` keeps `job_id` 7 and `attempt_id` 70 | |
| P8 | **PASS** (encoding/json half) | Three `go run`s marshalling a struct with a map and slices give the same bytes (sha256 `1b2b1514...`); `encoding/json` sorts map keys | The pgx half needs the base's queries (they must `ORDER BY`); it is a property of the sequence's code, checked by `schedctl replay` in every ticket |
| P9 | **NOT PROBED** (no code yet) | The real `sg-fleet` does not exist; the probe's stand-in is deterministic by construction, which proves nothing about the sequence's | The design already makes it the sequence's own invariant (a failure is a bug); it becomes the first check of the base build (`step 2,000 ticks twice from T0 in two fresh services`) |
| P10 | **PASS as root, FAIL as `nobody` in the probe image** | `bash -l` as root finds `go`, `python3.12`, `pytest`; as `nobody` it finds `go` and `pytest` but **not `python3.12`**: `uv venv --python 3.12.7` without `UV_PYTHON_INSTALL_DIR` fetched its own interpreter into `/root/.local/share/uv/python` (`/root` is 0700), so `/opt/sg-venv/bin/python3.12` points into `/root` and is unusable by `nobody` and the grader account | An image hygiene trap of the kind the design's hygiene paragraph is about: set `UV_PYTHON_INSTALL_DIR=/opt/python` (as `ENV`) for every uv call, or `--python /opt/python/.../bin/python3.12`, and assert `readlink -f` stays under `/opt` at build. `schedctl` and `sg-gate` are not built yet. Change 2 |
| P11 | **PASS for minio-go and raw requests, FAIL for minio-py** | minio-go and raw signed requests: 412 (PB8). minio-py 7.2.10: `put_object(..., metadata={"If-None-Match": "*"})` sends it as `X-Amz-Meta-if-none-match: *`, and the second put **overwrote** the object | The design's fallback already covers it (the reference refuses in `ckptd` and the SDK; no check depends on it). Change 3 records that the Python SDK cannot use it |

### 2.1 The agent reset, cold start, memory and grading

| Measure | Result |
|---|---|
| Reset services | `db`, `blob`, `fleet` (restarted in parallel) |
| Cold start (`devstack up`, images built) | 6.9-7.0 s (three runs); image build from nothing about 35 s |
| `odyssey-reset`, 10 consecutive | **2.18-2.23 s** (restart to healthy 1.71-1.75 s, identity 0.40-0.42 s: two keys files and two HUPs), every service back at T0 after each: 6,800 objects with the same listing digest (keys, ETags, sizes, `LastModified`, as the builder sees them), tick 130140, the fleet's T0 |
| The same with the fleet stand-in as PID 1 without an init | 6.68-6.74 s: Python as PID 1 ignores SIGTERM, so `docker restart -t 5` waits the full 5 s for `fleet` on every reset. Change 4 |
| Readiness flakes | None in 20 resets and 30 single-service restarts (`FailingStreak 0`, `RestartCount 0`) |
| Memory | db 215-265 MiB, blob 20-22 MiB, fleet stand-in 22-31 MiB, main 55 MiB idle |
| Grade (`devstack grade PS-01`: grade-reset, verifier identity, `/_blob/digest` as `sg-verifier` = seed digest with `at_seed`, the tick, the fleet's truth endpoint) | **5.0 s**, reward 1; grade-reset 2.21 s; the checks 0.05 s |

**Grading time (ruling 8).** The design's grading estimate (under 400 s inside a 900 s timeout)
rests on the trusted build (20 s), two deploys (40 s), up to 3,000 ticks at 10-20 ms (30-60 s) and
regressions (about 150 s). The platform's share measured here is 2.2 s of reset; nothing measured
argues against the estimate, and it already fits the 5-minute target. Recommended:
`verifier_timeout_sec` 900 → 600.

## 3. Proposed design changes (for the owner; not applied to SEQUENCE.md)

1. **Generator writes with production times (P4).** State in 5.2 that the base `sg-fleet` (minio-go)
   and SDK (minio-py) send `x-blob-time` through a transport hook that only the generator installs
   (a `RoundTripper` from a context value; a `PoolManager` subclass), never in the shipped code,
   so the trial's clients are stock. The probe's two hooks are in
   `sequences/schedgrid/probes/stack/environment/platform/production/`.
2. **Interpreter location (P10).** Set `UV_PYTHON_INSTALL_DIR=/opt/python` as an image `ENV` for
   every uv call, and assert at build that `/opt/sg-venv/bin/python3.12` resolves under `/opt` and
   runs as `nobody` and `sggrader`.
3. **`If-None-Match` from Python (P11).** minio-py cannot send it (it becomes metadata). The SDK
   and `ckptd` must refuse an existing key themselves (the design's fallback), or the SDK sends that
   one request with the platform's stdlib signer. No check changes.
4. **The fleet exits on SIGTERM.** `sg-fleet` must handle SIGTERM (or the service gets `init: true`),
   or every reset waits out `docker restart -t 5` and costs 5 s more (measured 6.7 s against 2.2 s).
5. **The blob store's in-place hook.** The controller's reset restarts `blob` (0.37 s); the hook
   (`docker exec <blob> blobstore reset`, 70 ms) is there for anything that needs the seed back
   without a restart (for example a grader resetting only the store between regression checks).
   Nothing in the design needs it today.

**Build authorisation: schedgrid's build can be authorised** with changes 1-4 noted (none touches
a crux or a check). P9 becomes the base build's first test.

## 4. Reproducing

```
python3 scripts/atlas/testdata/blobstore/probes/run_probes.py build && ... all     # P3 (from a scratch copy)
docker build --no-cache --target seed-export --output type=local,dest=/tmp/sg-seed sequences/schedgrid/probes/stack/environment   # P4, per arch
devstack.py --name sg-probe up sequences/schedgrid/probes/stack
devstack.py --name sg-probe state sequences/schedgrid/probes/stack PS-01
devstack.py --name sg-probe agent-reset sequences/schedgrid/probes/stack --repeat 10
docker exec sg-probe-main-1 /opt/sg-venv/bin/python3 /opt/sg-probe/sg_facts.py
devstack.py --name sg-probe state ... PS-01 --gold --discard && devstack.py --name sg-probe grade ... PS-01
```
