# Runbook: build or rebuild a source's shard set

1. See what was delivered: `lmctl raw ls <source>`, `lmctl raw manifest <source>/<date>`,
   `lmctl raw cat <source>/<date>/part-0001.jsonl --n 5`.
2. Try the build without registering: `lmctl data build <source> --batches raw/<source>/<date>/`
   prints the prep report (adapted, licence drops, duplicates, eval split, exclusions) and writes the
   trial set to a local directory (`--out`, default `build/data/<source>`); nothing is stored.
3. Inspect: `lmctl data sample build/data/<source> --n 20`, `lmctl data grep build/data/<source> <regex>`.
4. Register it with a job (op `build_set`), then point a new mixture or a recipe at it.

A new source: declare it in `data/mixture.yaml` (ADR 0004), add its adapter in
`nanolm/data/adapters/`, freeze its eval set (op `freeze_eval_set`) before the first train set, add
its domain to `nanolm/eval/domains.py` and write its data card in `docs/data-cards/`.
