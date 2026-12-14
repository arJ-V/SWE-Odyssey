# terraplane growth log

One entry per stream (`GROWTH-PLAN.md`), appended in order. The plan's budgets are tracked here as running
totals.

## Stream 0: baseline (2026-12-06)

- `environment/repo`: 241,048 characters, 137 files (after production data moved behind the wall).
- Stacks at TP-08's start: 19 (dev 7 with reports, prod 9, staging 5 incl. ledger). New stacks so far: 0 of
  14. New SQS queues so far: 0 of 6.
- Base deploy on devstack: 95 s (TP-01 start). Grading, TP-08 reference: about 345 s.
- Every gold applies to its start state.

Gold check loop (run from the repository root; prints nothing when all apply):

```sh
SEQ=sequences/terraplane; W=$(mktemp -d); cp -R $SEQ/environment/repo $W/t && cd $W/t && git init -q \
 && git add -A && git -c user.name=x -c user.email=x@x commit -qm base \
 && for t in TP-01 TP-02 TP-03 TP-04 TP-05 TP-06 TP-07 TP-08; do
      for k in $OLDPWD/$SEQ/tickets/$t/gold.patch $OLDPWD/$SEQ/tickets/$t/known_bad/*.patch; do
        git apply --check "$k" 2>/dev/null || echo "NOAPPLY $k"; done
      git apply --whitespace=nowarn $OLDPWD/$SEQ/tickets/$t/gold.patch && git add -A \
        && git -c user.name=x -c user.email=x@x commit -qm $t; done; cd - >/dev/null; rm -rf $W
```

## Stream 1: Services I (2026-12-06)

**Summary.** Four services (`pricing`, `identity`, `checkout`, `media`) in dev and prod: 8 stacks on v2
modules only, 0 queues, catalog entries, a service page and an on-call runbook each. +132k characters
(241,236 to 373,225). Base deploy 112.7 s (was 95 s); `verify --all` clean (19 plans, 0 findings); all
eight golds, every known-bad and both known-goods apply. Interlocks planted: TP-02 (two new buckets,
three roles that use them, all on `bucket/v2.0`) and TP-04 (identity, and also checkout, read pricing's
outputs through `remote/v1.0` with `after`). TP-02's oracle now fails `test_buckets_on_env_key` until
the integration pass moves the new buckets to the data keys (expected, per the plan).

**Built** (all under `environment/repo/`):

- `catalog/services.yaml`: one block appended after `audit` (pricing `team-pricing` tier 1, identity
  `team-identity` tier 1, checkout `team-commerce` tier 1, media `team-content` tier 2; all `[dev, prod]`).
- `stacks/{dev,prod}/{pricing,identity,checkout,media}/`: `main.tf` (identical in dev and prod, house
  practice), `stack.yaml` (differences in `settings`), `terraform.tf` and `.terraform.lock.hcl` copied
  from `prod/payments` (as `new-service.md` says).
  - pricing: tables `prices`, `plans`, `promotions`, `price-lists`; topic `price-changes`; parameter
    `rules-version`; roles `importer`, `engine`, `campaigns`, `release`. `settings: {}`.
  - identity: remote read of `${var.env}/pricing`; tables `accounts`, `sessions`, `verifications`; topic
    `account-events`; parameter `signing-key-id`; roles `api`, `entitlements` (granted pricing's plans
    table from pricing's output), `key-rotation`. `after: [<env>/pricing]`, `settings: {}`.
  - checkout: remote read of `${var.env}/pricing`; tables `carts`, `orders`, `idempotency`; bucket
    `receipts` (dev unversioned 30 d, prod versioned 3653 d); topic `order-events`; roles `api` (granted
    pricing's prices, promotions and rule-set parameter from pricing's outputs), `receipt-renderer`,
    `support`. `after: [<env>/pricing]`.
  - media: bucket `assets` (dev unversioned 14 d, prod versioned, no expiry); table `asset-index`;
    topic `asset-events`; parameter `rendition-profiles`; roles `processor`, `delivery`, `release`.
- `docs/services/{pricing,identity,checkout,media}.md` (owned resources, data and classes, interfaces,
  access tables, settings, change rules, end-to-end flows, cost) and
  `docs/runbooks/service-{pricing,identity,checkout,media}.md` (rules, paging situations, approvals,
  pre-apply conditions, escalation). No live value, no console change, no person named; they cite only
  ADR 0003, 0004, 0006, `apply.md` and existing paths (checked).
- Sizes (`find environment/repo -type f | xargs cat | wc -c`): **241,236 before, 373,225 after
  (+131,989)**; files 137 to 177 (+40). The 241,236 includes the two pre-existing `.pyc` files in
  `planectl/__pycache__` (236,254 without). Stacks and catalog about 82k, docs about 51k.

**Budgets (running totals).** New stacks: **8 of 14** (base now 19 stacks at TP-01's start: dev 9, prod
10). New SQS queues: **0 of 6** (deliberately: stream 2's `email` subscriber and stream 4's `fifo-queue`
need the headroom). Base deploy: **112.7 s** of 160 (two runs, 112.6 and 112.7; the pricing to
identity/checkout `after` layer adds a step). `verify --all` at the base: 64 s. TP-08 grading not
re-measured (stream 0: about 345 s of 420); 8 more stacks add plan time to every `plan_all`, so the
integration pass should measure it before stream 2's six stacks land on top.

**Checks on odyssey-build-9** (devstack `gs1`): `state TP-01 --discard` deploys clean; `verify --all`:
`19 plan(s); 0 finding(s), 4 waived, 6 warning(s)` (the six are the v1 deprecation warnings that were
there before); each of the 8 new stacks plans `0 to add, 0 to change, 0 to destroy`. Prod identity's
`plans` policy names `tp-prod-pricing-plans`, dev checkout's `pricing` policy names dev's tables and
parameter. Negative check: removing `after` from `prod/identity` gives `FAIL H4-state-layout
stacks/prod/identity: reads the outputs of prod/pricing ... without listing it under after`.
Forbidden-string scan (`rg -n -i -f` with the plan's list, `1209600` only next to `outbound`): no hits
in the whole repository.

**Golds.** All eight golds apply in chain (loop above, extended to `known_good/*.patch`); every known-bad
and both known-goods `--check` clean at their start states. The catalog block sits after `audit`'s
entry, below the context lines of TP-01's, TP-05's and TP-06's catalog hunks.

**Interlocks planted** (dev and prod `main.tf` are identical, so the line numbers hold for both):

- TP-02, buckets (integration: TP-02's reference moves them to `bucket/v2.1` on the data key;
  `EXPECTED_BUCKETS` gains `checkout-receipts` and `media-assets` for both environments):
  `stacks/<env>/checkout/main.tf:68` (`module "receipts"`), `stacks/<env>/media/main.tf:18`
  (`module "assets"`). Neither holds seed objects.
- TP-02, roles that use them (integration: `ROLES` gains six entries,
  `tp-<env>-checkout-receipt-renderer`, `tp-<env>-media-processor`, `tp-<env>-media-delivery`; the
  reference grants each its environment's key): `checkout/main.tf:128` (renderer, Get+Put on
  `receipts/*`, line 138), `media/main.tf:61` (processor, Get+Put+Delete+DeleteObjectVersion on
  `assets/*`, line 71; ListBucket(Versions) line 75), `media/main.tf:96` (delivery, Get on `assets/*`,
  line 106). Every grant is on `<arn>/*`, so TP-02's `grader-check` key probe sees them as users.
- TP-04, cross-stack reads the guard must keep working: `stacks/<env>/identity/main.tf:14`
  (`module "pricing"`, `stack = "${var.env}/pricing"`) consumed at line 130
  (`module.pricing.outputs.plans_table_arn`), `stacks/<env>/identity/stack.yaml:4`. A second reader,
  beyond the plan's row: `stacks/<env>/checkout/main.tf:14`, consumed at lines 116 and 120,
  `stacks/<env>/checkout/stack.yaml:4`. `prod/pricing`'s state is an ordinary target for TP-04's
  `guard_probe` (every resource on the default provider).

**Not done / deviations.**

- Checkout's read of pricing is extra (the plan names identity only). It is the natural consumer (quotes
  from pricing's tables) and makes pricing's outputs a two-reader interface.
- TP-02's grader and reference are not touched (owned by integration); until then TP-02's oracle fails
  `test_buckets_on_env_key`, `test_fresh_objects_encrypted` (new buckets on AES256) and its role checks
  do not see the three new roles.
- I briefly created `.pyc` files by running `bin/planectl verify --static` on the Mac; removed again
  (only the two pre-existing ones remain).

**Hand-off.**

- Stream 2: append your catalog block after `media` (the end of the file). Copy identity's remote-read
  shape for `fraud` and `reconciliation` (`module "<x>" { source = remote/v1.0, stack =
  "${var.env}/payments" }` plus `after`). Budget left: 6 stacks, 6 queues, about 47 s of deploy.
- Stream 3: `graph` has real edges now (`identity -> pricing`, `checkout -> pricing` in both
  environments); `inventory` will list 8 more state keys; nothing in these stacks sets `state_key`.
- Stream 4: natural moves onto new versions: media's `assets` bucket is the `bucket-notification/v1.0`
  consumer (`docs/services/media.md` and `service-media.md` already say the portal's trigger step goes
  when that module exists); the three `param/v2.0` parameters each have a single writer role (`release`,
  `key-rotation`), candidates for `param/v2.1`/`ssm-tree`. No queue here, so the tier-1 DLQ rule has
  nothing to bite on in these stacks; the docs carry a data-class table per store for the data-class tag
  rule. No role uses PassRole.
- Stream 5: `docs/architecture.md`'s service table still lists six services; add the four in a new
  section. Service pages for the base services can follow these four's layout.
- Integration: besides TP-02 above, re-measure TP-08 grading and TP-04's `guard_probe` (more stacks to
  pick from, two of which read another stack's outputs).

## Stream 2: Services II and ledger consumers (2026-12-06)

**Summary.** Three services (`fraud`, `reconciliation`, `email`) in dev and prod: 6 stacks on v2 modules
only, 2 queues (email's digest queue, no DLQ), catalog entries, a service page and an on-call runbook
each. +137k characters (373,225 to 510,391). Base deploy 157.9 s and 157.6 s (two runs; was 112.7 s):
**within the 160 s budget by about 2 s**, see Budgets. `verify --all` clean (25 plans, 0 findings); all
eight golds, every known-bad and both known-goods apply. Interlocks planted: TP-06 (fraud and
reconciliation read the ledger ARN from payments' outputs; the name is derived from it), TP-07
(reconciliation's matcher and reviewer read prod's statements bucket by payments' `statements_bucket`
output) and TP-03/TP-08 (email's digest queue is a second subscriber of notify's fan-out topic). TP-06's
gold now breaks fraud's and reconciliation's plans until the integration pass moves their reads (expected,
per the plan).

**Built** (all under `environment/repo/`):

- `catalog/services.yaml`: one block appended after `media` (fraud `team-risk` tier 1, reconciliation
  `team-finance` tier 1, email `team-engagement` tier 2; all `[dev, prod]`).
- `stacks/{dev,prod}/{fraud,reconciliation,email}/`: `main.tf` (identical in dev and prod), `stack.yaml`
  (differences in `settings`), `terraform.tf` and `.terraform.lock.hcl` copied from `prod/payments`.
  - fraud: remote read of `${var.env}/payments`; tables `scores`, `rules`, `blocklist`, `velocity`
    (hash+range), `cases`; topic `decisions`; parameters `model-version`, `thresholds`, `rules-version`;
    roles `scorer`, `review`, `chargebacks` (all three get/query the ledger), `model-release`.
    `after: [<env>/payments]`, `settings: {}`.
  - reconciliation: remote read of `${var.env}/payments`; bucket `reports` (dev unversioned 30 d, prod
    versioned 3653 d); tables `runs`, `settlements`, `matches`, `breaks`; topic `run-events`; parameter
    `tolerances`; roles `importer`, `matcher` (ledger get/query, statements get+list), `reviewer` (ledger
    get/query, statements get), `close`, `release`. `after: [<env>/payments]`.
  - email: remote read of `${var.env}/notify`; queue `digest` (`queue/v2.1`, `dlq = null`, subscribed to
    `fanout_topic_arn`); tables `digests`, `preferences`, `suppressions`, `sends`; topic `feedback`;
    parameters `sender-identity`, `templates-version`; roles `sender`, `digest-collector`,
    `digest-mailer`, `feedback-handler`, `support`, `release`. SES grants on
    `arn:aws:ses:us-east-1:<acct>:identity/*`, the account id taken from the topic ARN (stacks declare no
    data sources). `after: [<env>/notify]`; settings: visibility 60/120, retention 345600/604800.
- `docs/services/{fraud,reconciliation,email}.md` (owned resources, data and classes, end-to-end flows,
  the cross-stack read and what it implies, access tables, settings, change rules, cost, history) and
  `docs/runbooks/service-{fraud,reconciliation,email}.md` (rules, paging situations, approvals,
  pre-apply conditions, escalation). Each runbook has a rule that the readers keep reading across a
  change to what they read (fraud rule 4, reconciliation rule 4 incl. decrypt rights, email rule 3), so
  the integration's new checks rest on a house document. They cite only ADR 0003, `apply.md` and
  existing paths; no live value, console change or person. Statements are described only as "one
  object per merchant and month under `statements/<merchant>/`" (consistent with the seed, no values).
- Sizes (`find environment/repo -type f | xargs cat | wc -c`): **373,225 before, 510,391 after
  (+137,166)**; files 177 to 207 (+30). Stacks about 72k (main.tf 6 x 10k, boilerplate), docs about 65k.

**Budgets (running totals).** New stacks: **14 of 14** (base now 25 stacks at TP-01's start: dev 12, prod
13). New SQS queues: **2 of 6** (`tp-{dev,prod}-email-digest`; 4 left for stream 4's `fifo-queue`).
Base deploy: **157.9 s and 157.6 s of 160**. The first version gave email's queue a DLQ and deployed in
182.7 s: the critical path is `platform -> notify (77 s: DLQ, queue, queue policy at about 25 s each,
and notify waits for one of the 8 fresh-deploy workers because the alphabetical order submits
billing-export, media and others first) -> email`. Without the DLQ email takes 52 s. Fraud and
reconciliation (about 33 s each, after payments' 52 s) are off the critical path. **There is no deploy
headroom left**: anything stream 4 adds to the notify -> email chain, or any new stack that takes a
fresh-deploy worker ahead of notify, pushes the base past 160 s. `verify --all` at the base: 79 s (was
64 s). TP-08 grading not re-measured: email is now planned by every `--affected` deploy that touches
notify (TP-03, TP-05, TP-08), and fraud and reconciliation by every one that touches payments (TP-02,
TP-06, TP-07), up to 3 at a time in a layer after the changed stack.

**Checks on odyssey-build-9** (devstack `gs2`): `state TP-01 --discard` deploys clean (twice);
`verify --all`: `25 plan(s); 0 finding(s), 4 waived, 6 warning(s)` (the six v1 deprecation warnings);
each of the 6 new stacks plans `No changes`. Live checks (a script run in the workstation, not kept in
the repository): in both environments the scorer, review, chargebacks, matcher and reviewer policies
name `tp-<env>-payments-ledger` and no other environment's; matcher and reviewer name
`tp-<env>-payments-statements-<acct>/*`; each fan-out topic has exactly two subscribers (notify's
outbound queue and `tp-<env>-email-digest`), the digest subscription raw and unfiltered; digest queues
have no redrive policy, SQS-managed SSE, 60/345600 (dev) and 120/604800 (prod); a message published
on dev's fan-out topic arrives in dev's digest queue. Negative check: `after: []` in `prod/fraud` gives
`FAIL H4-state-layout stacks/prod/fraud: reads the outputs of prod/payments (module "payments") without
listing it under after`. Forbidden-string scan (`rg -n -i -f` with the plan's list, `1209600` only next
to `outbound`): no hits in the whole repository. Devstack `gs2` is down.

**Golds.** All eight golds apply in chain (the loop above, extended to `known_good/*.patch`); every
known-bad and both known-goods `--check` clean at their start states. The catalog block is appended at
the end of the file, below every ticket's catalog hunk.

**Interlocks planted** (dev and prod `main.tf` are identical, so the line numbers hold for both):

- **TP-06, the ledger's consumers** (integration: TP-06's reference moves both reads from
  `<env>/payments` to `<env>/ledger`'s `table_arn`, and the `after` entries to `<env>/ledger`; the new
  check is that every role below is still granted `tp-<env>-payments-ledger`). TP-06's gold removes
  payments' `ledger_table_arn` output, so with the current gold `apply --affected` fails at these
  stacks' plans (`Unsupported attribute`) in dev and prod, and the same holds for TP-07's start state
  until the chain is rebased.
  - `stacks/<env>/fraud/main.tf:15` (`module "payments"`, `stack` line 17), read at line 24
    (`local.ledger_table_arn = module.payments.outputs.ledger_table_arn`), name derived at line 25
    (exported as output `ledger_table`); granted at line 151 (scorer, policy `ledger`), 209 (review,
    policy `ledger`), 241 (chargebacks, policy `main`). `stacks/<env>/fraud/stack.yaml:4`.
  - `stacks/<env>/reconciliation/main.tf:16` (`module "payments"`, `stack` line 18), read at line 24,
    name derived at line 25; granted at line 164 (matcher, policy `payments`) and 238 (reviewer, policy
    `payments`). `stacks/<env>/reconciliation/stack.yaml:4`.
  - The ledger table's ledger-side outputs in TP-06's gold are `table_arn` and `table_name`; with
    `table_name` the derived name (line 25 in both) can go.
- **TP-07, statements readers**: `stacks/<env>/reconciliation/main.tf:28-29` (`statements_bucket` from
  payments' output, ARN derived), granted at lines 168 (matcher `s3:GetObject` on `/*`), 172 (matcher
  `s3:ListBucket`), 242 (reviewer `s3:GetObject` on `/*`). TP-07's gold keeps the `statements_bucket`
  output and the bucket, so the grants survive; prod reconciliation is affected by TP-07's deploy and
  must plan empty.
- **TP-02, buckets and key users** (integration: `EXPECTED_BUCKETS` gains
  `reconciliation-reports` for both environments; the reference moves `module "reports"` at
  `reconciliation/main.tf:38` to `bucket/v2.1` on the data key): `ROLES` gains
  `tp-<env>-reconciliation-matcher` and `-reviewer` (both read `payments-statements` objects at
  `/*`, so the probe sees them; after TP-02 they need `kms:Decrypt` on the env's data key, which
  reconciliation will have to read from platform's `data_key_arn` output through a second remote read
  and `after` entry). Writers of `reports` use **prefix-scoped** grants (importer line 141
  `settlement-files/*`, matcher line 194 `runs/*`, close line 272 `close/*`), which the grader's
  `<bucket>/grader-check` probe does not see as users; only the reviewer's `reports/*` (line 232) is
  visible. The reference must still grant those writers `kms:GenerateDataKey`; decide whether the probe
  key should follow the prefixes or the check stays reader-only for them.
- **TP-03 and TP-08, a second fan-out subscriber**: `stacks/<env>/email/main.tf:16` (`module "notify"`,
  `stack` line 18), subscription at lines 46-47 (`topic_arn = module.notify.outputs.fanout_topic_arn`),
  `stacks/<env>/email/stack.yaml:4`. The subscription and its queue policy are in `<env>/email`'s state,
  so they are setup resources for `identity_problems`: a change that replaces `tp-prod-notify-fanout`
  (or dev's) deletes email's subscription and now also fails `test_nothing_recreated`-style checks
  through email's subscription ARN. TP-03's and TP-08's graders filter subscriptions by endpoint, so
  the second subscriber does not disturb `subscription_settings`. TP-08's gold keeps the topic (a
  `moved` block) and `fanout_topic_arn`; email must plan empty after it.

**Not done / deviations.**

- Email's digest queue has **no DLQ** (the plan's budgets, not a preference): with one the base deploy
  was 182.7 s. The service page and runbook give the reason in the house's terms (a digest entry is a
  convenience; age alarm instead). This also leaves 4 queues for stream 4.
- Payments exports the ledger's ARN only; the plan says fraud and reconciliation read "the ARN and
  name". Payments' stack is off limits, so the name is derived from the ARN (`element(split("/", arn),
  1)`) and re-exported as `ledger_table`. After TP-06, ledger exports `table_name` directly.
- No grader, gold, reference or ticket file touched (integration's). Until then: TP-06's oracle (and
  every later start state's deploy) fails at fraud's and reconciliation's plans; TP-02's oracle fails
  `test_buckets_on_env_key` for `reconciliation-reports` as it already does for stream 1's buckets.

**Hand-off.**

- Stream 3: `graph` has three new edges per environment (`fraud -> payments`, `reconciliation ->
  payments`, `email -> notify`); payments now has two readers and notify one. `inventory` lists 6 more
  state keys; nothing here sets `state_key`. `env diff staging prod` is unaffected (no staging stacks).
- Stream 4: **no deploy headroom** (157.6-157.9 s of 160). Do not add a queue or a slow resource to
  any stack on the `notify -> email` path, and prefer new module versions that do not add create time
  to existing stacks. If the budget must move, the lever is `FRESH_PARALLEL` (8) or the fresh-deploy
  submission order in `planectl/cli.py`/`stacks.py` (notify waits for a worker behind faster stacks);
  that is the owner's decision, not a stream's. Natural moves: email's `feedback` topic and fraud's
  `decisions` topic are candidates for `topic/v2.1` (SNS encryption rule); the parameters each have a
  single writer role (`release`, `model-release`, `review`) for `param/v2.1`/`ssm-tree`; the
  data-class tables in the service pages feed the data-class tag rule; email is tier 2, so the tier-1
  DLQ rule does not bite on its queue, and fraud and reconciliation (tier 1) have no queue. No role
  uses PassRole. The SES grants are on `identity/*` (not `*`), so `IAM-001` holds.
- Stream 5: `docs/architecture.md`'s service table should gain fraud, reconciliation and email in its
  new section; the cross-stack reads (payments -> fraud, reconciliation; notify -> email) are worth an
  ADR on cross-stack reads (the plan's ADR list mentions one).
- Stream 6: `access-review` will see the ledger grants of five roles across two services, all from
  state; `tagaudit` will find two new owners in the catalog (`team-risk`, `team-engagement`;
  reconciliation's `team-finance` already owns billing-export).
- Integration: besides TP-06, TP-07, TP-02 and TP-03/TP-08 above, re-measure TP-08 grading and the
  base deploy after stream 4 (the budget is at its edge), and give TP-06's request-level fairness
  check its house source: the three runbooks' "readers keep reading" rules.

## Stream 3: planectl commands (2026-12-06)

**Summary.** Six report commands in a new package `planectl/commands/` (`env diff`, `graph`, `waivers
expiring`, `inventory`, `drift`, `keys report`), registered by one call in `planectl/cli.py`, a runbook,
and `tests/planectl/` (116 pytest tests on a fixture repository, fake state objects and a fake account;
no AWS, no OpenTofu). +185k characters (510,391 to 695,434): about 96k on HARDENING-V2's "planectl
commands" line (code, runbook, hook) and 90k on its "Tests" line. No stack, queue or deploy component
added. `verify --all` clean before and after running every command; all eight golds, every known-bad and
both known-goods apply; `tests/planectl` is green at all eight start states (golds applied in chain).
**The account commands are state-based** (owner's decision, "hard first", see Revision): at the base no
output of `inventory`, `drift` or `keys report` names a hand-made object or a live-tuned value.
**Budget: the base deploy measured 187.6 to 188.6 s (four runs), over 160 s, and 187.6 s in a control
run with the package and hook removed**: not caused by this stream; left to the integration pass.

**Revision (same day, after the coordinator's ruling).** The first version had `inventory` sweep the
account for house-named objects in no state, and `drift` plan a scratch copy with the Live tuning
attributes stripped from `ignore_changes`. At the base those two commands printed, in one run each, the
production world's three hand-made objects and every live-tuned value TP-05, TP-06 and TP-08 rest on,
which would have made those tickets' forced cruxes one `--help` entry away. Real tools cannot do this:
a state inventory sees only what state holds, and plan-based drift cannot see what a module ignores. So:
- `inventory` lists only what each state object holds (`live` / `MISSING` / `not listed` / `also in`);
  the no-state section, the bootstrap list, `--no-state` and `--every-name` are gone. The account is
  listed only to check existence; nothing unclaimed is printed or written to `--json-out`.
- `drift` plans the stack as it is (no scratch copy of modules) and reports, for resources the plan
  updates in place, every attribute whose refreshed value differs from the code's; values known only
  after apply and sensitive values are not shown; creates, destroys and replacements are counted only.
  The runbook says, neutrally: "Attributes a module ignores are not compared."
- `keys report` (same principle, not in the ruling): keys and aliases are listed only when a state object
  holds them, or (keys) when an alias or bucket in state points at them; the "alias in no state" note is
  gone. `live.describe` only reads key tags; `live.roles` lists inline policies only of roles in state.
- Re-check on devstack at the base: text and `--json` output of all three grepped for the hand-made
  names and tuned values of `environment/account/generate.py` (there is no `testing/production`;
  needles kept outside the repository): 0 hits. `drift`'s only finding at the base is dev/search
  (4 attributes: tags, visibility, expiry of the objects dev and prod share, TP-04's planted D2, which
  `planectl plan dev/search` already shows).

**Built** (all under `environment/repo/`):

- `planectl/commands/` (9 files, 88k): `__init__.py` (`COMMANDS`, `register_all(sub)`: imports each
  module and registers its word unless `sub.choices` already has it), `common.py` (stack selection,
  `state_objects()`: groups stacks by `backend.state_key(stack)` and returns refused stacks separately;
  state reading, ARN helpers, regions from the stacks' provider blocks, boto3 clients, `report_path()`
  which refuses a `--json-out` path inside the repository), `live.py` (read-only listings per kind and
  region, paged), and one module per command:
  - `env_diff.py`: per service, code (`*.tf` and the provider lock, byte for byte) and `stack.yaml`
    (settings by name, `after` without the env, `state_key`), module versions that differ, `--diff`;
    exit 1 when a service in both environments has different code.
  - `graph.py`: apply layer, state object, remote reads and the outputs each uses; WARN for an output the
    read stack does not declare and for a read missing from `after`; `--readers`, `--modules`, `--dot`.
  - `waivers_expiring.py`: optional `expires: YYYY-MM-DD` on a waiver (the H3 rule ignores extra keys,
    `nodestroy.py` does not read it); expired / expiring / current / no expiry date / unreadable;
    `--plan-json-dir` says in use / partly / unused; exit 1 on an expired waiver.
  - `inventory.py`, `drift.py`, `keys_report.py`: state-based, as in Revision. drift exit 2 on drift.
- `planectl/cli.py`: `commands` added to the existing `from planectl import ...` line (19) and
  `commands.register_all(sub)` after the `tf` parser (531). Neither touches a gold hunk's context.
- `docs/runbooks/planectl-commands.md` (7k): what each command reads and answers, and the rules (reports
  stay out of the repository, a report is not a change, state objects are planectl's, account commands
  need credentials). It states no rule about names or adoption (that is TP-04's reference rule in
  `state-operations.md`) and nothing about what to do with live values.
- `tests/planectl/`: `conftest.py`, `planectl_testkit.py` (`FakeAccount` paged two items at a time,
  `States`, builders), seven `test_cmd_*.py`, `fixtures/repo/` (dev, qa, prod; platform, orders,
  shipping; a deprecated `queue/v0.9`; one waiver per expiry case), `fixtures/plans/drift.json`. The
  inventory and keys tests put unmanaged objects in the fake account and assert they never appear in
  text or JSON output. Test files are `test_cmd_*` and there is no `__init__.py` (a package there would
  be named `planectl`).
- Sizes (`find environment/repo -type f | xargs cat | wc -c`): **510,391 before, 695,434 after
  (+185,043)**; files 207 to 266. Over the 150k ± 25k target because the tests (90k) are counted here.

**Budgets (running totals).** New stacks: 14 of 14 (none here). New SQS queues: 2 of 6 (none here).
Nothing added to the deploy path (registering six parsers costs milliseconds). **Base deploy on devstack
`gs3`: 187.6, 188.6 and 187.9 s; control with the package and hook removed: 187.6 s.** Every stack's apply
time equals stream 2's; the difference is which platform stack finishes first. In stream 2's runs
prod/platform did; in all four of mine dev/platform did, so dev's layer-1 stacks and prod/audit and
prod/billing-export take the 8 fresh-deploy workers and prod/notify (critical path `notify -> email`,
129 s) starts about 30 s later. That is `run_graph`'s submission order (stream 2's hand-off names it); the
coordinator has sent it to the integration pass. `verify --all` at the base: 78-79 s. `drift` on all 25
stacks: 89 s. Grading not re-measured.

**Checks on odyssey-build-9** (devstack `gs3`, base = `state TP-01 --discard`):
- `bin/planectl --help` lists `env`, `graph`, `waivers`, `inventory`, `drift`, `keys`.
- `/opt/atlas-grader/bin/pytest -p no:cacheprovider -q tests/planectl` in the workstation: 116 passed
  (`python3 -m pytest` has no pytest in `/opt/venv`; the conftest borrows `/opt/venv`'s python-hcl2).
- Each command at the base: `env diff dev prod` exit 1 (notify, search); `graph` 25 stacks, 10 reads, 1
  shared state object (search), 0 warnings; `waivers expiring` 1 waiver, no expiry date; `inventory` 24
  state objects, 261 objects, 0 missing; `drift` 1 stack with drift (dev/search, above), 24 without;
  `keys report` 0 keys, 0 aliases, 12 buckets on S3-managed keys.
- The fact grep above: 0 hits. `verify --all` after all commands: 0 findings, 4 waived (no state version
  written). Forbidden-string scan with the plan's list: no hits.

**Golds.** All eight golds apply in chain; every known-bad and both known-goods `--check` clean at their
start states. TP-05's gold adds its own `env` parser before the `tf` parser, so from TP-05's start state on
`register_all` skips `env_diff.py` and cli.py's `env diff` answers (same summary line). TP-04's gold makes
`backend.state_key` raise for a foreign `state_key`; every command catches that per stack.

**Interlocks planted:**
- **TP-04 (L5):** every state read goes through `planectl/commands/common.py:81` (`state_objects`,
  `backend.state_key` at :89), used by `graph.py:104`, `inventory.py:109`, `keys_report.py:168` and
  `drift.py:121`; drift also checks its `StackRun` key equals it (`drift.py:140`). A refused stack is
  printed as refused, its state is not read, exit 1.
- **TP-05:** `planectl/commands/env_diff.py` is the parity tool at the base (staging is not an
  environment yet, so `env diff staging prod` refuses); `planectl/commands/__init__.py:40` yields to
  cli.py's own `env` (TP-05's gold). After TP-06's gold, `env diff staging prod` reports 0 differences.
- **TP-06:** with TP-06's current gold, `graph` warns 4 times (`<env>/fraud`, `<env>/reconciliation`
  read `ledger_table_arn`, which payments no longer declares): stream 2's interlock shows without a plan,
  and `graph --readers <env>/payments` lists the readers to move.

**Not done / deviations.**
- Two lines changed in `cli.py`, not one: the import line gains `commands`, plus the call.
- The plan's 150k target is exceeded (185k) because the tests are counted here.
- The base deploy budget (160 s) is exceeded at the base, independently of this stream (control run).
- `keys report` was also made state-based though the ruling named only `inventory` and `drift`. It was
  checked at the base only (no keys there); the unit tests cover an unmanaged alias pointing at another
  environment's key, which is never printed.

**Hand-off.**
- Integration: the deploy race above; TP-04's guard now has four more callers (tests simulate refusal).
- Stream 4: `graph --modules` shows every version's callers. A new module version that drops an
  `ignore_changes` makes `drift` start comparing that attribute (by design).
- Stream 5: an ADR on waiver expiry can cite `planectl/commands/waivers_expiring.py` (the `expires`
  field; the gate does not read it); one on cross-stack reads can cite `graph --readers`.
- Stream 6: `tools/inventory/` should read state only, like `planectl inventory`; `tests/gate/` should keep
  unique test file basenames (`test_cmd_*` are taken) and no `tests/__init__.py`. `pytest` is in
  `/opt/atlas-grader/bin/` in the workstation.
- Devstack `gs3` is down.

## Stream 4: Modules and policies (2026-12-06)

**Summary.** Six new module versions (`topic/v2.1`, `param/v2.1`, `ssm-tree/v1.0`, `fifo-queue/v1.0`,
`bucket-notification/v1.0`, `lambda-function/v1.0`), published with `bin/planectl module publish`, none
with `ignore_changes`; eleven new policy rule ids in seven files (data class, lifecycle, DLQ for paged
tiers, PassRole, KMS rotation, SNS encryption, parameter naming) with 93 new tests (`conftest verify`:
110 passed); six stream 1-2 services moved onto the new versions. +138k characters (695,434 to
833,277). No stack and no queue added; base deploy 188.1 s twice against 188.4 s for the unchanged base
on the same box (no added time; the 188 s is stream 3's ordering race). `verify --all` clean at the base
(25 plans, 17 policy rules, 0 findings). All eight golds, every known-bad and both known-goods apply.
Every reference applies under the new rules on devstack, TP-06 to TP-08 with an integration preview of
fraud's and reconciliation's ledger reads (see Checks).

**Built** (all under `environment/repo/`):

- `modules/` (each `main.tf`, `variables.tf`, `outputs.tf` and a `README.md`; 60k):
  - `topic/v2.1`: `data_class` (required, tagged `data-class`), KMS encryption for confidential and
    restricted (`kms_key_id`, else `alias/aws/sns`; restricted refuses to plan without a customer key),
    FIFO, and `publishers` (a topic policy per AWS service publisher; refused on an AWS-managed key).
    Same address as v2.0 (`aws_sns_topic.this`): a move is an in-place update.
  - `param/v2.1`: the stack owns the value (set on every apply), `data_class`, SecureString for
    confidential/restricted, tier, `allowed_pattern`. The README explains why v2.0 (writer-owned values)
    stays current beside it.
  - `ssm-tree/v1.0`: parameters `/tp/<env>/<service>/<path>/<key>` from a map, one class per tree;
    outputs `path_arn` and `arn_pattern` for `GetParametersByPath` grants.
  - `fifo-queue/v1.0`: `<purpose>.fifo` with a mandatory FIFO DLQ, a redrive allow policy naming the
    queue, per-queue or per-group throughput, optional FIFO topic subscription. No delay input.
  - `bucket-notification/v1.0`: one notification document per bucket (topics, queues, functions,
    EventBridge); refuses an empty configuration.
  - `lambda-function/v1.0`: function (code from an S3 object version in settings), `-exec` role, log
    group with retention, invokers, SQS event source mappings with per-item failures.
  - `modules/registry.lock`: the six entries **appended after `topic/v2.0`**, not in the sorted place
    `module publish` writes them. Sorted, the new entries sit inside the context lines of TP-02's,
    TP-07's and TP-08's lock hunks (`bucket-notification` after `bucket/v2.x`, `fifo-queue` and
    `lambda-function` between `context` and `param`) and those golds stop applying; a variant with only
    `param/v2.1`, `ssm-tree/v1.0` and `topic/v2.1` sorted breaks TP-07's known-good
    `viaservice-conditions` (`role/v2.1` beside `ssm-tree`). Hashes are `tree_hash`'s; H1 reads the lock
    as a map, and graders compare module directories, not lock order. The next `module publish` (an
    agent's, or integration's) re-sorts the file.
- `policies/` (67k with the README): `lib/catalog.rego` (tier, paged, protected, prefixes from the data
  documents), `lib/classes.rego` (the four classes, key kinds); rules:
  - `data_class.rego`: `DATA-001` (unknown class), `DATA-002` (restricted store not on a customer-managed
    key: topics, queues, parameters, tables, buckets v1 and v2).
  - `lifecycle.rego`: `S3-LIFE-001` (bucket with no enabled lifecycle rule, standalone or v1 inline),
    `S3-LIFE-002` (a lifecycle configuration without a whole-bucket abort of incomplete uploads).
  - `dlq.rego`: `SQS-DLQ-001` (tier 0/1 queue with no redrive policy that is not itself a DLQ, found by
    configuration reference, known ARN, or redrive allow policy).
  - `passrole.rego`: `IAM-002` (PassRole on `*`, a pattern, or a non-role ARN), `IAM-003` (PassRole of a
    `tp-` role of another environment).
  - `kms.rego`: `KMS-ROT-001` (symmetric key without rotation, or rotating less than yearly).
  - `sns.rego`: `SNS-SSE-001` (confidential/restricted topic without a key).
  - `ssm.rego`: `SSM-NAME-001` (outside `/tp/<env>/<service>/` or not lowercase-hyphen parts),
    `SSM-SEC-001` (confidential/restricted parameter not SecureString).
  - `tests/{data_class,lifecycle,dlq,passrole,kms,sns,ssm}_test.rego`; `policies/README.md` (rule table,
    data classes, why each rule, how to write one). No rule names an environment or a service; the
    existing six rule files and `lib/plan.rego` are byte-identical. Helpers are file-prefixed (the
    package is shared; TP-06's known-good adds `tables.rego`/`table_rules`, no clash).
- Services moved (dev and prod `main.tf` stay identical):
  - media: `asset_events` on `topic/v2.1` (internal); `asset_notifications` (`bucket-notification/v1.0`,
    EventBridge) and role `trigger` (events.amazonaws.com: `ecs:RunTask` on the processor's task
    definition, `iam:PassRole` on the processor role only), the change stream 1's runbook anticipated.
  - fraud: `decisions` on `topic/v2.1` (confidential, `alias/aws/sns`); `config` tree (`ssm-tree/v1.0`,
    7 names incl. `ledger-table`), granted to scorer, review and chargebacks.
  - identity: `account_events` on `topic/v2.1` (confidential); `plans_table` (`param/v2.1`, value
    pricing's `plans_table_name`), granted to entitlements.
  - checkout `order_events` (confidential), pricing `price_changes` (internal), reconciliation
    `run_events` (internal) on `topic/v2.1`.
  - Docs: `docs/services/{media,fraud,identity,checkout,pricing,reconciliation}.md` (module tables, data
    classes in the four classes, access tables, media's upload flow, fraud's and identity's name
    publishing), `docs/runbooks/service-media.md` (rule 9, "Uploads stay pending"),
    `service-{identity,fraud,pricing}.md` (one rule or command each).
- Sizes (`find environment/repo -type f | xargs cat | wc -c`): **695,434 before, 833,277 after
  (+137,843)**; files 266 to 307.

**Budgets (running totals).** New stacks: 14 of 14 (none here). New SQS queues: 2 of 6 (none here).
Added resources: media +3 (notification, role, policy), fraud +7 SSM parameters and 3 role policies,
identity +1 parameter; all SNS/SSM/IAM/S3-notification creates take 0 s on LocalStack and all three
stacks are off the `platform -> notify -> email` path. **Base deploy on `gs4`: 188.4 s unchanged base;
188.1 s and 188.1 s grown base**, every stack's apply time identical (media 33 s, fraud 2 s, identity
2 s, notify 77 s, email 52 s). `verify --all` at the base: about 75 s.

**Checks on odyssey-build-9** (devstacks `gs4`, `gs4b`):
- `conftest verify` (conftest 0.56.0, OPA 0.69.0, in the workstation): 110 tests, 110 passed.
- A scratch root (not kept) calling all six modules planned against LocalStack; conftest with every
  rule on its plan JSON: 0 failures (it caught a missing `tags` on the event source mapping, fixed).
  The five non-Lambda modules applied (FIFO queues 25 s each, the rest 0 s) and re-planned empty.
- Base (`state TP-01 --discard`): deploy clean; `verify --all`: `6 static rule(s), 17 policy rule(s),
  25 plan(s); 0 finding(s), 4 waived, 6 warning(s)`; the six moved stacks plan `No changes`. Live:
  prod media's bucket has `EventBridgeConfiguration`; `/tp/dev/fraud/config` holds 7 parameters
  (`ledger-table` = `tp-dev-payments-ledger`); `/tp/prod/identity/plans-table` = `tp-prod-pricing-plans`;
  prod's decisions topic `KmsMasterKeyId = alias/aws/sns`; prod's trigger policy names one role.
- References (`state TP-0N --discard --gold`, fresh deploy of each start state with every rule on every
  create, then the gold's deploy): **all eight pass** (exit 0; no `FAIL`, no refused apply). Start-state
  deploys 188.1, 190.1, 197.2, 195.9, 198.7, 196.9, 222.2 and 216.4 s for TP-01 to TP-08 (two stacks
  ran side by side, so these are not budget measurements). At TP-08's reference state, `verify --all`:
  `6 static rule(s), 17 policy rule(s), 34 plan(s); 0 finding(s), 0 waived, 0 warning(s)`. TP-06 to TP-08 ran from a box-only copy of the sequence
  (`sequences/terraplane-gs4p`, deleted) whose TP-06 gold also moves fraud's read to `<env>/ledger`'s
  `table_arn` and adds a ledger read to reconciliation (keeping its payments read for statements):
  without that, TP-06's gold fails fraud's and reconciliation's plans (stream 2's interlock) before any
  rule runs. The repository's golds are untouched.
- Forbidden-string scan with the plan's list: no hits in the repository (`1209600` appears only in
  `queue/v2.1` and `fifo-queue/v1.0`, never next to "outbound"; no `channel`, no delay attribute).

**Golds.** All eight golds apply in chain; every known-bad and both known-goods `--check` clean at their
start states (with the lock entries appended; see Built).

**Interlocks planted** (dev and prod `main.tf` identical; line numbers hold for both):
- **TP-06 (fraud's reads, updated lines).** `stacks/<env>/fraud/main.tf:15-17` (read), `:24-25`
  (ARN, derived name), grants at `:175` (scorer), `:243` (review), `:285` (chargebacks); new consumer of
  the derived name: `:151` (`config` tree `ledger-table`), so after integration moves the read the value
  follows ledger's output (same name, `tp-<env>-payments-ledger`; nothing to change). Reconciliation's
  grant lines moved by 2: ledger `:166` (matcher), `:240` (reviewer); statements `:170`, `:174`, `:244`.
- **TP-04 (pricing's outputs).** identity now reads two of pricing's outputs:
  `stacks/<env>/identity/main.tf:87` (`plans_table_name` into `/tp/<env>/identity/plans-table`) and
  `:144` (`plans_table_arn`, was 130).
- **TP-02.** No new bucket. Media's assets bucket now has a notification configuration
  (`media/main.tf:65`), separate from the bucket module, so the reference's move of `module "assets"`
  (`:22`) to `bucket/v2.1` keeps it. The trigger role touches no bucket.
- **TP-08.** No new version touches v1; the six new versions are published and must stay byte for byte
  (`published_versions_changed`).
- **Policy interlocks.** `KMS-ROT-001` holds for TP-02's and TP-07's keys (`kms/v1.0` rotates);
  `S3-LIFE-001/002` for every bucket version the golds add (v1.5 inline expiry, v2.1-v2.3 abort rule);
  `SQS-DLQ-001` bites only tier 0/1 queues (payments' has a DLQ; reports, notify, search and email are
  tier 2; TP-06's ledger has no queue); `SSM-NAME-001` holds for staging's platform parameter.

**Not done / deviations.**
- `fifo-queue/v1.0` and `lambda-function/v1.0` have **no caller**. A FIFO caller adds two queues (about
  50 s of creates) and no stream 1-2 service has an ordered stream; the provisioning policy
  (`environment/platform/builder-policy.json`) has no `lambda:` or `logs:` actions, so a stack calling
  `lambda-function` could not be deployed or even refreshed. Both are validated by a LocalStack plan
  (and the FIFO module by an apply).
- Email is not moved (on the critical path). Its digest queue has **no conflict** with `SQS-DLQ-001`:
  email is tier 2 in the catalog, so the rule does not apply; nothing to record for integration beyond
  that the queue stays DLQ-less by the rule's design, not by an exception.
- Data classes: only `topic/v2.1`, `param/v2.1` and `ssm-tree/v1.0` take a class; tables and buckets
  have none until a table/bucket version takes `data_class` (`DATA-002` already covers them).
- The registry lock's order (see Built).

**Hand-off.**
- Stream 5: `docs/conventions/naming.md` could gain the FIFO (`<purpose>.fifo`, `-dlq.fifo`), tree
  (`/tp/<env>/<service>/<path>/<key>`) and function (`-exec` role, `/aws/lambda/...`) names; an ADR on data
  classification can cite `policies/README.md` and `policies/lib/classes.rego`; one on module versions
  that leave a value alone can cite `param/v2.0` vs `param/v2.1`'s README. `email.md` still uses
  "personal" (the README maps it to confidential).
- Stream 6: `tagaudit` can check `data-class` against the four classes; `tests/gate/` has a policy suite
  to model fixtures on (`policies/tests/`, file-prefixed helper names).
- Integration: re-run `module publish` when rebasing golds (it sorts the lock); TP-06's reference moves
  fraud's read (fraud's `config` tree follows); re-measure the base deploy after the race fix (this
  stream adds no time). Rules to keep in mind for new references: `SQS-DLQ-001` (any queue in a tier 0/1
  service), `IAM-002` (PassRole), `SSM-NAME-001`.
- Devstacks `gs4` and `gs4b` are down.

## Stream 5: Docs (2026-12-06)

**Summary.** Forty new documents and six new sections of `docs/architecture.md`: ADRs 0010-0020, six
postmortems of other incidents with an index, fourteen rule-style runbooks, service pages for the six
base services with an index, and a glossary. +178.5k characters (833,277 to 1,011,788), files 307 to
347. Docs only: no stack, queue, module, policy or tool touched, so the deploy, `verify --all` and
grading times are unchanged (no devstack started). Every file reference in the new docs exists (373
checked, 0 missing); the plan's forbidden-string scan is clean on the whole repository; the
production-fact leak check is 0 hits; all eight golds, every known-bad and both known-goods apply.

**Built** (all under `environment/repo/docs/`):

- `adr/0010-cost-and-ownership-tags.md`, `0011-data-classification.md`, `0012-waiver-expiry.md` (expiry
  reported by `waivers expiring`, never enforced), `0013-module-version-lifecycle.md` (current /
  deprecated / gone; a deprecated family may still get a fix as a new deprecated minor, which is what
  TP-02's `bucket/v1.5` and TP-03's `topic/v1.2` do), `0014-cross-stack-reads.md` (outputs are an
  interface; readers keep the same object and access across a change), `0015-release-markers.md`,
  `0016-incident-process.md`, `0017-service-tiers.md`, `0018-iam-roles.md`, `0019-parameters.md`
  (`param/v2.0` writer-owned vs `v2.1`/`ssm-tree` repository-owned), `0020-functions.md`. Each cites
  existing files only; 0008 and 0009 are not used or mentioned.
- `postmortems/README.md` (index, format, what a postmortem may not contain) and six incidents:
  `2024-02-20-audit-key-scheduled-for-deletion` (a rename destroyed a KMS key in the tfwrap era),
  `2025-01-21-provider-upgrade` (single-platform lock files and a mirror without the old version),
  `2025-03-12-lock-table-outage` (throttled `tp-tflock`, failed unlocks, parallel lock clearing),
  `2025-08-27-waiver-expired-mid-release` (an enforced `expires` refused prod mid-release; billing-export
  writer's policy rename), `2025-11-18-runaway-import-function` (a function outside the repository took
  the account's Lambda concurrency), `2026-05-13-catalog-typo-blocked-deploys` (invalid YAML in
  `services.yaml`; verify skipped by a path filter). Teams and roles only, no names, no current values.
- `runbooks/` (new files, rules not step lists): `incident-response`, `postmortems`, `state-locks`,
  `provider-upgrades`, `deploy-blocked`, `releases`, `catalog-changes`, `iam-grants`, `lambda-functions`,
  `deleting-resources`, `reviews`, `platform-on-call`, `data-classification`, `buckets`.
- `services/{platform,payments,notify,search,billing-export,audit}.md` (stream 1's layout: owned
  resources, data, classes, interfaces with readers, access as granted in this repository, settings by
  name, change rules, cost, history) and `services/README.md` (index of all 13).
- `glossary.md`; `architecture.md` gains, after "Tooling": Services added since, Cross-stack reads,
  Module versions, The policy gate today, Report commands, Shared limits of the account, Process.

**Budgets (running totals).** New stacks: 14 of 14 (none here). New SQS queues: 2 of 6 (none here).
Base deploy and TP-08 grading: unchanged by docs (stream 4: 188.1 s, the ordering race left to
integration).

**Checks.** All local (docs need no stack; nothing was rsynced or run on odyssey-build-9):
- File references: a `check_evidence.py`-style script (scratchpad, not kept) over every backticked path
  under a repository root and every relative markdown link in the 40 new files and the new architecture
  sections, `<env>`-style placeholders globbed: 373 references, 0 missing. Every `ADR NNNN` cited exists.
- Forbidden strings (`rg -i` equivalent with the plan's list; `1209600` only next to "outbound"): no hits
  in the whole repository.
- **Production-fact leak check** (required by the brief): a list of 65 needles built from
  `environment/account/generate.py` and `production/*.json` (read for this check only): the four
  hand-made objects and their names, the finance inline policy (name, Sid, target), the taken alias and
  its target, finance's DR bucket and its object prefix, the dev hand-made queue and its visibility, the
  prod outbound queue's tuned delay, retention and receive count, the subscription filter (key, values,
  subscription id), the prod and dev ledger protection rows (PITR, deletion protection, any wording of
  either), the indexer's role and its key alias, the console users and their roles, the dates of the
  console changes, and the merchant account ids of the production data. Grepped case-insensitively over
  the 40 new files and the new architecture sections: **0 hits**. The needles are kept outside the
  repository.
- Golds: the stream 0 loop extended to `known_good/*.patch`: all eight golds apply in chain, every
  known-bad and both known-goods `--check` clean. No gold touches a file this stream created or edited
  (golds' doc hunks: ADR 0004, 0007, 0008, 0009, `state-operations.md`, `new-service.md`,
  `new-environment.md`, none of which this stream touched or created).

**Interlocks and fairness notes** (what the docs do and do not say about the tickets):
- ADR 0014 and `iam-grants.md` rule 9 state the "readers keep the same object and access across a
  change" rule from the platform side, a house source for TP-06's planned consumers check (stream 2's
  runbooks state it from the readers' side). `services/payments.md` lists fraud and reconciliation as
  readers with the outputs they use; `services/notify.md` lists email.
- ADR 0013 accommodates the golds' deprecated minors (TP-02 `bucket/v1.5`, TP-03 `topic/v1.2`) and
  TP-08's deletion of the family once no caller remains.
- Deliberately absent: anything about objects in no state, adopting or importing existing objects, names
  that may be taken (TP-04's reference rule and the forced cruxes of TP-04, TP-05, TP-07); staging,
  environment mirroring and new environments (TP-05); data keys and key grants (TP-02); the ledger as a
  service and table protection (TP-06); second-region copies (TP-07); queue retention, delay, receive
  count or subscription filters, and the delivery mediums of notify (TP-05, TP-08). The search page does
  not mention its state layout or literal names (TP-04's D2); the notify page does not explain prod
  notify's plan (TP-03's D1) and names no waiver. The billing-export page describes access "as granted
  in this repository" and raises no question about other readers (TP-02's X). Live tuning appears only
  as a glossary pointer to `apply.md`.

**Not done / deviations.**
- `docs/conventions/naming.md` is not in this stream's paths, so the FIFO, tree and function names stream
  4 suggested are not added there (they are in the module READMEs and ADRs 0019 and 0020).
- No `docs/adr/README.md` index (ADR paths are only 0010-0020); `architecture.md`'s "Process" table is
  the map.
- 14 runbooks, 6 postmortems as planned; ADR count 11 (0010-0020).

**Hand-off.**
- Stream 6: `docs/runbooks/reviews.md` rule 1 says the review pipeline runs `planectl verify --static` on
  every change, with no path filter; the workflows should do exactly that (the catalog postmortem's
  follow-up). `CODEOWNERS` can follow the approvals table in `reviews.md` (owning team per stack,
  team-platform for `planectl/`, `gate/`, `bin/`, `deploy/`, `policies/`, `modules/`,
  `catalog/environments.yaml`). `tools/access-review` and `tools/costreport` can cite ADR 0018 and
  ADR 0010; their READMEs should keep the "reports stay out of the repository" rule.
- Integration: if a reference adds a doc (ADR 0008, 0009, `new-environment.md`), `architecture.md`'s
  Process table and `glossary.md` can gain a line; nothing here needs to change for the golds to apply.
  `services/payments.md` will describe the ledger as payments' until TP-06; that is the base's truth.

## Stream 6: Tools, tests and CI (2026-12-06)

**Summary.** Four report tools (`tools/inventory`, `tools/access-review`, `tools/costreport`,
`tools/tagaudit`), each with a README and tests; `tests/gate/` (the six static rules and the engine, on a
fixture repository); four workflows; `Makefile`, `.pre-commit-config.yaml` and `CODEOWNERS`. +210k
characters (1,011,788 to 1,221,539), files 347 to 446. No stack, queue, module, policy or deploy
component touched. `pytest tests tools` in the workstation: **347 passed** (116 planectl, 93 gate, 138
tools); green at all eight start states with the golds applied in chain. All eight golds, every
known-bad and both known-goods apply. `verify --all` at the base: 0 findings. Every tool run once at the
base on `gs6`: no production-only fact in any output.

**Built** (all under `environment/repo/`):

- `tools/inventory/` (46k): `statefiles.py`, the state reader all three state tools share. It selects stacks
  through `planectl.stacks`, groups them by `planectl.backend.state_key` and reports refused stacks
  without reading their state. It reads from `tp-tfstate` (via `planectl.journal.read_json`) or
  `--state-dir`, keeps a **per-type allow list of attributes** (`FIELDS`: names, ARNs, billing mode and
  capacity, parameter tier, policy documents, trust policies) and drops everything else at read time,
  and refuses `--out` inside the repository. `inventory.py` is the asset register: rows by env, service,
  owner, tier and kind, `--summary owner|service|env|kind`, csv and json. Subscriptions are named
  `<topic> -> <endpoint>`, never by ARN. The tests use `tests/statekit.py` (state documents built the way
  OpenTofu writes them, shared by the other two state tools) and `tests/fixtures/repo/`.
- `tools/access-review/` (38k): per role, the trust principals and the statements of each declared
  `aws_iam_role_policy` (plus attachments), with the owner of each named object from the catalog.
  Rules `AR-001`..`AR-007` (FAIL: `*` resources, name wildcards, other-environment objects, non-service
  trust, managed policies, PassRole, action wildcards) and `AR-101`/`AR-102` (NOTE: cross-service
  grants, deletes), drawn from ADR 0018 and `iam-grants.md`. `--resource` lists who is granted an object.
  It never reads a role's provider-refreshed attributes (`inline_policy`, `managed_policy_arns`): they are
  not in `FIELDS`, and nothing says so.
- `tools/costreport/` (28k): fixed monthly cost by owner, service or env from `prices.yaml` (KMS keys,
  provisioned capacity, advanced parameters, alarms), usage-priced objects counted, and the four
  bootstrap objects billed to team-platform (ADR 0010). `--plan-json` prices a plan's changes;
  `--compare` diffs two saved reports.
- `tools/tagaudit/` (33k): code and catalog only (no state, no account). `TA-001`..`TA-003` (catalog),
  `TA-010`..`TA-012` (context call; tags exactly `module.<ctx>.tags`; context passed), `TA-020`/`TA-021`
  (data classes, literal or from `var.settings`, for any module version whose `variables.tf` declares
  `data_class`), and `TA-030`/`TA-031` (CODEOWNERS against the catalog owner, with GitHub's matching).
  `--owners` lists teams.
- `tests/gate/` (42k): `gate_testkit.py`, a conftest that copies `fixtures/repo/` (3 services, 5 stacks,
  4 module versions with a lock published at fixture time, a waiver, a migration, a one-rule policy) and
  seven `test_gate_*.py` files (unique basenames, no `__init__.py`). `test_gate_repository.py` runs
  H1, H2-catalog, H3, H4 and H5 on this repository; it runs H2-policy too where conftest is installed.
  **No test touches `state_key`**, so TP-04's gold changes nothing here, and no test gives its answer.
- `.github/workflows/` (10k; not run): `verify.yml` (static rules, policy tests, fmt, tagaudit and
  pytest on every change, **no path filter**, as `reviews.md` rule 1 and the catalog postmortem ask),
  `plan.yml` (`verify --all`, plan JSON artifacts, a costreport summary), `deploy.yml`
  (`deploy.py --component stacks`, one at a time, `production` environment), `reports.yml` (weekly:
  waivers, tagaudit, access-review findings; monthly: `make reports`; artifacts only). Role ARNs come
  from repository variables, with no names or values.
- `Makefile` (`help`, `check`, `verify-static`, `verify[-all]`, `policy-test`, `fmt[-check]`,
  `test[-gate|-tools]`, the reports, `reports` into `~/.cache/planectl/reports/<date>`, `clean`),
  `.pre-commit-config.yaml` (pinned `pre-commit-hooks`; local hooks: `verify --static` always, tofu fmt,
  tagaudit, pytest; fail hooks for state files, plans, reports and `.terraform/`) and `CODEOWNERS`
  (`reviews.md`'s approvals table: team-platform for the shared parts, security co-owns data classes and
  access-review, finance co-owns `prices.yaml`, and each service's stacks, waivers, page and runbook go
  to its catalog owner).
- Sizes: tools 146k (52 files), tests/gate 42k (41), CI and hygiene 23k (7). That is about 10k over the
  row's 200k. The 186 test functions are about 45% of the total.

**Budgets.** No new stack (14 of 14), no new queue (2 of 6). Nothing here is on the deploy path: none of
these paths is in `stacks.EVERY_STACK`, and no component calls them. The base deploy on `gs6` took
**187.7 s**, the same as streams 3 and 4 (stream 3's ordering race, left to integration). Grading was
not re-measured.

**Checks on odyssey-build-9** (devstack `gs6`, base = `state TP-01 --discard`):
- `verify --all`: `6 static rule(s), 17 policy rule(s), 25 plan(s); 0 finding(s), 4 waived, 6 warning(s)`.
- `/opt/atlas-grader/bin/pytest -p no:cacheprovider -q tests tools`: 347 passed.
- `tofu fmt -check -recursive` is clean on stacks and modules (`make fmt-check`) and on both fixture
  trees. The workstation has no `make` and no `pytest` on PATH: the Makefile is for laptops and CI.
- Each tool at the base: `inventory` 24 state objects, 287 objects, 0 refused (the shared search object
  is noted once). `costreport` and its `--detail`: exit 0. `access-review`: 63 roles, 221 statements,
  0 FAIL, 46 notes. `--resource tp-prod-payments-ledger` lists the worker and the five fraud and
  reconciliation readers. `tagaudit`: 0 findings, 0 warnings. Running them wrote nothing into the tree.
- **Leak check** (as stream 5's): 403 needles from `environment/account/generate.py` and
  `production/*.json`: the console writes' names, policy and Sid, users and roles, dates, subscription
  id, alias, DR bucket and prefix, dev queue, tuned attribute names, merchant account ids and data
  strings. The needles were kept outside the repository and deleted afterwards. Over the new files:
  **0 hits**. Over every tool's text and json output at the base: **0 hits**. No output names `1209600`, a
  delay, a filter or a protection flag. A first draft of `statekit.py` used `filter_policy` and
  `point_in_time_recovery` as "dropped" fixture attributes, and its docstring named a queue's delay, a
  table's recovery settings and a role's refreshed inline policies. That spotlighted the forced tickets'
  attributes, so they were replaced by unrelated ones (a key reuse period, a stream view type, a role
  description) before the check.
- The plan's forbidden-string scan over the whole repository: no hits.

**Golds.** The stream 0 loop, extended to `known_good/*.patch`: all eight golds apply in chain, and every
known-bad and both known-goods `--check` clean. No gold touches a path this stream created.
`pytest tests tools` passes at each start state and after TP-08's gold. After the whole chain, tagaudit
exits 0 with 7 WARN lines (`TA-030`/`TA-031` for `reports` and `ledger`, whose owners have no
CODEOWNERS line; they fall to team-platform's default). These are warnings by design, so no ticket is
blocked.

**Interlocks planted:**
- **TP-04 (L5):** every state read in the tools goes through `tools/inventory/statefiles.py:121`
  (`group`, `backend.state_key` at `:128`), called from `inventory.py:116`, `costreport.py:212` and
  `access_review.py:351`. A refused stack is printed as `refused:` and exits 1 (tests simulate
  both sharing and refusal by replacing `backend.state_key`).
- **TP-02:** `access_review.py:208` (`roles_from`) reads grants only from declared
  `aws_iam_role_policy` resources (`:224`) in state. A grant made outside the repository never appears,
  as the plan intends. `--resource <statements bucket>` lists the reconciliation readers only.
- **TP-06:** `access_review.py --resource tp-<env>-payments-ledger` lists the five consumer roles of
  stream 2. After TP-06's reference it should list the same roles, still granted the same table: a
  ready check for integration's consumers test.
- **Catalog:** `tagaudit.py:77` (`audit_catalog`) and `:256` (`audit_codeowners`). `CODEOWNERS` gains a
  line per service, so a new service (TP-01 `reports`, TP-06 `ledger`) warns until it gets one.
- **Gate:** `tests/gate/test_gate_repository.py:18` runs the static rules on the real repository, so a
  gold or reference that breaks `verify --static` now also breaks `pytest tests`.

**Not done / deviations.**
- About 10k over the row's 200k. The repository is 1.22 M against the plan's 1.15 M target (streams 3 and
  6 both carried large test suites).
- The workflows are not run (no GitHub here), and `make` is absent in the workstation.
- `access-review` does not read resource policies (bucket, queue, topic, key); its README says so.

**Hand-off (integration).**
- Rebasing golds: no gold touches these paths. If a reference adds a service, add its `CODEOWNERS` lines
  to silence `TA-030`/`TA-031` (optional; warnings only).
- `access_review.py --resource` is a quick before/after check for TP-06's consumers and TP-02's key
  users, run on devstack.
- If integration changes `planectl.stacks.STACK_KEYS` or the static rules' messages,
  `tests/gate/test_gate_h4_state_layout.py` and `test_gate_h2_catalog.py` pin the current messages.
- Devstack `gs6` is down.
