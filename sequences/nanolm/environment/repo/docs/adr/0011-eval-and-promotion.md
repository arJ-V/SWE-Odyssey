# ADR 0011: Evaluation results and promotion

Status: accepted (2025-11)

## Decision

* `lmctl eval suite <ckpt>` evaluates a checkpoint on each domain's latest frozen eval set and
  records one result per domain in `lm.eval_results`.
* **A result is a measurement: it is never edited or deleted.** A result that must not be read as
  valid is flagged (`flags`, by a job: op `flag_results`), and the report shows the flag.
* `lmctl eval report` is the table we publish from.
* **Promotion** (`lmctl promote <ckpt> <slot>`, op `set_slot`) runs the promotion gate
  (`nanolm/eval/promotion.py`): the checkpoint has results, and it is not worse than the slot's
  current checkpoint by more than 0.25 on any domain both have results for. Governance may add
  refusals (docs/policies/takedowns.md).
