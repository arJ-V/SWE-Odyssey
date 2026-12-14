# 2025-11-28: KMS throttling on the busiest day

**Duration:** 16:10 to 19:40 UTC. **Impact:** about 41,000 webhook attempts failed and were retried
late, by up to two hours. No ledger posting was affected; captures, settlement and payouts ran as
usual.

## What happened

- 16:10 Capture volume reached four times a normal Friday. Every capture event made a delivery per
  subscribed endpoint, and every attempt read its endpoint's signing secrets from SSM.
- The secrets are SecureString parameters; each read is a KMS Decrypt. Decrypt calls passed the
  account's KMS request quota, which every caller of KMS in the account shares. SSM answered
  `ThrottlingException`.
- A throttled read failed the attempt. The delivery moved to `retrying`, and every retry run read
  the secrets again for each attempt: retries made more throttling.
- 17:05 The on-call engineer raised the retry schedule's interval by hand to give KMS room.
- 19:40 Volume fell and the backlog drained.

## Why

Secrets that change a few times a year were read thousands of times a minute. The client's
retries (standard mode, `common/aws.py`) could not help against a quota that stayed exhausted.

## What changed

- Secrets are read once per endpoint per invocation and reused for every attempt of that run
  (`secrets_cache` in `services/webhooks/webhook_deliveries.py`, `retry_due()` and
  `deliver_event()`). A run of 200 attempts to 20 endpoints reads 20 parameters.
- `ll-webhooks` publishes `WebhooksRetrying` and `WebhooksFailed` (ADR-0021); many failures in an
  hour alarm (`webhooks-failing`).
- The interval change made by hand was reverted the next day; the schedule is the one in
  `deploy/components/webhooks.py`.

## What we keep

KMS is a shared, rate-limited service. Anything that decrypts or encrypts per item reads once and
reuses, or paces itself, and never retries harder when it is throttled.
