# app.support_tickets

Owner in the data team: support. Helpdesk tickets. The helpdesk records the requester's email for email and web tickets and the caller's phone number for phone tickets, as typed by the agent.

Key: `id`.

| Column | Meaning |
|---|---|
| `id` | ticket id |
| `channel` | phone, email, web |
| `requester_email` | email as typed (hash, kind email) |
| `requester_phone` | phone as typed (hash, kind phone) |
| `subject` | free text (redacted) |
| `body` | free text (excluded) |
| `status` | open, in_progress, closed |
| `priority` | low, normal, high |
| `opened_at` | opened |
| `closed_at` | closed |
| `updated_at` | last change |

Deletes: Not deleted.
