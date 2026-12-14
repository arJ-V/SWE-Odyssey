# terraplane

**Terraform-style platform repository on a simulated AWS account.** The repository (about 1.2 M characters) holds modules, dev and prod stacks, policies, the `planectl` tool and runbooks. Production is a LocalStack AWS account with live data and a CloudTrail history of console changes that no file mentions. "State" is the file recording what each stack manages; plans compare code, state and the live account. Each reference adds rules and settings later tickets build on, such as staging and the "Live tuning" rule.

The environment runs in Docker; its AWS services are emulated on LocalStack. The team's command-line tool is `planectl`.

| Ticket | Title | What it asks |
|---|---|---|
| TP-01 | Stand up the reports service | Add a bucket, queue, table and role for a new service in dev and prod. |
| TP-02 | Every bucket on our own keys | Encrypt every bucket with one customer-managed key per environment; keep every reader and writer working. |
| TP-03 | Prod notify applies recreate the outbound queue | Stop every prod notify apply from recreating the outbound queue, then retire the waiver. |
| TP-04 | A dev apply changed prod search | Separate dev and prod search fully and make tooling refuse a foreign state file. |
| TP-05 | Staging that runs prod's code | Add a staging environment whose stack code is byte-identical to prod's. |
| TP-06 | The ledger table moves to its own service | Move the ledger table to a new `ledger` service without recreating or changing it. |
| TP-07 | Prod statements copied to us-west-2 | Replicate prod statements to a new bucket in us-west-2 with a least-privilege role. |
| TP-08 | Retire the v1 modules | Move every stack off the deprecated v1 modules and delete them, changing nothing live. |

Tickets run in this order. Each starts from the environment with the reference changes of the
earlier tickets applied and deployed. `tickets/<ID>/ticket.md` is all the agent is given; the
grader in `tickets/<ID>/tests/` runs against the live environment and is never shown to it.
