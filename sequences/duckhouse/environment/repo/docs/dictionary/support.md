# Data dictionary: support

The models of `models/marts/support/`, the two `int_support__*` models and `int_plover__assignment_periods` of
`models/intermediate/`, and the support metrics. Everything here reads Plover (docs/vendors/plover.md) through the
incremental fact `fct_ticket_events` (ADR 0007's reference implementation). Column descriptions are in
`models/marts/support/_support_tickets__models.yml`, `models/marts/support/_support_agents__models.yml`,
`models/marts/support/_support__models.yml` and `models/intermediate/_support__models.yml`; unit tests in
`models/marts/support/_support_ops__unit_tests.yml`; singular tests in `tests/support/`. Instants are naive UTC,
weeks the Monday of the ISO week (conventions C2). Hours are elapsed hours: the desk is staffed around the
clock.

Lineage, from the bottom:

```
stg_plover__ticket_events -> fct_ticket_events -> int_plover__assignment_periods
plover_priority_sla (seed) + handbook targets -> int_support__targets
age buckets                                  -> int_support__age_buckets
fct_ticket_events + targets -> mart_support__tickets -> breaches -> breach weekly, breach history
                                                     -> backlog aging, backlog current, account weekly
fct_ticket_events + assignment periods -> agent workload daily -> weekly; handoffs
fct_ticket_events -> mart_support__sla_weekly, mart_support__backlog_daily, mtr_tickets_opened, mtr_first_response_hours
```

## Targets and buckets

### int_support__targets

One row per priority (`priority`): `first_reply_target_hours`, the desk's published SLA
(`seeds/plover_priority_sla.csv`, the target `mart_support__sla_weekly` reports); `solve_target_hours` and
`escalate_after_hours` from the support handbook (urgent 24 and 8, high 72 and 36, normal 120 and 72, low 240 and
168); and `priority_rank`. A target changes here and nowhere else.

### int_support__age_buckets

One row per bucket of an open ticket's age (`age_bucket`): under a day, 1-3 days, 3-7 days, 7-14 days, over 14
days, half-open by hours since opening, with `bucket_order`.

### int_plover__assignment_periods

Who held each ticket when: periods per ticket (`ticket_id`, `valid_from`), half-open, from the `assignee` after
each event (ADR 0006, `dh_no_overlap`). Read by agent workload, handoffs and the current backlog.

## Tickets and targets

### mart_support__tickets (internal)

One row per ticket at the end of the business date (`ticket_id`): its account (conventions C1: Plover's account
number, `UNMAPPED` when it has none), priority, channel, Plover's status; the timeline (opened, first assigned,
first agent reply, last customer reply, solved); `is_open`; assignments, handoffs, agents involved, agent and
customer replies; who holds it and who it waits on; hours to first reply and to solve; its age; when each target
falls due; `first_response_sla` and `resolution_sla` (`met`, `breached` or `pending`); and `was_escalated`. The
base of every model below.

### mart_support__sla_breaches (support operations)

One row per ticket and target missed, met late or still overdue (`ticket_id`, `target`): `due_at_utc`,
`met_at_utc`, `is_overdue`, `breach_week`, the current holder and `hours_late`.
`tests/support/assert_breaches_are_the_missed_targets.sql` checks that the breaches are exactly the targets the
tickets missed.

### mart_support__sla_breach_weekly (support operations)

One row per week, priority and target: targets due, met, breached, and the breach rate.

### mart_support__sla_breach_history (support operations)

One row per day, priority and target: targets overdue at the day's end, breaches started and cleared.

### mart_support__sla_weekly (support_weekly)

One row per week and priority: tickets, responded within the published first-response SLA, attainment. The oldest
support mart; exported to support operations' spreadsheet (`exports/support_weekly.yml`).

## Backlog

### mart_support__backlog_daily

One row per day and priority: open tickets at the day's end. Declared in `models/marts/support/_support__models.yml`.

### mart_support__backlog_aging (support operations)

One row per day, priority and age bucket: open tickets and those awaiting a first reply.
`tests/support/assert_backlog_aging_matches_backlog.sql` checks that it adds up to `mart_support__backlog_daily`.

### mart_support__backlog_current (support operations)

One row per ticket open at the end of the business date: holder and since when, who it waits on, age and age
bucket, both targets, `was_escalated`, its rank by age within its priority and `work_order` (the order the desk
works it in). Read by customer health's support signals.

## Agents

### mart_support__agent_workload_daily (support staffing)

One row per day and agent (`day`, `assignee`): tickets held at the day's end, assigned that day, replies and
solves.

### mart_support__agent_workload_weekly (support staffing)

One row per week and agent: assigned, replies, solved, average and peak tickets held, handed off and taken over,
first replies, average hours to first reply and first-reply attainment.

### mart_support__agent_handoffs (support staffing)

One row per week and pair of agents (`from_assignee`, `to_assignee`): tickets handed from one to the other, and how
many of them after the first reply.

## For other subsystems

### mart_support__account_weekly (internal)

One row per week and account: tickets opened, urgent or high, solved, targets missed and open at the week's end.
Customer health reads support through this model and `mart_support__backlog_current` only.

## Metrics

| Metric | Model | What |
|---|---|---|
| `tickets_opened` | `mtr_tickets_opened` | tickets opened per account and month (docs/metrics/definitions.md) |
| `first_response_hours` | `mtr_first_response_hours` | hours to an agent's first public reply per ticket, by the month it opened; the board shows the median |

Both leave out our own accounts. Column names in support models avoid the metrics' names (ADR 0004): a column
called `tickets_opened` or `first_response_hours` outside the metric's inputs must be read from the metric.

## Dashboards

| Exposure | Owner | Reads |
|---|---|---|
| `support_operations` | Support operations | backlog current, backlog aging, breaches, breach history, breach weekly |
| `support_staffing` | Support operations | agent workload daily and weekly, handoffs |

The exposures are in `models/marts/support/_support_ops__exposures.yml`; the support board's older pages are in
`models/exposures.yml`.
