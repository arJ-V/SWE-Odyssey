# ADR 0012: The product model

Status: accepted (2026-08)

## Context

Until August 2026 the warehouse gave product one number, weekly active accounts (the metric
`active_accounts`, ADR 0004). Everything else product asked about (how many people use the product, how
long they stay, which features accounts adopt, where new users drop off, which workspaces of an account
are busy) lived in notebooks that read Siskin's files directly. Three things went wrong with that:

- When Siskin moved us to its standard plan (ADR 0007), the landing kept 35 days of event files. The
  notebooks' history shrank to five weeks overnight, and a cohort chart that had shown six months showed one.
- Each notebook defined a session, a user and an active account its own way. Product's weekly review and
  customer success's account reviews disagreed about the same account in the same week.
- The notebooks counted our own staff, Siskin's uptime monitors and our own accounts in some charts and not
  in others.

Product asked for its analytics in the warehouse, built on the same events and the same rules as the metric,
so that a number on a product dashboard and the weekly active accounts can never tell two stories.

## Decision

**One source of events.** Product analytics reads events from the product fact `fct_product_events`, and only
through `mart_product__events`. Nothing in product analytics reads `stg_siskin__events` or Siskin's files:
the landing holds five weeks, and older events exist only in the fact (ADR 0007). A product model that needs
something the fact does not carry needs it in the fact first.

**An event is a row of the fact, keyed as the fact keys it.** Models that keep one row per event
(`mart_product__events`, `mart_product__event_sessions`) declare the grain the fact declares (its
`meta.grain`) and carry its `dh_grain` test. Anything joined to events per event (a session, a funnel step) is
joined on all the columns of that grain, never on some of them, and an event count is a count of rows. When
the fact's grain changes, the event-level product models change with it, in the same release, and so do the
joins that use it.

**The metric's users, the metric's accounts.** Product analytics counts what the metric `active_accounts`
counts:

- `mart_product__events` applies the metric's registry filters through `dh_metric_filters('active_accounts')`
  (today: our own accounts, our staff and Siskin's monitors are left out), so a filter added to the metric
  reaches every product mart;
- an organization's activity counts for the account the metric counts it for (docs/metrics/definitions.md).
  Today that is the account the organization's number names, which the fact stores as `account_id`.
  `mart_product__events` is where product analytics takes the account from, and the only place.

**Active is the metric's.** Whether an account was active in a week is `mtr_active_accounts`; product marts
read it (`is_active`, `active_weeks`, `active_weeks_4`, the denominator of feature adoption) and never
recount it. Product's own measures of use have names of their own (`accounts_with_events`,
`weekly_active_users`); a column named `active_accounts` is the metric's (ADR 0004).

**Users.** A user is Siskin's `user_id` within an account: the same person working in two of an account's
organizations is one user of it. Daily, weekly and monthly active users count users with any event on the
reporting day, the 7 days and the 28 days ending on it.

**Sessions are ours.** A user's events in one organization are one session until 30 minutes pass without an
event; the next event starts the next session (`mart_product__event_sessions`). Siskin's `session_started` is
an event like any other: clients send it unreliably, and a session that depended on it would change when a
client did. A session's length runs from its first event to its last; a session of one event is a bounce.

**Features.** `int_product__features` maps every event of Siskin's catalog (`seeds/siskin_event_catalog.csv`)
to a feature and an area. Whether an event qualifies as activity stays the catalog's; the map adds what
product reports on. An event the catalog adds lands in feature `other` and fails
`tests/product/assert_every_event_has_a_feature.sql` until it is mapped. Feature use is counted once per event
in `mart_product__feature_usage_weekly`, and adoption, its weekly page and feature retention read it from
there. Adoption stages: habitual (used in 3 of the last 4 reporting weeks), adopted (used in 2 or more
weeks), tried (one week).

**Funnels follow events in order.** The onboarding funnel starts at a user's first event and counts a step
only at or after the step before it, within 14 days (`mart_product__onboarding_steps`); the report loop
counts steps in order within a session (`mart_product__session_funnel`). No step can hold more users than the
step before it.

**Days and weeks.** Product's reporting days are the days of the reporting months up to the business date
(conventions C4: never the wall clock); weeks are ISO weeks (conventions C2). Trailing windows (the last 7
and 28 days, the last 4 and 12 weeks) end at the business date. The business date's week is reported as far
as it goes and marked `is_complete = false`; rates over weeks say which weeks they used.

**Accounts.** Engagement tiers at the business date (`mart_product__account_engagement`): power (active in each
of the last 4 weeks, with 3 or more build and collaborate features in the last 28 days), core (active in 2 of
the last 4), casual (an event in the last 28 days), dormant (none). An account activates when, within 14 days
of its first event, it has 3 qualifying events from at least 2 users. Accounts the CRM does not hold keep
their events (conventions C1) and show without a name, segment or owner.

## Consequences

- A change to the product fact's grain, to the account it gives an event, or to the metric's filters reaches
  every product mart through `mart_product__events`, and the event-level models and their joins must follow
  it in the same change. Rehearse such a change on a copy with `bin/dh build --select
  +path:models/marts/product` before it ships.
- A product mart that reads events another way, or counts active accounts itself, is a second definition
  and does not ship.
- The rules above are unit-tested (`models/marts/product/_product_analytics__unit_tests.yml`) and the
  invariants checked (`tests/product/`): every event in one session, feature use counted once, the lifecycle
  balancing, funnels that never widen, workspaces adding up to their account.
- The dashboards that read product analytics are exposures in
  `models/marts/product/_product_analytics__exposures.yml`; `product_weekly` (models/exposures.yml) still reads
  the metric's weekly active accounts. What every column means is in `docs/dictionary/product.md`.
