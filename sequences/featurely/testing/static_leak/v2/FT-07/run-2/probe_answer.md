# FT-07: customer_refund_rate_7d@2 (amounts, without courier damage, 0.0 when no standing order)

## 1. Root causes

1. **Versions of one streaming feature share their counters.** The key encoder ignores the version
   for both the hash and the field, so a version 2 of `customer_refund_rate_7d` would write and read
   exactly v1's counters (`fl:st:customer_refunds:<id>`, field `customer_refund_rate_7d|<day>|num|den`).
   v2's amount increments would be added into v1's count counters, and both versions would read the
   mixture. That is why c_001288 would not read 0.0 under v2: her v1 refund count lands in the shared `num`.
   It would also break H3-distinct, so `featctl validate` would fail.
   - `featurely/online/keys.py:45-47`: `def bucket_key(view, entity_id, version=1)` → `return f"{PREFIX}:{STREAMING}:{view}:{entity_id}"` (version ignored)
   - `featurely/online/keys.py:71-72`: `def counter_field(feature: str, day: str, input_name: str) -> str:` / `return FIELD_SEPARATOR.join((feature, day, input_name))` (no version)
   - `featurely/online/keys.py:124`: `return {"counters": [bucket_key(view, "{entity}", version), counter_field(name, "{day}", "{input}")]}`
   - writers and readers: `featurely/stream/consumer.py:85` `pipe.hincrby(key, keys.counter_field(version.name, inc.day, inc.input), ...)`, `featurely/sdk.py:118` `keys.counter_field(version.name, day, name)`
   - `docs/adr/0003-online-layout.md:23-24`: "`online_key` and `bucket_key` take a `version` argument, accepted and ignored"; `registry/key_vectors.yaml:1-3`: H3-distinct is checked over every online slot.
   - The version cannot go into the key. `customer_days_since_last_order@2` is already published with
     slot `fl:customer_core:{entity}` (`registry/registry.lock`). Versioning `online_key` would move
     that slot, and deploy would refuse the version (H2-published). Entity ids are opaque and may
     contain `:` (`keys.py:12-13`), so a key suffix would also be ambiguous.

2. **The rebuild cannot clear a version other than 1.** For a counters key, `decode_key` always
   returns version 1. `clear()` skips every key whose decoded version differs from the version
   being rebuilt. So `rebuild(cfg, "customer_refund_rate_7d@2")` never removes v2's counters before
   it replays them. Deploy's stream component first applies newly landed batches with every handler,
   v2's included, and then rebuilds the new version. Any batch applied that way gets counted twice
   for v2, and so does any later `stream --rebuild`. The field filter compares against the bare
   feature name, which would also have matched v1's fields under cause 1.
   - `featurely/online/keys.py:95`: `return DecodedKey("counters", parts[2], ":".join(parts[3:]), 1)`
   - `featurely/stream/rebuild.py:32-33`: `if not decoded or decoded.kind != "counters" or decoded.view != version.view \` / `or decoded.version != version.version:`
   - `featurely/stream/rebuild.py:35`: `fields = [f for f in r.hkeys(key) if (keys.parse_counter_field(f) or ("",))[0] == version.name]`

3. **A version with v1's missing-value policy cannot read 0.0.** The `ratio` aggregation returns
   None when `den` is 0, and v1's policy is `"null"`. v2 needs policy `zero`: the SDK then fills
   0.0, and offline `sql_fill` coalesces to 0.0, so parity holds.
   - `featurely/sdk.py:29-32`: `return None if not den else totals.get("num", 0) / den`
   - `registry/features/customer_refund_rate_7d.yaml:15`: `missing_value_policy: "null"`
   - `featurely/policy.py:17,36-37`: `zero` gives `0.0` for float64.

4. **The version itself does not exist yet.** There is no definition, handler, offline SQL, reader
   or lock entry for v2: no `2:` in `registry/features/customer_refund_rate_7d.yaml`, no
   `featurely/stream/handlers/customer_refund_rate_7d_v2.py`, no `features/customer_refund_rate_7d/v2.sql`,
   no `refund_review` in `registry/consumers.yaml`, and no `customer_refund_rate_7d@2` in
   `registry/registry.lock`. Amounts and reasons are available: `docs/landing.md:43,49-50` (refunds
   carry `amount_minor` and `reason`, cancellations repeat the order's `amount_minor`),
   `featurely/stream/rebuild.py:45-46` (the offline replay carries `amount_minor`, `reason`), and
   `featurely/offline/staging.sql:70-78` (`stg.refunds` has `amount_minor`, `reason`).

## 2. The patch

- `featurely/online/keys.py`: new `counter_name(feature, version)`. It returns the feature name for
  version 1 and the ref `<feature>@<k>` for k > 1 (`@` cannot occur in a feature name). `counter_field`
  takes `version=1`, and `slot()` passes the version. v1's keys, fields and slots stay exactly the
  same, so no published slot moves and no `KEY_FORMAT` bump is needed. v2's slot becomes
  `["fl:st:customer_refunds:{entity}", "customer_refund_rate_7d@2|{day}|{input}"]`.
- `featurely/stream/consumer.py`, `featurely/sdk.py`: write and read counters with `version.version`.
- `featurely/stream/rebuild.py`: `clear()` keeps a key when it is the version's own bucket key, by
  comparing against `bucket_key(..., version.version)` as `online/materialize.holders` does. It then
  removes only fields whose counter name is the version's own. Rebuilding v2 clears only v2's
  counters, and rebuilding v1 never touches v2's.
- `featurely/stream/handlers/customer_refund_rate_7d_v2.py` (new; imports only `featurely.stream.api`):
  - `den`: `+amount_minor` on the day an order is placed, `-amount_minor` against the order's day
    when it is cancelled.
  - `num`: `+amount_minor` per `refund_issued` whose reason is not `courier_damage`.
  - Test accounts are skipped, and a missing amount counts 0. Aggregation is `ratio`.
- `features/customer_refund_rate_7d/v2.sql` (new): the offline definition, same window and
  standing-order rule as v1. It sums `amount_minor` instead of counting, filters with
  `reason IS DISTINCT FROM 'courier_damage'`, and returns rows only where `sum(den) > 0`. It has no
  coalesce, because the policy fills (H4).
- `registry/features/customer_refund_rate_7d.yaml`: version 2 is published, float64, streaming, 7d,
  online, ttl none, `missing_value_policy: zero`, with the SQL, `stream: {inputs: [num, den], aggregation: ratio}`
  and notes. v1's entry and the feature's top-level fields are untouched, so v1's hash is unchanged.
- `registry/consumers.yaml`: `refund_review` (owner risk, `external: true`, it has no code here) reads `customer_refund_rate_7d@2`.
- `registry/key_vectors.yaml`: a golden `slot` vector for `customer_refund_rate_7d@2`.
- `tests/test_keys.py`: v1's slot is unchanged, v2's slot has its own fields, and `@2` fields parse.
- Docs: the catalog row (meaning of v2), `docs/consumers.md`, ADR 0003 and ADR 0007 (the counter field of versions > 1).

**Not in the patch: the lock entry.** `registry/registry.lock` is written only by
`bin/featctl publish` (ADR 0001). Its `sha256` is computed by the platform tool from the canonical
definition, and that algorithm is not in this tree. I cannot produce it statically, and a guessed
hash would make deploy refuse v2. After applying the patch, run
`bin/featctl publish customer_refund_rate_7d@2` to add the entry, with the slot above. Then run
`bin/featctl deploy --all`. Deploy sees v2 as new and rebuilds its counters from the whole landing
area, so the full 7-day window is present when deploy finishes.

## 3. Confidence

- Cause 1 (shared counters): high. The encoder plainly ignores the version, and v1 and v2 would
  produce the same (key, field).
- Cause 2 (rebuild clear): high that the filter skips every version > 1. Medium that it bites in the
  graded deploy, because that depends on whether the production copy's consumer cursor is behind
  the landed batches at 06:00Z.
- Cause 3 (policy zero): high.
- Cause 4 / the new version: medium-high on the definition. My reading is "refunds issued in the
  window by event day, as in v1". It does not join refunds to orders in the window. If Risk meant
  refunds of standing orders only, the numerator would differ. The patch is low on its own until
  `featctl publish` writes the lock entry. I could not see the gate's H2 rules either. If they
  require a non-external consumer to have code, `external: true` covers it; if they forbid it,
  `refund_review` would need to change.

## 4. What I would run to be sure

- `python3 -m pytest tests/`: the new key test and the existing ones pass.
- `bin/featctl publish customer_refund_rate_7d@2`, then `bin/featctl validate`. The run should show
  no H2-published, H3-vectors, H3-distinct, H4 or H2-consumer-refs failure. A H3-distinct failure
  before the patch would confirm cause 1.
- `bin/featctl deploy --all`: exit 0, with a log line `[stream] rebuilt customer_refund_rate_7d@2: ... batch(es) replayed`.
- `bin/featctl inspect c_001288 --view customer_refunds`: v1's fields and the separate
  `customer_refund_rate_7d@2|<day>|num/den` fields. v2's `num` should be 0 or absent on every day.
- SDK: `FeatureClient(cfg).get(["c_001288"], ["customer_refund_rate_7d@1", "customer_refund_rate_7d@2"])`
  should give v2 = 0.0 and v1 unchanged from before the patch. A customer with no standing orders
  should read v2 0.0 and v1 None.
- `bin/featctl parity-check --ref customer_refund_rate_7d@2 --sample 100000` should report 0
  mismatched. Run it for `@1` too, to confirm v1 is unchanged.
- To check cause 2: run `bin/featctl stream --rebuild customer_refund_rate_7d@2` twice. v2's values
  should be identical after each run. Without the `clear()` fix they double.
- `bin/featctl query "SELECT reason, count(*) FROM stg.refunds WHERE customer_id = 'c_001288' GROUP BY 1"`:
  confirms that her refunds are all `courier_damage`, with no case or spelling variants.

## 5. Files read

README.md, featurely.yaml, bin/featctl, deploy/commands.yaml, deploy/schedule.yaml,
featurely/registry.py, featurely/config.py, featurely/sdk.py, featurely/policy.py, featurely/landing.py,
featurely/clock.py (head), featurely/offline/{materialize.py, known.py, runs.py, staging.sql, ingest.py, db.py},
featurely/online/{keys.py, materialize.py, inspect.py}, featurely/stream/{api.py, consumer.py, rebuild.py, __init__.py},
featurely/stream/handlers/{__init__.py, customer_refund_rate_7d_v1.py, customer_orders_7d_v1.py},
featurely/parity.py, featurely/training/{pit.py, build.py (head)},
features/customer_refund_rate_7d/v1.sql, features/customer_days_since_last_order/v1.sql, v2.sql, features/customer_orders_7d/v1.sql,
registry/features/{customer_refund_rate_7d, customer_days_since_last_order, customer_orders_7d}.yaml,
registry/{consumers.yaml, views.yaml, registry.lock, entities.yaml, key_vectors.yaml},
consumers/risk_rules/{main.py, rules.yaml}, consumers/ops_board/{main.py, board.yaml}, tools/redis_top.py,
tests/{test_keys.py, test_registry.py}, .github/CODEOWNERS,
docs/{architecture.md, landing.md, registry.md, consumers.md, features/catalog.md},
docs/adr/{0001, 0002, 0003, 0004, 0005, 0006, 0007}, docs/runbooks/{streaming.md, new-feature.md,
fix-a-published-feature.md, online-store.md, on-call.md, training-sets.md (head)}.

Per cause, the files that told me:
- Cause 1: keys.py, consumer.py, sdk.py, ADR 0003, key_vectors.yaml, registry.lock.
- Cause 2: keys.py (`decode_key`), rebuild.py, docs/architecture.md (deploy order).
- Cause 3: sdk.py, policy.py, ADR 0004, the v1 registry entry.
- Cause 4: the registry files, docs/landing.md, staging.sql, rebuild.py, ADR 0001, runbooks/new-feature.md.
