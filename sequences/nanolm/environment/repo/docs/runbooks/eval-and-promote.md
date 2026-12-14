# Runbook: evaluate and promote

1. `lmctl eval suite <ckpt>` records a result per domain on its latest frozen eval set.
2. `lmctl eval report [--domain D]` shows every result; flagged results are marked.
3. `lmctl promote <ckpt> <slot>` runs the promotion gate (ADR 0011). In a release, op `set_slot`.
4. Try what a slot serves: `nl-serve --slot assist-canary --prompt "..."`.
