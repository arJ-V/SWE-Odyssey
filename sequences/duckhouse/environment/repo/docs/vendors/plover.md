# Plover (support desk)

Written when we connected Plover (2025-03). Plover drops the tickets and ticket events that changed
each day as CSV, into `plover/tickets/dt=YYYY-MM-DD/export.csv` and
`plover/ticket_events/dt=YYYY-MM-DD/export.csv`.

**tickets**: a ticket as it stands at the end of the day it changed.

| Column | What |
|---|---|
| `ticket_id` | Plover's ticket number |
| `account_number` | the CRM account number, six digits; `-999` when Plover has none |
| `priority`, `channel`, `status` | `urgent`/`high`/`normal`/`low`; `email`/`chat`/`phone`; `new`/`open`/`solved` |
| `created_ts`, `solved_ts`, `updated_ts` | epoch seconds; `solved_ts` is `-999` until solved |

**ticket_events**: what happened.

| Column | What |
|---|---|
| `event_id`, `ticket_id` | the event and its ticket |
| `event_type` | `created`, `assigned`, `public_reply`, `status_changed`, `solved` |
| `actor` | `agent` or `customer` |
| `assignee` | the agent holding the ticket after the event, `N/A` if none |
| `occurred_ts` | epoch seconds |

Events can arrive a day after they happen.
