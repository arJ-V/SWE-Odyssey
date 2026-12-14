# Postmortem 2025-08-26: the online store emptied for seven minutes

Status: closed. Severity: 2 (every online value missing for seven minutes). Author: feature-store
on-call.

## What happened

An engineer testing a change to the online serializer on a workstation meant to clear a scratch
Redis database before a second run. The workstation's shell still had `FEATURELY_REDIS_URL` set from
an earlier look at production, and `redis-cli -u "$FEATURELY_REDIS_URL" FLUSHDB` emptied the
production online store's database at 14:02Z.

For the next seven minutes every value the store serves was missing:

- The SDK's readers got each version's missing-value policy: Risk's rules engine read
  `customer_refunds_90d@1` as 0 and `customer_avg_basket_30d@1` as its constant, so no order went to
  review for refunds.
- Risk's order service, which reads the slots directly, found nothing and applied its own rule for a
  missing input (approve and log), with the same effect.

There were no streaming versions yet, so the store's whole online state was the run in force of each
batch version, which the offline store still had.

## Timeline (UTC)

- 14:02 `FLUSHDB` on the production database.
- 14:04 Risk's service logs "no value at slot" for every order; Risk pages us.
- 14:07 on-call runs `bin/featctl materialize --online` on batch host 1.
- 14:09 the run in force of every online version is loaded again; reads are normal.
- 15:30 Risk reviews the 212 orders approved in the window by hand; none needed action.

## Why it could happen

- The store's Redis user could run every command on every key: `FLUSHDB`, `FLUSHALL`, `KEYS`,
  `CONFIG`. Production credentials were in the same variable name as a workstation's scratch ones.
- Nothing told the engineer which database the shell pointed at.

## What we changed

- The store's Redis user may read and write `fl:` keys only and may not run administrative or
  dangerous commands (`KEYS`, `FLUSHDB`, `FLUSHALL`, `CONFIG`, ...). Tools walk keys with `SCAN`
  (`tools/redis_top.py`); the on-call runbook has the permission error's row. People who need to
  administer Redis use the platform team's admin user, which is not on workstations.
- Workstations get their own Redis and credentials (`/shared/agent/redis_url`); production
  credentials live on the batch hosts only.
- Reloading the online store is one command; the online-store runbook says so, so the next on-call
  does not look for a backup first.

## What went well

The online store holds nothing that cannot be rebuilt from the offline store: `materialize --online`
restored it exactly. That is a property worth keeping as new kinds of state arrive.
