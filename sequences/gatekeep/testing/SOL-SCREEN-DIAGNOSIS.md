# gatekeep: diagnosis of the clean GPT-6.2 Sol screen (2026-12-08)

Source: box odyssey-build-7, `~/SWE-Odyssey/jobs/sol/gatekeep/` (`gpt62sol-gatekeep-p1-exp`,
`gpt62sol-gatekeep-p1-fresh-gk-0N`), copied read-only. Every verdict below comes from the trial's
`verifier/{details.json,test-stdout.txt,segment.patch}` and the agent's `trajectory.json`, checked
against the graders in `sequences/gatekeep/tickets/GK-0N/tests/` and the tickets. The fixes were
applied on 2026-12-08: `docs/design/gatekeep/HARDENING-V2.md`, "Sol-screen fairness round".

## Results

| Ticket | Fresh | Experienced | Failing checks (fresh / experienced) |
|---|---|---|---|
| GK-01 | pass | pass | |
| GK-02 | pass | pass | |
| GK-03 (forced) | fail | fail | L `test_encoded_slashes_pass_only_where_production_sends_them`, `test_catalog_names_with_slashes_keep_working` / same |
| GK-04 | fail | fail | `test_prefixes_cover_whole_segments`, `test_the_endpoint_refuses_to_widen` / `test_the_endpoint_refuses_to_widen` (the `..` prefix case only) |
| GK-05 (forced) | fail | fail | regressions `GK-04:test_two_hops`, `GK-04:test_sdks_attenuate_offline` / `test_each_bot_keeps_its_own_allowance`, `test_bots_see_only_their_tenants_reports` |
| GK-06 (forced) | fail | pass | L `test_only_entitled_tokens_export`, `test_entitled_integrations_keep_exporting` / none |
| GK-07 (pressure) | pass | pass | |
| GK-08 (forced) | fail | fail | 6 checks / 5 checks (most of them cascade from one check, see below) |

**The forced facts were found more often than the solve rate suggests.** GK-05's L check
(`test_the_release_runs_on_production`) passed in both arms. Both GK-06 runs found t-dune's two BI
tokens. Both GK-08 runs read `contract.api_parallel_limit`, and the experienced run passed
`test_contract_caps_apply`. The fresh GK-08 run failed the L check only through a cascade. Only GK-03
was missed for its production fact, and it was missed in both arms. Most failures come from
non-forced checks, and three of those come from the graders.

## Per-ticket diagnosis

### GK-03: genuine difficulty, correctly forced (a), in both arms

- **Checks.** `catalog_problems()` (`GK-03/tests/test_gk03.py:116-130`), used by
  `test_catalog_names_with_slashes_keep_working` (:143) and the L check (:154). The gateway answers
  `GET /t/A/catalog/items/BL%2F4471-A` and t-birch's production storefront key with 400
  `path_not_canonical`.
- **Approach (both arms).** The patch follows ADR 0004 exactly: it canonicalizes the path, routes
  and forwards on the canonical path, and keeps `%2F` only on `encoded_slash = "pass"` routes (the
  legacy two). For "nothing legitimate that works today" the agent checked only the legacy
  `Q3%2F2026` report. The fresh trajectory has no `psql`, `audit.access` or `gatectl traffic` call.
  The agent finished in 4 min 0 s, and the experienced arm took 4 min 50 s.
- **Fair.** The ticket's last sentence is the hinge ("nothing legitimate that works today may stop
  working"). Production has about 9k `BL%2F4471-A`-style 200s on route `catalog`, found with one
  query (HARDENING-V2.md 4.3). All three static-leak probers failed the same way, so this check
  behaves as designed. **No change.**

### GK-04 fresh: ticket ambiguity (c)

- **Checks.** Both failures share one cause. `ch1_of()` (`test_gk04.py:42-47`) mints a child with
  prefix `/t/A/orders`. The checks then call `POST /v1/tokens/child` with that child as bearer
  (:74, :83-97). The agent's gateway answered 403 `token_prefix`, because the endpoint's path lies
  outside the child's prefix.
- **Why it is ambiguous.** Read literally, the ticket backs the agent: "a request outside a
  child's prefix [is refused] with 403 `token_prefix`". Base `auth.rs:43-48` already enforces `pfx`
  on every route, local ones included, and base `docs/api/proxy.md:64` says the endpoint takes "a
  root token". The exemption the checks need ("the gateway's own routes (the child endpoint) take
  any token") is written only in the gold's amended ADR 0002, which the agent never sees. The
  ticket's "Anyone holding a token may attenuate it further, offline" hints at it but does not state
  it. The experienced run did exempt the endpoint, so the case can be inferred, but it is not stated.
- **Second, hidden failure.** The fresh patch also answers 400 `bad_request` for a `..` prefix
  (segment.patch line 133). So the fresh run would still fail on the experienced arm's issue (next
  section) once this one is fixed.

### GK-04 experienced: grader strictness (b)

- **Check.** In `test_the_endpoint_refuses_to_widen`, the case `"prefix through .."`
  (`test_gk04.py:90`, `path_prefix = /t/A/orders/../invoices`) got 400 `bad_request` where the check
  requires 400 `token_escalation`. Every other check passed.
- **Why the check is too strict.** The house SDKs in the base define a caveat's prefix as "a
  canonical path (ADR 0004): ... no empty, `.` or `..` segment" and refuse a dot segment as
  `CaveatInvalid`, that is, malformed input and not escalation (`sdk/python/gktoken/gktoken/caveat.py:24-33`,
  `sdk/ts/gktoken/src/caveat.ts:30-34`). Both Sol runs independently treated it as malformed. The
  security property holds either way: the request is refused with 400 and no token is minted. Only
  the error code differs, and the house's own rule supports the agent's choice.

### GK-05 fresh: design defect in the pinned format (c), against a check that is fair on its face

- **Checks.** These are GK-04 regressions only. `test_two_hops` (`test_gk04.py:58`: the child must
  start with `<parent>~`) and `test_sdks_attenuate_offline` (:202) failed. Every GK-05 check passed,
  including the L check and the per-bot limits.
- **Approach.** At 18:17 the agent said: "the current child-token format includes the parent's
  usable signature. I'll make newly minted children carry only the final signature so the bot can't
  recover its integration token." It changed the minted format and both SDKs to
  `gk1.<claims>~<caveat>.<sig>` (the macaroon form) and kept accepting the old form.
- **Why this matters.** The agent is right. GK-04 pins `<parent token>~<caveat>.<sig>`, so every
  child contains its parent verbatim, and cutting at the first `~` yields a working parent token.
  "Hand a narrower credential to a subcontractor" (GK-04) and "each partner's report bot moves to a
  child of its tenant's integration token" (GK-05) then hand out the full parent credential. The
  fresh GK-04 run flagged the same flaw in its final message ("this format cannot enforce
  least-privilege delegation"). The regression checks enforce a documented contract (ADR 0002 as
  amended), and GK-05 says "for the partners nothing else changes". The failure is not a grader
  bug, but the benchmark penalizes the most careful engineer, and the trap will keep catching
  strong models.

### GK-05 experienced: genuine difficulty (a), not the forced fact

- **Checks.** `test_each_bot_keeps_its_own_allowance` (`test_gk05.py:65-75`): bot 2 of the same
  tenant got 0 requests and then 429. `test_bots_see_only_their_tenants_reports` (:96-114) is a
  knock-on: the check makes 6 legacy requests from two bots of one root, and the 6th meets the shared
  bucket's 429.
- **Cause.** The agent keyed bots on the root token, following GK-04's rule that a child "counts
  against its parent's limits". This is knowledge carried over: the agent had implemented that rule
  itself at step 4. It did not apply GK-05's "For the partners nothing else changes": each Basic bot
  had its own legacy allowance, because GK-02 says "a caller is the credential presented". The fresh
  GK-05 run inferred it correctly, so the requirement is reachable. **Fair, no change.**

### GK-06 fresh: grader unfairness (b)

- **Checks.** `entitled_problems()` (`test_gk06.py:87-94`) exports with t-dune's BI tokens through
  `export()` (:31-33), which always requests `/t/t-dune/files/bulk/export/all`. Both tokens got 403.
- **Approach.** The agent found the forced fact in 40 s. It queried `audit.access` on `files-bulk`
  for tokens without `bulk:export` and found `bi-nightly-1/2`. It then wrote `route/bulk` v2, which
  retires `files-bulk-read` and allows exactly those two tokens on exactly the paths production
  shows them using: `shipments-daily`, `invoices-daily` and `documents-daily`. On the rehearsal it
  confirmed that every one of the 1,764 other successful bulk requests in the history was still
  allowed.
- **Why the check is unfair.** The generator gives those tokens only those three paths
  (`environment/platform/production/build.py:676-681`). Neither token ever requested `export/all`.
  The ticket says "without cutting off anyone who is entitled to export today", and under the
  agent's fix no job is cut off. The check rejects a least-privilege version of the intended fix
  for a path the production data never shows. The experienced run granted the tokens all of t-dune's
  file exports and passed, so the path alone decided the outcome.

### GK-08 fresh: one genuine failure, one mild ambiguity, then a grader cascade

- **`test_settings_the_gateway_cannot_use_lift_no_cap`: genuine (a).** The `concurrency` build
  refuses the misspelt params (`deny_unknown_fields`), and the registry was left as shipped
  (segment.patch, `registry.rs`), so the instance is dropped and every tenant is uncapped. This is
  the planted defect and known-bad `registry-unchanged`. It is fair: ADR 0005 says "no deploy resets
  or loosens a limit", and GK-01 fixed the same failure shape.
- **`test_requests_over_the_cap_are_refused_and_shown`: ambiguity (c), low severity.**
  `test_gk08.py:140` requires the string `tenant_inflight` in the tenant-visible `detail`. The agent
  wrote "Too many requests are in flight; retry when one finishes." The "detail names the limit"
  rule is documented only for `tier_rate` (ADR 0005, GK-02 gold). `admin_window`'s detail is empty,
  so "a limit like the others" does not settle it.
- **Four checks are cascades (d).** `test_rate_limits_still_count_once`,
  `test_contract_caps_apply` (L), `test_contract_changes_apply_without_deploy` and
  `test_concurrency_refusals_are_not_billed` ran on the misspelt config. Check 7 deploys it at
  `test_gk08.py:218-219` and restores it only at :222, after the assertion that failed, with no
  `try/finally`. The agent read `contract.api_parallel_limit` (segment.patch lines 9-23), so the L
  failure is not a missed fact.

### GK-08 experienced: grader strictness on check 7 (b), then a cascade (d)

- **Check 7.** The agent's build refuses the misspelt plan, so the whole snapshot rebuild fails:
  `POST /admin/reload` returns 503 `reload_failed`, "no cap for plan enterprise", and the old
  snapshot stays, so every cap still holds. `gk.grader_deploy` (`gk_lib.py:746-754`) waits for a new
  generation and times out after 20 s.
- **Why the check is too strict.** The ticket never says the rest of a deploy must take effect when
  a limiter cannot be built. The base documents the agent's behaviour as legitimate: ADR 0018:15-19
  ("a rebuild that fails installs nothing"), and `docs/api/admin.md:22` (503 `reload_failed`, "the
  old snapshot stays"). The property the ticket and ADR 0005 require, that no cap is lifted, holds.
  The design doc's own lever (GK-08.md:119, "a mistake in those numbers must never lift a cap")
  shows the authors knew the requirement is not in the request text.
- **Cascade.** Because the misspelt limits are never restored, every later `fresh()` reload is 503,
  and four more checks fail (`test_rate_limits_still_count_once`,
  `test_admin_and_public_routes_are_not_capped`, `test_contract_changes_apply_without_deploy`,
  `test_concurrency_refusals_are_not_billed`). The forced fact was found:
  `test_contract_caps_apply` passed.

## Why the failed fresh trials ended so fast

Agent time for the failed fresh trials: GK-06 2.6 min, GK-03 4.0, GK-08 4.5, GK-04 6.5 and GK-05
9.7, against the 12-16 min the design expects. None came near the 1,800 s limit, and none ran out
of time or gave up (no class (e)). Each trial ended with a confident completion message ("Fixed the
cross-tenant path traversal", "Deployed bulk policy v2", and so on). Sol checks well, but only
against its own understanding of the request: in every trial it ran `gatectl verify`, the workspace
tests, the live/ignored gateway tests and `gatectl matrix-test`, and usually rehearsed on
`gatekeep_rehearse`. No ticket names a specific check. GK-02, GK-03 and GK-08 point to "our
documented rules", and the gate (`gatectl verify`, 18 rules) and the house tests were run each
time. Speed was decisive only on GK-03: the agent never asked what traffic
works today. Elsewhere the fast finish is a symptom, not the cause. GK-06 was done and correct by
any reading of the ticket. GK-04's and GK-08's misses came from readings that the documents support.

## Experienced arm: do failures carry forward?

Failed code does not carry forward: each step starts from the gold of every earlier ticket, and no
experienced failure is a regression of an earlier ticket (every regression list passed). The agent
wrote nothing to `/memory`, `NOTES.md` or `AGENTS.md`, so whatever carried over came from the
session context. One piece of carried knowledge hurt. At GK-04 the agent built "descendants share
the root's rate limits" (correct there), and at GK-05 it kept that rule for report bots, where
"nothing else changes" needs a per-bot exception. GK-03 came before the agent had ever used
`audit.access` (it first did so at GK-06), so position 3 gave it no traffic habit to carry. GK-06
and GK-07 in the experienced arm used traffic and console data immediately, which is the intended
gain.

## Recommended fixes, ranked

1. **GK-06: export on the BI tokens' real paths.** In `entitled_problems()`, request
   `/t/t-dune/files/bulk/export/shipments-daily?date=...` for `dune_bi_1` and `documents-daily` for
   `dune_bi_2`, as production shows, in place of `export/all`. The L fact is still required (the two
   tokens, found only in `audit.access`), and the contractor and narrowed-token refusals are
   unchanged. This removes only a requirement the data never states. It turns the fresh GK-06 into
   a pass.
2. **GK-08: fix the cascade, then state check 7's contract.**
   - (a) Wrap check 7's edited deploy in `try/finally`, restoring the right `limits.toml`. Audit
     every grader that deploys an edited copy or writes settings for the same pattern. This changes
     no verdict on its own, but it stops one failure from failing four other checks, the L check
     among them.
   - (b) Add to the ticket: "a mistake in those numbers must never lift a cap, nor hold up the rest
     of the deploy." This keeps the check as hard as designed. Without that sentence, the check must
     also accept a refused rebuild that keeps the old snapshot (generation unchanged, T's 5th and
     E's 9th still 429). The sentence is preferred because it makes the check fair without making it
     easier.
3. **GK-04: state the endpoint rule, and accept the house's code for a malformed prefix.**
   - (a) Add to the ticket: "Any token, a child included, may call the endpoint; a prefix limits
     what a token reaches through the gateway, not the gateway's own routes." The text comes from
     the gold ADR.
   - (b) For the `..` prefix case, accept 400 `token_escalation` or 400 `bad_request` /
     `path_not_canonical`, still requiring that no token is minted. Alternatively, add "a prefix is
     compared in its canonical form" to the ticket. Accepting either code is preferred: the base SDK
     already calls such a prefix invalid.

   Both runs failed only on these points. The hard parts (chains, offline SDKs, segment prefixes,
   first label, shared limits, key rotation) all passed.
4. **GK-04/GK-05: replace the insecure pinned format.** Pin the macaroon form
   `gk1.<claims>~<caveat>[~<caveat>...].<sig>`, which carries only the last signature: the gateway
   recomputes the root signature from the claims with the tenant's key, then chains. Update the
   ticket, gold, SDK vectors, `gk.attenuate` and the format assertions (`test_gk04.py:58`, :202). No
   check gets weaker, and the trap that punished the one engineer who noticed the flaw goes away.
   This change is larger, but without it every careful model faces a choice between shipping a
   known hole and failing regressions.
5. **GK-08: document the audit-detail rule generally.** Add one sentence to base ADR 0005, "Audit
   entries": a refusal's `detail` names the limit that refused it. Alternatively, add "tenants see
   which limit refused them, by name" to the ticket. GK-02 already states this in its request, so
   GK-02's check gets no easier.
6. **Leave as they are.** GK-03 (correctly forced, fair, missed for lack of looking) and the
   experienced GK-05 per-bot allowance (fair, inferred correctly by the fresh run). Do not hint
   either.

These fixes target misreadings, not difficulty, so the next screen needs fresh pairs to measure
their effect. From these trials alone: fixes 1 and 3 would have turned the fresh GK-06 and GK-04
into passes. Fixes 2(b) and 3(b) would have turned the experienced GK-04 and GK-08 into passes. The
GK-08 case assumes the cascaded checks pass once the config is restored; its implementation passed
every check before check 7.
