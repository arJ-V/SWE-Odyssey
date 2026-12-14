# Naming

Every named resource starts with `tp-` (the policy gate checks it: `NAME-001`).

New resources follow the v2 pattern, which the v2 modules compute from the stack's context
(ADR 0007); a v2 module takes a `purpose`, never a name:

| Resource | Name |
|---|---|
| queue | `tp-<env>-<service>-<purpose>` |
| dead-letter queue | `tp-<env>-<service>-<purpose>-dlq` |
| topic | `tp-<env>-<service>-<purpose>` |
| table | `tp-<env>-<service>-<purpose>` |
| role | `tp-<env>-<service>-<purpose>` |
| bucket | `tp-<env>-<service>-<purpose>-<account id>` |
| parameter | `/tp/<env>/<service>/<purpose>` |
| FIFO queue (`fifo-queue`) | `tp-<env>-<service>-<purpose>.fifo` |
| FIFO dead-letter queue | `tp-<env>-<service>-<purpose>-dlq.fifo` |
| parameter tree (`ssm-tree`) | `/tp/<env>/<service>/<path>/<key>` |
| function (`lambda-function`) | `tp-<env>-<service>-<purpose>`; its execution role `tp-<env>-<service>-<purpose>-exec`, its log group `/aws/lambda/tp-<env>-<service>-<purpose>` |

Purposes are short nouns: `events`, `jobs`, `ledger`, `statements`, `worker`, `files`.

Older resources predate this pattern and keep their names: renaming a resource recreates it.
