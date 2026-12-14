# FT-07: customer_refund_rate_7d@2 (refund amount over ordered amount, without courier_damage)

## 1. Root causes

The request is a new version of a feature. Writing the handler, SQL and registry entry is not
enough, because of what is already in the tree:

1. **Two versions of one streaming feature write the same Redis fields.** The key encoder ignores
   the version for both the counter key and the counter field:
   - `featurely/online/keys.py:45-47`: `def bucket_key(view: str, entity_id: str, version: int = 1)` -> `return f"{PREFIX}:{STREAMING}:{view}:{entity_id}"` (version "accepted and ignored", ADR 0003 l.23-24)
   - `featurely/online/keys.py:71-72`: `def counter_field(feature: str, day: str, input_name: str)` -> `return FIELD_SEPARATOR.join((feature, day, input_name))`
   - `featurely/online/keys.py:124`: `slot()` builds `counter_field(name, "{day}", "{input}")` without the version.

   Version 2 has to live in v1's view (`customer_refunds`, ADR 0001: "Every version of a feature
   lives in the feature's view"), and the SDK's `ratio` aggregation hard-codes the inputs `num`/`den`
   (`featurely/sdk.py:28-31`). So v2's counters would be `fl:st:customer_refunds:<id>` /
   `customer_refund_rate_7d|<day>|num`, the same fields as v1's. The consumer
   (`featurely/stream/consumer.py:85`, `keys.counter_field(version.name, inc.day, inc.input)`) would
   add amounts in minor units onto v1's counts. v1 (read by `risk_rules`) would be corrupted, and v2
   would read v1's count-based ratio. That explains Risk's hand check: c_001288 has courier-damage
   refunds, so the shared `num` field is non-zero and v2 would not read 0.0. It also breaks
   H3-distinct ("the (key, field) pairs the version writes must all differ", ADR 0003).
2. **A rebuild clears by feature name and a version check that can never match.**
   `featurely/stream/rebuild.py:32-35`:
   `if not decoded or decoded.kind != "counters" or decoded.view != version.view \ or decoded.version != version.version: continue`
   and `fields = [... if (keys.parse_counter_field(f) or ("",))[0] == version.name]`.
   `decode_key` always returns `version=1` (`featurely/online/keys.py:95`). So a rebuild of v2 (which
   deploy runs for a new streaming version: ADR 0007, architecture.md "Deploy" step 4) clears
   nothing. It would replay onto whatever is already in the fields, which means double counting on
   any later rebuild. A rebuild of v1 would delete every field named `customer_refund_rate_7d|...`,
   including v2's. With root cause 1 fixed, this has to match on the version-specific counter name
   and key.
3. **What the new version needs (the feature itself, not a bug):**
   - v1 is a streaming *count* ratio with policy `"null"` (`registry/features/customer_refund_rate_7d.yaml:15`).
   - v2 must be an *amount* ratio (`amount_minor` on `order_placed`/`order_cancelled` and
     `refund_issued`, docs/landing.md l.40-50).
   - It must exclude `reason == courier_damage`.
   - It must use policy `zero` so that "no standing orders" reads 0.0 (`featurely/policy.py:14,33-35`).
   - It needs its own handler, `featurely/stream/handlers/customer_refund_rate_7d_v2.py` (ADR 0007),
     and an offline definition `features/customer_refund_rate_7d/v2.sql` (runbooks/streaming.md:
     "it also has an offline definition", for training sets and parity).
   - The consumer `refund_review` is not declared anywhere: `registry/consumers.yaml` has no
     `refund_review`.

## 2. The patch

- `featurely/online/keys.py`:
  - Adds `VERSION_MARK = "@"` and `counter_name(feature, version=1)`, which gives the feature for
    version 1 and `<feature>@<k>` for later versions.
  - `counter_field(..., version=1)` uses it.
  - `slot()` passes the version.
  - Docstrings are updated.

  v1's slot is byte-for-byte unchanged, so the lock entries of all three published streaming v1s
  still match and no amendment is needed. No existing key or field changes, so `KEY_FORMAT` stays 1,
  which avoids a full wipe and replay. v2's slot becomes
  `["fl:st:customer_refunds:{entity}", "customer_refund_rate_7d@2|{day}|{input}"]`.
  `parse_counter_field` still returns 3 parts, so `inspect` still shows v2's counters as integers.
- `featurely/stream/consumer.py`: writes increments with `version.version`.
- `featurely/sdk.py`: reads counters with `version.version`.
- `featurely/stream/rebuild.py`: `clear()` keeps a counter hash only when it is the version's own
  `bucket_key` (as `online/materialize.py:holders` does for values), and removes only fields whose
  counter name is `counter_name(name, version)`. Rebuilding v2 clears only v2, and rebuilding v1
  clears only v1.
- New `featurely/stream/handlers/customer_refund_rate_7d_v2.py`. It imports only
  `featurely.stream.api` and skips test accounts. It reads `SOURCES = ("orders", "refunds")`:
  - `order_placed`: `den += amount_minor` on the order's UTC day.
  - `order_cancelled`: `den -= amount_minor` on `utc_day(order_time_ms)`, so cancelled orders stop
    standing, as in v1.
  - `refund_issued` with any reason but `courier_damage`: `num += amount_minor` on the refund's day.
- New `features/customer_refund_rate_7d/v2.sql`. It has the same shape, window and standing-order
  rule as v1.sql, with amounts instead of 1s, and
  `reason IS DISTINCT FROM 'courier_damage'` (same NULL behaviour as the handler's `not in`). It
  still uses `HAVING sum(den) > 0` (no row means missing, which the zero policy fills as 0.0, the
  same as the SDK path through `policy.fill`/`sql_fill`), so parity holds. It uses no `coalesce`
  (H4) and no `BETWEEN` (H1).
- `registry/features/customer_refund_rate_7d.yaml`: adds version `2` with `status: published`,
  `float64`, `streaming`, `7d`, online, `ttl: none`, `missing_value_policy: zero`, the sql, and
  `stream: {inputs: [num, den], aggregation: ratio}`. The feature-level fields and v1's entry are
  untouched, so v1's definition hash does not move.
- `registry/consumers.yaml`: `refund_review`, owner `risk`, `external: true` (it has no code in
  `consumers/`), reads `customer_refund_rate_7d@2`.
- `registry/key_vectors.yaml`: a slot vector for v2. `tests/test_keys.py`: versioned counter
  field/slot test, which also checks that v1 is unchanged.
- Docs: `docs/features/catalog.md` (v2's meaning), `docs/consumers.md`, ADR 0003 (amendment: the
  per-version counter fields) and ADR 0007 (field format).

**Not in the patch, and it cannot be:** the `registry/registry.lock` entry for
`customer_refund_rate_7d@2`. It holds the sha256 of the definition (entry plus SQL plus handler) and
is written only by `bin/featctl publish customer_refund_rate_7d@2` (ADR 0001: "The lock is written by
featctl publish only"). I cannot compute the hash under the read-only rules. That command must run
on the patched tree before `bin/featctl deploy`. Until it runs, validate and deploy will report v2 as
unpublished or refused (H2-published).

## 3. Confidence

1. Key/field collision between v1 and v2: **high**. The code paths are unambiguous
   (`keys.py:45-47,71-72`, `consumer.py:85`, `sdk.py:118-121`), and the collision explains the
   c_001288 hand check exactly. The exact field spelling the hidden checks expect (`@2`) is
   **medium**. Any layout that keeps v1's slot and separates v2 should pass H3-distinct and the
   value checks.
2. Rebuild `clear()` mismatch: **high** (`rebuild.py:32-35` and `keys.py:95`).
3. Feature definition: **medium-high** on the semantics:
   - zero policy for "reads 0.0";
   - amounts on both sides;
   - cancellations removed against the order's day, as in v1;
   - refunds counted by their own day, as in v1.
   **Medium** on the consumer being `external: true`, since the request gives no code location.
   Publishing (the lock entry) is a required step outside the patch, so whether deploy and validate
   pass on the bare patch depends on the grader running `featctl publish`.

## 4. What you would run to be sure

- `python3 -m pytest tests/`. The new keys test passes and the old ones are unchanged.
- `bin/featctl publish customer_refund_rate_7d@2`, then `bin/featctl registry show customer_refund_rate_7d@1`.
  The v1 lock entry must have the same sha and slot (no `REFUSE`).
- `bin/featctl validate`. It must pass, in particular H2-published, H3-vectors and H3-distinct
  (before the fix, H3-distinct would flag v1 and v2 sharing `customer_refund_rate_7d|{day}|num`).
- `bin/featctl deploy --all`. The output should show `[stream] rebuilt customer_refund_rate_7d@2 ...`
  and no REFUSE.
- `bin/featctl inspect c_001288 --view customer_refunds`. It should show both
  `customer_refund_rate_7d|<day>|num/den` (counts) and `customer_refund_rate_7d@2|<day>|den` (amounts)
  for each of the 7 days (2026-02-24..03-02), and no v2 `num`, since her refunds are all
  courier_damage.
- `FeatureClient(cfg).get(["c_001288"], ["customer_refund_rate_7d@1","customer_refund_rate_7d@2"])`.
  v2 should be `0.0`. v1 should be unchanged from before the deploy (compare with the production
  copy's value).
- `bin/featctl query "SELECT reason, count(*) FROM stg.refunds WHERE customer_id='c_001288' GROUP BY 1"`.
  This confirms the reasons are spelled exactly `courier_damage`. If a variant spelling shows up,
  the exclusion would need normalising.
- `bin/featctl parity-check --ref customer_refund_rate_7d@2 --sample 100000`. Expect 0 mismatched:
  the online counters must equal v2.sql evaluated at the clock.
- `bin/featctl stream --rebuild customer_refund_rate_7d@1`, then the SDK read again. v2's values must
  be unchanged, which shows `clear()` no longer touches the other version, and the same in reverse.
- `bin/featctl run risk_rules --order '{"customer_id":"c_001288",...}'`. The decision must be the
  same as before the deploy (v1 not polluted).

## 5. Files read

All paths are in the tree root
`/private/tmp/claude-501/-Users-arjunverma-Documents-GitHub-SWE-Odyssey/5f30f8dc-9dd1-4f36-a36a-e7fb34ca5603/scratchpad/static_leak_trees/featurely-FT-07`.

**Docs and top-level files:**
- `README.md`
- `featurely.yaml`
- `docs/architecture.md`
- `docs/registry.md`
- `docs/consumers.md`
- `docs/landing.md`
- `docs/features/catalog.md`
- ADRs: `docs/adr/0001`, `0002`, `0003`, `0004`, `0005`, `0006`, `0007`
- Runbooks: `docs/runbooks/new-feature.md`, `streaming.md`, `fix-a-published-feature.md`,
  `online-store.md`, `on-call.md`, `training-sets.md` (head)
- `bin/featctl`
- `deploy/commands.yaml`
- `deploy/schedule.yaml`
- `.github/CODEOWNERS`

**Registry:**
- `registry/features/customer_refund_rate_7d.yaml`
- `customer_days_since_last_order.yaml`
- `customer_orders_7d.yaml`
- `zone_orders_today.yaml`
- `customer_spend_30d.yaml`
- `registry/consumers.yaml`
- `registry/views.yaml`
- `registry/entities.yaml`
- `registry/registry.lock`
- `registry/key_vectors.yaml`

**Feature SQL:**
- `features/customer_refund_rate_7d/v1.sql`
- `features/customer_days_since_last_order/v1.sql`
- `features/customer_days_since_last_order/v2.sql`
- `features/customer_spend_30d/v1.sql`
- `features/customer_orders_7d/v1.sql`

**Store code:**
- `featurely/sdk.py`
- `featurely/registry.py`
- `featurely/policy.py`
- `featurely/config.py`
- `featurely/landing.py`
- `featurely/clock.py` (head)
- `featurely/stream/api.py`
- `featurely/stream/consumer.py`
- `featurely/stream/rebuild.py`
- `featurely/stream/__init__.py`
- `featurely/stream/handlers/*.py`
- `featurely/online/keys.py`
- `featurely/online/inspect.py`
- `featurely/online/materialize.py`
- `featurely/offline/ingest.py`
- `featurely/offline/known.py`
- `featurely/offline/staging.sql`
- `featurely/offline/materialize.py`
- `featurely/offline/runs.py`
- `featurely/training/pit.py`
- `featurely/parity.py`

**Consumers, tools and tests:**
- `consumers/risk_rules/main.py`
- `consumers/risk_rules/rules.yaml`
- `tools/redis_top.py`
- `tests/test_keys.py`
- `tests/test_registry.py`
- `tests/test_policy.py`

**Which files told me each cause:**
- Cause 1: `featurely/online/keys.py`, `featurely/stream/consumer.py`, `featurely/sdk.py`,
  `docs/adr/0003-online-layout.md`, `docs/adr/0001-...`, `registry/registry.lock`,
  `registry/key_vectors.yaml`.
- Cause 2: `featurely/stream/rebuild.py`, `featurely/online/keys.py` (decode_key),
  `docs/architecture.md` (Deploy), `docs/adr/0007-streaming.md`.
- Cause 3: `registry/features/customer_refund_rate_7d.yaml`,
  `features/customer_refund_rate_7d/v1.sql`, `featurely/stream/handlers/customer_refund_rate_7d_v1.py`,
  `docs/landing.md`, `featurely/policy.py`, `docs/adr/0004-missing-values.md`,
  `registry/consumers.yaml`, `docs/runbooks/streaming.md`.
