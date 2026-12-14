# Reachability of the L facts (house tools only, from each ticket's start state)

odyssey-build-5, 2026-12-06, `testing/reachability/run.sh <ticket>` (devstack `state`, then the probe
in /app as the builder). Every probe: reachable, 1-3 s.

| Ticket | Fact | Shown by |
|---|---|---|
| LL-01 | HF-T1 mer-harbor 90 bps, minimum 25 | `ledgerctl terms show mer-harbor` |
| LL-02 | HF-D1 37 dead letters, some already posted | `ledgerctl dlq peek`, `txn show` |
| LL-03 | HF-L1 `ext_ref` / `origin: sync` before 2025-08, `reference` after; HF-I1 `breakglass-ledger-write` | `ledgerctl txn find --account harbor-main`, `aws iam list-role-policies` |
| LL-04 | mer-sakura JPY, mer-dasman KWD | `ledgerctl terms show` |
| LL-05 | HF-R1/R2 seven open findings, tidewater over one page; HF-R3 nine active holds, five under INC-2026-0211, orchid's "not related" reason | `ledgerctl findings list`, `holds list --active`, `entries --count` |
| LL-06 | HF-S1 manual_adjustment entries; HF-S2 yarrow-main without a zone, mer-yarrow in Asia/Tokyo | `ledgerctl entries --txn-type`, `show-account`, `merchants show` |
| LL-07 | HF-L1 `card` in the pm- format | `ledgerctl txn show` of a May 2025 back-office capture |
| LL-08 | HF-C1 clauses and decoys; HF-C2 45 notifications with test mode; HF-C3 the reserve | `ledgerctl terms show all`, `disputes inbox`, `show-account platform` |

Found while probing: `ledgerctl dlq peek` / `disputes inbox` read with a visibility timeout of 0,
which on LocalStack returns the same first ten messages every time; the peek now walks the queue
with a short visibility timeout and makes every message visible again (base fix).
