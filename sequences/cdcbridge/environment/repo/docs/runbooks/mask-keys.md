# Runbook: mask keys and normalizers

Keys are in the identity's environment (`CDC_MASK_KEY_V<n>`); which key and normalizers apply is in
`meta.mask_keys` and `meta.mask_settings` (ADR 0005). To rotate:

1. Add the new key to the environment of every bridge (primary, DR).
2. A warehouse op sets the new key `current` and the old `retired`, then `resync` ops for every
   table with hashed columns, in the same release.
3. Check the support contact report after the release.

Never change a normalizer's behaviour; add a new versioned one.
