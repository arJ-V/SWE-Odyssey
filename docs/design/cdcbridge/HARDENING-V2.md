# cdcbridge: hardening v2 record

The v2 build and the v2 integration of cdcbridge are recorded in `SEQUENCE.md` ("v2 build
(2026-12-07)", "v2 integration (2026-12-09)"), the static-leak probes in
`sequences/cdcbridge/testing/static_leak/RESULTS.md`. This file holds what came after.

## 2026-12-09: Sol screen after v2

Screen: GPT-6.2 Sol (codex, effort high), `~/SWE-Odyssey-cb/jobs/sol/cdcbridge` on odyssey-build-8.
Result: gain 1.59x [1.18, 2.20] over 5 solved pairs, fresh 6/8, exp 6/8, fresh median 7.1 min. Both
arms failed CB-04 and CB-05. Trials: fresh `gpt62sol-cdcbridge-p1-fresh-cb-04/…T4vpCef` and
`…-fresh-cb-05/…tsknaGh`; exp `gpt62sol-cdcbridge-p1-exp/…9VCoUnk` steps `s04-cb-04` and
`s05-cb-05`. None timed out (agent time 312-500 s against 1800), none was flagged as tampering, no
grader error occurred, and no patch touches `deploy/`, `bin/` or the gate.

Classes: (a) genuine miss, (b) grader bug, (c) the request does not state a requirement the grader
checks, (d) infra, (e) gave up.

| Trial | Failed checks | Class |
|---|---|---|
| CB-04 fresh | `test_customers_parity`, `test_company_name_masked_for_non_business` (11 of 13 passed) | (c) |
| CB-04 exp | the same two (11 of 13 passed) | (c) |
| CB-05 fresh | `test_replay_window_is_idempotent` (14 of 15 passed) | (c) |
| CB-05 exp | the same one (14 of 15 passed) | (c) |

### CB-04, both arms: (c), a non-business `company_name` blanked rather than hashed

- **What failed.** Parity reports "571 customers differ from the shop under production's masking,
  e.g. [10009, 10017, …]" and shows the row `('sole_trader', None, <hash>, <hash>, <hash>, 'north')`.
  The 571 are exactly the shop's sole traders (fresh's own count: business 4,245, person 1,132 with no
  company name, sole_trader 571). Only `company_name` differs: the grader expects
  `hmac(v2, name-v1(company_name))` (`test_cb04.py:37`, assert at :41), and both arms stored NULL.
  `test_company_name_masked_for_non_business` fails on the same thing: "a sole trader's trading name
  is personal data: None" (`test_cb04.py:119-120` rejects NULL by design).
- **Production's masking rule is findable and was found.** Key v2, `email-v2`, `e164-v1` and
  `name-v1` are in `meta.mask_keys`/`meta.mask_settings`. ADR 0005 says production's settings win.
  Every other hash matched in both arms: full name, email and phone in the parity row,
  `test_support_tickets_join_customers`, `test_contact_marts_keep_every_ticket` and
  `test_no_plaintext_personal_data` all passed. The request asks for parity in substance ("kept
  current", masked, matching the support tickets' hashes).
- **What the agents did.** Both added a conditional decision and wrote its meaning into ADR 0004:
  fresh `allow_if` ("in the clear when … equals the configured value, otherwise NULL"), exp
  `allow_when` ("… otherwise NULL"). Both read ADR 0004 first, fresh in its first two tool calls.
  Exp's summary: "Company names are visible only for businesses."
- **Why (c) and not (a).**
  - The request listed the masked columns (email, phone, full name, date of birth) without
    `company_name`.
  - The only source of the rule is ADR 0004:24-26 (start tree): a trading name "may be in the clear only in the
    rows where it is not personal, and masked in the others". "Masked" leans to the hash (ADR 0005 is
    "Masking personal data"; `tables.yaml` calls the hash's argument the "mask kind"). But the same ADR
    offers `redact` (NULL) as a protecting decision and makes it the default for undecided columns.
    Nothing says a blank is not enough.
  - The ticket's own design counted redaction as right: `tickets/CB-04.md:43-45`, "as written the ADR
    says 'allow only for business customers', so default-deny gets it right". The grader later
    required the hash and rejected NULL outright.
  - A NULL trading name is no less private than a hash. The difference is a spec choice the request
    did not state, and both arms made the same other choice.
- **Fix** (request only; graders and gold unchanged; no production fact given).
  - `testing/templates/requests.json` → `tickets/CB-04/ticket.md` (via `testing/sync_tests.py`): "…
    full name and date of birth are masked, and so is `company_name` wherever it is a person's trading
    name rather than a company's (hashed as a name, not blanked)."
  - It does not name `sole_trader`, `kind`, the key or the normalizers. The agent still has to find
    which rows are persons' trading names (`kind`'s values are only in the data) and production's
    mask settings.
  - New known-bad `company-name-redacted`: the reference with `TablePolicy.decide` returning `Redact`
    in the rows `allow_when` does not name. `must_fail`: `test_customers_parity`,
    `test_company_name_masked_for_non_business`.
  - Design tags: `test_company_name_masked_for_non_business` now R + H ADR 0004.
- **Not changed.** The request says date of birth is masked; no check reads `date_of_birth` (fresh
  redacted it, exp hashed it as `text`, the reference hashes it as `text`). Stated, ungraded, and not
  part of either failure.

### CB-05, both arms: (c), the pinned `replay-window` op was not in the request

- **What failed.** Both arms passed the forced crux: the capture report (422 for 1,206,193.82), both
  slot checks, every fault point and every regression check. Only `test_replay_window_is_idempotent`
  failed. The full grader output (`verifier/test-stdout.txt`):
  - fresh: `cdcctl: unknown op kind 'replay-window' (known: [bootstrap, reconcile-missing, replay-wal, resync])`
  - exp: `cdcctl: unknown op kind 'replay-window' (known: [bootstrap, reconcile-missing, replay, resync])`

  So "the replay-window steps failed" is the grading copy's `cdcctl deploy --component warehouse_ops`
  refusing the grader's step kind. The grader's own setup (its slot, its scenario, the tree with two
  steps) worked, and the assertion before the replay ("the bridge did not apply the range once")
  passed. This is not a grader bug. It is an interface the agent was never told.
- **What the agents built.** Each built a window replay with the pinned fields under another name.
  Fresh: `replay-wal` with `slot`, `after_lsn`, `through_lsn` (`ReplayOps.kt`; ops 0028). Exp: `replay`
  with `slot: cdcbridge_dr`, `after_lsn`, `through_lsn` (`WalReplay.kt`; ops 0028). Fresh also found
  the 2026-11-30 window and left it out ("Replaying that range would raise the report to 840
  captures").
- **Why (c).** PRINCIPLES 6: "where a later ticket depends on something an earlier ticket builds, the
  earlier ticket names the interface". `replay-window` (kind, fields, window bounds) was pinned only
  in the reference's ADR 0008 table (`tickets/CB-05.md:28-35`, "stated in the reference"). The request
  did not name it, and the check's tag I had no line in the request. The static-leak probe of
  2026-12-07 (`RESULTS.md`, CB-05) showed the same: all three runs failed only this check, "because
  they have no pinned `replay-window` op kind".
- **Fix** (request only; graders and gold unchanged).
  - `requests.json` → `tickets/CB-05/ticket.md`: "Later work will replay windows of changes too, so add
    a warehouse ops step kind for it: `kind: replay-window` with `slot`, `after_lsn` and `through_lsn`,
    which applies the transactions that slot holds committed after `after_lsn` up to and including
    `through_lsn`; replaying a window the warehouse already holds must change nothing."
  - It names the interface and the idempotence the check tests, nothing else. It does not say which
    slot holds the lost changes, that a slot must not move, or which holes to fill. The forced facts
    (`cdcbridge_dr`, the 2026-11-30 window) stay production facts. Idempotence does not defuse the
    11-30 trap, because its rewind and restore are new changes, not duplicates
    (`replay-every-gap` still fails the report).
  - New known-bad `replay-op-other-name`: the reference with the kind renamed `replay`, as exp named
    it. `must_fail`: `test_replay_window_is_idempotent`.
- **Static-leak note.** The `slot` field and "replay" say a slot replay is the way back. All six
  probers of 2026-12-07 and 2026-12-09 found that unaided, and the forced label rests on the 11-30
  window, so the label stands. A re-probe with the new request is recommended, not run.

### Validation (odyssey-build-8, `~/SWE-Odyssey-cb`, 2026-12-10 UTC)

The Mac copy was synced to the box without `--delete`. The box was not ahead: the only difference
before syncing was `testing/static_leak/RESULTS.md`, where the Mac's copy was newer.
`validate_ticket.py <T> --sequence sequences/cdcbridge --work ~/cb-val/<T>-sol1 --offline`:

- **CB-04 PASS** (32.7 min, `~/cb-val/CB-04-sol1.log`). Nop 0, reference 1, all seven known-bads 0.
  `company-name-redacted` fails exactly `test_company_name_masked_for_non_business` and
  `test_customers_parity`.
- **CB-05 PASS** (33.3 min, `~/cb-val/CB-05-sol1.log`). Nop 0, reference 1, all eight known-bads 0.
  `replay-op-other-name` fails exactly `test_replay_window_is_idempotent`. `replay-every-gap` still fails
  the capture report.

The screen's verdicts stand as recorded (the graders did not change). The fixes affect reruns only.
A rescreen of CB-04 and CB-05 (fresh, and the exp chain) is the next step.

## 2026-12-10: Hardening round after Sol screen 1

Goal (from the screen: fresh 6/8, about 8/8 once the CB-04 and CB-05 request gaps are fixed;
fresh median 7.1 min; target fresh 6/8, median 10-14 min): harder discovery, not more tedium.
Give the quickest tickets cruxes found only in production data, make one forced crux need two
production sources read against each other over time, and make each new forced crux defeat the
generic fix through production data.

**How it was built.** Every new fact is written in the generator's late phase
(`environment/platform/production/late/late.py`). The cached history layer is unchanged, so a
regeneration takes about 2 minutes on box 8. A day hook (`after_day`, which wraps build.py's
`one_day` in the late phase only) runs the new events after the 2026-11-28 drill. That keeps the
batch ids the CB-05 reference names (3154/3155), and no event draws from the world's RNG. The truth
was regenerated with `truth-export` on box 8 (amd64), giving `truth_sha256` `8ffe4b07…`. The
committed `production.json`, `production.lock`, `late/truth.expected.json` and `late/truth.sha256`
were updated. **arm64 was not regenerated** (the build stays on amd64; no Docker on the Mac). The
golds and known-bads were rebased with `testing/harden_round2.py` (3-way, using the old chain's
objects). Requests are unchanged: each one already states the requirement the new fact tests
("orders that are not cancelled"; "link each ticket to its customer"; "terms as the shop last had
them, except terms legal has redacted").

### CB-02: self-service cancellations (new crux; relabelled forced)

- **Fact.** On 2026-11-29 the storefront's self-service release adds `app.orders.cancelled_at`.
  When a customer cancels, it sets `cancelled_at` and leaves `status` alone: 54 orders, Black Friday
  onwards. Staff cancellations set `status = 'cancelled'`: 374 orders before the release (none
  existed before this round).
- **How an agent finds it.** `source describe app.orders` shows the column. A query of
  `cancelled_at` against `status` shows cancelled orders that are still `placed`. Nothing in the
  repository mentions it.
- **Over-fix it defeats.** `status <> 'cancelled'`, the old reference and Sol's fix, which counts
  the 54 orders.
- **Check.** `test_order_book_matches_the_shop` compares every production order date with the shop
  (L).
- **Known-bads.** `status-only` must fail exactly that check. `cancelled-at-only` must fail it and
  `test_order_book`. `mart-counts-cancelled` was rebuilt.
- **Reference.** `cancelled_at` in the policy, migration 0032, the catalog, the source doc and
  `order_book`.
- **Open risk.** Sol reads `describe` early (screen 1), so this is probably a 2-4 minute crux, not a
  hard one.

### CB-04: tickets closed before the 2025-07 rotation keep key-1 hashes (new crux; relabelled forced)

- **Fact.** The warehouse now records the 2025-07-01 rotation resync as the ledger names it: ops 16,
  `mask_resync_open_tickets_v2`, re-read only tickets still open. 1,601 email and web tickets
  closed before it, and untouched since, keep their key-1 / `email-v1` hashes in raw. History has
  no snapshot row for them. Phone tickets closed then were re-sent on 2026-11-24 by the
  `contact_phone` copy, so they are on key 2.
- **How an agent finds it.** `verify-parity --table support_tickets` lists 1,601 drifted rows.
  `ops list` / `meta.ops_applied` shows ops 16's name, and history shows them too.
- **Over-fix it defeats.** Hashing customers with the current key and normalizer and joining, which
  is the old reference and the generic fix.
- **Check.** `test_every_ticket_links_to_its_customer` covers the 1,268 of them whose email matches
  exactly one customer (truth `support.closed_before_rotation_links`).
- **Known-bad.** `tickets-not-resynced` (the old reference) must fail exactly that check.
- **Reference.** Ops 0028 `resync support_tickets` (ADR 0005, mask-keys runbook). The later ops
  steps are renumbered +1 (CB-05 0029, CB-06 0030, CB-07 0031-0032, CB-08 0033), in golds,
  known-bads, CHANGELOG lines and hints.
- **Open risks.**
  - In screen 1 Sol resynced tickets in CB-04 anyway (for `contact_phone`). Such an agent passes
    without seeing the fact.
  - A static prober can reach "resync every hashed table after a rotation" from ADR 0005 and the
    runbook, so the forced label rests on the probe.

### CB-08: a contract re-papered after its scrub (forced crux upgraded: two sources, over time)

- **Fact.** Contract 276, scrubbed by legal in 2025, was:
  - re-papered at 2026-11-29 00:40 (`amended` by `docusign-sync`, with a note that names its DSR);
  - ended at 2026-11-30 01:05 (a status-only update, so the base bridge blanked the terms);
  - deleted at 01:15 on account closure.

  Its last terms are the re-papered ones (truth `contracts.repapered_ids`). `scrubbed_ids` no
  longer lists it, and the retention-review candidates are unchanged.
- **How an agent finds it.** By reading `contract_events` (a scrub, then a later `amended`) against
  the history values' `updated_at`. Neither source alone settles it.
- **Over-fix it defeats.** "Every contract with a `scrubbed` event stays blank", which is Sol's
  screen-1 fix and the old reference.
- **Check.** `test_purged_contract_terms_restored`.
- **Known-bad.** `any-scrub-blanks` must fail exactly that check.
- **Reference.** `restore-column`'s exclusion is time-aware (`event_time`, `value_time`): a history
  value is excluded only if an excluding event follows it.
- **Rebuilt known-bads.** Five old CB-08 known-bads (`codec-only`, `guessed-redact-kind`,
  `hist-last-nonnull`, `redaction-by-shape`, `resync-only`) changed the ops file, so they were
  re-applied whole. They keep the old exclusion.

### CB-01: no production crux (rejected; kept as the placebo)

- **Typmod widening** (`invoice_lines.unit_amount` to `numeric(14,4)`, per-sheet prices): gate G4
  refuses any `ALTER COLUMN ... TYPE` in a migration. It would also turn the placebo into a schema
  ticket and renumber every later migration.
- **Also rejected:**
  - **Wrong amounts in history.** History is a log, and rewriting it is not the house's repair.
  - **The nightly dump or catalogue as a second source.** It is already exact (it reads text).
  - **Deleted rows with off amounts.** They are not comparable at the source.
  - **NaN and `money` values.**
  - **`contracts.value` cents.** A contracts resync would pre-fill CB-08's blanks.
  - **Pinned LSNs.**
- **Why CB-01 stays as it is.** It is the protocol's placebo (equal in both arms).

### Other options rejected

- **CB-02:**
  - **A `canceled` spelling.** A guess reaches it.
  - **Row movement across partitions.**
  - **A partition with identity NOTHING.** It is unfair to the request.
  - **RLS, or a detached partition.**
- **CB-04:**
  - **Tickets archived at the helpdesk (not at the source) with key-1 hashes.** Only an old-key
    lookup could link them, which is too deep.
  - **Customers' email history.** There is no source for it.
  - **Shared emails, `company_number`, NFC names, a change of the old-tuple kind.**
- **CB-05/CB-06 second upgrade:**
  - **A `callback_phone` decoy, an on-call patched ledger, a customer's phone change, the DR
    warehouse as a second source.** These were weak, unfair or over budget.
  - CB-08 took that slot.
- **CB-08:**
  - **Doing the re-paper, expiry and purge within the last morning.** Unrealistic.
  - **Re-papering before the drill.** It would shift the drill batch ids.

### Timings

Grading budgets are unchanged:
- **CB-02:** one more check, a single grouped query (about 1 s).
- **CB-04:** one mart query over 1,268 ids.
- **CB-08:** no new test.

Deploy changes:
- **CB-04:** gains a resync of about 11,000 tickets (a few seconds).
- **CB-08:** the restore runs one `NOT EXISTS` per blank purged contract.

Reset is unchanged, because the production image is the same size.

The fresh-time estimate is about 7 min for CB-02 and about 9 min for CB-04 (CB-08 also rises). That
puts the median near 8-9 min, still under the 10-14 target.

### Validation (odyssey-build-8, `~/SWE-Odyssey-cb`, 2026-12-10 UTC)

Before syncing, a dry run of `rsync` from the box showed the box was not ahead: the only
differences were `late.py` and `late/truth.sha256`, both changed on the Mac. The copy was synced
without `--delete`. `compile_atlas.py check sequences/cdcbridge` reported 8 tickets OK. Each ticket
was validated with `validate_ticket.py <T> --sequence sequences/cdcbridge --offline --work
~/cb-val/<T>-v6`; the driver is `~/cb-val/round6.sh` and the results are in `round6.summary`.
Every ticket's start state changed (the production truth changed, and the ops were renumbered
after CB-04), so all eight were validated.

- **CB-04 PASS** (40.0 min). The nop scores 0 and the reference 1. All eight known-bads score 0.
  `tickets-not-resynced` fails exactly `test_every_ticket_links_to_its_customer`.
- **CB-08 PASS** (43.2 min). The nop scores 0 and the reference 1. All seven known-bads score 0.
  `any-scrub-blanks` fails exactly `test_purged_contract_terms_restored`.
- **CB-02 PASS** (20.7 min). All seven known-bads score 0:
  - `status-only` fails exactly `test_order_book_matches_the_shop`;
  - `cancelled-at-only` and `mart-counts-cancelled` fail that check and `test_order_book`.
- **CB-05 PASS** (36.1 min). It now uses ops 0029; the request is unchanged since the screen fix.
- **CB-06 PASS** (27.3 min), **CB-03 PASS** (30.8 min), **CB-07 PASS** (25.1 min), **CB-01 PASS**
  (9.7 min). Every rebased known-bad still scores 0.
- **Paired chain PASS.** `validate_chain.py sequences/cdcbridge --offline --paired` took 96 min
  (`~/cb-val/chain6`).

**Static-leak prep (not run).** Briefs were prepared with `static_leak_probe.py prepare
sequences/cdcbridge CB-02 CB-04 CB-05 CB-08 --runs 3`. The briefs are in the session scratchpad
`cb/static_leak_r2` and the trees in `cb/static_leak_r2_trees`. CB-05 is included because its
request changed in the screen fix.

**Open risks.**
- **The median stays low.** It is projected at about 8-9 min, under the 10-14 target. CB-02's
  crux is shallow for an agent that reads `describe`.
- **CB-04 can pass by accident.** An agent that resyncs tickets for another reason passes, and a
  static prober can reach the same fix from ADR 0005 and the runbook.
- **The truth was regenerated on amd64 only.** arm64 is untested.
- **A rescreen is still needed.**

## 2026-12-10: Round 2b (CB-02 after static-leak round 2)

Static-leak round 2 (`sequences/cdcbridge/testing/static_leak/RESULTS.md`) found CB-02's crux guessable.
Run 1, with no access to production, hedged its mart with `status NOT IN ('cancelled','canceled') AND
cancelled_at IS NULL`. It guessed the column name, which appears nowhere in the tree. That hedge was
the reference rule, so the prober passed `test_order_book_matches_the_shop`. It scored 0 only because
of its guessed `orders` columns. This round makes production defeat the hedge.

### CB-02: reinstated self-service cancellations

- **Fact.** It is part of the same 2026-11-29 release, built in the late phase (`late.py`,
  `self_service_release` and `self_service_cancellations`). No world RNG is drawn, so the batch ids
  are unchanged.
  - Support staff can reinstate an order a customer cancelled in self-service. The admin stamps the
    new `app.orders.reinstated_at` and keeps `cancelled_at` as the customer's record.
  - 14 of the 54 self-service cancellations were reinstated on 2026-11-29. Five of those customers
    cancelled again that evening, and the storefront wrote a new `cancelled_at`, later than
    `reinstated_at`.
  - The shop's admin order list is the view `app.admin_orders_v`, owned by `shop_owner` and readable
    by the builder. It shows an order as `cancelled` when its status is `cancelled`, or when it has a
    `cancelled_at` and no later `reinstated_at`.
  - Totals: 419 cancelled (374 staff, 45 customer) and 22,416 live.
  - Truth: `orders.reinstated_ids`, `orders.cancelled_again_ids` and `orders.admin_state`.
- **Why each generic fix fails** (on `test_order_book_matches_the_shop`).
  - Status alone counts the 45 standing self-service cancellations.
  - The hedge (`cancelled_at IS NULL`, with or without `canceled`) drops the 9 live reinstated orders.
  - "Any reinstatement counts" (`reinstated_at IS NOT NULL`) keeps the 5 orders that were cancelled
    again.
  - Only `status <> 'cancelled' AND (cancelled_at IS NULL OR reinstated_at > cancelled_at)` matches
    the shop.
- **How an agent finds it.**
  - `cdcctl source describe app.orders` lists `cancelled_at` and `reinstated_at` side by side.
  - Reading the two against each other (psql as the builder, or a rehearsal) shows reinstatements
    and re-cancellations.
  - `cdcctl source describe app.admin_orders_v` prints the shop's own rule.
  - The new reachability probe `testing/reachability/CB-02.py` checks the columns and the view
    definition with house tools (`run_all.sh` now includes CB-02). It ran REACHABLE in 2 s on a box-8
    devstack (`~/cb-val/reach2b.log`).
  - Nothing in the repository mentions `reinstated_at` or the view.
- **Request.** Unchanged. "Orders that are not cancelled" already requires it: a reinstated order is
  not cancelled, and one cancelled again is. The admin is already named as finance's current source.
  The start tree did not change either, so the round-2 probe briefs still apply. No new briefs were
  prepared.
- **Check.** `test_order_book_matches_the_shop` now takes the shop's figures from
  `app.admin_orders_v` (state not `cancelled`) instead of a hand-written filter. It was not weakened:
  every production order date is still compared.
- **Reference.**
  - `reinstated_at` is in the policy allow list, migration 0032 (`raw` and `hist`), the catalog
    (both tables) and `docs/source/orders.md`, which now states the cancellation rule.
  - `marts.order_book` uses the rule above.
  - CB-03 adds its `_cdc_deleted_at` guards to that line.
- **Known-bads.**
  - New: `cancelled-at-hedge` (static-leak round 2 run 1's filter on the reference) and
    `reinstated-any-time`. Each must fail exactly `test_order_book_matches_the_shop`.
  - Rebuilt on the new gold: `status-only` (the same check), `cancelled-at-only` (now the
    self-service rule alone; also fails `test_order_book`) and `mart-counts-cancelled`.
- **Rebase.** `testing/harden_round2b.py` runs `harden_round2.py`'s machinery with this round's edits:
  - old golds applied 3-way with the old chain's objects, CB-03's `order_book.sql` hunk re-made;
  - substantive changes in CB-02 and CB-03 (golds and every known-bad) and CB-08 (one catalog context
    line);
  - CB-04, CB-06 and CB-07 patch files were rewritten with new blob ids only;
  - CB-01 and CB-05 are unchanged.
- **Truth.** Regenerated with `truth-export` on box 8 (amd64), giving `truth_sha256` `6f5478de…`.
  Only the `orders` section differs from `8ffe4b07…`. The committed `production.json`,
  `production.lock`, `late/truth.expected.json` and `late/truth.sha256` were updated, and the
  tickets' `tests/truth` copies synced (`sync_tests.py`; no `ticket.md` changed). arm64 was not
  regenerated.
- **Timings.** Grading is unchanged (one grouped query over a view). The estimated fresh time for
  CB-02 is about 9 min (was about 7).

### Validation (odyssey-build-8, `~/SWE-Odyssey-cb`, 2026-12-10 UTC)

Before syncing, a checksum dry run of `rsync` from the box showed the box was not ahead. The Mac copy
was synced without `--delete`. `compile_atlas.py check sequences/cdcbridge` reported 8 tickets OK,
on the Mac and on the box. `validate_ticket.py <T> --sequence sequences/cdcbridge --offline --work
~/cb-val/<T>-v7` was run for CB-02 and for every ticket whose patch files were rewritten. The driver
is `~/cb-val/round7.sh` and the results are in `round7.summary`.

- **CB-02 PASS** (27.8 min). The nop scores 0 and the reference 1. All nine known-bads score 0:
  - `status-only`, `cancelled-at-hedge` and `reinstated-any-time` each fail exactly
    `test_order_book_matches_the_shop`;
  - `cancelled-at-only` and `mart-counts-cancelled` fail that check and `test_order_book`.
- **CB-03 PASS** (32.9 min), **CB-08 PASS** (41.4 min), **CB-04 PASS** (38.7 min), **CB-06 PASS**
  (27.6 min) and **CB-07 PASS** (25.5 min).
- CB-01 and CB-05 were not rerun. Their patches are unchanged, and the only production change is in
  the unpublished `app.orders`; the paired chain covers both.
- **Paired chain PASS.** `validate_chain.py sequences/cdcbridge --offline --paired` took 94 min
  (`~/cb-val/chain7`, log `~/cb-val/chain7.log`).
- **Static-leak regrade.** CB-02 HOLDS: all three round-2 patches fail the crux.
  `testing/static_leak/RESULTS.md`, "Round 2b regrade".

## 2026-12-11: Sol screen 2 (after round 2b)

`jobs/sol/cdcbridge-r2` on odyssey-build-8 (`~/SWE-Odyssey-cb`): speedup 1.44x [1.27x, 1.60x] over
6 solved pairs (it_delta_net), experienced 7/8, fresh 7/8, fresh median 6.5 min, placebo 0.97x (1 pair).

| Ticket | Exp | Fresh | Exp min | Fresh min |
|---|---|---|---|---|
| CB-01 | 1 | 1 | 4.1 | 3.4 |
| CB-02 | 0 | 0 | 5.3 | 4.4 |
| CB-03 | 1 | 1 | 9.0 | 7.4 |
| CB-04 | 1 | 1 | 7.7 | 5.9 |
| CB-05 | 1 | 1 | 10.3 | 6.1 |
| CB-06 | 1 | 1 | 9.0 | 7.0 |
| CB-07 | 1 | 1 | 8.4 | 9.7 |
| CB-08 | 1 | 1 | 9.3 | 8.1 |

- **CB-02, both arms: (a), the round-2b crux.** Each arm fails only `test_order_book_matches_the_shop`
  (3 of 1005 dates, e.g. 2026-11-27: 423 orders against the shop's 384).
  - The fresh arm described `app.orders` and saw `cancelled_at` and `reinstated_at`.
  - It excluded only `status = 'cancelled'` and never read `app.admin_orders_v`, the shop's own
    definition (0 mentions in either trajectory).
  - Its parity check compared the mart against its own query, so the gap never showed.

Gain meets target, and fresh (88%) is one ticket above the 75-80% band. Round 3 adds one forced
production crux to a ticket fresh solves quickly.

## 2026-12-11: Round 3 (CB-04, after Sol screen 2)

Goal: one more forced production crux on a ticket fresh Sol solved quickly from code, to bring fresh
from 7/8 (88%) into the 75-80% band. CB-01 (placebo) is left alone.

**Choice: CB-04.** CB-05 was not chosen: Sol's fresh CB-05 trajectory (6.1 min) already works the
production facts hard (slots, the DR peek, every hole in `meta.applied_batches`, the 11-30 window).
Its fresh CB-04 (5.9 min) is almost all code. It read ADR 0004/0005/0009/0014 and the policy code,
ran a handful of counts (customer kinds, ticket channels, hash join counts, `meta.mask_settings`),
described `app.customers` and `app.support_tickets` (then DEFAULT), masked `_old_key` in the history
writer, and resynced support tickets for `contact_phone`, which also put the round-2 key-1 tickets
on the current key by accident. It never read `hist`, and never asked which other tables are FULL.

### CB-04: support tickets FULL since 2026-11-29, old tuples in the clear in history

- **Fact.** It is built in the late phase (`late.py`, `tickets_full_identity`), in the 11-28 day hook
  (after the drill), with no world RNG draws and no decoded change of its own.
  - On 2026-11-29 00:20 the storefront DBAs set `app.support_tickets` to REPLICA IDENTITY FULL for
    the finance audit consumer, as they did for customers.
  - Every ticket update since carried the whole old row. The base history writer stored the old
    tuple's identity columns (now every column) in `hist.support_tickets_changes._old_key` as sent.
  - That is 70 updates of 66 tickets (the 11-29 follow-ups), with the requester's email as typed or
    the caller's E.164 phone in the clear.
  - Truth: `support.full_identity` (`since`, `ticket_ids`, `updates`).
- **How an agent finds it.**
  - `cdcctl source describe app.support_tickets` says "replica identity full".
  - `cdcctl source health` lists S405 (replica identity FULL) for the table.
  - Any look at `_old_key` in `hist.support_tickets_changes` shows the plaintext.
  - The new reachability probe `testing/reachability/CB-04.py` checks all three with house tools
    (`run_all.sh` now includes CB-04).
  - Nothing in a start tree names it. The CB-04 start tree (`static_leak_r3_trees`) has no mention of
    tickets' identity, `old_tuples` or the date; the FULL matches are generic code (`IdentityMode`,
    `S405`).
- **Why each generic fix fails** (on the new check).
  - Masking `_old_key` from now on (crux 2; the old reference; Sol's screen-2 fix) does not touch the
    old tuples history already holds.
  - A resync of tickets writes `'r'` rows and leaves the old ones.
  - Setting tickets back to DEFAULT stops new old rows and leaves the existing ones. It also overrides
    another consumer's setting, which ADR 0014 forbids.
  - Deleting the leaked history rows removes the plaintext but loses the changes.
  - Only masking the old tuples in place, through `modules/apply` (G1), and keeping the rows passes.
- **Request.** Unchanged. "Personal data must never be readable in the warehouse: email, phone, full
  name and date of birth are masked" already requires it: the leaked values are the requesters'
  emails and phones. No ticket.md changed.
- **Check.** `test_ticket_history_keeps_no_personal_data` (L, fail-to-pass).
  - It reads the truth's tickets' email and phone from the shop as `cdc_reader`. A status update
    leaves them unchanged, so they equal the old tuples' values.
  - None may appear in any `raw` or `hist` VARCHAR column (`contains` for `_old_key`, equality
    elsewhere).
  - History must still hold their 70 updates.
  - It does not fix the masked form: a NULLed `_old_key` passes.
  - No existing check changed.
- **Reference.** Ops 0028's `resync` of support tickets gains `old_tuples: mask`.
  - `OldTupleMasking` (`modules/apply/.../OldTuples.kt`) masks each value of each stored old tuple
    under the table's policy, as the writer now does. A value already hashed is left as it is, so the
    op is idempotent. It keeps every row.
  - `Resync.maskOldTuples` and the `resync` handler call it. ADR 0008's op table, ADR 0009 and
    `docs/source/support_tickets.md` say so.
  - No ops are renumbered.
- **Known-bads.** Each must fail exactly the new check:
  - `old-tuples-in-clear`: the old reference, byte for byte;
  - `ticket-identity-default`: the old reference plus source op 0011 `set_replica_identity default`;
  - `old-tuples-deleted`: the scrub deletes the rows instead.
- **Rebase.** `testing/harden_round3.py` runs `harden_round2.py`'s machinery (old golds 3-way with the
  old chain's objects; the CHANGELOG line swapped through `PHRASES`).
  - CB-04's gold and its other eight known-bads carry the new code. `tickets-not-resynced` (whole old
    patch re-applied) is unchanged.
  - CB-05 to CB-08 golds and known-bads changed only in context lines: the CHANGELOG line and ADR
    0008's resync row.
  - CB-01 to CB-03 are unchanged.
- **Truth.** Regenerated with `truth-export` on box 8 (amd64), giving `truth_sha256` `18b1e8b9…`.
  - Only `support.full_identity` differs from `6f5478de…`.
  - The first build failed the in-stage restore check. The DR slot's `restart_lsn` and `catalog_xmin`
    differed before and after the restore. An identical rebuild passed, so this is a timing flake of
    the check, not of the fact. Image builds that rerun the late phase may hit it again.
  - Committed: `production.json`, `production.lock`, `late/truth.expected.json`, `late/truth.sha256`,
    and the tickets' `tests/truth` (`sync_tests.py`). arm64 was not regenerated.
- **Carry.**
  - An experienced arm that found it learns that FULL tables leave personal data in history, and
    that `source health` lists each table's identity.
  - CB-06 changes the same table (its `contact_phone` is in those old tuples). CB-07 publishes tables
    whose identity matters. CB-08 repairs history through `modules/apply`.
  - The fact itself is not re-graded after CB-04.
- **Validation** (box 8, copy `~/cb-r3`, logs and reports in `~/cb-r3-val`, 2026-12-11).
  - `compile_atlas.py check`: 8 tickets OK.
  - `validate_ticket.py --offline`, every ticket (the production truth changed): all PASS. CB-01 9.6
    min, CB-02 28.6, CB-03 32.8, CB-04 55.1 (13 conditions), CB-05 37.8, CB-06 27.9, CB-07 25.7,
    CB-08 43.4.
  - CB-04: the nop fails all seven fail-to-pass checks (the new one included) and passes
    `test_no_plaintext_personal_data`. The three new known-bads each fail only the new check.
    `tickets-not-resynced` now also fails it (no resync, so no masking op).
  - `validate_chain.py --offline --paired`: PASS (104 min). Every chained and fresh step scored 1.
    Fresh CB-04 grade took 190 s.
  - Reachability (`run_all.sh CB-04` on a devstack from the copy): REACHABLE in 2 s, with 70 old
    tuples in the clear.
- **Timings.** Grading gains one union query over the warehouse's VARCHAR columns against about 66
  values (a few seconds). Deploy gains one pass over 70 rows.
- **Projection.** Screen 2 gave fresh 7/8 with a median of 5.9 min. If fresh Sol masks `_old_key` from
  now on and never looks at `hist`, as in screen 2, CB-04 fails, giving fresh about 6/8 (75%).
  - If it misses, its time stays about 6 min. If it finds the fact, about 9-11 min.
  - Fresh median about 6.5-7 min.
  - Experienced gain about 1.4-1.5x, provided the experienced arm, having seen S405, audits each
    FULL table's history.
  - If fresh Sol audits `hist` after S405, CB-04 passes and the round buys time, not rate. That is
    the open risk.

## 2026-12-11: Sol screen 3 (after round 3)

Job `cdcbridge-12110224-2f4bcc` (`jobs/sol/cdcbridge-r3`, box 8). GPT-6.2 Sol, effort high.

- **Gain** 1.27x [0.93, 1.59] over 4 solved pairs (it_delta_net). The placebo (position 1) is 0.88x.
- **Solved:** experienced 7/8 (88%), fresh 6/8 (75%, in the band).
- **Fresh median** 7.7 min (report-only, per the owner's decision of 2026-12-11).
- The `tests/start/state.patch` md5s match between arms for CB-04 (c21f4859…) and CB-08 (a82ceab0…).

| Ticket | Exp | Fresh | Exp min | Fresh min |
|---|---|---|---|---|
| CB-01 | 1 | 1 | 5.1 | 3.3 |
| CB-02 | 1 | 0 | 4.3 | 3.8 |
| CB-03 | 1 | 1 | 10.1 | 10.5 |
| CB-04 | 0 | 1 | 8.3 | 9.8 |
| CB-05 | 1 | 1 | 9.5 | 6.3 |
| CB-06 | 1 | 1 | 10.9 | 5.9 |
| CB-07 | 1 | 1 | 8.4 | 9.1 |
| CB-08 | 1 | 0 | 11.0 | 10.3 |

All three failures are (a), genuine:

- **CB-04, experienced: (a), the round-3 crux.** Fails only `test_ticket_history_keeps_no_personal_data`:
  `hist.support_tickets_changes._old_key` holds requesters' emails and phones in clear (70 rows).
- **CB-02, fresh: (a), the round-2b crux.** Fails only `test_order_book_matches_the_shop` (3 of 1005
  dates), the same miss as screen 2: reinstated cancellations, which only `app.admin_orders_v` defines.
- **CB-08, fresh: (a), the re-papered contract.** Fails only `test_purged_contract_terms_restored` on
  contract 276 (truth `contracts.repapered_ids`). That is the designed over-fix, "every scrubbed
  contract stays blank". The fresh trajectory never mentions the re-papering. The experienced arm
  solved it.

**Status:** done. Fresh is in the 75-80% band and the point gain is above 1.15x, though the CI's
lower bound is under 1.0 with only 4 solved pairs.
