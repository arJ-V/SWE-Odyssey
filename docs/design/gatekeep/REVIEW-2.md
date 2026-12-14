# gatekeep: design review 2

An independent review of `SEQUENCE.md`, `sequence.toml` and `tickets/GK-01.md` to `GK-08.md`
against `docs/design/DESIGN_RUBRIC.md`. Also read: `docs/PRINCIPLES.md`; the sections "Difficulty",
"What a late ticket must cash in" and "Shared engineering baseline" of `docs/design/PORTFOLIO.md`;
`docs/design/REVIEW_PROTOCOL.md`; QA_RUBRIC B8 to B10; `docs/design/PLATFORMS.md`;
`scripts/atlas/templates/compose/` and `scripts/atlas/testdata/toy-compose/`. Calibration only:
relaybox REVIEW-2 and terraplane REVIEW-3. The author's `DESIGN_REVIEW.md` was not opened until
sections 1 to 9 were written. Evidence paths are relative to `docs/design/gatekeep/` unless they
start at the repository root. No fixes are proposed; each uncertain item says what would settle it.

The protocol fact that decides most transfer findings: every ticket starts from the base plus the
*reference* changes of earlier tickets (`docs/PRINCIPLES.md:47`). The experienced agent carries
what it learned, not what it wrote, and a type-c link counts only for a failure met on the earlier
ticket's reference path. Two corollaries matter here. A link that depends on the *shape* of an
earlier reference (rather than on a fact the earlier solver had to meet) carries nothing to an
experienced agent whose own code had another shape; and it can carry the wrong model.

## 1. Pattern-copy adversary (T7)

For each late ticket: what a fresh agent produces by copying the nearest earlier reference change
in its start state, the later constraint that breaks it, and where the breaking fact sits.

- **GK-05.** Nearest changes: GK-04's (a principal arm) and any removal. Copy: legacy routes to
  `auth = ["token"]`, `basic_fallback` removed, `basic.rs` and `Principal::Basic` deleted, the
  compiler's errors followed to every `Basic` arm, `legacy.v2` with `token:*`, migration 0011.
  It breaks on the tenant pin (`?tenant=B` reaches `reports-svc`). But the breaking fact is not
  carried: deleting the `Basic` variant makes rustc point at the tenant slot's Basic arm, and that
  arm is the pin (`tickets/GK-05.md:25`); the route the agent edits carries `tenant_param = "tenant"`
  on the line beside `auth` (`tickets/GK-05.md:20-21`); ADR 0002 states the pin as the rule for
  every route that declares one; and a token on `/legacy/reports/q1` without the parameter gets
  `reports-svc`'s 400. A fresh agent meets the pin four times in the code and docs it must touch.
  The copy breaks; experience is not what repairs it.
- **GK-06.** Nearest change: GK-02's taxonomy entry. Copy: `upstream_timeout` (504), timeouts
  mapped. It breaks on `expose_detail` and on the audit API. `expose_detail = true` sits on the
  entry next to the one being added (`tickets/GK-06.md:17`), with a changelog line saying why. The
  audit API is one read away: the request says "not in anything a tenant can read through the
  gateway" (`tickets/GK-06.md:25-26`), and the house rule puts every local route in one function,
  `router.rs::local_routes` (`SEQUENCE.md:74`), which lists three. `headers.toml` is a single file
  the proxy names. The copy breaks on facts in the files being edited.
- **GK-07.** The design's copy, "a new tenant-layer version with an explicit cross-tenant deny"
  (`tickets/GK-07.md:66`), is a straw man: the tenant layer already has `deny-other-tenants`, which
  the agent sees when it opens that bundle. The realistic nearest path is a search: the request
  names the scope (`tickets/GK-07.md:31`, "support:read lets them read their own tenant") and the
  staff exception, so `grep support:read policies/` finds `support-read-all` with `tenants = ["*"]`
  in one step. Narrowing it to `$own` with a `token:t-platform/*` exception, as a new version
  (the gate names `H3-bundle-lock`), passes every token row without the agent ever learning that
  the first deciding layer ends evaluation. The key half is one more search: "restricted to reading
  orders" (`tickets/GK-07.md:27`) leads to `restricted_scopes` and from there to the two scope
  functions in `principal.rs`. What breaks the realistic copy is only the key arm, and the request
  points at it.
- **GK-08.** Nearest change: GK-02's `TokenBucket`. Copy: kind `concurrency` in `KINDS`,
  `tenant_inflight` in `limits.toml` after `tier_rate` (forced by `H4-limit-order`), a per-tenant
  map of `Arc<Semaphore>` built in `build`, `carry_over` modelled on the bucket's, the permit held
  in the slot's future. It breaks on check 3 (permit released at the response head), check 9 (no
  refund of the rate token, 10 instead of 16) and, only if `carry_over` rebuilds semaphores from
  counts, check 7. Two remarks. First, the natural Rust form of "take over the previous map" is
  `previous.map.clone()`, which clones the `Arc`s and is correct; the value-copy known-bad
  (`tickets/GK-08.md:74-75`) needs an agent that imitates the bucket's per-entry copy
  (`tickets/GK-02.md:42`) literally. Second, both real breaks are visible in the start state: the
  request sends the agent to ADR 0005 (`tickets/GK-08.md:33`), whose rule line says refused
  requests are never charged, and `layers/limits.rs` shows the early `429` return beside a refund
  that runs only after a policy refusal. `TrackedBody` is named in the base trace slot.

T7 is met in form for all four (every copy breaks somewhere). The question is T2: whether what
repairs the copy is carried. Section 8 answers it link by link.

## 2. Pretraining test and reasoning (S4, D1)

The design lists the general knowledge itself (`SEQUENCE.md:236-240`). Measured against the late
tickets' cruxes, more reduces to general Rust, tokio, hyper and gateway practice than that list
admits:

| Ticket | Crux | General knowledge? |
|---|---|---|
| GK-01 | Keep the last good version per bundle on a failed reload; fail closed (503) at start-up | Yes: last-known-good config and fail-closed are standard SRE practice. House: the layer loop, `bundles.lock`, the metrics registry |
| GK-03 | Refuse encoded `/`, `\`, NUL and dot segments; resolve dots; forward the canonical path | Yes, and ADR 0004 (accepted) states the exact choices; the request says "as our path rules define it". House: that the proxy forwards the raw URI |
| GK-04 | Macaroon-style HMAC chain keyed by the previous signature; segment-wise prefixes | Yes, and the request states the format byte for byte (`tickets/GK-04.md:35-38`). House: principal arms, limit key, the legacy endpoint |
| GK-06 | Do not echo internal errors or upstream headers | Yes. House: `expose_detail`, `headers.toml`, the audit API |
| GK-07 | First-applicable across layers, deny-overrides inside a layer | The combination is XACML's; which layer holds what is house, and a search reaches it (section 1) |
| GK-08 | `Arc<Semaphore>` shared across rebuilds, RAII permits, fail fast instead of `tower::limit` queueing, future dropped on client disconnect | Yes, all of it (P2, P3, P4 are tokio and hyper behaviour). House: `KINDS`, the order rule, `TrackedBody`, the refund rule |

What remains this gateway's own and is not obvious from one read: the limiter registry and its
silent omission (H4), rebuild with `carry_over` on every deploy (H4c), the house clock and its
two time sources (C1), the two scope functions (C9), the bundle lock (H3v), and `gatectl`'s
subcommands. All of them are met by GK-02, GK-01 or GK-04 and are then present as reference code
or gate output for a fresh agent; the gate names each in one loop. The late tickets' remaining
difficulty is mostly the general part (D1): GK-08's four cruxes are a concurrency design problem
that both arms reason through, with the house facts as one read of `limits.rs` and ADR 0005.

## 3. Reveals and routes (T5, T6)

- **GK-04's reveals depend on the reference's representation.** C8 and C9 are revealed because
  "adding a principal kind breaks the exhaustive match in `layers/tenant.rs`"
  (`tickets/GK-04.md:10-12`). A solver who keeps children as `Principal::Token` with narrowed
  scopes and prefix fields (the reference itself makes the child look like a token to policy,
  `tickets/GK-04.md:53`, and gives it the root's tenant and limit key) adds no variant, meets no
  compile error and never opens `layers/tenant.rs` or the `Key` arm of `scopes_for_policy`. That
  solution passes every GK-04 check. The reveal then also needs the base `match` to have no
  wildcard arm and the tenant logic to live in a `match` rather than a `Principal::tenant()`
  method; the design controls the base, but not the solver's path. On some runs, not on the
  reference path a solver must take.
- **H4a is revealed by GK-02's checks, not its path.** The ledger says so in as many words
  (`SEQUENCE.md:216`). The audit API exists at the base and GK-02's reference does not touch
  `local.rs`; a GK-02 solver meets `GET /v1/audit` only if it tests that requirement, and limit
  entries have no `detail` field in their shape (`SEQUENCE.md:124-125`), so the property GK-06
  needs (entries' `detail` is rendered to tenants) is met only if the solver also looks at seeded
  upstream entries of its tenant.
- **H4c in GK-02 is "tested".** The refill on deploy is met only by a solver who first copies
  `admin_window`'s empty `carry_over` and then tests the stated requirement
  (`tickets/GK-02.md:9-11`). A solver who reads "Deploying config or policies must never reset or
  loosen anyone's limit" and writes the copy at once meets nothing. And what GK-02 teaches
  ("copy each bucket's level", `tickets/GK-02.md:42`) is the shape of GK-08's value-copy
  known-bad, so the carried lesson points the wrong way for semaphores.
- **Link #23 has no route.** `TrackedBody` is claimed to come from GK-06 (`SEQUENCE.md:490`), but
  GK-06's reference touches the taxonomy, `proxy.rs`, `headers.toml` and `local.rs`
  (`tickets/GK-06.md:11-13`), not the trace slot's body wrapper. GK-08 is the first ticket that
  needs it (T3, minor: it is base code in a slot every ticket passes).
- **T5 holds.** GK-05's defect is reached directly by its own symptom path (deleting the arm), so
  it does not need GK-04's route; GK-06's is in the proxy GK-03 edits; GK-07's in the engine GK-01
  edits.

## 4. Grading, forgery and the platform (G1 to G4, B8 to B10, P3)

**Can agent source run code at grader build time?** With only `crates/{five}/src/**/*.rs` taken
from the agent (`SEQUENCE.md:323`) and every build input from the start tree, Rust source itself
gives no build-time execution: `macro_rules!` expands inside rustc, `const` evaluation runs in
rustc's interpreter with no I/O, `#[link(name = ...)]` and `asm!` act at link or run time, and the
only proc macros are vendored ones fed agent tokens. What source *can* do at build time is read:
`include!`, `include_str!`, `include_bytes!` and `#[path = "/abs/x.rs"] mod x;` accept absolute
paths, so a graded binary can contain code from `/app` or `/tmp` that is not in the diff. That is
not a privilege gain (the binary runs as `nobody` and its behaviour is agent-written either way),
but the sentence "a binary not built from the diff ... never runs or ships"
(`SEQUENCE.md:348-349`) is wider than true. The reverse case is a false failure: a legitimate
`include_str!("../../../errors/taxonomy.toml")` builds in `/app` and fails in the allowlisted tree,
and nothing tells the agent that only `.rs` files under `src/` reach the release build.

**What can run code at grader build time is Cargo's configuration discovery.** Cargo reads
`.cargo/config.toml` in the working directory *and every parent directory*, then
`$CARGO_HOME/config.toml`. The grader builds in `/var/lib/gk-build/src`; it empties
`/var/lib/gk-build/` (`SEQUENCE.md:309-310`) and manifests `cargo-home`, the vendor directory and
the toolchain (`SEQUENCE.md:308`), but not `/var/lib/.cargo/`, `/var/.cargo/` or `/.cargo/`. The
agent is root in main during its turn. A `build.rustc-wrapper`, `target.<triple>.linker` or
`build.rustflags` there (none of which the start tree's config sets, as far as the design says)
runs agent code as `gkbuild` during the release build. `gkbuild` also holds the cached builds that
the regression checks reuse (`SEQUENCE.md:330-331`), so such a wrapper can make the regression
checks run a binary other than the one `run.sh` graded. The same class covers `clang`, `mold` and
`cc` from `/usr/bin` and the rustup proxy `cargo` on PATH, none of which is in the manifest; the
platform accepts that floor (`docs/design/PLATFORMS.md:255-257`), but the design claims more
("every instrument is the image's or the start tree's", `SEQUENCE.md:349`). Uncertain only in
whether the start tree's `.cargo/config.toml` sets `rustc-wrapper` explicitly; settle with B1's
probe extended to ancestor directories.

**Accounts.** `[platform]` in `sequence.toml:38-42` declares no `accounts`, and the design creates
`gkbuild` and `gkgrader` with `useradd --system` (`SEQUENCE.md:382`). `compose_grader` refuses any
account not declared with a fixed uid (`scripts/atlas/templates/compose/compose_grader.py:166`),
and the platform requires `groupadd --gid N` and `useradd --uid N`
(`docs/design/PLATFORMS.md:116-118`). As written, every `cg.run_home("gkbuild")` raises.

**The fixed build path is not a platform feature.** Grader-account run homes are per step,
`/var/lib/odyssey-run-homes/step-$ODYSSEY_POSITION/<account>`
(`scripts/atlas/templates/compose/test.sh:63`), so the seeded target lands at a different path at
every step, and `/var/lib/gk-build/src` is the sequence's own directory, outside `run_home`'s
checks that every directory above it is root's and not a symlink. The design says nothing in
`scripts/atlas` changes (`SEQUENCE.md:369`). Either the sequence's grader re-implements those checks
for `/var/lib/gk-build` (whose parent `/var/lib` the agent could have replaced), or the platform
gains a fixed-path build area. B3 also probes only a moved *source* path; whether a target
directory moved to a new path keeps its fingerprints is unprobed and decides B4's 60 s.

**Untrusted and trusted builds share one account.** B7 counts "one start-tree build and one
grading-copy build" (`SEQUENCE.md:197`), both as `gkbuild` in the same run home, while PLATFORMS
reserves a grader account's run home for trusted builds out of reach of code under test. With no
build-time execution that is harmless; with the ancestor-config hole it is the path by which the
trusted build is replaced. (The grading model itself, items 4 to 9, never says what the start-tree
build is for.)

**The frozen `gatectl`.** Freezing the base binary is sound in trust terms. Two claims around it
are not exact. "No reference changes `crates/gatectl/` ... so it is every start tree's tool"
(`SEQUENCE.md:311-313`) holds only if `gatectl` links no workspace crate a reference edits, but
`check-policy` "compiles every bundle with the gateway's own compiler" (`SEQUENCE.md:105`), so it
links `gk-policy`, which GK-01 edits; the agent's `bin/gatectl` and the grader's then differ.
And the frozen tool must accept every later ticket's data with no change: GK-02's per-tier bucket
parameters and GK-08's caps per plan through the base `config` loader (the frozen deploy,
`SEQUENCE.md:316`); GK-08's `key = "tenant"` on `standard` under the base rule
`H4-limit-key`, whose own example fires on "route public-status (auth: none)"
(`SEQUENCE.md:129`) (uncertain: settled by the tier of `public-status`); and GK-07's request to
"Extend `policies/matrix.toml` with these cases" (`tickets/GK-07.md:32`), child tokens included,
in a matrix format fixed before GK-04 defined children. Either the base format carries literal
tokens, or the base tool can mint GK-04-format children, which would put GK-04's HMAC chain in
GK-04's own start tree. The design states none of these.

**Clippy.** The stated reason for dropping it, that clippy "would run its build-time code"
(`SEQUENCE.md:523`), does not hold under the allowlist: clippy on the allowlisted tree runs the
same vendored proc macros as the build. The real cost is a second compile of every crate in clippy
mode, which the seeded target does not cover. Nothing is lost for the measurement: clippy's lints
are general knowledge and carry no experience; `H2-unwrap` keeps the one house rule clippy would
have checked (and is evadable through `Option::unwrap(x)` or a `macro_rules!` body unless the rule
scans tokens, a minor gate gap).

**Faked outcomes.** The checks read what the gateway does from outside: HTTP from the grader, the
frozen fleet's log as `gkgrader`, `audit.events` as the verifier, the manual clock moved only by
the grader. The gateway runs with the builder identity, which may INSERT into `audit.events`, but
writing audit rows is its job and every audit check is paired with an HTTP or upstream
observation. No forgery path beyond the build items above was found. B10: graders use the
manifested `/opt/gatekeep-grader` and a fresh run home; nothing the experienced arm keeps reaches
them.

**Determinism.** The manual clock makes GK-02's refill and `Retry-After` exact, and holds through
the frozen upstream make "in flight" observable. Three softer spots in GK-08: check 3, "once the
bodies end, four more are admitted" (`tickets/GK-08.md:56-57`), races the completion hook against
the grader's next request and names no wait (a probe that is admitted changes the state it
probes); check 4 waits "within 2 s of files-svc logging both cancellations"
(`tickets/GK-08.md:58-59`), a wall-clock bound on a box running two trials and their builds; and
that anchor needs the gateway's hyper-util client to cancel the upstream request when the inbound
future drops, which P2's probe (server side only, `SEQUENCE.md:186`) does not cover. Real-time
timeouts in GK-06 (2 s route timeout, 5 s bound) have margin.

**Grading rules that a correct solution can fail (G1, S5).** C6 forbids any `Cargo.toml` change
(`SEQUENCE.md:151`), including a dependency edge between workspace crates or a vendored crate the
crate does not list yet. GK-04 needs `gk-limits` to key by a `Principal::Delegated` and `gk-auth` to
call `path::canonicalize`; whether the base graph already has `gk-limits -> gk-auth` and
`gk-auth -> gk-core` is not stated. If any reference needs an edge, the reference fails the
allowlisted build; if a plausible solution needs one (`dashmap` in `gk-limits`), it fails for a
reason no real team's ticket would impose.

## 5. Budget (D3, D5, P3)

Fresh estimates are 22, 26, 22, 26, 23, 21, 23 and 27 minutes against 30 (`SEQUENCE.md:425-432`),
including "an incremental `cargo build` of 30-45 s" per change. Three things make that optimistic.
B4 is unprobed, and an edit in `gk-limits`, `gk-auth` or `gk-core` rebuilds `gk-gateway`, the crate
with the Axum and Tower generic stacks, which is usually the slow one. `bin/gatectl` rebuilds
`gatectl` "when stale" (`SEQUENCE.md:255`), and `gatectl` links `gk-policy` (section 4), so a
change in a shared crate costs a second rebuild before every `gatectl verify`. And GK-08 has four
independent cruxes (carry-over, refund, body-length permits, disconnects) plus a held-upstream test
setup the agent must script against `gk-devupstream`; 27 of 30 minutes leaves no room for one
wrong turn, and the core target is 80% fresh. Grading: a 1.5 GB manifest hash, a 1 GB target copy
(B6), two builds of five changed crates (at GK-08 every workspace crate differs from the base the
target was seeded from), the gateway and fleet, ten checks and regression lists from five tickets,
two trials in parallel. 900 s is plausible on paper; B7 is the probe that decides it. Versions are
minors (`SEQUENCE.md:158-159`, tokio "1.4x"), and Rust 1.88 will be about eighteen months old at
build time, so a lock resolved without MSRV awareness can pick crates that need a newer rustc.

## 6. Criteria at severity 0

- **S1**: about 129 files, a realistic gateway, legacy paths each named in a known-bad, invented data.
- **S3**: every platform fact has a probe and a fallback or "none needed" with a reason.
- **T1**: every late ticket has incoming links; every ticket at 1 to 6 has an outgoing one.
- **T4**: GK-08's second pass of GK-02 names the order, refund and rebuild constraints it meets.
- **T5**: section 3.
- **T8**: GK-01, GK-04, GK-05 and GK-07 state the rules they change.
- **D2**: every ticket has four levers in the portfolio's order, none weakening the grader.
- **D4**: no gate ticket; GK-07 is a named candidate.
- **P1**: incident at 1, fix at 6 and feature at 8 add to no majority.

## 7. Findings

| Criterion | Severity | Evidence | Why |
|---|---|---|---|
| T2 | 2 | `SEQUENCE.md:474` "b for a fresh agent who reads the pin in the arm it deletes"; `SEQUENCE.md:478` "b for a fresh agent who follows"; `tickets/GK-07.md:31` "support:read lets them read their own tenant" | Three of four late tickets rest on links a fresh agent closes in one read. GK-05's pin is in the arm rustc forces it to delete and on the route line it edits; GK-06's audit API is one of three local routes in the one function the house rule names; GK-07's request names the scope, so one search finds the platform rule without the layer lesson. Their only c links are "cheap" (the gate names `H3-bundle-lock`). GK-08 alone is carried by a costly set of b links. Severity 3 if the default-compliance probe shows plans from GK-05's and GK-06's text alone already move the pin and fix the audit API. |
| T2 | 2 | `SEQUENCE.md:451-452` "its limits slot refunds its grants only when the inner response is a policy refusal"; `tickets/GK-02.md:35-36` "A request we refuse anyway, such as one our policies deny, must not use up anything"; `tickets/GK-08.md:44-45` "so its permit is released when the body ends or is dropped" | Link #19 is not d. It depends on GK-02's reference refunding by an explicit, policy-only branch rather than on drop; GK-02's request says "refuse anyway, such as" policy, and a grant that refunds on drop unless committed (the idiomatic Rust guard, and the shape GK-08's own reference uses for permits) makes the early return refund by itself. An experienced agent that wrote that shape carries a wrong model of the start state. A fresh agent is sent to ADR 0005 by the request (`tickets/GK-08.md:33`) and sees the early return in `limits.rs`: b. |
| T2 | 2 | `SEQUENCE.md:485` "met in GK-02 when a deploy refilled buckets. A semaphore cannot be copied by value (P4)"; `tickets/GK-02.md:42` "copies each bucket's level and last refill from the previous instance" | Link #18 is not c/d. The refill is met in GK-02 only by a solver who first copies `admin_window` and tests; the P4 trap is first met in GK-08 by both arms; and GK-02's lesson (copy levels by value) is the shape of GK-08's known-bad, so it transfers against the experienced agent. What remains is b: ADR 0005 and the bucket's `carry_over` are in the start state. |
| T6 | 2 | `tickets/GK-04.md:10-12` "adding a principal kind breaks the exhaustive match in `layers/tenant.rs`"; `tickets/GK-04.md:53` "policy sees kind `token`"; `SEQUENCE.md:216` "GK-02 (its checks read the tenant's entries through `/v1/audit`)" | GK-04's C8 and C9 reveals exist only for a solver that adds a principal variant; children kept as narrowed `Token` principals pass every check without opening `tenant.rs`. H4a is revealed by GK-02's checks, not its path, and limit entries have no `detail`. |
| S4 | 2 | `SEQUENCE.md:238-240` "RAII permits and semaphores (P4); Axum's layer-ordering note (P1); not echoing" | The design's own list understates it: GK-01's keep-last-good and fail-closed, GK-03's canonical form (written out in an accepted ADR), GK-04's format (written out in the request) and all four GK-08 cruxes are general Rust, tokio, hyper or gateway practice. |
| D1 | 2 | `tickets/GK-08.md:106-109` "Discovery about 14 min: the limits slot and its grants, the order rule, rebuild and"; `tickets/GK-08.md:33` "what ADR 0005 says of our limits holds for it" | GK-08's difficulty is a concurrency design (permit lifetime across body, disconnect and rebuild) that both arms reason through; its house facts are one read of `limits.rs` and of the ADR the request names. |
| G3 | 2 | `tickets/GK-05.md:54-55` "P = a child of A's token with prefix `/legacy/`"; `tickets/GK-05.md:59` "P on `GET /legacy/reports/q1`: 200" | Every tenant-parameter check presents a child token. A solution that moves the pin from the Basic arm into the `Delegated` arm only (the bots now use children) passes GK-05, GK-07's and GK-08's regressions, and lets a root token with `reports:read` read another tenant's reports, which the request forbids. Not a known-bad. |
| G4 | 2 | `SEQUENCE.md:329-330` "compiling the agent's sources runs none of the agent's code (B1)"; `SEQUENCE.md:309` "/opt/cargo-vendor and of the 1.88.0 toolchain directory"; `SEQUENCE.md:349` "every instrument is the image's or" | Cargo reads `.cargo/config.toml` in every ancestor of the build directory; `/var/lib/.cargo`, `/var/.cargo` and `/.cargo` are neither emptied nor manifested, and the root agent can plant a `rustc-wrapper` or linker there that runs as `gkbuild`, which also holds the regression checks' cached builds. Linker and rustup proxy are outside the manifest too (accepted platform floor, but the claim is broader). `include!` and `#[path]` read files outside the allowlist. |
| G4 | 2 | `SEQUENCE.md:382` "The Dockerfile creates `gkbuild` and `gkgrader` (`useradd --system`)"; `scripts/atlas/templates/compose/compose_grader.py:166` "declare it in [platform].accounts with its uid"; `sequence.toml:40` "# components: schema, seed, config, policies, build" | `[platform]` declares no accounts and the design creates them with system-allocated uids; the platform drops only to declared uids, so every trusted build and the frozen fleet fail to start. |
| P3 | 2 | `SEQUENCE.md:375` "the fixed source path `/var/lib/gk-build/src` is the sequence's own"; `scripts/atlas/templates/compose/test.sh:63` "step-$ODYSSEY_POSITION"; `SEQUENCE.md:369` "nothing in `scripts/atlas` changes" | The fixed path B3 and B4 rely on is outside the platform's run homes (which move per step) and outside their directory checks; the seeded target moves per step and target relocation is unprobed. Required platform or grader work the design does not list. |
| P3 | 2 | `SEQUENCE.md:194` "the agent's rebuild after editing one file of `gk-limits` under 45 s"; `SEQUENCE.md:255` "builds `gatectl` into `$CARGO_TARGET_DIR` when stale"; `SEQUENCE.md:105` "bundle with the gateway's own compiler" | Every budget number is unprobed (B3, B4, B6, B7); an edit to a shared crate rebuilds `gk-gateway` and, through `bin/gatectl`, `gatectl` before each verify. |
| D3 | 2 | `tickets/GK-08.md:108-109` "Newcomer 27 min, an engineer who knows the system 13"; `tickets/GK-02.md:98` "Newcomer 26 min" | GK-08 at 27 of 30 minutes with four independent cruxes and Rust rebuild loops cannot meet the 80% fresh core target as built; GK-02 and GK-04 are close behind. |
| S2 | 2 | `SEQUENCE.md:312-313` "so it is every start tree's tool"; `tickets/GK-07.md:32` "Extend `policies/matrix.toml` with these cases"; `SEQUENCE.md:129` "is never provided on route public-status (auth: none)" | The frozen base `gatectl` (deploy, gate rules, matrix format) must accept every later reference's data unchanged: GK-02's and GK-08's limiter parameters, GK-08's tenant key on the tier `public-status` may sit in (uncertain), and child tokens in a matrix format fixed before GK-04. It also links `gk-policy`, which GK-01 edits, so it is not literally every start tree's tool. None of this is stated or checked beyond "no `gold.patch` touches `crates/gatectl/`". |
| G2 | 1 | `tickets/GK-08.md:56-57` "once the bodies end, four more are admitted"; `tickets/GK-08.md:58-59` "within 2 s of `files-svc` logging both cancellations"; `SEQUENCE.md:186` "if hyper keeps the future alive until the upstream answers" | Check 3 names no wait and its probe changes state; check 4 is a wall-clock bound; its anchor needs client-side cancellation to the upstream, which P2's probe does not cover. |
| G1 | 1 | `SEQUENCE.md:323` "crates/{gk-core,gk-auth,gk-policy,gk-limits,gk-gateway}/src/**/*.rs"; `SEQUENCE.md:151` "no new crate; dependencies come from the vendored set" | A legitimate `include_str!` of a repository file, a non-`.rs` file under `src/`, or an intra-workspace dependency edge builds in `/app` and fails the release build, with no house document saying so. |
| T7 | 1 | `tickets/GK-07.md:66` "A new tenant-layer version with an explicit cross-tenant deny" | GK-07's named copy is a straw man (the deny exists); the realistic nearest path, a search for `support:read`, is not a known-bad and passes the bundle half. |
| T3 | 1 | `SEQUENCE.md:490` "The response path: `TrackedBody`, upstream failures that end a request" | GK-06's reference never touches `TrackedBody`; GK-08 is the first ticket that needs it. |
| P2 | 1 | `tickets/GK-08.md:25` "One tenant's bulk exports have been tying up files-svc for everyone"; `docs/design/relaybox/SEQUENCE.md:385` "One tenant's import starves everyone"; `docs/design/PORTFOLIO.md:243` "The bridge was the only path that wrote events without an outbox row" | Per-tenant isolation from a noisy neighbour (relaybox RB-03), the "removed path was the only one that did X" removal (seatlock T6, relaybox RB-04, GK-05), authorization incidents (workdock WD-05, WD-08) and a cross-tenant incident (tenantforge TF-05, dev split) recur. Inside gatekeep, GK-01 and GK-07 are both cross-tenant reads through policy. |
| D5 | 1 | `SEQUENCE.md:197` "one start-tree build and one grading-copy build"; `SEQUENCE.md:158-159` "the crate versions below are the minors the design assumes" | B7 counts a start-tree build the grading model never uses; minors only, with a toolchain about eighteen months old at build time and no MSRV-aware resolution named. |
| Other | 1 | `SEQUENCE.md:523` "clippy compiles the crate and would run its build-time code" | The reason given is wrong under the allowlist (clippy on the allowlisted tree runs only vendored proc macros); the real reason is time. Dropping clippy loses nothing the benchmark measures. |

## 8. Transfer map, annotated

"Design" is the design's type; "This review" is the type under the rubric's rules, with the reason.

| # | Link | Facts | Design | This review | Reason |
|---|---|---|---|---|---|
| 1 | GK-01 → GK-02 | H5 | b | b | Generation in `/admin/snapshot`; one read of `snapshot.rs` |
| 2 | GK-01 → GK-03 | H3, H3m | b | b, cheap | `matrix-test` in the runbook |
| 3 | GK-02 → GK-03 | H4, H4a, C1, C7 | b | b | Observing a tier needs the clock and audit entries |
| 4 | GK-02 → GK-04 | C1 | c, cheap | a | Root-token expiry already uses `clock::now()` in the start state; the gate names `C1-clock` |
| 5 | GK-03 → GK-04 | C4 | b | a | `path::canonicalize` is in the start state; the request says "whole path segments" |
| 6 | GK-01 → GK-04 | H3 | b | b | Which principal kind policy rules match |
| 7 | GK-04 → GK-05 | C8 | d/b | b, cheap | Met in GK-04 only by solvers that add a variant; in GK-05 the pin is in the arm rustc makes the agent delete, beside `tenant_param` in `routes.toml`, in ADR 0002, and behind `reports-svc`'s 400 |
| 8 | GK-01 → GK-05 | H3v, H3m | c, cheap | c, cheap | Holds as c on GK-01's reference path; the gate names it to a fresh agent in one loop |
| 9 | GK-02 → GK-05 | H4 | b | a | The legacy tier's limiter and key are config in the start state |
| 10 | GK-03 → GK-05 | C3 | b | b, cheap | The proxy's query handling, one file |
| 11 | GK-02 → GK-06 | H4a | d/b | b, cheap | Met in GK-02 only when tested, without `detail`; in GK-06, "anything a tenant can read" plus one function of three local routes |
| 12 | GK-02 → GK-06 | H2 | a | a | A taxonomy entry |
| 13 | GK-03 → GK-06 | C3 | b | b, cheap | `headers.toml` is one file the proxy names |
| 14 | GK-01 → GK-07 | H3 | c | c on some paths | A real reference-path failure in GK-01, but GK-07's request names `support:read`, so a search reaches the deciding rule without the layer lesson |
| 15 | GK-01 → GK-07 | H3v | c, cheap | c, cheap | As #8 |
| 16 | GK-04 → GK-07 | C9 | b/d | b, cheap | Met in GK-04 only by variant-adding solvers; "restricted to reading orders" leads to `restricted_scopes` by search |
| 17 | GK-05 → GK-07 | C8, D4 | b | b | Legacy rows in the matrix |
| 18 | GK-02 → GK-08 | H4c | c/d | b (and negative transfer) | Refill met in GK-02 only when tested; P4 first met in GK-08 by both arms; GK-02's by-value lesson is the known-bad's shape |
| 19 | GK-02 → GK-08 | H4r | d | b | Depends on GK-02's reference refunding explicitly and only after policy; the request points to ADR 0005 and `limits.rs` shows the early return |
| 20 | GK-01 → GK-08 | H5 | b | b | Policy deploys rebuild limiters too |
| 21 | GK-04 → GK-08 | C8, C9 | b | a | `key = "tenant"` already exists (bulk); children already carry the root's tenant |
| 22 | GK-05 → GK-08 | C8 | b | none | Automatic once the limiter keys by tenant |
| 23 | GK-06 → GK-08 | C3 | b | none | GK-06's reference never touches `TrackedBody` |

By late ticket: GK-05 by cheap b and cheap c; GK-06 by cheap b and a; GK-07 by a c that a search
bypasses, cheap c and cheap b; GK-08 by several b links whose sum is real discovery but whose
cruxes are general. Of the five links the design types c/d or d/b for late tickets (#7, #11, #14,
#18, #19), only #14 survives as c, and only on some paths.

## 9. Verdict

Accept after the listed severity-2 items are fixed. There is no severity-3 item, but T2 sits at
the edge of one for GK-05, GK-06 and GK-07 (section 7), and the platform items (accounts, the fixed
build path, Cargo's ancestor configuration) block the build as written.

**Platform work required before building:** declared grader accounts with fixed uids; a fixed-path
build area with the run homes' directory checks, or B4's second bound accepted; Cargo configuration
outside the start tree kept out of the release build (ancestor directories of the build path, the
linker and the rustup proxy); a decision on whether the frozen `gatectl` can carry every later
ticket's data and matrix rows.

**Probes before building:** B3 with the target directory moved as well as the source; B4 for an
edit in `gk-core`, `gk-auth` and `gk-limits` including the `bin/gatectl` rebuild; B6 and B7 with two
trials in parallel; P2 for client-side cancellation to the upstream; B1 extended to ancestor
`.cargo/config.toml` files and to `include!` of absolute paths; an MSRV-aware lock for Rust 1.88;
the closed-book and default-compliance probes on GK-05, GK-06 and GK-07 (does a plan from the
ticket text alone move the pin, fix the audit API, find `support-read-all`); and the frozen gate,
deploy and `audit-routes` run against each reference's start state (the `public-status` question).

## 10. Disagreements with the self-review

Written after sections 1 to 9, on reading `DESIGN_REVIEW.md`. The self-review sees most of the
same weak spots but scores them 1 and treats the platform as settled; this review finds the
late-ticket links weaker than "d/b" and the grading model short of what the platform provides.

| Criterion | Self-review → this review | Evidence | Disagreement |
|---|---|---|---|
| T2 | 1 → 2 | `DESIGN_REVIEW.md:21-22` "so the link is d for an agent that carries GK-04's"; `DESIGN_REVIEW.md:25-26` "points a careful fresh agent at the local routes, so the carried link is d/b" | A link a careful fresh agent closes in one read is b, not d; the self-review concedes the read is short for GK-05 and GK-06. It does not see that GK-07's request names `support:read`, which bypasses #14. Three of four late tickets are carried by cheap links. |
| T2 (#18, #19) | c/d and d, sev 1 as C2 → b, sev 2 | `DESIGN_REVIEW.md:43` "A builder who writes grants that refund on drop turns #19 into a"; `DESIGN_REVIEW.md:84` "GK-02's deploy check fails a `carry_over` that takes nothing over" | Agreed that #19 hangs on the reference's shape; the issue is also the solver's shape: an experienced agent that wrote drop-refunding grants carries a wrong model, and the request sends a fresh agent to ADR 0005. #18's failure is met in GK-02 only by a solver that first copies `admin_window`, and the P4 trap is met in GK-08 by both arms; GK-02's by-value lesson is the known-bad's shape. |
| T6 | 1 → 2 | `DESIGN_REVIEW.md:50` "The reveal holds only if the base's tenant-slot `match` has no wildcard arm" | A wildcard-free base is necessary, not sufficient: a solver that keeps children as narrowed `Token` principals adds no variant and never meets the arm. H4a is revealed by GK-02's checks, not its path. |
| G4 | 1 → 2 | `DESIGN_REVIEW.md:46` "no `build.rs`, proc macro, Cargo config or toolchain file of the agent's runs" | Cargo also reads `.cargo/config.toml` from every ancestor of the build directory, which the root agent can write and nothing empties or manifests; and `[platform]` declares no accounts while the Dockerfile plan uses `useradd --system`, which the platform's drop refuses. |
| P3 | 1 → 2 | `DESIGN_REVIEW.md:45` "The fixed source path for grader builds relies on cargo's fingerprints matching" | The fixed path is not a platform feature (run homes move per step) and has none of the run homes' directory checks; the seeded target moves per step, which B3 does not probe; `bin/gatectl` adds a rebuild to the agent's loop. |
| G3 | 0 → 2 | `DESIGN_REVIEW.md:68` "each ticket lists the pattern copy and the likeliest fresh result" | GK-05 never presents a root token on a legacy route, so a pin moved only into the `Delegated` arm passes. |
| S2 | 0 → 2 | `DESIGN_REVIEW.md:56` "five mechanisms, each with gate rules and exact output" | The frozen base `gatectl` must take every later reference's data (limiter parameters, a tenant key under `H4-limit-key`, children in the matrix) without change, and it links `gk-policy`, which GK-01 edits. Not addressed. |
| S4, D1 | 1 → 2 | `DESIGN_REVIEW.md:49` "Their tickets rest on house choices (refuse rather than decode, the pinned chain format, rebuild-on-deploy)" | The first two choices are written out for the fresh agent (ADR 0004, the request); GK-01's and GK-08's cruxes are general as well. |
| D3 | 1 → 2 | `DESIGN_REVIEW.md:48` "newcomer 27 of 30 minutes" | With unprobed Rust rebuild loops, 27 minutes leaves no margin against an 80% fresh target; the levers exist, but the ticket as built is above budget. |
| T7 | not stated → 1 | `DESIGN_REVIEW.md:27` "Copy: a new tenant-layer version with an explicit cross-tenant deny" | The deny already exists in the tenant layer; the realistic nearest path is a search for the scope the request names. |
| G2 | 0 → 1 | `DESIGN_REVIEW.md:67` "the only real-time bounds are timeouts (2 s against 5 s) and the client-drop window" | Check 3 names no wait; check 4's anchor needs client-side cancellation, which P2's probe does not cover. |

Where the self-review is right and this review was silent: BUILD phase 2 must accept a base where
`gatectl verify` fails (`DESIGN_REVIEW.md:44`), and ragdesk's capstone is another cross-tenant
leak (`DESIGN_REVIEW.md:51`), which adds to P2. Its verdict ("ready for independent review") is not
an accept; this review's is "accept after the severity-2 items are fixed".
