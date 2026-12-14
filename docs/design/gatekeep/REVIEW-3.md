# gatekeep: design review 3

A re-screen of revision 2 (`SEQUENCE.md` with its PROBES-TODO, `sequence.toml`, `tickets/GK-01.md`
to `GK-08.md`) after `REVIEW-2.md`, against `docs/design/DESIGN_RUBRIC.md`, the sections
"Difficulty", "What a late ticket must cash in" and "Shared engineering baseline" of
`docs/design/PORTFOLIO.md`, QA_RUBRIC B8 to B10, and `docs/design/PLATFORMS.md` ("Grading a
release", "Browsers, trusted builds, scratch databases", "Privileges: what the grader trusts") with
`scripts/atlas/templates/compose/`. Calibration: featurely `REVIEW-3.md`. Sections 1 to 8 were
written before `DESIGN_REVIEW.md` (the author's "Response to REVIEW-2") was opened; section 9 was
written after. Evidence paths are relative to `docs/design/gatekeep/` unless they start at the
repository root. No fixes are proposed; each uncertain item says what would settle it.

Two rules decide the transfer findings. A type-c link counts only if every solver meets the failure
on the earlier ticket's reference path (`docs/design/DESIGN_RUBRIC.md:45`). And, conversely, a c or
d link carries nothing when a valid solution of the later ticket can skip the carried fact, or when
the later ticket's own output names it within one loop.

## 1. REVIEW-2's severity-2 items

| Item (REVIEW-2) | Status | Evidence | Why |
|---|---|---|---|
| T2: GK-05, GK-06, GK-07 rest on links a fresh agent closes in one read | Partly | `SEQUENCE.md:484` "GK-01's request made every solver exercise a bundle the gateway cannot compile"; `SEQUENCE.md:489` "b for a fresh agent who reads `architecture.md` on `admin-svc`"; `tickets/GK-07.md:27` "Enterprise tenants keep their support" | Each late ticket has a new crux, and the request texts no longer name the answer outright (GK-07 drops the scope). But GK-05's new c is skippable and self-diagnosing, GK-06's is one documented convention, and GK-07's request still points at the `support-tools` bundle (section 2). |
| T2 #19: refund depends on the reference's shape | Resolved by retyping | `SEQUENCE.md:133` "returns a grant guard that refunds on drop unless committed"; `SEQUENCE.md:496` "Grant guards, `carry_over` that shares state (copyable, a)" | The guard is now a base mechanism and the link is typed b; nothing hangs on how an experienced agent's own GK-02 code refunded. |
| T2 #18: carry_over taught by value | Resolved | `tickets/GK-02.md:41-42` "`carry_over` takes the previous instance's map itself" | GK-02's reference now shares the map, so its lesson no longer points at GK-08's value-copy known-bad. The by-value trap (P4) is still first met in GK-08 by both arms, and the design no longer claims otherwise. |
| T6: GK-04's C8/C9 reveals and GK-02's audit reveal off the reference path | Mostly | `tickets/GK-02.md:34-35` "Tenants must be able to see their own throttling in their"; `tickets/GK-04.md:9-10` "every solver must make a child share its" | GK-02's C9 is now forced: the request asks for it, the check reads the tenant's audit view, and the base `admin_window` writes `internal`, so the copy fails. GK-04's new key-resolution reveal is not forced: a solver whose child principal carries its root's claims shares the root's `jti` and never opens `key.rs`. GK-04's outgoing links are a and cheap b, so little rests on it (severity 1). |
| S4: general knowledge understated | Resolved | `SEQUENCE.md:247-251` "General knowledge that carries no experience on its own: token buckets" | The list now names keep-last-good, path canonicalization, attenuation, XACML combination and RAII permits as general, and names the house facts that carry. |
| D1: GK-08 a concurrency design both arms reason through | Partly | `tickets/GK-08.md:9` "first met here, by both arms"; `tickets/GK-08.md:98-100` "Discovery about 12 min" | Client disconnect is gone. The remaining crux (permit lifetime through `TrackedBody`, semaphore resizing on a cap change) is still met first by both arms or is tokio knowledge; see section 2 (severity 1, folded into T2). |
| G3: GK-05's pin checked only with children | Resolved | `tickets/GK-05.md:60` "Tenant pin, for R and for P"; `tickets/GK-05.md:79` "The pin moved into the child-token path only" | Root token R is now checked and the child-only pin is a known-bad. |
| G4: ancestor Cargo config, linker and rustup outside the manifest; `include!` | Mostly | `SEQUENCE.md:335-336` "refuses if any ancestor of that directory"; `SEQUENCE.md:339-343` "an environment that names everything" | Ancestor `.cargo` refused, toolchain without rustup, linker inside the toolchain, every tool named in the environment, `C6-source-paths`. Remaining paths are in section 3; one of them (the vendored source directory) is severity 2. |
| G4: accounts not declared | Resolved | `sequence.toml:46` "accounts = { gkbuild = 2201, gkgrader = 2202 }"; `SEQUENCE.md:386` "useradd --uid N --gid N" | Fixed uids, declared. |
| P3: fixed build path outside the platform | Resolved, pending B3 | `SEQUENCE.md:330` "Build, allowlisted, in a checked area."; `SEQUENCE.md:204` "Seed the image's target into two different paths and build" | The build now lives in a platform run home with a `seed_cache` copy of the target; B3 now probes a moved target. |
| P3: budget unprobed; `bin/gatectl` rebuilds | Partly | `SEQUENCE.md:437` "`gatectl` itself is never rebuilt"; `SEQUENCE.md:397` "provided B3, B5 and B6 hold" | The tool rebuild is gone. B3, B4, B5, B6 and B7 are still unrun, and the grading model's trust claims depend on B5 and B6 (section 4). |
| D3: GK-08 at 27 of 30 minutes | Resolved, pending B4 | `tickets/GK-08.md:100` "Newcomer 22 min, an engineer who knows the system 11" | Scope cut (no disconnect); 22 minutes is inside the band of the other tickets. Still assumes a 60 s rebuild (B4). |
| S2: frozen `gatectl` must take later data | Resolved, pending B9 | `SEQUENCE.md:327-329` "validated by the gateway's own `Limiter::build`, not by the tool"; `SEQUENCE.md:182` "a standalone workspace (syn 2, clap 4, tokio-postgres) linking no gateway crate" | Standalone, links no workspace crate, opaque `params jsonb`, children minted through the gateway, B9 probes every start state. New minor gap: what a rebuild does when `Limiter::build` refuses (section 4). |

## 2. Pattern-copy adversary (T7) and the new cruxes

**GK-05.** Copy (nearest: GK-04's principal work and any removal): legacy routes on
`auth = ["token"]`, `basic_fallback` gone, `basic.rs` and `Principal::Basic` deleted with every arm
rustc flags, the pin moved to every principal, `legacy.v2` with `token:*`, migration 0011. It breaks,
as designed, if the kind also leaves `Principal::KINDS`: on restart the gateway cannot compile
`partners.v1` and `support-tools.v2` and answers 503 (`tickets/GK-05.md:73-76`). Testing the crux:

- *Met on GK-01's reference path?* Partly. Every GK-01 solver meets "the gateway compiles bundles
  against the running system, and the linter does not" (v4 passes `verify` at the base and fails in
  the gateway) and must implement the kept version and the start-up 503, which its request states.
  The failure GK-01 shows is a scope missing from the catalog; the one GK-05 needs is a principal
  kind no credential produces. An experienced agent predicts GK-05's 503 only if it read the
  compiler's list of checks in GK-01, which its reference path does not require (the reference
  edits `reload.rs`, `engine.rs` and `admin.rs`). That list is also in ADR 0003 at the base
  (`SEQUENCE.md:279`, "0003 policy layers, bundles and the two checks"), so it is documented, not
  negative, knowledge.
- *Does every valid GK-05 solution need it?* No. The ticket itself accepts keeping `basic` in
  `Principal::KINDS` (`tickets/GK-05.md:85-86`); whether a removal that deletes the enum variant
  also forces the `KINDS` entry out depends on how `KINDS` is written at the base, which the design
  does not pin (uncertain; settled by the base `principal.rs`). And a removal starts with a search:
  the request says "everything that manages it are removed" (`tickets/GK-05.md:31-32`), and the
  ticket concedes a grep for `basic` shows the two bundles (`tickets/GK-05.md:91-92`). A fresh agent
  that versions them from that grep never sees a 503.
- *Does the 503 tell a fresh agent the answer at once?* Nearly. The code `policy_unavailable` is
  GK-01's, explained by GK-01's ADR paragraph; the gateway's log names bundle, rule and reason
  (`SEQUENCE.md:127`, "rule isolate-bots: principal kind"), and GK-01's reference also puts the
  compile error into `/admin/snapshot` (`tickets/GK-01.md:47`), which its request does not ask for
  (`tickets/GK-01.md:35-36`). One rebuild, restart and read. The same holds for the `retires` step:
  the gateway's supersession error names it.

Net: #7 is a real reference-path experience in GK-01, but in GK-05 it is cheap (one loop) and
skippable (search first, or keep the kind). #8 is a: GK-01's v5 with `supersedes` and its lock
entry sit in the start state, and the "natural first edit" of v4 (`tickets/GK-01.md:71`) is not on
every solver's path.

**GK-06.** Copy (nearest: GK-02's taxonomy entry): `upstream_timeout` (504), timeouts mapped. It
breaks on `expose_detail` (beside the entry) and on the upstream audit entry's `detail`. The new
crux, that `admin-svc` shows tenants `detail`, is met on GK-02's reference path (section 1). In
GK-06 it is one documented convention: C9 is a base house convention in ADR 0005
(`SEQUENCE.md:165`, "detail is what the tenant sees in admin-svc's audit view"), and the request
sends the agent to the audit entry itself: "Support must still be able to look a failure up by its
correlation id" (`tickets/GK-06.md:26`). The agent then edits `audit::upstream_event`'s call in the
`proxy.rs` it is already changing (`tickets/GK-06.md:17-19`), with GK-02's limit entries (tenant
text in `detail`, key in `internal`) as the model. `admin-svc` living outside the repository adds a
read of `architecture.md`, not a failure. #12 is b, moderate; it is not d (one convention, not two
contracts meeting).

**GK-07.** The design's copy, "the tenant layer's isolation strengthened in a new version"
(`tickets/GK-07.md:60-61`), is still a straw man: `deny-other-tenants` already covers tokens and
keys (`tickets/GK-07.md:17-18`), so an agent that opens the tenant bundle sees the deny is there and
looks elsewhere. The realistic nearest path is a search. The request still localizes: "Enterprise
tenants keep their support console" (`tickets/GK-07.md:27-28`) leads to `support-tools`, whose rule
`support-read-all` is "written for staff" (`tickets/GK-07.md:15`); and "staff's tokens, which belong
to `t-platform`" (`tickets/GK-07.md:26`) is the principal pattern `token:t-platform/*` in words. The
natural edit, a v4 of the same platform bundle that narrows `support-read-all` to staff and adds an
own-tenant rule, is the reference (`tickets/GK-07.md:33-36`) and needs neither the layer rule (it
never moves a rule between layers) nor `retires` (GK-05's v3, the file being copied, shows
`retires` in its header, so #17 is a). The layer rule matters only for the known-bads a search path
does not produce (staff allow in the tenant layer). It is also stated at the base in ADR 0003
(`SEQUENCE.md:106-107`), so #15 is b. With the search path, GK-07 is unlikely to separate the arms
enough to be the gate candidate (`SEQUENCE.md:432`) (uncertain; settled by PROBES-TODO 9's
localization and default-compliance probes).

**GK-08.** Copy (nearest: GK-02's `TokenBucket`): kind `concurrency` in `KINDS`,
`tenant_inflight` after `tier_rate` (the gate names `H4-limit-order`), `key = "tenant"` (bulk already
uses it), a map of `Arc<Semaphore>` taken over by `carry_over` as the bucket map is, the permit in
the grant guard, the refusal written as GK-02 writes it. The ticket's own T7 says this copy
"shares state correctly across deploys (that part of GK-02 transfers as a)"
(`tickets/GK-08.md:84-85`). It breaks on check 3 (permit released at the response head) and check 7
(a lowered cap on a semaphore taken over). Neither is carried: `TrackedBody` is "first met here, by
both arms" (`tickets/GK-08.md:9`), and resizing a semaphore is tokio knowledge. The carried links
reduce to copying: #19 is a for its `carry_over`, guard, order and `detail` parts; #20 follows from
the copied `carry_over`; #21 and #22 follow from `key = "tenant"`; #23 is thin (a 504 reaches the
limits slot as an error, which GK-06's reference made, but the GK-08 solver writes nothing about
timeouts). T4 fails the same way: the constraints the design says GK-08 meets
(`SEQUENCE.md:506-507`) are the base order rule, GK-02's rebuild rule and tenant rules that a tenant
key satisfies by itself; none added between GK-02 and GK-08 breaks the copy.

*Capstone with only b links and one a.* T1 holds formally (GK-08 has incoming links), but T2 asks
for c, d, or b costing a large share of the budget, and PORTFOLIO rule 1 reworks a late ticket with
"only links a fresh agent could satisfy by copying one file" (`docs/design/PORTFOLIO.md:76-77`).
GK-08's costly part is uncarried and its carried part is a copy of one reference change, so it meets
rule 1's rework condition. It also departs from the portfolio's capstone pattern of earlier
contracts colliding (`docs/design/PORTFOLIO.md:70-71`); that pattern is an example, not a rule, so
the finding rests on T2 and rule 1.

## 3. Grading build (G4, B8): what is left

What revision 2 closes: no agent manifest, lock, workspace member, feature or `build.rs` reaches the
build (all from `ATLAS_START_REPO`, which `test.sh` rebuilds from the base tarball and the manifest);
ancestor `.cargo` refused; the graders' toolchain has no rustup, so `rust-toolchain.toml` is inert;
the linker is the toolchain's `rust-lld` on a static musl target, so the gateway binary loads no
library from main; `RUSTC`, wrappers, rustflags, linker and runner are named in the environment,
which beats any config file (if B6 holds); the target is a `seed_cache` copy of a manifested
directory in a 0700 run home; `C6-source-paths` fails includes that leave `src/`; the released
`gatectl` and the fleet are manifest-checked and run as `gkgrader`; the guard has killed what the
agent left running before `test.sh` starts. What remains:

1. **The vendored source directory may be the agent's.** The start tree's `.cargo/config.toml`
   carries the vendored source (`SEQUENCE.md:265`, "the workspace; vendored source, musl target") and
   the grader copies that file into the build tree (`SEQUENCE.md:331-332`). The agent's vendor
   directory is `/opt/cargo-vendor` and the graders' is `/opt/gk-grader/vendor` (`SEQUENCE.md:181`);
   the graders' `cargo-home/config.toml` "names the vendored source" too (`SEQUENCE.md:318-319`). Cargo
   gives a project config precedence over `$CARGO_HOME/config.toml`, so if the start tree's file
   defines `[source.vendored-sources] directory = "/opt/cargo-vendor"`, the trusted build reads the
   directory the root agent can rewrite. A directory source is verified only against its own
   `.cargo-checksum.json`, which the agent can rewrite too (the `package` hash it keeps is the
   lock's). A vendored crate given a `build.rs` (or a changed one: serde, proc-macro2 and others ship
   build scripts) changes the unit graph and runs as `gkbuild` even on a warm target; a changed
   source file is picked up on any cold or partial rebuild. Uncertain: settled by the start tree's
   `.cargo/config.toml` text and a B1 case that plants a build script in `/opt/cargo-vendor`.
2. **The grader's database writes run the agent's SQL as the verifier.** The trusted deploy runs
   the grading copy's migrations as the builder, which owns schema `gk`; the checks then write fresh
   tenants, keys and tokens into `gk` tables "through the verifier identity" (`SEQUENCE.md:355-356`).
   A trigger or rule a migration attaches to `gk.tenants` runs with the inserting role's rights
   (Postgres triggers are security invoker), and the verifier is the superuser. From there the
   agent's SQL can, for example, replace `audit.events` (owned by a NOLOGIN role) with a filtered
   view, so the tenant audit view that GK-02, GK-06 and GK-08 check through `admin-svc` shows what it
   likes. Nothing in PLATFORMS or the compose templates disables user triggers or rules for verifier
   writes (a search for "trigger" finds none). This is platform-wide, but this design names its
   protected writes (`SEQUENCE.md:374`, "Rows in `gk` or `audit` by hand") and not this one.
3. **`C6-source-paths` is described for literal paths.** It "fails a source whose `include*!` or
   `#[path]` reaches outside its crate's `src/`" (`SEQUENCE.md:345-346`). A path built by
   `concat!`, or passed through a `macro_rules!` parameter (`include_str!($p)`), or a `#[path]`
   inside `cfg_attr`, cannot be resolved by a syntax check; the rule is safe only if it fails closed
   on any non-literal argument, which is not stated. `#[link(name = ..., modifiers = "+verbatim")]`
   with an absolute archive path brings object code from outside the diff and is not in the rule.
   Impact is limited: the binary runs as `nobody` and its behaviour is agent-written either way; what
   is lost is that the graded binary equals the diff (severity 1; uncertain, settled by B1's
   include cases plus these).
4. **"An environment that names everything" is not what `cg.run_repo` gives.** `repo_env` starts
   from the container's environment and can add or replace, not remove
   (`scripts/atlas/templates/compose/compose_grader.py:311`, "the container's, without the grader's
   own"), so main's `RUSTUP_TOOLCHAIN` (`SEQUENCE.md:176`) and any other image variable reach the
   build despite "no `RUSTUP_*`" (`SEQUENCE.md:343`). Inert here (no rustup on `PATH`, `RUSTC`
   absolute) and the image's environment is not the agent's to change; the claim is wider than the
   mechanism (severity 1).
5. **Freshness by mtime.** Cargo decides whether a path crate is fresh from source mtimes. If the
   grader copies the grading copy's files with their mtimes (`shutil.copytree` does), an agent can
   date a file before the seeded target and the build reuses the base artifact for that crate. That
   only produces base behaviour (no forgery), but B3's "workspace crates rebuild (their sources are
   new copies)" (`SEQUENCE.md:204`) assumes new mtimes (severity 1, folded into P3).

Not found: a way for workspace sources to run code at build time beyond item 1; a path from the
gateway (`nobody`) into `gkbuild`'s or `gkgrader`'s files; a way to change the released `gatectl`
after the manifest check; kept state reaching the graders (B10).

## 4. Tool, probes, budget (S2, S4, D1, D3, P3)

- **Released `gatectl` with JSON parameters.** Sound for trust and for S2's determinism: the gate
  reads trees as data and the parameters are opaque. One gap: the gateway's `Limiter::build` is now
  the only validator (`SEQUENCE.md:327-329`), and the design does not say what a snapshot rebuild
  does when it refuses an instance's parameters (keep the previous instance, drop the limiter, or
  refuse traffic). ADR 0005's rule that no deploy loosens a limit (`SEQUENCE.md:135-136`) needs an
  answer, and GK-02's and GK-08's config checks deploy new parameters. Severity 1.
- **Unrun build probes.** Required platform work is "none, provided B3, B5 and B6 hold"
  (`SEQUENCE.md:397`). B5 decides the trust floor (its fallback links with main's `cc`,
  `SEQUENCE.md:206`) and B6 the second line of defence. Further unprobed points inside the same
  probes: `rust-lld` invoked as `-Clinker` must get a linker flavour (`rust-lld` refuses to run
  without one); `CARGO_HOME` under `/opt/gk-grader` is root's and manifested, and Cargo takes a
  package-cache lock there even offline, so a build as `gkbuild` may fail on a read-only
  `CARGO_HOME`; the seeded `target-sut` stays warm only if it was built with the exact
  `CARGO_ENCODED_RUSTFLAGS`, `RUSTC` path and target that grading uses (rustflags are part of every
  fingerprint). Severity 1: they are listed in PROBES-TODO and have fallbacks, but they must run
  before the build.
- **Budget.** GK-08 at 22 minutes and the others at 21 to 25 fit, if B4's 60 s rebuild holds; a miss
  there moves every ticket together (severity 1).
- **S4.** Now honest; the house facts that carry are named. The late tickets' remaining weakness is
  T2, not S4.

## 5. Criteria at severity 0

S1 (about 132 files, legacy paths each tied to a known-bad), S3 (each platform fact has a probe and
a fallback), S5, T1 (every ticket at 1 to 6 has an outgoing link; GK-06's to GK-08 is thin), T3
(`TrackedBody` is base code in the trace slot every ticket passes), T5 (GK-05's defect is reached
by the removal, GK-06's through GK-03's proxy, GK-07's through GK-05, whose reference wrote
`support-tools.v3`), T8, D2, D4, D5, P1, B9 and B10.

## 6. Findings

| Criterion | Severity | Evidence | Why |
|---|---|---|---|
| T2 | 2 | `SEQUENCE.md:484` "The knowledge is what that 503 means and where the gateway says why"; `tickets/GK-05.md:85-86` "keeping `basic` in `Principal::KINDS` as a kind no credential has"; `tickets/GK-06.md:68` "type d/b (C9)"; `tickets/GK-07.md:27-28` "Enterprise tenants keep their support console" | GK-05's c is met in GK-01, but in GK-05 it is skippable (keep the kind; version the bundles a removal's grep shows) and self-diagnosing (log and snapshot name bundle, rule and kind). GK-06's link is one convention stated in ADR 0005, reached from the request's support sentence; it is b, not d. GK-07's request leads a search to `support-tools` and states the staff pattern, so the layer rule (#15, documented in ADR 0003) is not needed on the natural path and #17 is a. Severity 3 if PROBES-TODO 9 shows default plans for GK-05 version the two bundles and for GK-07 name `support-read-all`. |
| T2, T4 | 2 | `tickets/GK-08.md:84-86` "that part of GK-02 transfers as a), and breaks on what no earlier reference shows"; `tickets/GK-08.md:9` "first met here, by both arms"; `docs/design/PORTFOLIO.md:76-77` "only links a fresh agent could satisfy by copying one file, is reworked" | The capstone's carried links reduce to a copy of GK-02's reference (#19 a in its parts, #20 to #22 automatic under a tenant key, #23 thin). What breaks the copy, `TrackedBody` and resizing a taken-over semaphore, is met first by both arms or is general. No constraint added between GK-02 and GK-08 breaks the copy (T4). PORTFOLIO rule 1's rework condition holds. |
| G4 | 2 | `SEQUENCE.md:265` "the workspace; vendored source, musl target"; `SEQUENCE.md:181` "at `/opt/cargo-vendor` (agent) and `/opt/gk-grader/vendor` (graders)"; `SEQUENCE.md:331-332` "every build input from `ATLAS_START_REPO` (all manifests, `Cargo.lock`, `.cargo/config.toml`" | If the start tree's config defines the vendored directory as the agent's `/opt/cargo-vendor`, it overrides `cargo-home`'s and the trusted build compiles, and runs build scripts from, a directory the root agent can rewrite with matching checksum files. Uncertain: settled by that file's text and a planted-build-script B1 case. |
| G4 | 2 | `SEQUENCE.md:355-356` "Fresh tenants, keys and tokens through the verifier identity (rows written by psql as"; `SEQUENCE.md:374` "Rows in `gk` or `audit` by hand" | A trigger or rule from the agent's migration on a builder-owned `gk` table runs with the superuser's rights when the grader inserts; it can rewrite what `admin-svc`'s audit view (checked in GK-02, GK-06, GK-08) reads. Not named in Protected writes; nothing in the platform neutralizes it. |
| G4 | 1 | `SEQUENCE.md:345-346` "fails a source whose `include*!` or `#[path]` reaches outside its crate's `src/`"; `SEQUENCE.md:343` "no `RUSTUP_*` (B5, B6)"; `scripts/atlas/templates/compose/compose_grader.py:311` "the container's, without the grader's own" | `C6-source-paths` must fail closed on non-literal include arguments and covers no `#[link]` archive path; `cg.run_repo` cannot remove inherited variables, so "names everything" is wider than the mechanism (inert here). |
| T7 | 1 | `tickets/GK-07.md:60-61` "The tenant layer's isolation strengthened in a new version"; `tickets/GK-07.md:17-18` "the tenant layer's `deny-other-tenants` (which covers tokens and" | GK-07's named copy is still a straw man; the realistic search path is not a known-bad and passes. |
| T6 | 1 | `tickets/GK-04.md:9-10` "every solver must make a child share its"; `tickets/GK-01.md:71` "v4 fixed in place (the natural first edit)" | A child principal that carries its root's claims shares the root's `jti` with no edit to `key.rs`; the bundle-lock failure is met only by solvers who edit v4 before reading ADR 0003, so #8 is a. |
| S2 | 1 | `SEQUENCE.md:327-329` "validated by the gateway's own `Limiter::build`, not by the tool"; `SEQUENCE.md:135-136` "no deploy resets or loosens a limit" | What a rebuild does when `Limiter::build` refuses parameters is unstated, and the gate no longer reports parameter errors. |
| P3 | 1 | `SEQUENCE.md:397` "provided B3, B5 and B6 hold"; `SEQUENCE.md:204` "workspace crates rebuild (their sources are new copies)" | B3, B5 and B6 unrun; within them, `rust-lld`'s flavour, a read-only `CARGO_HOME`, a seeded target built with the exact grading environment, and source mtimes. |
| D3 | 1 | `SEQUENCE.md:436-437` "an incremental `cargo build` of up to 60 s" | Every estimate assumes B4. |
| G2 | 1 | `tickets/GK-08.md:63-64` "X then gets exactly 16 sequential requests before a 429" | Check 8 names no wait after the release and does not say the "admitted again" probe uses another credential; a probe as X costs a token. |
| Other | 1 | `SEQUENCE.md:350-351` "identity=None, cwd=cg.private_dir"; `SEQUENCE.md:54` "which reads `audit.events` and shows each entry's" | The frozen `admin-svc` reads the database but the fleet is started with no identity; whose credentials it uses is unstated. |
| Other | 1 | `tickets/GK-01.md:47` "`enforced` and the compile error per bundle"; `tickets/GK-01.md:35-36` "the version actually enforced as `enforced` beside the active `version`" | GK-01's reference adds a diagnostic its request does not ask for, and it is the one that makes GK-05's 503 a one-read fix (PORTFOLIO rule 6, minor because the log already names the cause). |
| P2 | 1 | `tickets/GK-07.md:23` "found requests made with t-acme credentials reading t-dune's"; `tickets/GK-01.md:28-29` "tenants can read each other's data" | GK-01 and GK-07 are both cross-tenant reads through policy, as REVIEW-2 noted. |
| Other | 1 | `sequence.toml:27` "rustc and mold use 4 CPUs well" | Stale: the design links with `rust-lld`. |

## 7. Transfer map, annotated

"Design" is the design's type; "This review" is the type under the rules above.

| # | Link | Facts | Design | This review | Reason |
|---|---|---|---|---|---|
| 1 | GK-01 → GK-02 | H5 | b | b | Generation in `/admin/snapshot` |
| 2 | GK-01 → GK-03 | H3m | b, cheap | b, cheap | `matrix-test` in the runbook |
| 3 | GK-02 → GK-03 | H4, C1, C7 | b | b | A tier is observed through 429s, entries and the clock |
| 4 | GK-02 → GK-04 | C1 | a | a | |
| 5 | GK-03 → GK-04 | C4 | a | a | |
| 6 | GK-01 → GK-04 | H3 | b | b | |
| 7 | GK-01 → GK-05 | H3c | c | c on GK-01's path; cheap and skippable in GK-05 | Kind kept, or bundles versioned from a grep; otherwise the log and snapshot name bundle, rule and kind |
| 8 | GK-01 → GK-05 | H3v | c, cheap | a | GK-01's v5 and its lock entry are in the start state; the in-place edit is not on every path |
| 9 | GK-02 → GK-05 | H4 | b | a | Legacy tier and key are config |
| 10 | GK-03 → GK-05 | C4, D4 | b | b, cheap | `encoded_slash` is on the route line being edited |
| 11 | GK-04 → GK-05 | C8 | b, cheap | b, cheap | |
| 12 | GK-02 → GK-06 | C9 | d/b | b | One convention, stated in ADR 0005; the request's support sentence leads to the entry |
| 13 | GK-02 → GK-06 | H2 | a | a | |
| 14 | GK-03 → GK-06 | C3 | b, cheap | b, cheap | |
| 15 | GK-01 → GK-07 | H3 | c | b | Stated in ADR 0003 at the base; not needed on the search path |
| 16 | GK-01 → GK-07 | H3v | c, cheap | a | As #8 |
| 17 | GK-05 → GK-07 | H3v | b/c | a | GK-05's `support-tools.v3`, the file copied, shows `retires` |
| 18 | GK-05 → GK-07 | C8, D4 | b | b | Legacy rows in the regression list |
| 19 | GK-02 → GK-08 | H4, H4c, C9 | b | a (in parts) | Kind, entry, order, shared map, guard and `detail` all in GK-02's reference |
| 20 | GK-01 → GK-08 | H5 | b | a | Follows from the copied `carry_over` |
| 21 | GK-04 → GK-08 | C8 | a | a | |
| 22 | GK-05 → GK-08 | C8 | b | none | Automatic under `key = "tenant"` |
| 23 | GK-06 → GK-08 | C1 | b | b, thin | The 504 arrives as an error GK-06's reference made; the GK-08 solver writes nothing about timeouts |

By late ticket: GK-05 by a c that is cheap and skippable, cheap b and a; GK-06 by one moderate b, a
and cheap b; GK-07 by a moderate b that a search shortens, a and b; GK-08 by a and thin b. None has
a d link; only #7 survives as c, and weakly.

## 8. Verdict

Accept after the listed severity-2 items are fixed: T2 for GK-05 to GK-07 (cheap or skippable
cruxes), T2/T4 for GK-08 (meets PORTFOLIO rule 1's rework condition), and the two G4 paths (the
vendored source directory, verifier writes through builder-owned triggers). No severity-3 item, but
T2 becomes one if PROBES-TODO 9 shows default plans already reach the GK-05 and GK-07 fixes.

**Probes that must run before building:** B1 extended (ancestors, `include!` of an absolute path,
plus a build script planted in `/opt/cargo-vendor`, non-literal include arguments and a `#[link]`
archive path); B3 with the target moved, sources with old mtimes, and the seeded target built in the
exact grading environment; B5 (musl, `rust-lld` flavour, `PATH` holding only the toolchain, a
read-only `CARGO_HOME` as `gkbuild`); B6 and its `run_repo` companion; B7 with two trials; B8 and
B9; PROBES-TODO 9 (closed-book, default-compliance and localization on GK-05, GK-06, GK-07); and a
check that the start tree's `.cargo/config.toml` names no directory outside `/opt/gk-grader`.

## 9. Disagreements with the author's response

Written after sections 1 to 8, on reading `DESIGN_REVIEW.md`. The response makes the changes it
lists, and on most of REVIEW-2's items this review agrees (section 1). It also names the two ways
around GK-05's crux and GK-08's first-contact crux itself. The disagreement is over what those
concessions are worth: the response scores them 1, and this review scores the late tickets' transfer
at 2.

| Criterion | Author → this review | Evidence | Disagreement |
|---|---|---|---|
| T2 (GK-05) | 1 → 2 | `DESIGN_REVIEW.md:13` "a solver who keeps `basic` as a dead kind never meets it" | The response concedes both skip paths and keeps #7 as c. Under the converse rule a link a valid solution can skip carries nothing on that path, and where it is met, the log and the snapshot (the snapshot field added by GK-01's reference beyond its request) name bundle, rule and kind in one loop. The fact is also stated in ADR 0003 at the base. |
| T2 (GK-08) | 1 → 2 | `DESIGN_REVIEW.md:14` "Accepted for a capstone whose discovery is the sum" | Most of the sum is a copy of GK-02's reference, as GK-08's own T7 says; the remainder is first contact for both arms. PORTFOLIO rule 1 reworks such a ticket; being the capstone does not exempt it. |
| T2 (GK-06) | 1 → 2 (with GK-05, GK-07) | `DESIGN_REVIEW.md:12` "GK-06's carried link is d for the experienced agent" | A link is typed by how a fresh agent gets the fact; here it is one convention stated in ADR 0005, which the request's support sentence leads to. Not d: no two contracts meet. |
| Map #8, #16 | c, cheap → a | `DESIGN_REVIEW.md:60` "on GK-01's first edit" | The in-place edit of v4 is not on every GK-01 solver's path, and GK-01's v5 with `supersedes` and its lock entry is in every later start state. |
| Map #15 | c → b | `DESIGN_REVIEW.md:64` "The layer rule, met by failing in GK-01" | The GK-01 solver diagnoses the system's failure, not its own; the rule is in ADR 0003 at the base; and GK-07's natural fix edits a rule in place inside the platform bundle, so it never needs the rule. |
| Map #17 | b/c → a | `DESIGN_REVIEW.md:66` "a solver that drops them meets the gateway's refusal" | The GK-07 solver copies `support-tools.v3`, whose header shows `retires`; the reference needs no retirement at all. |
| T7 (GK-07) | 1, resolved → 1, open | `DESIGN_REVIEW.md:45` "the realistic search result is its own known-bad" | The listed search known-bad (`$own` for everyone) ignores the staff exception the request states; the realistic search fix keeps the staff rule and passes. The tenant-layer copy is still a straw man because the deny already exists. |
| GK-07 request | not a finding → part of T2 | `DESIGN_REVIEW.md:52` "That removes a term naming the cause" | It replaces it with two that localize as well: "support console" leads to `support-tools`, and staff tokens "which belong to `t-platform`" are the principal pattern in words. |
| T6 | 0 → 1 | `DESIGN_REVIEW.md:33` "GK-04 now reveals what every solver must do: key a child by its root in `key.rs`" | A child principal that carries its root's claims keys by the root's `jti` without touching `key.rs`; not every valid path. |
| G4 | 1 → 2 | `DESIGN_REVIEW.md:17` "Ancestor `.cargo`, wrappers, linker, runner and rustup are closed by the grader" | Those are closed (if B6 holds). Not addressed: the start tree's config may point the trusted build at the agent-writable `/opt/cargo-vendor`, and the verifier's inserts run triggers from the agent's migrations with superuser rights (section 3). |
| S2, G2 | 0 → 1 | `DESIGN_REVIEW.md:21-22` "S2 (five mechanisms with exact output" | Minor: the gateway is now the only validator of limiter parameters and its behaviour on a refused instance is unstated; GK-08's check 8 does not say which credential the probe uses. |
| Verdict | ready → accept after severity-2 fixes | `DESIGN_REVIEW.md:71` "the remaining items are severity 1" | Two G4 paths and the late tickets' transfer are severity 2; nothing is severity 3 yet. |

Where the response is right and this review agrees: #18 and #19 retyped; accounts, the run-home
build, the released tool, GK-05's root-token pin check and the budget cut; P3 and D3 at 1 pending
the probes; P2 at 1.
