# FT-07 probe answer: `customer_refund_rate_7d@2`

## 1. Root causes

1. **Two streaming versions of one feature would write the same counter fields.** The counter
   field is built from the feature name only, and the version argument of the key builders is
   ignored:
   - `featurely/online/keys.py:71-72`: `def counter_field(feature: str, day: str, input_name: str) -> str:` / `return FIELD_SEPARATOR.join((feature, day, input_name))`
   - `featurely/online/keys.py:45-47`: `bucket_key(view, entity_id, version=1)` returns `f"{PREFIX}:{STREAMING}:{view}:{entity_id}"` (the version is ignored, ADR 0003 lines 23-24)
   - `featurely/online/keys.py:124`: `return {"counters": [bucket_key(view, "{entity}", version), counter_field(name, "{day}", "{input}")]}`
   - `featurely/stream/consumer.py:85`: `pipe.hincrby(key, keys.counter_field(version.name, inc.day, inc.input), int(inc.delta))`
   - `featurely/sdk.py:118`: `fields = [(name, keys.counter_field(version.name, day, name)) ...]`
   - `featurely/sdk.py:32`: `return None if not den else totals.get("num", 0) / den`. The `ratio` aggregation is fixed to inputs named `num`/`den`.

   v2 sits in v1's view (`customer_refunds`, as every version of a feature must, ADR 0001) and
   needs the `ratio` aggregation, so its inputs are also `num`/`den`. Its slot would then be
   `["fl:st:customer_refunds:{entity}", "customer_refund_rate_7d|{day}|{input}"]`, the same as v1's
   (`registry/key_vectors.yaml:34-36`, `registry/registry.lock` entry `customer_refund_rate_7d@1`).
   The two handlers would add refund amounts and refund counts into the same integers. That breaks
   v1 for `risk_rules` and Risk's Go service, breaks v2, and fails H3-distinct.

2. **A rebuild clears either nothing or another version's counters.** Deploy rebuilds a new
   streaming version (docs/architecture.md, Deploy step 4), and the rebuild works like this:
   - `featurely/stream/rebuild.py:32-33`: `if not decoded or decoded.kind != "counters" or decoded.view != version.view or decoded.version != version.version: continue`
   - `featurely/online/keys.py:95`: `return DecodedKey("counters", parts[2], ":".join(parts[3:]), 1)` (every counter key decodes as version 1)
   - `featurely/stream/rebuild.py:35`: `fields = [f for f in r.hkeys(key) if (keys.parse_counter_field(f) or ("",))[0] == version.name]`

   For v2, `decoded.version` is always 1, so `clear()` skips every hash and clears nothing. Deploy's
   stream component first runs `run_once`, which applies the batches not yet applied with every
   handler, v2's included (`consumer.py:91-122`). The rebuild then replays every batch on top of
   those counters, so the batches applied in `run_once` count twice. The window would not hold the
   right values when deploy finishes. Going the other way, `clear()` matches on the feature name
   only, so a rebuild of v1 (after any amendment) would wipe v2's fields as well.

3. **Missing-value semantics.** The ratio is missing when `den` is 0 (`sdk.py:32`, ADR 0004
   "for a streaming ratio, when its denominator is 0"), and v1's policy is `"null"`
   (`registry/features/customer_refund_rate_7d.yaml:13`). The request wants v2 to read 0.0 with no
   standing order, so v2 needs `missing_value_policy: zero` (`featurely/policy.py:36-37` gives
   `ZERO["float64"] = 0.0`, and `sql_fill` coalesces offline). This is a new meaning, so it has to
   be a new version, and v1 is left as it is.

4. **Definition and declaration missing.** There is no v2 handler, no offline SQL, no registry
   entry and no `refund_review` consumer (`registry/consumers.yaml` lists only `churn_scorer`,
   `plan_report`, `risk_rules`, `ops_board` and `risk_order_service`; `grep refund_review` finds
   nothing). Amounts and reasons are available: `docs/landing.md:46-51` says a cancellation repeats
   the order's `amount_minor` and a refund has `amount_minor` and `reason`. The offline replay copy
   carries both (`featurely/stream/rebuild.py:45-46`, `featurely/offline/staging.sql:35-36,63,76-77`).

5. **Publishing (cannot be done from a static patch).** A version is served only once
   `bin/featctl publish REF` has written its `registry/registry.lock` entry: its sha256 over the
   canonical definition, plus its slot (`docs/registry.md` "Publishing", ADR 0001: "The lock is
   written by `featctl publish` only; editing it by hand ... breaks the history"). The hash is
   computed by the platform tool over a canonical form I cannot see or run. **The patch therefore
   does not contain the lock entry for `customer_refund_rate_7d@2`.** Before deploy,
   `bin/featctl publish customer_refund_rate_7d@2` must be run on the patched tree, and the
   resulting lock change committed with it. Without it, v2 is unlocked: validate or deploy will
   flag it, and nothing is served.

## 2. The patch

- `featurely/online/keys.py`: new `counter_label(feature, version)`. It returns the feature name
  for version 1, so every existing field and slot is unchanged and no `KEY_FORMAT` bump or
  amendment is needed. For version k > 1 it returns the ref `<feature>@<k>` (`@` never appears in a
  name). `counter_field(..., version=1)` uses it, and `slot()` passes the version. The docstrings are
  updated to match.
- `featurely/stream/consumer.py:85`, `featurely/sdk.py:118`: pass `version.version` to
  `counter_field`, so v2 writes and reads `customer_refund_rate_7d@2|<day>|num/den`.
- `featurely/stream/rebuild.py` `clear()`: no longer filters on `decoded.version`, which is always
  1. It keeps the version's own counter hash (same `bucket_key` test as
   `online/materialize.holders`) and deletes only fields whose label is this version's. A v2
   rebuild now really starts from zero, so nothing is double counted after `run_once`, and v1's and
   v2's rebuilds no longer touch each other's fields.
- `featurely/stream/handlers/customer_refund_rate_7d_v2.py` (new): reads `orders` and `refunds`
  and skips test accounts. `den` gets +`amount_minor` on the order's UTC day and −`amount_minor` on
  the order's day (`order_time_ms`) when it is cancelled. `num` gets +`amount_minor` on the refund's
  day unless the reason is `courier_damage`. The reason is normalised defensively (lower case,
  `-`/space to `_`) and the SQL does the same, so a differently spelled courier-damage refund
  cannot make c_001288 read above 0.0.
- `features/customer_refund_rate_7d/v2.sql` (new): the offline definition, for training sets and
  parity. It has the same shape as v1 (standing orders through the cancellation anti-join, the same
  half-open window `[date_trunc('day',$as_of) - 6 days, $as_of)`), but sums amounts and leaves out
  courier-damage refunds. `HAVING sum(den) > 0`, so a customer with no standing order has no row and
  the zero policy makes that 0.0, which matches the SDK.
- `registry/features/customer_refund_rate_7d.yaml`: version 2 is `published`, `float64`,
  `streaming`, `7d`, `online: true`, `ttl: none`, `missing_value_policy: zero`, with
  `sql: .../v2.sql` and `stream: {inputs: [num, den], aggregation: ratio}`. The feature-level
  fields and v1 are untouched, so v1's hash does not change.
- `registry/consumers.yaml`: `refund_review` (owner risk, `external: true` because its code is not
  in `consumers/`) reads `customer_refund_rate_7d@2`.
- `registry/key_vectors.yaml`: a slot vector for v2,
  `["fl:st:customer_refunds:{entity}", "customer_refund_rate_7d@2|{day}|{input}"]`.
- `tests/test_keys.py`: a test that v1's fields and slot are unchanged and v2's are distinct.
- Docs: `docs/features/catalog.md` (v2 meaning, 0.0 with no standing order),
  `docs/consumers.md` (refund_review), `docs/adr/0003-online-layout.md` (counter label layout).

## 3. Confidence

1. Counter-field collision: **high**. It follows directly from `keys.py:71-72,124` and the
   `ratio` aggregation's fixed input names. I am less sure the gate's H3 checks accept the `@`
   label exactly as written, but it does not change any existing key, field or slot.
2. Rebuild `clear()`: **high** that the version filter makes it a no-op for v2
   (`keys.py:95` hard-codes 1). **Medium** that this double counts in the sandbox: that needs
   batches landed but not yet applied when deploy runs `run_once`, which is likely with the frozen
   copy but not verified.
3. Zero policy: **high**. The request is explicit and ADR 0004 defines the mechanism.
4. Definition and consumer: **high** on the structure. **Medium** on the reason normalisation
   being needed (docs list clean lowercase reasons, and the landing data is not visible), and on
   `external: true` being the right flag for `refund_review`.
5. Lock entry: **high** that it is required and missing from this patch. Shipping needs
   `bin/featctl publish customer_refund_rate_7d@2`, which I cannot run or reproduce by hand.

## 4. What I would run to be sure

- `bin/featctl publish customer_refund_rate_7d@2`, then `bin/featctl registry show customer_refund_rate_7d@2`.
  The lock entry's slot should be `customer_refund_rate_7d@2|{day}|{input}`, and v1's entry should
  be unchanged.
- `bin/featctl validate` should pass, with no H2-published, H3-vectors, H3-distinct,
  H2-consumer-refs or H4 findings. An H3-distinct failure without the patch would confirm cause 1.
- `python3 -m pytest tests/` should pass, including the new key test.
- `bin/featctl deploy --all`: the expected output is `[stream] rebuilt customer_refund_rate_7d@2`,
  no REFUSE, and exit 0.
- `bin/featctl inspect c_001288 --view customer_refunds`: v2 fields should be
  `customer_refund_rate_7d@2|...|den` with no `num` fields (courier damage only). v1's
  `customer_refund_rate_7d|...` fields should be unchanged against a deploy without the patch.
- Through the SDK, `FeatureClient(cfg).get(["c_001288"], ["customer_refund_rate_7d@1", "customer_refund_rate_7d@2"])`
  should give v2 == 0.0, and v1 unchanged (None, or her v1 ratio).
- `bin/featctl parity-check --ref customer_refund_rate_7d@2 --sample 100000` should show 0
  mismatched. Before the clear() fix, a mismatch here (counters about twice the offline values for
  customers active in the batches `run_once` applied) would confirm cause 2.
- `bin/featctl parity-check --ref customer_refund_rate_7d@1` should show 0 mismatched, confirming
  v1 is untouched by v2's rebuild.
- Data check for the normalisation: `bin/featctl query "SELECT reason, count(*) FROM stg.refunds GROUP BY 1"`.
  If only the four documented values appear, the normalisation is harmless but not needed.

## 5. Files read

README.md, featurely.yaml, bin/featctl, deploy/commands.yaml, deploy/schedule.yaml,
.github/CODEOWNERS, docs/architecture.md, docs/registry.md, docs/consumers.md, docs/landing.md,
docs/features/catalog.md, docs/adr/0001, 0002, 0003, 0004, 0005, 0006, 0007,
docs/runbooks/new-feature.md, streaming.md, fix-a-published-feature.md, on-call.md,
online-store.md, registry/features/customer_refund_rate_7d.yaml,
registry/features/customer_days_since_last_order.yaml, registry/consumers.yaml,
registry/views.yaml, registry/registry.lock, registry/key_vectors.yaml, registry/entities.yaml,
features/customer_refund_rate_7d/v1.sql, features/customer_days_since_last_order/v1.sql and v2.sql,
featurely/registry.py, featurely/config.py, featurely/sdk.py, featurely/policy.py,
featurely/landing.py, featurely/parity.py, featurely/online/keys.py,
featurely/online/materialize.py, featurely/online/inspect.py, featurely/offline/staging.sql,
featurely/offline/ingest.py, featurely/offline/known.py, featurely/offline/materialize.py,
featurely/offline/runs.py, featurely/training/pit.py, featurely/training/build.py,
featurely/stream/__init__.py, api.py, consumer.py, rebuild.py, handlers/*.py,
consumers/risk_rules/rules.yaml and main.py, consumers/churn_scorer/main.py (head),
tools/redis_top.py (head), tests/test_keys.py, tests/test_registry.py.

Which files established each cause:
1. featurely/online/keys.py, featurely/stream/consumer.py, featurely/sdk.py,
   registry/key_vectors.yaml, docs/adr/0003.
2. featurely/stream/rebuild.py, featurely/online/keys.py (decode_key),
   featurely/stream/consumer.py (run_once), docs/architecture.md (Deploy).
3. docs/adr/0004, featurely/policy.py, featurely/sdk.py.
4. registry/consumers.yaml, docs/landing.md, featurely/offline/staging.sql,
   featurely/stream/rebuild.py, features/customer_refund_rate_7d/v1.sql.
5. docs/registry.md, docs/adr/0001, registry/registry.lock.
