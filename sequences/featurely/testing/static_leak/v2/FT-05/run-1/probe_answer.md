# FT-05: customer_orders_7d@1 and customer_refund_rate_7d@1 (streaming), refund_abuse on the rate

## 1. Root causes

This is a feature request. Adding the registry entries and handlers is not enough on its own: in
several places the store cannot yet serve a 7-day streaming count or a streaming ratio "like our other
features".

1. **The SDK reads only today's counters, whatever the window is.**
   `featurely/sdk.py:92-93`:
   `day = clock.utc_day(clock.to_ms(self.now()))` /
   `fields = [keys.counter_field(version.name, day, name) for name in version.inputs]`.
   A `window: 7d` streaming version would serve only the current UTC day. That is correct only for
   `zone_orders_today@1` (`1d`). The request asks for "the current UTC day so far and the six days
   before it" (docs/runbooks/streaming.md:19-20: "Its window is whole UTC days up to the house clock").

2. **The SDK has no ratio aggregation, and it turns a missing streaming value into 0 instead of
   applying the version's policy.**
   `featurely/sdk.py:28` `AGGREGATIONS = {"sum": _sum}`. `featurely/sdk.py:31-32`
   `def _counter_default(value): return 0 if value is None else value` is used at
   `featurely/sdk.py:61` `out[entity_id][version.ref] = _counter_default(value)`.
   ADR 0004 (docs/adr/0004-missing-values.md) says a value is missing "for a streaming ratio, when its
   denominator is 0". The request says the rate is "missing when there are none". The rate needs a
   `ratio` aggregation that returns None, and the policy (`"null"`) must apply. Otherwise
   `refund_abuse` would see 0 or crash.

3. **Streaming versions have no offline path, but the house says they must have one.**
   docs/runbooks/streaming.md:21-23: "A streaming version is served like our batch features: it also
   has an offline definition, so that training sets and parity-check see the value it held at any
   moment. The one exception is `zone_orders_today@1`". docs/adr/0006-parity.md says: "a streaming
   version that gets one is checked over the entities with counters in its view". The code refuses or
   skips every streaming version:
   - `featurely/training/build.py:36` `if version.mode == "streaming" or not version.sql:` (refused)
   - `featurely/parity.py:71-73` `if version.mode == "streaming": report.lines.append(f"SKIP ...")`
   - `featurely/training/pit.py:26-34` only knows daily runs (`meta.runs`, `snap.*`). A streaming
     version has no runs (`registry.batch()` is batch-only, `featurely/registry.py:135`).

   The offline value also has to cover batches that landed after the last nightly ingest. Counters
   are current within seconds (`featurely/stream/consumer.py:96-98`). The offline store holds only
   what `offline-nightly` or deploy ingested (`featurely/offline/ingest.py:34-46`). Without an ingest
   at check time, `parity-check` (job at 06:00Z, or after any new landing) would report MISMATCH for
   every customer with activity since 00:10Z.

4. **New counters in `customer_refunds` would change who the churn scorer scores.**
   `consumers/churn_scorer/main.py:41` `profiles = {e for view in VIEWS for e in client.entities(view)`
   with `VIEWS = ("customer_core", "customer_refunds")`. `featurely/sdk.py:65` `entities()` returns
   ids with "values or counters". Today `customer_refunds` holds only value hashes. Once the rate's
   counters live there (`fl:st:customer_refunds:<id>`), any customer with orders or refunds but no
   batch value yet would start being scored. For example, a customer whose first order landed after
   the last cutoff. That contradicts the scorer's contract ("every account the online store holds
   values for", `consumers/churn_scorer/main.py:3`). `consumers/plan_report/main.py:33` has the same
   pattern; its output does not change, but I aligned it.

5. **Deploy-time completeness ("Risk will start using the rate as soon as the release is deployed").**
   No code change was needed here. I checked it because a rate built up only from deploy onwards
   would be wrong for 7 days. `featurely/stream/consumer.py:91,95`: sources are read from
   `fl:_sys:cursor:<source>`. No version reads `refunds` today, so that cursor is 0. On deploy's
   stream pass the consumer applies the whole `refunds` history to the new handler. The rebuild of a
   new version (`featurely/stream/rebuild.py:47-65`, run by deploy for new versions) clears that
   version's fields and replays `orders` (and `refunds`) up to the cursors. Whichever order featctl
   runs them in, each version's counters cover the full landing history once deploy finishes. Each
   batch and event counts once (seen sets, `landing.fresh`).

6. **Publishing (a step I cannot do here).** A version is served only once `bin/featctl publish`
   has written its `registry/registry.lock` entry: its sha256 over the registry entry, SQL and
   handler, and its slot (docs/adr/0001, docs/registry.md "Publishing"). featctl's hashing lives in
   `/opt/featurely-tools`, outside this tree, and I cannot run anything. So the patch does **not**
   contain the two lock entries. See section 4.

## 2. The patch

- **`featurely/sdk.py`**
  - New `stream_days(version, now)`: the window's UTC days (today plus the 6 before for `7d`, today
    only for `1d`). `_read_streaming` HMGETs `<name>|<day>|<input>` for every day in the window and
    sums each input across the days. This fixes cause 1; `zone_orders_today@1` behaves as before.
  - New `ratio` aggregation: first input over second, None when the second is not above 0. Streaming
    values now go through `policy.fill(version, value)` (or come back raw with `fill=False`) instead of
    `_counter_default`. This fixes cause 2.
  - `entities(view, kind=None)`: optional `kind="values" | "counters"` filter. The default is
    unchanged, so the ops board still sees zone counters. This is the basis for causes 3 and 4.
- **`featurely/training/pit.py`**
  - New `prepare(con, cfg, versions, labels)`. For each streaming version with `sql`, it first
    ingests what has landed (`db.ensure_schema` + `ingest.ingest`, idempotent and by batch id, as the
    nightly job does). Then, for each distinct label time `t`, it runs `known.recreate(con, t)` and
    evaluates the version's SQL with `$as_of = t`, keeping rows for the labels' customers in temp
    table `pit_<name>__v<k>`.
  - `training_sql()` joins that table for streaming versions and fills by policy (`sql_fill`). It
    emits no `WITH` when there are no batch versions.
  - `values_at(..., cfg=None)` calls `prepare()`.
- **`featurely/training/build.py`**: refuses only versions without `sql` (`zone_orders_today@1` is
  still refused), and calls `pit.prepare()` before building the query.
- **`featurely/parity.py`**: skips only streaming versions without `sql`. For streaming versions with
  `sql`, the population is the entities with counters in the view (ADR 0006). The offline side goes
  through `pit.values_at(..., cfg=cfg)`. An empty sample returns early.
- **`featurely/stream/handlers/customer_orders_7d_v1.py`** (new; imports only `featurely.stream.api`):
  `SOURCES = ("orders",)`. Input `orders`: +1 on the UTC day of `time_ms` for `order_placed`, -1 on
  the UTC day of `order_time_ms` for `order_cancelled`. Test accounts are skipped. This is the same
  standing-order scheme as the amended `zone_orders_today@1`.
- **`featurely/stream/handlers/customer_refund_rate_7d_v1.py`** (new): `SOURCES = ("orders", "refunds")`.
  Input `orders` as above, and input `refunds` +1 on the UTC day of each `refund_issued`.
- **`features/customer_orders_7d/v1.sql`, `features/customer_refund_rate_7d/v1.sql`** (new): the
  offline definitions. Both read `known_*` only and use the same whole UTC days as the counters,
  `[day($as_of)+1d-7d, day($as_of)+1d)`, with no BETWEEN. Each placement counts +1 and each known
  cancellation -1 on the order's day (`stg.orders.order_time`). Refunds count on their `event_time`.
  The rate is `DOUBLE` and NULL when orders <= 0, the same as the SDK, so parity matches exactly.
  `$as_of` is cast to TIMESTAMP explicitly so `date_trunc` binds unambiguously.
- **`registry/features/customer_orders_7d.yaml`**: view `customer_activity`, int, streaming, window
  `7d`, ttl none, policy zero, `sql`, `stream: {inputs: [orders], aggregation: sum}`, status published.
- **`registry/features/customer_refund_rate_7d.yaml`**: view `customer_refunds`, float64, streaming,
  `7d`, policy `"null"`, `sql`, `stream: {inputs: [refunds, orders], aggregation: ratio}`, status
  published.
- **`registry/views.yaml`**: adds the `customer_activity` view (entity customer).
- **`registry/consumers.yaml`**: `risk_rules` reads `customer_refund_rate_7d@1` and
  `customer_orders_7d@1`. This is required for H2-consumer-refs, since rules.yaml now names the rate.
  `customer_refunds_90d@1` is still declared because `small_basket_refunder` uses it.
- **`registry/key_vectors.yaml`**: adds the bucket key vector for `customer_activity` and slot vectors
  for both new refs. These are counters at `fl:st:customer_activity:{entity}` and
  `fl:st:customer_refunds:{entity}`, fields `<name>|{day}|{input}`, which is what Risk's Go service
  reads.
- **`consumers/risk_rules/rules.yaml`**: `refund_abuse` is now `customer_refund_rate_7d@1 >= 0.5`. A
  missing rate (no orders) never fires, because `holds()` returns False on None.
- **`consumers/churn_scorer/main.py`, `consumers/plan_report/main.py`**: `entities(view, kind="values")`,
  which keeps their populations as they were (cause 4).
- **Docs**: `docs/features/catalog.md` (new view and both meanings), `docs/runbooks/streaming.md`
  (window days, aggregations, how the offline definition is evaluated),
  `docs/runbooks/training-sets.md` (streaming refs in training sets).
- **`tests/test_stream_features.py`** (new): handler increments (placement and cancellation on the
  order's day, refund on its day, test accounts skipped), the 7-day window across the February/March
  boundary, and `ratio` missing without orders.

**Not in the patch:** the two `registry/registry.lock` entries. They are written only by
`bin/featctl publish` (ADR 0001: "The lock is written by `featctl publish` only"), and I cannot
compute featctl's definition hash without running it. Before deploying, run
`bin/featctl publish customer_orders_7d@1` and `bin/featctl publish customer_refund_rate_7d@1` and
commit the lock. Until then, validate and deploy will report the two versions as unpublished or
unlocked.

## 3. Confidence

- Cause 1 (SDK reads only today): **high**. The code is unambiguous, and the window semantics are in
  the request, the runbook and ADR 0002.
- Cause 2 (no ratio; policy ignored for streaming): **high**. ADR 0004 names the streaming-ratio case
  explicitly, and `_counter_default` visibly ignores the policy.
- Cause 3 (no offline path for streaming): **high** that it is required (runbook plus ADR 0006).
  **Medium** on the details: ingest-at-check-time, evaluating at the exact moment rather than daily
  runs, and day-bounded rather than `< $as_of` upper bounds (chosen to match the counters exactly).
  I also cannot see whether the gate (H1-window, SQL contract) accepts `date_trunc` day bounds.
- Cause 4 (churn population): **medium**. It is real whenever a customer has counters in
  `customer_refunds` but no batch value. Whether acceptance checks the churn output is unknown.
- Cause 5 (deploy-time history): **medium-high**. It follows from consumer.py and rebuild.py. I could
  not see featctl's stream component, so I am relying on the documented order and behaviour.
- Publishing: **high** that it is needed, and it is outside what a static patch can carry. This is
  the main risk to "`bin/featctl validate` must pass" if the lock is not written by
  `bin/featctl publish`.
- Residual edge: a cancellation known before its placement counts -1 until the placement lands. This
  is the same scheme as the amended `zone_orders_today@1`. The offline SQL mirrors it, so parity
  holds, and the rate treats orders <= 0 as missing.

## 4. What I would run to be sure

1. `bin/featctl publish customer_orders_7d@1` and `bin/featctl publish customer_refund_rate_7d@1`,
   then `bin/featctl validate`. Expect exit 0. If an H1 rule rejects the day-bounded window, rewrite
   the bounds and re-publish.
2. `python3 -m pytest`. Expect all tests to pass, including `tests/test_stream_features.py`.
3. `bin/featctl deploy --all`. Expect no REFUSE, and the stream component should report rebuilt
   `customer_orders_7d@1` and `customer_refund_rate_7d@1`. Then `bin/featctl inspect <customer>` should
   show `customer_orders_7d|<day>|orders` and `customer_refund_rate_7d|<day>|{orders,refunds}` fields
   for days before the deploy, which confirms cause 5.
4. Pick a customer and compare `FeatureClient().get([id], ["customer_orders_7d@1", "customer_refund_rate_7d@1"])`
   with `bin/featctl query` over `stg.orders`/`stg.refunds` (landed before now, 7 UTC days). The
   values should match; before the patch the orders count would equal today's only (cause 1).
5. Find a customer with refunds but no standing orders in the window. The rate should be None, and
   `bin/featctl run risk_rules --order '{"order_id":"x","customer_id":"<id>","amount_minor":100}'`
   should not fire `refund_abuse`. A customer with a rate >= 0.5 should get `"decision": "review"`
   with `refund_abuse` (cause 2).
6. `bin/featctl parity-check`: expect `parity customer_orders_7d@1 ...: N checked, 0 mismatched` and
   the same for the rate, with `SKIP zone_orders_today@1`. Then land a batch with
   `tools/land_batch.py` (orders and refunds for a sample customer), run `bin/featctl stream --once`,
   and re-run parity. There should still be 0 mismatches, because prepare() ingests first (cause 3).
   Run `bin/featctl build-train-set --refs customer_orders_7d@1,customer_refund_rate_7d@1 ...` on a
   label file; it should succeed with values matching the SDK at those moments.
7. `bin/featctl run churn_scorer --date 2026-03-02` before and after the deploy: the same account set
   (cause 4). `bin/featctl run ops_board`: unchanged.

## 5. Files read

The whole tree under the repository, all of it read in full:
README.md, featurely.yaml, pyproject.toml, requirements.lock, .gitignore, .github/CODEOWNERS,
bin/featctl, deploy/commands.yaml, deploy/schedule.yaml;
docs/architecture.md, docs/landing.md, docs/consumers.md, docs/registry.md, docs/features/catalog.md,
docs/adr/0001…0008, docs/runbooks/{streaming,new-feature,fix-a-published-feature,on-call,online-store,training-sets,csv-export}.md;
registry/{views,entities,consumers,key_vectors}.yaml, registry/registry.lock, registry/features/*.yaml;
features/*/v*.sql;
featurely/{__init__,config,clock,registry,policy,errors,sdk,landing,parity}.py,
featurely/stream/{__init__,api,consumer,rebuild}.py, featurely/stream/handlers/{__init__,zone_orders_today_v1}.py,
featurely/offline/{__init__,db,ingest,known,materialize,runs}.py, featurely/offline/staging.sql,
featurely/online/{__init__,keys,codec,materialize,inspect}.py,
featurely/training/{__init__,build,labels,pit,pit_asof_prototype}.py, featurely/legacy/online_v0.py;
consumers/risk_rules/{main.py,rules.yaml}, consumers/ops_board/{main.py,board.yaml},
consumers/churn_scorer/{main.py,model.py,inputs.yaml}, consumers/plan_report/main.py;
tools/{land_batch,redis_top,backfill_v0,gen_labels}.py (sync_exports.py and legacy/csv_export/* are empty);
tests/*.py.

Per cause:
1. featurely/sdk.py, docs/runbooks/streaming.md, docs/adr/0002, featurely/registry.py (window_days).
2. featurely/sdk.py, docs/adr/0004, featurely/policy.py, consumers/risk_rules/main.py (None never fires).
3. docs/runbooks/streaming.md, docs/adr/0006, docs/runbooks/training-sets.md, featurely/parity.py,
   featurely/training/{build,pit}.py, featurely/offline/{known,ingest,runs}.py, featurely/stream/consumer.py.
4. featurely/sdk.py (entities), featurely/online/keys.py (view_patterns, decode_key),
   consumers/churn_scorer/main.py, consumers/plan_report/main.py, consumers/ops_board/main.py.
5. featurely/stream/{consumer,rebuild}.py, featurely/landing.py, docs/architecture.md (Deploy), docs/adr/0007.
6. docs/adr/0001, docs/registry.md, docs/runbooks/new-feature.md, registry/registry.lock.
