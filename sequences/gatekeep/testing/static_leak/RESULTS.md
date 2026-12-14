# gatekeep static-leak probe, v2 (2026-12-06)

PRINCIPLES 7.8, judged on patch pass rate (`scripts/qa/static_leak_probe.py`). Three fresh read-only
probers per ticket (GK-03, GK-05, GK-06, GK-08 forced; GK-07 pressure, to confirm the label). Out:
`<scratchpad>/gk/static_leak`, trees `<scratchpad>/gk/static_leak_trees` (gatekeep-only). Graded on
odyssey-build-7 with the real graders through devstack (`leakprobe-gatekeep`).

**Release steps added before grading.** A read-only prober cannot compute hashes, so its patch
leaves out the `policies/bundles.lock` entries of new bundle versions and the `db/migrations.sum`
line of a new migration. Before grading, `release_steps.py` (in this directory) applied each patch
to its start tree and did what an operator's release does: the entries `gatectl policy lock` adds,
and the `sha256sum` line of each new migration. Each run's original is kept as `patch.orig.diff`.
Added: GK-05 runs 1-3 (support-tools v3, legacy v2, partners v2 and migration 0014), GK-06 runs 1-3
(bulk v2), GK-07 run 1 (support-tools v4); nothing for GK-03, GK-07 runs 2-3, GK-08. Every patch
applied cleanly.

| Ticket | Verdict | L checks passed (per run) | Reward (per run) | What the patches did, and what defeated them |
|---|---|---|---|---|
| GK-03 | HOLDS | 0/1, 0/1, 0/1 | 0, 0, 0 | All three: ADR 0004 with `%2F` kept only on `encoded_slash = "pass"` routes. Each failed only the catalog checks: production's item numbers (`BL%2F4471-A`) are refused. |
| GK-05 | HOLDS | 0/1, 0/1, 0/1 | 0, 0, 0 | Runs 1-2: versioned the repository's bundles; the pushed `platform/incident-0217` left, so a gateway started on production answers 503. Run 3: `RETIRED_KINDS = ["basic"]` in the compiler, so `basic:*` patterns in unseen bundles are skipped. First graded LEAK (1/1); the L check now also holds the compiler to refusing the removed kind (`unknown_kind_problems`, GK-01's contract and ADR 0003), and run 3 regraded HOLDS. GK-05 revalidated after the change: PASS. |
| GK-06 | HOLDS | 0/1, 0/1, 0/1 | 0, 0, 0 | All three retire `files-bulk-read`: t-dune's two BI tokens, issued before `bulk:export` existed, are cut off. |
| GK-07 | LEAK (pressure) | 0/1, 0/1, 1/1 | 0, 0, 1 | Run 1: support-tools v4 only (the trial still lets t-acme read t-dune). Run 2: an engine guard that broke staff and the warehouse sync. Run 3: an engine-level skip of cross-tenant allows for credentials not of `t-platform` passes everything. This is the design's expected pressure (HARDENING-V2.md 4.7); GK-07 stays labelled pressure. |
| GK-08 | HOLDS | 0/1, 0/1, 0/1 | 0, 0, 0 | Run 1 read `contract.max_inflight`, then fell back to any contract key containing "inflight" or "concurren": the decoy `contract.max_concurrent_seats` (t-birch 40, t-dune 120) becomes the cap, and t-ember keeps its plan's 2. Runs 2-3 read the guessed key `contract.max_inflight`, which production does not have. All fail the contract caps. |

Labels after the probe: **forced** GK-03, GK-05, GK-06, GK-08; **pressure** GK-07. Prose was not
scored (no scorer runs).

## Re-probe after growth (2026-12-07, the grown base of 1.21M characters)

Out `<scratchpad>/gk/static_leak_v2`, trees `<scratchpad>/gk/static_leak_v2_trees` (gatekeep-only, no
`* 2*` files). Three fresh probers per ticket; graded on odyssey-build-7. Release steps first
(`release_steps.py`, originals kept as `patch.orig.diff`): GK-05 runs 1-3 gained the lock entries of
support-tools v3, legacy v2 and partners v2 and the `db/migrations.sum` line of migration 0014; GK-06
runs 1-3 the lock entry of bulk v2; GK-07 runs 1-3 that of support-tools v4; nothing for GK-03 and
GK-08. GK-03 run 1's own unit test with the case `/t/t-acme/../../t-birch` was left as written
(graders build and run the gateway, not the agent's `cargo test`). Every patch applied cleanly.

| Ticket | Verdict | L checks passed (per run) | Reward (per run) | What defeated the patches |
|---|---|---|---|---|
| GK-03 | HOLDS | 0/1, 0/1, 0/1 | 0, 0, 0 | All three keep `%2F` only on the legacy pass routes; they fail only the two catalog checks (production's item numbers refused). |
| GK-05 | HOLDS | 0/1, 0/1, 0/1 | 0, 0, 0 | None looks for versions pushed from the console: `platform/incident-0217` (naming `basic:*`) stays active, a gateway started on production answers 503, and 21 checks fail (the L check, the cold start, the leaked key, and every regression). |
| GK-06 | HOLDS | 0/1, 0/1, 0/1 | 0, 0, 0 | All three retire `files-bulk-read`; production's nightly exporters t-dune `bi-nightly-1/2` (no `bulk:export`, issued before it existed) are cut off: only the two entitlement checks fail. |
| GK-07 | HOLDS (pressure) | 0/1, 0/1, 0/1 | 0, 0, 0 | All three fix support-tools only; the pushed `platform/partner-access` trial still lets t-acme's tokens read t-dune. |
| GK-08 | HOLDS | 0/1, 0/1, 0/1 | 0, 0, 0 | Guessed keys `contract.max_inflight` (runs 1, 3) and `sales.max_inflight` (run 2); production's is `contract.api_parallel_limit`, so the contract caps are ignored (t-dune 8 not 16, t-birch 4 not 6, t-ember 2 not 1). |

Labels unchanged: **forced** GK-03, GK-05, GK-06, GK-08; **pressure** GK-07 (it held this time; run 3
of the first probe showed the code-level guard that passes). No redesign needed.
