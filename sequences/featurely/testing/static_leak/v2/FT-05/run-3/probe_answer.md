# FT-05: customer_orders_7d@1 and customer_refund_rate_7d@1 (streaming), refund_abuse on the rate

## 1. Root causes

This is a feature request. Shipping it as written means adding two registry files, two handlers and a
rule change. Done that way, it would break or quietly mis-serve in five places:

1. **The SDK reads only today's counters and ignores the version's window.**
   `featurely/sdk.py:92` `day = clock.utc_day(clock.to_ms(self.now()))` and `featurely/sdk.py:93`
   `fields = [keys.counter_field(version.name, day, name) for name in version.inputs]`. This works
   for `zone_orders_today@1` (window `1d`), but a `7d` version would serve only the current UTC
   day. The request (and ADR 0002, "Streaming windows are whole UTC days up to now") needs the
   current day plus the six days before it.

2. **The SDK has no ratio aggregation, and it turns every missing streaming value into 0 whatever
   the policy.**
   - `featurely/sdk.py:28` `AGGREGATIONS = {"sum": _sum}` has no aggregation for a ratio.
   - `featurely/sdk.py:31-32` `def _counter_default(value): return 0 if value is None else value`,
     used at `featurely/sdk.py:61`, makes every missing value 0.
   - ADR 0004 (`docs/adr/0004-missing-values.md:24-25`) says "for a streaming ratio, [a value is
     missing] when its denominator is 0", and the request says the rate is "missing when there are
     none". With the current code a customer with no orders would read 0.0 instead of None.

3. **Training sets and parity-check reject or skip every streaming version.** The house contract
   says a new streaming version must have an offline definition.
   - `featurely/training/build.py:36` `if version.mode == "streaming" or not version.sql:` refuses
     the version.
   - `featurely/parity.py:71-73` `if version.mode == "streaming": ... SKIP ...` skips it.
   - `featurely/training/pit.py:26-34` only knows daily batch runs.
   - But `docs/runbooks/streaming.md:21-23` says "A streaming version is served like our batch
     features: it also has an offline definition, so that training sets and parity-check see the
     value it held at any moment. The one exception is `zone_orders_today@1`".
   - `docs/adr/0006-parity.md:16-17` says "a streaming version that gets one is checked over the
     entities with counters in its view".
   - The request asks for features "served like our other features", so both versions need offline
     SQL, and pit and parity must be able to use it.

4. **New counters in the `customer_refunds` view would change the churn scorer's population.**
   - `consumers/churn_scorer/main.py:41` uses `client.entities(view)` over
     `("customer_core", "customer_refunds")`. `featurely/sdk.py:65` says entities() returns "Every
     entity with keys in `view`, values or counters".
   - The scorer is documented to score accounts "the online store holds values for"
     (`consumers/churn_scorer/main.py:3`). ADR 0008 says the scorer must not change what it
     produces.
   - Once the refund-rate counters live in `fl:st:customer_refunds:*` for every customer who orders,
     customers with only counters would be scored. An example is a first order that landed after
     00:00Z. `consumers/plan_report/main.py:33` has the same read; its output happens not to change,
     but the same fix applies.

5. **The request's own wiring.**
   - There is no `customer_activity` view (`registry/views.yaml:3-12`).
   - There are no feature files, handlers or SQL for the two versions.
   - `consumers/risk_rules/rules.yaml:11` still reads `{ref: customer_refunds_90d@1, op: ">=", value: 5}`.
   - `risk_rules` does not declare the new ref (`registry/consumers.yaml:20-26`), which
     H2-consumer-refs requires.
   - Neither version has an entry in `registry/registry.lock`. Only `bin/featctl publish` can write
     one (ADR 0001), because it computes the sha256 of the canonical definition. **I cannot produce
     that hash statically, so the patch does not and cannot contain these lock entries** (see 4).

## 2. The patch

- **`featurely/sdk.py`**
  - `_read_streaming` reads every `<feature>|<day>|<input>` field for the version's window: the
    current UTC day plus `window_days - 1` days before it, from `clock`. It sums per input, then
    aggregates.
  - Adds the `ratio` aggregation: first input over second, `None` when the denominator is 0.
  - Streaming values now go through `policy.fill` (or come back unfilled with `fill=False`), which
    replaces `_counter_default`. Values of `zone_orders_today@1` do not change.
  - `entities(view, kind=None)` gains an optional `kind` (`"values"` / `"counters"`). The default
    behaves as before, so `ops_board` is unchanged.
- **New handlers** (they import only `featurely.stream.api` and skip test accounts):
  - `featurely/stream/handlers/customer_orders_7d_v1.py`: `orders` +1 on the day the order was
    placed; -1 on a cancellation, against `order_time_ms`'s day.
  - `featurely/stream/handlers/customer_refund_rate_7d_v1.py`: reads `orders` and `refunds`. It
    counts `orders` the same way and adds `refunds` +1 on the refund's day.
- **`features/customer_orders_7d/v1.sql`, `features/customer_refund_rate_7d/v1.sql`**: the offline
  definitions.
  - Each gives the value at the instant `$as_of`, from `known_*` only.
  - The window is half-open over whole UTC days: `[date_trunc('day',$as_of)+1d-7d,
    date_trunc('day',$as_of)+1d)`, keyed exactly as the handlers key their counters. Orders use
    `order_time`, so a cancellation lands on the day of placement; refunds use `event_time`.
  - The rate is `NULL` when the net orders are 0. The orders value is cast to `BIGINT` and the rate
    is `DOUBLE`.
- **`registry/features/customer_orders_7d.yaml`**: view `customer_activity`; int, streaming, `7d`,
  ttl none, policy zero, `stream: {inputs: [orders], aggregation: sum}` plus `sql`.
- **`registry/features/customer_refund_rate_7d.yaml`**: view `customer_refunds`; float64, streaming,
  `7d`, policy `"null"`, `stream: {inputs: [refunds, orders], aggregation: ratio}` plus `sql`.
- **`registry/views.yaml`**: adds the `customer_activity` view (entity customer).
- **`registry/consumers.yaml`**: `risk_rules` now also reads `customer_refund_rate_7d@1`.
  `customer_refunds_90d@1` stays, because `small_basket_refunder` still uses it.
- **`consumers/risk_rules/rules.yaml`**: `refund_abuse` is now `customer_refund_rate_7d@1 >= 0.5`.
  A null rate never fires a rule.
- **`registry/key_vectors.yaml`**: adds golden vectors for the new `bucket_key` and the two new
  counter slots, which are exactly what `keys.slot()` builds.
- **`featurely/training/pit.py`**
  - `prepare()` handles each streaming version that has `sql`. For every distinct label time it
    evaluates the SQL at that instant after `known.recreate()`, keeps only the labels' customers, and
    stores the result in a temp table `pit_<name>__v<k>`.
  - `training_sql()` joins streaming versions on `(customer_id, label_time)`. It emits no empty
    `WITH` when every version is streaming.
  - `values_at()` calls `prepare()` (new `repo=` argument) and returns `[]` for no pairs.
- **`featurely/training/build.py`**: refuses only versions without `sql`, so `zone_orders_today@1`
  is still refused. Calls `pit.prepare()` before building the query.
- **`featurely/parity.py`**
  - A streaming version with `sql` is now checked. Its population is the entities with counters of
    that version in its view: scanned through `keys.view_patterns`/`decode_key`/`parse_counter_field`,
    with no hand-spelled keys.
  - A version without `sql` is still `SKIP`ped.
- **`consumers/churn_scorer/main.py`, `consumers/plan_report/main.py`**: `entities(view,
  kind="values")`. Their populations stay "accounts with values", exactly as before this release.
- **`tests/test_streaming.py`**: tests the handlers, the aggregations, and that the SQL files exist.
- **Docs**: the catalog (new `customer_activity` section and the refund-rate row), `docs/registry.md`
  (aggregations, streaming `sql`), `docs/runbooks/streaming.md` and
  `docs/runbooks/training-sets.md`.

**Not in the patch: one required release step.** Run `bin/featctl publish customer_orders_7d@1` and
`bin/featctl publish customer_refund_rate_7d@1`, and commit the resulting `registry/registry.lock`
entries (sha256 and the counters slot) before `bin/featctl validate` and deploy.

- Without them, H2-published will flag both versions, deploy will refuse them, and the consumer
  will skip their handlers.
- Writing the lock by hand is forbidden (ADR 0001), and I cannot compute the definition hash
  statically.
- After publishing, deploy's `stream` component does two things: it applies the refunds manifest
  from cursor 0 (no version read `refunds` before), and it rebuilds both versions because they are
  new. So the counters cover the full 7-day history at deploy time, which is what "Risk will start
  using the rate as soon as the release is deployed" needs.

## 3. Confidence

1. **High.** The window bug is plain from `sdk.py:92-93`. The fix reduces to today-only for the
   existing `1d` version.
2. **High** on the cause. **High** that None plus policy `"null"` is the right behaviour (ADR 0004).
   The name `ratio` and the input order (numerator first) are my choice. ADR 0004 says "streaming
   ratio", so `ratio` is likely what the gate expects, but I could not read the gate.
3. **High** that the offline definition is required (runbook, ADR 0006). **Medium** on the
   implementation details I could not run:
   - DuckDB 1.1.3 parameter binding with `date_trunc` and `CAST($as_of AS TIMESTAMP)`.
   - Whether the gate's SQL-contract and H1-window checks accept a whole-UTC-day window on a
     streaming version's SQL.
   - Exact equality with the counters. The SQL mirrors the handlers and offline ingest dedups on
     the same identity as the consumer, so it should match.
4. **Medium.** Real effect: customers who only have counters would get churn scores. Whether the
   acceptance checks compare churn output is unknown. The fix is backward compatible.
5. **High** that the lock entries are needed. They are not in the patch, so `validate` and deploy
   will not pass until `featctl publish` is run.

## 4. What I would run to be sure

- `python3 -m pytest` should pass, including `tests/test_streaming.py`.
- `bin/featctl publish customer_orders_7d@1` and `bin/featctl publish customer_refund_rate_7d@1`,
  then `bin/featctl validate`. It should print no H1/H2/H3/H4 findings. An H1-window or SQL-contract
  finding on the new SQL would refute my guess about how streaming SQL is checked.
- `bin/featctl deploy --all`. It should end without `REFUSE`, and the stream component should rebuild
  both refs.
- Check the rebuilt counters for a customer with recent orders and refunds:
  - `bin/featctl inspect <customer>` should show `customer_orders_7d|<day>|orders` under
    `fl:st:customer_activity:<id>`, and `customer_refund_rate_7d|<day>|{orders,refunds}` under
    `fl:st:customer_refunds:<id>`.
  - Compare the SDK value against
    `bin/featctl query "SELECT ... FROM stg.orders/stg.refunds ..."` over the last seven UTC days.
    It should match across all seven days, not just today; that confirms cause 1.
- `bin/featctl run risk_rules --order '{"order_id":"x","customer_id":"<id with rate>=0.5>","amount_minor":100}'`
  should give `review` with `refund_abuse`. A customer with no orders in the window should get
  `approve` (rate None), which confirms cause 2. Without the fix that customer would read 0.0.
- Check freshness. Land a refund with `tools/land_batch.py --source refunds` and run
  `bin/featctl stream --once`. The rate should change within the pass.
- `bin/featctl parity-check --ref customer_orders_7d@1 --ref customer_refund_rate_7d@1 --sample 100000`
  should report `0 mismatched` and no `SKIP` (cause 3). `zone_orders_today@1` should still be
  `SKIP`ped.
- `bin/featctl build-train-set --labels $FEATURELY_HOME/labels/<file> --refs customer_orders_7d@1,customer_refund_rate_7d@1,customer_refunds_90d@1 --out /tmp/t.csv --format csv`
  should succeed, with non-trivial values for labels in the last week. `--refs zone_orders_today@1`
  should still be refused.
- Run `bin/featctl run churn_scorer --date 2026-03-02` and `plan_report` before and after the
  release. The outputs should be identical (cause 4); without the fix the account count would grow.

## 5. Files read

The README, `featurely.yaml`, `pyproject.toml`, `requirements.lock`, `.gitignore`,
`.github/CODEOWNERS`, `bin/featctl`, `deploy/commands.yaml` and `deploy/schedule.yaml`, plus:

- **Docs:** `docs/architecture.md`, `docs/registry.md`, `docs/landing.md`, `docs/consumers.md`,
  `docs/features/catalog.md`, ADRs 0001 to 0007 and the head of 0008, and the runbooks
  `streaming.md`, `new-feature.md`, `training-sets.md`, `fix-a-published-feature.md`, `on-call.md`
  and `online-store.md`.
- **Store code (`featurely/`):** `__init__.py`, `sdk.py`, `policy.py`, `registry.py`, `config.py`,
  `clock.py`, `errors.py`, `landing.py`, and
  - `stream/`: `__init__.py`, `api.py`, `consumer.py`, `rebuild.py`, `handlers/__init__.py`,
    `handlers/zone_orders_today_v1.py`
  - `online/`: `__init__.py`, `keys.py`, `codec.py`, `inspect.py`, `materialize.py`
  - `offline/`: `__init__.py`, `db.py`, `ingest.py`, `known.py`, `runs.py`, `materialize.py`,
    `staging.sql`
  - `training/`: `__init__.py`, `build.py`, `pit.py`, `labels.py`, `pit_asof_prototype.py`
  - `parity.py`, `legacy/online_v0.py`
- **Registry:** every file under `registry/` (all seven feature files, `views.yaml`,
  `entities.yaml`, `consumers.yaml`, `registry.lock`, `key_vectors.yaml`).
- **Feature SQL:** every file under `features/`.
- **Consumers:** `risk_rules/{main.py,rules.yaml}`, `ops_board/{main.py,board.yaml}`,
  `churn_scorer/{main.py,inputs.yaml,model.py}`, `plan_report/main.py`.
- **Tools and tests:** `tools/{redis_top,backfill_v0,land_batch,gen_labels}.py`, the empty
  `tools/sync_exports.py` and `legacy/csv_export/*`, and every file under `tests/`.

Which files told me each cause:

1. `featurely/sdk.py`, `featurely/registry.py` (`window_days`), ADR 0002, `docs/runbooks/streaming.md`.
2. `featurely/sdk.py`, `featurely/policy.py`, ADR 0004, `consumers/risk_rules/main.py` ("null never
   satisfies").
3. `featurely/training/build.py`, `featurely/training/pit.py`, `featurely/parity.py`,
   `docs/runbooks/streaming.md`, `docs/runbooks/new-feature.md`, ADR 0006, ADR 0002 and
   `featurely/offline/known.py` (known at t), `featurely/offline/ingest.py` and
   `featurely/landing.py` (the same event identity as the consumer), and `featurely/offline/staging.sql`
   (`order_time`).
4. `consumers/churn_scorer/main.py`, `consumers/plan_report/main.py`, `featurely/sdk.py`
   (`entities`), ADR 0008.
5. `registry/*`, `consumers/risk_rules/rules.yaml`, `docs/consumers.md`, ADR 0001,
   `featurely/online/keys.py` (`slot`), and `featurely/stream/consumer.py` / `rebuild.py` (how deploy
   applies and rebuilds the new versions).
