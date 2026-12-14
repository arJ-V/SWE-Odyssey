# FT-05: customer_orders_7d@1 and customer_refund_rate_7d@1 (streaming), refund_abuse on the rate

## 1. Root causes

This is a feature request, not a bug report. The store cannot serve a 7-day streaming count or a streaming ratio "like our other features" until these gaps are fixed:

1. **The SDK reads only today's counters and ignores the version's window.**
   `featurely/sdk.py:92-93`
   `day = clock.utc_day(clock.to_ms(self.now()))` /
   `fields = [keys.counter_field(version.name, day, name) for name in version.inputs]`.
   `zone_orders_today@1` (window `1d`) hides this. A `7d` version would silently return today's count only.

2. **There is no ratio aggregation, and a missing streaming value is forced to 0 instead of going through the policy.**
   - `featurely/sdk.py:28` `AGGREGATIONS = {"sum": _sum}`.
   - `featurely/sdk.py:31-32` `def _counter_default(value): return 0 if value is None else value`, used at `featurely/sdk.py:61`.
   - ADR 0004 (`docs/adr/0004-missing-values.md`) says "for a streaming ratio, [missing is] when its denominator is 0" and that `policy.fill` is the only code that fills. With the code as it is, a refund rate with no orders would be served as 0 instead of missing (policy `"null"`).

3. **Streaming versions are refused by training sets and skipped by parity, though the house rule says a streaming feature has an offline definition.**
   - `featurely/training/build.py:36` `if version.mode == "streaming" or not version.sql:`.
   - `featurely/training/pit.py:26-35` only knows daily runs (`meta.runs`), and its `"WITH " + ...` breaks when no batch version is asked for.
   - `featurely/parity.py:71-73` `if version.mode == "streaming": ... SKIP`.
   - The rule is in `docs/runbooks/streaming.md` ("A streaming version is served like our batch features: it also has an offline definition, so that training sets and parity-check see the value it held at any moment. The one exception is `zone_orders_today@1`"). ADR 0006 adds that "a streaming version that gets one is checked over the entities with counters in its view."

4. **Registry and consumer wiring is missing.**
   - There is no `customer_activity` view (`registry/views.yaml:3-12`).
   - There are no feature files or handlers for the two features.
   - `refund_abuse` reads the 90-day count: `consumers/risk_rules/rules.yaml:11` `- {ref: customer_refunds_90d@1, op: ">=", value: 5}`.
   - The new ref must be declared for `risk_rules` (`registry/consumers.yaml:20-26`, H2-consumer-refs).

5. **Publishing.** Per `docs/registry.md` and ADR 0001, a version is served only once `bin/featctl publish REF` has written its entry (sha256 and slot) in `registry/registry.lock`. I cannot compute that hash without running the tool, which this probe forbids. So the patch does not contain the two lock entries (see section 3).

## 2. The patch

- **`featurely/sdk.py`**
  - `_window_days()` lists the UTC days of the window (today plus the `window_days - 1` days before it). `_read_streaming` HMGETs every (day, input) field and sums per input. `1d` behaves exactly as before.
  - Adds `_ratio`: first input over the second, `None` when the denominator is not positive. Registered as `AGGREGATIONS["ratio"]`.
  - Streaming values now go through `policy.fill(version, value)` (or are returned raw when `fill=False`). `_counter_default` is removed.
- **New handlers** (they import only `featurely.stream.api`):
  - `featurely/stream/handlers/customer_orders_7d_v1.py`: input `count`, per customer and UTC day. `order_placed` adds +1 on its day; `order_cancelled` adds -1 on the day the order was placed (`order_time_ms`), so the count is of standing orders. Test accounts are skipped with `api.is_test`.
  - `featurely/stream/handlers/customer_refund_rate_7d_v1.py`: `SOURCES = ("orders", "refunds")`. Input `orders` works as above; input `refunds` adds +1 on the refund's UTC day.
- **New registry entries:**
  - `registry/features/customer_orders_7d.yaml`: view `customer_activity`, int, streaming, window `7d`, `ttl: none`, policy `zero`, `stream: {inputs: [count], aggregation: sum}`.
  - `registry/features/customer_refund_rate_7d.yaml`: view `customer_refunds`, float64, policy `"null"`, `stream: {inputs: [refunds, orders], aggregation: ratio}`.
  - Both are `status: published` and name an offline `sql`.
- **New offline definitions:**
  - `features/customer_orders_7d/v1.sql` and `features/customer_refund_rate_7d/v1.sql`. Both read `known_*`, with window `[CAST($as_of AS DATE) - 6 days, $as_of)` on order time or refund time.
  - They mirror the handlers exactly: +1 for a placement, -1 for a cancellation on the order's day; for the rate, NULL when orders ≤ 0. There is no `coalesce`, so H4 is respected.
- **`featurely/training/pit.py`**
  - New `prepare()` evaluates each streaming version's SQL at every distinct `label_time`, after `known.recreate(con, moment)`, into the temp table `pit_<name>__v<k>` (row_no, value).
  - `training_sql()` LEFT JOINs that table and fills with `policy.sql_fill`. It omits `WITH` when there are no batch versions.
  - `values_at()` calls `prepare()`.
- **`featurely/training/build.py`**: refuses only versions without `sql` (`zone_orders_today@1` is still refused), and calls `pit.prepare`.
- **`featurely/parity.py`**: a streaming version with `sql` is checked over the entities with counters in its view (SCAN over `keys.view_patterns`, `kind == "counters"`) against `pit.values_at(..., cfg.repo)`. A streaming version without `sql` is still skipped.
- **`registry/views.yaml`**: adds `customer_activity` (entity customer).
- **`registry/consumers.yaml`**: `risk_rules` reads `customer_refund_rate_7d@1`.
- **`consumers/risk_rules/rules.yaml`**: `refund_abuse` becomes `{ref: customer_refund_rate_7d@1, op: ">=", value: 0.5}`. A missing (null) rate never satisfies a condition (`main.py:33`).
- **`registry/key_vectors.yaml`**: adds a `bucket_key` vector for `customer_activity` and slot vectors for the two new refs.
- **Docs**: `docs/features/catalog.md` gives the meanings. `docs/runbooks/streaming.md` and `docs/runbooks/training-sets.md` describe streaming offline definitions.
- **Tests**: `tests/test_streaming_7d.py` covers the handlers (day of placement, cancellation, member ids, test accounts) and the `ratio`/`sum` aggregations.
- **Deploy behaviour**: the release needs no consumer change.
  - Deploy's stream component rebuilds new versions from the landing area, so all history is counted as soon as the release is deployed.
  - `fl:_sys:cursor:refunds` does not exist yet, so the consumer reads refunds from the start of the manifest, and the rebuild clears and replays anyway.
  - Counter expiry (9d) covers the 7-day window.

## 3. Confidence

1. **Window ignored in the SDK: high.** It is plain in `sdk.py:92-93`, and the fix is direct.
2. **Ratio aggregation and policy fill: high.** ADR 0004 spells out the semantics.
3. **Offline definition for training and parity: medium.**
   - The SQL mirrors the handlers. Online and offline should agree when parity runs at the house clock, after deploy has ingested and applied the same landed batches.
   - Known edges where they could differ:
     - a producer redelivering an order event with a different `time_ms` (on another day);
     - parity at a past `--at` (counters are "now");
     - production parity-nightly at 06:00Z, while the offline store has only ingested up to the 00:10Z job.
   - Not verified: DuckDB binding of `CAST($as_of AS DATE)` (existing `customer_days_since_last_order/v1.sql` uses the same form), and the cost of `prepare` per label moment.
4. **Registry and rule wiring: high.**
5. **Lock: blocking, and not fixable statically.**
   - Before the release ships, someone must run `bin/featctl publish customer_orders_7d@1` and `bin/featctl publish customer_refund_rate_7d@1` on the patched tree and commit the resulting `registry/registry.lock`.
   - Without that step, I expect `bin/featctl validate` (H2-published) to fail and deploy to treat the versions as unpublished or refused. I could not inspect the gate (`/opt/featurely-tools` is outside the allowed tree) to confirm what it checks: H1-window or the SQL contract might also object to a day-aligned window start.

## 4. What I would run to be sure

- `python3 -m pytest`: the new handler and aggregation tests, plus the existing ones, pass.
- `bin/featctl publish customer_orders_7d@1`, `bin/featctl publish customer_refund_rate_7d@1`, then `bin/featctl validate`: should exit 0 (H1, H2-published, H2-consumer-refs, H3-vectors, H3-distinct, H4).
- `bin/featctl deploy --all`: no REFUSE, and `[stream] rebuilt customer_orders_7d@1 ...` and `... customer_refund_rate_7d@1 ...` appear.
- `bin/featctl inspect c_XXXXXX`: `fl:st:customer_activity:<id>` holds `customer_orders_7d|<day>|count` fields, and `fl:st:customer_refunds:<id>` holds `refunds`/`orders` fields.
- `bin/featctl parity-check --ref customer_orders_7d@1 --ref customer_refund_rate_7d@1 --sample 100000`: 0 mismatched. A mismatch would refute the claim that the SQL mirrors the handlers.
- `bin/featctl run risk_rules --order '{"customer_id": ...}'`:
  - for a customer with refunds/orders ≥ 0.5 over the last 7 UTC days, `refund_abuse` fires;
  - for one with no standing orders but refunds, it does not fire (rate missing).
- Land a batch with `tools/land_batch.py` and run `bin/featctl stream --once`: the SDK value moves immediately. A cancellation of an order placed 3 days ago lowers `customer_orders_7d`; one placed 8 days ago does not.
- `bin/featctl build-train-set --labels <file> --refs customer_orders_7d@1,customer_refund_rate_7d@1,customer_refunds_90d@1 --out /tmp/t.parquet`: builds, and the rate column is NULL where orders = 0.

## 5. Files read

These are all inside the tree.

- **Overview and settings:** `README.md`, `featurely.yaml`, `requirements.lock`, `pyproject.toml`, `bin/featctl`, `.github/CODEOWNERS`, `deploy/commands.yaml`, `deploy/schedule.yaml`.
- **Docs:**
  - `docs/architecture.md`, `docs/registry.md`, `docs/consumers.md`, `docs/landing.md`, `docs/features/catalog.md`.
  - ADRs 0001, 0002, 0003, 0004, 0005, 0006, 0007.
  - Runbooks: `streaming.md`, `new-feature.md`, `fix-a-published-feature.md`, `training-sets.md`, `on-call.md`, `online-store.md`.
- **Streaming:** `featurely/stream/api.py`, `consumer.py`, `rebuild.py`, `__init__.py`, `handlers/__init__.py`, `handlers/zone_orders_today_v1.py`.
- **Core store:**
  - `featurely/registry.py`, `featurely/sdk.py`, `featurely/policy.py`, `featurely/config.py`, `featurely/clock.py`, `featurely/landing.py`, `featurely/errors.py`, `featurely/__init__.py`.
  - Offline: `featurely/offline/known.py`, `staging.sql`, `materialize.py`, `runs.py`, `ingest.py`, `db.py`, `__init__.py`.
  - Online: `featurely/online/keys.py`, `materialize.py`, `codec.py`, `inspect.py`, `__init__.py`.
  - Training and parity: `featurely/training/build.py`, `pit.py`, `pit_asof_prototype.py`, `labels.py`, `__init__.py`; `featurely/parity.py`.
- **Registry:** `registry/views.yaml`, `entities.yaml`, `consumers.yaml`, `registry.lock`, `key_vectors.yaml`, and every `registry/features/*.yaml`.
- **Feature SQL:** every `features/*/v*.sql`.
- **Consumers:** `consumers/risk_rules/rules.yaml`, `consumers/risk_rules/main.py`, `consumers/ops_board/main.py`, `consumers/ops_board/board.yaml`.
- **Tests:** `tests/test_registry.py`, `test_known_at.py`, `test_keys.py`, `test_policy.py`.
- **Tools (first lines):** `tools/gen_labels.py`, `tools/redis_top.py`, `tools/sync_exports.py`; `legacy/csv_export/export.py`.

Which files told me each cause:

1. `featurely/sdk.py`, `registry/features/zone_orders_today.yaml`, ADR 0002 ("Streaming windows are whole UTC days up to now").
2. `featurely/sdk.py`, ADR 0004, `featurely/policy.py`, `consumers/risk_rules/main.py`.
3. `docs/runbooks/streaming.md`, ADR 0006, `featurely/training/build.py`, `featurely/training/pit.py`, `featurely/parity.py`, `docs/runbooks/training-sets.md`.
4. `registry/views.yaml`, `registry/consumers.yaml`, `consumers/risk_rules/rules.yaml`, ADR 0007, `docs/consumers.md`.
5. ADR 0001, `docs/registry.md`, `registry/registry.lock`.
