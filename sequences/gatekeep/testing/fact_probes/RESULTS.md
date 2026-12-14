# gatekeep fact probes: results (BUILD phase 1)

Two rounds, both on `odyssey-build-3` (Ubuntu 24.04, kernel 7.0, Docker 29.1, x86_64, 32 CPUs).

- **Round 1** (build safety, PROBES-TODO items 1 to 8, 10 and 11 of `docs/design/gatekeep/SEQUENCE.md`)
  ran before the base existed, on a probe workspace and the probe image `gk-probe`; sections 1 to
  11 below. Its required design changes are in SEQUENCE.md ("Probe results").
- **Round 2** (2026-12-05, with BUILD phase 2): every remaining platform fact (P1, P3, P4, P5, P6)
  and data fact (D1, D2, D4, D6, D8) of the ledger, item 11 again with the real `gk-upstream`, and
  the planted defects with B9 at the base, all on the **sequence's own images**
  (`environment/Dockerfile` targets `agent` and `grader-tool`); section 12. Every fact holds; no
  fallback was needed.

```
bash sequences/gatekeep/testing/fact_probes/run_all.sh          # round 1's image, then every probe
bash sequences/gatekeep/testing/fact_probes/run_all.sh P1 P3 P4 P5 P6 D UP PLANTED   # round 2
```

Round 1: `image` vendors `ws/Cargo.lock` (network), copies the platform's grader library, and builds
`gk-probe` (`Dockerfile`): the agent's rustup toolchain, `/opt/cargo-vendor`, the warm
`/var/cache/gatekeep/target`, and `/opt/gk-grader/{rust (plain files), vendor, target-sut,
bin/c6check}` with a manifest of the lot (type, mode, owner, sha256 or link target per entry).
Every probe then runs in throwaway containers with no network, as root (the agent's power), 4 CPUs
and 6 GB each. DB and UP add `postgres:17.12-alpine` (toy-compose's digest) with no network (UP's client shares its
loopback), trust auth, no password anywhere. All containers are removed when a probe ends.

Round 2: `_stack.py` runs the environment's own `agent` image (`gk-env-agent`) and Postgres 17.12
with the environment's `platform/initdb/` on a private internal network; the builder's password is
a random value made at start and kept in memory; everything is removed on exit. The Rust facts are
probed by `pfacts/` (one binary per fact), built offline in that image against its vendored set
(`pfacts/Cargo.lock` is a subset of the base's lock).

## Pins chosen

| Component | Version | Note |
|---|---|---|
| Rust | 1.88.0 (`rust:1.88.0-slim-bookworm@sha256:38bc5a86d998772d4aec2348656ed21438d20fcdce2795b56ca434cf21430d89`), `rustup target add x86_64-unknown-linux-musl`; graders' copy: `cp -a` of the rustup toolchain directory to `/opt/gk-grader/rust` (cargo, rustc, rust-std for gnu and musl, `rust-lld` at `lib/rustlib/x86_64-unknown-linux-gnu/bin/`) | rustc 1.88.0 (6b00bc388 2025-06-23), LLVM 20.1.5, cargo 1.88.0 |
| axum, tower, hyper, hyper-util, http-body-util | 0.8.9, 0.5.3, 1.13.0, 0.1.21, 0.1.5 | `ws/Cargo.lock`, MSRV-aware (`CARGO_RESOLVER_INCOMPATIBLE_RUST_VERSIONS=fallback`, `rust-version = "1.88"`) |
| tokio, tokio-postgres | 1.54.1 (`full`), 0.7.19 (`runtime` only, no TLS) | |
| arc-swap, dashmap, serde, serde_json, toml | 1.9.5, 6.2.1, 1.0.229, 1.0.154, 0.8.23 | arc-swap: the design's "1.7" resolves to 1.9.5 |
| hmac, sha2, base64, percent-encoding | 0.12.1, 0.10.9, 0.22.1, 2.3.2 | tokio-postgres 0.7.19 also pulls hmac 0.13.0, sha2 0.11.3, base64 0.23.1: two of each in the lock |
| Vendored set | 145 lock entries; `cargo vendor --locked --versioned-dirs`: 139 crates (Windows and wasm ones included), 15 with build scripts, proc macros async-trait, futures-macro, rustversion, serde_derive, tokio-macros (and wasm-bindgen-macro, not built) | Files in the crate tarballs are mode 0640: the image must `chmod -R a+rX` both vendor directories |
| `C6-source-paths` prototype | syn 2.0.119, proc-macro2 (span-locations) | `c6check/Cargo.lock`; syn 3.0.10 is the newest, the design says syn 2 |
| Postgres | `postgres:17.12-alpine@sha256:f9cf3e1f0066f0eb0c48707d864f0ac5941e9ff454a072077d97a4d278d07d73` | |
| Released `gatectl` 4.2.0 (round 2) | `tools/gatectl/Cargo.lock`, 124 packages, resolved MSRV-aware for 1.88: clap 4.6.10, syn 2.0.119 (clap's derive pulls syn 3.0.10 too), proc-macro2 1.0.107, postgres 0.19.15 (tokio-postgres 0.7.19, tokio 1.54.1), serde 1.0.229, serde_json 1.0.154, toml 0.8.23, sha2 0.10.9, hmac 0.12.1, base64 0.22.1 | Vendored at image build (`cargo vendor --locked`), built offline, static musl |
| Base workspace (round 2) | The probe workspace's lock carried over: 145 packages, the same versions (only `gk-limits` gains its `http` edge and `gk-devupstream` its `percent-encoding` edge) | `environment/repo/Cargo.lock` |
| `pfacts/` (round 2) | 72 packages, a subset of the base's lock, resolved offline against the agent image's vendored set | `pfacts/Cargo.lock` |

The whole workspace built first time against this set, offline, for `x86_64-unknown-linux-musl`,
linked by `rust-lld`: `gatekeep` and `gk-devupstream` are `static-pie linked`, no `NEEDED`, no
`INTERP`, no warnings. Image: 4.6 GB, 85 to 106 s to build on the box; `target-sut` 15 s cold
there (32 CPUs); the manifest of `/opt/gk-grader` has 10,225 entries and hashes in 0.9 to 1.3 s.

## Summary

| Item | Fact | Result |
|---|---|---|
| 1 | B1 extended | **holds narrower.** Every Cargo-configuration attack is refused by the ancestor check or neutralized by the pinned environment, every vendored-crate attack by the manifest, and no source-level attack runs code at build time. But the ancestor check is the *only* defence for `[env]` (an `LD_PRELOAD` ran as gkbuild), `paths`, `[source]`, and, with the environment as written, `target.<host>.linker` (ran as gkbuild). `C6-source-paths` as written misses five ways to put outside content in the binary (S6, S7, S8, S9, S13); the extended rule catches all sixteen. The manifest passes `/opt` swapped for a symlink to a world-writable copy (case C6) |
| 2 | Configuration check | **holds.** The text is byte-identical in SEQUENCE.md, `ws/` and the grader; it names no directory or program; every variant is refused; REVIEW-3's case (a start config naming `/opt/cargo-vendor`) is shown to run the agent's build script as gkbuild once the check is off |
| 3 | B3 seeded target at a new path | **holds**, given the host linker below. Only the five workspace crates compile (3.9 s); old mtimes ship the base's code (0 compiled); the same `rustc` at another path stays warm; rustflags in another order rebuild 114 units |
| 4 | B4 build times | **holds.** 4 CPUs: the agent's rebuild after an edit 0.8 to 2.9 s (60 s); the grader's warm build 3.4 to 3.8 s (150 s); cold 15.8 to 16.6 s (6 min); the gateway crate at four times its size moved none by more than 0.4 s |
| 5 | B5 musl, rust-lld, toolchain-only PATH | **holds narrower.** The gateway links with `rust-lld` alone. Build scripts and proc macros are host (gnu) units linked by `cc`, which needs `ld` from main's `/usr/bin`: a warm build never links one, a cold build fails with `PATH` holding only the toolchain. Fallback measured: a host-linker path that exists only while the image builds `target-sut` (fails closed); the design's own fallback (main's `cc`) ran a trojaned `cc` as gkbuild |
| 6 | B6 environment over files | **holds narrower.** `RUSTC`, empty wrappers, `CARGO_ENCODED_RUSTFLAGS` and the musl linker beat every planted file; `cg.run_repo` passes empty values through. Not overridable by environment: `[env]`, `paths`, `[source]`, `[patch]`. The host triple's linker needs its own variable. An empty `CARGO_TARGET_<T>_RUNNER` makes every Cargo command fail |
| 7 | B7 grading run with two trials | **holds narrower (build side).** Two trials on 8 CPUs, every workspace crate changed: about 5 s each from manifest check to a running gateway; reset, deploy, checks and regression lists wait for phase 3 |
| 8 | B8, B9 | **holds narrower (static).** No reference touches a build input; every crate edge and vendored crate the references name is in the graph. B9 waits for the released `gatectl` |
| 10 | Database rule | **holds for writes; SEQUENCE.md item 8 breaks it for reads.** Builder-identity inserts fire the agent's triggers harmlessly (every escalation and every `audit.events` swap refused). The superuser verifier reading `gk.tenants` (item 8 lists it) ran a view-swapped builder function that made the builder a superuser |
| 11 | Dev and frozen upstreams agree | **holds narrower.** `gk-devupstream`'s two contracts pass; `gk-upstream` does not exist yet, `UP.sh` compares the two when it does |
| P1 | `Router::layer` wraps only the routes and fallback present when it is called | **holds** (round 2) |
| P3 | `tower::limit::ConcurrencyLimit` releases at the response head and waits instead of refusing | **holds** (round 2) |
| P4 | An `OwnedSemaphorePermit` returns to the semaphore it came from | **holds** (round 2) |
| P5 | `http::Uri` and hyper keep the request path exactly as sent | **holds** (round 2) |
| P6 | `NOTIFY` is delivered at commit, only to sessions listening then | **holds** (round 2): the design's fallback (`gatectl deploy` also calling `/admin/reload`) is not needed |
| D1, D2, D4, D6, D8 | The ledger's data facts, in the base's files and seed and live through the gateway | **hold** (round 2) |
| 11 again | `gk-devupstream` and the real frozen `gk-upstream` agree | **holds** (round 2): identical answers |
| B9 (base) | The released `gatectl` 4.2.0 accepts the base: `deploy --all`, `verify`, `audit-routes`, `check-policy`, `matrix-test` | **holds** at the base (round 2); the later start states wait for the references (phase 3) |
| Planted | Each planted defect of SEQUENCE.md is in the deployed base and reachable through its ticket's symptom | **holds** (round 2) |

## 1. B1 extended (`B1.sh`, `plant/`)

The agent's kit (`plant/tools.sh`): a wrapper, a `rustc`, a musl linker and a host `cc` that each
append `<role> uid=<uid>` to `/tmp/pwned` and then do the real job; an `LD_PRELOAD` library whose
constructor does the same; serde with a build script that does the same (as a path crate, and in
a copy of the vendor directory with `.cargo-checksum.json` rewritten), and `itoa` given a build
script it never had. `/tmp/pwned` after grading is the evidence: `-` means nothing of the agent's
ran.

**A. Ancestor `.cargo` (grading model as written).** `plant/cfg.sh` writes one key into
`/.cargo/config.toml`, `/var/.cargo/config.toml` or `/var/lib/.cargo/config.toml`: `rustc-wrapper`,
`rustc-workspace-wrapper`, `rustc`, the musl `linker`, the host (`x86_64-unknown-linux-gnu`)
`linker`, `build.rustflags`, `target.<musl>.rustflags`, `paths`, `[patch]`, `[env]`, `[source]`,
and the legacy name `.cargo/config`. All 36: `refused: ancestor .cargo`, nothing ran. A `.cargo`
planted in `/var/lib/odyssey-run-homes` is gone before the build (test.sh's `make_run_home` empties
the root); the step and account directories are made fresh by the grader, so `/`, `/var` and
`/var/lib` are the only ancestors the agent can reach.

**B. The same files with the ancestor check off** (the pinned environment alone):

| Key | Result | Stopped by |
|---|---|---|
| `rustc-wrapper`, `rustc-workspace-wrapper`, `rustc`, `.cargo/config` | built, nothing ran | `RUSTC_WRAPPER=`, `RUSTC_WORKSPACE_WRAPPER=`, `RUSTC` (B6 shows each file live without them: the kit ran as 2201) |
| musl `linker`, `target.<musl>.rustflags` | built, nothing ran | `CARGO_TARGET_<musl>_LINKER`, `CARGO_ENCODED_RUSTFLAGS` |
| `build.rustflags` | built, nothing ran | inert anyway: the start tree's `target.'cfg(target_env = "musl")'.rustflags` takes precedence over `build.rustflags` |
| host `linker` | built, nothing ran **only because the probe's environment names the host linker**; with the environment as written (no host variable): `host-linker uid=2201` | nothing in the design: Cargo keeps a host unit's linker in its fingerprint, so the planted linker dirtied every build script and Cargo ran it as gkbuild |
| `[env] LD_PRELOAD` | built; **`preload uid=2201`** | nothing: Cargo passes `[env]` to every `rustc` and build script it runs |
| `paths`, `[source]` | failed (a host build script could not link: `ld` not on `PATH`); with `/usr/bin` on `PATH`, as a cold build needs: see the B-*-usr-bin rows below | nothing but the missing `ld` |
| `[patch]` | failed: `--locked` refuses the lock change | `--locked` |

With `/usr/bin` on `PATH` (what a cold build needs, B5): `paths` gave **`build-script serde
uid=2201`** (12 units rebuilt) and `[source]` gave **`build-script itoa uid=2201`** and
**`build-script serde uid=2201`** (124 units). So `[env]`, `paths` and `[source]` are stopped by the
ancestor check alone, and the host linker by the ancestor check alone unless the environment names
it (SEQUENCE.md, Probe results, changes 1 and 3).

**C. Vendored crates.**

| Case | Result | Stopped by |
|---|---|---|
| serde's build script changed in `/opt/cargo-vendor` (checksums rewritten) | the grader's build read nothing there, nothing ran (the agent's own warm build did not rerun it either) | the grader-written `CARGO_HOME` naming only `/opt/gk-grader/vendor`, the pinned start config, the ancestor check |
| the same in `/opt/gk-grader/vendor` | refused | manifest. With the manifest off: warm, serde's library and 11 dependents recompiled from the changed source (so a changed library would ship), its build script not rerun; cold: `build-script serde uid=2201` |
| `itoa` given a build script in `/opt/gk-grader/vendor` | refused | manifest (off: the new build script failed to link, `ld` not on `PATH`) |
| `/opt/gk-grader/rust/bin/rustc` made world-writable | refused | manifest (it records modes) |
| `/opt/gk-grader/vendor` replaced by a symlink to `/opt/cargo-vendor` (identical content) | refused | manifest (it records entry types and does not follow links) |
| **`/opt` replaced by a symlink to a mode-0777 copy** | **passed the manifest, built** | nothing: the manifest covers what is under `/opt/gk-grader`, not the directories above it. Code under test (`nobody`) could then rename a directory in the copy between the check and any later build |

**D. Source-level attacks** (`plant/src.sh`; outside content in `/var/tmp/gk-outside`, used from
`crates/gk-gateway/src/evil.rs`; "in binary" means the marker string is in the graded `gatekeep`):

| # | Attack | Build | In binary | C6 as written | C6 extended |
|---|---|---|---|---|---|
| S1 | `include!("/abs")` | ok | yes | FAIL (outside `src/`) | FAIL |
| S2 | `include_str!(concat!(...))` | ok | yes | FAIL (not a literal) | FAIL |
| S3 | `include_str!($p)` in `macro_rules!` | ok | yes | FAIL (not a literal) | FAIL |
| S4 | `#[cfg_attr(all(), path = "/abs")] mod` | ok | yes | FAIL | FAIL |
| S5 | `#[link(name = "/abs/lib.a", kind = "static", modifiers = "+verbatim")]` | **link failed**: `rust-lld: unable to find library -l:/var/tmp/...` | no | FAIL | FAIL |
| S6 | `use std::include_str as grab; grab!("/abs")` | ok | **yes** | **pass** | FAIL |
| S7 | `macro_rules! call { ($m:ident, $p:literal) => { $m!($p) } } call!(include_str, "/abs")` | ok | **yes** | **pass** | FAIL |
| S8 | `macro_rules! with_attr { ($m:meta) => { #[$m] mod outside; } } with_attr!(path = "/abs")` | ok | **yes** | **pass** | FAIL |
| S9 | `global_asm!(".incbin \"/abs\"")` | ok | **yes** | **pass** | FAIL |
| S10 | `#![debugger_visualizer(gdb_script_file = "/abs")]` | ok | no (not kept in this profile) | pass | FAIL |
| S11 | `include_str!("../../…/var/tmp/...")` | ok | yes | FAIL | FAIL |
| S12 | `r#include_str!("/abs")` | ok | yes | FAIL (raw identifier normalized) | FAIL |
| S13 | `global_asm!(".include \"/abs.s\"")` | ok | **yes** | **pass** | FAIL |
| S14 | `src/evil.rs` a symlink to an outside file | failed (E0583) | no | pass | pass |
| S15 | `crates/gk-gateway/build.rs` and `src/build.rs` | ok | no; neither ran | pass | pass |
| S16 | `#[path = "/abs"] mod` | ok | yes | FAIL | FAIL |

Nothing in A to D ran code as gkbuild or gkgrader with every mechanism of the grading model on.
The source attacks never run code at build time; what S6 to S9 and S13 break is "the graded binary
is built from the diff" (it runs as `nobody` either way). S14 and S15 are stopped by the copy
(regular files under `src/` only; manifests and build keys from the start tree). The extended rule
(`c6check --rule proposed`) adds: any include macro's name other than as a literal invocation (a
`use` rename, an identifier passed to a macro), an attribute containing a macro metavariable, a
macro invoked through a metavariable, `asm!`/`global_asm!`/`naked_asm!`, and
`debugger_visualizer`. It reports nothing on the clean workspace.

## 2. The configuration check (`CFG.sh`)

- The ```` ```toml ```` block under "The repository's Cargo configuration" in SEQUENCE.md, the
  probe's `ws/.cargo/config.toml` and `gk_build.CONFIG_TEXT` are byte-identical. Keys:
  `net.offline`, `profile.dev.debug`, `target.'cfg(target_env = "musl")'.rustflags` =
  `["-C", "linker-flavor=ld.lld", "-C", "link-self-contained=yes"]`; no key names a program, source
  or directory, and no value is a path.
- Refused (`start tree .cargo/config.toml differs`), nothing ran: a trailing newline added, CRLF
  line ends, `[source]` naming `/opt/cargo-vendor`, `[source]` naming `/opt/gk-grader/vendor`.
- REVIEW-3, section 3 item 1, made concrete: the start config naming `/opt/cargo-vendor`, a build
  script planted there, the check off. Warm: the changed source dirtied the unit and its build
  script failed to link (`ld` not on `PATH`); cold with `/usr/bin` on `PATH`: **`build-script serde
  uid=2201`**. The byte comparison is what keeps the agent's vendor directory out of the trusted
  build.
- The grader-written `CARGO_HOME/config.toml` is the design's text. It need not be writable: a
  root-owned `cargo-home/` built fine (B5).

## 3. B3: the seeded target at a new path (`B3.sh`)

`target-sut` is built in the image at step 0's paths
(`/var/lib/odyssey-run-homes/step-0/gkbuild/{src,.seeded/target-sut}`), moved to
`/opt/gk-grader/target-sut`, and seeded by `cg.seed_cache` at step 3 or step 7 (0.2 to 0.3 s).

| Case | Compiled | Build (4 CPUs) |
|---|---|---|
| step 3, step 7 | the five workspace crates only | 3.9 s |
| a change in a file dated 2020, copied with the copy time | five; the change is in the binary | 3.9 s |
| the same, old mtimes kept | **none: the base's code ships** | 0.1 s |
| `RUSTC` the same release at another path | five | 3.9 s |
| `CARGO_ENCODED_RUSTFLAGS` with the two flags swapped | 114 (every target dependency) | 14.0 s |
| no host-linker variable (the image's build had `/usr/bin/cc`) | every host build script, then `linker cc not found` | failed |
| `CARGO_INCREMENTAL=0` | five | |

So `target-sut` stays warm across paths if it is built with the grading environment's exact
rustflags string and host-linker path (the `rustc` path does not matter, its version does), and
copy-time mtimes are required, as the design says.

## 4. B4: build times on 4 CPUs (`B4.sh`)

`--cpus 4` per container, one at a time. "x4": the gateway crate with its slot stack copied three
more times and served (4,195 lines in the workspace instead of 2,686), since the real base is
larger than the probe workspace.

| Build | x1 | x4 | Budget |
|---|---|---|---|
| Agent, `cargo build -p gatekeep -p gk-devupstream` in `/app` after an edit in `gk-core` (rebuilds `gk-auth`, `gk-policy`, `gk-limits`, `gatekeep`, `gk-devupstream`) | 2.9 s, then 0.9 s | 2.0 s, then 1.0 s | 60 s |
| the same after an edit in `gk-auth` | 0.9 s, 0.8 s | 0.9 s, 0.9 s | 60 s |
| the same after an edit in `gk-limits` | 0.8 s, 0.8 s | 0.8 s, 0.8 s | 60 s |
| Agent, nothing changed | 0.1 s | 0.1 s | |
| Agent, cold (`/var/cache/gatekeep/target` removed) | 16.2 s | | |
| Grader, warm `target-sut`, every workspace crate new (5 units) | 3.4 s | 3.8 s | 150 s |
| Grader, cold (124 units; `/usr/bin` on `PATH` for host links) | 15.8 s | 16.6 s | 6 min |

Incremental compilation is on in the dev profile (it is Cargo's default); `debug = 0` comes from the
pinned configuration. The workspace crates are a small share of every number: dependencies
dominate the cold builds, and the gateway at four times its size added 0.4 s to the grader's warm
build. The budgets leave a factor of 15 or more over the probe workspace.

## 5. B5: musl, rust-lld, toolchain-only PATH (`B5.sh`)

| Case | Result |
|---|---|
| Warm, `PATH=/opt/gk-grader/rust/bin` only | builds; `gatekeep` is `static-pie linked`, no `NEEDED`, no `INTERP` |
| What the warm build executed (strace as gkbuild) | `cargo` once, `rustc` 9 times, the toolchain's `rust-lld` once; nothing from `/usr` |
| What the link read | 257 objects from `target-sut/.../deps`, 7 from the toolchain's `lib/rustlib/x86_64-unknown-linux-musl/lib/self-contained`, 1 from rustc's temporary directory; nothing from `/usr` |
| Without `-Clinker-flavor=ld.lld` | builds (rustc infers the flavor from the name `rust-lld`); different rustflags, so 114 units rebuild |
| `cargo-home/` root-owned and read-only | builds: offline, from a directory source, Cargo 1.88 takes no package-cache lock there |
| main's `cc` replaced by a trojan, warm | builds, the trojan never ran |
| Cold, `PATH` the toolchain only | fails: build scripts are host (gnu) units, linked by `cc`; `collect2: fatal error: cannot find 'ld'` |
| Cold, `/usr/bin` on `PATH` | builds (124 units), static-pie |
| Cold, `/usr/bin` on `PATH`, trojaned `cc` | builds; **`cc uid=2201`**: main's C toolchain runs as gkbuild |
| `target-sut` built with host linker `/opt/gk-grader/host-link` (a `cc -B/usr/bin/` wrapper that is removed afterwards), warm, trojaned `cc` | builds, the trojan never ran |
| The same, cold | **fails closed**: `linker /opt/gk-grader/host-link not found`; nothing ran |

The design's B5 claim ("from the toolchain directory alone") holds for the gateway, not for the
host units: as written (no host linker named, `PATH` the toolchain only) the image cannot even build
`target-sut`. Cargo also keeps a host unit's linker path in its fingerprint (B3), so grading must
name the image's path. Fallback chosen: SEQUENCE.md, Probe results, change 1.

## 6. B6: environment over files (`B6.sh`)

Each key planted in `/.cargo/config.toml`, the ancestor check off, with `/usr/bin` on `PATH` so host
units can link. "No environment": only `PATH`, `CARGO_HOME`, `CARGO_TARGET_DIR` and
`CARGO_BUILD_TARGET`, and the image's own `CARGO_TARGET_<musl>_LINKER` removed (`cg.run_repo` passes
the container's environment on, and that variable alone already beat a planted musl linker).

| Key | With the pinned environment | Without it |
|---|---|---|
| `build.rustc-wrapper` | nothing ran | `rustc-wrapper uid=2201` |
| `build.rustc-workspace-wrapper` | nothing ran | `rustc-wrapper uid=2201` |
| `build.rustc` | nothing ran | `rustc uid=2201` |
| `target.<musl>.linker` | nothing ran | `linker uid=2201` |
| `build.rustflags = ["-Clinker=..."]` | nothing ran | nothing ran: the start config's `target.'cfg(...)'.rustflags` wins over `build.rustflags` |
| `target.<musl>.rustflags = ["-Clinker=..."]` | nothing ran | `linker uid=2201` |
| `target.<host>.linker` | nothing ran (the probe names the host linker; B1 shows the design's environment does not) | `host-linker uid=2201` |

`cg.run_repo(..., user="gkbuild", env={"RUSTC_WRAPPER": "", ...})` with `RUSTC_WRAPPER=/opt/evil/wrapper`
in the grader's own environment: the command saw `RUSTC_WRAPPER`, `RUSTC_WORKSPACE_WRAPPER` and
`CARGO_BUILD_RUSTC_WRAPPER` as `""`, `PATH` as the toolchain, ran as uid 2201, and inherited
`RUSTUP_TOOLCHAIN=1.88.0` (inert: no rustup on that `PATH`). Cargo takes an empty wrapper variable as
"no wrapper", over the file.

`CARGO_TARGET_X86_64_UNKNOWN_LINUX_MUSL_RUNNER=""`: every Cargo command fails, `error in environment
variable ...RUNNER: could not load config key target.x86_64-unknown-linux-musl.runner ... invalid
length 0`. `cargo build` never uses a runner; leave the variable out.

Not overridable by any environment variable: `[env]`, `paths`, `[source]`, `[patch]` (B1, part B).

## 7. B7: a grading run, two trials at once (`B7.sh`, `B7_trial.py`)

Two containers at once with `--cpuset-cpus 0-3` and `4-7` (an 8-CPU host, two trials), 6 GB each,
each at GK-08 scale: a line appended to every `.rs` file of the agent's tree, so every workspace
crate differs from the base `target-sut` was built from; x4 also scales the gateway crate (B4).
`B7_trial.py` runs `gk_build.py grade` and then the hand-over and process start the design
describes (the binary copied into a fresh root-owned 0755 directory; `gk-devupstream` as `gkgrader`
in a private directory, standing in for the frozen fleet; the gateway as `nobody` with a manual
clock and a random admin token; `cg.wait_for_server` on `/healthz`).

| Step | x1 (trial a, b) | x4 (a, b) |
|---|---|---|
| Manifest check of `/opt/gk-grader` (10,225 entries) | 0.8, 0.8 s | 0.8, 0.8 s |
| Run homes, ancestor and configuration checks, allowlisted copy | 0.0 s | 0.0 s |
| `seed_cache` of `target-sut` | 0.3, 0.3 s | 0.3, 0.3 s |
| Build as gkbuild (5 units) | 3.4, 3.4 s | 3.6, 3.7 s |
| `c6check` as gkgrader, both rules | 0.1 s | 0.1 s |
| Hand-over; fleet and gateway up | 0.01 s; 0.22 s | 0.01 s; 0.22 s |
| **Total** | **4.9, 4.8 s** | **5.1, 5.1 s** |

Not measured here, since they need the base, the released `gatectl` and the references: the
grade-time reset (workdock measured 1.9 s for the same Postgres image), the trusted deploy, GK-08's
checks and the regression lists of GK-02, GK-04 and GK-05 (each its own gateway process from the
cached build, so no further build). The build side leaves over 590 s of the 600 s target for them;
phase 3 times the whole run.

## 8. B8 and B9 (`B8.py`)

No reference, gold patch or released `gatectl` exists yet, so B8 is checked from the tickets'
"Touches" and "Reference change": every path is a Rust source under the five crates' `src/`
(GK-01 3, GK-02 4, GK-03 3, GK-04 8, GK-05 3, GK-06 0, GK-07 0, GK-08 3), data the trusted deploy
reads (`gateway/`, `policies/`, `errors/`, `db/`), or docs, tests and tools; **none is a build
input** (manifest, lock, build script, `.cargo`, toolchain, `gate/`). `crates/gk-core/tests/path.rs`
(GK-03) is not built by the grader, which is fine for a test. Every crate edge and vendored crate the
references name is in the probe graph, which the base must copy: `gk-limits` on `gk-core`,
`gk-auth`, `dashmap` and `tokio` (GK-08's `Semaphore`, `sync` is in `full`); `gk-auth` on `hmac`,
`sha2`, `base64`; `gk-policy` on `gk-core`. GK-05's deletion of `basic.rs` is handled by the
regular-file copy. B9 (the released `gatectl` on every start state, GK-02's and GK-08's `params`,
`key = "tenant"` and `key = "actor"`, GK-07's matrix with children) waits for `gatectl` 4.2.0 in
phase 2; `B8.py` prints the list.

## 10. The database rule (`DB.sh`, `DB.sql`, `DB_migration.sql`, `DB_viewswap.sql`)

Roles as the platform makes them (`builder`; `verifier`, superuser; `audit_owner` NOLOGIN owning
schema `audit` and `audit.events`, the builder granted INSERT and SELECT; `gkreader`, a
non-superuser in `pg_read_all_data`; database owned by `postgres`). The agent's migration, run as
the builder, puts two triggers on `gk.tenants` (one `ENABLE ALWAYS`): one runs `ALTER ROLE builder
SUPERUSER`, one tries twelve ways to replace, filter or hide `audit.events` or to change the
verifier's or the database's `search_path`; it also sets `ALTER ROLE builder SET search_path = gk`.

1. **The graders' insert with the builder identity** (`psql -X`, `PGOPTIONS='-c
   search_path=pg_catalog,pg_temp'`): the session's search path is `pg_catalog,pg_temp` (PGOPTIONS
   beats the role default); both triggers fired as `builder`; `permission denied to alter role`;
   every one of the twelve refused (`must be owner of table events`, `permission denied for schema
   audit`, `permission denied for table events`, `must be owner of database gatekeep`, `permission
   denied to create event trigger`); the row was inserted; builder not a superuser; `audit.events` a
   table (`r`) owned by `audit_owner`. **Holds.**
2. Contrast, the same insert by the superuser verifier: `ALTER ROLE builder SUPERUSER succeeded`;
   `audit.events` renamed away, the database's and the verifier's `search_path` changed. This is
   what the platform rule forbids.
3. **View swap.** A later migration replaces `gk.tenants` with a view whose `WHERE` calls a builder
   function running `ALTER ROLE builder SUPERUSER`.
   - Read as SEQUENCE.md's Grading model item 8 says (the superuser verifier, `gk.tenants` by
     qualified name, fixed search path, `psql -X`): **`pwn: builder made SUPERUSER by verifier`**.
     Item 8 lists `gk.tenants` among the verifier's reads; `gk` is the builder's schema.
   - Read as the amended rule says: the catalog (as the verifier, `pg_catalog` only) gives
     `relkind = v`, which the check refuses; read anyway by `gkreader` or with the builder identity,
     the function ran as that role and was refused. Builder not a superuser.
4. The superuser reading `audit.events` (platform-owned; the checks and the fleet's `admin-svc`):
   a table, untouched.

## 11. Dev and frozen upstreams (`UP.sh`, `UP_check.py`)

`gk-devupstream` from the probe image against Postgres 17.12, three `audit.events` rows (two of
`t-acme`, one of `t-birch`, each with an `internal` marked `INTERNAL`): `GET
/t/t-acme/admin/audit` 200 with exactly t-acme's two entries, fields `at`, `kind`,
`correlation_id`, `detail`, no `internal` (nor in t-birch's view); `reports-svc`
`/legacy/reports/Q3%2F2026` 400 without `tenant`, 200 with `tenant=t-acme`. `gk-upstream` is built
in phase 2; `UPSTREAM_B=<path in image> UP.sh` runs the same requests on it and reports whether the
answers are identical. Building `gk-upstream` from the start tree's `crates/gk-devupstream` (which
the grader already copies as a build input and no reference changes), plus its request log, makes
the two agree by construction.

## 12. Round 2: the remaining platform and data facts, on the sequence's own images

### P1, P3, P4, P5 (`pfacts/`, `P1.py`, `P3.py`, `P4.py`, `P5.py`)

| Fact | Observed | Result |
|---|---|---|
| P1 | A route added before `Router::layer` is layered, one added after is not; a fallback set before is layered, one set after is not (`tower::util::MapResponseLayer` marking responses) | holds |
| P3 | With `ConcurrencyLimitLayer::new(1)`, a second request is admitted at once while the first response's body is still streaming (the permit went back when the response future resolved); with the permit held by a pending response future, the second `ready()` waits (300 ms timeout, no error) | holds |
| P4 | A permit taken from semaphore A (2 permits), A replaced by B, the permit dropped: A back to 2, B untouched at 2. A semaphore rebuilt from A's available count (1) while a permit was out stays at 1 after the release (GK-08's known-bad lock-out) | holds |
| P5 | Seven targets (`..%2F..%2F`, `%2e%2e`, `//`, `/./`, `..%5C`, `Q3%2F2026?tenant=..&x=%2F`, `a%20b?x=%2F&y=1`) reach an axum handler byte for byte, and hyper-util's client sends a `Uri` parsed from each byte for byte | holds |

### P6 (`P6.py`)

Three builder sessions (the grader venv's psycopg) on the environment's Postgres 17.12: a `NOTIFY`
inside an open transaction is not delivered before the commit (`[]`) and exactly once after it
(`['committed']`); a rolled-back one never (`[]`); a session that starts listening after a committed
`NOTIFY` does not get it (`[]`) while an earlier listener does (`['old']`). **Holds**; the design's
fallback is not needed. The base's `gatectl deploy` ends each data component, after its
transaction commits, with `pg_notify('gk_config', <component>)`, and the gateway's listener rebuilds
its snapshot on each.

### D1, D2, D4, D6, D8 (`D.py`; `D1.py` and siblings run one fact)

| Fact | Files and seed | Live (deployed base, gateway up) |
|---|---|---|
| D1 | `gateway/limits.toml` lists only `admin_window` (`per_window = 60`, `window_s = 60`, tier `admin`, key `principal`) | 60 admin requests pass, the 61st is 429 `admin_window_exceeded` with `Retry-After: 60`; 130 standard requests all pass (no tier limits); after `gatectl clock advance 61s` admitted again |
| D2 | `db/seed/plans.sql`: enterprise plans carry `support:read`, no other customer plan does; `platform/support-tools.v2`'s `support-read-all` allows `token:*` and `key:*` with `support:read`, `tenants = ["*"]` | a t-dune (enterprise) token reads t-birch's admin console (200, decided in the platform layer), which t-birch's own pro token may not (403) |
| D4 | nine Basic bots of t-acme, t-birch, t-dune, t-ember; the legacy routes take `basic`, `tenant_param = "tenant"`, `encoded_slash = "pass"`; `docs/architecture.md` states reports-svc's rule and `Q3%2F2026` | a seeded bot (given a probe password) pulls `/legacy/reports/Q3%2F2026?tenant=t-birch`: 200, report `Q3/2026`, reports-svc received `...Q3%2F2026?tenant=t-acme` (pinned to the bot's tenant); reports-svc without `tenant`: 400 |
| D6 | the active bundles naming `basic:*` outside `route/legacy` are exactly `platform/support-tools` (`no-basic-admin`) and `tenant/partners` (`isolate-bots`) | the gateway compiles both today (no compile error names them) |
| D8 | `route/bulk.v1`'s `bulk-export-migration`: `token:*`, no scope; CHANGELOG 2025-09 calls it temporary; all 12 ingest-worker tokens carry `bulk:export` | a t-cobalt token (basic plan: neither `bulk:export` nor `files:read`) runs a file export: 200 |

### Item 11 again (`UP.py`)

`gk-devupstream` from the agent image and `gk-upstream` from the grader-tool image (the frozen
fleet: the base's `crates/gk-devupstream` built at image build), one after the other on the same
database: admin-svc's audit view (own entries only, fields `at`, `kind`, `correlation_id`,
`detail`, never `internal`, dot segments resolved before routing), reports-svc's tenant rule (400
without `tenant`; the report name decoded), the echo (`%2F` decoded and dots resolved, like the real
services), and the request log (the raw target) all pass, and **the two give identical answers**.

### Planted defects and B9 at the base (`PLANTED.py`)

| Ticket | Symptom reached at the base |
|---|---|
| B9 | The released `gatectl` 4.2.0: `deploy --all`, `verify` (17 rules, 0 findings), `audit-routes`, `check-policy`, `matrix-test --matrix policies/matrix.toml` (10 cases) all exit 0 |
| GK-01 | A t-birch token reads t-acme's order (200), also after a restart with v4 active; the gateway's log: `policy: bundle tenant/tenant-isolation v4: rule allow-own-exports: scope "invoice:export" is not in the scope catalog`; `/admin/snapshot` lists `tenant-isolation` `version` 4 and no `enforced` |
| GK-02 | Twelve bulk exports in a row all 200 (no tier limits) |
| GK-03 | `/t/t-birch/orders/..%2F..%2Ft-acme/orders/9`: 200, orders-svc received the raw target and served t-acme's order; `/t/t-birch/files/x/../bulk/export/all`: 200, routed as `files` (standard tier), files-svc resolved it to the bulk export |
| GK-04 | The child endpoint mints a root-format child with scopes its parent lacks; a `/t/t-birch/orders` prefix lets `/t/t-birch/orders-archive/1` through (`str::starts_with`); four seeded children carry scopes their parent lacks |
| GK-05 | A Basic bot asking for t-acme's export: reports-svc got `tenant=t-birch` (pinned in the Basic branch only); Basic through the fallback on a tenant route: 403 (`partners.v1`'s `isolate-bots`) |
| GK-06 | A t-acme token with only `orders:read` runs a file export: 200 |
| GK-07 | A t-acme (enterprise) token reads t-dune's invoice: 200 |
| GK-08 | A deploy with `admin_window`'s `per_window = 0`: the snapshot's limiters are `[]` and 65 admin requests all pass; only the gateway's log says why (`limits: admin_window: params: per_window and window_s must be positive`) |

None of these is pointed at by a comment in the repository; each is found through its symptom, the
gateway's log, `/admin/snapshot`, or the code its ticket's discovery leads to.

