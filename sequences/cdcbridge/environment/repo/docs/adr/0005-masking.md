# ADR 0005: Masking personal data

Status: accepted (2024-01), amended 2025-07

## Decision

Hashed columns hold `hex(hmac_sha256(key, normalize(value)))`:

- **Keys** are versioned (`meta.mask_keys`: one `current`, others `retired`) and come from the
  environment (`CDC_MASK_KEY_V<n>`), never from files in the repository.
- **Normalizers** are versioned by name (`email-v1`, `email-v2`, `e164-v1`, `name-v1`, `text-v1`)
  and never change once named. Which one applies to each mask kind is in `meta.mask_settings`.
  The code's defaults are those before `meta.mask_settings` existed; production's settings win.
- The same logical value hashes the same in every table, so tables can be joined on hashes (the
  support contact report joins requesters this way).

Changing a key or a normalizer is a resync of every hashed column (runbook `mask-keys.md`).
