# 2025-12-09: files-svc's storage certificate expired

Severity: major (tenant files unavailable for 71 minutes). Blameless.

## Summary

files-svc reads and writes tenant files in an object store over TLS. The client certificate it
presents there expired at 06:00 UTC; the store refused every connection, and files-svc answered
every file request 503 with its own error body. The gateway passed those answers on, as it passes
every upstream answer (ADR 0008). Because files-svc answered, the gateway counted no upstream
failure: `gk_upstream_failures_total{upstream="files-svc"}` stayed flat and the upstream alert did
not fire. The page came 58 minutes later from tenants' support tickets.

## Impact

- 06:00 to 07:11 UTC: every request on `files`, `files-write` and `files-bulk` answered 503. Night
  exports that started in the window failed and were rerun by their owners.
- No data was lost; writes were refused, not half-made.
- Nothing was billed for the failed requests (an upstream 5xx is excluded, which the meter does
  since 2026-02; finance confirmed nothing had been invoiced for them before that).

## Timeline (UTC)

- 06:00: certificate expires; files-svc answers 503 from here on.
- 06:00 to 06:58: `gk_requests_total{status="503"}` rises; no rule watched it per route, and the
  overall 5xx ratio stayed under the threshold of the time because files is a small share of
  traffic in the night.
- 06:58: the first ticket reaches the gateway on-call, as "the gateway is down for files".
- 07:03: a request replayed with `curl` returns files-svc's own error body, not the house's
  `{"error": {"code": ...}}`: the gateway had not refused anything, files-svc had answered.
  files-svc's on-call is paged.
- 07:11: files-svc deploys a renewed certificate.

## Why

- The certificate's renewal was a calendar reminder in files-svc's team, sent to someone who had
  moved teams.
- The gateway's upstream alert counts only requests the upstream did not answer (ADR 0017). An
  upstream that answers every request with an error is, to that counter, healthy.
- On-call's first reading of "503 from the gateway" was the gateway's own `reload_failed`. The
  body tells them apart, and the gateway kept no record of which it had sent (access records came
  in 2026-02, ADR 0010; a record of an upstream's answer has no `code`).

## What we changed

- ADR 0017 states the split: no answer is the gateway's 502 with a code; an answer is the
  upstream's, passed on, with no code.
- `deploy/alerts.toml`'s `server-errors` counts every 5xx on the proxy listener, whoever produced
  it (runbook alerts.md says how to tell which).
- Runbook upstreams.md: the first question in an upstream incident is whether the gateway or the
  service answered, from the records' `code`.
- files-svc's team moved renewal to their certificate tooling; not this repository's.
