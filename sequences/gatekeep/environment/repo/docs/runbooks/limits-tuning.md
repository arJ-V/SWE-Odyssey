# Tuning limits

Limits are ADR 0005: instances in `gateway/limits.toml`, each with its kind's `params`.

1. Change the numbers in `gateway/limits.toml` (a limiter's `params`; keep its `name`).
2. `bin/gatectl verify` (the registry and key rules), then `bin/gatectl deploy --component config`.
   No restart: the gateway rebuilds its limiters with the new parameters.
3. Watch it: `tools/burst.sh 30 "$TOKEN" /t/<tenant>/admin/audit` counts answers by status;
   refusals are in `bin/gatectl audit tail` and `gk_limit_refusals_total`.

Business time drives refill and windows: on a workstation the clock is manual, so move it with
`bin/gatectl clock advance` rather than waiting.
