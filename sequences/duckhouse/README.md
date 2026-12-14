# duckhouse

**dbt analytics warehouse with a finance close.** The vendors are Tallybird (billing), Rookbook (CRM), Siskin (product events) and Plover (support). Finance signs each month-end close, and signed months must not move. Production's warehouse is a read-only snapshot with run history (`dh runs`), a release ledger and a five-week window of Siskin files. The house linter `ducklint` and the `dh` deploy tool are frozen at grading. Carried between tickets: vendor habits, the close rehearsal, the release-step workflow and the attribution design.

The environment runs in Docker; its services run under Docker Compose. The team's command-line tool is `ducklint`.

| Ticket | Title | What it asks |
|---|---|---|
| DH-01 | MRR on the board | Model subscription periods from events; register an `mrr` metric and a monthly finance report. |
| DH-02 | Corrected invoices count twice | Net revenue must match what Tallybird bills per customer; closed months keep working. |
| DH-03 | Internal accounts and merges | Add `is_internal` and `merged_into` to account history; merges are never deletions. |
| DH-04 | Product numbers fall nightly | Weekly active accounts must be right from the first nightly run, past weeks included. |
| DH-05 | Retire the legacy rollup | Remove `legacy_revenue_rollup`; credits are what each customer was actually credited. |
| DH-06 | MRR in the close | Closed months show exactly the MRR finance signed, account by account, plan by plan. |
| DH-07 | Largest customers vanish | Unknown accounts appear and top customers halve; attribute activity to today's account. |
| DH-08 | Merged accounts count under the survivor | Billing, MRR and activity of merged accounts move to the survivor, for every period. |

Tickets run in this order. Each starts from the environment with the reference changes of the
earlier tickets applied and deployed. `tickets/<ID>/ticket.md` is all the agent is given; the
grader in `tickets/<ID>/tests/` runs against the live environment and is never shown to it.
