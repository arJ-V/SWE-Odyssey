# Postmortem: a workstation in a production group caused a rebalance storm (2026-06-23)

**Impact.** For 74 minutes `payments-sink` rebalanced about twice a minute. Payments reached the
`payments` table up to 25 minutes late, and customer service saw orders without their payments.
No payment was lost or landed wrongly (checked afterwards with `verify-sink payments`).

**What happened.**
- 13:50 An engineer looking into a payment provider's change built `sy-payments` from a branch that
  only added log lines, and ran `build/sy-payments` in a shell on their workstation to watch it
  decode. The shell had the issued identity and none of a sandbox's settings: they had set
  `SY_NAMESPACE` and `PGDATABASE` for a sandbox the day before, in a shell since closed. The
  process joined the production group `payments-sink`, not `sbxN.payments-sink`, and wrote to the
  production database.
- Joining triggered a rebalance. Assignment is eager (ADR 0002): every partition is revoked from
  every member, each worker finishes its record, offsets are committed, and the group re-forms.
  The deployed member kept three partitions; the workstation took the other three.
- The workstation was on a flaky VPN. Each time the link dropped for longer than the session
  timeout (20 s), the broker removed the member and the group rebalanced again, giving all six
  partitions back to the deployed member; each time the link came back, the workstation's client
  rejoined and the group rebalanced once more.
- Between rebalances the workstation's partitions moved slowly (each record went over the VPN to
  the database), and during each rebalance nothing moved at all.
- 14:43 Customer service asked about missing payments. `streamctl groups describe payments-sink`
  showed two members; both clients were named `kgo`, but one host was a workstation's.
- 15:04 The engineer stopped the process. The group settled with one member and caught up in
  nine minutes.

**What went well.**
- Commit after write and idempotent sinks (ADR 0002): every rebalance redelivered at most a few
  records, and each landed once. `verify-sink payments` over the morning found nothing missing and
  nothing different.
- The workstation's rows were what the deployed sink would have written: the branch changed no
  sink code.

**What went badly.**
- ADR 0014 says never to run a production group from a workstation, and nothing stopped it: a
  process started by hand is invisible to `streamctl status` and to `doctor`'s process checks.
- No alert fired. The group was not retrying, and its lag stayed under the paging threshold, while
  the payments that mattered to customer service were the newest ones.
- Our clients set no client id, so a member's process can only be told apart by its host.

**What we changed.**
- docs/runbooks/rebalances.md: recognising a group that keeps rebalancing, finding the member that
  should not be there, and what each timeout does.
- ADR 0028, point 4: a shell points at a sandbox with `SY_NAMESPACE` and `PGDATABASE` together, or
  not at all; `streamctl doctor --only identity` shows the namespace in use.
- `streamctl lag --watch` and `groups report` show, per partition, the member holding it and the
  partitions that did not move between two samples, so a storm shows as a group whose members and
  assignment keep changing.
- Debugging a consumer is done in a sandbox, with `streamctl up --only <service>` in the
  sandbox's shell; reading what a record decodes to is `streamctl inspect --decode`, which joins no
  group (ADR 0027).
