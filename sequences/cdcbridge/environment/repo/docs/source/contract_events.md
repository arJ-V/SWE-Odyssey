# app.contract_events

Owner in the data team: legal. What happened to a contract and who did it.

Key: `id`.

| Column | Meaning |
|---|---|
| `id` | event id |
| `contract_id` | contract |
| `kind` | free text set by the shop |
| `actor` | user name or system job that recorded the event |
| `note` | free text (redacted) |
| `at` | time |

Deletes: Not deleted (kept after their contract is purged).
