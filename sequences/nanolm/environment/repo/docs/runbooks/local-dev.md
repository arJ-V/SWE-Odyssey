# Runbook: local development

* Unit tests: `python -m pytest -q tests` (no registry needed; `dev/fixtures/` holds small made-up
  documents).
* Smoke-train a recipe: `lmctl train smoke <recipe> --steps 5` (reads production, registers
  nothing).
* Train without registering: `lmctl train run <recipe> --steps 50 --out /tmp/run --save-every 10`.
* Everything is one thread and deterministic (ADR 0008); a second run of the same command gives the
  same numbers.
